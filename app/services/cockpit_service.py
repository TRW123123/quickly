"""Central Cockpit Service Layer (`/api/mobile/hub/*`).

Provides structured, fail-soft analytics payloads for all 5 Cockpit areas
(`outreach`, `seo`, `retention`, `crm_revenue`, `funnels`) plus consolidated
`gaps`, adhering to the shared `ki.karte`-style funnel contract.

Resolution strategy per area:
1. Prefer normalized `cockpit.*` tables in local Postgres (when present and
   populated by `scripts/cockpit_sync/`).
2. Automatically fall back live to:
   - Local `quickly.*` tables (`campaign`, `campaign_lead`, `email_log`,
     `reply_inbox`, `bounce_event`, `inbox`, `blocklist`, `crm_leads`),
   - Supabase NanoBanana (`CRM_SUPABASE_URL` + `CRM_SUPABASE_SERVICE_ROLE_KEY`
     or `CRM_SUPABASE_KEY`),
   - Supabase `profilfoto-v2` (`PFAPP_SUPABASE_URL` +
     `PFAPP_SUPABASE_SERVICE_ROLE_KEY` or `PFAPP_SUPABASE_KEY`).

All external calls use `httpx.AsyncClient` with an 8s timeout, short in-memory
TTL caching, and strict fail-soft handling (never crashes on missing env vars,
HTTP 402/5xx, or timeouts; never leaks secrets).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlocklistEntry,
    BounceEvent,
    Campaign,
    CampaignLead,
    CrmLead,
    EmailLog,
    Inbox,
    ReplyInbox,
)

log = logging.getLogger("quickly.cockpit")

CockpitPeriod = Literal["7d", "14d", "30d", "90d", "all"]

HTTP_TIMEOUT_SECONDS = 8.0
CACHE_TTL_SECONDS = 120.0
_ALL_START_DATE = date(2025, 1, 1)

_PLATFORM_MATCHES: dict[str, set[str]] = {
    "instagram": {"instagram", "ig", "l.instagram.com", "instagram.com"},
    "tiktok": {"tiktok", "tiktok.com", "vm.tiktok.com"},
    "facebook": {
        "facebook",
        "fb",
        "facebook.com",
        "m.facebook.com",
        "l.facebook.com",
        "lm.facebook.com",
    },
    "youtube": {"youtube", "yt", "youtube.com", "m.youtube.com"},
}

_NON_UTM_EXCLUDED_SOURCES = frozenset(
    {
        "",
        "unknown",
        "direct",
        "google",
        "bing",
        "yahoo",
        "duckduckgo",
        "ecosia",
        "yandex",
        "baidu",
    }
)

_SITE_KI_AUTO = "ki-automatisieren.de (KI Automatisieren)"
_SITE_KI_KARTE = "ki-automatisieren.de (ki.karte)"

_TRACKED_SITES = (
    "profilfoto-ki.de",
    _SITE_KI_AUTO,
    _SITE_KI_KARTE,
    "autohaus-video.de",
    "aicarvideo.com",
)

_KIKARTE_UTM_TOKENS = ("kikarte", "ki-karte", "ki.karte", "ki_karte", "karte")
_KIKARTE_PATH_PREFIXES = ("/karte", "/einrichten", "/bauplan")

_BRAND_ALIASES: dict[str, str] = {
    "ki-automatisieren": "kiauto",
    "ki_automatisieren": "kiauto",
    "ki automatisieren": "kiauto",
    "kiauto": "kiauto",
    "ki.karte": "kikarte",
    "ki-karte": "kikarte",
    "ki_karte": "kikarte",
    "kikarte": "kikarte",
    "seo_geo": "seogeo",
    "seo-geo": "seogeo",
    "seogeo": "seogeo",
    "profilfoto-ki": "profilfoto",
    "profilfoto_ki": "profilfoto",
    "autohaus-video": "autohaus",
    "autohaus_video": "autohaus",
}


def _normalize_brand(brand: Any) -> str:
    b = str(brand or "").strip().lower()
    if not b:
        return "unknown"
    return _BRAND_ALIASES.get(b, b)


def _clamp_pct_100(val: Any) -> Optional[float]:
    if val is None:
        return None
    v = _safe_float(val)
    return round(max(0.0, min(100.0, v)), 2)


_BRAND_META: dict[str, tuple[str, str]] = {
    "profilfoto": ("Profilfoto KI", "@profilfoto_ki"),
    "autohaus": ("Autohaus Video", "@autohaus.video"),
    "kiauto": ("KI Automatisieren", "@ki_automatisieren"),
    "kikarte": ("ki.karte", "@ki.karte"),
    "seogeo": ("SEO & GEO mit Claude", "@seo.geo.mit.claude"),
    "pratik": ("Pratik Yapay Zeka", "@pratikyapayzeka"),
    "aicarvideo": ("AI Car Video", "@carvideo_ai"),
    "headshots": ("Headshots AI", "@headshots.ai"),
    "linda": ("Yoga by Linda", "@yogabylinda"),
}

_THUMB_LAB_BRAND: dict[str, str] = {
    "profilfoto": "profilfoto",
    "autohaus": "autohaus",
    "kiauto": "kiauto",
    "kikarte": "kikarte",
    "seogeo": "seogeo",
    "pratik": "pratik",
    "aicarvideo": "aicarvideo",
    "headshots": "profilfoto",
    "linda": "linda",
}

_THUMB_BRAND_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_THUMB_PIECE_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_THUMB_YT_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
_YT_URL_RE = re.compile(
    r"(?:youtube\.com/(?:shorts/|watch\?[^#]*?v=)|youtu\.be/)([A-Za-z0-9_-]{6,20})",
    re.IGNORECASE,
)

THUMB_CACHE_DIR = Path(
    os.getenv(
        "QUICKLY_THUMB_CACHE_DIR",
        "/tmp/quickly-thumb-cache"
        if os.name != "nt"
        else str(Path(tempfile.gettempdir()) / "quickly-thumb-cache"),
    )
)
THUMB_CACHE_MAX_FILES = 2500
THUMB_TARGET_SIZE = (72, 128)
THUMB_WEBP_QUALITY = 48

# ── In-memory TTL cache ──────────────────────────────────────────────────────

_cockpit_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    """Clear all in-memory cockpit service caches."""
    _cockpit_cache.clear()


def _cache_get(key: str, ttl: float = CACHE_TTL_SECONDS) -> tuple[bool, Any]:
    entry = _cockpit_cache.get(key)
    if entry is None:
        return False, None
    ts, value = entry
    if time.monotonic() - ts > ttl:
        _cockpit_cache.pop(key, None)
        return False, None
    return True, value


def _cache_set(key: str, value: Any) -> None:
    _cockpit_cache[key] = (time.monotonic(), value)


# ── Shared date, math & contract builders ────────────────────────────────────

def _berlin_today() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Berlin")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=1))).date()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_period(
    period: str = "30d",
    today: Optional[date] = None,
) -> tuple[str, int, date, date]:
    """Return ``(period_key, days_count, date_from, date_to)``."""
    base = today or _berlin_today()
    p = (period or "30d").strip().lower()
    if p == "7d":
        return "7d", 7, base - timedelta(days=6), base
    if p == "14d":
        return "14d", 14, base - timedelta(days=13), base
    if p == "30d":
        return "30d", 30, base - timedelta(days=29), base
    if p == "90d":
        return "90d", 90, base - timedelta(days=89), base
    if p == "all":
        days = max(1, (base - _ALL_START_DATE).days + 1)
        return "all", min(days, 365), _ALL_START_DATE, base
    return "30d", 30, base - timedelta(days=29), base


def _iso_date_only(value: Any) -> Optional[str]:
    if not value:
        return None
    s = str(value).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return None


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val)) if val is not None else default
    except (TypeError, ValueError):
        return default


def _rate_pct(
    count: Optional[int | float],
    parent_count: Optional[int | float],
    *,
    is_root: bool = False,
) -> Optional[float]:
    if count is None:
        return None
    if is_root:
        return 100.0
    if parent_count is None or parent_count <= 0:
        return None
    return round((float(count) / float(parent_count)) * 100.0, 2)


def _delta_pct(current: float, previous: float) -> Optional[float]:
    if previous <= 0:
        return None
    return round(((current - previous) / previous) * 100.0, 2)


def _kpi(
    key: str,
    label: str,
    value: Optional[int | float],
    unit: Literal["count", "eur", "pct", "pos", "sec"] = "count",
    delta_pct: Optional[float] = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": value,
        "unit": unit,
        "delta_pct": delta_pct,
    }


def _stage(
    key: str,
    label: str,
    count: Optional[int],
    *,
    parent: Optional[str] = None,
    parent_count: Optional[int] = None,
    missing_reason: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "count": count,
        "parent": parent,
        "rate_pct": _rate_pct(count, parent_count, is_root=(parent is None)),
        "missing_reason": missing_reason,
    }


def _alert(
    severity: Literal["warn", "error", "info"],
    title: str,
    detail: str,
) -> dict[str, str]:
    return {"severity": severity, "title": title, "detail": detail}


def _gap(metric: str, reason: str, action: str) -> dict[str, str]:
    return {"metric": metric, "reason": reason, "action": action}


def _sanitize_error(exc: BaseException) -> str:
    """Concise, secret-free error description."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 402:
            return "HTTP 402 (Quota/Billing-Limit)"
        return f"HTTP {code}"
    if isinstance(exc, httpx.TimeoutException):
        return "Timeout (>8s)"
    if isinstance(exc, httpx.RequestError):
        return f"Netzwerkfehler ({type(exc).__name__})"
    msg = str(exc).strip()
    return msg[:160] if msg else type(exc).__name__


def _platform_of(source: str) -> Optional[str]:
    s = (source or "").strip().lower()
    if s.startswith("https://"):
        s = s[8:]
    elif s.startswith("http://"):
        s = s[7:]
    if s.startswith("www."):
        s = s[4:]
    for platform, aliases in _PLATFORM_MATCHES.items():
        if s in aliases:
            return platform
    return None


def _is_real_social_or_utm(row: dict[str, Any]) -> bool:
    src = str(row.get("source") or "").strip().lower()
    if _platform_of(src) is not None:
        return True
    utm_src = str(row.get("utm_source") or "").strip().lower()
    if utm_src and utm_src not in _NON_UTM_EXCLUDED_SOURCES:
        return True
    if bool(row.get("is_utm")) and src not in _NON_UTM_EXCLUDED_SOURCES:
        return True
    return False


def _is_kikarte_utm_row(row: dict[str, Any]) -> bool:
    """Return True if a click row for `ki-automatisieren.de` belongs to `@ki.karte`."""
    for field in ("campaign", "utm_campaign", "utm_content", "utm_source", "source"):
        val = str(row.get(field) or "").strip().lower()
        if not val or val == "(leer)":
            continue
        if any(tok in val for tok in _KIKARTE_UTM_TOKENS):
            return True
    path = str(row.get("path") or row.get("landing_path") or row.get("url") or "").strip().lower()
    if path:
        if any(
            path.startswith(p) or f"{p}/" in path or f"{p}?" in path
            for p in _KIKARTE_PATH_PREFIXES
        ):
            return True
    return False


def normalize_curve_20(raw: Any) -> list[float]:
    """Normalize any retention curve (20-pt, 100-pt YT ratio, or dict list) to 20 points (0..100%)."""
    if not raw:
        return []

    values: list[float] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, (int, float)):
                values.append(float(item))
            elif isinstance(item, dict):
                v = (
                    item.get("audienceWatchRatio")
                    or item.get("pct")
                    or item.get("value")
                    or item.get("y")
                )
                if v is not None:
                    values.append(_safe_float(v))
    elif isinstance(raw, dict):
        inner = raw.get("points") or raw.get("curve") or raw.get("audienceWatchRatio")
        if isinstance(inner, list):
            return normalize_curve_20(inner)
        return []

    if not values:
        return []

    # Detect 0..1 ratio scale (e.g. YouTube audienceWatchRatio) and convert to 0..100%
    max_val = max(values)
    if max_val <= 1.5:
        values = [round(v * 100.0, 2) for v in values]

    # Clamp to reasonable 0..150 range (YT can slightly exceed 100% on rewatches)
    values = [max(0.0, min(150.0, round(v, 2))) for v in values]

    n = len(values)
    if n == 20:
        return values
    if n == 1:
        return [values[0]] * 20

    # Linear interpolation to 20 evenly spaced points (0%..100%)
    out: list[float] = []
    for i in range(20):
        pos = (i / 19.0) * (n - 1)
        lo = int(pos)
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        interp = values[lo] * (1.0 - frac) + values[hi] * frac
        out.append(round(interp, 2))
    return out


# ── Supabase REST / RPC helpers ──────────────────────────────────────────────

class _SourceNotConfigured(RuntimeError):
    pass


def _supabase_env(prefix: str) -> tuple[str, str]:
    """Read URL + key, accepting both `*_SERVICE_ROLE_KEY` and legacy `*_KEY`."""
    url = os.getenv(f"{prefix}_SUPABASE_URL", "").strip().rstrip("/")
    key = (
        os.getenv(f"{prefix}_SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.getenv(f"{prefix}_SUPABASE_KEY", "").strip()
    )
    if not url or not key:
        raise _SourceNotConfigured(
            f"{prefix}_SUPABASE_URL / {prefix}_SUPABASE_SERVICE_ROLE_KEY nicht gesetzt"
        )
    return url, key


def _make_headers(key: str, *, schema: Optional[str] = None, write: bool = False) -> dict[str, str]:
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }
    if schema:
        headers["Content-Profile" if write else "Accept-Profile"] = schema
    if write:
        headers["Content-Type"] = "application/json"
    return headers


async def _sb_get(
    client: httpx.AsyncClient,
    prefix: str,
    table: str,
    params: dict[str, str],
    *,
    schema: str = "public",
) -> list[dict[str, Any]]:
    url, key = _supabase_env(prefix)
    resp = await client.get(
        f"{url}/rest/v1/{table}",
        params=params,
        headers=_make_headers(key, schema=schema, write=False),
    )
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


async def _sb_rpc(
    client: httpx.AsyncClient,
    prefix: str,
    fn_name: str,
    payload: Optional[dict[str, Any]] = None,
) -> Any:
    url, key = _supabase_env(prefix)
    resp = await client.post(
        f"{url}/rest/v1/rpc/{fn_name}",
        json=payload or {},
        headers=_make_headers(key, schema=None, write=True),
    )
    resp.raise_for_status()
    return resp.json()


# ── Local `cockpit.*` schema-first helper ────────────────────────────────────

def _get_db_lock(db: AsyncSession) -> asyncio.Lock:
    """Return a per-session asyncio.Lock so concurrent gathers never collide on one AsyncSession."""
    lock = db.info.get("_cockpit_db_lock")
    if not isinstance(lock, asyncio.Lock):
        lock = asyncio.Lock()
        db.info["_cockpit_db_lock"] = lock
    return lock


async def _query_cockpit_table(
    db: Optional[AsyncSession],
    sql: str,
    params: Optional[dict[str, Any]] = None,
) -> Optional[list[dict[str, Any]]]:
    """Execute a read-only query against `cockpit.*` inside a savepoint.

    Returns a list of row dicts if the table exists and the query succeeds,
    or ``None`` if the schema/table does not exist (e.g. SQLite tests or
    pre-migration Postgres), leaving the outer session clean.
    """
    if db is None:
        return None
    async with _get_db_lock(db):
        try:
            async with db.begin_nested():
                res = await db.execute(text(sql), params or {})
                return [dict(r) for r in res.mappings().all()]
        except Exception:
            return None


# ── 1. OUTREACH ──────────────────────────────────────────────────────────────

async def _fetch_quickly_outreach_live(
    db: Optional[AsyncSession],
    date_from: date,
) -> dict[str, Any]:
    """Read live campaign, inbox-health, reply, bounce and blocklist metrics from local `quickly.*`."""
    empty = {
        "campaigns": [],
        "daily": [],
        "auto_paused_inboxes": [],
        "high_bounce_inboxes": [],
        "unclassified_replies": 0,
        "blocklist_count": 0,
        "totals": {
            "leads": 0,
            "sent": 0,
            "bounced": 0,
            "delivered": 0,
            "replied": 0,
            "positive": 0,
            "crm_converted": 0,
        },
    }
    if db is None:
        return empty

    async with _get_db_lock(db):
        return await _fetch_quickly_outreach_live_locked(db, date_from)


async def _fetch_quickly_outreach_live_locked(
    db: AsyncSession,
    date_from: date,
) -> dict[str, Any]:
    since_dt = datetime.combine(date_from, datetime.min.time())

    campaigns = list((await db.execute(select(Campaign))).scalars().all())
    inboxes = list((await db.execute(select(Inbox))).scalars().all())

    # Leads per campaign
    cl_rows = (
        await db.execute(
            select(CampaignLead.campaign_id, func.count(CampaignLead.id))
            .group_by(CampaignLead.campaign_id)
        )
    ).all()
    leads_by_camp = {int(cid): int(cnt) for cid, cnt in cl_rows if cid is not None}

    # Sent emails in period per campaign and per inbox
    sent_camp_rows = (
        await db.execute(
            select(EmailLog.campaign_id, func.count(EmailLog.id))
            .where(EmailLog.sent_at >= since_dt)
            .group_by(EmailLog.campaign_id)
        )
    ).all()
    sent_by_camp = {int(cid): int(cnt) for cid, cnt in sent_camp_rows if cid is not None}

    sent_inbox_rows = (
        await db.execute(
            select(EmailLog.inbox_id, func.count(EmailLog.id))
            .where(EmailLog.sent_at >= since_dt)
            .group_by(EmailLog.inbox_id)
        )
    ).all()
    sent_by_inbox = {int(iid): int(cnt) for iid, cnt in sent_inbox_rows if iid is not None}

    # Daily sent
    email_logs_period = list(
        (
            await db.execute(
                select(EmailLog.sent_at).where(EmailLog.sent_at >= since_dt)
            )
        ).scalars().all()
    )
    daily_buckets: dict[str, dict[str, int]] = {}
    for dt_val in email_logs_period:
        d = _iso_date_only(dt_val)
        if d:
            daily_buckets.setdefault(d, {"sent": 0, "replied": 0, "bounced": 0})
            daily_buckets[d]["sent"] += 1

    # Bounces in period
    bounces_period = list(
        (
            await db.execute(
                select(BounceEvent).where(BounceEvent.created_at >= since_dt)
            )
        ).scalars().all()
    )
    bounces_by_inbox: dict[int, int] = {}
    for b in bounces_period:
        if b.inbox_id is not None:
            bounces_by_inbox[int(b.inbox_id)] = bounces_by_inbox.get(int(b.inbox_id), 0) + 1
        d = _iso_date_only(b.created_at)
        if d:
            daily_buckets.setdefault(d, {"sent": 0, "replied": 0, "bounced": 0})
            daily_buckets[d]["bounced"] += 1

    total_bounced = len(bounces_period)

    # Replies in period
    replies_period = list(
        (
            await db.execute(
                select(ReplyInbox).where(
                    (ReplyInbox.received_at >= since_dt) | (ReplyInbox.created_at >= since_dt)
                )
            )
        ).scalars().all()
    )
    replies_by_camp: dict[int, int] = {}
    positive_by_camp: dict[int, int] = {}
    for r in replies_period:
        if r.status == "auto":
            continue
        cid = int(r.campaign_id)
        replies_by_camp[cid] = replies_by_camp.get(cid, 0) + 1
        if r.is_positive is True:
            positive_by_camp[cid] = positive_by_camp.get(cid, 0) + 1
        d = _iso_date_only(r.received_at or r.created_at)
        if d:
            daily_buckets.setdefault(d, {"sent": 0, "replied": 0, "bounced": 0})
            daily_buckets[d]["replied"] += 1

    # All-time unclassified real replies (important operational alert!)
    unclassified_replies = int(
        (
            await db.execute(
                select(func.count(ReplyInbox.id)).where(
                    ReplyInbox.status != "auto",
                    ReplyInbox.status != "erledigt",
                    (ReplyInbox.classification == "unklassifiziert_echt")
                    | (ReplyInbox.is_positive.is_(None)),
                )
            )
        ).scalar_one()
        or 0
    )

    # CRM leads from Quickly
    crm_rows = (
        await db.execute(
            select(CrmLead.campaign_id, func.count(CrmLead.id)).group_by(CrmLead.campaign_id)
        )
    ).all()
    crm_by_camp = {int(cid): int(cnt) for cid, cnt in crm_rows if cid is not None}

    blocklist_count = int(
        (await db.execute(select(func.count(BlocklistEntry.id)))).scalar_one() or 0
    )

    # Inbox health alerts
    auto_paused_inboxes: list[dict[str, Any]] = []
    high_bounce_inboxes: list[dict[str, Any]] = []
    for inb in inboxes:
        s_cnt = sent_by_inbox.get(inb.id, 0)
        b_cnt = bounces_by_inbox.get(inb.id, 0)
        b_rate = round((b_cnt / s_cnt) * 100.0, 2) if s_cnt > 0 else 0.0
        if inb.auto_paused_at is not None:
            auto_paused_inboxes.append(
                {
                    "email": inb.email,
                    "provider": inb.provider,
                    "reason": inb.auto_pause_reason or "Bounce > 3%",
                    "bounce_rate_pct": b_rate,
                }
            )
        elif s_cnt >= 10 and b_rate > 3.0:
            high_bounce_inboxes.append(
                {
                    "email": inb.email,
                    "provider": inb.provider,
                    "sent": s_cnt,
                    "bounced": b_cnt,
                    "bounce_rate_pct": b_rate,
                }
            )

    camp_breakdown: list[dict[str, Any]] = []
    total_leads = 0
    total_sent = 0
    total_replied = 0
    total_positive = 0
    total_crm = 0

    for c in campaigns:
        c_leads = leads_by_camp.get(c.id, 0)
        c_sent = sent_by_camp.get(c.id, 0)
        c_rep = replies_by_camp.get(c.id, 0)
        c_pos = positive_by_camp.get(c.id, 0)
        c_crm = crm_by_camp.get(c.id, 0)
        total_leads += c_leads
        total_sent += c_sent
        total_replied += c_rep
        total_positive += c_pos
        total_crm += c_crm
        camp_breakdown.append(
            {
                "channel": "quickly",
                "campaign_id": c.id,
                "campaign": c.name,
                "status": "paused" if c.paused else "active",
                "leads": c_leads,
                "sent": c_sent,
                "delivered": c_sent,
                "bounced": 0,
                "replied": c_rep,
                "positive": c_pos,
                "crm_converted": c_crm,
                "reply_rate_pct": _rate_pct(c_rep, c_sent),
            }
        )

    total_delivered = max(0, total_sent - total_bounced)
    daily_series = [
        {"date": d, **daily_buckets[d]} for d in sorted(daily_buckets.keys())
    ]

    return {
        "campaigns": camp_breakdown,
        "daily": daily_series,
        "auto_paused_inboxes": auto_paused_inboxes,
        "high_bounce_inboxes": high_bounce_inboxes,
        "unclassified_replies": unclassified_replies,
        "blocklist_count": blocklist_count,
        "totals": {
            "leads": total_leads,
            "sent": total_sent,
            "bounced": total_bounced,
            "delivered": total_delivered,
            "replied": total_replied,
            "positive": total_positive,
            "crm_converted": total_crm,
        },
    }


