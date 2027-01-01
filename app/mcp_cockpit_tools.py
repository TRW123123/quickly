"""Read-only System Cockpit MCP tools (registered on ``/api/mcp`` via ``app.mcp_leads``).

Exposes 6 strictly read-only tools for AI sessions (Claude Code, Codex, Antigravity):
- ``cockpit_overview(period="30d")``
- ``cockpit_outreach(period="30d", channel="all", campaign_id=None)``
- ``cockpit_seo(period="30d", domain="all")``
- ``cockpit_retention(period="30d", brand="all", platform="all", piece_key=None)``
- ``cockpit_crm_revenue(period="30d", segment="all")``
- ``cockpit_data_gaps()``

Every tool returns the unified compact JSON contract:
``area``, ``period``, ``updated_at``, ``kpis``, ``funnel``, ``series``,
``breakdown``, ``alerts``, ``gaps``.

Delegation & fail-soft strategy:
1. If ``app.services.cockpit_service`` is installed (after merge with ``cockpit-api``),
   each tool delegates to its matching service function first.
2. Otherwise (isolated tests, pre-merge, or upstream error), each tool falls back
   cleanly to local ``quickly.*`` SQLAlchemy queries and read-only
   ``app.routers.command_center`` Supabase helpers. Missing env vars or upstream
   HTTP failures never crash a tool — they are surfaced in ``alerts`` and ``gaps``.
"""

from __future__ import annotations

import asyncio
import base64
import importlib
import inspect
import json
import logging
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import database as _adb
from app import time as time_provider
from app.mcp_leads import leads_mcp
from app.models import (
    BlocklistEntry,
    BounceEvent,
    Campaign,
    CampaignLead,
    CrmLead,
    EmailLog,
    Inbox,
    LeadReply,
    Notification,
    ReplyInbox,
)
from app.routers import command_center as cc

log = logging.getLogger("quickly.mcp_cockpit")

VALID_PERIODS: tuple[str, ...] = ("7d", "14d", "30d", "90d", "all")
VALID_CHANNELS: tuple[str, ...] = (
    "all",
    "quickly",
    "insta_autohaus",
    "insta_kiauto",
    "li_pratik",
    "li_meltem",
    "initiativ",
    "seo_geo_dm",
    "ki_karte_dm",
)
VALID_PLATFORMS: tuple[str, ...] = ("all", "ig", "tt", "yt", "fb")
_PLATFORM_ALIASES: dict[str, str] = {
    "all": "all",
    "ig": "ig",
    "instagram": "ig",
    "tt": "tt",
    "tiktok": "tt",
    "yt": "yt",
    "youtube": "yt",
    "fb": "fb",
    "facebook": "fb",
}
_PERIOD_DAYS: dict[str, int] = {"7d": 7, "14d": 14, "30d": 30, "90d": 90, "all": 365}
_SEVERITY_ORDER: dict[str, int] = {"error": 0, "warn": 1, "info": 2}
_NOTIFICATION_WARN_THRESHOLD = 5000


class CockpitValidationError(ValueError):
    """Invalid user input for a Cockpit MCP tool."""


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _validate_period(period: str | None) -> str:
    val = (period or "30d").strip().lower()
    if val not in VALID_PERIODS:
        raise CockpitValidationError(
            f"Invalid period '{period}'. Allowed: {', '.join(VALID_PERIODS)}"
        )
    return val


def _validate_channel(channel: str | None) -> str:
    val = (channel or "all").strip().lower()
    if val not in VALID_CHANNELS:
        raise CockpitValidationError(
            f"Invalid channel '{channel}'. Allowed: {', '.join(VALID_CHANNELS)}"
        )
    return val


def _validate_platform(platform: str | None) -> str:
    raw = (platform or "all").strip().lower()
    mapped = _PLATFORM_ALIASES.get(raw)
    if mapped is None:
        raise CockpitValidationError(
            f"Invalid platform '{platform}'. Allowed: {', '.join(VALID_PLATFORMS)}"
        )
    return mapped


def _validate_campaign_id(campaign_id: Any) -> int | None:
    if campaign_id is None:
        return None
    if isinstance(campaign_id, bool) or not isinstance(campaign_id, int) or campaign_id <= 0:
        raise CockpitValidationError("campaign_id must be a positive integer")
    return campaign_id


def _clean_filter(value: str | None, default: str = "all", max_len: int = 120) -> str:
    if value is None:
        return default
    cleaned = str(value).strip()
    if not cleaned:
        return default
    if len(cleaned) > max_len:
        raise CockpitValidationError(f"Filter value too long (max {max_len} chars)")
    return cleaned


def _period_cutoff(period: str) -> datetime | None:
    if period == "all":
        return None
    days = _PERIOD_DAYS.get(period, 30)
    return time_provider.utcnow() - timedelta(days=days)


def _rate_pct(count: int | float, parent_count: int | float | None) -> float | None:
    if parent_count is None:
        return 100.0 if count > 0 else 0.0
    if parent_count <= 0:
        return 0.0
    return round((float(count) / float(parent_count)) * 100.0, 2)


def _kpi(
    key: str,
    label: str,
    value: int | float,
    unit: str = "count",
    delta_pct: float | None = None,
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
    count: int,
    *,
    parent: str | None = None,
    parent_count: int | None = None,
    missing_reason: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "count": int(count),
        "parent": parent,
        "rate_pct": _rate_pct(count, parent_count) if missing_reason is None else None,
        "missing_reason": missing_reason,
    }


def _alert(severity: str, title: str, detail: str) -> dict[str, str]:
    sev = severity if severity in _SEVERITY_ORDER else "info"
    return {"severity": sev, "title": title, "detail": detail}


