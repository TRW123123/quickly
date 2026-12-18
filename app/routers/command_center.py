"""Unified Mobile Command Center API (`/api/mobile/hub/*`).

Aggregates local Quickly stats/replies with external Supabase data sources:
- NanoBanana Supabase (`CRM_SUPABASE_URL`, `CRM_SUPABASE_KEY`):
  - schema `crm`: contacts, deals, activities, angebot_events
  - schema `public` RPCs: `lab_site_clicks_daily`, `profilfoto_lab_get_kikarte_trichter`
- profilfoto-v2 Supabase (`PFAPP_SUPABASE_URL`, `PFAPP_SUPABASE_KEY`):
  - schema `public` RPCs: `lab_product_funnel`, `lab_funnel_by_source`, `lab_clicks_daily`

All external calls use `httpx.AsyncClient` with a short timeout (8s) and are
strictly fail-soft (`asyncio.gather(..., return_exceptions=True)`): an upstream
402, timeout, or missing configuration never crashes an endpoint. Analytics
queries (`/overview` Lab portion and `/numbers`) are cached in memory for 180s.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import time as time_provider
from app.auth import get_current_user
from app.database import get_db
from app.models import Campaign, EmailLog, Lead, LeadReply, ReplyInbox

log = logging.getLogger("quickly.command_center")

router = APIRouter(prefix="/api/mobile/hub", tags=["mobile-hub"])

HTTP_TIMEOUT_SECONDS = 8.0
CACHE_TTL_SECONDS = 180.0

_OPEN_TASK_STATUSES = ("Nicht gestartet", "Wird ausgeführt")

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

_TRACKED_SITES = (
    "ki-automatisieren.de",
    "profilfoto-ki.de",
    "autohaus-video.de",
)

# ── In-memory TTL cache (180s) for analytics queries ─────────────────────────

_analytics_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    """Clear the in-memory analytics cache (used by tests and manual refresh)."""
    _analytics_cache.clear()


def _cache_get(key: str) -> tuple[bool, Any]:
    entry = _analytics_cache.get(key)
    if entry is None:
        return False, None
    ts, value = entry
    if time.monotonic() - ts > CACHE_TTL_SECONDS:
        _analytics_cache.pop(key, None)
        return False, None
    return True, value


def _cache_set(key: str, value: Any) -> None:
    _analytics_cache[key] = (time.monotonic(), value)


# ── Date & formatting helpers ────────────────────────────────────────────────

def _berlin_today() -> date:
    """Return today's date in Europe/Berlin (falls back to CET if tzdata is absent)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Berlin")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=1))).date()


