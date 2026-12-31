"""Campaign MCP tools (registered on the existing ``/api/mcp`` server from ``app.mcp_leads``).

Unlike the lead tools, which proxy to the REST API over HTTP, these tools talk to the
database directly; MCP authentication is already enforced by ``_MCPAuthASGI`` before
any tool runs. Business logic lives in ``*_core`` functions that take a session so it
can be tested without an HTTP round trip.

Inbox tools: ``get_reply_thread`` (read the full conversation with a lead) and
``send_reply`` (answer in the original thread via the Unibox send path; needs
``approved_by_safak``; every attempt is audited in ``campaign_start_log`` with
action ``send_reply``).

``recheck_campaign_leads`` re-runs the free address check on a campaign's open leads (dry_run default true;
needs ``approved_by_safak``; audited, never deletes).

``update_campaign_inboxes`` changes a campaign's sending inboxes through the same core as
``PATCH /api/campaigns/{id}`` (``replace_campaign_inboxes``); needs ``approved_by_safak``,
audited with action ``update_campaign_inboxes``.

Safety rules baked in here:
- ``create_campaign`` always creates a paused campaign (draft), whatever is passed.
- ``start_campaign`` / ``resume_campaign`` only act when ``approved_by_safak`` is
  literally ``true``; every attempt (approved or rejected) is written to
  ``campaign_start_log``.
- Every lead import path skips addresses on the blocklist.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Annotated, Any

from mcp.server.fastmcp import Context
from pydantic import Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import database as _adb
from app.blocklist import blocked_emails
from app.deliverability import content_violation
from app.mcp_leads import leads_mcp
from app.models import (
    APIKey,
    Campaign,
    CampaignInbox,
    CampaignLead,
    CampaignStartLog,
    EmailLog,
    GmailMessage,
    Inbox,
    Lead,
    LeadReply,
    Office365Message,
    Sequence,
    SmtpMessage,
    User,
)

log = logging.getLogger("quickly.mcp_campaigns")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SNIPPET_LEN = 300
_background_tasks: set[asyncio.Task] = set()


class ToolError(Exception):
    """Expected, user-facing failure; rendered as ``{"error": ...}``."""


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _chunks(seq: list, n: int = 500):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ---------------------------------------------------------------------------
# Caller identity (for the start log)
# ---------------------------------------------------------------------------

async def _caller_identity(ctx: Context | None, db: AsyncSession) -> dict:
    """Best-effort ``{"api_key_id", "user"}`` for the MCP request; never raises."""
    out: dict = {"api_key_id": None, "user": None}
    if ctx is None:
        return out
    try:
        req = ctx.request_context.request
    except Exception:
        return out
    if not isinstance(req, Request):
        return out
    try:
        from app.auth import decode_token, hash_api_key

        raw_key = (req.headers.get("x-api-key") or "").strip()
        bearer = (req.headers.get("authorization") or "").strip()
        if not raw_key and bearer.lower().startswith("bearer "):
            tok = bearer[7:].strip()
            if tok and "." not in tok:
                raw_key = tok
            elif tok:
                payload = decode_token(tok)
                uid = payload.get("sub")
                if uid:
                    user = await db.get(User, int(uid))
                    out["user"] = getattr(user, "email", None) or f"user:{uid}"
                return out
        if raw_key:
            res = await db.execute(select(APIKey).where(APIKey.key_hash == hash_api_key(raw_key)))
            ak = res.scalar_one_or_none()
            if ak is not None:
                out["api_key_id"] = ak.id
                user = await db.get(User, ak.user_id)
                out["user"] = getattr(user, "email", None) or f"user:{ak.user_id}"
    except Exception:
        log.debug("could not resolve MCP caller identity", exc_info=True)
    return out


def _schedule_global_recalc() -> None:
    """Rebuild the queue after a pause-state or inbox change (same as PATCH /api/campaigns/{id})."""
    from app.routers.schedule import run_recalculate_all_in_new_session

    try:
        task = asyncio.get_running_loop().create_task(run_recalculate_all_in_new_session())
    except RuntimeError:
        return
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


# ---------------------------------------------------------------------------
# Core logic (session-based, testable)
# ---------------------------------------------------------------------------

async def _count_by_campaign(db: AsyncSession, stmt) -> dict[int, int]:
    return {cid: cnt for cid, cnt in (await db.execute(stmt)).all()}


async def list_campaigns_core(db: AsyncSession) -> list[dict]:
    campaigns = (
        await db.execute(select(Campaign).order_by(Campaign.priority, Campaign.id))
    ).scalars().all()
    if not campaigns:
        return []
    ids = [c.id for c in campaigns]
    leads = await _count_by_campaign(
        db,
        select(CampaignLead.campaign_id, func.count(CampaignLead.id))
        .where(CampaignLead.campaign_id.in_(ids))
        .group_by(CampaignLead.campaign_id),
    )
    sent = await _count_by_campaign(
        db,
        select(EmailLog.campaign_id, func.count(EmailLog.id))
        .where(EmailLog.campaign_id.in_(ids))
        .group_by(EmailLog.campaign_id),
    )
    steps = await _count_by_campaign(
        db,
        select(Sequence.campaign_id, func.count(Sequence.id))
        .where(Sequence.campaign_id.in_(ids))
        .group_by(Sequence.campaign_id),
    )
    inbox_rows = (
        await db.execute(
            select(CampaignInbox.campaign_id, CampaignInbox.inbox_id)
            .where(CampaignInbox.campaign_id.in_(ids))
            .order_by(CampaignInbox.position, CampaignInbox.inbox_id)
        )
    ).all()
    inboxes: dict[int, list[int]] = {}
    for cid, iid in inbox_rows:
        inboxes.setdefault(cid, []).append(iid)
    return [
        {
            "id": c.id,
            "name": c.name,
            "status": "paused" if c.paused else "active",
            "paused": bool(c.paused),
            "leads": leads.get(c.id, 0),
            "sent": sent.get(c.id, 0),
            "sequence_steps": steps.get(c.id, 0),
            "inbox_ids": inboxes.get(c.id, []),
            "created_at": c.created_at,
        }
        for c in campaigns
    ]


async def create_campaign_core(
    db: AsyncSession,
    name: str,
    steps: list[dict] | None = None,
    inbox_ids: list[int] | None = None,
) -> dict:
    name = (name or "").strip()
    if not name:
        raise ToolError("name is required")
    inbox_ids = [int(i) for i in (inbox_ids or [])]
    if inbox_ids:
        found = {
            r[0] for r in (await db.execute(select(Inbox.id).where(Inbox.id.in_(inbox_ids)))).all()
        }
        missing = [i for i in inbox_ids if i not in found]
        if missing:
            raise ToolError(f"unknown inbox ids: {missing}")
    parsed_steps: list[tuple[str | None, str, int]] = []
    for idx, raw in enumerate(steps or []):
        if not isinstance(raw, dict):
            raise ToolError(f"step {idx}: expected object with subject, body, delay_days")
        body = str(raw.get("body") or "").strip()
        if not body:
            raise ToolError(f"step {idx}: body is required")
        violation = content_violation(body)
        if violation:
            raise ToolError(f"step {idx}: {violation}")
        subject = raw.get("subject")
        subject = str(subject).strip() if subject is not None else None
        try:
            delay = int(raw.get("delay_days") or 0)
        except (TypeError, ValueError):
            raise ToolError(f"step {idx}: delay_days must be an integer")
        if delay < 0:
            raise ToolError(f"step {idx}: delay_days must be >= 0")
        parsed_steps.append((subject or None, body, delay))

    # Always a draft: paused regardless of anything the caller sent.
    # Tracking is off for deliverability (owner decision); plain-text mail.
    campaign = Campaign(
        name=name, paused=True, track_opens=False, track_clicks=False,
        add_unsubscribe_header=False, add_one_click_unsubscribe=False,
    )
    db.add(campaign)
    await db.flush()
    seen_inboxes: list[int] = []
    for iid in inbox_ids:
        if iid not in seen_inboxes:
            seen_inboxes.append(iid)
    for pos, iid in enumerate(seen_inboxes):
        db.add(CampaignInbox(campaign_id=campaign.id, inbox_id=iid, position=pos))
    for pos, (subject, body, delay) in enumerate(parsed_steps):
        db.add(
            Sequence(
                campaign_id=campaign.id,
                position=pos,
                subject=subject,
                body=body,
                wait_days_after_previous=delay,
            )
        )
    await db.flush()
    return {
        "id": campaign.id,
        "name": campaign.name,
        "status": "paused",
        "paused": True,
        "sequence_steps": len(parsed_steps),
        "inbox_ids": seen_inboxes,
        "note": "Created as paused draft. Use start_campaign with approved_by_safak=true to start sending.",
    }


def _parse_csv_leads(text: str) -> list[dict]:
    text = (text or "").lstrip("﻿")
    if not text.strip():
        return []
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return []
    header = [(h or "").strip() for h in rows[0]]
    lower = [h.lower() for h in header]
    if "email" not in lower:
        # Headerless: first column is the email address.
        return [{"email": r[0]} for r in rows if r and (r[0] or "").strip()]
    out: list[dict] = []
    for r in rows[1:]:
        if not any((c or "").strip() for c in r):
            continue
        item: dict = {"custom_data": {}}
        for h, hl, val in zip(header, lower, r):
            val = (val or "").strip()
            if not h:
                continue
            if hl == "email":
                item["email"] = val
            elif hl == "name":
                item["name"] = val
            elif val:
                item["custom_data"][h] = val
        out.append(item)
    return out


def _coerce_leads_input(leads: Any, csv_text: str | None) -> list[dict]:
    items: list[dict] = []
    if isinstance(leads, str) and leads.strip():
        s = leads.strip()
        if s[:1] in "[{":
            try:
                leads = json.loads(s)
            except json.JSONDecodeError:
                raise ToolError("leads is not valid JSON")
            if isinstance(leads, dict):
                leads = [leads]
        else:
            items.extend(_parse_csv_leads(s))
            leads = None
    if isinstance(leads, list):
        for x in leads:
            if isinstance(x, str):
                items.append({"email": x})
            elif isinstance(x, dict):
                items.append(x)
            else:
                items.append({"email": str(x)})
    elif leads not in (None, ""):
        raise ToolError("leads must be a JSON list or CSV text")
    if csv_text:
        items.extend(_parse_csv_leads(csv_text))
    return items


async def add_leads_core(
    db: AsyncSession,
    campaign_id: int,
    leads: Any = None,
    csv_text: str | None = None,
) -> dict:
    from app.routers.campaigns import CampaignLeadAdd, bulk_add_leads_to_campaign

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise ToolError(f"campaign {campaign_id} not found")
    raw_items = _coerce_leads_input(leads, csv_text)
    if not raw_items:
        raise ToolError("no leads provided (pass leads as JSON list or csv text)")

    invalid: list[str] = []
    duplicates: list[dict] = []
    candidates: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for item in raw_items:
        raw_email = str(item.get("email") or "")
        email = raw_email.strip().lower()
        if not email or len(email) > 255 or not _EMAIL_RE.match(email):
            invalid.append(raw_email)
            continue
        if email in seen:
            duplicates.append({"email": email, "reason": "duplicate_in_input"})
            continue
        seen.add(email)
        candidates.append((email, item))

    blocked_set = await blocked_emails(db, [e for e, _ in candidates])
    blocked = [e for e, _ in candidates if e in blocked_set]
    candidates = [(e, it) for e, it in candidates if e not in blocked_set]

    # Duplicate check against ALL existing leads (any campaign or none).
    existing: set[str] = set()
    for chunk in _chunks([e for e, _ in candidates]):
        res = await db.execute(select(func.lower(Lead.email)).where(func.lower(Lead.email).in_(chunk)))
        existing.update(r[0] for r in res.all())
    for e, _ in candidates:
        if e in existing:
            duplicates.append({"email": e, "reason": "existing_lead"})
    candidates = [(e, it) for e, it in candidates if e not in existing]

    added: list[str] = []
    errors: list[dict] = []
    disposable: list[str] = []
    check_report: dict = {}
    if candidates:
        payload = []
        for e, it in candidates:
            custom = it.get("custom_data")
            custom = dict(custom) if isinstance(custom, dict) else {}
            for k, v in it.items():
                if k not in ("email", "name", "custom_data") and v not in (None, ""):
                    custom.setdefault(str(k), v)
            payload.append(CampaignLeadAdd(email=e, name=str(it.get("name") or ""), custom_data=custom))
        result = await bulk_add_leads_to_campaign(
            campaign_id=campaign_id,
            leads_data=payload,
            skip_duplicates=True,
            verify_emails=False,
            confirm_only=False,
            db=db,
        )
        for r in result.get("results", []):
            st = r.get("status")
            if st == "added":
                added.append(r["email"])
            elif st == "already_enrolled":
                duplicates.append({"email": r["email"], "reason": "already_enrolled"})
            elif st == "blocked":
                blocked.append(r["email"])
            elif st == "invalid_email":
                invalid.append(r["email"])
            elif st == "disposable":
                disposable.append(r["email"])
            else:
                errors.append({"email": r.get("email"), "detail": r.get("detail")})
        check_report = result.get("email_check") or {}
    await db.flush()
    return {
        "campaign_id": campaign_id,
        "campaign_paused": bool(campaign.paused),
        "added": {"count": len(added), "emails": added},
        "duplicates": {"count": len(duplicates), "emails": [d["email"] for d in duplicates], "details": duplicates},
        "blocked": {"count": len(blocked), "emails": blocked},
        "invalid": {"count": len(invalid), "emails": invalid},
        # Free address check (app/email_check.py): disposable skipped, role imported
        # but flagged, no_mx = no MX record (A fallback or dead domain), unknown = DNS failed.
        "disposable": {"count": len(disposable), "emails": disposable},
        "role": check_report.get("role") or {"count": 0, "emails": []},
        "no_mx": check_report.get("no_mx") or {"count": 0, "emails": []},
        "unknown": check_report.get("unknown") or {"count": 0, "emails": []},
        "errors": errors,
    }


async def get_stats_core(db: AsyncSession, campaign_id: int | None = None) -> dict:
    if campaign_id is not None and await db.get(Campaign, campaign_id) is None:
        raise ToolError(f"campaign {campaign_id} not found")

    def _scope(stmt, col):
        return stmt.where(col == campaign_id) if campaign_id is not None else stmt

    async def _scalar(stmt) -> int:
        return int((await db.execute(stmt)).scalar() or 0)

    sent = await _scalar(_scope(select(func.count(EmailLog.id)), EmailLog.campaign_id))
    opened = await _scalar(
        _scope(select(func.count(EmailLog.id)).where(EmailLog.opened == True), EmailLog.campaign_id)  # noqa: E712
    )
    clicked = await _scalar(
        _scope(select(func.count(EmailLog.id)).where(EmailLog.clicked == True), EmailLog.campaign_id)  # noqa: E712
    )
    replies = await _scalar(_scope(select(func.count(LeadReply.id)), LeadReply.campaign_id))
    replies_human = await _scalar(
        _scope(
            select(func.count(LeadReply.id))
            .join(
                CampaignLead,
                (LeadReply.lead_id == CampaignLead.lead_id)
                & (LeadReply.campaign_id == CampaignLead.campaign_id),
            )
            .where(
                (CampaignLead.interest_status.is_(None))
                | (CampaignLead.interest_status.notin_(["out_of_office", "auto_reply"]))
            ),
            LeadReply.campaign_id,
        )
    )
    bounces = await _scalar(
        _scope(
            select(func.count(CampaignLead.id)).where(CampaignLead.enrollment_status == "bounced"),
            CampaignLead.campaign_id,
        )
    )
    leads = await _scalar(_scope(select(func.count(CampaignLead.id)), CampaignLead.campaign_id))

    def _rate(n: int) -> float:
        return round(n / sent, 4) if sent else 0.0

    return {
        "scope": f"campaign:{campaign_id}" if campaign_id is not None else "all",
        "campaign_id": campaign_id,
        "leads": leads,
        "sent": sent,
        "opens": opened,
        "clicks": clicked,
        "replies": replies,
        "replies_excluding_auto": replies_human,
        "bounces": bounces,
        "open_rate": _rate(opened),
        "click_rate": _rate(clicked),
        "reply_rate": _rate(replies),
        "bounce_rate": _rate(bounces),
        "note": "opens/clicks count emails with at least one open/click; only tracked when enabled on the campaign.",
    }


def _parse_since(since: str | None) -> datetime | None:
    if not since or not str(since).strip():
        return None
    s = str(since).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ToolError("since must be an ISO date or datetime, e.g. 2026-11-01 or 2026-11-01T08:00:00Z")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _gmail_header(headers_json: str, name: str) -> str:
    try:
        for h in json.loads(headers_json or "[]"):
            if str(h.get("name", "")).lower() == name:
                return str(h.get("value") or "")
    except Exception:
        pass
    return ""


async def _reply_message(db: AsyncSession, email: str, replied_at: datetime | None) -> dict:
    """Best-effort subject/snippet of the lead's inbound message closest to ``replied_at``."""
    from app.unibox import clean_email_body

    pat = f"%{email}%"
    best: tuple[datetime, str, str] | None = None

    def _consider(when: datetime | None, subject: str, text: str):
        nonlocal best
        when = when or datetime.min
        if replied_at is not None and when > replied_at + timedelta(days=1):
            return
        if best is None or when > best[0]:
            best = (when, subject or "", text or "")

    res = await db.execute(
        select(SmtpMessage.received_at, SmtpMessage.subject, SmtpMessage.body_plain, SmtpMessage.body_html)
        .where(func.lower(SmtpMessage.from_address).like(pat), SmtpMessage.direction == "received")
        .order_by(SmtpMessage.received_at.desc())
        .limit(5)
    )
    for when, subj, body_plain, body_html in res.all():
        _consider(when, subj, clean_email_body(body_plain, body_html))
    res = await db.execute(
        select(
            Office365Message.received_at,
            Office365Message.subject,
            Office365Message.body_plain,
            Office365Message.body_html,
        )
        .where(func.lower(Office365Message.from_address).like(pat))
        .order_by(Office365Message.received_at.desc())
        .limit(5)
    )
    for when, subj, body_plain, body_html in res.all():
        _consider(when, subj, clean_email_body(body_plain, body_html))
    res = await db.execute(
        select(
            GmailMessage.internal_date,
            GmailMessage.headers_json,
            GmailMessage.body_plain,
            GmailMessage.body_html,
            GmailMessage.snippet,
        )
        .where(func.lower(GmailMessage.headers_json).like(pat))
        .order_by(GmailMessage.internal_date.desc())
        .limit(10)
    )
    for internal_date, headers_json, body_plain, body_html, snippet in res.all():
        if email not in _gmail_header(headers_json, "from").lower():
            continue
        when = (
            datetime.fromtimestamp(internal_date / 1000, timezone.utc).replace(tzinfo=None)
            if internal_date
            else None
        )
        _consider(when, _gmail_header(headers_json, "subject"), clean_email_body(body_plain, body_html, snippet or ""))
    if best is None:
        return {"subject": None, "snippet": None}
    text = " ".join((best[2] or "").split())
    return {"subject": best[1] or None, "snippet": text[:_SNIPPET_LEN] or None}