def _gap(
    metric: str,
    reason: str,
    action: str,
    *,
    area: str | None = None,
    severity: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {"metric": metric, "reason": reason, "action": action}
    if area:
        item["area"] = area
    if severity:
        item["severity"] = severity
    return item


def _build_response(
    *,
    area: str,
    period: str,
    kpis: list[dict[str, Any]],
    funnel: dict[str, Any],
    series: list[dict[str, Any]] | None = None,
    breakdown: list[dict[str, Any]] | None = None,
    alerts: list[dict[str, Any]] | None = None,
    gaps: list[dict[str, Any]] | None = None,
    source: str = "fallback",
) -> dict[str, Any]:
    return {
        "area": area,
        "period": period,
        "updated_at": _now_iso(),
        "source": source,
        "kpis": kpis,
        "funnel": funnel,
        "series": series or [],
        "breakdown": breakdown or [],
        "alerts": alerts or [],
        "gaps": gaps or [],
    }


def _normalize_service_payload(
    raw: dict[str, Any],
    *,
    area: str,
    period: str,
) -> dict[str, Any]:
    """Ensure payloads delegated from ``app.services.cockpit_service`` match the MCP contract."""
    kpis = list(raw.get("kpis") or [])
    gaps = list(raw.get("gaps") or [])
    if area == "data_gaps" and not kpis:
        kpis = [_kpi("gaps_total", "Offene Datenlücken", len(gaps), "count")]
    out = {
        "area": area,
        "period": raw.get("period") or period,
        "updated_at": raw.get("updated_at") or _now_iso(),
        "source": "cockpit_service",
        "kpis": kpis,
        "funnel": raw.get("funnel") or {"title": area, "stages": []},
        "series": list(raw.get("series") or []),
        "breakdown": list(raw.get("breakdown") or []),
        "alerts": list(raw.get("alerts") or []),
        "gaps": gaps,
    }
    if isinstance(raw.get("segments"), dict):
        out["segments"] = raw["segments"]
    return out


# ---------------------------------------------------------------------------
# Optional delegation to app.services.cockpit_service (present after merge)
# ---------------------------------------------------------------------------

async def _try_cockpit_service(
    func_names: tuple[str, ...],
    db: AsyncSession,
    **kwargs: Any,
) -> dict[str, Any] | None:
    """Call ``app.services.cockpit_service.<fn>`` if available; return None to fall back."""
    try:
        mod = importlib.import_module("app.services.cockpit_service")
    except ModuleNotFoundError:
        return None
    except Exception as exc:
        log.debug("cockpit_service import skipped: %s", exc)
        return None

    fn = None
    for name in func_names:
        cand = getattr(mod, name, None)
        if callable(cand):
            fn = cand
            break
    if fn is None:
        return None

    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        call_kwargs: dict[str, Any] = {}
        if "db" in params or has_var_kw:
            call_kwargs["db"] = db
        elif "session" in params:
            call_kwargs["session"] = db
        for k, v in kwargs.items():
            if v is None and k not in params and not has_var_kw:
                continue
            if has_var_kw or k in params:
                call_kwargs[k] = v

        res = fn(**call_kwargs)
        if inspect.isawaitable(res):
            res = await res
        if isinstance(res, dict):
            return res
    except Exception as exc:
        log.warning("cockpit_service.%s failed; falling back locally: %s", getattr(fn, "__name__", "?"), exc)
    return None


# ---------------------------------------------------------------------------
# Read-only Supabase helpers (accepts *_KEY or *_SERVICE_ROLE_KEY)
# ---------------------------------------------------------------------------

def _supabase_creds(prefix: str) -> tuple[str, str]:
    url = os.getenv(f"{prefix}_SUPABASE_URL", "").strip().rstrip("/")
    key = (
        os.getenv(f"{prefix}_SUPABASE_KEY", "").strip()
        or os.getenv(f"{prefix}_SUPABASE_SERVICE_ROLE_KEY", "").strip()
    )
    if not url or not key:
        raise cc._SourceNotConfigured(
            f"{prefix}_SUPABASE_URL / {prefix}_SUPABASE_KEY nicht gesetzt"
        )
    return url, key


async def _sb_rpc_ro(
    client: httpx.AsyncClient,
    prefix: str,
    fn_name: str,
    payload: dict[str, Any] | None = None,
) -> Any:
    url, key = _supabase_creds(prefix)
    resp = await client.post(
        f"{url}/rest/v1/rpc/{fn_name}",
        json=payload or {},
        headers=cc._make_headers(key, schema=None, write=True),
    )
    resp.raise_for_status()
    return resp.json()


async def _sb_get_ro(
    client: httpx.AsyncClient,
    prefix: str,
    table: str,
    params: dict[str, str],
    *,
    schema: str = "claw",
) -> list[dict[str, Any]]:
    url, key = _supabase_creds(prefix)
    resp = await client.get(
        f"{url}/rest/v1/{table}",
        params=params,
        headers=cc._make_headers(key, schema=schema, write=False),
    )
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


# ---------------------------------------------------------------------------
# Curve normalization (any length -> 20 points at 0..100% progress)
# ---------------------------------------------------------------------------

def normalize_curve_20(raw: Any) -> list[float]:
    """Normalize an arbitrary retention curve (list of numbers or dicts) to 20 points."""
    if not raw or not isinstance(raw, list):
        return []
    vals: list[float] = []
    for item in raw:
        if isinstance(item, (int, float)):
            vals.append(float(item))
        elif isinstance(item, dict):
            for k in ("pct", "value", "retention", "y", "audienceWatchRatio"):
                if item.get(k) is not None:
                    v = cc._safe_float(item.get(k))
                    vals.append(v * 100.0 if k == "audienceWatchRatio" and v <= 1.5 else v)
                    break
    if not vals:
        return []
    # Scale 0..1 ratios to 0..100 percentages
    if max(vals) <= 1.05 and any(v > 0 for v in vals):
        vals = [v * 100.0 for v in vals]
    n = len(vals)
    if n == 1:
        return [round(vals[0], 2)] * 20
    out: list[float] = []
    for i in range(20):
        pos = (i / 19.0) * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        frac = pos - lo
        interp = vals[lo] * (1.0 - frac) + vals[hi] * frac
        out.append(round(max(0.0, min(100.0, interp)), 2))
    return out


# ---------------------------------------------------------------------------
# Tool 1: cockpit_outreach
# ---------------------------------------------------------------------------

async def cockpit_outreach_core(
    db: AsyncSession,
    period: str = "30d",
    channel: str = "all",
    campaign_id: int | None = None,
) -> dict[str, Any]:
    p = _validate_period(period)
    ch = _validate_channel(channel)
    cid = _validate_campaign_id(campaign_id)

    svc = await _try_cockpit_service(
        ("get_outreach_cockpit", "get_outreach", "outreach_cockpit"),
        db,
        period=p,
        channel=ch,
        campaign_id=cid,
    )
    if svc is not None:
        payload = _normalize_service_payload(svc, area="outreach", period=p)
        if cid is not None:
            payload["breakdown"] = [
                row
                for row in payload["breakdown"]
                if row.get("campaign_id") == cid or row.get("id") == cid
            ]
        return payload

    cutoff = _period_cutoff(p)
    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    breakdown: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = []

    include_quickly = ch in ("all", "quickly")
    q_leads = q_sent = q_bounced = q_replied = q_positive = q_unclassified = q_crm = 0
    auto_paused_inboxes: list[Inbox] = []
    total_inboxes = active_inboxes = paused_inboxes = 0

    if include_quickly:
        camp_stmt = select(Campaign).order_by(Campaign.id)
        if cid is not None:
            camp_stmt = camp_stmt.where(Campaign.id == cid)
        campaigns = list((await db.execute(camp_stmt)).scalars().all())
        camp_ids = [c.id for c in campaigns]

        if cid is not None and not campaigns:
            alerts.append(_alert("warn", "Kampagne nicht gefunden", f"campaign_id={cid} existiert nicht."))

        # Leads per campaign
        leads_map: dict[int, int] = {}
        if camp_ids:
            cl_stmt = (
                select(CampaignLead.campaign_id, func.count(CampaignLead.id))
                .where(CampaignLead.campaign_id.in_(camp_ids))
                .group_by(CampaignLead.campaign_id)
            )
            leads_map = {int(k): int(v) for k, v in (await db.execute(cl_stmt)).all()}

        # Sent emails (period filtered)
        sent_map: dict[int, int] = {}
        daily_sent: dict[str, int] = {}
        if camp_ids:
            el_stmt = select(EmailLog.campaign_id, EmailLog.sent_at).where(
                EmailLog.campaign_id.in_(camp_ids)
            )
            if cutoff is not None:
                el_stmt = el_stmt.where(EmailLog.sent_at >= cutoff)
            for c_id, sent_at in (await db.execute(el_stmt)).all():
                sent_map[int(c_id)] = sent_map.get(int(c_id), 0) + 1
                day_str = cc._iso_date_only(sent_at)
                if day_str:
                    daily_sent[day_str] = daily_sent.get(day_str, 0) + 1

        # Replies (period filtered)
        replied_map: dict[int, int] = {}
        daily_replied: dict[str, int] = {}
        if camp_ids:
            lr_stmt = select(LeadReply.campaign_id, LeadReply.replied_at).where(
                LeadReply.campaign_id.in_(camp_ids)
            )
            if cutoff is not None:
                lr_stmt = lr_stmt.where(LeadReply.replied_at >= cutoff)
            for c_id, rep_at in (await db.execute(lr_stmt)).all():
                replied_map[int(c_id)] = replied_map.get(int(c_id), 0) + 1
                day_str = cc._iso_date_only(rep_at)
                if day_str:
                    daily_replied[day_str] = daily_replied.get(day_str, 0) + 1

        # ReplyInbox classification breakdown
        ri_stmt = select(ReplyInbox)
        if camp_ids:
            ri_stmt = ri_stmt.where(ReplyInbox.campaign_id.in_(camp_ids))
        elif cid is not None:
            ri_stmt = ri_stmt.where(ReplyInbox.campaign_id == cid)
        if cutoff is not None:
            ri_stmt = ri_stmt.where(ReplyInbox.created_at >= cutoff)
        ri_rows = list((await db.execute(ri_stmt)).scalars().all())
        pos_map: dict[int, int] = {}
        for row in ri_rows:
            if row.is_positive is True and row.status != "auto":
                q_positive += 1
                pos_map[int(row.campaign_id)] = pos_map.get(int(row.campaign_id), 0) + 1
            elif row.status != "auto" and (
                row.classification == "unklassifiziert_echt" or row.is_positive is None
            ):
                q_unclassified += 1

        # Bounces (period filtered)
        b_stmt = select(BounceEvent.created_at)
        if cutoff is not None:
            b_stmt = b_stmt.where(BounceEvent.created_at >= cutoff)
        daily_bounced: dict[str, int] = {}
        for (b_at,) in (await db.execute(b_stmt)).all():
            q_bounced += 1
            day_str = cc._iso_date_only(b_at)
            if day_str:
                daily_bounced[day_str] = daily_bounced.get(day_str, 0) + 1

        # CRM leads synced in Quickly
        crm_stmt = select(func.count(CrmLead.id))
        if camp_ids and cid is not None:
            crm_stmt = crm_stmt.where(CrmLead.campaign_id == cid)
        if cutoff is not None:
            crm_stmt = crm_stmt.where(CrmLead.created_at >= cutoff)
        q_crm = int((await db.execute(crm_stmt)).scalar_one() or 0)

        # Inbox health
        inboxes = list((await db.execute(select(Inbox).order_by(Inbox.id))).scalars().all())
        total_inboxes = len(inboxes)
        paused_inboxes = sum(1 for i in inboxes if i.paused)
        active_inboxes = total_inboxes - paused_inboxes
        auto_paused_inboxes = [i for i in inboxes if i.auto_paused_at is not None]

        for ib in auto_paused_inboxes:
            alerts.append(
                _alert(
                    "error",
                    f"Postfach auto-pausiert: {ib.email}",
                    ib.auto_pause_reason or "Bounce-/Complaint-Rate über Schwellenwert (>3%).",
                )
            )
        if q_unclassified > 0:
            alerts.append(
                _alert(
                    "warn",
                    f"{q_unclassified} unklassifizierte Replies",
                    "Antworten stehen auf unklassifiziert_echt / is_positive=NULL -> CRM-Attribution blind.",
                )
            )

        q_leads = sum(leads_map.values())
        q_sent = sum(sent_map.values())
        q_replied = sum(replied_map.values())

        for c in campaigns:
            c_sent = sent_map.get(c.id, 0)
            c_rep = replied_map.get(c.id, 0)
            breakdown.append(
                {
                    "channel": "quickly",
                    "campaign_id": c.id,
                    "name": c.name,
                    "status": "paused" if c.paused else "active",
                    "leads": leads_map.get(c.id, 0),
                    "sent": c_sent,
                    "replied": c_rep,
                    "positive": pos_map.get(c.id, 0),
                    "reply_rate_pct": _rate_pct(c_rep, c_sent),
                }
            )

        all_days = sorted(set(daily_sent) | set(daily_replied) | set(daily_bounced))
        for d in all_days[-90:]:
            series.append(
                {
                    "day": d,
                    "sent": daily_sent.get(d, 0),
                    "bounced": daily_bounced.get(d, 0),
                    "replied": daily_replied.get(d, 0),
                }
            )

        # Shadow-send signal: initiativ-apply via blocklist
        if ch in ("all", "initiativ"):
            init_count = int(
                (
                    await db.execute(
                        select(func.count(BlocklistEntry.id)).where(
                            BlocklistEntry.reason.ilike("%initiativ%")
                        )
                    )
                ).scalar_one()
                or 0
            )
            if init_count > 0 or ch == "initiativ":
                breakdown.append(
                    {
                        "channel": "initiativ",
                        "campaign_id": None,
                        "name": "initiativ-apply (Blocklist-Spiegel)",
                        "status": "shadow",
                        "leads": init_count,
                        "sent": init_count,
                        "replied": 0,
                        "positive": 0,
                        "reply_rate_pct": None,
                    }
                )
                gaps.append(
                    _gap(
                        "initiativ_apply_replies",
                        "initiativ-apply landet nur als Blocklist-Eintrag; Bounces & Replies fehlen in Quickly.",
                        "sync_outreach.py (cockpit.outreach_daily) aktivieren.",
                    )
                )

    # External channels (IG + LinkedIn via NanoBanana RPC)
    ext_leads = ext_sent = ext_replied = ext_positive = ext_deals = 0
    if ch != "quickly" and cid is None:
        try:
            async with httpx.AsyncClient(timeout=cc.HTTP_TIMEOUT_SECONDS) as client:
                raw_ext = await _sb_rpc_ro(client, "CRM", "profilfoto_lab_get_outreach_stats", {})
            rows = raw_ext if isinstance(raw_ext, list) else []
            for row in rows:
                r_ch = str(row.get("channel") or row.get("kanal") or "").strip().lower()
                if ch != "all" and r_ch != ch:
                    continue
                r_leads = cc._safe_int(row.get("leads_researched") or row.get("leads") or row.get("pool"))
                r_sent = cc._safe_int(row.get("dms_sent") or row.get("sent"))
                r_rep = cc._safe_int(row.get("replies") or row.get("replied"))
                r_pos = cc._safe_int(row.get("positive_replies") or row.get("warm"))
                r_won = cc._safe_int(row.get("deals_won") or row.get("won"))
                ext_leads += r_leads
                ext_sent += r_sent
                ext_replied += r_rep
                ext_positive += r_pos
                ext_deals += r_won
                breakdown.append(
                    {
                        "channel": r_ch or "external",
                        "campaign_id": None,
                        "name": str(row.get("label") or r_ch or "External Outreach"),
                        "status": "synced",
                        "leads": r_leads,
                        "sent": r_sent,
                        "replied": r_rep,
                        "positive": r_pos,
                        "deals_won": r_won,
                        "reply_rate_pct": _rate_pct(r_rep, r_sent),
                    }
                )
        except Exception as exc:
            gaps.append(
                _gap(
                    "external_outreach_channels",
                    f"IG/LinkedIn Outreach-Stats nicht abrufbar: {cc._sanitize_error(exc)}",
                    "CRM_SUPABASE_URL / CRM_SUPABASE_KEY prüfen oder cockpit.outreach_daily befüllen.",
                )
            )

    total_leads = q_leads + ext_leads
    total_sent = q_sent + ext_sent
    delivered = max(0, total_sent - q_bounced)
    total_replied = q_replied + ext_replied
    total_positive = q_positive + ext_positive
    total_crm = q_crm + ext_deals

    kpis = [
        _kpi("sent", "Gesendet", total_sent, "count"),
        _kpi("replied", "Antworten", total_replied, "count"),
        _kpi("reply_rate_pct", "Antwortquote", _rate_pct(total_replied, total_sent) or 0.0, "pct"),
        _kpi("bounce_rate_pct", "Bounce-Rate", _rate_pct(q_bounced, q_sent) or 0.0, "pct"),
        _kpi("unclassified_replies", "Unklassifizierte Replies", q_unclassified, "count"),
        _kpi("inboxes_active", "Aktive Postfächer", active_inboxes, "count"),
        _kpi("inboxes_auto_paused", "Auto-Pausiert (>3% Bounce)", len(auto_paused_inboxes), "count"),
    ]

    funnel = {
        "title": f"Outreach-Trichter ({ch})",
        "stages": [
            _stage("leads", "Leads", total_leads, parent=None, parent_count=None),
            _stage("sent", "Gesendet", total_sent, parent="leads", parent_count=total_leads),
            _stage("delivered", "Zugestellt", delivered, parent="sent", parent_count=total_sent),
            _stage("replied", "Antwort", total_replied, parent="delivered", parent_count=delivered),
            _stage(
                "positive",
                "Positiv",
                total_positive,
                parent="replied",
                parent_count=total_replied,
                missing_reason="Replies unklassifiziert" if (total_replied > 0 and total_positive == 0 and q_unclassified > 0) else None,
            ),
            _stage(
                "crm_converted",
                "CRM / Deal",
                total_crm,
                parent="positive",
                parent_count=total_positive,
                missing_reason="Keine automatische CRM-Übergabe" if total_crm == 0 else None,
            ),
        ],
    }

    return _build_response(
        area="outreach",
        period=p,
        kpis=kpis,
        funnel=funnel,
        series=series,
        breakdown=breakdown,
        alerts=alerts,
        gaps=gaps,
    )


# ---------------------------------------------------------------------------
# Tool 2: cockpit_seo
# ---------------------------------------------------------------------------

async def cockpit_seo_core(
    db: AsyncSession,
    period: str = "30d",
    domain: str = "all",
) -> dict[str, Any]:
    p = _validate_period(period)
    dom = _clean_filter(domain, "all").lower()

    svc = await _try_cockpit_service(
        ("get_seo_cockpit", "get_seo", "seo_cockpit"),
        db,
        period=p,
        domain=dom,
    )
    if svc is not None:
        return _normalize_service_payload(svc, area="seo", period=p)

    days = _PERIOD_DAYS.get(p, 30)
    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    breakdown: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = []

    seo_daily: list[dict[str, Any]] = []
    seo_extras: list[dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=cc.HTTP_TIMEOUT_SECONDS) as client:
            daily_res, extras_res = await asyncio.gather(
                _sb_rpc_ro(client, "CRM", "profilfoto_lab_get_seo_daily", {"p_days": min(days * 2, 180)}),
                _sb_rpc_ro(client, "CRM", "profilfoto_lab_get_seo_extras", {}),
                return_exceptions=True,
            )
        if isinstance(daily_res, BaseException):
            raise daily_res
        seo_daily = daily_res if isinstance(daily_res, list) else []
        if not isinstance(extras_res, BaseException) and isinstance(extras_res, list):
            seo_extras = extras_res
    except Exception as exc:
        gaps.append(
            _gap(
                "seo_gsc_geo_data",
                f"SEO/GSC-Daten nicht abrufbar: {cc._sanitize_error(exc)}",
                "CRM_SUPABASE_URL / CRM_SUPABASE_KEY prüfen oder cockpit.seo_daily synchronisieren.",
            )
        )

    extras_by_domain: dict[str, dict[str, Any]] = {}
    for row in seo_extras:
        d = str(row.get("domain") or row.get("site") or "").strip().lower()
        if d:
            extras_by_domain[d] = row

    today = cc._berlin_today()
    cur_start = (today - timedelta(days=days)).isoformat()
    prev_start = (today - timedelta(days=days * 2)).isoformat()

    by_domain: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, int]] = {}
    latest_day: str | None = None

    for row in seo_daily:
        d_name = str(row.get("domain") or row.get("site") or "").strip().lower()
        if not d_name:
            continue
        if dom != "all" and dom not in d_name:
            continue
        day_str = cc._iso_date_only(row.get("day") or row.get("date"))
        if not day_str:
            continue
        if latest_day is None or day_str > latest_day:
            latest_day = day_str
        clicks = cc._safe_int(row.get("clicks"))
        impr = cc._safe_int(row.get("impressions"))
        pos = cc._safe_float(row.get("avg_position") or row.get("position"))
        geo = cc._safe_int(row.get("geo_citations") or row.get("citations"))

        bucket = by_domain.setdefault(
            d_name,
            {
                "clicks": 0,
                "impressions": 0,
                "pos_sum": 0.0,
                "pos_n": 0,
                "geo_citations": 0,
                "prev_clicks": 0,
            },
        )
        if p == "all" or day_str >= cur_start:
            bucket["clicks"] += clicks
            bucket["impressions"] += impr
            if pos > 0:
                bucket["pos_sum"] += pos
                bucket["pos_n"] += 1
            bucket["geo_citations"] += geo
            day_b = by_day.setdefault(day_str, {"clicks": 0, "impressions": 0, "geo_citations": 0})
            day_b["clicks"] += clicks
            day_b["impressions"] += impr
            day_b["geo_citations"] += geo
        elif day_str >= prev_start:
            bucket["prev_clicks"] += clicks

    total_clicks = total_impr = total_geo = total_pages = 0
    pos_weighted_sum = 0.0
    pos_count = 0

    for d_name, b in sorted(by_domain.items(), key=lambda kv: kv[1]["clicks"], reverse=True):
        ex = extras_by_domain.get(d_name, {})
        geo_c = b["geo_citations"] or cc._safe_int(ex.get("geo_citations") or ex.get("citations_28d"))
        pages_built = cc._safe_int(ex.get("pages_built"))
        avg_pos = round(b["pos_sum"] / b["pos_n"], 2) if b["pos_n"] else 0.0
        delta_pct = (
            round(((b["clicks"] - b["prev_clicks"]) / b["prev_clicks"]) * 100.0, 1)
            if b["prev_clicks"] > 0
            else None
        )
        trend = "flat"
        if delta_pct is not None:
            if delta_pct >= 15.0:
                trend = "winner"
            elif delta_pct <= -15.0:
                trend = "loser"
                alerts.append(
                    _alert(
                        "warn",
                        f"SEO-Rückgang: {d_name}",
                        f"Klicks {delta_pct:+.1f}% vs. Vorperiode ({b['clicks']} vs. {b['prev_clicks']}).",
                    )
                )
        total_clicks += b["clicks"]
        total_impr += b["impressions"]
        total_geo += geo_c
        total_pages += pages_built
        if avg_pos > 0:
            pos_weighted_sum += avg_pos
            pos_count += 1
        breakdown.append(
            {
                "domain": d_name,
                "clicks": b["clicks"],
                "impressions": b["impressions"],
                "ctr_pct": _rate_pct(b["clicks"], b["impressions"]),
                "avg_position": avg_pos,
                "geo_citations": geo_c,
                "pages_built": pages_built,
                "delta_pct": delta_pct,
                "trend": trend,
            }
        )

    if latest_day:
        try:
            age_days = (today - datetime.fromisoformat(latest_day).date()).days
            if age_days > 5:
                alerts.append(
                    _alert(
                        "warn",
                        "GSC-Daten veraltet",
                        f"Letzter GSC-Tag ist {latest_day} ({age_days} Tage alt).",
                    )
                )
        except Exception:
            pass

    if breakdown and sum(1 for r in breakdown if r["pages_built"] == 0) >= max(1, len(breakdown) - 2):
        gaps.append(
            _gap(
                "seo_pages_built",
                "Für die meisten Domains steht pages_built auf 0.",
                "Seitenbau-Inventare über sync_seo.py in cockpit.seo_pages einspeisen.",
            )
        )

    for d in sorted(by_day)[-90:]:
        series.append({"day": d, **by_day[d]})

    overall_pos = round(pos_weighted_sum / pos_count, 2) if pos_count else 0.0
    kpis = [
        _kpi("domains", "Domains", len(breakdown), "count"),
        _kpi("clicks", "GSC Klicks", total_clicks, "count"),
        _kpi("impressions", "Impressionen", total_impr, "count"),
        _kpi("ctr_pct", "CTR", _rate_pct(total_clicks, total_impr) or 0.0, "pct"),
        _kpi("avg_position", "Ø Position", overall_pos, "pos"),
        _kpi("geo_citations", "GEO / KI-Citations", total_geo, "count"),
        _kpi("pages_built", "Gebaute Seiten", total_pages, "count"),
    ]
    funnel = {
        "title": f"SEO & GEO Trichter ({dom})",
        "stages": [
            _stage("domains", "Aktive Domains", len(breakdown), parent=None, parent_count=None),
            _stage("impressions", "Impressionen", total_impr, parent="domains", parent_count=None),
            _stage("clicks", "Klicks", total_clicks, parent="impressions", parent_count=total_impr),
            _stage("geo_citations", "GEO Citations", total_geo, parent="clicks", parent_count=total_clicks),
        ],
    }
    return _build_response(
        area="seo",
        period=p,
        kpis=kpis,
        funnel=funnel,
        series=series,
        breakdown=breakdown,
        alerts=alerts,
        gaps=gaps,
    )