async def get_outreach_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
    channel: str = "all",
    campaign_id: Optional[int] = None,
) -> dict[str, Any]:
    """Outreach cockpit: Leads -> Sent -> Delivered -> Replied -> Positive -> CRM/Deal."""
    period_key, _days, date_from, _date_to = _resolve_period(period)
    ch_filter = (channel or "all").strip().lower()
    cache_key = f"outreach:{period_key}:{ch_filter}:{campaign_id or 'all'}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    alerts: list[dict[str, str]] = []
    gaps: list[dict[str, str]] = []
    breakdown: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = []

    # Always inspect local Quickly for operational inbox/reply alerts
    quickly_live = await _fetch_quickly_outreach_live(db, date_from)

    # 1. Try schema-first `cockpit.outreach_daily`
    cockpit_rows = await _query_cockpit_table(
        db,
        """
        SELECT channel, campaign_key, day, leads_added, sent, delivered,
               bounced, replied, positive_replies, crm_converted, deals_won
        FROM cockpit.outreach_daily
        WHERE day >= :date_from
        ORDER BY day ASC
        """,
        {"date_from": date_from},
    )

    use_cockpit = bool(cockpit_rows)

    total_leads = 0
    total_sent = 0
    total_delivered = 0
    total_bounced = 0
    total_replied = 0
    total_positive = 0
    total_crm = 0

    if use_cockpit and cockpit_rows:
        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        daily_map: dict[str, dict[str, int]] = {}
        for row in cockpit_rows:
            ch = str(row.get("channel") or "unknown").lower()
            if ch_filter != "all" and ch != ch_filter:
                continue
            ck = str(row.get("campaign_key") or ch)
            leads = _safe_int(row.get("leads_added"))
            sent = _safe_int(row.get("sent"))
            delivered = _safe_int(row.get("delivered"), max(0, sent - _safe_int(row.get("bounced"))))
            bounced = _safe_int(row.get("bounced"))
            replied = _safe_int(row.get("replied"))
            positive = _safe_int(row.get("positive_replies"))
            crm_conv = _safe_int(row.get("crm_converted")) + _safe_int(row.get("deals_won"))

            total_leads += leads
            total_sent += sent
            total_delivered += delivered
            total_bounced += bounced
            total_replied += replied
            total_positive += positive
            total_crm += crm_conv

            agg = by_key.setdefault(
                (ch, ck),
                {
                    "channel": ch,
                    "campaign": ck,
                    "status": "active",
                    "leads": 0,
                    "sent": 0,
                    "delivered": 0,
                    "bounced": 0,
                    "replied": 0,
                    "positive": 0,
                    "crm_converted": 0,
                },
            )
            agg["leads"] += leads
            agg["sent"] += sent
            agg["delivered"] += delivered
            agg["bounced"] += bounced
            agg["replied"] += replied
            agg["positive"] += positive
            agg["crm_converted"] += crm_conv

            d = _iso_date_only(row.get("day"))
            if d:
                dm = daily_map.setdefault(d, {"sent": 0, "replied": 0, "bounced": 0})
                dm["sent"] += sent
                dm["replied"] += replied
                dm["bounced"] += bounced

        for item in by_key.values():
            item["reply_rate_pct"] = _rate_pct(item["replied"], item["delivered"])
            breakdown.append(item)
        breakdown.sort(key=lambda x: x["sent"], reverse=True)
        series = [{"date": d, **daily_map[d]} for d in sorted(daily_map.keys())]
    else:
        # 2. Live fallback: Quickly + Supabase NanoBanana `profilfoto_lab_get_outreach_stats`
        if ch_filter in ("all", "quickly"):
            q_camps = quickly_live["campaigns"]
            if campaign_id is not None:
                q_camps = [c for c in q_camps if c.get("campaign_id") == campaign_id]
            breakdown.extend(q_camps)
            if campaign_id is not None:
                total_leads += sum(c["leads"] for c in q_camps)
                total_sent += sum(c["sent"] for c in q_camps)
                total_delivered += sum(c["delivered"] for c in q_camps)
                total_replied += sum(c["replied"] for c in q_camps)
                total_positive += sum(c["positive"] for c in q_camps)
                total_crm += sum(c["crm_converted"] for c in q_camps)
            else:
                qt = quickly_live["totals"]
                total_leads += qt["leads"]
                total_sent += qt["sent"]
                total_bounced += qt["bounced"]
                total_delivered += qt["delivered"]
                total_replied += qt["replied"]
                total_positive += qt["positive"]
                total_crm += qt["crm_converted"]
            series = list(quickly_live["daily"])

        if ch_filter != "quickly" and campaign_id is None:
            try:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
                    stats_res, crm_funnel_res = await asyncio.gather(
                        _sb_rpc(client, "CRM", "profilfoto_lab_get_outreach_stats"),
                        _sb_rpc(client, "CRM", "profilfoto_lab_get_crm_funnel"),
                        return_exceptions=True,
                    )
                if isinstance(stats_res, BaseException):
                    gaps.append(
                        _gap(
                            "IG/LinkedIn Outreach-Stats",
                            f"NanoBanana nicht erreichbar ({_sanitize_error(stats_res)})",
                            "CRM_SUPABASE_URL / CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                        )
                    )
                elif isinstance(stats_res, list):
                    crm_map: dict[str, dict[str, Any]] = {}
                    if isinstance(crm_funnel_res, list):
                        for cr in crm_funnel_res:
                            key = str(cr.get("channel") or cr.get("segment") or "").lower()
                            if key:
                                crm_map[key] = cr

                    today_d = _berlin_today()
                    for row in stats_res:
                        ch_name = str(row.get("channel") or row.get("kanal") or "social").lower()
                        if ch_filter != "all" and ch_name != ch_filter:
                            continue
                        leads = _safe_int(row.get("leads_researched") or row.get("leads") or row.get("pool"))
                        sent = _safe_int(row.get("dms_sent") or row.get("sent"))
                        replied = _safe_int(row.get("replies") or row.get("replied"))
                        positive = _safe_int(row.get("positive_replies") or row.get("positive"))
                        cr = crm_map.get(ch_name, {})
                        crm_conv = _safe_int(
                            row.get("warm_hot") or cr.get("warm_hot") or cr.get("deals")
                        )

                        total_leads += leads
                        total_sent += sent
                        total_delivered += sent
                        total_replied += replied
                        total_positive += positive
                        total_crm += crm_conv

                        breakdown.append(
                            {
                                "channel": ch_name,
                                "campaign": str(row.get("label") or ch_name),
                                "status": "active",
                                "leads": leads,
                                "sent": sent,
                                "delivered": sent,
                                "bounced": 0,
                                "replied": replied,
                                "positive": positive,
                                "crm_converted": crm_conv,
                                "reply_rate_pct": _rate_pct(replied, sent),
                            }
                        )

                        synced_d = _iso_date_only(row.get("updated_at") or row.get("last_sync"))
                        if synced_d:
                            try:
                                age_days = (today_d - date.fromisoformat(synced_d)).days
                                if age_days > 7:
                                    alerts.append(
                                        _alert(
                                            "warn",
                                            f"Veralteter Outreach-Feed: {ch_name}",
                                            f"Letzter Sync am {synced_d} ({age_days} Tage alt).",
                                        )
                                    )
                            except ValueError:
                                pass
            except Exception as exc:
                gaps.append(
                    _gap(
                        "IG/LinkedIn Outreach",
                        f"Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                        "NanoBanana-Verbindung prüfen",
                    )
                )

    # Operational alerts from Quickly
    if quickly_live["auto_paused_inboxes"]:
        emails = ", ".join(i["email"] for i in quickly_live["auto_paused_inboxes"][:5])
        alerts.append(
            _alert(
                "error",
                f"{len(quickly_live['auto_paused_inboxes'])} Postfach/Postfächer auto-pausiert (>3% Bounce)",
                f"Betroffen: {emails}",
            )
        )
    if quickly_live["high_bounce_inboxes"]:
        emails = ", ".join(
            f"{i['email']} ({i['bounce_rate_pct']}%)" for i in quickly_live["high_bounce_inboxes"][:5]
        )
        alerts.append(
            _alert(
                "warn",
                f"{len(quickly_live['high_bounce_inboxes'])} Postfach/Postfächer mit hoher Bounce-Rate (>3%)",
                f"Prüfen: {emails}",
            )
        )
    if quickly_live["unclassified_replies"] > 0:
        alerts.append(
            _alert(
                "warn",
                f"{quickly_live['unclassified_replies']} unklassifizierte echte Antworten",
                "Status `unklassifiziert_echt` in reply_inbox blockiert positive/CRM-Attribution.",
            )
        )

    # Known structural gaps
    if not use_cockpit:
        gaps.append(
            _gap(
                "initiativ-apply / GMX-Versand",
                "Läuft außerhalb von Quickly email_log (nur in blocklist sichtbar)",
                "cockpit_sync.py für cockpit.outreach_daily ausführen",
            )
        )
    if quickly_live["unclassified_replies"] > 0 and total_positive == 0:
        gaps.append(
            _gap(
                "Positive-Reply-Klassifizierung",
                f"{quickly_live['unclassified_replies']} echte Antworten sind unklassifiziert (positive = 0)",
                "Klassifizierung in reply_inbox nachziehen",
            )
        )

    positive_missing = (
        f"{quickly_live['unclassified_replies']} Antworten unklassifiziert"
        if (total_positive == 0 and quickly_live["unclassified_replies"] > 0)
        else None
    )

    funnel_stages = [
        _stage("leads", "Leads", total_leads, parent=None),
        _stage("sent", "Gesendet", total_sent, parent="leads", parent_count=total_leads),
        _stage("delivered", "Zugestellt", total_delivered, parent="sent", parent_count=total_sent),
        _stage("replied", "Antwort", total_replied, parent="delivered", parent_count=total_delivered),
        _stage(
            "positive",
            "Positiv",
            total_positive,
            parent="replied",
            parent_count=total_replied,
            missing_reason=positive_missing,
        ),
        _stage("crm_deal", "CRM / Deal", total_crm, parent="positive", parent_count=total_positive or total_replied),
    ]

    result = {
        "area": "outreach",
        "period": period_key,
        "updated_at": _now_iso(),
        "kpis": [
            _kpi("sent", "Gesendet", total_sent, "count"),
            _kpi("reply_rate", "Antwortquote", _rate_pct(total_replied, total_delivered), "pct"),
            _kpi("positive_replies", "Positive Antworten", total_positive, "count"),
            _kpi("bounce_rate", "Bounce-Rate", _rate_pct(total_bounced, total_sent), "pct"),
            _kpi("auto_paused_inboxes", "Auto-pausierte Postfächer", len(quickly_live["auto_paused_inboxes"]), "count"),
        ],
        "funnel": {
            "title": "Outreach-Trichter",
            "stages": funnel_stages,
        },
        "series": series,
        "breakdown": breakdown,
        "alerts": alerts,
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 2. SEO & GEO ─────────────────────────────────────────────────────────────

CLIENT_SEO_DOMAINS: frozenset[str] = frozenset(
    {
        "bernsteincafe.de",
        "apaydin-automobile.de",
        "apexx-bau.de",
        "sanper.de",
    }
)


def _matches_seo_domain_filter(domain_name: str, dom_filter: str) -> bool:
    if dom_filter == "all":
        return True
    if dom_filter == "own":
        return domain_name not in CLIENT_SEO_DOMAINS
    if dom_filter == "client":
        return domain_name in CLIENT_SEO_DOMAINS
    return domain_name == dom_filter


async def get_seo_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
    domain: str = "all",
) -> dict[str, Any]:
    """SEO & GEO cockpit: Indexed -> Impressions -> Clicks -> Top-10/Avg-Pos -> GEO-Citations."""
    period_key, days, date_from, _date_to = _resolve_period(period)
    dom_filter = (domain or "all").strip().lower()
    cache_key = f"seo:{period_key}:{dom_filter}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    alerts: list[dict[str, str]] = []
    gaps: list[dict[str, str]] = []

    prev_from = date_from - timedelta(days=days)

    # 1. Try schema-first `cockpit.seo_daily` + `cockpit.seo_pages`
    cockpit_daily = await _query_cockpit_table(
        db,
        """
        SELECT domain, day, clicks, impressions, ctr, avg_position, geo_citations, pages_built
        FROM cockpit.seo_daily
        WHERE day >= :prev_from
        ORDER BY day ASC
        """,
        {"prev_from": prev_from},
    )
    cockpit_pages = await _query_cockpit_table(
        db,
        """
        SELECT domain, COUNT(*) AS total_pages,
               SUM(CASE WHEN status = 'indexed' OR status = 'PASS' THEN 1 ELSE 0 END) AS indexed_pages,
               SUM(CASE WHEN position_28d IS NOT NULL AND position_28d <= 10 THEN 1 ELSE 0 END) AS top10_pages
        FROM cockpit.seo_pages
        GROUP BY domain
        """,
    )

    daily_rows: list[dict[str, Any]] = []
    extras_by_domain: dict[str, dict[str, Any]] = {}
    indexed_count: Optional[int] = None
    top10_count: Optional[int] = None

    if cockpit_daily:
        daily_rows = cockpit_daily
        if cockpit_pages:
            idx_sum = 0
            t10_sum = 0
            for p in cockpit_pages:
                dname = str(p.get("domain") or "").lower()
                if not _matches_seo_domain_filter(dname, dom_filter):
                    continue
                idx_sum += _safe_int(p.get("indexed_pages"))
                t10_sum += _safe_int(p.get("top10_pages"))
            indexed_count = idx_sum
            top10_count = t10_sum
    else:
        # 2. Live fallback: Supabase NanoBanana RPCs
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
                seo_daily_res, seo_extras_res, idx_res = await asyncio.gather(
                    _sb_rpc(client, "CRM", "profilfoto_lab_get_seo_daily", {"p_days": min(days * 2, 180)}),
                    _sb_rpc(client, "CRM", "profilfoto_lab_get_seo_extras"),
                    _sb_get(
                        client,
                        "CRM",
                        "gsc_url_index_status",
                        {"select": "domain,verdict", "limit": "5000"},
                        schema="public",
                    ),
                    return_exceptions=True,
                )
            if isinstance(seo_daily_res, BaseException):
                gaps.append(
                    _gap(
                        "GSC Tagesdaten",
                        f"NanoBanana SEO-RPC nicht erreichbar ({_sanitize_error(seo_daily_res)})",
                        "CRM_SUPABASE_URL / CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                    )
                )
            elif isinstance(seo_daily_res, list):
                daily_rows = seo_daily_res

            if not isinstance(seo_extras_res, BaseException) and isinstance(seo_extras_res, list):
                for ex in seo_extras_res:
                    dname = str(ex.get("domain") or ex.get("site") or "").strip().lower()
                    if dname:
                        extras_by_domain[dname] = ex
            elif isinstance(seo_extras_res, BaseException):
                gaps.append(
                    _gap(
                        "GEO-Citations & pages_built",
                        f"profilfoto_lab_get_seo_extras fehlgeschlagen ({_sanitize_error(seo_extras_res)})",
                        "RPC und Bing/GEO-Feed prüfen",
                    )
                )

            if not isinstance(idx_res, BaseException) and isinstance(idx_res, list) and idx_res:
                idx_c = 0
                for row in idx_res:
                    dname = str(row.get("domain") or "").strip().lower()
                    if not _matches_seo_domain_filter(dname, dom_filter):
                        continue
                    if str(row.get("verdict") or "").upper() in ("PASS", "INDEXED"):
                        idx_c += 1
                indexed_count = idx_c
        except Exception as exc:
            gaps.append(
                _gap(
                    "SEO-Datenquelle",
                    f"Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                    "NanoBanana-Verbindung prüfen",
                )
            )

    # Aggregate current vs previous window by domain and by day
    date_from_str = date_from.isoformat()
    prev_from_str = prev_from.isoformat()

    cur_dom: dict[str, dict[str, Any]] = {}
    prev_dom: dict[str, dict[str, float]] = {}
    series_map: dict[str, dict[str, Any]] = {}

    for row in daily_rows:
        dname = str(row.get("domain") or row.get("site") or "").strip().lower()
        if not dname:
            continue
        if not _matches_seo_domain_filter(dname, dom_filter):
            continue
        day_s = _iso_date_only(row.get("day") or row.get("date"))
        if not day_s or day_s < prev_from_str:
            continue

        clicks = _safe_int(row.get("clicks"))
        impr = _safe_int(row.get("impressions"))
        pos = _safe_float(row.get("avg_position") or row.get("position"))
        geo = _safe_int(row.get("geo_citations"))
        built = _safe_int(row.get("pages_built"))

        if day_s >= date_from_str:
            agg = cur_dom.setdefault(
                dname,
                {
                    "clicks": 0,
                    "impressions": 0,
                    "pos_weighted": 0.0,
                    "pos_weight": 0,
                    "geo_citations": 0,
                    "pages_built": 0,
                },
            )
            agg["clicks"] += clicks
            agg["impressions"] += impr
            if pos > 0:
                w = max(1, impr)
                agg["pos_weighted"] += pos * w
                agg["pos_weight"] += w
            agg["geo_citations"] += geo
            agg["pages_built"] = max(agg["pages_built"], built)

            sm = series_map.setdefault(
                day_s,
                {"clicks": 0, "impressions": 0, "pos_weighted": 0.0, "pos_weight": 0, "geo_citations": 0},
            )
            sm["clicks"] += clicks
            sm["impressions"] += impr
            if pos > 0:
                w = max(1, impr)
                sm["pos_weighted"] += pos * w
                sm["pos_weight"] += w
            sm["geo_citations"] += geo
        else:
            pagg = prev_dom.setdefault(dname, {"clicks": 0.0, "impressions": 0.0})
            pagg["clicks"] += clicks
            pagg["impressions"] += impr

    # Merge extras (geo_citations, pages_built) if present
    for dname, ex in extras_by_domain.items():
        if not _matches_seo_domain_filter(dname, dom_filter):
            continue
        agg = cur_dom.setdefault(
            dname,
            {
                "clicks": 0,
                "impressions": 0,
                "pos_weighted": 0.0,
                "pos_weight": 0,
                "geo_citations": 0,
                "pages_built": 0,
            },
        )
        if agg["geo_citations"] == 0:
            agg["geo_citations"] = _safe_int(
                ex.get("geo_citations") or ex.get("citations_28d") or ex.get("copilot_citations")
            )
        if agg["pages_built"] == 0:
            agg["pages_built"] = _safe_int(ex.get("pages_built"))

    breakdown: list[dict[str, Any]] = []
    total_clicks = 0
    total_impressions = 0
    total_prev_clicks = 0.0
    total_prev_impressions = 0.0
    total_pos_weighted = 0.0
    total_pos_weight = 0
    total_geo = 0
    total_pages_built = 0
    domains_top10 = 0
    zero_pages_built_domains = 0
    seg_totals: dict[str, dict[str, int]] = {
        "own": {"domains": 0, "clicks": 0, "impressions": 0, "geo_citations": 0, "pages_built": 0},
        "client": {"domains": 0, "clicks": 0, "impressions": 0, "geo_citations": 0, "pages_built": 0},
    }

    for dname, agg in cur_dom.items():
        clicks = agg["clicks"]
        impr = agg["impressions"]
        avg_pos = round(agg["pos_weighted"] / agg["pos_weight"], 2) if agg["pos_weight"] > 0 else None
        prev_c = prev_dom.get(dname, {}).get("clicks", 0.0)
        prev_i = prev_dom.get(dname, {}).get("impressions", 0.0)
        c_delta = _delta_pct(clicks, prev_c)
        is_client = dname in CLIENT_SEO_DOMAINS
        domain_type = "client" if is_client else "own"

        trend = "stable"
        if c_delta is not None:
            if c_delta >= 15.0:
                trend = "winner"
            elif c_delta <= -15.0:
                trend = "loser"

        if avg_pos is not None and avg_pos <= 10.0:
            domains_top10 += 1
        if agg["pages_built"] == 0 and (clicks > 0 or impr > 0 or agg["geo_citations"] > 0):
            zero_pages_built_domains += 1

        total_clicks += clicks
        total_impressions += impr
        total_prev_clicks += prev_c
        total_prev_impressions += prev_i
        total_pos_weighted += agg["pos_weighted"]
        total_pos_weight += agg["pos_weight"]
        total_geo += agg["geo_citations"]
        total_pages_built += agg["pages_built"]

        st = seg_totals[domain_type]
        st["domains"] += 1
        st["clicks"] += clicks
        st["impressions"] += impr
        st["geo_citations"] += agg["geo_citations"]
        st["pages_built"] += agg["pages_built"]

        breakdown.append(
            {
                "domain": dname,
                "domain_type": domain_type,
                "is_client": is_client,
                "clicks": clicks,
                "impressions": impr,
                "ctr_pct": _rate_pct(clicks, impr),
                "avg_position": avg_pos,
                "clicks_delta_pct": c_delta,
                "geo_citations": agg["geo_citations"],
                "pages_built": agg["pages_built"],
                "trend": trend,
            }
        )

    breakdown.sort(key=lambda x: x["clicks"], reverse=True)

    # Alerts for big losers
    losers = [b for b in breakdown if (b["clicks_delta_pct"] or 0) <= -25.0 and b["clicks"] >= 10]
    if losers:
        names = ", ".join(f"{b['domain']} ({b['clicks_delta_pct']}%)" for b in losers[:4])
        alerts.append(
            _alert("warn", f"{len(losers)} Domain(s) mit Klick-Rückgang (>=25%)", f"Verlierer: {names}")
        )

    if zero_pages_built_domains > 0 and len(breakdown) > 0:
        gaps.append(
            _gap(
                "pages_built je Domain",
                f"{zero_pages_built_domains} von {len(breakdown)} Domains melden pages_built = 0",
                "Seiten-Inventare über cockpit_sync.py in cockpit.seo_daily zusammenführen",
            )
        )

    overall_avg_pos = (
        round(total_pos_weighted / total_pos_weight, 2) if total_pos_weight > 0 else None
    )
    effective_top10 = top10_count if top10_count is not None else domains_top10

    series = [
        {
            "date": d,
            "clicks": v["clicks"],
            "impressions": v["impressions"],
            "ctr_pct": _rate_pct(v["clicks"], v["impressions"]) or 0.0,
            "avg_position": round(v["pos_weighted"] / v["pos_weight"], 2) if v["pos_weight"] > 0 else None,
            "geo_citations": v["geo_citations"],
        }
        for d, v in sorted(series_map.items())
    ]

    funnel_stages = [
        _stage("impressions", "Impressionen", total_impressions, parent=None),
        _stage("clicks", "GSC Klicks", total_clicks, parent="impressions", parent_count=total_impressions),
        _stage(
            "geo_citations",
            "GEO / KI-Citations",
            total_geo,
            parent="impressions",
            parent_count=total_impressions,
            missing_reason=None if total_geo > 0 else "GEO-Citations noch nicht befüllt",
        ),
    ]

    result = {
        "area": "seo",
        "period": period_key,
        "updated_at": _now_iso(),
        "kpis": [
            _kpi("clicks", "GSC Klicks", total_clicks, "count", _delta_pct(total_clicks, total_prev_clicks)),
            _kpi(
                "impressions",
                "Impressionen",
                total_impressions,
                "count",
                _delta_pct(total_impressions, total_prev_impressions),
            ),
            _kpi("ctr", "CTR", _rate_pct(total_clicks, total_impressions), "pct"),
            _kpi("avg_position", "Ø Position", overall_avg_pos, "pos"),
            _kpi("geo_citations", "GEO Citations", total_geo, "count"),
            _kpi("pages_built", "Gebaute Seiten", total_pages_built, "count"),
        ],
        "funnel": {
            "title": "SEO & GEO Trichter",
            "stages": funnel_stages,
        },
        "series": series,
        "breakdown": breakdown,
        "segments": {
            seg_key: {
                **seg_val,
                "ctr_pct": _rate_pct(seg_val["clicks"], seg_val["impressions"]),
            }
            for seg_key, seg_val in seg_totals.items()
        },
        "alerts": alerts,
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 3. RETENTION & CONTENT ───────────────────────────────────────────────────

def _extract_piece_key(raw_id: Any, brand: str) -> str:
    s = str(raw_id or "").strip()
    if not s:
        return f"{brand.upper()}-UNKNOWN"
    for suffix in ("-IG", "-TT", "-YT", "-FB", "-FILM", "-SLIDE"):
        if s.upper().endswith(suffix):
            s = s[: -len(suffix)]
    return s


def _extract_yt_id(
    platform: str,
    external_id: Any = None,
    source_url: Any = None,
    metadata: Any = None,
) -> Optional[str]:
    """Extract a validated YouTube video ID from metadata, URL, or external_id."""
    if isinstance(metadata, dict):
        vid = str(metadata.get("video_id") or "").strip()
        if vid and _THUMB_YT_RE.fullmatch(vid):
            return vid
    for url_val in (source_url,):
        if url_val:
            m = _YT_URL_RE.search(str(url_val))
            if m and _THUMB_YT_RE.fullmatch(m.group(1)):
                return m.group(1)
    if platform == "yt" and external_id:
        ext = str(external_id).strip()
        if _THUMB_YT_RE.fullmatch(ext):
            return ext
    return None


def _extract_hook_text(row: dict[str, Any]) -> Optional[str]:
    """Extract concise hook text from explicit fields, metadata, or first script line."""
    for key in ("hook_text", "hook_overlay"):
        val = row.get(key)
        if val and str(val).strip():
            return str(val).strip()[:200]
    meta = row.get("metadata")
    if isinstance(meta, dict):
        for key in ("hook_text", "hook_overlay", "title"):
            val = meta.get(key)
            if val and str(val).strip():
                return str(val).strip()[:200]
    script = row.get("script_text") or row.get("skript")
    if script and str(script).strip():
        first_line = next(
            (ln.strip() for ln in str(script).splitlines() if ln.strip()),
            "",
        )
        if first_line:
            return first_line[:200]
    return None


def _build_thumb_url(brand: str, piece_key: str, yt_id: Optional[str] = None) -> Optional[str]:
    """Build the public mini-thumbnail proxy URL if parameters match the strict allowlist."""
    b = (brand or "").strip().lower()
    pk = (piece_key or "").strip()
    if not _THUMB_BRAND_RE.fullmatch(b) or not _THUMB_PIECE_RE.fullmatch(pk) or ".." in pk:
        return None
    params: dict[str, str] = {"brand": b, "piece_key": pk}
    if yt_id and _THUMB_YT_RE.fullmatch(yt_id.strip()):
        params["yt_id"] = yt_id.strip()
    return f"/api/mobile/hub/thumb?{urllib.parse.urlencode(params)}"


def _brand_meta(brand: str, account_handle: Optional[str] = None) -> tuple[str, str]:
    b = _normalize_brand(brand)
    if b in _BRAND_META:
        return _BRAND_META[b]
    label = b.replace("_", " ").replace("-", " ").title() or "Unbekannt"
    if account_handle and str(account_handle).strip():
        h = str(account_handle).strip().lstrip("@")
        return label, f"@{h}"
    return label, f"@{b}"


async def _load_retention_items(
    db: Optional[AsyncSession],
    *,
    date_from: date,
    brand_f: str = "all",
    plat_f: str = "all",
    pk_f: Optional[str] = None,
) -> tuple[list[dict[str, Any]], bool, list[dict[str, str]], dict[tuple[str, str], list[str]], dict[tuple[str, str], str]]:
    """Load retention items from `cockpit.*` (schema-first) or Supabase fallback.

    Returns ``(filtered_items, used_cockpit, gaps, platforms_by_piece, yt_id_by_piece)``.
    """
    gaps: list[dict[str, str]] = []
    raw_items: list[dict[str, Any]] = []

    cockpit_rows = await _query_cockpit_table(
        db,
        """
        SELECT p.piece_key, p.brand, p.platform, p.hook_type, p.script_text,
               p.published_at, p.external_id, p.source_url, p.account_handle, p.metadata,
               s.window_label, s.measured_at,
               s.views, s.likes, s.comments, s.shares, s.saves,
               s.avg_watch_s, s.ret_3s_pct, s.ret_50_pct, s.completion_rate,
               s.skip_rate, s.utm_clicks, s.curve_20
        FROM cockpit.content_pieces p
        JOIN cockpit.content_snapshots s ON s.piece_id = p.id
        WHERE (p.published_at IS NULL OR p.published_at >= :date_from)
        ORDER BY s.views DESC
        LIMIT 5000
        """,
        {"date_from": date_from},
    )

    used_cockpit = bool(cockpit_rows)

    if cockpit_rows:
        # Deduplicate multi-window snapshots per (brand, piece_key, platform), preferring latest > 28d > 7d > 72h > 24h
        _win_rank = {"latest": 5, "28d": 4, "7d": 3, "72h": 2, "24h": 1}
        best_rows: dict[tuple[str, str, str], tuple[int, str, dict[str, Any]]] = {}
        for r in cockpit_rows:
            b = _normalize_brand(r.get("brand"))
            pk = str(r.get("piece_key") or "")
            pl = str(r.get("platform") or "").lower()
            w_rank = _win_rank.get(str(r.get("window_label") or "latest").lower(), 0)
            m_at = str(r.get("measured_at") or "")
            dedup_key = (b, pk.lower(), pl)
            prev = best_rows.get(dedup_key)
            if prev is None or (w_rank, m_at) > (prev[0], prev[1]):
                best_rows[dedup_key] = (w_rank, m_at, r)

        for _rank, _mat, r in best_rows.values():
            b = _normalize_brand(r.get("brand"))
            pl = str(r.get("platform") or "").lower()
            pk = str(r.get("piece_key") or "")
            if brand_f != "all" and b != brand_f:
                continue
            curve = normalize_curve_20(r.get("curve_20"))
            ret_3s = r.get("ret_3s_pct")
            if ret_3s is None and len(curve) >= 2:
                ret_3s = curve[1]
            ret_50 = r.get("ret_50_pct")
            if ret_50 is None and len(curve) >= 10:
                ret_50 = curve[9]
            comp = r.get("completion_rate")
            if comp is None and len(curve) == 20:
                comp = curve[-1]
            yt_id = _extract_yt_id(
                pl,
                external_id=r.get("external_id"),
                source_url=r.get("source_url") or r.get("platform_url"),
                metadata=r.get("metadata"),
            )
            raw_items.append(
                {
                    "piece_key": pk,
                    "brand": b,
                    "platform": pl,
                    "views": _safe_int(r.get("views")),
                    "likes": _safe_int(r.get("likes")) if r.get("likes") is not None else None,
                    "comments": _safe_int(r.get("comments")) if r.get("comments") is not None else None,
                    "shares": _safe_int(r.get("shares")) if r.get("shares") is not None else None,
                    "saves": _safe_int(r.get("saves")) if r.get("saves") is not None else None,
                    "ret_3s_pct": _clamp_pct_100(ret_3s),
                    "ret_50_pct": _clamp_pct_100(ret_50),
                    "completion_rate": _clamp_pct_100(comp),
                    "avg_watch_s": round(_safe_float(r.get("avg_watch_s")), 2)
                    if r.get("avg_watch_s") is not None
                    else None,
                    "utm_clicks": _safe_int(r.get("utm_clicks")),
                    "hook_type": r.get("hook_type") or None,
                    "hook_text": _extract_hook_text(r),
                    "script_text": str(r.get("script_text")).strip() if r.get("script_text") else None,
                    "published_at": _iso_date_only(r.get("published_at")),
                    "account_handle": r.get("account_handle") or None,
                    "yt_id": yt_id,
                    "curve_20": curve,
                }
            )
    else:
        # 2. Live fallback: Supabase NanoBanana Reel RPCs + `claw.yt_video_stats`
        brand_rpcs = [
            ("profilfoto", "profilfoto_lab_get_reels"),
            ("autohaus", "profilfoto_lab_get_autohaus_reels"),
            ("kiauto", "profilfoto_lab_get_kiauto_reels"),
        ]
        selected_rpcs = [
            (b, fn) for b, fn in brand_rpcs if brand_f in ("all", b)
        ]
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
                tasks = [_sb_rpc(client, "CRM", fn) for _b, fn in selected_rpcs]
                yt_coro = (
                    _sb_get(
                        client,
                        "CRM",
                        "yt_video_stats",
                        {
                            "select": "video_id,channel,piece_key,views,avg_view_duration_s,kurve,measured_at",
                            "order": "measured_at.desc",
                            "limit": "200",
                        },
                        schema="claw",
                    )
                    if plat_f in ("all", "yt", "youtube")
                    else None
                )
                if yt_coro is not None:
                    tasks.append(yt_coro)
                results = await asyncio.gather(*tasks, return_exceptions=True)

            date_from_str = date_from.isoformat()
            rpc_results = results[: len(selected_rpcs)]
            for (b_name, _fn), res in zip(selected_rpcs, rpc_results):
                if isinstance(res, BaseException):
                    gaps.append(
                        _gap(
                            f"Reels ({b_name})",
                            f"NanoBanana RPC fehlgeschlagen ({_sanitize_error(res)})",
                            "CRM_SUPABASE_URL / CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                        )
                    )
                    continue
                if not isinstance(res, list):
                    continue
                for r in res:
                    pub = _iso_date_only(r.get("published_at") or r.get("posted_at") or r.get("created_at"))
                    if pub and pub < date_from_str:
                        continue
                    pl = str(r.get("platform") or "ig").lower()
                    if pl == "instagram":
                        pl = "ig"
                    elif pl == "tiktok":
                        pl = "tt"
                    elif pl == "youtube":
                        pl = "yt"
                    pk = _extract_piece_key(
                        r.get("piece_key") or r.get("code") or r.get("reel_id") or r.get("id"),
                        b_name,
                    )
                    curve = normalize_curve_20(r.get("retention_curve") or r.get("curve_20"))
                    skip = r.get("skip_rate")
                    ret_3s = r.get("ret_3s_pct")
                    if ret_3s is None and skip is not None:
                        ret_3s = max(0.0, 100.0 - _safe_float(skip))
                    elif ret_3s is None and len(curve) >= 2:
                        ret_3s = curve[1]
                    ret_50 = curve[9] if len(curve) >= 10 else None
                    comp = r.get("completion_rate")
                    if comp is None and len(curve) == 20:
                        comp = curve[-1]
                    yt_id = _extract_yt_id(
                        pl,
                        external_id=r.get("video_id") or r.get("external_id"),
                        source_url=r.get("youtube_url") or r.get("platform_url") or r.get("source_url"),
                    )
                    raw_items.append(
                        {
                            "piece_key": pk,
                            "brand": b_name,
                            "platform": pl,
                            "views": _safe_int(r.get("views") or r.get("ig_views") or r.get("tt_views")),
                            "likes": _safe_int(r.get("likes")) if r.get("likes") is not None else None,
                            "comments": _safe_int(r.get("comments")) if r.get("comments") is not None else None,
                            "shares": _safe_int(r.get("shares")) if r.get("shares") is not None else None,
                            "saves": _safe_int(r.get("saves")) if r.get("saves") is not None else None,
                            "ret_3s_pct": _clamp_pct_100(ret_3s),
                            "ret_50_pct": _clamp_pct_100(ret_50),
                            "completion_rate": _clamp_pct_100(comp),
                            "avg_watch_s": round(_safe_float(r.get("avg_watch_s")), 2)
                            if r.get("avg_watch_s") is not None
                            else None,
                            "utm_clicks": _safe_int(r.get("utm_clicks") or r.get("clicks")),
                            "hook_type": r.get("hook_type") or r.get("hook") or None,
                            "hook_text": _extract_hook_text(r),
                            "script_text": str(r.get("script_text")).strip() if r.get("script_text") else None,
                            "published_at": pub,
                            "account_handle": None,
                            "yt_id": yt_id,
                            "curve_20": curve,
                        }
                    )

            if yt_coro is not None and len(results) > len(selected_rpcs):
                yt_res = results[-1]
                if isinstance(yt_res, list):
                    for r in yt_res:
                        b_name = _normalize_brand(r.get("channel") or "yt")
                        if brand_f != "all" and b_name != brand_f:
                            continue
                        pub = _iso_date_only(r.get("measured_at"))
                        if pub and pub < date_from_str:
                            continue
                        pk = _extract_piece_key(r.get("piece_key") or r.get("video_id"), b_name)
                        curve = normalize_curve_20(r.get("kurve"))
                        yt_id = _extract_yt_id("yt", external_id=r.get("video_id"))
                        raw_items.append(
                            {
                                "piece_key": pk,
                                "brand": b_name,
                                "platform": "yt",
                                "views": _safe_int(r.get("views")),
                                "likes": _safe_int(r.get("likes")) if r.get("likes") is not None else None,
                                "comments": _safe_int(r.get("comments")) if r.get("comments") is not None else None,
                                "shares": None,
                                "saves": None,
                                "ret_3s_pct": _clamp_pct_100(curve[1]) if len(curve) >= 2 else None,
                                "ret_50_pct": _clamp_pct_100(curve[9]) if len(curve) >= 10 else None,
                                "completion_rate": _clamp_pct_100(curve[-1]) if len(curve) == 20 else None,
                                "avg_watch_s": round(_safe_float(r.get("avg_view_duration_s")), 2)
                                if r.get("avg_view_duration_s") is not None
                                else None,
                                "utm_clicks": 0,
                                "hook_type": None,
                                "hook_text": _extract_hook_text(r),
                                "script_text": None,
                                "published_at": pub,
                                "account_handle": None,
                                "yt_id": yt_id,
                                "curve_20": curve,
                            }
                        )
        except Exception as exc:
            gaps.append(
                _gap(
                    "Retention-Daten",
                    f"Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                    "NanoBanana-Verbindung prüfen",
                )
            )

    # Cross-platform index per (brand, piece_key.lower())
    platforms_sets: dict[tuple[str, str], set[str]] = {}
    yt_id_by_piece: dict[tuple[str, str], str] = {}
    for item in raw_items:
        key = (item["brand"], item["piece_key"].lower())
        platforms_sets.setdefault(key, set()).add(item["platform"])
        if item.get("yt_id") and key not in yt_id_by_piece:
            yt_id_by_piece[key] = item["yt_id"]

    platforms_by_piece = {k: sorted(v) for k, v in platforms_sets.items()}

    # Apply platform & piece_key filters
    filtered: list[dict[str, Any]] = []
    for item in raw_items:
        if plat_f != "all" and item["platform"] != plat_f:
            continue
        if pk_f and item["piece_key"].lower() != pk_f:
            continue
        filtered.append(item)

    return filtered, used_cockpit, gaps, platforms_by_piece, yt_id_by_piece


async def get_retention_channels(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
) -> dict[str, Any]:
    """Per-brand channel overview for the 2-step Channel -> Reel picker."""
    period_key, _days, date_from, _date_to = _resolve_period(period)
    cache_key = f"retention_channels:{period_key}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    items, _used_cockpit, _gaps, _platforms_by_piece, _yt_by_piece = await _load_retention_items(
        db,
        date_from=date_from,
        brand_f="all",
        plat_f="all",
        pk_f=None,
    )

    by_brand: dict[str, dict[str, Any]] = {}
    for item in items:
        b = _normalize_brand(item["brand"])
        agg = by_brand.setdefault(
            b,
            {
                "piece_keys": set(),
                "curve_keys": set(),
                "total_views": 0,
                "ret3_weighted": 0.0,
                "ret3_weight": 0,
                "platforms": set(),
                "account_handle": None,
            },
        )
        pk_l = item["piece_key"].lower()
        agg["piece_keys"].add(pk_l)
        if len(item.get("curve_20") or []) == 20:
            agg["curve_keys"].add(pk_l)
        agg["total_views"] += item["views"]
        if item.get("ret_3s_pct") is not None:
            w = max(1, item["views"])
            agg["ret3_weighted"] += float(item["ret_3s_pct"]) * w
            agg["ret3_weight"] += w
        if item.get("platform"):
            agg["platforms"].add(item["platform"])
        if not agg["account_handle"] and item.get("account_handle"):
            agg["account_handle"] = item["account_handle"]

    channels: list[dict[str, Any]] = []
    for b, agg in by_brand.items():
        label, handle = _brand_meta(b, agg["account_handle"])
        avg_ret_3s = (
            min(100.0, round(agg["ret3_weighted"] / agg["ret3_weight"], 1))
            if agg["ret3_weight"] > 0
            else None
        )
        channels.append(
            {
                "brand": b,
                "label": label,
                "handle": handle,
                "reels_count": len(agg["piece_keys"]),
                "curves_count": len(agg["curve_keys"]),
                "total_views": agg["total_views"],
                "avg_ret_3s_pct": avg_ret_3s,
                "platforms": sorted(agg["platforms"]),
            }
        )

    channels.sort(key=lambda c: (c["total_views"], c["reels_count"]), reverse=True)
    result = {"period": period_key, "channels": channels}
    _cache_set(cache_key, result)
    return result


_RETENTION_PLATFORM_ALIASES: dict[str, str] = {
    "instagram": "ig",
    "ig": "ig",
    "tiktok": "tt",
    "tt": "tt",
    "youtube": "yt",
    "yt": "yt",
    "facebook": "fb",
    "fb": "fb",
}


def _parse_retention_platform_filter(platform: str) -> tuple[str, Optional[set[str]]]:
    """Parse single or comma-separated platform filter into `(cache_key, allowed_set)`.

    Returns `("all", None)` when unfiltered or when `'all'` is present.
    """
    raw = (platform or "all").strip().lower()
    if not raw or raw == "all":
        return "all", None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts or "all" in parts:
        return "all", None
    normalized = {_RETENTION_PLATFORM_ALIASES.get(p, p) for p in parts}
    canonical = ",".join(sorted(normalized))
    return canonical, normalized


def _weighted_item_avg(rows: list[dict[str, Any]], field: str) -> Optional[float]:
    w_sum = 0.0
    v_sum = 0
    for row in rows:
        val = row.get(field)
        if val is not None:
            w = max(1, row["views"])
            w_sum += float(val) * w
            v_sum += w
    return round(w_sum / v_sum, 2) if v_sum > 0 else None


def _build_platform_curves(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    curves_by_platform: dict[str, list[list[float]]] = {}
    for row in rows:
        c = row.get("curve_20") or []
        if len(c) == 20:
            curves_by_platform.setdefault(row["platform"], []).append(c)
    out: list[dict[str, Any]] = []
    for pl, c_list in sorted(curves_by_platform.items()):
        avg_curve = [
            round(sum(c[idx] for c in c_list) / len(c_list), 2) for idx in range(20)
        ]
        out.append(
            {
                "platform": pl,
                "sample_size": len(c_list),
                "points": avg_curve,
            }
        )
    return out


def _build_platform_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["platform"], []).append(row)
    summary: list[dict[str, Any]] = []
    for pl, pl_rows in grouped.items():
        summary.append(
            {
                "platform": pl,
                "views": sum(r["views"] for r in pl_rows),
                "reels_count": len(pl_rows),
                "curves_count": sum(1 for r in pl_rows if len(r.get("curve_20") or []) == 20),
                "ret_3s_pct": _weighted_item_avg(pl_rows, "ret_3s_pct"),
                "ret_50_pct": _weighted_item_avg(pl_rows, "ret_50_pct"),
                "completion_rate": _weighted_item_avg(pl_rows, "completion_rate"),
                "avg_watch_s": _weighted_item_avg(pl_rows, "avg_watch_s"),
            }
        )
    summary.sort(key=lambda x: (x["views"], x["curves_count"], x["reels_count"]), reverse=True)
    return summary


def _parse_retention_brand_filter(brand: str) -> tuple[str, Optional[set[str]]]:
    """Parse single or comma-separated brand filter into `(cache_key, allowed_set)`."""
    raw = (brand or "all").strip().lower()
    if not raw or raw == "all":
        return "all", None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts or "all" in parts:
        return "all", None
    normalized = {_normalize_brand(p) for p in parts}
    canonical = ",".join(sorted(normalized))
    return canonical, normalized


def _build_channel_curves(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    curves_by_brand: dict[str, list[list[float]]] = {}
    handle_by_brand: dict[str, Optional[str]] = {}
    for row in rows:
        b = _normalize_brand(row.get("brand"))
        if not handle_by_brand.get(b) and row.get("account_handle"):
            handle_by_brand[b] = row.get("account_handle")
        c = row.get("curve_20") or []
        if len(c) == 20:
            curves_by_brand.setdefault(b, []).append(c)
    out: list[dict[str, Any]] = []
    for b, c_list in sorted(curves_by_brand.items(), key=lambda kv: len(kv[1]), reverse=True):
        label, handle = _brand_meta(b, handle_by_brand.get(b))
        avg_curve = [
            round(sum(c[idx] for c in c_list) / len(c_list), 2) for idx in range(20)
        ]
        out.append(
            {
                "key": b,
                "brand": b,
                "label": handle or label,
                "sample_size": len(c_list),
                "points": avg_curve,
            }
        )
    return out


def _build_channel_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    handle_by_brand: dict[str, Optional[str]] = {}
    for row in rows:
        b = _normalize_brand(row.get("brand"))
        grouped.setdefault(b, []).append(row)
        if not handle_by_brand.get(b) and row.get("account_handle"):
            handle_by_brand[b] = row.get("account_handle")
    summary: list[dict[str, Any]] = []
    for b, b_rows in grouped.items():
        label, handle = _brand_meta(b, handle_by_brand.get(b))
        pkeys = {r["piece_key"].lower() for r in b_rows}
        ckeys = {r["piece_key"].lower() for r in b_rows if len(r.get("curve_20") or []) == 20}
        plats = sorted({r["platform"] for r in b_rows if r.get("platform")})
        summary.append(
            {
                "brand": b,
                "label": label,
                "handle": handle,
                "views": sum(r["views"] for r in b_rows),
                "reels_count": len(pkeys),
                "curves_count": len(ckeys),
                "ret_3s_pct": _weighted_item_avg(b_rows, "ret_3s_pct"),
                "ret_50_pct": _weighted_item_avg(b_rows, "ret_50_pct"),
                "completion_rate": _weighted_item_avg(b_rows, "completion_rate"),
                "avg_watch_s": _weighted_item_avg(b_rows, "avg_watch_s"),
                "platforms": plats,
            }
        )
    summary.sort(key=lambda x: (x["views"], x["curves_count"], x["reels_count"]), reverse=True)
    return summary


async def get_retention_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
    brand: str = "all",
    platform: str = "all",
    piece_key: Optional[str] = None,
) -> dict[str, Any]:
    """Retention cockpit: Views -> 3s-Hold -> 50%-Hold -> Completion -> UTM-Clicks + 20-pt curves."""
    period_key, _days, date_from, _date_to = _resolve_period(period)
    brand_key, brand_set = _parse_retention_brand_filter(brand)
    plat_key, plat_set = _parse_retention_platform_filter(platform)
    pk_f = (piece_key or "").strip().lower() or None
    cache_key = f"retention:{period_key}:{brand_key}:{plat_key}:{pk_f or 'all'}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    alerts: list[dict[str, str]] = []
    # Load all brands & platforms once for this period/piece so both channel & platform overlays stay complete
    base_items, used_cockpit, gaps, platforms_by_piece, yt_id_by_piece = await _load_retention_items(
        db,
        date_from=date_from,
        brand_f="all",
        plat_f="all",
        pk_f=pk_f,
    )

    # Channel curves & summary (respect active platform filter, independent of brand filter)
    plat_filtered_for_channels = (
        base_items if plat_set is None else [i for i in base_items if i["platform"] in plat_set]
    )
    channel_series = _build_channel_curves(plat_filtered_for_channels)
    channel_summary = _build_channel_summary(plat_filtered_for_channels)

    # Platform curves & summary (respect active brand filter, independent of platform filter)
    brand_filtered_for_platforms = (
        base_items if brand_set is None else [i for i in base_items if _normalize_brand(i["brand"]) in brand_set]
    )
    all_series = _build_platform_curves(brand_filtered_for_platforms)
    platform_summary = _build_platform_summary(brand_filtered_for_platforms)

    # Active combined subset (both brand + platform applied)
    items = (
        brand_filtered_for_platforms
        if plat_set is None
        else [i for i in brand_filtered_for_platforms if i["platform"] in plat_set]
    )

    # Aggregate funnel & 20-pt platform curves
    total_views = sum(i["views"] for i in items)
    total_utm = sum(i["utm_clicks"] for i in items)

    avg_3s = _weighted_item_avg(items, "ret_3s_pct")
    avg_50 = _weighted_item_avg(items, "ret_50_pct")
    avg_comp = _weighted_item_avg(items, "completion_rate")
    avg_watch = _weighted_item_avg(items, "avg_watch_s")

    hold_3s_count = round(total_views * (avg_3s / 100.0)) if (avg_3s is not None and total_views > 0) else None
    hold_50_count = round(total_views * (avg_50 / 100.0)) if (avg_50 is not None and total_views > 0) else None
    comp_count = round(total_views * (avg_comp / 100.0)) if (avg_comp is not None and total_views > 0) else None

    # Average 20-point curve per platform (or exact per-platform curve when piece_key is set)
    series = _build_platform_curves(items)

    # Alerts & Gaps
    if avg_3s is not None and avg_3s < 50.0:
        alerts.append(
            _alert(
                "warn",
                f"Niedriger 3s-Hold ({avg_3s}%)",
                "Hook-Überlebensrate liegt unter 50 % — erste 3 Sekunden prüfen.",
            )
        )
    missing_curves = sum(1 for i in items if len(i.get("curve_20") or []) != 20)
    if items and missing_curves > 0:
        gaps.append(
            _gap(
                "Haltekurven-Abdeckung",
                f"{missing_curves} von {len(items)} Reels ohne 20-Punkt-Haltekurve",
                "S21-OCR / YouTube-Kurven über cockpit_sync.py nachziehen",
            )
        )
    if not used_cockpit:
        gaps.append(
            _gap(
                "ki.karte & Kunden-Reels",
                "ki.karte hat keine eigene Reel-Tabelle in Supabase (nur lokale stats-24h.jsonl)",
                "cockpit_sync.py für cockpit.content_pieces ausführen",
            )
        )

    # Include both top-viewed reels AND the 50 most recently uploaded reels so brand-new uploads never get clipped
    by_views = sorted(items, key=lambda x: x["views"], reverse=True)
    by_recent = sorted(items, key=lambda x: str(x.get("published_at") or ""), reverse=True)
    selected_for_breakdown: list[dict[str, Any]] = []
    seen_bd: set[tuple[str, str, str]] = set()
    for src_list, cap in ((by_views, 100), (by_recent, 50)):
        added = 0
        for it in src_list:
            k = (it["brand"], it["piece_key"].lower(), it["platform"])
            if k in seen_bd:
                continue
            seen_bd.add(k)
            selected_for_breakdown.append(it)
            added += 1
            if added >= cap:
                break
    selected_for_breakdown.sort(key=lambda x: x["views"], reverse=True)

    breakdown: list[dict[str, Any]] = []
    for i in selected_for_breakdown:
        pkey_idx = (i["brand"], i["piece_key"].lower())
        yt_id = i.get("yt_id") or yt_id_by_piece.get(pkey_idx)
        curve_20 = i.get("curve_20") or []
        has_curve = len(curve_20) == 20
        breakdown.append(
            {
                "piece_key": i["piece_key"],
                "brand": i["brand"],
                "platform": i["platform"],
                "platforms": platforms_by_piece.get(pkey_idx, [i["platform"]]),
                "views": i["views"],
                "ret_3s_pct": i["ret_3s_pct"],
                "ret_50_pct": i["ret_50_pct"],
                "completion_rate": i["completion_rate"],
                "avg_watch_s": i["avg_watch_s"],
                "utm_clicks": i["utm_clicks"],
                "hook_type": i["hook_type"],
                "hook_text": i.get("hook_text"),
                "published_at": i["published_at"],
                "has_curve": has_curve,
                "curve_20": [round(float(v), 2) for v in curve_20] if has_curve else None,
                "thumb_url": _build_thumb_url(i["brand"], i["piece_key"], yt_id),
            }
        )

    selected_reel: Optional[dict[str, Any]] = None
    if pk_f and items:
        sorted_reel_items = sorted(items, key=lambda x: x["views"], reverse=True)
        lead_item = sorted_reel_items[0]
        pkey_idx = (lead_item["brand"], lead_item["piece_key"].lower())
        best_yt_id = yt_id_by_piece.get(pkey_idx) or next(
            (x.get("yt_id") for x in sorted_reel_items if x.get("yt_id")),
            None,
        )
        best_hook = next((x.get("hook_text") for x in sorted_reel_items if x.get("hook_text")), None)
        best_script = next((x.get("script_text") for x in sorted_reel_items if x.get("script_text")), None)
        best_pub = next((x.get("published_at") for x in sorted_reel_items if x.get("published_at")), None)
        selected_reel = {
            "piece_key": lead_item["piece_key"],
            "brand": lead_item["brand"],
            "thumb_url": _build_thumb_url(lead_item["brand"], lead_item["piece_key"], best_yt_id),
            "hook_text": best_hook,
            "script_text": best_script,
            "published_at": best_pub,
            "platforms_detail": [
                {
                    "platform": x["platform"],
                    "views": x["views"],
                    "likes": x.get("likes"),
                    "comments": x.get("comments"),
                    "shares": x.get("shares"),
                    "saves": x.get("saves"),
                    "avg_watch_s": x.get("avg_watch_s"),
                    "ret_3s_pct": x.get("ret_3s_pct"),
                    "ret_50_pct": x.get("ret_50_pct"),
                    "completion_rate": x.get("completion_rate"),
                    "utm_clicks": x.get("utm_clicks"),
                }
                for x in sorted_reel_items
            ],
        }

    funnel_stages = [
        _stage("views", "Views", total_views, parent=None),
        _stage(
            "hold_3s",
            "3s-Hold",
            hold_3s_count,
            parent="views",
            parent_count=total_views,
            missing_reason=None if hold_3s_count is not None else "Keine 3s-Hold-Werte vorhanden",
        ),
        _stage(
            "hold_50",
            "50%-Hold",
            hold_50_count,
            parent="views",
            parent_count=total_views,
            missing_reason=None if hold_50_count is not None else "Keine 50%-Hold-Kurven vorhanden",
        ),
        _stage(
            "completion",
            "Completion",
            comp_count,
            parent="views",
            parent_count=total_views,
            missing_reason=None if comp_count is not None else "Keine Completion-Daten vorhanden",
        ),
        _stage(
            "utm_clicks",
            "UTM-Klicks",
            total_utm,
            parent="views",
            parent_count=total_views,
            missing_reason=None if total_utm > 0 else "Reel-zu-UTM-Attribution lückenhaft",
        ),
    ]

    result = {
        "area": "retention",
        "period": period_key,
        "updated_at": _now_iso(),
        "kpis": [
            _kpi("views", "Gesamt-Views", total_views, "count"),
            _kpi("ret_3s_pct", "Ø 3s-Hold", avg_3s, "pct"),
            _kpi("ret_50_pct", "Ø 50%-Hold", avg_50, "pct"),
            _kpi("completion_rate", "Ø Completion", avg_comp, "pct"),
            _kpi("avg_watch_s", "Ø Watch-Time", avg_watch, "sec"),
            _kpi("pieces_count", "Gemessene Reels", len(items), "count"),
        ],
        "funnel": {
            "title": "Short-Form Retention-Trichter",
            "stages": funnel_stages,
        },
        "series": series,
        "all_series": all_series,
        "platform_summary": platform_summary,
        "channel_series": channel_series,
        "channel_summary": channel_summary,
        "breakdown": breakdown,
        "selected_reel": selected_reel,
        "alerts": alerts,
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 3b. ULTRA-COMPACT MINI-THUMBNAIL PROXY ───────────────────────────────────

def _evict_thumb_cache_if_needed(cache_dir: Path) -> None:
    """Keep local thumbnail cache bounded to `THUMB_CACHE_MAX_FILES` files."""
    try:
        files = list(cache_dir.glob("*.webp"))
        if len(files) < THUMB_CACHE_MAX_FILES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        to_remove = max(1, len(files) - THUMB_CACHE_MAX_FILES + 250)
        for p in files[:to_remove]:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        pass


def _compress_thumb_webp(raw_bytes: bytes) -> Optional[bytes]:
    """Center-crop & resize to 72x128 (9:16) and encode as compact WebP (~2-4 KB)."""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            fitted = ImageOps.fit(
                rgb,
                THUMB_TARGET_SIZE,
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            buf = io.BytesIO()
            fitted.save(buf, format="WEBP", quality=THUMB_WEBP_QUALITY, method=6)
            return buf.getvalue()
    except Exception:
        return None


async def get_retention_thumbnail(
    *,
    brand: str,
    piece_key: str,
    yt_id: Optional[str] = None,
) -> Optional[bytes]:
    """Fetch, compress (72x128 WebP), and disk-cache a reel mini-thumbnail.

    SSRF-safe: strictly validates inputs and proxies ONLY allowlisted Supabase
    `ugc-assets/lab-thumbs/...` and `i.ytimg.com` URLs.
    """
    b = (brand or "").strip().lower()
    pk = (piece_key or "").strip()
    yt = (yt_id or "").strip() or None

    if not _THUMB_BRAND_RE.fullmatch(b):
        return None
    if not _THUMB_PIECE_RE.fullmatch(pk) or ".." in pk:
        return None
    if yt is not None and not _THUMB_YT_RE.fullmatch(yt):
        return None

    cache_key = hashlib.sha256(f"{b}|{pk}|{yt or ''}".encode("utf-8")).hexdigest()
    cache_dir = THUMB_CACHE_DIR
    cache_path = cache_dir / f"{cache_key}.webp"

    if cache_path.is_file():
        try:
            return cache_path.read_bytes()
        except OSError:
            pass

    candidate_urls: list[str] = []
    crm_url = os.getenv("CRM_SUPABASE_URL", "").strip().rstrip("/")
    if crm_url.startswith(("https://", "http://")):
        lab_brand = _THUMB_LAB_BRAND.get(b, b)
        candidate_urls.append(
            f"{crm_url}/storage/v1/object/public/ugc-assets/lab-thumbs/{lab_brand}/{pk}.jpg"
        )
    if yt:
        candidate_urls.append(f"https://i.ytimg.com/vi/{yt}/default.jpg")

    if not candidate_urls:
        return None

    raw_bytes: Optional[bytes] = None
    try:
        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_SECONDS,
            follow_redirects=False,
        ) as client:
            for url in candidate_urls:
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200 and resp.content:
                        raw_bytes = resp.content
                        break
                except Exception:
                    continue
    except Exception:
        return None

    if not raw_bytes:
        return None

    webp_bytes = _compress_thumb_webp(raw_bytes)
    if not webp_bytes:
        return None

    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        _evict_thumb_cache_if_needed(cache_dir)
        tmp_path = cache_dir / f".{cache_key}.{os.getpid()}.tmp"
        tmp_path.write_bytes(webp_bytes)
        tmp_path.replace(cache_path)
    except OSError:
        pass

    return webp_bytes


# ── 4. CRM & REVENUE ─────────────────────────────────────────────────────────

async def get_crm_revenue_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
    segment: str = "all",
) -> dict[str, Any]:
    """CRM & Revenue cockpit: Contacts -> Warm/Hot -> Angebote -> Deals -> Paid."""
    period_key, _days, date_from, _date_to = _resolve_period(period)
    seg_f = (segment or "all").strip().lower()
    cache_key = f"crm_revenue:{period_key}:{seg_f}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    alerts: list[dict[str, str]] = []
    gaps: list[dict[str, str]] = []
    today_str = _berlin_today().isoformat()
    date_from_str = date_from.isoformat()

    # 1. Try schema-first `cockpit.revenue_events`
    cockpit_rev = await _query_cockpit_table(
        db,
        """
        SELECT source, product, day, amount_eur, status, utm_source
        FROM cockpit.revenue_events
        WHERE day >= :date_from
        ORDER BY day ASC
        """,
        {"date_from": date_from},
    )

    contacts_list: list[dict[str, Any]] = []
    deals_list: list[dict[str, Any]] = []
    angebote_list: list[dict[str, Any]] = []
    app_downloads_list: list[dict[str, Any]] = []
    pf_revenue_eur = 0.0
    pf_buyers = 0
    pf_orders_list: list[dict[str, Any]] = []

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            contacts_res, deals_res, angebote_res, apps_res, pf_source_res, pf_orders_res = await asyncio.gather(
                _sb_get(
                    client,
                    "CRM",
                    "contacts",
                    {
                        "select": "id,overall_status,reminder_date,campaign,account:accounts(segment,name)",
                        "limit": "1000",
                    },
                    schema="crm",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "deals",
                    {
                        "select": "id,title,value,status,stage,offer_id,reminder_date,created_at,account:accounts(segment,name)",
                        "limit": "500",
                    },
                    schema="crm",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "angebote",
                    {
                        "select": "*",
                        "limit": "500",
                    },
                    schema="claw",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "app_downloads_daily",
                    {"select": "app_name,day,downloads", "limit": "1000"},
                    schema="public",
                ),
                _sb_rpc(client, "PFAPP", "lab_funnel_by_source"),
                _sb_get(
                    client,
                    "PFAPP",
                    "orders",
                    {
                        "select": "amount_cents,status,created_at",
                        "limit": "1000",
                    },
                    schema="public",
                ),
                return_exceptions=True,
            )

        if isinstance(contacts_res, list):
            contacts_list = contacts_res
        elif isinstance(contacts_res, BaseException):
            gaps.append(
                _gap(
                    "CRM Kontakte",
                    f"NanoBanana crm.contacts nicht erreichbar ({_sanitize_error(contacts_res)})",
                    "CRM_SUPABASE_URL / CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )

        if isinstance(deals_res, list):
            deals_list = deals_res

        if isinstance(angebote_res, list):
            angebote_list = angebote_res
        elif isinstance(angebote_res, BaseException):
            gaps.append(
                _gap(
                    "Angebote (claw.angebote)",
                    f"Abruf fehlgeschlagen ({_sanitize_error(angebote_res)})",
                    "Service-Role-Rechte für Schema claw prüfen",
                )
            )

        if isinstance(apps_res, list):
            app_downloads_list = apps_res

        if isinstance(pf_orders_res, list):
            pf_orders_list = pf_orders_res
            if len(pf_orders_list) == 0:
                gaps.append(
                    _gap(
                        "profilfoto-v2 Orders (RLS)",
                        "public.orders lieferte 0 Zeilen (HTTP 200 []) — wahrscheinliche RLS-Sperre seit Security-Fix 02ec3fb",
                        "PFAPP_SUPABASE_SERVICE_ROLE_KEY im VM-Container prüfen",
                    )
                )
            pf_orders_in_period = [
                o for o in pf_orders_list
                if (_iso_date_only(o.get("created_at")) or "") >= date_from_str
                and str(o.get("status") or "").lower() in ("paid", "bezahlt", "succeeded", "completed")
            ]
            pf_buyers = len(pf_orders_in_period)
            pf_revenue_eur = round(
                sum(_safe_float(o.get("amount_cents")) for o in pf_orders_in_period) / 100.0,
                2,
            )
        elif isinstance(pf_source_res, list):
            pf_buyers = sum(_safe_int(r.get("buyers")) for r in pf_source_res)
            pf_revenue_eur = round(
                sum(_safe_float(r.get("revenue_cents")) for r in pf_source_res) / 100.0,
                2,
            )
        elif isinstance(pf_source_res, BaseException):
            gaps.append(
                _gap(
                    "profilfoto-ki.de Umsatz",
                    f"profilfoto-v2 nicht erreichbar ({_sanitize_error(pf_source_res)})",
                    "PFAPP_SUPABASE_URL / PFAPP_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )
    except Exception as exc:
        gaps.append(
            _gap(
                "CRM / Umsatz-Quellen",
                f"Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                "Supabase-Zugangsdaten prüfen",
            )
        )

    # Breakdown accumulator by segment/product
    seg_map: dict[str, dict[str, Any]] = {}

    def _seg_bucket(name: str) -> dict[str, Any]:
        return seg_map.setdefault(
            name,
            {
                "segment": name,
                "contacts": 0,
                "warm_hot": 0,
                "angebote_count": 0,
                "angebote_eur": 0.0,
                "deals_count": 0,
                "deals_eur": 0.0,
                "paid_count": 0,
                "paid_eur": 0.0,
                "due_followups": 0,
            },
        )

    # Contacts
    total_contacts = 0
    total_warm_hot = 0
    overdue_followups = 0
    due_today_followups = 0

    for c in contacts_list:
        acc = c.get("account") or {}
        seg_name = str(
            (acc.get("segment") if isinstance(acc, dict) else None) or "unassigned"
        ).strip().lower()
        if seg_f != "all" and seg_name != seg_f:
            continue
        b = _seg_bucket(seg_name)
        b["contacts"] += 1
        total_contacts += 1
        st = str(c.get("overall_status") or "").lower()
        if st in ("warm", "hot", "meeting", "won"):
            b["warm_hot"] += 1
            total_warm_hot += 1
        rd = _iso_date_only(c.get("reminder_date"))
        if rd:
            if rd < today_str:
                overdue_followups += 1
                b["due_followups"] += 1
            elif rd == today_str:
                due_today_followups += 1
                b["due_followups"] += 1

    # Angebote (`claw.angebote`)
    angebote_count = 0
    angebote_eur = 0.0
    series_map: dict[str, dict[str, float]] = {}
    paid_rechnung_ids: set[str] = set()
    paid_rechnung_deal_ids: set[str] = set()
    paid_rechnung_offer_ids: set[str] = set()

    for a in angebote_list:
        marke = str(a.get("company") or a.get("marke") or "ki").strip().lower()
        if seg_f != "all" and marke != seg_f:
            continue
        amt = 0.0
        for col in ("amount_net", "netto_eur", "summe_netto", "amount_eur"):
            if a.get(col) is not None:
                amt = _safe_float(a.get(col))
                break
        doc_type = str(a.get("doc_type") or "angebot").strip().lower()
        st_a = str(a.get("status") or "").strip().lower()
        if doc_type == "rechnung" and st_a in ("paid", "bezahlt", "succeeded", "completed"):
            if a.get("id") is not None:
                paid_rechnung_ids.add(str(a.get("id")))
            if a.get("deal_id") is not None:
                paid_rechnung_deal_ids.add(str(a.get("deal_id")))
            for ocol in ("offer_id", "angebot_id", "source_offer_id"):
                if a.get(ocol) is not None and str(a.get(ocol)).strip():
                    paid_rechnung_offer_ids.add(str(a.get(ocol)).strip())
        angebote_count += 1
        angebote_eur += amt
        b = _seg_bucket(f"angebote_{marke}")
        b["angebote_count"] += 1
        b["angebote_eur"] = round(b["angebote_eur"] + amt, 2)
        d = _iso_date_only(a.get("created_at"))
        if d and d >= date_from_str:
            sm = series_map.setdefault(d, {"paid_eur": 0.0, "angebote_eur": 0.0})
            sm["angebote_eur"] = round(sm["angebote_eur"] + amt, 2)

    # Deals (`crm.deals`)
    open_deals_count = 0
    open_deals_eur = 0.0
    won_deals_count = 0
    won_deals_eur = 0.0
    deals_with_offer = 0
    counted_won_deal_ids: set[str] = set()

    for d_row in deals_list:
        acc = d_row.get("account") or {}
        seg_name = str(
            (acc.get("segment") if isinstance(acc, dict) else None) or "unassigned"
        ).strip().lower()
        if seg_f != "all" and seg_name != seg_f:
            continue
        val = _safe_float(d_row.get("value"))
        st = str(d_row.get("status") or "open").lower()
        deal_id = str(d_row.get("id") or "")
        offer_id = str(d_row.get("offer_id") or "")
        if offer_id:
            deals_with_offer += 1
        b = _seg_bucket(seg_name)
        if st == "won":
            # Q-01: Match deal<->paid invoice via canonical deal_id (rechnung.deal_id == deal.id),
            # plus explicit offer bridge (rechnung.offer_id/angebot_id == deal.offer_id) and legacy direct id.
            if (
                deal_id in paid_rechnung_deal_ids
                or (offer_id and (offer_id in paid_rechnung_ids or offer_id in paid_rechnung_offer_ids))
            ):
                continue
            if deal_id:
                counted_won_deal_ids.add(deal_id)
            won_deals_count += 1
            won_deals_eur += val
            b["paid_count"] += 1
            b["paid_eur"] = round(b["paid_eur"] + val, 2)
        elif st == "open":
            open_deals_count += 1
            open_deals_eur += val
            b["deals_count"] += 1
            b["deals_eur"] = round(b["deals_eur"] + val, 2)
            rd = _iso_date_only(d_row.get("reminder_date"))
            if rd and rd <= today_str:
                overdue_followups += 1 if rd < today_str else 0
                due_today_followups += 1 if rd == today_str else 0
                b["due_followups"] += 1

    # Revenue events from `cockpit.revenue_events` or `profilfoto-v2`
    paid_count = won_deals_count
    paid_eur = won_deals_eur
    counted_rev_ext_ids: set[str] = set()

    if cockpit_rev:
        for ev in cockpit_rev:
            src = str(ev.get("source") or "").lower()
            ext = str(ev.get("external_id") or "")
            meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}
            prod = str(ev.get("product") or src or "sonstige").lower()
            if seg_f != "all" and prod != seg_f:
                continue
            # Q-01: Deduplicate crm_deal:* against live won deals & paid invoices
            if ext and ext in counted_rev_ext_ids:
                continue
            if ext.startswith("crm_deal:"):
                raw_did = ext.removeprefix("crm_deal:")
                ev_offer_id = str(meta.get("offer_id") or "").strip()
                if (
                    meta.get("is_zombie")
                    or meta.get("superseded_by_angebot")
                    or raw_did in counted_won_deal_ids
                    or raw_did in paid_rechnung_deal_ids
                    or (ev_offer_id and (ev_offer_id in paid_rechnung_ids or ev_offer_id in paid_rechnung_offer_ids))
                ):
                    continue
            amt = _safe_float(ev.get("amount_eur"))
            st = str(ev.get("status") or "").lower()
            d = _iso_date_only(ev.get("day"))
            if st == "paid":
                if ext:
                    counted_rev_ext_ids.add(ext)
                paid_count += 1
                paid_eur += amt
                b = _seg_bucket(prod)
                b["paid_count"] += 1
                b["paid_eur"] = round(b["paid_eur"] + amt, 2)
                if d:
                    sm = series_map.setdefault(d, {"paid_eur": 0.0, "angebote_eur": 0.0})
                    sm["paid_eur"] = round(sm["paid_eur"] + amt, 2)
    else:
        if seg_f in ("all", "profilfoto-ki.de", "profilfoto"):
            paid_count += pf_buyers
            paid_eur += pf_revenue_eur
            if pf_buyers > 0 or pf_revenue_eur > 0:
                b = _seg_bucket("profilfoto-ki.de")
                b["paid_count"] += pf_buyers
                b["paid_eur"] = round(b["paid_eur"] + pf_revenue_eur, 2)
            for o in pf_orders_list:
                if str(o.get("status") or "").lower() not in ("paid", "bezahlt", "succeeded", "completed"):
                    continue
                d = _iso_date_only(o.get("created_at"))
                if d and d >= date_from_str:
                    sm = series_map.setdefault(d, {"paid_eur": 0.0, "angebote_eur": 0.0})
                    sm["paid_eur"] = round(sm["paid_eur"] + _safe_float(o.get("amount_cents")) / 100.0, 2)

    # App downloads (iOS)
    total_app_downloads = 0
    for row in app_downloads_list:
        d = _iso_date_only(row.get("day"))
        if d and d < date_from_str:
            continue
        total_app_downloads += _safe_int(row.get("downloads"))

    # Alerts & Gaps
    if overdue_followups > 0:
        alerts.append(
            _alert(
                "warn",
                f"{overdue_followups} überfällige CRM-Follow-ups",
                f"Zusätzlich {due_today_followups} heute fällig.",
            )
        )
    if angebote_count > 0 and deals_with_offer == 0:
        alerts.append(
            _alert(
                "info",
                "Angebote und Deals entkoppelt",
                f"{angebote_count} Angebote ({round(angebote_eur, 2)} €) in claw.angebote, aber 0 offer_id-Verknüpfungen in crm.deals.",
            )
        )
        gaps.append(
            _gap(
                "Angebote -> Deals Verknüpfung",
                "crm.deals.offer_id ist bei 0 Deals gesetzt",
                "Brücke zwischen claw.angebote und crm.deals herstellen",
            )
        )

    gaps.append(
        _gap(
            "Shop- & App-IAP-Umsätze",
            "vorlagenregal.de, ki-lebenslauf.de, passform-shop.de und App-Store-IAPs fehlen noch im Gesamtumsatz",
            "Stripe/App-Store-Umsätze in cockpit.revenue_events anbinden",
        )
    )

    total_deals_stage = open_deals_count + won_deals_count
    angebote_eur = round(angebote_eur, 2)
    open_deals_eur = round(open_deals_eur, 2)
    paid_eur = round(paid_eur, 2)

    funnel_stages = [
        _stage("contacts", "Kontakte", total_contacts, parent=None),
        _stage("warm_hot", "Warm / Hot", total_warm_hot, parent="contacts", parent_count=total_contacts),
        _stage("angebote", "Angebote", angebote_count, parent="warm_hot", parent_count=total_warm_hot),
        _stage("deals", "Deals", total_deals_stage, parent="angebote", parent_count=angebote_count or total_warm_hot),
        _stage("paid", "Bezahlt", paid_count, parent="deals", parent_count=total_deals_stage or angebote_count),
    ]

    breakdown = sorted(
        seg_map.values(),
        key=lambda x: (x["paid_eur"] + x["angebote_eur"] + x["deals_eur"], x["contacts"]),
        reverse=True,
    )
    series = [{"date": d, **series_map[d]} for d in sorted(series_map.keys())]

    result = {
        "area": "crm_revenue",
        "period": period_key,
        "updated_at": _now_iso(),
        "kpis": [
            _kpi("paid_revenue_eur", "Bezahlter Umsatz", paid_eur, "eur"),
            _kpi("angebote_eur", "Angebote (netto)", angebote_eur, "eur"),
            _kpi("open_deals_eur", "Offene Deals", open_deals_eur, "eur"),
            _kpi("warm_hot_contacts", "Warm / Hot Kontakte", total_warm_hot, "count"),
            _kpi("due_followups", "Fällige Follow-ups", overdue_followups + due_today_followups, "count"),
            _kpi("app_downloads", "App-Downloads (iOS)", total_app_downloads, "count"),
        ],
        "funnel": {
            "title": "CRM & Umsatz-Trichter",
            "stages": funnel_stages,
        },
        "series": series,
        "breakdown": breakdown,
        "alerts": alerts,
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 5. FUNNELS (ki.karte + profilfoto-ki.de + UTM) ──────────────────────────

async def get_funnels_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "30d",
) -> dict[str, Any]:
    """Funnels cockpit: ki.karte 11-stage funnel + profilfoto-ki.de (corrected uploaders) + UTM clicks."""
    period_key, days, date_from, date_to = _resolve_period(period)
    cache_key = f"funnels:{period_key}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    alerts: list[dict[str, str]] = []
    gaps: list[dict[str, str]] = []

    kk_gesamt: dict[str, Any] = {}
    pf_funnel_row: dict[str, Any] = {}
    pf_by_source: list[dict[str, Any]] = []
    pf_clicks_daily: list[dict[str, Any]] = []
    site_clicks_daily: list[dict[str, Any]] = []
    corrected_uploaders: Optional[int] = None

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            (
                kk_res,
                site_clicks_res,
                pf_funnel_res,
                pf_source_res,
                pf_clicks_res,
                pf_gens_res,
            ) = await asyncio.gather(
                _sb_rpc(
                    client,
                    "CRM",
                    "profilfoto_lab_get_kikarte_trichter",
                    {"p_von": date_from.isoformat(), "p_bis": date_to.isoformat()},
                ),
                _sb_rpc(client, "CRM", "lab_site_clicks_daily", {"p_days": min(days, 90)}),
                _sb_rpc(client, "PFAPP", "lab_product_funnel"),
                _sb_rpc(client, "PFAPP", "lab_funnel_by_source"),
                _sb_rpc(client, "PFAPP", "lab_clicks_daily", {"p_days": min(days, 90)}),
                _sb_get(
                    client,
                    "PFAPP",
                    "photo_generations",
                    {"select": "user_id", "limit": "5000"},
                    schema="public",
                ),
                return_exceptions=True,
            )

        if isinstance(kk_res, BaseException):
            gaps.append(
                _gap(
                    "ki.karte-Trichter",
                    f"NanoBanana RPC fehlgeschlagen ({_sanitize_error(kk_res)})",
                    "CRM_SUPABASE_URL / CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )
        elif isinstance(kk_res, list):
            kk_gesamt = next((r for r in kk_res if r.get("ist_gesamt")), None) or (
                kk_res[0] if kk_res else {}
            )

        if isinstance(site_clicks_res, list):
            site_clicks_daily = site_clicks_res
        elif isinstance(site_clicks_res, BaseException):
            gaps.append(
                _gap(
                    "UTM-Klicks (NanoBanana)",
                    f"lab_site_clicks_daily fehlgeschlagen ({_sanitize_error(site_clicks_res)})",
                    "NanoBanana-Verbindung prüfen",
                )
            )

        if isinstance(pf_funnel_res, BaseException):
            gaps.append(
                _gap(
                    "profilfoto-ki.de Produkt-Funnel",
                    f"profilfoto-v2 RPC fehlgeschlagen ({_sanitize_error(pf_funnel_res)})",
                    "PFAPP_SUPABASE_URL / PFAPP_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )
        elif isinstance(pf_funnel_res, list) and pf_funnel_res:
            pf_funnel_row = pf_funnel_res[0] or {}
        elif isinstance(pf_funnel_res, dict):
            pf_funnel_row = pf_funnel_res

        if isinstance(pf_source_res, list):
            pf_by_source = pf_source_res

        if isinstance(pf_clicks_res, list):
            pf_clicks_daily = pf_clicks_res

        # Corrected uploader count from persistent `photo_generations` instead of volatile `user_selfies`
        if isinstance(pf_gens_res, list) and pf_gens_res:
            distinct_users = {
                str(r.get("user_id")) for r in pf_gens_res if r.get("user_id") is not None
            }
            corrected_uploaders = len(distinct_users)
        elif pf_by_source:
            corrected_uploaders = sum(_safe_int(r.get("generating_users")) for r in pf_by_source)
        elif pf_funnel_row:
            corrected_uploaders = _safe_int(pf_funnel_row.get("generations"))
    except Exception as exc:
        gaps.append(
            _gap(
                "Funnel-Datenquellen",
                f"Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                "Supabase-Zugangsdaten prüfen",
            )
        )

    # ki.karte 11-stage cohort funnel
    kk_views = _safe_int(kk_gesamt.get("aufrufe"))
    kk_comments = _safe_int(kk_gesamt.get("kommentiert"))
    kk_dm1 = _safe_int(kk_gesamt.get("erste_dm"))
    kk_button = _safe_int(kk_gesamt.get("knopf_geklickt") or kk_gesamt.get("knopf"))
    kk_pdf = _safe_int(kk_gesamt.get("gefolgt_pdf"))
    kk_role_asked = _safe_int(kk_gesamt.get("rollenfrage"))
    kk_role_replied = _safe_int(kk_gesamt.get("rolle_beantwortet"))
    kk_nf_sent = _safe_int(kk_gesamt.get("nachfass_gesendet") or kk_gesamt.get("nachfass"))
    kk_nf_replied = _safe_int(kk_gesamt.get("nachfass_beantwortet"))
    kk_crm = _safe_int(kk_gesamt.get("crm_kontakt") or kk_gesamt.get("crm"))
    kk_hot = _safe_int(kk_gesamt.get("crm_heiss"))

    kk_stages = [
        _stage("views", "Aufrufe", kk_views, parent=None),
        _stage("comments", "Kommentare", kk_comments, parent="views", parent_count=kk_views),
        _stage("dm1", "1. Auto-DM", kk_dm1, parent="comments", parent_count=kk_comments),
        _stage(
            "button_click",
            "Knopf geklickt",
            kk_button if kk_button > 0 else None,
            parent="dm1",
            parent_count=kk_dm1,
            missing_reason=None if kk_button > 0 else "Knopf-Event im Zeitraum 0 oder nicht geliefert",
        ),
        _stage("pdf_sent", "Gefolgt & PDF", kk_pdf, parent="dm1", parent_count=kk_dm1),
        _stage("role_asked", "Rollenfrage", kk_role_asked, parent="pdf_sent", parent_count=kk_pdf),
        _stage("role_replied", "Rolle beantwortet", kk_role_replied, parent="role_asked", parent_count=kk_role_asked),
        _stage(
            "followup_sent",
            "Nachfass gesendet",
            kk_nf_sent if kk_nf_sent > 0 else None,
            parent="role_replied",
            parent_count=kk_role_replied,
            missing_reason=None if kk_nf_sent > 0 else "Nachfass-Event nicht separat geloggt",
        ),
        _stage("followup_replied", "Pers. Antwort", kk_nf_replied, parent="role_replied", parent_count=kk_role_replied),
        _stage(
            "crm_contact",
            "Im CRM",
            kk_crm if kk_crm > 0 else kk_hot,
            parent="followup_replied",
            parent_count=kk_nf_replied or kk_role_replied,
        ),
        _stage("crm_hot", "Warm / Heiß CRM", kk_hot, parent="crm_contact", parent_count=kk_crm or kk_hot),
    ]

    # profilfoto-ki.de product funnel
    pf_visits = _safe_int(pf_funnel_row.get("visits"))
    pf_signups = _safe_int(pf_funnel_row.get("signups"))
    pf_generations = _safe_int(pf_funnel_row.get("generations"))
    pf_buyers = _safe_int(
        pf_funnel_row.get("buyers"),
        sum(_safe_int(r.get("buyers")) for r in pf_by_source),
    )
    pf_rev_eur = round(
        sum(_safe_float(r.get("revenue_cents")) for r in pf_by_source) / 100.0,
        2,
    )

    # UTM clicks per site & daily series
    date_from_str = date_from.isoformat()
    utm_by_site: dict[str, dict[str, int]] = {
        s: {"instagram": 0, "tiktok": 0, "facebook": 0, "youtube": 0, "other_utm": 0, "total": 0}
        for s in _TRACKED_SITES
    }
    daily_utm: dict[str, dict[str, int]] = {}
    pf_raw_clicks = 0
    pf_utm_clicks = 0

    for row in pf_clicks_daily:
        d = _iso_date_only(row.get("day"))
        if d and d < date_from_str:
            continue
        c = _safe_int(row.get("clicks"))
        pf_raw_clicks += c
        if not _is_real_social_or_utm(row):
            continue
        pf_utm_clicks += c
        plat = _platform_of(str(row.get("source") or "")) or "other_utm"
        utm_by_site["profilfoto-ki.de"][plat] += c
        utm_by_site["profilfoto-ki.de"]["total"] += c
        if d:
            dm = daily_utm.setdefault(
                d,
                {"profilfoto": 0, "ki_automatisieren": 0, "ki_karte": 0, "autohaus": 0, "total": 0},
            )
            dm["profilfoto"] += c
            dm["total"] += c

    for row in site_clicks_daily:
        d = _iso_date_only(row.get("day"))
        if d and d < date_from_str:
            continue
        if not _is_real_social_or_utm(row):
            continue
        site = str(row.get("site") or "").strip().lower()
        c = _safe_int(row.get("clicks"))
        if site == "ki-automatisieren.de":
            target_site = _SITE_KI_KARTE if _is_kikarte_utm_row(row) else _SITE_KI_AUTO
        else:
            target_site = site
        if target_site not in utm_by_site:
            utm_by_site[target_site] = {
                "instagram": 0,
                "tiktok": 0,
                "facebook": 0,
                "youtube": 0,
                "other_utm": 0,
                "total": 0,
            }
        plat = _platform_of(str(row.get("source") or "")) or "other_utm"
        utm_by_site[target_site][plat] += c
        utm_by_site[target_site]["total"] += c
        if d:
            dm = daily_utm.setdefault(
                d,
                {"profilfoto": 0, "ki_automatisieren": 0, "ki_karte": 0, "autohaus": 0, "total": 0},
            )
            if target_site == _SITE_KI_KARTE:
                dm["ki_karte"] += c
            elif target_site == _SITE_KI_AUTO:
                dm["ki_automatisieren"] += c
            elif target_site == "autohaus-video.de":
                dm["autohaus"] += c
            dm["total"] += c

    total_utm_clicks = sum(v["total"] for v in utm_by_site.values())

    # Alerts & Gaps
    if pf_raw_clicks > 100 and pf_utm_clicks < pf_raw_clicks * 0.05:
        alerts.append(
            _alert(
                "warn",
                "profilfoto-ki.de UTM-Blindflug",
                f"Nur {pf_utm_clicks} von {pf_raw_clicks} Klicks tragen Social/UTM-Parameter.",
            )
        )
    if utm_by_site.get("aicarvideo.com", {}).get("total", 0) == 0:
        gaps.append(
            _gap(
                "aicarvideo.com Klick-Tracking",
                "0 erfasste Klicks für aicarvideo.com",
                "Landing-Event-Beacon auf aicarvideo.com aktivieren",
            )
        )
    gaps.append(
        _gap(
            "profilfoto-v2 Uploader-Korrektur",
            "user_selfies wird durch cleanup-old-selfies geleert; Uploader werden korrigiert aus photo_generations gezählt",
            "Permanentes upload_completed-Event in profilfoto-v2 loggen",
        )
    )
    gaps.append(
        _gap(
            "ki.karte DM-Variante & PDF-Öffnung",
            "variante (DM A/B) ist null und PDF-Öffnung wird nicht getrackt",
            "ig-link-gate um A/B-Variante und PDF-Redirect erweitern",
        )
    )

    breakdown: list[dict[str, Any]] = [
        {
            "kind": "product_funnel",
            "site": "profilfoto-ki.de",
            "visits": pf_visits,
            "signups": pf_signups,
            "uploaders_corrected": corrected_uploaders,
            "generations": pf_generations,
            "buyers": pf_buyers,
            "revenue_eur": pf_rev_eur,
            "cvr_pct": _rate_pct(pf_buyers, pf_signups),
        }
    ]
    for site, counts in utm_by_site.items():
        breakdown.append({"kind": "utm_site", "site": site, **counts})

    series = [{"date": d, **daily_utm[d]} for d in sorted(daily_utm.keys())]

    result = {
        "area": "funnels",
        "period": period_key,
        "updated_at": _now_iso(),
        "kpis": [
            _kpi("kikarte_views", "ki.karte Aufrufe", kk_views, "count"),
            _kpi("kikarte_pdfs", "ki.karte PDFs", kk_pdf, "count"),
            _kpi("kikarte_hot", "ki.karte Heiß/CRM", kk_hot, "count"),
            _kpi("pf_visits", "profilfoto Besuche", pf_visits, "count"),
            _kpi("pf_uploaders_corrected", "Uploader (korr.)", corrected_uploaders, "count"),
            _kpi("pf_buyers", "profilfoto Käufer", pf_buyers, "count"),
            _kpi("utm_clicks_total", "UTM/Social Klicks", total_utm_clicks, "count"),
        ],
        "funnel": {
            "title": "ki.karte 11-Stufen-Trichter",
            "stages": kk_stages,
        },
        "series": series,
        "breakdown": breakdown,
        "alerts": alerts,
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 6. CONSOLIDATED GAPS ─────────────────────────────────────────────────────

async def get_gaps_cockpit(db: Optional[AsyncSession]) -> dict[str, Any]:
    """Consolidated live gap list across `cockpit.data_gaps` and all 5 cockpit areas."""
    cache_key = "gaps:all"
    hit, cached = _cache_get(cache_key, ttl=60.0)
    if hit:
        return cached

    db_gaps = await _query_cockpit_table(
        db,
        """
        SELECT area, metric, reason, action, severity, detected_at
        FROM cockpit.data_gaps
        ORDER BY detected_at DESC
        LIMIT 200
        """,
    )

    area_results = await asyncio.gather(
        get_outreach_cockpit(db, period="30d"),
        get_seo_cockpit(db, period="30d"),
        get_retention_cockpit(db, period="30d"),
        get_crm_revenue_cockpit(db, period="30d"),
        get_funnels_cockpit(db, period="30d"),
        return_exceptions=True,
    )

    seen: set[tuple[str, str]] = set()
    gaps: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []

    if db_gaps:
        for g in db_gaps:
            area = str(g.get("area") or "system")
            metric = str(g.get("metric") or "")
            key = (area, metric)
            if not metric or key in seen:
                continue
            seen.add(key)
            gaps.append(
                {
                    "area": area,
                    "severity": str(g.get("severity") or "warn"),
                    "metric": metric,
                    "reason": str(g.get("reason") or ""),
                    "action": str(g.get("action") or ""),
                }
            )

    for res in area_results:
        if isinstance(res, BaseException) or not isinstance(res, dict):
            continue
        area = str(res.get("area") or "unknown")
        for g in res.get("gaps") or []:
            metric = str(g.get("metric") or "")
            key = (area, metric)
            if not metric or key in seen:
                continue
            seen.add(key)
            gaps.append(
                {
                    "area": area,
                    "severity": "warn",
                    "metric": metric,
                    "reason": str(g.get("reason") or ""),
                    "action": str(g.get("action") or ""),
                }
            )
        for a in res.get("alerts") or []:
            alerts.append({"area": area, **a})

    by_area: dict[str, int] = {}
    for g in gaps:
        by_area[g["area"]] = by_area.get(g["area"], 0) + 1

    result = {
        "area": "gaps",
        "period": "all",
        "updated_at": _now_iso(),
        "total_gaps": len(gaps),
        "by_area": by_area,
        "gaps": gaps,
        "alerts": alerts,
    }
    _cache_set(cache_key, result)
    return result


# ── 7. 5-ZAHLEN CASH-SUMMARY HEADER (/api/mobile/hub/cash-summary) ───────────

CashPeriod = Literal["yesterday", "7d", "14d", "30d", "90d", "all"]


def _resolve_cash_period(period: str = "14d") -> tuple[str, date, date]:
    base = _berlin_today()
    p = (period or "14d").strip().lower()
    if p == "yesterday":
        y = base - timedelta(days=1)
        return "yesterday", y, y
    key, _days, d_from, d_to = _resolve_period(p, today=base)
    return key, d_from, d_to


def _is_deal_zombie(deal: dict[str, Any], today: date) -> bool:
    """Return True for stale open deals (>90 days old) that distort live cash pipelines."""
    st = str(deal.get("status") or "open").strip().lower()
    if st != "open":
        return False
    raw_d = _iso_date_only(deal.get("updated_at") or deal.get("created_at"))
    if not raw_d:
        return False
    try:
        dt = date.fromisoformat(raw_d)
        return (today - dt).days > 90
    except ValueError:
        return False


async def get_cash_summary_cockpit(
    db: Optional[AsyncSession],
    *,
    period: str = "14d",
) -> dict[str, Any]:
    """5-Number Cash Header for `/m/zahlen` (0 Vanity, honest gaps, 3 Spur-Ampeln).

    Numbers:
    1. `paid_revenue_eur` — € bezahlt (profilfoto-v2 paid + cockpit.revenue_events paid + paid rechnungen; NO zombie crm.deals!)
    2. `checkouts_started` — Gestartete Checkouts (ALL statuses on profilfoto-v2 orders + checkout events)
    3. `warm_replies` — Warme Replies (outreach_daily positive_replies + Quickly positive replies)
    4. `qualified_test_starts` — Qualifizierte Test-Starts (test_starts_daily + profilfoto photo_generations + ki.karte PDFs)
    5. `appointments_offers` — Termine / Angebote raus (claw.angebote with fixed `amount_net` + termin events + CRM meetings)
    """
    period_key, date_from, date_to = _resolve_cash_period(period)
    cache_key = f"cash_summary:{period_key}"
    hit, cached = _cache_get(cache_key, ttl=90.0)
    if hit:
        return cached

    today = _berlin_today()
    date_from_str = date_from.isoformat()
    date_to_str = date_to.isoformat()
    gaps: list[dict[str, str]] = []

    def _in_range(val: Any) -> bool:
        d = _iso_date_only(val)
        return bool(d and date_from_str <= d <= date_to_str)

    # Local Postgres tables (schema-first)
    cockpit_rev = await _query_cockpit_table(
        db,
        """
        SELECT source, product, day, amount_eur, quantity, status, external_id, metadata
        FROM cockpit.revenue_events
        WHERE day >= :date_from AND day <= :date_to
        """,
        {"date_from": date_from, "date_to": date_to},
    )
    cockpit_outreach = await _query_cockpit_table(
        db,
        """
        SELECT channel, SUM(positive_replies) AS pos_replies, SUM(replied) AS replies
        FROM cockpit.outreach_daily
        WHERE day >= :date_from AND day <= :date_to
        GROUP BY channel
        """,
        {"date_from": date_from, "date_to": date_to},
    )
    cockpit_test_starts = await _query_cockpit_table(
        db,
        """
        SELECT product, source_system, SUM(starts) AS total_starts
        FROM cockpit.test_starts_daily
        WHERE day >= :date_from AND day <= :date_to
        GROUP BY product, source_system
        """,
        {"date_from": date_from, "date_to": date_to},
    )

    quickly_live = await _fetch_quickly_outreach_live(db, date_from)

    # Upstream Supabase read-only queries (fail-soft)
    pf_orders: list[dict[str, Any]] = []
    pf_orders_ok = False
    pf_gens: list[dict[str, Any]] = []
    angebote_rows: list[dict[str, Any]] = []
    contacts_rows: list[dict[str, Any]] = []
    deals_rows: list[dict[str, Any]] = []
    kk_gesamt: dict[str, Any] = {}

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            (
                pf_orders_res,
                pf_gens_res,
                ang_res,
                contacts_res,
                deals_res,
                kk_res,
            ) = await asyncio.gather(
                _sb_get(
                    client,
                    "PFAPP",
                    "orders",
                    {"select": "id,amount_cents,status,created_at", "limit": "1000"},
                    schema="public",
                ),
                _sb_get(
                    client,
                    "PFAPP",
                    "photo_generations",
                    {"select": "user_id,created_at", "limit": "5000"},
                    schema="public",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "angebote",
                    {"select": "*", "limit": "500"},
                    schema="claw",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "contacts",
                    {"select": "id,overall_status,updated_at,created_at", "limit": "1000"},
                    schema="crm",
                ),
                _sb_get(
                    client,
                    "CRM",
                    "deals",
                    {"select": "id,value,status,offer_id,created_at,updated_at", "limit": "500"},
                    schema="crm",
                ),
                _sb_rpc(
                    client,
                    "CRM",
                    "profilfoto_lab_get_kikarte_trichter",
                    {"p_von": date_from_str, "p_bis": date_to_str},
                ),
                return_exceptions=True,
            )

        if isinstance(pf_orders_res, list):
            pf_orders = pf_orders_res
            pf_orders_ok = True
            if len(pf_orders) == 0:
                gaps.append(
                    _gap(
                        "profilfoto-v2 Orders (RLS)",
                        "public.orders lieferte 0 Zeilen — Service-Role-Key im Container prüfen (Fix 02ec3fb)",
                        "PFAPP_SUPABASE_SERVICE_ROLE_KEY setzen",
                    )
                )
        elif isinstance(pf_orders_res, BaseException):
            gaps.append(
                _gap(
                    "profilfoto-v2 Orders",
                    f"Nicht erreichbar ({_sanitize_error(pf_orders_res)})",
                    "PFAPP_SUPABASE_URL / PFAPP_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )

        if isinstance(pf_gens_res, list):
            pf_gens = pf_gens_res

        if isinstance(ang_res, list):
            angebote_rows = ang_res
        elif isinstance(ang_res, BaseException):
            gaps.append(
                _gap(
                    "Angebote (claw.angebote)",
                    f"Nicht erreichbar ({_sanitize_error(ang_res)})",
                    "CRM_SUPABASE_SERVICE_ROLE_KEY prüfen",
                )
            )

        if isinstance(contacts_res, list):
            contacts_rows = contacts_res
        if isinstance(deals_res, list):
            deals_rows = deals_res
        if isinstance(kk_res, list) and kk_res:
            kk_gesamt = next((r for r in kk_res if r.get("ist_gesamt")), None) or kk_res[0]
    except Exception as exc:
        gaps.append(
            _gap(
                "Cash-Header Quellen",
                f"Upstream-Abruf fehlgeschlagen ({_sanitize_error(exc)})",
                "Supabase-Verbindung prüfen",
            )
        )

    # 1. € bezahlt & 2. Checkouts gestartet (Q-01: canonical single-counting with dedup sets!)
    paid_eur = 0.0
    paid_count = 0
    paid_dedup_skipped = 0
    checkouts_started = 0
    pf_paid_eur = 0.0
    pf_29_plus_count = 0
    app_revenue_eur = 0.0
    has_d1_kasse = False
    has_termin_d1 = False
    counted_paid_ext_ids: set[str] = set()
    paid_rechnung_ids: set[str] = set()
    paid_rechnung_numbers: set[str] = set()
    paid_rechnung_offer_ids: set[str] = set()
    linked_paid_deal_ids: set[str] = set()
    angebot_deal_by_id: dict[str, str] = {}
    angebot_by_deal_id: dict[str, set[str]] = {}

    # 1a. Live profilfoto-v2 orders (authoritative when available in period)
    pf_orders_period = [o for o in pf_orders if _in_range(o.get("created_at"))]
    if pf_orders_period:
        checkouts_started += len(pf_orders_period)
        for o in pf_orders_period:
            oid = str(o.get("id") or "")
            if oid:
                counted_paid_ext_ids.add(f"pf_order:{oid}")
            st = str(o.get("status") or "").lower()
            if st in ("paid", "bezahlt", "succeeded", "completed"):
                eur = _safe_float(o.get("amount_cents")) / 100.0
                pf_paid_eur += eur
                paid_eur += eur
                paid_count += 1
                if eur >= 28.5:
                    pf_29_plus_count += 1

    # 1b. Live claw.angebote (authoritative for paid Rechnungen & sent Angebote in period)
    rechnungen_paid_eur = 0.0
    angebote_sent_count = 0
    angebote_sent_eur = 0.0
    for a in angebote_rows:
        aid = str(a.get("id") or a.get("number") or "").strip()
        doc_type = str(a.get("doc_type") or "angebot").strip().lower()
        st = str(a.get("status") or "").strip().lower()
        number = str(a.get("number") or "").strip()
        deal_id = str(a.get("deal_id") or "").strip()
        offer_ref = str(a.get("offer_id") or a.get("angebot_id") or a.get("source_offer_id") or "").strip()
        if doc_type == "angebot" and aid and deal_id:
            angebot_deal_by_id[aid] = deal_id
            angebot_by_deal_id.setdefault(deal_id, set()).add(aid)
        # Collect ALL paid invoice cross-references (even if created earlier) to prevent deal triple-count
        if doc_type == "rechnung" and st in ("paid", "bezahlt", "succeeded", "completed", "won"):
            if aid:
                paid_rechnung_ids.add(aid)
            if number:
                paid_rechnung_numbers.add(number)
            if deal_id:
                linked_paid_deal_ids.add(deal_id)
            if offer_ref:
                paid_rechnung_offer_ids.add(offer_ref)
                if offer_ref in angebot_deal_by_id:
                    linked_paid_deal_ids.add(angebot_deal_by_id[offer_ref])
        if not _in_range(a.get("created_at")):
            continue
        amt = 0.0
        for col in ("amount_net", "netto_eur", "summe_netto", "amount_eur"):
            if a.get(col) is not None:
                amt = _safe_float(a.get(col))
                break
        if doc_type == "rechnung" and st in ("paid", "bezahlt", "succeeded", "completed", "won"):
            ext_key = f"angebot:{aid}" if aid else ""
            if ext_key and ext_key in counted_paid_ext_ids:
                paid_dedup_skipped += 1
                continue
            if ext_key:
                counted_paid_ext_ids.add(ext_key)
            rechnungen_paid_eur += amt
            paid_eur += amt
            paid_count += 1
        elif doc_type == "angebot":
            angebote_sent_count += 1
            angebote_sent_eur += amt

    # Resolve reverse angebot->deal links (in case a paid rechnung appeared before its parent angebot row)
    for offer_ref in paid_rechnung_offer_ids:
        if offer_ref in angebot_deal_by_id:
            linked_paid_deal_ids.add(angebot_deal_by_id[offer_ref])

    # Collect live deal<->rechnung links via deal_id (canonical) and offer_id bridge (never assume offer_id == rechnung.id alone)
    for d in deals_rows:
        d_offer = str(d.get("offer_id") or "").strip()
        d_id = str(d.get("id") or "").strip()
        if not d_id:
            continue
        if (
            d_id in linked_paid_deal_ids
            or (d_offer and (d_offer in paid_rechnung_ids or d_offer in paid_rechnung_offer_ids))
        ):
            linked_paid_deal_ids.add(d_id)

    # 1c. Synced cockpit.revenue_events (strict dedup against live orders, live Rechnungen & linked deals!)
    if cockpit_rev:
        # First pass: collect invoice metadata links inside cockpit_rev itself (in case live angebote wasn't loaded)
        for ev in cockpit_rev:
            src = str(ev.get("source") or "").lower()
            ext = str(ev.get("external_id") or "")
            st = str(ev.get("status") or "").lower()
            meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}
            if src == "angebot" and st == "paid" and str(meta.get("doc_type") or "").lower() == "rechnung":
                raw_aid = ext.removeprefix("angebot:")
                if raw_aid:
                    paid_rechnung_ids.add(raw_aid)
                if meta.get("number"):
                    paid_rechnung_numbers.add(str(meta["number"]).strip())
                if meta.get("deal_id") is not None:
                    linked_paid_deal_ids.add(str(meta["deal_id"]).strip())
                for okey in ("offer_id", "angebot_id", "source_offer_id"):
                    if meta.get(okey) is not None and str(meta[okey]).strip():
                        paid_rechnung_offer_ids.add(str(meta[okey]).strip())

        for offer_ref in paid_rechnung_offer_ids:
            if offer_ref in angebot_deal_by_id:
                linked_paid_deal_ids.add(angebot_deal_by_id[offer_ref])

        for ev in cockpit_rev:
            src = str(ev.get("source") or "").lower()
            ext = str(ev.get("external_id") or "")
            st = str(ev.get("status") or "").lower()
            amt = _safe_float(ev.get("amount_eur"))
            meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}

            if "zentrale_kasse" in ext or "kasse" in str(ev.get("product") or "").lower():
                has_d1_kasse = True
                checkouts_started += 1
            if "termin" in ext or "termin" in str(ev.get("product") or "").lower():
                has_termin_d1 = True

            if src == "profilfoto_v2" and pf_orders_period:
                if st == "paid" and amt > 0:
                    paid_dedup_skipped += 1
                continue  # Already counted live without double-counting
            if ext and ext in counted_paid_ext_ids:
                if st == "paid" and amt > 0:
                    paid_dedup_skipped += 1
                continue  # Q-01: Already counted from live source (e.g. claw.angebote)
            if src == "angebot" and meta.get("number") and str(meta["number"]).strip() in paid_rechnung_numbers:
                if st == "paid" and amt > 0:
                    paid_dedup_skipped += 1
                continue  # Q-01: Same invoice number already counted live
            if ext.startswith("crm_deal:"):
                raw_deal_id = ext.removeprefix("crm_deal:").strip()
                offer_ref = str(meta.get("offer_id") or "").strip()
                if (
                    meta.get("is_zombie")
                    or meta.get("superseded_by_angebot")
                    or (raw_deal_id and raw_deal_id in linked_paid_deal_ids)
                    or (offer_ref and (offer_ref in paid_rechnung_ids or offer_ref in paid_rechnung_offer_ids))
                ):
                    if st == "paid" and amt > 0:
                        paid_dedup_skipped += 1
                    continue  # Never count zombie or invoice-superseded deals twice/thrice

            if st == "paid" and amt > 0:
                if ext:
                    counted_paid_ext_ids.add(ext)
                if src == "appstore":
                    app_revenue_eur += amt
                elif src == "angebot" and str(meta.get("doc_type") or "").lower() == "rechnung":
                    rechnungen_paid_eur += amt
                paid_eur += amt
                paid_count += 1
                if src == "profilfoto_v2":
                    pf_paid_eur += amt
                    checkouts_started += 1
                    if amt >= 28.5:
                        pf_29_plus_count += 1

    # Zombie deals awareness (explicitly excluded from Cash Header!)
    zombie_deals_count = sum(1 for d in deals_rows if _is_deal_zombie(d, today))

    # 3. Warme Replies
    warm_replies = 0
    has_quickly_in_outreach_table = False
    if cockpit_outreach:
        for row in cockpit_outreach:
            ch = str(row.get("channel") or "").lower()
            if ch == "quickly":
                has_quickly_in_outreach_table = True
            warm_replies += _safe_int(row.get("pos_replies"))
    if not has_quickly_in_outreach_table:
        warm_replies += _safe_int(quickly_live.get("totals", {}).get("positive"))

    crm_warm_period = 0
    crm_meetings_period = 0
    for c in contacts_rows:
        st = str(c.get("overall_status") or "").lower()
        if _in_range(c.get("updated_at") or c.get("created_at")):
            if st in ("warm", "hot"):
                crm_warm_period += 1
            elif st == "meeting":
                crm_meetings_period += 1
    if warm_replies == 0 and crm_warm_period > 0:
        warm_replies = crm_warm_period

    # 4. Qualifizierte Test-Starts
    test_starts_from_table = (
        sum(_safe_int(r.get("total_starts")) for r in cockpit_test_starts)
        if cockpit_test_starts
        else 0
    )
    pf_gens_period_users = {
        str(r.get("user_id"))
        for r in pf_gens
        if r.get("user_id") is not None and _in_range(r.get("created_at"))
    }
    kk_pdfs = _safe_int(kk_gesamt.get("gefolgt_pdf"))
    kk_hot = _safe_int(kk_gesamt.get("crm_heiss"))
    qualified_test_starts = test_starts_from_table + len(pf_gens_period_users) + kk_pdfs

    # 5. Termine / Angebote raus
    termin_events_count = 0
    if cockpit_rev:
        termin_events_count = sum(
            _safe_int(ev.get("quantity"), 1)
            for ev in cockpit_rev
            if "termin" in str(ev.get("external_id") or "").lower()
            or "termin" in str(ev.get("product") or "").lower()
        )
    appointments_offers = angebote_sent_count + termin_events_count + crm_meetings_period

    # Honest gaps for not-yet-connected D1 sources
    if not has_d1_kasse:
        gaps.append(
            _gap(
                "Cloudflare D1 zentrale-kasse",
                "Shop-Checkouts & bezahlte Shop-Käufe noch nicht im Cockpit-Sync",
                "D1 zentrale-kasse über cockpit-desktop-export.py anbinden",
            )
        )
    if not has_termin_d1:
        gaps.append(
            _gap(
                "Cloudflare D1 termin-booking",
                "Gebuchte Termine (termin.ki-automatisieren.de) fehlen noch im Cockpit-Sync",
                "D1 termin-booking über cockpit-desktop-export.py anbinden",
            )
        )
    if not cockpit_test_starts:
        gaps.append(
            _gap(
                "D1 Test-Starts (kunden./musikcheck./buero.)",
                "cockpit.test_starts_daily enthält im Zeitraum noch keine D1-Scans/Demos",
                "cockpit-desktop-export.py um D1-Test-Starts erweitern",
            )
        )

    paid_eur = round(paid_eur, 2)
    pf_paid_eur = round(pf_paid_eur, 2)
    angebote_sent_eur = round(angebote_sent_eur, 2)

    # 3 Spur-Ampeln aus FOKUS-KANBAN.md (Tor 10.01.2027)
    spur1_val = round(rechnungen_paid_eur + angebote_sent_eur, 2)
    spur1_tone = "green" if spur1_val >= 2500 else ("amber" if (spur1_val > 0 or warm_replies >= 3) else "red")
    spur2_tone = "green" if (qualified_test_starts >= 15 and (appointments_offers >= 2 or kk_hot >= 3)) else ("amber" if (kk_pdfs > 0 or qualified_test_starts > 0) else "red")
    spur3_tone = "green" if (pf_paid_eur >= 200 and pf_29_plus_count >= 3 and app_revenue_eur > 7.98) else ("amber" if (pf_paid_eur > 0 or len(pf_gens_period_users) > 0) else "red")

    spuren = [
        {
            "id": "spur_1",
            "label": "Spur 1 · Bestand & Freelance",
            "tone": spur1_tone,
            "summary": f"{angebote_sent_count} Angebote ({int(round(angebote_sent_eur))} €) · {warm_replies} warme Replies",
            "target": "Tor 10.01.: ≥ 2.500 € oder ≥ 2 Einsätze",
        },
        {
            "id": "spur_2",
            "label": "Spur 2 · @ki.karte & Demos",
            "tone": spur2_tone,
            "summary": f"{qualified_test_starts} Test-Starts · {kk_hot} Heiß/CRM · {appointments_offers} Termine/Ang.",
            "target": "Tor 10.01.: ≥ 15 Test-Starts & ≥ 3 Käufe / ≥ 2 Termine",
        },
        {
            "id": "spur_3",
            "label": "Spur 3 · Motor Check & Profilfoto",
            "tone": spur3_tone,
            "summary": f"Profilfoto {pf_paid_eur:.2f} € ({pf_29_plus_count}× 29€+) · App {app_revenue_eur:.2f} €",
            "target": "Tor 10.01.: ≥ 200 € Profilfoto & > 7,98 € Motor Check",
        },
    ]

    result = {
        "area": "cash_summary",
        "period": period_key,
        "date_from": date_from_str,
        "date_to": date_to_str,
        "updated_at": _now_iso(),
        "metrics": [
            {
                "key": "paid_revenue_eur",
                "label": "€ bezahlt",
                "value": paid_eur,
                "unit": "eur",
                "sublabel": f"{paid_count} Zahlungen",
            },
            {
                "key": "checkouts_started",
                "label": "Checkouts",
                "value": checkouts_started,
                "unit": "count",
                "sublabel": "gestartet (alle Status)",
            },
            {
                "key": "warm_replies",
                "label": "Warme Replies",
                "value": warm_replies,
                "unit": "count",
                "sublabel": "Outreach & Inbox",
            },
            {
                "key": "qualified_test_starts",
                "label": "Test-Starts",
                "value": qualified_test_starts,
                "unit": "count",
                "sublabel": "Generierungen & PDFs",
            },
            {
                "key": "appointments_offers",
                "label": "Termine / Ang.",
                "value": appointments_offers,
                "unit": "count",
                "sublabel": f"{angebote_sent_count} Ang. · {termin_events_count + crm_meetings_period} Term.",
            },
        ],
        "spuren": spuren,
        "meta": {
            "zombie_deals_excluded": zombie_deals_count,
            "paid_dedup_skipped": paid_dedup_skipped,
            "pf_orders_connected": pf_orders_ok,
            "pf_orders_rows": len(pf_orders),
        },
        "gaps": gaps,
    }
    _cache_set(cache_key, result)
    return result


# ── 8. 1-GEHIRN-SYSTEM (/api/mobile/hub/gehirn & /timeline) ──────────────────

GEHIRN_VALID_STATUSES = (
    "AKTIV",
    "WARTET_AUF_SAFAK",
    "IN_MESSUNG",
    "GESPERRT",
    "BEERDIGT",
)
GEHIRN_VALID_TYPEN = (
    "SWARM",
    "MD",
    "STRATEGIE",
    "AUDIT",
    "DECISION",
    "RELEASE",
    "MILESTONE",
    "BLOCKER",
)
GEHIRN_GITHUB_DEFAULT_REPO = "TRW123123/safak-gehirn"
GEHIRN_GITHUB_DEFAULT_BRANCH = "main"
GEHIRN_GITHUB_TTL_SECONDS = 300.0
_GEHIRN_EINGANG_MAX_FILES = 40

_GEHIRN_SECRET_PATTERNS = (
    re.compile(
        r"\b(?:sk-|sk_live_|sk_test_|ghp_|gho_|github_pat_|xoxb-|xoxp-|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.eyJ)"
    ),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)

# Runtime fallback store ONLY for SQLite/unit tests when Postgres `cockpit.gehirn_timeline` cannot exist
_gehirn_runtime_timeline: dict[str, list[dict[str, Any]]] = {}


class GehirnPersistenceError(RuntimeError):
    """Raised when persisting a 1-Gehirn timeline entry to Postgres fails (Q-02)."""


def _is_gehirn_memory_fallback_allowed(db: Optional[AsyncSession]) -> bool:
    """Allow RAM fallback ONLY for SQLite/unit tests. Hard-blocked in production / Postgres."""
    env_name = (
        os.getenv("APP_ENV") or os.getenv("ENV") or os.getenv("ENVIRONMENT") or ""
    ).strip().lower()
    if env_name in ("prod", "production"):
        return False
    if db is not None:
        try:
            bind = db.get_bind()
            dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
            # Hard-block memory fallback for any real non-SQLite database (e.g. Postgres),
            # even if GEHIRN_ALLOW_MEMORY_FALLBACK=1 is accidentally set in prod env.
            return dialect_name == "sqlite"
        except Exception:
            return False
    return os.getenv("GEHIRN_ALLOW_MEMORY_FALLBACK") == "1"


def clear_gehirn_runtime_store() -> None:
    """Reset in-memory fallback timeline entries (used by unit tests)."""
    _gehirn_runtime_timeline.clear()


def _invalidate_gehirn_cache() -> None:
    for k in [key for key in _cockpit_cache.keys() if key.startswith("gehirn:")]:
        _cockpit_cache.pop(k, None)


def _contains_secret(value: str) -> bool:
    for pat in _GEHIRN_SECRET_PATTERNS:
        if pat.search(value):
            return True
    return False


def _resolve_gehirn_seed_path() -> Optional[Path]:
    candidates: list[Path] = []
    env_p = os.getenv("GEHIRN_INDEX_PATH", "").strip()
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(Path("C:/Users/User/Projects/system/gehirn-index.json"))
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "gehirn-index.json")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _resolve_live_schalter_path() -> Optional[Path]:
    candidates: list[Path] = []
    env_p = os.getenv("LIVE_SCHALTER_PATH", "").strip()
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(Path("C:/Users/User/Projects/system/LIVE-SCHALTER.json"))
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "live-schalter.json")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _load_json_file_safe(path: Optional[Path]) -> Optional[dict[str, Any]]:
    if path is None:
        return None
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        log.warning("Could not load JSON from %s: %s", path, exc)
        return None


def _resolve_gehirn_eingang_dir() -> Optional[Path]:
    candidates: list[Path] = []
    env_p = os.getenv("GEHIRN_EINGANG_DIR", "").strip()
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(Path("C:/Users/User/Claude/state/safak-gehirn-sync/eingang"))
    candidates.append(Path("C:/Users/User/Projects/system/eingang"))
    for p in candidates:
        if p.is_dir():
            return p
    return None


def _gehirn_github_config() -> tuple[str, str, str]:
    token = (
        os.getenv("GEHIRN_GITHUB_TOKEN", "").strip()
        or os.getenv("GITHUB_TOKEN", "").strip()
    )
    repo = os.getenv("GEHIRN_GITHUB_REPO", GEHIRN_GITHUB_DEFAULT_REPO).strip() or GEHIRN_GITHUB_DEFAULT_REPO
    branch = os.getenv("GEHIRN_GITHUB_BRANCH", GEHIRN_GITHUB_DEFAULT_BRANCH).strip() or GEHIRN_GITHUB_DEFAULT_BRANCH
    return token, repo, branch


def _gehirn_github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "quickly-cockpit/1.0",
    }


def _decode_github_file_content(payload: dict[str, Any]) -> Optional[str]:
    if not isinstance(payload, dict):
        return None
    raw_content = payload.get("content")
    if isinstance(raw_content, str) and raw_content:
        encoding = str(payload.get("encoding") or "base64").lower()
        if encoding == "base64":
            try:
                return base64.b64decode(raw_content).decode("utf-8-sig")
            except Exception as exc:
                log.warning("Could not base64-decode GitHub file %s: %s", payload.get("path"), exc)
                return None
        return raw_content
    return None


def _classify_signal_typ(
    *,
    explicit_typ: str,
    filename: str,
    absender: str,
    titel: str,
) -> str:
    typ_up = (explicit_typ or "").strip().upper()
    if typ_up in ("HEARTBEAT", "HERMES", "CODEX", "CLAUDE", "ANTIGRAVITY", "SAFAK", "BLOCKER", "AUDIT", "MILESTONE", "RELEASE", "DECISION"):
        return typ_up
    hay = f"{filename} {absender} {titel} {explicit_typ}".lower()
    if "heartbeat" in hay:
        return "HEARTBEAT"
    if "codex" in hay:
        return "CODEX"
    if "hermes" in hay or "chief-bot" in hay or "direktor" in hay:
        return "HERMES"
    if "claude" in hay:
        return "CLAUDE"
    if "antigravity" in hay:
        return "ANTIGRAVITY"
    if "safak" in hay:
        return "SAFAK"
    return typ_up or "SIGNAL"


def _extract_signal_auszug(body_lines: list[str], max_len: int = 220) -> str:
    chunks: list[str] = []
    for raw_line in body_lines:
        line = raw_line.strip()
        if not line:
            if chunks:
                break
            continue
        if line.startswith("#") or line.startswith("---"):
            continue
        # Skip leading metadata bullets like "- **Bot:** `chief-bot`"
        if re.match(
            r"^(?:-\s*)?\*\*(?:Bot|Absender|Author|Autor|Quelle|Sender|Zeit(?:\s*\(UTC\))?|Datum|Date|Job-ID|Status|Typ|Type|Projekt(?:_id)?):\*\*",
            line,
            re.IGNORECASE,
        ):
            continue
        cleaned = re.sub(r"`([^`]+)`", r"\1", line)
        cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
        cleaned = re.sub(r"^\s*[-*]\s+", "", cleaned).strip()
        if cleaned:
            chunks.append(cleaned)
        if sum(len(c) for c in chunks) >= max_len:
            break
    summary = " ".join(chunks).strip()
    if len(summary) > max_len:
        summary = summary[: max_len - 1].rstrip() + "…"
    return summary


def parse_eingang_signal(
    filename: str,
    raw_content: str,
    *,
    html_url: Optional[str] = None,
) -> dict[str, Any]:
    """Parse an `eingang/*.md` signal file into a structured Signal-Inbox item."""
    content = str(raw_content or "").lstrip("\ufeff")
    lines = content.splitlines()

    fm: dict[str, str] = {}
    body_start = 0
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                body_start = idx + 1
                break
            m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.+)$", lines[idx])
            if m:
                val = m.group(2).strip().strip('"').strip("'")
                fm[m.group(1).lower()] = val

    body_lines = lines[body_start:]
    body_text = "\n".join(body_lines)

    h1_line = next((ln.strip() for ln in body_lines if re.match(r"^#\s+\S", ln.strip())), "")
    titel = (
        fm.get("titel")
        or fm.get("title")
        or (re.sub(r"^#+\s+", "", h1_line).strip() if h1_line else re.sub(r"\.md$", "", filename, flags=re.IGNORECASE))
    )

    zeit_match = re.search(
        r"^\s*(?:-\s*)?\*\*(?:Zeit(?:\s*\(UTC\))?|Datum|Date):\*\*\s*`?([0-9]{4}-[0-9]{2}-[0-9]{2}[^\s`]*)`?",
        body_text,
        re.IGNORECASE | re.MULTILINE,
    )
    file_date_match = re.search(r"(\d{4}-\d{2}-\d{2})", filename)
    zeit_raw = (
        fm.get("zeit")
        or (zeit_match.group(1) if zeit_match else "")
        or fm.get("datum")
        or fm.get("date")
        or (file_date_match.group(1) if file_date_match else "")
    )
    datum = (
        (fm.get("datum") or "")[:10]
        or (fm.get("date") or "")[:10]
        or (zeit_raw[:10] if len(zeit_raw) >= 10 else "")
        or (file_date_match.group(1) if file_date_match else "")
    )

    sender_match = re.search(
        r"^\s*(?:-\s*)?\*\*(?:Bot|Absender|Author|Autor|Quelle|Sender):\*\*\s*`?([^`\r\n]+?)`?\s*$",
        body_text,
        re.IGNORECASE | re.MULTILINE,
    )
    prefix_match = re.match(
        r"^(?:\d{4}-\d{2}-\d{2}-)?(hermes|heartbeat|codex(?:-cloud)?|claude|antigravity|safak)-",
        filename,
        re.IGNORECASE,
    )
    absender = (
        fm.get("absender")
        or fm.get("author")
        or fm.get("bot")
        or (sender_match.group(1).strip() if sender_match else "")
        or (prefix_match.group(1).lower() if prefix_match else "")
        or "unbekannt"
    )

    explicit_status = re.search(
        r"^\s*(?:-\s*)?\*\*Status:\*\*\s*`?([A-Za-z0-9_-]+)`?",
        body_text,
        re.IGNORECASE | re.MULTILINE,
    ) or re.search(r"\bStatus:\s*`([A-Za-z0-9_-]+)`", body_text, re.IGNORECASE)
    status = (
        fm.get("status")
        or (explicit_status.group(1).lower() if explicit_status else "")
        or ""
    )
    if not status:
        if re.search(r"\b(?:blockiert|blocked|blocker)\b", titel, re.IGNORECASE):
            status = "blocked"
        elif re.search(r"\b(?:done|erledigt|abgeschlossen)\b", titel, re.IGNORECASE):
            status = "done"
        elif re.search(r"\bdelegiert\b", titel, re.IGNORECASE):
            status = "delegiert"
        else:
            status = "offen"

    projekt_match = re.search(
        r"^\s*(?:-\s*)?\*\*Projekt(?:_id)?:\*\*\s*`?([A-Za-z0-9_-]+)`?",
        body_text,
        re.IGNORECASE | re.MULTILINE,
    )
    projekt_id = (
        fm.get("projekt_id")
        or fm.get("project_id")
        or fm.get("project")
        or (projekt_match.group(1).strip() if projekt_match else "")
        or None
    )

    quelle_match = re.search(
        r"^\s*(?:-\s*)?\*\*Quelle:\*\*\s*`?([^`\r\n]+?)`?\s*$",
        body_text,
        re.IGNORECASE | re.MULTILINE,
    )
    quelle = fm.get("quelle") or (quelle_match.group(1).strip() if quelle_match else "")

    typ = _classify_signal_typ(
        explicit_typ=fm.get("typ") or fm.get("type") or "",
        filename=filename,
        absender=absender,
        titel=titel,
    )

    return {
        "id": filename,
        "datei": filename,
        "titel": titel,
        "datum": datum,
        "zeit": zeit_raw or datum,
        "absender": absender,
        "typ": typ,
        "status": status.lower(),
        "projekt_id": projekt_id,
        "quelle": quelle,
        "auszug": _extract_signal_auszug(body_lines),
        "inhalt": content.strip(),
        "html_url": html_url,
    }


def _load_local_eingang_signals() -> list[dict[str, Any]]:
    eingang_dir = _resolve_gehirn_eingang_dir()
    if eingang_dir is None:
        return []
    signals: list[dict[str, Any]] = []
    try:
        files = sorted(
            (
                p
                for p in eingang_dir.iterdir()
                if p.is_file()
                and p.name.lower().endswith(".md")
                and p.name.lower() != "liesmich.md"
            ),
            key=lambda p: p.name,
            reverse=True,
        )[:_GEHIRN_EINGANG_MAX_FILES]
        for path in files:
            try:
                raw = path.read_text(encoding="utf-8-sig")
                signals.append(parse_eingang_signal(path.name, raw))
            except Exception as exc:
                log.warning("Could not read local eingang file %s: %s", path, exc)
    except Exception as exc:
        log.warning("Could not list local eingang dir %s: %s", eingang_dir, exc)
    signals.sort(key=lambda s: (s.get("zeit") or s.get("datum") or "", s.get("datei") or ""), reverse=True)
    return signals


async def _fetch_gehirn_github_snapshot() -> Optional[dict[str, Any]]:
    """Fetch `gehirn-index.json`, `LIVE-SCHALTER.json`, and `eingang/*.md` from GitHub.

    Cached in memory for 5 minutes (`GEHIRN_GITHUB_TTL_SECONDS`).
    Fail-safe: returns None if no token is configured or if GitHub is unreachable.
    """
    token, repo, branch = _gehirn_github_config()
    if not token:
        return None

    cache_key = f"gehirn:github_snapshot:{repo}:{branch}"
    hit, cached = _cache_get(cache_key, ttl=GEHIRN_GITHUB_TTL_SECONDS)
    if hit:
        return cached

    headers = _gehirn_github_headers(token)
    base_url = f"https://api.github.com/repos/{repo}/contents"

    async def _get_json(client: httpx.AsyncClient, rel_path: str) -> Any:
        resp = await client.get(
            f"{base_url}/{rel_path}",
            params={"ref": branch},
            headers=headers,
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    gehirn_index: Optional[dict[str, Any]] = None
    live_schalter: Optional[dict[str, Any]] = None
    eingang_signals: Optional[list[dict[str, Any]]] = None

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            idx_res, ls_res, dir_res = await asyncio.gather(
                _get_json(client, "gehirn-index.json"),
                _get_json(client, "LIVE-SCHALTER.json"),
                _get_json(client, "eingang"),
                return_exceptions=True,
            )

            if isinstance(idx_res, dict):
                decoded = _decode_github_file_content(idx_res)
                if decoded:
                    parsed = json.loads(decoded)
                    if isinstance(parsed, dict):
                        gehirn_index = parsed
            elif isinstance(idx_res, BaseException):
                log.warning("GitHub fetch gehirn-index.json failed: %s", idx_res)

            if isinstance(ls_res, dict):
                decoded = _decode_github_file_content(ls_res)
                if decoded:
                    parsed = json.loads(decoded)
                    if isinstance(parsed, dict):
                        live_schalter = parsed
            elif isinstance(ls_res, BaseException):
                log.warning("GitHub fetch LIVE-SCHALTER.json failed: %s", ls_res)

            if isinstance(dir_res, list):
                md_entries = [
                    item
                    for item in dir_res
                    if isinstance(item, dict)
                    and item.get("type") == "file"
                    and str(item.get("name") or "").lower().endswith(".md")
                    and str(item.get("name") or "").lower() != "liesmich.md"
                ]
                md_entries.sort(key=lambda it: str(it.get("name") or ""), reverse=True)
                md_entries = md_entries[:_GEHIRN_EINGANG_MAX_FILES]

                sem = asyncio.Semaphore(6)

                async def _fetch_signal_entry(entry: dict[str, Any]) -> Optional[dict[str, Any]]:
                    rel_path = str(entry.get("path") or f"eingang/{entry.get('name')}")
                    async with sem:
                        try:
                            file_payload = await _get_json(client, rel_path)
                            if not isinstance(file_payload, dict):
                                return None
                            decoded_md = _decode_github_file_content(file_payload)
                            if decoded_md is None:
                                return None
                            return parse_eingang_signal(
                                str(entry.get("name") or Path(rel_path).name),
                                decoded_md,
                                html_url=entry.get("html_url") or file_payload.get("html_url"),
                            )
                        except Exception as exc:
                            log.warning("GitHub fetch %s failed: %s", rel_path, exc)
                            return None

                fetched_list = await asyncio.gather(*(_fetch_signal_entry(e) for e in md_entries))
                eingang_signals = [item for item in fetched_list if item is not None]
                eingang_signals.sort(
                    key=lambda s: (s.get("zeit") or s.get("datum") or "", s.get("datei") or ""),
                    reverse=True,
                )
            elif isinstance(dir_res, BaseException):
                log.warning("GitHub fetch eingang/ failed: %s", dir_res)
    except Exception as exc:
        log.warning("GitHub live pull for safak-gehirn failed; falling back to local seed: %s", exc)
        return None

    if gehirn_index is None and live_schalter is None and eingang_signals is None:
        return None

    snapshot = {
        "repo": repo,
        "branch": branch,
        "fetched_at": _now_iso(),
        "gehirn_index": gehirn_index,
        "live_schalter": live_schalter,
        "eingang": eingang_signals,
    }
    _cache_set(cache_key, snapshot)
    return snapshot


def _normalize_live_schalter(raw: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not raw:
        return {
            "bau_stopp": True,
            "bau_stopp_bis": "2027-01-10",
            "guard_modus": "warn",
            "s21_an": ["ki.karte", "autohaus.video", "autohausvideo"],
            "s21_s9_gesperrt": [],
            "cloud_fabriken": "AUS",
            "updated_at": None,
        }
    return {
        "bau_stopp": bool(raw.get("bau_stopp", True)),
        "bau_stopp_bis": raw.get("bau_stopp_bis"),
        "guard_modus": str(raw.get("guard_modus") or "warn"),
        "s21_an": list(raw.get("s21_an") or []),
        "s21_an_hinweis": raw.get("s21_an_hinweis"),
        "s21_s9_gesperrt": list(raw.get("s21_s9_gesperrt") or []),
        "cloud_fabriken": str(raw.get("cloud_fabriken") or "AUS"),
        "outreach_routinen_an": list(raw.get("outreach_routinen_an") or []),
        "grokbot": raw.get("grokbot") if isinstance(raw.get("grokbot"), dict) else {},
        "updated_at": raw.get("updated_at"),
    }


def _load_live_schalter(github_raw: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    raw = github_raw if isinstance(github_raw, dict) else _load_json_file_safe(_resolve_live_schalter_path())
    return _normalize_live_schalter(raw)


def _normalize_gehirn_project(raw: dict[str, Any]) -> dict[str, Any]:
    anchors = raw.get("daten_anker")
    if isinstance(anchors, str):
        try:
            anchors = json.loads(anchors)
        except Exception:
            anchors = []
    if not isinstance(anchors, list):
        anchors = []
    timeline = raw.get("timeline")
    if not isinstance(timeline, list):
        timeline = []
    norm_timeline: list[dict[str, Any]] = []
    for t in timeline:
        if not isinstance(t, dict):
            continue
        d_str = _iso_date_only(t.get("datum")) or str(t.get("datum") or "")
        norm_timeline.append(
            {
                "id": t.get("id"),
                "datum": d_str,
                "typ": str(t.get("typ") or "MD").upper(),
                "titel": str(t.get("titel") or ""),
                "zusammenfassung": str(t.get("zusammenfassung") or ""),
                "quelle": str(t.get("quelle") or ""),
                "author_modell": str(t.get("author_modell") or t.get("author") or "system"),
            }
        )
    norm_timeline.sort(key=lambda x: (x["datum"], x.get("id") or 0), reverse=True)
    return {
        "id": str(raw.get("id") or ""),
        "nr": _safe_int(raw.get("nr")),
        "name": str(raw.get("name") or ""),
        "kategorie": str(raw.get("kategorie") or "Allgemein"),
        "status": str(raw.get("status") or "AKTIV").upper(),
        "kurzstand": str(raw.get("kurzstand") or ""),
        "naechster_schritt": str(raw.get("naechster_schritt") or "").strip(),
        "owner_modell": str(raw.get("owner_modell") or ""),
        "daten_anker": anchors,
        "timeline": norm_timeline,
    }


def _merge_gehirn_timelines(*sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge timeline entries across seed JSON, Postgres, and test RAM store without duplicates."""
    merged: list[dict[str, Any]] = []
    index_by_sig: dict[tuple[str, str, str, str], int] = {}
    for entries in sources:
        for t in entries:
            if not isinstance(t, dict):
                continue
            d_str = _iso_date_only(t.get("datum")) or str(t.get("datum") or "")
            typ_str = str(t.get("typ") or "MD").upper()
            titel_str = str(t.get("titel") or "").strip().lower()
            quelle_str = str(t.get("quelle") or "").strip().lower()
            sig = (d_str, typ_str, titel_str, quelle_str)
            if sig in index_by_sig:
                existing = merged[index_by_sig[sig]]
                # Prefer entries with a real DB id over seed entries without id
                if existing.get("id") is None and t.get("id") is not None:
                    merged[index_by_sig[sig]] = t
                continue
            index_by_sig[sig] = len(merged)
            merged.append(t)
    return merged


async def _load_all_gehirn_projects(
    db: Optional[AsyncSession],
    *,
    github_index: Optional[dict[str, Any]] = None,
) -> tuple[list[dict[str, Any]], str]:
    """Load projects by ALWAYS merging Postgres `cockpit.gehirn_*` onto `gehirn-index.json` (Q-03).

    Prefers live GitHub `gehirn-index.json` when available, with automatic fail-safe fallback
    to the local seed file. Guarantees that adding a single row to Postgres NEVER hides the
    remaining JSON projects or discards existing historical JSON timeline entries.
    """
    pg_projects = await _query_cockpit_table(
        db,
        """
        SELECT id, nr, name, kategorie, status, kurzstand, owner_modell, daten_anker
        FROM cockpit.gehirn_projekte
        ORDER BY nr ASC
        """,
    )
    pg_timeline = await _query_cockpit_table(
        db,
        """
        SELECT id, projekt_id, datum, typ, titel, zusammenfassung, quelle, author_modell
        FROM cockpit.gehirn_timeline
        ORDER BY datum DESC, id DESC
        """,
    )

    tl_by_pid: dict[str, list[dict[str, Any]]] = {}
    if pg_timeline:
        for row in pg_timeline:
            pid = str(row.get("projekt_id") or "")
            tl_by_pid.setdefault(pid, []).append(row)

    used_github = isinstance(github_index, dict) and isinstance(github_index.get("projekte"), list)
    seed = github_index if used_github else _load_json_file_safe(_resolve_gehirn_seed_path())
    seed_list = [item for item in ((seed or {}).get("projekte") or []) if isinstance(item, dict)]
    by_id: dict[str, dict[str, Any]] = {}
    seed_ids: set[str] = set()

    for item in seed_list:
        pid = str(item.get("id") or "")
        if not pid:
            continue
        seed_ids.add(pid)
        by_id[pid] = dict(item)

    pg_ids: set[str] = set()
    if pg_projects:
        for row in pg_projects:
            pid = str(row.get("id") or "")
            if not pid:
                continue
            pg_ids.add(pid)
            base = by_id.get(pid, {})
            merged_row = {**base, **row}
            # Keep seed daten_anker if Postgres row has empty list
            if not merged_row.get("daten_anker") and base.get("daten_anker"):
                merged_row["daten_anker"] = base["daten_anker"]
            # Keep naechster_schritt from seed/GitHub when Postgres row does not carry it
            if not merged_row.get("naechster_schritt") and base.get("naechster_schritt"):
                merged_row["naechster_schritt"] = base["naechster_schritt"]
            # Preserve seed timeline so merging adds Postgres entries on top
            if base.get("timeline"):
                merged_row["timeline"] = base["timeline"]
            by_id[pid] = merged_row

    projects: list[dict[str, Any]] = []
    for pid, item in by_id.items():
        combined_tl = _merge_gehirn_timelines(
            list(item.get("timeline") or []),
            list(tl_by_pid.get(pid, [])),
            list(_gehirn_runtime_timeline.get(pid, [])),
        )
        projects.append(_normalize_gehirn_project({**item, "timeline": combined_tl}))

    projects.sort(key=lambda p: p["nr"])
    if used_github:
        source = "github_merged" if pg_ids else "github_live"
    elif pg_ids and seed_ids and seed_ids.issubset(pg_ids):
        source = "postgres"
    elif pg_ids:
        source = "postgres_merged"
    else:
        source = "seed_json"
    return projects, source


async def get_gehirn_cockpit(
    db: Optional[AsyncSession],
    *,
    status: str = "all",
    typ: str = "all",
    q: Optional[str] = None,
) -> dict[str, Any]:
    """Return 1-Gehirn-System project index, Live-Schalter banner, Signal-Inbox, facets & filtered results."""
    st_f = (status or "all").strip().upper()
    if st_f == "ALL":
        st_f = "all"
    typ_f = (typ or "all").strip().upper()
    if typ_f == "ALL":
        typ_f = "all"
    q_clean = (q or "").strip()
    cache_key = f"gehirn:{st_f}:{typ_f}:{q_clean.lower()}"
    hit, cached = _cache_get(cache_key, ttl=60.0)
    if hit:
        return cached

    token, gh_repo, gh_branch = _gehirn_github_config()
    gh_snapshot = await _fetch_gehirn_github_snapshot()
    all_projects, source = await _load_all_gehirn_projects(
        db,
        github_index=(gh_snapshot or {}).get("gehirn_index"),
    )
    live_schalter = _load_live_schalter((gh_snapshot or {}).get("live_schalter"))
    if gh_snapshot is not None and isinstance(gh_snapshot.get("eingang"), list):
        eingang_signals = list(gh_snapshot["eingang"])
    else:
        eingang_signals = _load_local_eingang_signals()

    # Global facets (always across all projects so UI filter badges show totals)
    by_status: dict[str, int] = {s: 0 for s in GEHIRN_VALID_STATUSES}
    by_typ: dict[str, int] = {t: 0 for t in GEHIRN_VALID_TYPEN}
    kategorien_set: set[str] = set()
    timeline_total = 0
    anchors_total = 0

    for p in all_projects:
        if p["status"] in by_status:
            by_status[p["status"]] += 1
        kategorien_set.add(p["kategorie"])
        anchors_total += len(p["daten_anker"])
        for t in p["timeline"]:
            timeline_total += 1
            if t["typ"] in by_typ:
                by_typ[t["typ"]] += 1

    # Filter projects
    q_low = q_clean.lower()
    filtered: list[dict[str, Any]] = []
    for p in all_projects:
        if st_f != "all" and p["status"] != st_f:
            continue
        if typ_f != "all":
            if not any(t["typ"] == typ_f for t in p["timeline"]):
                continue
        if q_low:
            hay_parts = [
                p["id"],
                f"#{p['nr']}",
                f"#{p['nr']:02d}",
                p["name"],
                p["kategorie"],
                p["kurzstand"],
                p.get("naechster_schritt") or "",
                p["owner_modell"],
            ]
            for a in p["daten_anker"]:
                hay_parts.append(str(a.get("label") or ""))
                hay_parts.append(str(a.get("pfad_oder_url") or ""))
            for t in p["timeline"]:
                hay_parts.append(t["titel"])
                hay_parts.append(t["zusammenfassung"])
            if q_low not in " ".join(hay_parts).lower():
                continue
        filtered.append(p)

    eingang_offen = sum(
        1
        for s in eingang_signals
        if str(s.get("status") or "offen").lower() not in ("done", "erledigt", "archived")
    )

    result = {
        "area": "gehirn",
        "updated_at": _now_iso(),
        "source": source,
        "github_sync": {
            "enabled": bool(token),
            "live": gh_snapshot is not None,
            "repo": gh_repo,
            "branch": gh_branch,
            "fetched_at": (gh_snapshot or {}).get("fetched_at"),
        },
        "prinzip": "Zeiger + Zeitstrahl statt Kopien",
        "live_schalter": live_schalter,
        "counts": {
            "total": len(all_projects),
            "filtered": len(filtered),
            "anchors_total": anchors_total,
            "timeline_total": timeline_total,
            "eingang_total": len(eingang_signals),
            "eingang_offen": eingang_offen,
            "by_status": by_status,
            "by_typ": by_typ,
        },
        "facets": {
            "statuses": list(GEHIRN_VALID_STATUSES),
            "typen": list(GEHIRN_VALID_TYPEN),
            "kategorien": sorted(kategorien_set),
        },
        "projekte": filtered,
        "eingang": eingang_signals,
    }
    _cache_set(cache_key, result)
    return result


async def add_gehirn_timeline_entry(
    db: Optional[AsyncSession],
    *,
    projekt_id: str,
    typ: str,
    titel: str,
    zusammenfassung: str = "",
    quelle: str = "",
    datum: Optional[str] = None,
    author_modell: str = "safak",
) -> dict[str, Any]:
    """Append a validated timeline milestone to a project in Postgres or fallback store."""
    pid_in = (projekt_id or "").strip()
    typ_clean = (typ or "").strip().upper()
    titel_clean = (titel or "").strip()
    zusammenfassung_clean = (zusammenfassung or "").strip()
    quelle_clean = (quelle or "").strip() or "quickly:/m/gehirn"
    author_clean = (author_modell or "safak").strip()[:64]
    datum_clean = (datum or "").strip() or _berlin_today().isoformat()

    if typ_clean not in GEHIRN_VALID_TYPEN:
        raise ValueError(f"Ungültiger Typ '{typ}'. Erlaubt: {', '.join(GEHIRN_VALID_TYPEN)}")
    if len(titel_clean) < 2:
        raise ValueError("Titel muss mindestens 2 Zeichen lang sein.")
    try:
        datum_date = date.fromisoformat(datum_clean)
    except ValueError as exc:
        raise ValueError("Datum muss im Format YYYY-MM-DD sein.") from exc

    combined_text = f"{titel_clean}\n{zusammenfassung_clean}\n{quelle_clean}"
    if _contains_secret(combined_text):
        raise ValueError("Potenzielles Secret erkannt — Eintrag wurde blockiert.")

    all_projects, _source = await _load_all_gehirn_projects(db)
    target = next((p for p in all_projects if p["id"].lower() == pid_in.lower()), None)
    if target is None:
        num_str = pid_in.lstrip("#")
        if num_str.isdigit():
            target = next((p for p in all_projects if p["nr"] == int(num_str)), None)
    if target is None:
        raise LookupError(f"Projekt '{projekt_id}' nicht gefunden.")

    canonical_pid = target["id"]
    entry = {
        "id": None,
        "datum": datum_date.isoformat(),
        "typ": typ_clean,
        "titel": titel_clean,
        "zusammenfassung": zusammenfassung_clean,
        "quelle": quelle_clean,
        "author_modell": author_clean,
    }

    allow_memory_fallback = _is_gehirn_memory_fallback_allowed(db)
    persisted_to = "memory_fallback"
    if db is not None and not allow_memory_fallback:
        async with _get_db_lock(db):
            try:
                # Q-03: Ensure parent project exists in Postgres (and read merge guarantees all 31 stay visible)
                await db.execute(
                    text(
                        """
                        INSERT INTO cockpit.gehirn_projekte
                            (id, nr, name, kategorie, status, kurzstand, owner_modell, daten_anker)
                        VALUES
                            (:id, :nr, :name, :kategorie, :status, :kurzstand, :owner_modell, CAST(:daten_anker AS jsonb))
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "id": target["id"],
                        "nr": target["nr"],
                        "name": target["name"],
                        "kategorie": target["kategorie"],
                        "status": target["status"],
                        "kurzstand": target["kurzstand"],
                        "owner_modell": target["owner_modell"],
                        "daten_anker": json.dumps(target["daten_anker"], ensure_ascii=False),
                    },
                )
                ins = await db.execute(
                    text(
                        """
                        INSERT INTO cockpit.gehirn_timeline
                            (projekt_id, datum, typ, titel, zusammenfassung, quelle, author_modell)
                        VALUES
                            (:projekt_id, :datum, :typ, :titel, :zusammenfassung, :quelle, :author_modell)
                        RETURNING id
                        """
                    ),
                    {
                        "projekt_id": canonical_pid,
                        "datum": datum_date,
                        "typ": typ_clean,
                        "titel": titel_clean,
                        "zusammenfassung": zusammenfassung_clean,
                        "quelle": quelle_clean,
                        "author_modell": author_clean,
                    },
                )
                new_id = ins.scalar_one_or_none()
                entry["id"] = new_id
                await db.commit()
                persisted_to = "postgres"
            except Exception as exc:
                log.exception(
                    "Failed to persist gehirn timeline entry for project %s", canonical_pid
                )
                try:
                    await db.rollback()
                except Exception:
                    pass
                # Q-02: NEVER return fake HTTP 201 + RAM fallback on real DB errors!
                raise GehirnPersistenceError(
                    "Meilenstein konnte nicht dauerhaft in der Datenbank gespeichert werden."
                ) from exc
    elif db is not None:
        # Unit-test / SQLite branch: attempt Postgres query only if tables exist, else test store
        async with _get_db_lock(db):
            try:
                async with db.begin_nested():
                    await db.execute(
                        text(
                            """
                            INSERT INTO cockpit.gehirn_projekte
                                (id, nr, name, kategorie, status, kurzstand, owner_modell, daten_anker)
                            VALUES
                                (:id, :nr, :name, :kategorie, :status, :kurzstand, :owner_modell, CAST(:daten_anker AS jsonb))
                            ON CONFLICT (id) DO NOTHING
                            """
                        ),
                        {
                            "id": target["id"],
                            "nr": target["nr"],
                            "name": target["name"],
                            "kategorie": target["kategorie"],
                            "status": target["status"],
                            "kurzstand": target["kurzstand"],
                            "owner_modell": target["owner_modell"],
                            "daten_anker": json.dumps(target["daten_anker"], ensure_ascii=False),
                        },
                    )
                    ins = await db.execute(
                        text(
                            """
                            INSERT INTO cockpit.gehirn_timeline
                                (projekt_id, datum, typ, titel, zusammenfassung, quelle, author_modell)
                            VALUES
                                (:projekt_id, :datum, :typ, :titel, :zusammenfassung, :quelle, :author_modell)
                            RETURNING id
                            """
                        ),
                        {
                            "projekt_id": canonical_pid,
                            "datum": datum_date,
                            "typ": typ_clean,
                            "titel": titel_clean,
                            "zusammenfassung": zusammenfassung_clean,
                            "quelle": quelle_clean,
                            "author_modell": author_clean,
                        },
                    )
                    new_id = ins.scalar_one_or_none()
                    entry["id"] = new_id
                await db.commit()
                persisted_to = "postgres"
            except Exception:
                persisted_to = "memory_fallback"

    if persisted_to != "postgres":
        entry["id"] = int(time.time() * 1000) % 1_000_000_000
        _gehirn_runtime_timeline.setdefault(canonical_pid, []).append(entry)

    _invalidate_gehirn_cache()
    return {
        "ok": True,
        "persisted_to": persisted_to,
        "projekt_id": canonical_pid,
        "entry": entry,
    }