async def list_replies_core(
    db: AsyncSession,
    campaign_id: int | None = None,
    since: str | None = None,
    limit: int = 20,
    unanswered_only: bool = False,
) -> dict:
    limit = max(1, min(int(limit or 20), 200))
    since_dt = _parse_since(since)
    stmt = (
        select(LeadReply, Lead, Campaign, CampaignLead)
        .join(Lead, Lead.id == LeadReply.lead_id)
        .join(Campaign, Campaign.id == LeadReply.campaign_id)
        .outerjoin(
            CampaignLead,
            (CampaignLead.lead_id == LeadReply.lead_id)
            & (CampaignLead.campaign_id == LeadReply.campaign_id),
        )
    )
    if campaign_id is not None:
        stmt = stmt.where(LeadReply.campaign_id == campaign_id)
    if since_dt is not None:
        stmt = stmt.where(LeadReply.replied_at >= since_dt)
    stmt = stmt.order_by(LeadReply.replied_at.desc(), LeadReply.id.desc())
    if not unanswered_only:
        stmt = stmt.limit(limit)
    items = []
    for reply, lead, campaign, cl in (await db.execute(stmt)).all():
        if unanswered_only:
            if len(items) >= limit:
                break
            if not await _is_unanswered(db, lead, reply):
                continue
        msg = await _reply_message(db, (lead.email or "").lower(), reply.replied_at)
        items.append(
            {
                "reply_id": reply.id,
                "replied_at": reply.replied_at,
                "lead": {"id": lead.id, "email": lead.email, "name": lead.name or ""},
                "campaign": {"id": campaign.id, "name": campaign.name},
                "subject": msg["subject"],
                "snippet": msg["snippet"],
                "classification": getattr(cl, "interest_status", None) if cl is not None else None,
                "enrollment_status": getattr(cl, "enrollment_status", None) if cl is not None else None,
            }
        )
    return {"count": len(items), "replies": items}