# ---------------------------------------------------------------------------
# Tool 3: cockpit_retention
# ---------------------------------------------------------------------------

async def cockpit_retention_core(
    db: AsyncSession,
    period: str = "30d",
    brand: str = "all",
    platform: str = "all",
    piece_key: str | None = None,
) -> dict[str, Any]:
    p = _validate_period(period)
    br = _clean_filter(brand, "all").lower()
    plat = _validate_platform(platform)
    pk = _clean_filter(piece_key, "", max_len=80) if piece_key is not None else ""

    svc = await _try_cockpit_service(
        ("get_retention_cockpit", "get_retention", "retention_cockpit"),
        db,
        period=p,
        brand=br,
        platform=plat,
        piece_key=pk or None,
    )
    if svc is not None:
        payload = _normalize_service_payload(svc, area="retention", period=p)
        if pk:
            needle = pk.lower()
            payload["breakdown"] = [
                r for r in payload["breakdown"]
                if needle in str(r.get("piece_key") or r.get("id") or r.get("title") or "").lower()
            ]
        return payload

    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    brand_rpcs: dict[str, str] = {
        "profilfoto": "profilfoto_lab_get_reels",
        "autohaus": "profilfoto_lab_get_autohaus_reels",
        "kiauto": "profilfoto_lab_get_kiauto_reels",
    }
    target_brands = (
        list(brand_rpcs.items())
        if br == "all"
        else [(br, brand_rpcs[br])] if br in brand_rpcs else []
    )
    if br != "all" and not target_brands:
        gaps.append(
            _gap(
                f"retention_brand_{br}",
                f"Marke '{br}' ist in den bestehenden Lab-RPCs noch nicht angebunden.",
                "sync_retention.py (cockpit.content_pieces / cockpit.content_snapshots) ausführen.",
            )
        )

    reels: list[dict[str, Any]] = []
    if target_brands:
        try:
            async with httpx.AsyncClient(timeout=cc.HTTP_TIMEOUT_SECONDS) as client:
                results = await asyncio.gather(
                    *(_sb_rpc_ro(client, "CRM", rpc_name, {}) for _, rpc_name in target_brands),
                    return_exceptions=True,
                )
            for (b_key, _), res in zip(target_brands, results):
                if isinstance(res, BaseException):
                    gaps.append(
                        _gap(
                            f"retention_{b_key}",
                            f"Reels für {b_key} nicht abrufbar: {cc._sanitize_error(res)}",
                            "CRM_SUPABASE_URL / CRM_SUPABASE_KEY prüfen.",
                        )
                    )
                    continue
                for row in (res if isinstance(res, list) else []):
                    item = dict(row)
                    item["_brand"] = b_key
                    reels.append(item)
        except Exception as exc:
            gaps.append(
                _gap(
                    "retention_reels",
                    f"Retention-Quelle nicht abrufbar: {cc._sanitize_error(exc)}",
                    "CRM_SUPABASE_URL / CRM_SUPABASE_KEY prüfen.",
                )
            )

    cutoff = _period_cutoff(p)
    cutoff_str = cutoff.date().isoformat() if cutoff else None

    filtered: list[dict[str, Any]] = []
    curves_accum: list[list[float]] = []
    missing_curves = 0
    missing_scripts = 0
    platform_totals: dict[str, dict[str, float]] = {}

    for r in reels:
        r_plat_raw = str(r.get("platform") or "ig").strip().lower()
        r_plat = _PLATFORM_ALIASES.get(r_plat_raw, r_plat_raw)
        if plat != "all" and r_plat != plat:
            continue
        r_key = str(r.get("piece_key") or r.get("reel_id") or r.get("id") or "").strip()
        r_title = str(r.get("title") or r.get("hook") or r_key).strip()
        if pk and pk.lower() not in f"{r_key} {r_title}".lower():
            continue
        pub = cc._iso_date_only(r.get("published_at") or r.get("posted_at") or r.get("created_at"))
        if cutoff_str and pub and pub < cutoff_str:
            continue

        views = cc._safe_int(r.get("views") or r.get("ig_views") or r.get("plays"))
        curve = normalize_curve_20(r.get("curve_20") or r.get("retention_curve"))
        if curve:
            curves_accum.append(curve)
        else:
            missing_curves += 1
        if not (r.get("script_text") or r.get("script_clip1")):
            missing_scripts += 1

        ret_3s = cc._safe_float(r.get("ret_3s_pct") or r.get("hook_survival") or (curve[1] if len(curve) > 1 else 0.0))
        ret_50 = cc._safe_float(r.get("ret_50_pct") or (curve[10] if len(curve) > 10 else 0.0))
        comp = cc._safe_float(r.get("completion_rate") or (curve[-1] if curve else 0.0))
        watch_s = cc._safe_float(r.get("avg_watch_s") or r.get("avg_watch_time"))

        pt = platform_totals.setdefault(r_plat, {"pieces": 0, "views": 0, "ret_3s_sum": 0.0})
        pt["pieces"] += 1
        pt["views"] += views
        pt["ret_3s_sum"] += ret_3s

        filtered.append(
            {
                "piece_key": r_key or "unknown",
                "brand": r.get("_brand"),
                "platform": r_plat,
                "title": r_title[:80],
                "views": views,
                "ret_3s_pct": round(ret_3s, 2),
                "ret_50_pct": round(ret_50, 2),
                "completion_pct": round(comp, 2),
                "avg_watch_s": round(watch_s, 2),
                "has_curve": bool(curve),
            }
        )

    filtered.sort(key=lambda x: x["views"], reverse=True)
    total_views = sum(x["views"] for x in filtered)
    n_pieces = len(filtered)
    avg_3s = round(sum(x["ret_3s_pct"] for x in filtered) / n_pieces, 2) if n_pieces else 0.0
    avg_50 = round(sum(x["ret_50_pct"] for x in filtered) / n_pieces, 2) if n_pieces else 0.0
    avg_comp = round(sum(x["completion_pct"] for x in filtered) / n_pieces, 2) if n_pieces else 0.0

    avg_curve_20: list[dict[str, Any]] = []
    if curves_accum:
        for idx in range(20):
            avg_val = round(sum(c[idx] for c in curves_accum) / len(curves_accum), 2)
            avg_curve_20.append({"pct_progress": round((idx / 19.0) * 100.0, 1), "retention_pct": avg_val})

    if missing_curves > 0:
        gaps.append(
            _gap(
                "retention_curves_missing",
                f"{missing_curves} von {n_pieces} Reels ohne Retention-Kurve.",
                "S21-24h-OCR + YouTube-Kurven über sync_retention.py normalisieren.",
            )
        )
    if missing_scripts > 0:
        gaps.append(
            _gap(
                "retention_scripts_missing",
                f"{missing_scripts} von {n_pieces} Reels ohne Skripttext (ScriptHeatmap leer).",
                "Skripte in cockpit.content_pieces nachziehen.",
            )
        )

    platform_summary = [
        {
            "type": "platform_summary",
            "platform": k,
            "pieces": int(v["pieces"]),
            "views": int(v["views"]),
            "avg_ret_3s_pct": round(v["ret_3s_sum"] / v["pieces"], 2) if v["pieces"] else 0.0,
        }
        for k, v in sorted(platform_totals.items())
    ]

    breakdown = platform_summary + filtered[:25]
    hold_3s_est = int(round(total_views * (avg_3s / 100.0))) if avg_3s else 0
    hold_50_est = int(round(total_views * (avg_50 / 100.0))) if avg_50 else 0
    comp_est = int(round(total_views * (avg_comp / 100.0))) if avg_comp else 0

    kpis = [
        _kpi("pieces", "Stücke / Reels", n_pieces, "count"),
        _kpi("views", "Views", total_views, "count"),
        _kpi("avg_ret_3s_pct", "Ø 3s-Hold", avg_3s, "pct"),
        _kpi("avg_ret_50_pct", "Ø 50%-Hold", avg_50, "pct"),
        _kpi("avg_completion_pct", "Ø Completion", avg_comp, "pct"),
        _kpi("curves_available", "Normierte 20-Pkt-Kurven", len(curves_accum), "count"),
    ]
    funnel = {
        "title": f"Retention-Trichter ({br} / {plat})",
        "stages": [
            _stage("views", "Views", total_views, parent=None, parent_count=None),
            _stage("hold_3s", "3s-Hold", hold_3s_est, parent="views", parent_count=total_views),
            _stage("hold_50", "50%-Hold", hold_50_est, parent="hold_3s", parent_count=hold_3s_est),
            _stage("completed", "Completion", comp_est, parent="hold_50", parent_count=hold_50_est),
        ],
    }
    return _build_response(
        area="retention",
        period=p,
        kpis=kpis,
        funnel=funnel,
        series=avg_curve_20,
        breakdown=breakdown,
        alerts=alerts,
        gaps=gaps,
    )