def _last_days(days: int, today: Optional[date] = None) -> list[str]:
    base = today or _berlin_today()
    return [(base - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]


def _iso_date_only(value: Any) -> Optional[str]:
    if not value:
        return None
    s = str(value).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return None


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


def _sanitize_error(exc: BaseException) -> str:
    """Return a concise, secret-free error description for source_status/warnings."""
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


# ── Supabase REST / RPC client helpers ───────────────────────────────────────

class _SourceNotConfigured(RuntimeError):
    pass


def _supabase_env(prefix: str) -> tuple[str, str]:
    url = os.getenv(f"{prefix}_SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv(f"{prefix}_SUPABASE_KEY", "").strip()
    if not url or not key:
        raise _SourceNotConfigured(
            f"{prefix}_SUPABASE_URL / {prefix}_SUPABASE_KEY nicht gesetzt"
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
    schema: str = "crm",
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


async def _sb_patch(
    client: httpx.AsyncClient,
    prefix: str,
    table: str,
    filter_params: dict[str, str],
    body: dict[str, Any],
    *,
    schema: str = "crm",
) -> Any:
    url, key = _supabase_env(prefix)
    headers = _make_headers(key, schema=schema, write=True)
    headers["Prefer"] = "return=representation"
    resp = await client.patch(
        f"{url}/rest/v1/{table}",
        params=filter_params,
        json=body,
        headers=headers,
    )
    resp.raise_for_status()
    return resp.json() if resp.content else []


async def _sb_post(
    client: httpx.AsyncClient,
    prefix: str,
    table: str,
    body: dict[str, Any],
    *,
    schema: str = "crm",
) -> Any:
    url, key = _supabase_env(prefix)
    headers = _make_headers(key, schema=schema, write=True)
    headers["Prefer"] = "return=representation"
    resp = await client.post(
        f"{url}/rest/v1/{table}",
        json=body,
        headers=headers,
    )
    resp.raise_for_status()
    return resp.json() if resp.content else []


# ── Local Quickly stats ──────────────────────────────────────────────────────

async def _fetch_quickly_stats(db: AsyncSession) -> dict[str, int]:
    from app.mcp_campaigns import _is_unanswered

    stmt = select(ReplyInbox).where(
        ReplyInbox.status != "erledigt",
        ReplyInbox.status != "auto",
    )
    open_rows = list((await db.execute(stmt.limit(500))).scalars())

    unanswered_count = 0
    for row in open_rows:
        reply = await db.get(LeadReply, row.lead_reply_id)
        lead = await db.get(Lead, row.lead_id)
        if reply is not None and lead is not None:
            if await _is_unanswered(db, lead, reply) is False:
                continue
        unanswered_count += 1

    positive_count = (
        await db.execute(
            select(func.count(ReplyInbox.id)).where(
                ReplyInbox.is_positive.is_(True),
                ReplyInbox.status != "auto",
            )
        )
    ).scalar_one() or 0

    now_utc = time_provider.utcnow()
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = (
        await db.execute(
            select(func.count(EmailLog.id)).where(EmailLog.sent_at >= today_start)
        )
    ).scalar_one() or 0

    active_campaigns = (
        await db.execute(
            select(func.count(Campaign.id)).where(Campaign.paused.is_(False))
        )
    ).scalar_one() or 0

    return {
        "unanswered_count": int(unanswered_count),
        "positive_count": int(positive_count),
        "sent_today": int(sent_today),
        "active_campaigns": int(active_campaigns),
    }


# ── External CRM snapshot ────────────────────────────────────────────────────

async def _fetch_crm_raw(client: httpx.AsyncClient) -> dict[str, list[dict[str, Any]]]:
    contacts_coro = _sb_get(
        client,
        "CRM",
        "contacts",
        {
            "select": "id,first_name,last_name,email,reminder_date,overall_status,temperature,campaign,preferred_channel,account:accounts(name)",
            "reminder_date": "not.is.null",
            "order": "reminder_date.asc",
            "limit": "500",
        },
        schema="crm",
    )
    deals_coro = _sb_get(
        client,
        "CRM",
        "deals",
        {
            "select": "id,title,value,status,stage,next_step,reminder_date,expected_close_date,offer_id,account:accounts(name),contact:contacts(first_name,last_name,preferred_channel)",
            "status": "eq.open",
            "order": "reminder_date.asc.nullslast,value.desc",
            "limit": "500",
        },
        schema="crm",
    )
    tasks_coro = _sb_get(
        client,
        "CRM",
        "activities",
        {
            "select": "id,type,subject,notes,status,priority,activity_date,is_task,deal:deals(title),contact:contacts(first_name,last_name),account:accounts(name)",
            "status": "in.(Nicht gestartet,Wird ausgeführt)",
            "order": "activity_date.asc",
            "limit": "500",
        },
        schema="crm",
    )
    offers_coro = _sb_get(
        client,
        "CRM",
        "angebot_events",
        {
            "select": "*",
            "order": "created_at.desc",
            "limit": "200",
        },
        schema="crm",
    )

    contacts_res, deals_res, tasks_res, offers_res = await asyncio.gather(
        contacts_coro, deals_coro, tasks_coro, offers_coro, return_exceptions=True
    )

    # Core tables (contacts, deals, tasks): if all three fail, propagate first error
    core_errors = [r for r in (contacts_res, deals_res, tasks_res) if isinstance(r, BaseException)]
    if len(core_errors) == 3:
        raise core_errors[0]

    # angebot_events is optional (table may not exist in older CRM snapshots)
    offers_list: list[dict[str, Any]] = []
    if not isinstance(offers_res, BaseException):
        offers_list = offers_res

    return {
        "contacts": [] if isinstance(contacts_res, BaseException) else contacts_res,
        "deals": [] if isinstance(deals_res, BaseException) else deals_res,
        "tasks": [] if isinstance(tasks_res, BaseException) else tasks_res,
        "angebot_events": offers_list,
    }


def _contact_item(c: dict[str, Any]) -> dict[str, Any]:
    name = f"{c.get('first_name') or ''} {c.get('last_name') or ''}".strip() or (c.get("email") or "Kontakt")
    account = c.get("account") or {}
    subtitle = (account.get("name") if isinstance(account, dict) else None) or c.get("email") or ""
    return {
        "id": str(c.get("id", "")),
        "entity_type": "contact",
        "title": name,
        "subtitle": subtitle,
        "due_date": _iso_date_only(c.get("reminder_date")),
        "stage": str(c.get("overall_status") or c.get("temperature") or ""),
        "value": 0,
        "status": str(c.get("overall_status") or c.get("temperature") or "cold"),
        "next_step": str(c.get("campaign") or ""),
        "channel": str(c.get("preferred_channel") or ""),
    }


def _deal_item(d: dict[str, Any]) -> dict[str, Any]:
    account = d.get("account") or {}
    contact = d.get("contact") or {}
    acc_name = account.get("name") if isinstance(account, dict) else None
    contact_name = (
        f"{contact.get('first_name') or ''} {contact.get('last_name') or ''}".strip()
        if isinstance(contact, dict)
        else ""
    )
    subtitle = acc_name or contact_name or ""
    channel = (contact.get("preferred_channel") if isinstance(contact, dict) else None) or ""
    return {
        "id": str(d.get("id", "")),
        "entity_type": "deal",
        "title": str(d.get("title") or "Deal"),
        "subtitle": subtitle,
        "due_date": _iso_date_only(d.get("reminder_date") or d.get("expected_close_date")),
        "stage": str(d.get("stage") or "new"),
        "value": round(_safe_float(d.get("value")), 2),
        "status": str(d.get("status") or "open"),
        "next_step": str(d.get("next_step") or ""),
        "channel": str(channel),
    }


def _task_item(t: dict[str, Any]) -> dict[str, Any]:
    account = t.get("account") or {}
    deal = t.get("deal") or {}
    contact = t.get("contact") or {}
    subtitle = (
        (deal.get("title") if isinstance(deal, dict) else None)
        or (account.get("name") if isinstance(account, dict) else None)
        or (
            f"{contact.get('first_name') or ''} {contact.get('last_name') or ''}".strip()
            if isinstance(contact, dict)
            else ""
        )
        or ""
    )
    return {
        "id": str(t.get("id", "")),
        "entity_type": "task",
        "title": str(t.get("subject") or "Aufgabe"),
        "subtitle": subtitle,
        "due_date": _iso_date_only(t.get("activity_date")),
        "stage": str(t.get("priority") or ""),
        "value": 0,
        "status": str(t.get("status") or "Nicht gestartet"),
        "next_step": str(t.get("notes") or "")[:140],
        "channel": str(t.get("type") or ""),
    }


def _build_crm_tabs(raw: dict[str, list[dict[str, Any]]], today_str: str) -> dict[str, Any]:
    contacts = raw.get("contacts") or []
    deals = raw.get("deals") or []
    tasks = raw.get("tasks") or []
    angebot_events = raw.get("angebot_events") or []

    overdue_items: list[dict[str, Any]] = []
    today_items: list[dict[str, Any]] = []

    for c in contacts:
        rd = _iso_date_only(c.get("reminder_date"))
        if not rd:
            continue
        if rd < today_str:
            overdue_items.append(_contact_item(c))
        elif rd == today_str:
            today_items.append(_contact_item(c))

    open_deals = [d for d in deals if (d.get("status") or "open") == "open"]
    for d in open_deals:
        rd = _iso_date_only(d.get("reminder_date"))
        if not rd:
            continue
        if rd < today_str:
            overdue_items.append(_deal_item(d))
        elif rd == today_str:
            today_items.append(_deal_item(d))

    open_tasks = [t for t in tasks if (t.get("status") or "") in _OPEN_TASK_STATUSES]
    for t in open_tasks:
        item = _task_item(t)
        ad = _iso_date_only(t.get("activity_date"))
        if ad and ad < today_str:
            overdue_items.append(item)
        today_items.append(item)

    # Sort open deals by reminder_date ASC (nulls last), then value DESC
    sorted_deals = sorted(
        open_deals,
        key=lambda d: (
            _iso_date_only(d.get("reminder_date")) is None,
            _iso_date_only(d.get("reminder_date")) or "9999-12-31",
            -_safe_float(d.get("value")),
        ),
    )
    deals_items = [_deal_item(d) for d in sorted_deals]

    # Offers: latest event per angebot/offer_id from angebot_events + open deals with stage == 'offer_sent'
    offers_items: list[dict[str, Any]] = []
    seen_offer_keys: set[str] = set()
    for ev in angebot_events:
        key = str(ev.get("angebot_nr") or ev.get("offer_id") or ev.get("deal_id") or ev.get("id") or "")
        if not key or key in seen_offer_keys:
            continue
        seen_offer_keys.add(key)
        ev_status = str(ev.get("event_type") or ev.get("status") or "sent")
        if ev_status.lower() in ("won", "lost", "accepted", "rejected", "cancelled", "abgelehnt", "angenommen"):
            continue
        offers_items.append(
            {
                "id": str(ev.get("deal_id") or ev.get("id") or key),
                "entity_type": "offer",
                "title": str(ev.get("title") or ev.get("angebot_nr") or ev.get("offer_id") or "Angebot"),
                "subtitle": str(ev.get("customer_name") or ev.get("account_name") or ev.get("recipient") or ""),
                "due_date": _iso_date_only(ev.get("valid_until") or ev.get("created_at")),
                "stage": "offer_sent",
                "value": round(_safe_float(ev.get("value") or ev.get("amount_eur") or ev.get("total_eur")), 2),
                "status": ev_status,
                "next_step": str(ev.get("notes") or ev.get("next_step") or ""),
                "channel": str(ev.get("channel") or "email"),
            }
        )

    for d in sorted_deals:
        if (d.get("stage") or "") != "offer_sent":
            continue
        deal_key = str(d.get("offer_id") or d.get("id") or "")
        if deal_key in seen_offer_keys or str(d.get("id") or "") in seen_offer_keys:
            continue
        seen_offer_keys.add(deal_key)
        item = _deal_item(d)
        item["entity_type"] = "offer"
        offers_items.append(item)

    open_deals_value = round(sum(_safe_float(d.get("value")) for d in open_deals), 2)

    return {
        "counts": {
            "overdue": len(overdue_items),
            "today": len(today_items),
            "deals": len(deals_items),
            "offers": len(offers_items),
        },
        "summary": {
            "overdue_count": len(overdue_items),
            "today_count": len(today_items),
            "open_tasks_count": len(open_tasks),
            "open_deals_count": len(open_deals),
            "open_deals_value": open_deals_value,
            "open_offers_count": len(offers_items),
        },
        "tabs": {
            "overdue": overdue_items,
            "today": today_items,
            "deals": deals_items,
            "offers": offers_items,
        },
    }


# ── External Analytics (Revenue, Clicks, Kikarte) ────────────────────────────

async def _fetch_pfapp_revenue(client: httpx.AsyncClient) -> dict[str, Any]:
    funnel_res, source_res = await asyncio.gather(
        _sb_rpc(client, "PFAPP", "lab_product_funnel"),
        _sb_rpc(client, "PFAPP", "lab_funnel_by_source"),
        return_exceptions=True,
    )
    if isinstance(funnel_res, BaseException) and isinstance(source_res, BaseException):
        raise funnel_res

    funnel_row: dict[str, Any] = {}
    if not isinstance(funnel_res, BaseException) and isinstance(funnel_res, list) and funnel_res:
        funnel_row = funnel_res[0] or {}
    elif not isinstance(funnel_res, BaseException) and isinstance(funnel_res, dict):
        funnel_row = funnel_res

    by_source = source_res if (not isinstance(source_res, BaseException) and isinstance(source_res, list)) else []
    revenue_cents = sum(_safe_float(r.get("revenue_cents")) for r in by_source)
    total_eur = round(revenue_cents / 100.0, 2)
    paying_customers = _safe_int(
        funnel_row.get("buyers"),
        sum(_safe_int(r.get("buyers")) for r in by_source),
    )
    avg_eur = round(total_eur / paying_customers, 2) if paying_customers > 0 else 0.0

    # Optional 30-day orders breakdown (fail-soft if RLS blocks direct table access)
    orders_30d = 0
    eur_30d = 0.0
    try:
        since_30d = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        orders_rows = await _sb_get(
            client,
            "PFAPP",
            "orders",
            {
                "select": "amount_cents,status,created_at",
                "status": "eq.paid",
                "created_at": f"gte.{since_30d}",
                "limit": "1000",
            },
            schema="public",
        )
        orders_30d = len(orders_rows)
        eur_30d = round(sum(_safe_float(r.get("amount_cents")) for r in orders_rows) / 100.0, 2)
    except Exception:
        orders_30d = 0
        eur_30d = 0.0

    return {
        "available": True,
        "total_eur": total_eur,
        "paying_customers": paying_customers,
        "avg_eur": avg_eur,
        "orders_30d": orders_30d,
        "eur_30d": eur_30d,
        "funnel": {
            "visits": _safe_int(funnel_row.get("visits")),
            "signups": _safe_int(funnel_row.get("signups")),
            "generations": _safe_int(funnel_row.get("generations")),
            "buyers": paying_customers,
        },
    }


async def _fetch_pfapp_clicks_daily(client: httpx.AsyncClient, days: int) -> list[dict[str, Any]]:
    data = await _sb_rpc(client, "PFAPP", "lab_clicks_daily", {"p_days": days})
    return data if isinstance(data, list) else []


async def _fetch_site_clicks_daily(client: httpx.AsyncClient, days: int) -> list[dict[str, Any]]:
    data = await _sb_rpc(client, "CRM", "lab_site_clicks_daily", {"p_days": days})
    return data if isinstance(data, list) else []


async def _fetch_kikarte_trichter(client: httpx.AsyncClient, days: int = 14) -> dict[str, Any]:
    today = _berlin_today()
    von = (today - timedelta(days=days - 1)).isoformat()
    bis = today.isoformat()
    data = await _sb_rpc(
        client,
        "CRM",
        "profilfoto_lab_get_kikarte_trichter",
        {"p_von": von, "p_bis": bis},
    )
    rows = data if isinstance(data, list) else []
    gesamt = next((r for r in rows if r.get("ist_gesamt")), None)
    if gesamt is None and rows:
        gesamt = {
            "kommentiert": sum(_safe_int(r.get("kommentiert")) for r in rows),
            "gefolgt_pdf": sum(_safe_int(r.get("gefolgt_pdf")) for r in rows),
            "rolle_beantwortet": sum(_safe_int(r.get("rolle_beantwortet")) for r in rows),
            "crm_heiss": sum(_safe_int(r.get("crm_heiss")) for r in rows),
        }
    gesamt = gesamt or {}
    comments = _safe_int(gesamt.get("kommentiert"))
    pdfs = _safe_int(gesamt.get("gefolgt_pdf"))
    answers = _safe_int(gesamt.get("rolle_beantwortet"))
    warm_leads = _safe_int(gesamt.get("crm_heiss"))
    return {
        "available": True,
        "comments_14d": comments,
        "pdfs_14d": pdfs,
        "answers_14d": answers,
        "warm_leads": warm_leads,
        "steps": [
            {"label": "Kommentare", "count": comments},
            {"label": "PDF erhalten", "count": pdfs},
            {"label": "Antworten", "count": answers},
            {"label": "Warm/Heiß CRM", "count": warm_leads},
        ],
    }


def _aggregate_daily_clicks(
    pf_daily: list[dict[str, Any]],
    site_daily: list[dict[str, Any]],
    days: int,
) -> list[dict[str, Any]]:
    dates = _last_days(days)
    buckets: dict[str, dict[str, int]] = {
        d: {"ki_automatisieren": 0, "profilfoto": 0, "autohaus": 0}
        for d in dates
    }
    for row in pf_daily:
        d = _iso_date_only(row.get("day"))
        if d in buckets:
            buckets[d]["profilfoto"] += _safe_int(row.get("clicks"))
    for row in site_daily:
        d = _iso_date_only(row.get("day"))
        if d not in buckets:
            continue
        site = str(row.get("site") or "").strip().lower()
        clicks = _safe_int(row.get("clicks"))
        if site == "ki-automatisieren.de":
            buckets[d]["ki_automatisieren"] += clicks
        elif site == "autohaus-video.de":
            buckets[d]["autohaus"] += clicks

    out: list[dict[str, Any]] = []
    for d in dates:
        b = buckets[d]
        total = b["ki_automatisieren"] + b["profilfoto"] + b["autohaus"]
        out.append(
            {
                "date": d,
                "ki_automatisieren": b["ki_automatisieren"],
                "profilfoto": b["profilfoto"],
                "autohaus": b["autohaus"],
                "total": total,
            }
        )
    return out


def _aggregate_utm_by_channel(
    pf_daily: list[dict[str, Any]],
    site_daily: list[dict[str, Any]],
    days: int,
) -> list[dict[str, Any]]:
    valid_dates = set(_last_days(days))
    by_site: dict[str, dict[str, int]] = {
        site: {"instagram": 0, "tiktok": 0, "facebook": 0, "youtube": 0, "other_utm": 0}
        for site in _TRACKED_SITES
    }

    def _add(site: str, rows: list[dict[str, Any]]) -> None:
        target = by_site[site]
        for row in rows:
            d = _iso_date_only(row.get("day"))
            if d not in valid_dates:
                continue
            clicks = _safe_int(row.get("clicks"))
            if clicks <= 0:
                continue
            plat = _platform_of(str(row.get("source") or ""))
            if plat:
                target[plat] += clicks
            elif bool(row.get("is_utm")):
                target["other_utm"] += clicks

    _add("profilfoto-ki.de", pf_daily)
    _add(
        "ki-automatisieren.de",
        [r for r in site_daily if str(r.get("site") or "").strip().lower() == "ki-automatisieren.de"],
    )
    _add(
        "autohaus-video.de",
        [r for r in site_daily if str(r.get("site") or "").strip().lower() == "autohaus-video.de"],
    )

    out: list[dict[str, Any]] = []
    for site in _TRACKED_SITES:
        c = by_site[site]
        total = c["instagram"] + c["tiktok"] + c["facebook"] + c["youtube"] + c["other_utm"]
        out.append(
            {
                "site": site,
                "instagram": c["instagram"],
                "tiktok": c["tiktok"],
                "facebook": c["facebook"],
                "youtube": c["youtube"],
                "other_utm": c["other_utm"],
                "total": total,
            }
        )
    return out


async def _load_analytics_bundle(days: int) -> dict[str, Any]:
    """Load revenue, clicks, and kikarte with 180s in-memory caching & fail-soft handling."""
    cache_key = f"analytics:{days}"
    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    warnings: list[str] = []
    source_status: dict[str, dict[str, Any]] = {
        "pfapp": {"ok": True, "error": None},
        "sites": {"ok": True, "error": None},
        "kikarte": {"ok": True, "error": None},
    }

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        rev_res, pf_clicks_res, site_clicks_res, kikarte_res = await asyncio.gather(
            _fetch_pfapp_revenue(client),
            _fetch_pfapp_clicks_daily(client, days),
            _fetch_site_clicks_daily(client, days),
            _fetch_kikarte_trichter(client, 14),
            return_exceptions=True,
        )

    all_ok = True

    if isinstance(rev_res, BaseException):
        all_ok = False
        err = _sanitize_error(rev_res)
        source_status["pfapp"] = {"ok": False, "error": err}
        warnings.append(f"Umsatz (profilfoto-v2): {err}")
        revenue = {
            "available": False,
            "total_eur": 0,
            "paying_customers": 0,
            "avg_eur": 0,
            "orders_30d": 0,
            "eur_30d": 0,
            "funnel": {"visits": 0, "signups": 0, "generations": 0, "buyers": 0},
        }
    else:
        revenue = rev_res

    if isinstance(pf_clicks_res, BaseException):
        all_ok = False
        err = _sanitize_error(pf_clicks_res)
        if source_status["pfapp"]["ok"]:
            source_status["pfapp"] = {"ok": False, "error": err}
            warnings.append(f"Klicks profilfoto-ki.de: {err}")
        pf_daily: list[dict[str, Any]] = []
    else:
        pf_daily = pf_clicks_res

    if isinstance(site_clicks_res, BaseException):
        all_ok = False
        err = _sanitize_error(site_clicks_res)
        source_status["sites"] = {"ok": False, "error": err}
        warnings.append(f"Seiten-Klicks (NanoBanana): {err}")
        site_daily: list[dict[str, Any]] = []
    else:
        site_daily = site_clicks_res

    if isinstance(kikarte_res, BaseException):
        all_ok = False
        err = _sanitize_error(kikarte_res)
        source_status["kikarte"] = {"ok": False, "error": err}
        warnings.append(f"ki.karte-Trichter: {err}")
        kikarte = {
            "available": False,
            "comments_14d": 0,
            "pdfs_14d": 0,
            "answers_14d": 0,
            "warm_leads": 0,
            "steps": [
                {"label": "Kommentare", "count": 0},
                {"label": "PDF erhalten", "count": 0},
                {"label": "Antworten", "count": 0},
                {"label": "Warm/Heiß CRM", "count": 0},
            ],
        }
    else:
        kikarte = kikarte_res

    bundle = {
        "revenue": revenue,
        "utm_daily": _aggregate_daily_clicks(pf_daily, site_daily, days),
        "utm_by_channel": _aggregate_utm_by_channel(pf_daily, site_daily, days),
        "kikarte": kikarte,
        "source_status": source_status,
        "warnings": warnings,
    }

    if all_ok:
        _cache_set(cache_key, bundle)
    return bundle


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/overview")
async def hub_overview(
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Unified Command Center overview: Quickly + CRM + Revenue + 7d Clicks + ki.karte."""
    today_str = _berlin_today().isoformat()

    async def _load_crm() -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            raw = await _fetch_crm_raw(client)
        return _build_crm_tabs(raw, today_str)

    quickly_res, crm_res, analytics_res = await asyncio.gather(
        _fetch_quickly_stats(db),
        _load_crm(),
        _load_analytics_bundle(7),
        return_exceptions=True,
    )

    warnings: list[str] = []
    source_status: dict[str, dict[str, Any]] = {}

    if isinstance(quickly_res, BaseException):
        err = _sanitize_error(quickly_res)
        warnings.append(f"Quickly: {err}")
        quickly = {
            "unanswered_count": 0,
            "positive_count": 0,
            "sent_today": 0,
            "active_campaigns": 0,
        }
    else:
        quickly = quickly_res

    if isinstance(crm_res, BaseException):
        err = _sanitize_error(crm_res)
        source_status["crm"] = {"ok": False, "error": err}
        warnings.append(f"CRM: {err}")
        crm = {
            "available": False,
            "overdue_count": 0,
            "today_count": 0,
            "open_tasks_count": 0,
            "open_deals_count": 0,
            "open_deals_value": 0,
            "open_offers_count": 0,
        }
    else:
        source_status["crm"] = {"ok": True, "error": None}
        crm = {"available": True, **crm_res["summary"]}

    if isinstance(analytics_res, BaseException):
        err = _sanitize_error(analytics_res)
        source_status["pfapp"] = {"ok": False, "error": err}
        source_status["sites"] = {"ok": False, "error": err}
        source_status["kikarte"] = {"ok": False, "error": err}
        warnings.append(f"Analytics: {err}")
        revenue = {
            "available": False,
            "total_eur": 0,
            "paying_customers": 0,
            "avg_eur": 0,
            "orders_30d": 0,
            "eur_30d": 0,
        }
        clicks_7d = _aggregate_daily_clicks([], [], 7)
        kikarte = {
            "available": False,
            "comments_14d": 0,
            "pdfs_14d": 0,
            "warm_leads": 0,
        }
    else:
        source_status.update(analytics_res["source_status"])
        warnings.extend(analytics_res["warnings"])
        rev = analytics_res["revenue"]
        revenue = {
            "available": rev["available"],
            "total_eur": rev["total_eur"],
            "paying_customers": rev["paying_customers"],
            "avg_eur": rev["avg_eur"],
            "orders_30d": rev["orders_30d"],
            "eur_30d": rev["eur_30d"],
        }
        clicks_7d = analytics_res["utm_daily"]
        kk = analytics_res["kikarte"]
        kikarte = {
            "available": kk["available"],
            "comments_14d": kk["comments_14d"],
            "pdfs_14d": kk["pdfs_14d"],
            "warm_leads": kk["warm_leads"],
        }

    return {
        "quickly": quickly,
        "crm": crm,
        "revenue": revenue,
        "clicks_7d": clicks_7d,
        "kikarte": kikarte,
        "source_status": source_status,
        "warnings": warnings,
    }


CrmTab = Literal["overdue", "today", "deals", "offers"]


@router.get("/crm")
async def hub_crm(
    tab: CrmTab = Query(default="overdue"),
    user=Depends(get_current_user),
):
    """CRM action lists (overdue, today, deals, offers) with fail-soft fallback."""
    today_str = _berlin_today().isoformat()
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            raw = await _fetch_crm_raw(client)
        built = _build_crm_tabs(raw, today_str)
        return {
            "available": True,
            "counts": built["counts"],
            "items": built["tabs"][tab],
            "source_status": {"crm": {"ok": True, "error": None}},
            "warnings": [],
        }
    except Exception as exc:
        err = _sanitize_error(exc)
        log.warning("hub_crm failed: %s", err)
        return {
            "available": False,
            "counts": {"overdue": 0, "today": 0, "deals": 0, "offers": 0},
            "items": [],
            "source_status": {"crm": {"ok": False, "error": err}},
            "warnings": [f"CRM: {err}"],
        }


class CrmActionRequest(BaseModel):
    entity_type: Literal["contact", "deal", "task"]
    id: str = Field(min_length=1, max_length=128)
    action: Literal["complete", "snooze", "note"]
    days: int = Field(default=1, ge=1, le=365)
    note: Optional[str] = Field(default=None, max_length=5000)


@router.post("/crm/action")
async def hub_crm_action(
    data: CrmActionRequest,
    user=Depends(get_current_user),
):
    """Execute a quick CRM action (complete, snooze, note) against NanoBanana `crm`."""
    if data.action == "note" and not (data.note or "").strip():
        raise HTTPException(status_code=400, detail="Notiz darf nicht leer sein.")

    today = _berlin_today()
    new_date = (today + timedelta(days=data.days)).isoformat()

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            if data.action == "snooze":
                if data.entity_type == "contact":
                    await _sb_patch(client, "CRM", "contacts", {"id": f"eq.{data.id}"}, {"reminder_date": new_date})
                elif data.entity_type == "deal":
                    await _sb_patch(client, "CRM", "deals", {"id": f"eq.{data.id}"}, {"reminder_date": new_date})
                else:
                    await _sb_patch(
                        client,
                        "CRM",
                        "activities",
                        {"id": f"eq.{data.id}"},
                        {"activity_date": f"{new_date}T09:00:00Z"},
                    )
                return {
                    "ok": True,
                    "entity_type": data.entity_type,
                    "id": data.id,
                    "action": data.action,
                    "due_date": new_date,
                    "source_status": {"crm": {"ok": True, "error": None}},
                    "warnings": [],
                }

            if data.action == "complete":
                if data.entity_type == "task":
                    await _sb_patch(
                        client,
                        "CRM",
                        "activities",
                        {"id": f"eq.{data.id}"},
                        {"status": "Abgeschlossen"},
                    )
                elif data.entity_type == "contact":
                    await _sb_patch(client, "CRM", "contacts", {"id": f"eq.{data.id}"}, {"reminder_date": None})
                else:
                    await _sb_patch(client, "CRM", "deals", {"id": f"eq.{data.id}"}, {"reminder_date": None})
                return {
                    "ok": True,
                    "entity_type": data.entity_type,
                    "id": data.id,
                    "action": data.action,
                    "source_status": {"crm": {"ok": True, "error": None}},
                    "warnings": [],
                }

            # action == "note"
            note_text = (data.note or "").strip()
            if data.entity_type == "task":
                await _sb_patch(client, "CRM", "activities", {"id": f"eq.{data.id}"}, {"notes": note_text})
            else:
                payload: dict[str, Any] = {
                    "type": "preparation",
                    "subject": "Notiz (Mobile Hub)",
                    "notes": note_text,
                    "is_task": False,
                    "status": "Abgeschlossen",
                    "activity_date": datetime.now(timezone.utc).isoformat(),
                }
                if data.entity_type == "contact":
                    payload["contact_id"] = data.id
                elif data.entity_type == "deal":
                    payload["deal_id"] = data.id
                await _sb_post(client, "CRM", "activities", payload)
            return {
                "ok": True,
                "entity_type": data.entity_type,
                "id": data.id,
                "action": data.action,
                "source_status": {"crm": {"ok": True, "error": None}},
                "warnings": [],
            }
    except Exception as exc:
        err = _sanitize_error(exc)
        log.warning("hub_crm_action failed: %s", err)
        return {
            "ok": False,
            "entity_type": data.entity_type,
            "id": data.id,
            "action": data.action,
            "source_status": {"crm": {"ok": False, "error": err}},
            "warnings": [f"CRM: {err}"],
        }


def _split_name(from_name: str, from_email: str) -> tuple[str, str]:
    cleaned = (from_name or "").strip()
    if cleaned:
        parts = cleaned.split(None, 1)
        return parts[0], (parts[1] if len(parts) > 1 else "")
    local = (from_email or "").split("@", 1)[0].strip()
    return (local or "Unbekannt"), ""


@router.post("/crm/from-reply/{reply_id}")
async def hub_crm_from_reply(
    reply_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Copy a Quickly ReplyInbox row into NanoBanana `crm.contacts` (deduped by email) + `crm.activities`."""
    row = await db.get(ReplyInbox, reply_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Antwort nicht gefunden")

    camp = await db.get(Campaign, row.campaign_id)
    campaign_name = camp.name if camp else f"Kampagne #{row.campaign_id}"
    email = (row.from_email or "").strip().lower()
    first_name, last_name = _split_name(row.from_name or "", email)
    today_str = _berlin_today().isoformat()

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            existing: list[dict[str, Any]] = []
            if email:
                existing = await _sb_get(
                    client,
                    "CRM",
                    "contacts",
                    {
                        "select": "id,first_name,last_name,email,account_id",
                        "email": f"ilike.{quote(email, safe='@._+-')}",
                        "limit": "1",
                    },
                    schema="crm",
                )

            if existing:
                contact_id = str(existing[0]["id"])
                account_id = existing[0].get("account_id")
                created_contact = False
            else:
                notes_parts = []
                if row.company:
                    notes_parts.append(f"Firma: {row.company}")
                if row.snippet:
                    notes_parts.append(f"Antwort: {row.snippet}")
                created = await _sb_post(
                    client,
                    "CRM",
                    "contacts",
                    {
                        "first_name": first_name,
                        "last_name": last_name,
                        "email": email or None,
                        "campaign": campaign_name,
                        "overall_status": "warm",
                        "temperature": "warm",
                        "reminder_date": today_str,
                        "notes": "\n".join(notes_parts) or None,
                    },
                )
                first_row = created[0] if isinstance(created, list) and created else (created if isinstance(created, dict) else {})
                contact_id = str(first_row.get("id") or "")
                account_id = first_row.get("account_id")
                created_contact = True

            activity_notes = f"Kampagne: {campaign_name}"
            if row.company:
                activity_notes += f"\nFirma: {row.company}"
            if row.snippet:
                activity_notes += f"\n\n{row.snippet}"

            activity_payload: dict[str, Any] = {
                "type": "email",
                "subject": (row.subject or f"Antwort ({campaign_name})")[:255],
                "notes": activity_notes,
                "contact_id": contact_id or None,
                "account_id": account_id,
                "is_task": False,
                "status": "Abgeschlossen",
                "activity_date": (
                    row.received_at.isoformat() if row.received_at else datetime.now(timezone.utc).isoformat()
                ),
            }
            await _sb_post(client, "CRM", "activities", activity_payload)

        return {
            "ok": True,
            "contact_id": contact_id,
            "created_contact": created_contact,
            "activity_created": True,
            "source_status": {"crm": {"ok": True, "error": None}},
            "warnings": [],
        }
    except Exception as exc:
        err = _sanitize_error(exc)
        log.warning("hub_crm_from_reply failed: %s", err)
        return {
            "ok": False,
            "contact_id": None,
            "created_contact": False,
            "activity_created": False,
            "source_status": {"crm": {"ok": False, "error": err}},
            "warnings": [f"CRM: {err}"],
        }


@router.get("/numbers")
async def hub_numbers(
    days: int = Query(default=14, ge=1, le=90),
    user=Depends(get_current_user),
):
    """Analytics numbers (revenue + funnel, daily UTM clicks, channel breakdown, ki.karte funnel)."""
    bundle = await _load_analytics_bundle(days)
    rev = bundle["revenue"]
    kk = bundle["kikarte"]
    return {
        "days": days,
        "revenue": {
            "available": rev["available"],
            "total_eur": rev["total_eur"],
            "paying_customers": rev["paying_customers"],
            "avg_eur": rev["avg_eur"],
            "funnel": rev["funnel"],
        },
        "utm_daily": bundle["utm_daily"],
        "utm_by_channel": bundle["utm_by_channel"],
        "kikarte": {
            "available": kk["available"],
            "steps": kk["steps"],
        },
        "source_status": bundle["source_status"],
        "warnings": bundle["warnings"],
    }