# ---------------------------------------------------------------------------
# Inbox tools: get_reply_thread / send_reply / unanswered filter
# ---------------------------------------------------------------------------

# Mailboxes that send_reply must never send from (hard refusal, case-insensitive).
_SEND_BLOCKED_INBOXES = frozenset({"safaktepecik@stautomatisierung.onmicrosoft.com"})
_BODY_CAP = 50_000
_RE_PREFIX = re.compile(r"^\s*(re|aw|antw|sv|vs|fwd?|wg)\s*:", re.IGNORECASE)


def _addr(value: str | None) -> str:
    return (parseaddr(value or "")[1] or (value or "")).strip().lower()


def _naive_utc(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _json_addrs(raw: str | None) -> str:
    try:
        data = json.loads(raw or "[]")
        if isinstance(data, list):
            return ", ".join(str(x) for x in data)
    except Exception:
        pass
    return raw or ""


def _cap(text: str | None) -> tuple[str, bool]:
    text = text or ""
    return (text[:_BODY_CAP], True) if len(text) > _BODY_CAP else (text, False)


async def _lead_thread_messages(db: AsyncSession, lead: Lead) -> dict:
    """Merge everything known about the conversation(s) with ``lead``, oldest first.

    Sources: our campaign mails (``email_log``), plus the provider mirrors (Gmail / Office 365
    / SMTP) for every thread that holds a campaign mail or a message from the lead. Read-only.
    Returns ``{"messages": [...], "threads": {(inbox_id, thread_id): {...}}}``; each message has a
    private ``_dt`` (naive UTC datetime) used for sorting/comparison.
    """
    from app.unibox import clean_email_body

    email = (lead.email or "").strip().lower()
    logs = (
        await db.execute(select(EmailLog).where(EmailLog.lead_id == lead.id).order_by(EmailLog.sent_at, EmailLog.id))
    ).scalars().all()
    campaign_names = {
        c.id: c.name
        for c in (await db.execute(select(Campaign).where(Campaign.id.in_({l.campaign_id for l in logs} or {0})))).scalars()
    }
    log_by_rfc = {l.message_id: l for l in logs if l.message_id}
    thread_campaign: dict[tuple[int, str], int] = {}
    keys: set[tuple[int, str]] = set()
    for l in logs:
        if l.inbox_id and l.thread_id:
            keys.add((l.inbox_id, l.thread_id))
            thread_campaign.setdefault((l.inbox_id, l.thread_id), l.campaign_id)

    pat = f"%{email}%"
    for iid, tid in (
        await db.execute(
            select(Office365Message.inbox_id, Office365Message.conversation_id).where(
                func.lower(Office365Message.from_address).like(pat)
            )
        )
    ).all():
        keys.add((iid, tid))
    for iid, tid in (
        await db.execute(
            select(SmtpMessage.inbox_id, SmtpMessage.thread_key).where(
                func.lower(SmtpMessage.from_address).like(pat), SmtpMessage.direction == "received"
            )
        )
    ).all():
        keys.add((iid, tid))
    for iid, tid, hj in (
        await db.execute(
            select(GmailMessage.inbox_id, GmailMessage.thread_id, GmailMessage.headers_json).where(
                func.lower(GmailMessage.headers_json).like(pat)
            )
        )
    ).all():
        if email in _addr(_gmail_header(hj, "from")):
            keys.add((iid, tid))

    inbox_ids = {k[0] for k in keys} | {l.inbox_id for l in logs if l.inbox_id}
    inboxes = {
        i.id: i for i in (await db.execute(select(Inbox).where(Inbox.id.in_(inbox_ids or {0})))).scalars()
    }

    out: list[dict] = []

    def _add(*, inbox_id, thread_id, provider, pmid, dt, frm, to, subject, body, complete, rfc, irt, refs):
        inbox = inboxes.get(inbox_id)
        inbox_email = (inbox.email or "").lower() if inbox else ""
        sender = _addr(frm)
        lg = log_by_rfc.get(rfc) if rfc else None
        if sender == email:
            direction, kind = "inbound", "lead_reply"
        elif sender and sender == inbox_email:
            direction, kind = "outbound", ("campaign" if lg else "manual_reply")
        else:
            direction, kind = "other", "other"
        cid = lg.campaign_id if lg else thread_campaign.get((inbox_id, thread_id))
        body_text, truncated = _cap(body)
        out.append(
            {
                "_dt": _naive_utc(dt),
                "direction": direction,
                "kind": kind,
                "date": _naive_utc(dt),
                "from": frm or "",
                "to": to or "",
                "subject": subject or "",
                "body": body_text,
                "body_truncated": truncated,
                "body_complete": bool(complete),
                "message_id": rfc or None,
                "in_reply_to": irt or None,
                "references": refs or None,
                "provider": provider,
                "provider_message_id": pmid,
                "thread_id": thread_id,
                "inbox_id": inbox_id,
                "inbox_email": inbox.email if inbox else None,
                "campaign": {"id": cid, "name": campaign_names.get(cid)} if cid else None,
            }
        )

    for inbox_id, thread_id in sorted(keys):
        inbox = inboxes.get(inbox_id)
        provider = (inbox.provider if inbox else None) or "gmail"
        if provider == "office365":
            rows = (
                await db.execute(
                    select(Office365Message).where(
                        Office365Message.inbox_id == inbox_id, Office365Message.conversation_id == thread_id
                    )
                )
            ).scalars().all()
            for m in rows:
                plain = clean_email_body(m.body_plain, m.body_html)
                _add(inbox_id=inbox_id, thread_id=thread_id, provider=provider, pmid=m.message_id,
                     dt=m.received_at, frm=m.from_address, to=_json_addrs(m.to_addresses), subject=m.subject,
                     body=plain, complete=bool(plain), rfc=m.internet_message_id, irt=None, refs=None)
        elif provider == "smtp":
            rows = (
                await db.execute(
                    select(SmtpMessage).where(SmtpMessage.inbox_id == inbox_id, SmtpMessage.thread_key == thread_id)
                )
            ).scalars().all()
            for m in rows:
                plain = clean_email_body(m.body_plain, m.body_html)
                _add(inbox_id=inbox_id, thread_id=thread_id, provider=provider, pmid=m.message_id,
                     dt=m.received_at, frm=m.from_address, to=_json_addrs(m.to_addresses), subject=m.subject,
                     body=plain, complete=bool(plain), rfc=m.rfc_message_id, irt=m.in_reply_to, refs=None)
        else:
            rows = (
                await db.execute(
                    select(GmailMessage).where(GmailMessage.inbox_id == inbox_id, GmailMessage.thread_id == thread_id)
                )
            ).scalars().all()
            for m in rows:
                hj = m.headers_json or "[]"
                has_plain = bool((m.body_plain or "").strip())
                has_html = bool((m.body_html or "").strip())
                if has_plain or has_html:
                    body = clean_email_body(m.body_plain, m.body_html)
                    fetched = bool(body)
                else:
                    body = clean_email_body(None, None, m.snippet or "")
                    fetched = False
                _add(inbox_id=inbox_id, thread_id=thread_id, provider="gmail", pmid=m.message_id,
                     dt=datetime.fromtimestamp(m.internal_date / 1000, timezone.utc) if m.internal_date else None,
                     frm=_gmail_header(hj, "from"), to=_gmail_header(hj, "to"), subject=_gmail_header(hj, "subject"),
                     body=body, complete=fetched,
                     rfc=_gmail_header(hj, "message-id"), irt=_gmail_header(hj, "in-reply-to"),
                     refs=_gmail_header(hj, "references"))

    # Dedupe by RFC Message-ID (O365 keeps a local-<hash> surrogate next to the synced copy).
    by_rfc: dict[str, dict] = {}
    deduped: list[dict] = []
    for m in out:
        rfc = m["message_id"]
        if rfc and rfc in by_rfc:
            prev = by_rfc[rfc]
            if str(prev["provider_message_id"]).startswith("local-") and not str(m["provider_message_id"]).startswith("local-"):
                deduped[deduped.index(prev)] = m
                by_rfc[rfc] = m
            continue
        if rfc:
            by_rfc[rfc] = m
        deduped.append(m)
    out = deduped

    # Campaign mails not (yet) mirrored in the provider tables.
    for l in logs:
        if l.message_id and l.message_id in by_rfc:
            continue
        inbox = inboxes.get(l.inbox_id)
        cleaned_log_body = clean_email_body(l.body) if l.body else ""
        body_text, truncated = _cap(cleaned_log_body)
        out.append(
            {
                "_dt": _naive_utc(l.sent_at), "direction": "outbound", "kind": "campaign",
                "date": _naive_utc(l.sent_at), "from": inbox.email if inbox else "", "to": lead.email,
                "subject": l.subject or "", "body": body_text, "body_truncated": truncated,
                "body_complete": l.body is not None, "message_id": l.message_id or None,
                "in_reply_to": None, "references": None, "provider": inbox.provider if inbox else None,
                "provider_message_id": None, "thread_id": l.thread_id, "inbox_id": l.inbox_id,
                "inbox_email": inbox.email if inbox else None,
                "campaign": {"id": l.campaign_id, "name": campaign_names.get(l.campaign_id)},
            }
        )

    out.sort(key=lambda m: (m["_dt"] or datetime.min, m["direction"] != "outbound"))
    threads = {
        k: {
            "inbox_id": k[0],
            "inbox_email": inboxes[k[0]].email if k[0] in inboxes else None,
            "provider": (inboxes[k[0]].provider if k[0] in inboxes else None) or "gmail",
            "thread_id": k[1],
            "campaign_id": thread_campaign.get(k),
        }
        for k in sorted(keys)
    }
    return {"messages": out, "threads": threads}


def _public_message(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "_dt"}


async def _is_unanswered(db: AsyncSession, lead: Lead, reply: LeadReply) -> bool:
    """True if no manual (non-campaign) outbound message follows the lead's latest reply."""
    msgs = (await _lead_thread_messages(db, lead))["messages"]
    inbound = [m["_dt"] for m in msgs if m["direction"] == "inbound" and m["_dt"]]
    ref = max(inbound) if inbound else _naive_utc(reply.replied_at)
    if ref is None:
        return True
    return not any(m["kind"] == "manual_reply" and m["_dt"] and m["_dt"] > ref for m in msgs)


async def get_reply_thread_core(
    db: AsyncSession, reply_id: int | None = None, lead_id: int | None = None
) -> dict:
    if reply_id is None and lead_id is None:
        raise ToolError("provide reply_id or lead_id")
    replies: list[LeadReply] = []
    if reply_id is not None:
        reply = await db.get(LeadReply, int(reply_id))
        if reply is None:
            raise ToolError(f"reply {reply_id} not found")
        if lead_id is not None and int(lead_id) != reply.lead_id:
            raise ToolError("reply_id does not belong to lead_id")
        replies = [reply]
        lead_id = reply.lead_id
    else:
        replies = list(
            (
                await db.execute(
                    select(LeadReply).where(LeadReply.lead_id == int(lead_id)).order_by(LeadReply.replied_at, LeadReply.id)
                )
            ).scalars()
        )
    lead = await db.get(Lead, int(lead_id))
    if lead is None:
        raise ToolError(f"lead {lead_id} not found")
    data = await _lead_thread_messages(db, lead)
    msgs = data["messages"]
    if reply_id is not None:
        cid = replies[0].campaign_id
        msgs = [m for m in msgs if m["campaign"] is None or m["campaign"]["id"] == cid]
    camp_names = {
        c.id: c.name
        for c in (await db.execute(select(Campaign).where(Campaign.id.in_({r.campaign_id for r in replies} or {0})))).scalars()
    }
    return {
        "lead": {"id": lead.id, "email": lead.email, "name": lead.name or ""},
        "replies": [
            {"reply_id": r.id, "replied_at": r.replied_at,
             "campaign": {"id": r.campaign_id, "name": camp_names.get(r.campaign_id)}}
            for r in replies
        ],
        "threads": list(data["threads"].values()),
        "message_count": len(msgs),
        "messages": [_public_message(m) for m in msgs],
    }


def _reply_subject(original: str | None) -> str:
    original = (original or "").strip()
    if not original:
        return "Re:"
    return original if _RE_PREFIX.match(original) else f"Re: {original}"


def _audit_send(db: AsyncSession, *, reply_id, campaign_id, approved, caller: dict, result: str) -> None:
    """Persist one audit row (``campaign_start_log``, action ``send_reply``) and log it."""
    result = result[:2000]
    log.info("MCP send_reply reply_id=%s approved=%s caller=%s: %s", reply_id, approved, caller.get("user"), result)
    db.add(
        CampaignStartLog(
            campaign_id=campaign_id if isinstance(campaign_id, int) else None,
            action="send_reply",
            approved_by_safak=approved if isinstance(approved, bool) else None,
            api_key_id=caller.get("api_key_id"),
            user=caller.get("user"),
            result=result,
        )
    )


def _body_preview(body: Any, n: int = 80) -> str:
    text = " ".join(str(body or "").split())
    return f"{text[:n]}{'…' if len(text) > n else ''} ({len(str(body or ''))} chars)"


async def send_reply_core(
    db: AsyncSession,
    reply_id: Any,
    body: Any,
    approved_by_safak: Any,
    subject: str | None = None,
    dry_run: bool = False,
    caller: dict | None = None,
) -> dict:
    """Answer a lead reply in the original thread from the same inbox (Unibox send path).

    Always writes one audit row. Returns ``{"ok": bool, ...}`` (never raises ToolError).
    """
    from fastapi import HTTPException

    from app.routers.unibox import UniboxSendRequest, perform_unibox_send

    caller = caller or {}
    approved = approved_by_safak is True
    camp_id: int | None = None
    prefix = f"{'dry_run ' if dry_run else ''}"

    def _fail(msg: str) -> dict:
        _audit_send(db, reply_id=reply_id, campaign_id=camp_id, approved=approved_by_safak, caller=caller,
                    result=f"{prefix}rejected: {msg} | body={_body_preview(body)}")
        return {"ok": False, "dry_run": bool(dry_run), "reply_id": reply_id, "error": msg}

    if not approved:
        return _fail(f"approved_by_safak must be true (got {json.dumps(approved_by_safak, default=str)})")
    if not isinstance(reply_id, int) or isinstance(reply_id, bool):
        return _fail("reply_id must be an integer")
    if not isinstance(body, str) or not body.strip():
        return _fail("body must be a non-empty string")
    reply = await db.get(LeadReply, reply_id)
    if reply is None:
        return _fail("reply not found")
    camp_id = reply.campaign_id
    lead = await db.get(Lead, reply.lead_id)
    campaign = await db.get(Campaign, reply.campaign_id)
    if lead is None or not (lead.email or "").strip():
        return _fail("lead not found or has no email")

    data = await _lead_thread_messages(db, lead)
    msgs = data["messages"]
    # Target: newest message from the lead (prefer this reply's campaign), else newest campaign mail.
    inbound = [m for m in msgs if m["direction"] == "inbound"]
    pref = [m for m in inbound if m["campaign"] is None or m["campaign"]["id"] == reply.campaign_id]
    target = (pref or inbound or [None])[-1]
    if target is None:
        sent = [m for m in msgs if m["kind"] == "campaign" and m["thread_id"] and m["inbox_id"]
                and m["campaign"] and m["campaign"]["id"] == reply.campaign_id]
        target = (sent or [None])[-1]
    if target is None or not target["inbox_id"] or not target["thread_id"]:
        return _fail("no thread/inbox found for this reply (nothing synced yet?)")

    inbox = await db.get(Inbox, target["inbox_id"])
    if inbox is None:
        return _fail("sending inbox not found")
    if (inbox.email or "").strip().lower() in _SEND_BLOCKED_INBOXES:
        return _fail(f"sending from inbox {inbox.email} is blocked")

    final_subject = (subject or "").strip() or _reply_subject(target["subject"])
    thread_msgs = [m for m in msgs if m["inbox_id"] == inbox.id and m["thread_id"] == target["thread_id"]]
    latest_rfc = next((m for m in reversed(thread_msgs) if m["message_id"]), None)
    graph_target = next(
        (m for m in reversed(thread_msgs)
         if m["provider_message_id"] and not str(m["provider_message_id"]).startswith("local-")),
        None,
    )
    plan = {
        "from_inbox": {"id": inbox.id, "email": inbox.email, "provider": inbox.provider or "gmail"},
        "to": lead.email,
        "subject": final_subject,
        "thread_id": target["thread_id"],
        "in_reply_to": latest_rfc["message_id"] if latest_rfc else None,
        "references": latest_rfc["message_id"] if latest_rfc and inbox.provider != "office365" else None,
        "graph_reply_to_message_id": graph_target["provider_message_id"] if graph_target and inbox.provider == "office365" else None,
        "campaign": {"id": reply.campaign_id, "name": campaign.name if campaign else None},
        "body_preview": _body_preview(body, 200),
    }
    if dry_run:
        _audit_send(db, reply_id=reply_id, campaign_id=camp_id, approved=True, caller=caller,
                    result=f"dry_run ok: inbox={inbox.email} to={lead.email} subject={final_subject!r} | body={_body_preview(body)}")
        return {"ok": True, "dry_run": True, "sent": False, "reply_id": reply_id, "plan": plan}

    try:
        req = UniboxSendRequest(
            inbox_id=inbox.id, to_email=lead.email, subject=final_subject, body=body,
            thread_id=target["thread_id"], is_html=False,
        )
    except ValidationError as exc:
        return _fail(f"invalid request: {exc.errors()[0].get('msg', 'validation error')}")
    try:
        sent = await perform_unibox_send(req, db)
    except HTTPException as exc:
        return _fail(f"send failed ({exc.status_code}): {str(exc.detail)[:300]}")
    except Exception:
        log.exception("MCP send_reply failed")
        return _fail("send failed (internal error)")

    # Stop automatic follow-ups. stop_on_reply (default true) already skips this lead because the
    # LeadReply row exists (app/jobs.py send_slot_job, app/campaign_lead_status.py); if the campaign
    # disabled it, pause the enrollment with the existing sending_paused flag the queue honours.
    stopped_by = "stop_on_reply"
    if campaign is not None and not campaign.stop_on_reply:
        cl = (
            await db.execute(
                select(CampaignLead).where(
                    CampaignLead.lead_id == lead.id, CampaignLead.campaign_id == reply.campaign_id
                )
            )
        ).scalar_one_or_none()
        if cl is not None:
            cl.sending_paused = True
        stopped_by = "sending_paused"
    _audit_send(db, reply_id=reply_id, campaign_id=camp_id, approved=True, caller=caller,
                result=f"sent: inbox={inbox.email} to={lead.email} subject={final_subject!r} thread={sent.get('thread_id')} | body={_body_preview(body)}")
    await db.flush()
    return {"ok": True, "dry_run": False, "sent": True, "reply_id": reply_id, "plan": plan,
            "message_id": sent.get("message_id"), "rfc_message_id": sent.get("rfc_message_id"),
            "thread_id": sent.get("thread_id"), "followups_stopped_by": stopped_by}


# ---------------------------------------------------------------------------
# update_campaign_inboxes
# ---------------------------------------------------------------------------

# Never assign these mailboxes to a campaign (same admin mailbox send_reply refuses).
_ASSIGN_BLOCKED_INBOXES = _SEND_BLOCKED_INBOXES
_INBOX_MODES = ("replace", "add")


def _inbox_list(inboxes: list[Inbox]) -> list[dict]:
    return [{"id": i.id, "email": i.email} for i in inboxes]


def _audit_inboxes(db: AsyncSession, *, campaign_id, approved, caller: dict, result: str) -> None:
    """Persist one audit row (``campaign_start_log``, action ``update_campaign_inboxes``) and log it."""
    result = result[:2000]
    log.info("MCP update_campaign_inboxes campaign_id=%s approved=%s caller=%s: %s",
             campaign_id, approved, caller.get("user"), result)
    db.add(
        CampaignStartLog(
            campaign_id=campaign_id if isinstance(campaign_id, int) and not isinstance(campaign_id, bool) else None,
            action="update_campaign_inboxes",
            approved_by_safak=approved if isinstance(approved, bool) else None,
            api_key_id=caller.get("api_key_id"),
            user=caller.get("user"),
            result=result,
        )
    )


async def update_campaign_inboxes_core(
    db: AsyncSession,
    campaign_id: Any,
    inbox_ids: Any,
    approved_by_safak: Any,
    dry_run: bool = False,
    mode: Any = "replace",
    caller: dict | None = None,
) -> dict:
    """Change a campaign's sending inboxes (same write path as PATCH /api/campaigns/{id}).

    ``mode="replace"``: ``inbox_ids`` is the complete new list (order = position).
    ``mode="add"``: keep the current inboxes and append the given ones not yet assigned.
    Always writes one audit row. Returns ``{"ok": bool, ...}`` (never raises ToolError);
    ``recalculation_needed`` tells the caller to schedule the global queue recalculation
    after committing.
    """
    from app.routers.campaigns import replace_campaign_inboxes

    caller = caller or {}
    prefix = "dry_run " if dry_run else ""
    state: dict = {"old": None, "new": None}

    def _lists() -> str:
        return f"old={state['old']} new={state['new']} requested={json.dumps(inbox_ids, default=str)[:300]}"

    def _fail(msg: str) -> dict:
        _audit_inboxes(db, campaign_id=campaign_id, approved=approved_by_safak, caller=caller,
                       result=f"{prefix}rejected: {msg} | {_lists()}")
        return {"ok": False, "dry_run": bool(dry_run), "campaign_id": campaign_id, "error": msg}

    if approved_by_safak is not True:
        return _fail(f"approved_by_safak must be true (got {json.dumps(approved_by_safak, default=str)})")
    if not isinstance(campaign_id, int) or isinstance(campaign_id, bool):
        return _fail("campaign_id must be an integer")
    mode = mode or "replace"
    if mode not in _INBOX_MODES:
        return _fail(f"mode must be one of {list(_INBOX_MODES)}")
    if not isinstance(inbox_ids, list) or not inbox_ids:
        return _fail("inbox_ids must be a non-empty list of integers")
    if any(not isinstance(i, int) or isinstance(i, bool) for i in inbox_ids):
        return _fail("inbox_ids must contain only integers")
    dupes = sorted({i for i in inbox_ids if inbox_ids.count(i) > 1})
    if dupes:
        return _fail(f"duplicate inbox ids: {dupes}")

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        return _fail("campaign not found")
    current = list(
        (
            await db.execute(
                select(Inbox)
                .join(CampaignInbox, CampaignInbox.inbox_id == Inbox.id)
                .where(CampaignInbox.campaign_id == campaign_id)
                .order_by(CampaignInbox.position, CampaignInbox.inbox_id)
            )
        ).scalars()
    )
    old_ids = [i.id for i in current]
    state["old"] = old_ids

    requested = {i.id: i for i in (await db.execute(select(Inbox).where(Inbox.id.in_(inbox_ids)))).scalars()}
    missing = [i for i in inbox_ids if i not in requested]
    if missing:
        return _fail(f"unknown inbox ids: {missing}")
    blocked = [requested[i].email for i in inbox_ids
               if (requested[i].email or "").strip().lower() in _ASSIGN_BLOCKED_INBOXES]
    if blocked:
        return _fail(f"inbox {', '.join(blocked)} must never be assigned to a campaign")
    # "Active" = what queue_logic._fetch_campaign_scheduling_data and send_slot_job use:
    # Inbox.paused is False. Manual pause, deliverability auto-pause and auth failures
    # (expired OAuth / SMTP login, see app/jobs.py) all set paused=True.
    inactive = [
        {"id": i, "email": requested[i].email,
         "reason": f"auto-paused: {requested[i].auto_pause_reason}" if requested[i].auto_paused_at
         else "paused (manually or after auth/token failure)"}
        for i in inbox_ids if requested[i].paused
    ]
    if inactive:
        return _fail(f"inactive (paused) inboxes: {json.dumps(inactive, default=str)}")

    if mode == "add":
        new_ids = old_ids + [i for i in inbox_ids if i not in old_ids]
    else:
        new_ids = list(inbox_ids)
    state["new"] = new_ids
    by_id = {i.id: i for i in current} | requested
    added = [i for i in new_ids if i not in old_ids]
    removed = [i for i in old_ids if i not in new_ids]
    changed = new_ids != old_ids  # order counts: position drives slot assignment
    has_leads = (
        await db.execute(select(CampaignLead.id).where(CampaignLead.campaign_id == campaign_id).limit(1))
    ).first() is not None
    out: dict = {
        "ok": True,
        "dry_run": bool(dry_run),
        "mode": mode,
        "campaign": {"id": campaign.id, "name": campaign.name,
                     "status": "paused" if campaign.paused else "active", "paused": bool(campaign.paused)},
        "current_inboxes": _inbox_list(current),
        "new_inboxes": _inbox_list([by_id[i] for i in new_ids]),
        "added": _inbox_list([by_id[i] for i in added]),
        "removed": _inbox_list([by_id[i] for i in removed]),
        "changed": changed,
    }
    summary = f"old={old_ids} new={new_ids} added={added} removed={removed} mode={mode}"
    if not changed:
        _audit_inboxes(db, campaign_id=campaign_id, approved=True, caller=caller,
                       result=f"{prefix}unchanged: {summary}")
        out["recalculation_needed"] = False
        if dry_run:
            out["would_recalculate"] = False
        await db.flush()
        return out
    if dry_run:
        _audit_inboxes(db, campaign_id=campaign_id, approved=True, caller=caller,
                       result=f"dry_run ok: would update {summary} recalc={has_leads}")
        out.update({"would_recalculate": has_leads, "recalculation_needed": False})
        await db.flush()
        return out

    needs_recalc = await replace_campaign_inboxes(db, campaign_id, new_ids)
    _audit_inboxes(db, campaign_id=campaign_id, approved=True, caller=caller,
                   result=f"updated: {summary} recalc={needs_recalc}")
    await db.flush()
    out["recalculation_needed"] = needs_recalc
    return out


async def pause_campaign_core(db: AsyncSession, campaign_id: int) -> dict:
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise ToolError(f"campaign {campaign_id} not found")
    changed = not campaign.paused
    campaign.paused = True
    await db.flush()
    return {"id": campaign.id, "name": campaign.name, "status": "paused", "paused": True, "changed": changed}


async def _start_preconditions(db: AsyncSession, campaign: Campaign) -> str | None:
    n_seq = (
        await db.execute(select(func.count(Sequence.id)).where(Sequence.campaign_id == campaign.id))
    ).scalar() or 0
    if not n_seq:
        return "campaign has no sequence steps"
    n_inbox = (
        await db.execute(
            select(func.count(CampaignInbox.id)).where(CampaignInbox.campaign_id == campaign.id)
        )
    ).scalar() or 0
    if not n_inbox:
        return "campaign has no inboxes assigned"
    return None


async def start_or_resume_core(
    db: AsyncSession,
    campaign_id: int,
    action: str,
    approved_by_safak: Any,
    caller: dict | None = None,
) -> dict:
    """Unpause a campaign (Quickly's only start mechanism) if explicitly approved.

    Always writes one ``campaign_start_log`` row. Returns ``{"ok": bool, ...}``;
    ``changed`` tells the caller whether a queue recalculation is needed.
    """
    assert action in ("start", "resume")
    caller = caller or {}
    approved = approved_by_safak is True
    campaign = await db.get(Campaign, campaign_id) if isinstance(campaign_id, int) else None

    ok = False
    changed = False
    if not approved:
        result = f"rejected: approved_by_safak must be true (got {json.dumps(approved_by_safak, default=str)})"
    elif campaign is None:
        result = "rejected: campaign not found"
    else:
        problem = await _start_preconditions(db, campaign)
        if problem:
            result = f"rejected: {problem}"
        elif not campaign.paused:
            ok = True
            result = "unchanged: campaign already active"
        else:
            campaign.paused = False
            ok = True
            changed = True
            result = "started" if action == "start" else "resumed"

    db.add(
        CampaignStartLog(
            campaign_id=campaign_id if isinstance(campaign_id, int) else None,
            action=action,
            approved_by_safak=approved_by_safak if isinstance(approved_by_safak, bool) else None,
            api_key_id=caller.get("api_key_id"),
            user=caller.get("user"),
            result=result,
        )
    )
    await db.flush()
    out: dict = {"ok": ok, "action": action, "campaign_id": campaign_id, "result": result, "changed": changed}
    if campaign is not None:
        out.update({"name": campaign.name, "status": "paused" if campaign.paused else "active", "paused": bool(campaign.paused)})
    if not ok:
        out["error"] = result
    return out


# ---------------------------------------------------------------------------
# MCP tool wrappers
# ---------------------------------------------------------------------------

async def _exec(fn, *args, **kwargs) -> dict:
    """Run ``fn(db, ...)`` in its own session and commit; errors become ``{"error": ...}``."""
    async with _adb.AsyncSessionLocal() as db:
        try:
            data = await fn(db, *args, **kwargs)
            await db.commit()
            return data
        except ToolError as exc:
            await db.rollback()
            return {"error": str(exc)}
        except Exception:
            await db.rollback()
            log.exception("MCP tool %s failed", getattr(fn, "__name__", fn))
            return {"error": "internal error"}


async def _run(fn, *args, **kwargs) -> str:
    return _dump(await _exec(fn, *args, **kwargs))


@leads_mcp.tool()
async def list_campaigns(ctx: Context) -> str:
    """List all campaigns with id, name, status (active/paused), lead count, emails sent, steps and inbox ids."""
    return await _run(list_campaigns_core)


@leads_mcp.tool()
async def create_campaign(
    ctx: Context,
    name: str,
    steps: list[dict[str, Any]] | None = None,
    inbox_ids: list[int] | None = None,
    paused: Any = None,
) -> str:
    """Create a campaign as a PAUSED draft. steps: [{subject, body, delay_days}] in send order
    (empty subject = reply in same thread). inbox_ids: sending mailboxes. The `paused` argument is
    ignored — campaigns are always created paused; use start_campaign with approval to send."""
    return await _run(create_campaign_core, name, steps, inbox_ids)


@leads_mcp.tool()
async def add_leads(
    ctx: Context,
    campaign_id: int,
    leads: list[dict[str, Any] | str] | str | None = None,
    csv: str | None = None,
) -> str:
    """Add leads to a campaign. leads: JSON list of {email, name?, custom_data?} (extra keys go to
    custom_data) or plain emails; or csv: CSV text with an `email` header column (name + custom columns).
    Skips duplicates against ALL existing leads, blocklisted addresses, invalid emails (syntax or
    domain without MX/A record) and disposable domains; role addresses (info@, kontakt@ ...) are
    added but flagged. Returns added/duplicates/blocked/invalid/disposable/role/no_mx/unknown
    with counts and addresses."""
    return await _run(add_leads_core, campaign_id, leads, csv)


@leads_mcp.tool()
async def get_stats(ctx: Context, campaign_id: int | None = None) -> str:
    """Sent, opens, clicks, replies and bounces for one campaign (campaign_id) or all campaigns."""
    return await _run(get_stats_core, campaign_id)


@leads_mcp.tool()
async def list_replies(
    ctx: Context,
    campaign_id: int | None = None,
    since: str | None = None,
    limit: int = 20,
    unanswered_only: bool = False,
) -> str:
    """Latest replies (newest first) with lead, campaign, date, subject, snippet and AI classification.
    Each item's `reply_id` is the id used by get_reply_thread / send_reply.
    Filters: campaign_id, since (ISO date/datetime, UTC). limit max 200.
    unanswered_only=true: only replies where no manual (Unibox/send_reply) answer was sent after the
    lead's latest message."""
    return await _run(list_replies_core, campaign_id, since, limit, unanswered_only)


@leads_mcp.tool()
async def get_reply_thread(ctx: Context, reply_id: int | None = None, lead_id: int | None = None) -> str:
    """Full conversation with a lead, oldest first: our campaign mails, the lead's replies and manual
    (Unibox/send_reply) answers. Per message: direction (inbound/outbound), kind (lead_reply/campaign/
    manual_reply), date, from, to, subject, body (text; body_complete=false means only the Gmail
    snippet is synced), message_id / in_reply_to / references (RFC), provider_message_id (Graph/Gmail id),
    thread_id, inbox_id + inbox_email, campaign.
    reply_id = the `reply_id` field returned by list_replies (the lead_reply row id); with reply_id the
    history is limited to that reply's campaign. Alternatively pass lead_id for the lead's whole history."""
    return await _run(get_reply_thread_core, reply_id, lead_id)


@leads_mcp.tool()
async def pause_campaign(ctx: Context, campaign_id: int) -> str:
    """Pause a campaign (stops sending, frees its queue slots). No approval needed."""
    data = await _exec(pause_campaign_core, campaign_id)
    if isinstance(data, dict) and data.get("changed"):
        _schedule_global_recalc()
    return _dump(data)


_APPROVAL_FIELD = Field(
    description="Must be exactly true (explicit approval by Safak). Anything else is rejected and logged.",
    json_schema_extra={"type": "boolean"},
)


async def _start_tool(ctx: Context, campaign_id: int, action: str, approved_by_safak: Any) -> str:
    async with _adb.AsyncSessionLocal() as db:
        try:
            caller = await _caller_identity(ctx, db)
            data = await start_or_resume_core(db, campaign_id, action, approved_by_safak, caller)
            await db.commit()
        except Exception:
            await db.rollback()
            log.exception("MCP %s_campaign failed", action)
            return _dump({"error": "internal error"})
    if data.get("changed"):
        _schedule_global_recalc()
    return _dump(data)


@leads_mcp.tool()
async def start_campaign(
    ctx: Context,
    campaign_id: int,
    approved_by_safak: Annotated[Any, _APPROVAL_FIELD],
) -> str:
    """Start sending a draft/paused campaign (sets paused=false and rebuilds the queue). Requires
    approved_by_safak=true; requires at least one sequence step and one inbox. Every attempt is logged."""
    return await _start_tool(ctx, campaign_id, "start", approved_by_safak)


@leads_mcp.tool()
async def resume_campaign(
    ctx: Context,
    campaign_id: int,
    approved_by_safak: Annotated[Any, _APPROVAL_FIELD],
) -> str:
    """Resume a paused campaign (paused=false, queue rebuilt). Requires approved_by_safak=true.
    Every attempt is logged."""
    return await _start_tool(ctx, campaign_id, "resume", approved_by_safak)


@leads_mcp.tool()
async def send_reply(
    ctx: Context,
    reply_id: int,
    body: str,
    approved_by_safak: Annotated[Any, _APPROVAL_FIELD],
    subject: str | None = None,
    dry_run: bool = False,
) -> str:
    """Answer a lead's reply in the ORIGINAL thread from the same inbox (same path as the Unibox send).
    reply_id = `reply_id` from list_replies. Requires approved_by_safak=true (anything else is rejected,
    nothing is sent). subject defaults to "Re: <original subject>". body is plain text.
    dry_run=true only shows sender inbox, recipient, subject and threading target; sends nothing.
    Sending from the admin mailbox is refused. After a real send the lead gets no further automatic
    sequence follow-ups. Every attempt is logged."""
    async with _adb.AsyncSessionLocal() as db:
        try:
            caller = await _caller_identity(ctx, db)
            data = await send_reply_core(db, reply_id, body, approved_by_safak, subject, bool(dry_run), caller)
            await db.commit()
        except Exception:
            await db.rollback()
            log.exception("MCP send_reply failed")
            return _dump({"error": "internal error"})
    return _dump(data)


@leads_mcp.tool()
async def update_campaign_inboxes(
    ctx: Context,
    campaign_id: int,
    inbox_ids: Annotated[
        Any,
        Field(description="Inbox ids (integers, no duplicates). mode=replace: the COMPLETE new list in send "
                          "order; mode=add: inboxes to append.",
              json_schema_extra={"type": "array", "items": {"type": "integer"}}),
    ],
    approved_by_safak: Annotated[Any, _APPROVAL_FIELD],
    dry_run: bool = False,
    mode: Annotated[str, Field(description='"replace" (default) or "add"')] = "replace",
) -> str:
    """Change the sending inboxes of a campaign (same as editing inboxes in the UI; PATCH
    /api/campaigns/{id}). Default mode=replace: inbox_ids is the complete new list, e.g. current
    [11,13,14,15] + 5,6,10,12 -> inbox_ids=[5,6,10,11,12,13,14,15]. mode=add keeps current inboxes and
    appends new ones. Requires approved_by_safak=true (also for dry_run). Every id must exist and be
    active (not paused); the admin mailbox is refused. After a change the queue is rebuilt (if the
    campaign has leads). Limits/sending behaviour are unchanged. dry_run=true only shows campaign,
    status, current/new/added/removed inboxes and whether a recalculation would run.
    Every attempt is logged."""
    caller: dict = {}
    async with _adb.AsyncSessionLocal() as db:
        try:
            caller = await _caller_identity(ctx, db)
            data = await update_campaign_inboxes_core(
                db, campaign_id, inbox_ids, approved_by_safak, bool(dry_run), mode, caller
            )
            await db.commit()
        except Exception:
            await db.rollback()
            log.exception("MCP update_campaign_inboxes failed")
            try:
                _audit_inboxes(db, campaign_id=campaign_id, approved=approved_by_safak, caller=caller,
                               result=f"{'dry_run ' if dry_run else ''}error: internal error | "
                                      f"requested={json.dumps(inbox_ids, default=str)[:300]} mode={mode}")
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("MCP update_campaign_inboxes: could not write audit row")
            return _dump({"ok": False, "campaign_id": campaign_id, "error": "internal error"})
    if data.get("recalculation_needed"):
        _schedule_global_recalc()
        data["recalculation_scheduled"] = True
    return _dump(data)


# ---------------------------------------------------------------------------
# recheck_campaign_leads
# ---------------------------------------------------------------------------

_RECHECK_SAMPLE = 50  # addresses listed per category in the report


def _audit_recheck(db: AsyncSession, *, campaign_id, approved, caller: dict, result: str) -> None:
    result = result[:2000]
    log.info("MCP recheck_campaign_leads campaign_id=%s approved=%s caller=%s: %s",
             campaign_id, approved, caller.get("user"), result)
    db.add(
        CampaignStartLog(
            campaign_id=campaign_id if isinstance(campaign_id, int) and not isinstance(campaign_id, bool) else None,
            action="recheck_campaign_leads",
            approved_by_safak=approved if isinstance(approved, bool) else None,
            api_key_id=caller.get("api_key_id"),
            user=caller.get("user"),
            result=result,
        )
    )


async def recheck_campaign_leads_core(
    db: AsyncSession,
    campaign_id: Any,
    approved_by_safak: Any,
    dry_run: Any = True,
    caller: dict | None = None,
) -> dict:
    """Run the free address check (app/email_check.py) over the open leads of a campaign.

    ``dry_run`` (default true) only reports.  Otherwise the result is stored on each lead
    (status/flags/reason/suggestion) and enrollments that the send-time rules would skip
    (invalid always; risky/catch_all when the policy is ``skip``) get ``sending_paused`` and
    lose their queue slots.  Nothing is deleted; leads that already completed, bounced,
    unsubscribed or replied-out are left alone.  Always audited.  Returns ``{"ok": bool, ...}``.
    """
    from sqlalchemy import delete as _sql_delete

    from app.app_settings import get_email_precheck_risky_policy
    from app.email_check import apply_to_lead, check_emails
    from app.models import QueueSlot
    from app.send_precheck import decide, overlay_known_catch_all

    caller = caller or {}
    dry = dry_run is not False  # anything but an explicit false stays a dry run
    prefix = "dry_run " if dry else ""

    def _fail(msg: str) -> dict:
        _audit_recheck(db, campaign_id=campaign_id, approved=approved_by_safak, caller=caller,
                       result=f"{prefix}rejected: {msg}")
        return {"ok": False, "dry_run": dry, "campaign_id": campaign_id, "error": msg}

    if approved_by_safak is not True:
        return _fail(f"approved_by_safak must be true (got {json.dumps(approved_by_safak, default=str)})")
    if not isinstance(campaign_id, int) or isinstance(campaign_id, bool):
        return _fail("campaign_id must be an integer")
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        return _fail("campaign not found")

    rows = (
        await db.execute(
            select(CampaignLead, Lead)
            .join(Lead, Lead.id == CampaignLead.lead_id)
            .where(
                CampaignLead.campaign_id == campaign_id,
                CampaignLead.enrollment_status.in_(("active", "contacted")),
            )
            .order_by(CampaignLead.id)
        )
    ).all()
    policy = await get_email_precheck_risky_policy(db)
    checks = await check_emails(lead.email for _cl, lead in rows)

    counts = {"valid": 0, "risky": 0, "catch_all": 0, "invalid": 0, "unknown": 0}
    samples: dict[str, list[dict]] = {k: [] for k in counts}
    to_pause: list[tuple[CampaignLead, Lead]] = []
    for cl, lead in rows:
        res = overlay_known_catch_all(lead, checks[lead.email.strip().lower()])
        counts[res.status] = counts.get(res.status, 0) + 1
        if res.status != "valid" and len(samples.setdefault(res.status, [])) < _RECHECK_SAMPLE:
            item = {"lead_id": lead.id, "email": lead.email, "reason": res.reason}
            if res.suggestion:
                item["suggestion"] = res.suggestion
            samples[res.status].append(item)
        skip, _why = decide(res.status, policy)
        if not dry:
            apply_to_lead(lead, res)
            if skip and not cl.sending_paused:
                to_pause.append((cl, lead))
        elif skip and not cl.sending_paused:
            to_pause.append((cl, lead))

    if not dry and to_pause:
        cl_ids = [cl.id for cl, _ in to_pause]
        for cl, _lead in to_pause:
            cl.sending_paused = True
        for i in range(0, len(cl_ids), 500):
            await db.execute(_sql_delete(QueueSlot).where(QueueSlot.campaign_lead_id.in_(cl_ids[i:i + 500])))

    summary = (
        f"{prefix}checked={len(rows)} " + " ".join(f"{k}={v}" for k, v in counts.items())
        + f" policy={policy} {'would_pause' if dry else 'paused'}={len(to_pause)}"
    )
    _audit_recheck(db, campaign_id=campaign_id, approved=approved_by_safak, caller=caller, result=summary)
    return {
        "ok": True,
        "dry_run": dry,
        "campaign_id": campaign_id,
        "checked": len(rows),
        "counts": counts,
        "risky_policy": policy,
        ("would_pause_sending" if dry else "paused_sending"): len(to_pause),
        "paused_leads": [{"lead_id": lead.id, "email": lead.email} for _cl, lead in to_pause[:_RECHECK_SAMPLE]],
        "samples": {k: v for k, v in samples.items() if v},
        "recalculation_needed": bool(not dry and to_pause),
    }


@leads_mcp.tool()
async def recheck_campaign_leads(
    ctx: Context,
    campaign_id: int,
    approved_by_safak: Annotated[Any, _APPROVAL_FIELD],
    dry_run: bool = True,
) -> str:
    """Re-run the free address check (syntax, MX/A DNS lookup, disposable domains, typo domains with
    correction suggestion, role addresses; jobs@/karriere@/bewerbung@ are NOT risky) over the open
    leads (enrollment active/contacted) of a campaign. Status per lead: valid | risky | invalid |
    catch_all | unknown (DNS failure, never treated as invalid). Default dry_run=true only reports
    counts and samples with reasons. dry_run=false stores status/reason/suggestion on the leads and
    pauses sending for the enrollments the send rules skip: invalid always, risky/catch_all only if
    the setting email_precheck_risky_policy is "skip" (default "send"). Nothing is deleted; no mail is
    sent; no mail server is contacted (DNS only). Requires approved_by_safak=true (also for dry_run).
    Every attempt is logged."""
    caller: dict = {}
    async with _adb.AsyncSessionLocal() as db:
        try:
            caller = await _caller_identity(ctx, db)
            data = await recheck_campaign_leads_core(db, campaign_id, approved_by_safak, dry_run, caller)
            await db.commit()
        except Exception:
            await db.rollback()
            log.exception("MCP recheck_campaign_leads failed")
            try:
                _audit_recheck(db, campaign_id=campaign_id, approved=approved_by_safak, caller=caller,
                               result=f"{'dry_run ' if dry_run else ''}error: internal error")
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("MCP recheck_campaign_leads: could not write audit row")
            return _dump({"ok": False, "campaign_id": campaign_id, "error": "internal error"})
    if data.get("recalculation_needed"):
        _schedule_global_recalc()
        data["recalculation_scheduled"] = True
    return _dump(data)