# ---------------------------------------------------------------------------
# Tool 4: cockpit_crm_revenue
# ---------------------------------------------------------------------------

async def cockpit_crm_revenue_core(
    db: AsyncSession,
    period: str = "30d",
    segment: str = "all",
) -> dict[str, Any]:
    p = _validate_period(period)
    seg = _clean_filter(segment, "all").lower()

    svc = await _try_cockpit_service(
        ("get_crm_revenue_cockpit", "get_crm_revenue", "crm_revenue_cockpit"),
        db,
        period=p,
        segment=seg,
    )
    if svc is not None:
        return _normalize_service_payload(svc, area="crm_revenue", period=p)

    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    breakdown: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = []

    cc_period = "all" if p == "90d" else p
    today_iso = cc._berlin_today().isoformat()

    crm_raw: dict[str, list[dict[str, Any]]] = {"contacts": [], "deals": [], "tasks": [], "angebot_events": []}
    angebote_rows: list[dict[str, Any]] = []
    app_downloads_rows: list[dict[str, Any]] = []
    analytics: dict[str, Any] = {}

    async with httpx.AsyncClient(timeout=cc.HTTP_TIMEOUT_SECONDS) as client:
        crm_res, analytics_res, ang_res, apps_res = await asyncio.gather(
            cc._fetch_crm_raw(client),
            cc._load_analytics_bundle(period=cc_period),
            _sb_get_ro(client, "CRM", "angebote", {"select": "id,status,netto_eur,brutto_eur,created_at", "limit": "500"}, schema="claw"),
            _sb_rpc_ro(client, "CRM", "lab_app_downloads_daily", {"p_days": _PERIOD_DAYS.get(p, 30)}),
            return_exceptions=True,
        )

    if isinstance(crm_res, BaseException):
        gaps.append(_gap("crm_pipeline", f"CRM nicht abrufbar: {cc._sanitize_error(crm_res)}", "CRM_SUPABASE_URL / CRM_SUPABASE_KEY prüfen."))
    elif isinstance(crm_res, dict):
        crm_raw = crm_res

    if isinstance(analytics_res, BaseException):
        gaps.append(_gap("pfapp_kikarte_analytics", f"Analytics-Bundle nicht abrufbar: {cc._sanitize_error(analytics_res)}", "PFAPP/CRM Supabase-Env prüfen."))
    elif isinstance(analytics_res, dict):
        analytics = analytics_res

    if not isinstance(ang_res, BaseException) and isinstance(ang_res, list):
        angebote_rows = ang_res
    else:
        gaps.append(_gap("claw_angebote", "claw.angebote nicht abrufbar oder leer.", "Supabase claw.angebote-Zugriff prüfen."))

    if not isinstance(apps_res, BaseException) and isinstance(apps_res, list):
        app_downloads_rows = apps_res

    contacts = crm_raw.get("contacts") or []
    deals = crm_raw.get("deals") or []
    warm_contacts = sum(
        1 for c in contacts if str(c.get("overall_status") or "").strip().lower() in ("warm", "hot", "heiß", "heiss")
    )
    due_followups = sum(
        1 for c in contacts if (cc._iso_date_only(c.get("reminder_date")) or "9999-99-99") <= today_iso
    )
    due_deals = sum(
        1 for d in deals if (cc._iso_date_only(d.get("reminder_date")) or "9999-99-99") <= today_iso
    )
    total_due = due_followups + due_deals
    if total_due > 0:
        alerts.append(
            _alert("warn", f"{total_due} fällige Follow-ups", f"{due_followups} Kontakte + {due_deals} offene Deals fällig bis {today_iso}.")
        )

    open_deals_eur = round(sum(cc._safe_float(d.get("value")) for d in deals), 2)
    angebote_eur = round(
        sum(cc._safe_float(a.get("brutto_eur") or a.get("netto_eur")) for a in angebote_rows),
        2,
    )

    pf_rev = analytics.get("revenue") or {}
    pf_eur = round(cc._safe_float(pf_rev.get("total_eur") or pf_rev.get("revenue_eur")), 2)
    pf_orders = cc._safe_int(pf_rev.get("paid_orders") or pf_rev.get("orders"))

    kikarte = analytics.get("kikarte") or {}
    kikarte_warm = cc._safe_int(kikarte.get("warm_leads"))
    kikarte_pdfs = cc._safe_int(kikarte.get("pdfs_14d"))

    app_downloads = sum(cc._safe_int(r.get("downloads") or r.get("count")) for r in app_downloads_rows)

    all_segments = [
        {"segment": "profilfoto", "label": "profilfoto-ki.de", "revenue_eur": pf_eur, "count": pf_orders},
        {"segment": "crm", "label": "CRM Offene Deals", "revenue_eur": open_deals_eur, "count": len(deals)},
        {"segment": "angebote", "label": "claw.angebote", "revenue_eur": angebote_eur, "count": len(angebote_rows)},
        {"segment": "kikarte", "label": "ki.karte Trichter", "revenue_eur": 0.0, "count": kikarte_warm, "pdfs": kikarte_pdfs},
        {"segment": "apps", "label": "iOS Apps Downloads", "revenue_eur": 0.0, "count": app_downloads},
    ]
    breakdown = all_segments if seg == "all" else [s for s in all_segments if seg in s["segment"]]

    kpis = [
        _kpi("revenue_eur", "Bezahlter Umsatz (profilfoto-ki)", pf_eur, "eur"),
        _kpi("paid_orders", "Bezahlte Bestellungen", pf_orders, "count"),
        _kpi("angebote_eur", "Angebotsvolumen (claw.angebote)", angebote_eur, "eur"),
        _kpi("open_deals_eur", "Offene CRM-Deals", open_deals_eur, "eur"),
        _kpi("due_followups", "Fällige Follow-ups", total_due, "count"),
        _kpi("kikarte_warm", "ki.karte Warm/Heiß", kikarte_warm, "count"),
        _kpi("app_downloads", "App Downloads", app_downloads, "count"),
    ]
    funnel = {
        "title": f"CRM & Umsatz-Trichter ({seg})",
        "stages": [
            _stage("contacts", "CRM Kontakte (mit Wiedervorlage)", len(contacts), parent=None, parent_count=None),
            _stage("warm_hot", "Warm / Heiß", warm_contacts + kikarte_warm, parent="contacts", parent_count=max(len(contacts), 1)),
            _stage("angebote", "Angebote", len(angebote_rows), parent="warm_hot", parent_count=max(warm_contacts + kikarte_warm, 1)),
            _stage("deals_open", "Offene Deals", len(deals), parent="angebote", parent_count=max(len(angebote_rows), 1)),
            _stage("paid_orders", "Bezahlte Käufe (PF)", pf_orders, parent="deals_open", parent_count=max(len(deals), 1)),
        ],
    }

    if app_downloads > 0:
        gaps.append(
            _gap(
                "app_store_revenue_eur",
                "Nur iOS-Downloads erfasst; IAP/Abo-Umsätze und Android-Downloads fehlen.",
                "App Store Connect / Play Console Umsatz-Sync in cockpit.revenue_events ergänzen.",
            )
        )

    return _build_response(
        area="crm_revenue",
        period=p,
        kpis=kpis,
        funnel=funnel,
        series=series,
        breakdown=breakdown,
        alerts=alerts,
        gaps=gaps,
    )


# ---------------------------------------------------------------------------
# Tool 5: cockpit_overview
# ---------------------------------------------------------------------------

async def cockpit_overview_core(
    db: AsyncSession,
    period: str = "30d",
) -> dict[str, Any]:
    p = _validate_period(period)

    svc = await _try_cockpit_service(
        ("get_overview_cockpit", "get_overview", "overview_cockpit"),
        db,
        period=p,
    )
    if svc is not None:
        return _normalize_service_payload(svc, area="overview", period=p)

    # Run pillar collectors concurrently (fail-soft per pillar)
    outreach_res, seo_res, retention_res, crm_res = await asyncio.gather(
        cockpit_outreach_core(db, period=p, channel="all"),
        cockpit_seo_core(db, period=p, domain="all"),
        cockpit_retention_core(db, period=p, brand="all", platform="all"),
        cockpit_crm_revenue_core(db, period=p, segment="all"),
        return_exceptions=True,
    )

    pillars: dict[str, dict[str, Any]] = {}
    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    breakdown: list[dict[str, Any]] = []

    for name, res in (
        ("outreach", outreach_res),
        ("seo", seo_res),
        ("retention", retention_res),
        ("crm_revenue", crm_res),
    ):
        if isinstance(res, BaseException):
            alerts.append(_alert("error", f"Säule {name} fehlgeschlagen", cc._sanitize_error(res)))
            gaps.append(_gap(f"pillar_{name}", cc._sanitize_error(res), f"cockpit_{name} einzeln prüfen."))
            continue
        pillars[name] = res
        alerts.extend(res.get("alerts") or [])
        gaps.extend(res.get("gaps") or [])
        kpi_map = {k["key"]: k["value"] for k in (res.get("kpis") or []) if isinstance(k, dict) and "key" in k}
        breakdown.append(
            {
                "pillar": name,
                "kpis": kpi_map,
                "alerts_count": len(res.get("alerts") or []),
                "gaps_count": len(res.get("gaps") or []),
            }
        )

    def _get_kpi(pillar: str, *keys: str, default: int | float = 0) -> int | float:
        kpi_list = pillars.get(pillar, {}).get("kpis") or []
        for key in keys:
            for item in kpi_list:
                if item.get("key") == key and item.get("value") is not None:
                    return item["value"]
        return default

    def _get_stage_count(pillar: str, *keys: str, default: int = 0) -> int:
        stages = (pillars.get(pillar, {}).get("funnel") or {}).get("stages") or []
        for key in keys:
            for st in stages:
                if st.get("key") == key and st.get("count") is not None:
                    return cc._safe_int(st["count"])
        return default

    outreach_sent = cc._safe_int(_get_kpi("outreach", "sent"))
    outreach_replied = cc._safe_int(
        _get_kpi("outreach", "replied", default=_get_stage_count("outreach", "replied"))
    )
    seo_clicks = cc._safe_int(_get_kpi("seo", "clicks"))
    ret_views = cc._safe_int(_get_kpi("retention", "views"))
    rev_eur = cc._safe_float(_get_kpi("crm_revenue", "paid_revenue_eur", "revenue_eur"))
    paid_orders = cc._safe_int(
        _get_kpi("crm_revenue", "paid_orders", default=_get_stage_count("crm_revenue", "paid"))
    )
    due_followups = cc._safe_int(_get_kpi("crm_revenue", "due_followups"))

    # Deduplicate and prioritize alerts
    seen_alerts: set[tuple[str, str]] = set()
    top_alerts: list[dict[str, Any]] = []
    for a in sorted(alerts, key=lambda x: _SEVERITY_ORDER.get(x.get("severity", "info"), 2)):
        key = (str(a.get("severity")), str(a.get("title")))
        if key not in seen_alerts:
            seen_alerts.add(key)
            top_alerts.append(a)

    kpis = [
        _kpi("outreach_sent", "Outreach Gesendet", outreach_sent, "count"),
        _kpi("outreach_replied", "Outreach Antworten", outreach_replied, "count"),
        _kpi("seo_clicks", "SEO Klicks", seo_clicks, "count"),
        _kpi("retention_views", "Content Views", ret_views, "count"),
        _kpi("revenue_eur", "Umsatz (EUR)", round(rev_eur, 2), "eur"),
        _kpi("due_followups", "Fällige Follow-ups", due_followups, "count"),
        _kpi("alerts_total", "Aktive Alerts", len(top_alerts), "count"),
    ]
    funnel = {
        "title": "System-Puls (Reichweite → Interaktion → Umsatz)",
        "stages": [
            _stage("reach", "Reichweite (Views + SEO Klicks + Outreach)", ret_views + seo_clicks + outreach_sent, parent=None, parent_count=None),
            _stage("engagement", "Outreach Antworten", outreach_replied, parent="reach", parent_count=max(ret_views + seo_clicks + outreach_sent, 1)),
            _stage("paid_orders", "Bezahlte Käufe", paid_orders, parent="engagement", parent_count=max(outreach_replied, 1)),
        ],
    }

    return _build_response(
        area="overview",
        period=p,
        kpis=kpis,
        funnel=funnel,
        series=[],
        breakdown=breakdown,
        alerts=top_alerts[:15],
        gaps=gaps[:20],
    )


# ---------------------------------------------------------------------------
# Tool 6: cockpit_data_gaps
# ---------------------------------------------------------------------------

async def cockpit_data_gaps_core(db: AsyncSession) -> dict[str, Any]:
    svc = await _try_cockpit_service(
        ("get_gaps_cockpit", "get_data_gaps", "get_gaps", "gaps_cockpit"),
        db,
    )
    if svc is not None:
        return _normalize_service_payload(svc, area="data_gaps", period="all")

    alerts: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    # 1. Local Quickly DB checks
    unclassified = int(
        (
            await db.execute(
                select(func.count(ReplyInbox.id)).where(
                    ReplyInbox.status != "auto",
                    (ReplyInbox.classification == "unklassifiziert_echt")
                    | (ReplyInbox.is_positive.is_(None)),
                )
            )
        ).scalar_one()
        or 0
    )
    if unclassified > 0:
        gaps.append(
            _gap(
                "reply_inbox_unclassified",
                f"{unclassified} Antworten stehen auf unklassifiziert_echt / is_positive=NULL.",
                "Reply-Klassifizierung nachziehen, damit positive Leads ins CRM fließen.",
                area="outreach",
                severity="warn",
            )
        )
        alerts.append(_alert("warn", f"{unclassified} unklassifizierte Replies", "Positive-Rate und CRM-Übergabe aktuell unterschätzt."))

    auto_paused = list(
        (await db.execute(select(Inbox).where(Inbox.auto_paused_at.is_not(None)))).scalars().all()
    )
    if auto_paused:
        emails = ", ".join(ib.email for ib in auto_paused[:5])
        gaps.append(
            _gap(
                "inboxes_auto_paused",
                f"{len(auto_paused)} Postfächer durch Bounce-Schutz (>3%) auto-pausiert ({emails}).",
                "DNS/SPF/DKIM & Listenqualität prüfen, bevor Postfächer wieder aktiviert werden.",
                area="outreach",
                severity="error",
            )
        )
        alerts.append(_alert("error", f"{len(auto_paused)} Postfächer auto-pausiert", emails))

    crm_leads_count = int((await db.execute(select(func.count(CrmLead.id)))).scalar_one() or 0)
    total_replies = int((await db.execute(select(func.count(LeadReply.id)))).scalar_one() or 0)
    if total_replies > 0 and crm_leads_count == 0:
        gaps.append(
            _gap(
                "quickly_crm_leads_empty",
                f"quickly.crm_leads ist leer trotz {total_replies} Lead-Replies.",
                "Automatische Übergabe positiver Replies an CRM aktivieren.",
                area="crm_revenue",
                severity="warn",
            )
        )

    notif_count = int((await db.execute(select(func.count(Notification.id)))).scalar_one() or 0)
    if notif_count >= _NOTIFICATION_WARN_THRESHOLD:
        gaps.append(
            _gap(
                "notification_table_growth",
                f"quickly.notification enthält {notif_count} Zeilen ohne Retention-Cleanup.",
                "Retention-Job (z. B. >30 Tage bereinigen) einrichten.",
                area="storage",
                severity="warn",
            )
        )
        alerts.append(_alert("warn", "Speicher-Warnung: notification-Tabelle", f"{notif_count} Zeilen ohne automatische Bereinigung."))

    # 2. External Supabase configuration checks
    for prefix, label in (("CRM", "NanoBanana / CRM Supabase"), ("PFAPP", "profilfoto-v2 App Supabase")):
        try:
            _supabase_creds(prefix)
        except cc._SourceNotConfigured as exc:
            gaps.append(
                _gap(
                    f"env_{prefix.lower()}_supabase",
                    f"{label} nicht konfiguriert ({exc}).",
                    f"{prefix}_SUPABASE_URL und {prefix}_SUPABASE_KEY in der Laufzeitumgebung setzen.",
                    area="config",
                    severity="error",
                )
            )
            alerts.append(_alert("error", f"{label} fehlt", str(exc)))

    # 3. Check if cockpit_service is merged yet
    try:
        importlib.import_module("app.services.cockpit_service")
    except ModuleNotFoundError:
        gaps.append(
            _gap(
                "cockpit_service_not_merged",
                "app.services.cockpit_service ist in diesem Branch noch nicht gemergt (lokaler Fallback aktiv).",
                "Nach Merge mit feat/cockpit-api nutzt das MCP automatisch cockpit.* + cockpit_service.",
                area="architecture",
                severity="info",
            )
        )

    errors_n = sum(1 for g in gaps if g.get("severity") == "error")
    warns_n = sum(1 for g in gaps if g.get("severity") == "warn")

    kpis = [
        _kpi("gaps_total", "Offene Datenlücken", len(gaps), "count"),
        _kpi("gaps_error", "Kritische Lücken", errors_n, "count"),
        _kpi("gaps_warn", "Warnungen", warns_n, "count"),
        _kpi("unclassified_replies", "Unklassifizierte Replies", unclassified, "count"),
        _kpi("inboxes_auto_paused", "Auto-Pausierte Postfächer", len(auto_paused), "count"),
        _kpi("notifications_rows", "Notification-Zeilen", notif_count, "count"),
    ]
    funnel = {
        "title": "Datenqualität & Vollständigkeit",
        "stages": [
            _stage("gaps_total", "Erkannte Lücken", len(gaps), parent=None, parent_count=None),
            _stage("gaps_warn", "Warnungen", warns_n, parent="gaps_total", parent_count=max(len(gaps), 1)),
            _stage("gaps_error", "Kritisch", errors_n, parent="gaps_total", parent_count=max(len(gaps), 1)),
        ],
    }

    by_area: dict[str, int] = {}
    for g in gaps:
        a = str(g.get("area") or "general")
        by_area[a] = by_area.get(a, 0) + 1
    breakdown = [{"area": k, "gaps_count": v} for k, v in sorted(by_area.items())]

    return _build_response(
        area="data_gaps",
        period="all",
        kpis=kpis,
        funnel=funnel,
        series=[],
        breakdown=breakdown,
        alerts=alerts,
        gaps=gaps,
    )


# ---------------------------------------------------------------------------
# MCP Tool Registrations (strictly read-only, shared /api/mcp server)
# ---------------------------------------------------------------------------

async def _run_readonly_tool(coro_fn, *args, **kwargs) -> str:
    try:
        async with _adb.AsyncSessionLocal() as db:
            data = await coro_fn(db, *args, **kwargs)
        return _dump(data)
    except CockpitValidationError as exc:
        return _dump({"error": str(exc), "code": "validation_error"})
    except Exception as exc:
        log.exception("Cockpit MCP tool %s failed", getattr(coro_fn, "__name__", "?"))
        return _dump({"error": cc._sanitize_error(exc), "code": "internal_error"})


@leads_mcp.tool()
async def cockpit_overview(period: str = "30d") -> str:
    """Read-only system pulse across all 5 cockpit pillars (Outreach, SEO, Retention, Funnels/UTM, CRM/Revenue) plus top alerts.

    period: '7d' | '14d' | '30d' | '90d' | 'all' (default '30d')."""
    return await _run_readonly_tool(cockpit_overview_core, period=period)


@leads_mcp.tool()
async def cockpit_outreach(
    period: str = "30d",
    channel: str = "all",
    campaign_id: int | None = None,
) -> str:
    """Read-only cold outreach funnel (Quickly + IG + LinkedIn + initiativ-apply), inbox health (auto-pause/bounce), unclassified replies and daily series.

    period: '7d' | '14d' | '30d' | '90d' | 'all'.
    channel: 'all' | 'quickly' | 'insta_autohaus' | 'insta_kiauto' | 'li_pratik' | 'li_meltem' | 'initiativ' | 'seo_geo_dm' | 'ki_karte_dm'.
    campaign_id: optional positive integer to filter a single Quickly campaign."""
    return await _run_readonly_tool(
        cockpit_outreach_core,
        period=period,
        channel=channel,
        campaign_id=campaign_id,
    )


@leads_mcp.tool()
async def cockpit_seo(period: str = "30d", domain: str = "all") -> str:
    """Read-only SEO & GEO overview across all domains (GSC clicks, impressions, avg position, GEO/AI citations, winners/losers, pages_built).

    period: '7d' | '14d' | '30d' | '90d' | 'all'.
    domain: 'all', 'own', 'client', or exact domain (e.g. 'profilfoto-ki.de')."""
    return await _run_readonly_tool(cockpit_seo_core, period=period, domain=domain)


@leads_mcp.tool()
async def cockpit_retention(
    period: str = "30d",
    brand: str = "all",
    platform: str = "all",
    piece_key: str | None = None,
) -> str:
    """Read-only normalized 20-point retention curves, 3s-hold, top/flop reels and cross-platform comparison.

    period: '7d' | '14d' | '30d' | '90d' | 'all'.
    brand: 'all' | 'profilfoto' | 'autohaus' | 'kiauto' (or custom brand after cockpit_service merge).
    platform: 'all' | 'ig' | 'tt' | 'yt' | 'fb'.
    piece_key: optional content piece identifier filter."""
    return await _run_readonly_tool(
        cockpit_retention_core,
        period=period,
        brand=brand,
        platform=platform,
        piece_key=piece_key,
    )


@leads_mcp.tool()
async def cockpit_crm_revenue(period: str = "30d", segment: str = "all") -> str:
    """Read-only CRM pipeline, claw.angebote, due follow-ups, profilfoto-ki.de & app revenue and ki.karte funnel.

    period: '7d' | '14d' | '30d' | '90d' | 'all'.
    segment: 'all' | 'profilfoto' | 'crm' | 'angebote' | 'kikarte' | 'apps'."""
    return await _run_readonly_tool(cockpit_crm_revenue_core, period=period, segment=segment)


@leads_mcp.tool()
async def cockpit_data_gaps() -> str:
    """Read-only live list of data gaps, stale feeds, unclassified replies, auto-paused inboxes and storage warnings."""
    return await _run_readonly_tool(cockpit_data_gaps_core)


# ---------------------------------------------------------------------------
# Tool 7: gehirn_add_signal (append-only Markdown signal to safak-gehirn/eingang/)
# ---------------------------------------------------------------------------

_SIGNAL_SECRET_PATTERNS = (
    re.compile(
        r"\b(?:sk-|sk_live_|sk_test_|ghp_|gho_|github_pat_|xoxb-|xoxp-|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.eyJ)"
    ),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
_SIGNAL_VALID_STATUSES = ("offen", "blocked", "done", "delegiert")
_SIGNAL_VALID_TYPEN = (
    "SIGNAL",
    "HEARTBEAT",
    "HERMES",
    "CODEX",
    "CLAUDE",
    "ANTIGRAVITY",
    "MILESTONE",
    "RELEASE",
    "DECISION",
    "AUDIT",
    "BLOCKER",
)


def _signal_contains_secret(value: str) -> bool:
    for pat in _SIGNAL_SECRET_PATTERNS:
        if pat.search(value):
            return True
    return False


def _slugify_signal_token(raw: str, *, fallback: str = "signal", max_len: int = 48) -> str:
    text_val = (raw or "").strip().lower()
    replacements = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
    }
    for src, dst in replacements.items():
        text_val = text_val.replace(src, dst)
    slug = re.sub(r"[^a-z0-9]+", "-", text_val).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if not slug:
        return fallback
    return slug[:max_len].strip("-") or fallback


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    return f'"{escaped}"'


async def gehirn_add_signal_core(
    *,
    titel: str,
    inhalt: str,
    author: str = "codex-cloud",
    typ: str = "SIGNAL",
    projekt_id: str | None = None,
    quelle: str | None = None,
    status: str = "offen",
    slug: str | None = None,
    datum: str | None = None,
) -> dict[str, Any]:
    """Append-only Markdown signal writer to `TRW123123/safak-gehirn/eingang/`."""
    titel_clean = (titel or "").strip()
    inhalt_clean = (inhalt or "").strip()
    if len(titel_clean) < 2 or len(titel_clean) > 140:
        raise CockpitValidationError("titel muss zwischen 2 und 140 Zeichen lang sein.")
    if len(inhalt_clean) < 2 or len(inhalt_clean) > 12000:
        raise CockpitValidationError("inhalt muss zwischen 2 und 12000 Zeichen lang sein.")

    author_slug = _slugify_signal_token(author or "codex-cloud", fallback="agent", max_len=24)
    typ_clean = (typ or "SIGNAL").strip().upper()
    if typ_clean not in _SIGNAL_VALID_TYPEN:
        raise CockpitValidationError(
            f"Ungültiger typ '{typ}'. Erlaubt: {', '.join(_SIGNAL_VALID_TYPEN)}"
        )

    status_clean = (status or "offen").strip().lower()
    if status_clean not in _SIGNAL_VALID_STATUSES:
        raise CockpitValidationError(
            f"Ungültiger status '{status}'. Erlaubt: {', '.join(_SIGNAL_VALID_STATUSES)}"
        )

    projekt_clean = (projekt_id or "").strip() or None
    if projekt_clean and not re.match(r"^[A-Za-z0-9_-]{1,32}$", projekt_clean):
        raise CockpitValidationError("projekt_id darf nur Buchstaben, Ziffern, - und _ enthalten.")

    quelle_clean = (quelle or "").strip() or None
    if quelle_clean and len(quelle_clean) > 500:
        raise CockpitValidationError("quelle darf maximal 500 Zeichen lang sein.")

    if datum:
        datum_clean = datum.strip()
        try:
            date.fromisoformat(datum_clean)
        except ValueError as exc:
            raise CockpitValidationError("datum muss im Format YYYY-MM-DD sein.") from exc
    else:
        datum_clean = cc._berlin_today().isoformat()

    file_slug = _slugify_signal_token(slug or titel_clean, fallback="signal", max_len=48)

    # Credential scan across all user-supplied fields before any network call
    scan_blob = "\n".join(
        part
        for part in (titel_clean, inhalt_clean, author, quelle_clean or "", slug or "", projekt_clean or "")
        if part
    )
    if _signal_contains_secret(scan_blob):
        raise CockpitValidationError("Credential-Scan: potenzielles Secret erkannt — Signal wurde blockiert.")

    token = (
        os.getenv("GEHIRN_GITHUB_TOKEN", "").strip()
        or os.getenv("GITHUB_TOKEN", "").strip()
    )
    repo = os.getenv("GEHIRN_GITHUB_REPO", "TRW123123/safak-gehirn").strip() or "TRW123123/safak-gehirn"
    branch = os.getenv("GEHIRN_GITHUB_BRANCH", "main").strip() or "main"
    if not token:
        return {
            "ok": False,
            "code": "not_configured",
            "error": "GEHIRN_GITHUB_TOKEN / GITHUB_TOKEN nicht gesetzt.",
        }

    now_iso = _now_iso()
    fm_lines = [
        "---",
        f"titel: {_yaml_quote(titel_clean)}",
        f"datum: {_yaml_quote(datum_clean)}",
        f"zeit: {_yaml_quote(now_iso)}",
        f"absender: {_yaml_quote(author_slug)}",
        f"typ: {_yaml_quote(typ_clean)}",
        f"status: {_yaml_quote(status_clean)}",
    ]
    if projekt_clean:
        fm_lines.append(f"projekt_id: {_yaml_quote(projekt_clean)}")
    if quelle_clean:
        fm_lines.append(f"quelle: {_yaml_quote(quelle_clean)}")
    fm_lines.append("---")

    meta_bullets = [
        f"- **Absender:** `{author_slug}`",
        f"- **Typ:** `{typ_clean}`",
        f"- **Status:** `{status_clean}`",
        f"- **Zeit (UTC):** `{now_iso}`",
    ]
    if projekt_clean:
        meta_bullets.append(f"- **Projekt:** `{projekt_clean}`")
    if quelle_clean:
        meta_bullets.append(f"- **Quelle:** `{quelle_clean}`")

    markdown_body = "\n".join(
        [
            *fm_lines,
            "",
            f"# {titel_clean}",
            "",
            *meta_bullets,
            "",
            inhalt_clean,
            "",
        ]
    )
    encoded = base64.b64encode(markdown_body.encode("utf-8")).decode("ascii")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "quickly-cockpit-mcp/1.0",
    }

    candidates = [
        f"eingang/{datum_clean}-{author_slug}-{file_slug}.md",
        f"eingang/{datum_clean}-{author_slug}-{file_slug}-{secrets.token_hex(2)}.md",
    ]

    last_err = ""
    async with httpx.AsyncClient(timeout=cc.HTTP_TIMEOUT_SECONDS) as client:
        for rel_path in candidates:
            url = f"https://api.github.com/repos/{repo}/contents/{rel_path}"
            # Append-only: NEVER send `sha`, so GitHub refuses to overwrite an existing file (HTTP 422)
            payload = {
                "message": f"[signal] {author_slug}: {titel_clean[:72]}",
                "content": encoded,
                "branch": branch,
            }
            resp = await client.put(url, headers=headers, json=payload)
            if resp.status_code in (200, 201):
                body = resp.json() if resp.content else {}
                content_obj = body.get("content") if isinstance(body, dict) else {}
                commit_obj = body.get("commit") if isinstance(body, dict) else {}
                # Invalidate cached gehirn responses so /m/gehirn sees the new signal immediately
                try:
                    mod = importlib.import_module("app.services.cockpit_service")
                    inv = getattr(mod, "_invalidate_gehirn_cache", None)
                    if callable(inv):
                        inv()
                except Exception:
                    pass
                return {
                    "ok": True,
                    "repo": repo,
                    "branch": branch,
                    "path": rel_path,
                    "sha": (content_obj or {}).get("sha"),
                    "commit_sha": (commit_obj or {}).get("sha"),
                    "html_url": (content_obj or {}).get("html_url"),
                    "datum": datum_clean,
                    "author": author_slug,
                    "typ": typ_clean,
                    "status": status_clean,
                }
            if resp.status_code == 422:
                last_err = f"Datei existiert bereits ({rel_path})"
                continue
            last_err = f"GitHub API HTTP {resp.status_code}"
            break

    return {
        "ok": False,
        "code": "github_write_failed",
        "error": last_err or "Signal konnte nicht nach GitHub geschrieben werden.",
    }


@leads_mcp.tool()
async def gehirn_add_signal(
    titel: str,
    inhalt: str,
    author: str = "codex-cloud",
    typ: str = "SIGNAL",
    projekt_id: str | None = None,
    quelle: str | None = None,
    status: str = "offen",
    slug: str | None = None,
    datum: str | None = None,
) -> str:
    """Append-only signal writer to `TRW123123/safak-gehirn/eingang/YYYY-MM-DD-<author>-<slug>.md` via GitHub Contents API (with secret scan).

    Use for cloud agents (e.g. Codex Cloud, Hermes) to post findings, milestones, blockers or heartbeat signals
    without editing `gehirn-index.json` directly."""
    try:
        data = await gehirn_add_signal_core(
            titel=titel,
            inhalt=inhalt,
            author=author,
            typ=typ,
            projekt_id=projekt_id,
            quelle=quelle,
            status=status,
            slug=slug,
            datum=datum,
        )
        return _dump(data)
    except CockpitValidationError as exc:
        return _dump({"ok": False, "error": str(exc), "code": "validation_error"})
    except Exception as exc:
        log.exception("Cockpit MCP tool gehirn_add_signal failed")
        return _dump({"ok": False, "error": cc._sanitize_error(exc), "code": "internal_error"})
