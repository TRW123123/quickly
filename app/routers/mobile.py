"""Mobile app API (PWA / Android app): push subscriptions, reply list, thread, answer.

Every route requires the normal Quickly login (``_auth_deps`` in main.py); there
is no public endpoint here.  Nothing is ever sent automatically: ``/send``
only answers a reply when the request carries ``confirm: true`` (the app sets it
after the "Wirklich senden?" dialog) and then goes through the existing
``send_reply_core`` path (same mailbox, same thread, stop_on_reply stays).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import push as push_mod
from app import time as time_provider
from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Campaign,
    EmailLog,
    GmailMessage,
    Inbox,
    Lead,
    LeadReply,
    Office365Message,
    PushSubscription,
    ReplyInbox,
    SmtpMessage,
)
from app.unibox import clean_email_body, clean_snippet, split_quoted_reply

log = logging.getLogger("quickly.mobile")

router = APIRouter(prefix="/api/mobile", tags=["mobile"])

AUTO_CLASSES = ("bounce", "out_of_office", "auto_reply")

_NDR_SENDER_RE = re.compile(
    r"(?:^|[<\s])(?:mailer-daemon|postmaster|microsoftexchange[^@\s]*)@",
    re.IGNORECASE,
)
_NDR_SUBJECT_RE = re.compile(
    r"(?:undeliver(?:able|ed)|unzustellbar|delivery.*(?:failed|failure|status|notification)|returned\s+(?:mail|to\s+sender)|failure\s+notice)",
    re.IGNORECASE,
)


def is_ndr_bounce(from_addr: str | None, subject: str | None) -> bool:
    """Return True if sender or subject indicates an automated NDR/bounce."""
    if from_addr and _NDR_SENDER_RE.search(from_addr):
        return True
    if subject and _NDR_SUBJECT_RE.search(subject):
        return True
    return False


# ── push ─────────────────────────────────────────────────────────────────────

class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=255)
    auth: str = Field(min_length=1, max_length=255)


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    keys: PushKeys
    user_agent: Optional[str] = Field(default=None, max_length=255)


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)


class PushSettingsPatch(BaseModel):
    enabled: Optional[bool] = None
    include_auto: Optional[bool] = None
    telegram: Optional[bool] = None


@router.get("/push/config")
async def push_config(db: AsyncSession = Depends(get_db), user=Depends(get_current_user)):
    """Public VAPID key (safe to ship), settings and how many devices are registered."""
    count = len(
        list((await db.execute(select(PushSubscription.id).where(PushSubscription.user_id == user.id))).scalars())
    )
    return {
        "configured": push_mod.push_configured(),
        "public_key": push_mod.vapid_public_key() or None,
        "telegram_available": push_mod.telegram_configured(),
        "devices": count,
        "settings": await push_mod.get_push_settings(db),
    }


@router.post("/push/subscribe")
async def push_subscribe(
    data: PushSubscribeRequest, db: AsyncSession = Depends(get_db), user=Depends(get_current_user)
):
    if not push_mod.push_configured():
        raise HTTPException(status_code=503, detail="Push ist auf dem Server nicht eingerichtet (VAPID-Schlüssel fehlen).")
    existing = (
        await db.execute(select(PushSubscription).where(PushSubscription.endpoint == data.endpoint))
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            PushSubscription(
                user_id=user.id,
                endpoint=data.endpoint,
                p256dh=data.keys.p256dh,
                auth=data.keys.auth,
                user_agent=(data.user_agent or "")[:255] or None,
            )
        )
    else:
        existing.user_id = user.id
        existing.p256dh = data.keys.p256dh
        existing.auth = data.keys.auth
        existing.user_agent = (data.user_agent or existing.user_agent or "")[:255] or None
        existing.last_error = None
    await db.commit()
    return {"ok": True}


@router.post("/push/unsubscribe")
async def push_unsubscribe(
    data: PushUnsubscribeRequest, db: AsyncSession = Depends(get_db), user=Depends(get_current_user)
):
    row = (
        await db.execute(
            select(PushSubscription).where(
                PushSubscription.endpoint == data.endpoint, PushSubscription.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        await db.delete(row)
        await db.commit()
    return {"ok": True}


@router.put("/push/settings")
async def push_settings(
    data: PushSettingsPatch, db: AsyncSession = Depends(get_db), user=Depends(get_current_user)
):
    values = await push_mod.save_push_settings(db, data.model_dump(exclude_none=True))
    await db.commit()
    return {"settings": values}


@router.post("/push/test")
async def push_test(db: AsyncSession = Depends(get_db), user=Depends(get_current_user)):
    """Send a test notification to this user's devices (and Telegram, if enabled)."""
    payload = {
        "title": "Quickly",
        "body": "Test: Push funktioniert.",
        "url": "/m/replies",
        "tag": "quickly-test",
    }
    result = await push_mod.send_web_push(db, payload, user_id=user.id)
    cfg = await push_mod.get_push_settings(db)
    telegram = False
    if cfg["telegram"] and push_mod.telegram_configured():
        telegram = await push_mod.send_telegram("Quickly: Test, Push funktioniert.")
    return {**result, "telegram": telegram}


# ── replies ──────────────────────────────────────────────────────────────────

ReplyFilter = Literal["unanswered", "all", "done"]


def _item(
    row: ReplyInbox,
    campaign_name: str | None,
    unanswered: bool | None,
    *,
    fallback_snippet: str | None = None,
    fallback_subject: str | None = None,
    is_ndr: bool = False,
) -> dict:
    raw_snippet = row.snippet if (row.snippet or "").strip() else (fallback_snippet or "")
    subject = row.subject if (row.subject or "").strip() else (fallback_subject or "")
    classification = row.classification
    if is_ndr and classification in (None, "", "unklassifiziert_echt"):
        classification = "bounce"
    return {
        "id": row.id,
        "lead_reply_id": row.lead_reply_id,
        "lead_id": row.lead_id,
        "from_name": row.from_name,
        "from_email": row.from_email,
        "company": row.company,
        "campaign_id": row.campaign_id,
        "campaign_name": campaign_name,
        "subject": subject,
        "snippet": clean_snippet(raw_snippet, max_len=500),
        "received_at": row.received_at,
        "classification": classification,
        "status": row.status,
        "is_positive": row.is_positive,
        "has_note": bool((row.note or "").strip()),
        "unanswered": unanswered,
    }


async def _batch_fallback_previews(
    db: AsyncSession, rows: list[ReplyInbox]
) -> dict[int, dict[str, Any]]:
    """For rows with an empty ``snippet``, load the latest inbound thread message
    (even if sent from a different alias or Exchange NDR address) in batch queries.

    Returns ``{reply_inbox.id: {"snippet": str, "subject": str, "is_ndr": bool}}``.
    """
    missing = [r for r in rows if not (r.snippet or "").strip()]
    if not missing:
        return {}

    from app.mcp_campaigns import _addr, _gmail_header, _naive_utc

    lead_ids = {r.lead_id for r in missing if r.lead_id is not None}
    if not lead_ids:
        return {}

    inbox_info: dict[int, tuple[str, str]] = {
        iid: ((email or "").strip().lower(), (provider or "gmail").lower())
        for iid, email, provider in (await db.execute(select(Inbox.id, Inbox.email, Inbox.provider))).all()
    }

    thread_to_leads: dict[tuple[str, int, str], set[int]] = {}
    o365_threads: set[str] = set()
    smtp_threads: set[str] = set()
    gmail_threads: set[str] = set()

    for lid, iid, tid in (
        await db.execute(
            select(EmailLog.lead_id, EmailLog.inbox_id, EmailLog.thread_id).where(
                EmailLog.lead_id.in_(lead_ids),
                EmailLog.thread_id.is_not(None),
            )
        )
    ).all():
        if not iid or not tid:
            continue
        prov = inbox_info[iid][1] if iid in inbox_info else "gmail"
        thread_to_leads.setdefault((prov, iid, tid), set()).add(lid)
        if prov == "office365":
            o365_threads.add(tid)
        elif prov == "smtp":
            smtp_threads.add(tid)
        else:
            gmail_threads.add(tid)

    # Best inbound candidate per lead_id: (dt, from_addr, subject, body_plain, body_html, fallback_text)
    best_by_lead: dict[int, tuple[datetime, str, str, str, str, str]] = {}

    def _consider(
        lids: set[int] | None,
        inbox_id: int,
        dt: datetime | None,
        frm: str | None,
        subj: str | None,
        plain: str | None,
        html: str | None,
        fb: str = "",
    ) -> None:
        if not lids:
            return
        sender = _addr(frm)
        inbox_email = inbox_info[inbox_id][0] if inbox_id in inbox_info else ""
        # Skip our own outbound messages
        if sender and inbox_email and sender == inbox_email:
            return
        ndt = _naive_utc(dt) or datetime.min
        for lid in lids:
            prev = best_by_lead.get(lid)
            if prev is None or ndt >= prev[0]:
                best_by_lead[lid] = (ndt, frm or "", subj or "", plain or "", html or "", fb or "")

    if o365_threads:
        for iid, cid, dt, frm, subj, plain, html in (
            await db.execute(
                select(
                    Office365Message.inbox_id,
                    Office365Message.conversation_id,
                    Office365Message.received_at,
                    Office365Message.from_address,
                    Office365Message.subject,
                    Office365Message.body_plain,
                    Office365Message.body_html,
                ).where(Office365Message.conversation_id.in_(o365_threads))
            )
        ).all():
            _consider(thread_to_leads.get(("office365", iid, cid)), iid, dt, frm, subj, plain, html)

    if smtp_threads:
        for iid, tkey, dt, frm, subj, plain, html, direction in (
            await db.execute(
                select(
                    SmtpMessage.inbox_id,
                    SmtpMessage.thread_key,
                    SmtpMessage.received_at,
                    SmtpMessage.from_address,
                    SmtpMessage.subject,
                    SmtpMessage.body_plain,
                    SmtpMessage.body_html,
                    SmtpMessage.direction,
                ).where(SmtpMessage.thread_key.in_(smtp_threads))
            )
        ).all():
            if direction == "received":
                _consider(thread_to_leads.get(("smtp", iid, tkey)), iid, dt, frm, subj, plain, html)

    if gmail_threads:
        for iid, tid, internal_date, hj, plain, html, snippet in (
            await db.execute(
                select(
                    GmailMessage.inbox_id,
                    GmailMessage.thread_id,
                    GmailMessage.internal_date,
                    GmailMessage.headers_json,
                    GmailMessage.body_plain,
                    GmailMessage.body_html,
                    GmailMessage.snippet,
                ).where(GmailMessage.thread_id.in_(gmail_threads))
            )
        ).all():
            frm = _gmail_header(hj or "[]", "from")
            subj = _gmail_header(hj or "[]", "subject")
            dt = datetime.fromtimestamp(internal_date / 1000, timezone.utc) if internal_date else None
            _consider(thread_to_leads.get(("gmail", iid, tid)), iid, dt, frm, subj, plain, html, snippet or "")

    out: dict[int, dict[str, Any]] = {}
    for row in missing:
        cand = best_by_lead.get(row.lead_id)
        if cand is None:
            continue
        _dt, frm, subj, plain, html, fb = cand
        cleaned = clean_email_body(plain, html, fb)
        main_body, _quoted = split_quoted_reply(cleaned)
        out[row.id] = {
            "snippet": clean_snippet(main_body or cleaned, max_len=500),
            "subject": subj,
            "is_ndr": is_ndr_bounce(frm, subj),
        }
    return out


def _split_mobile_message(msg: dict) -> dict:
    main_body, quoted_body = split_quoted_reply(msg.get("body") or "")
    return {
        **msg,
        "body": main_body,
        "quoted_body": quoted_body,
    }


async def batch_unanswered_map(db: AsyncSession, reply_rows: list[ReplyInbox]) -> dict[int, bool]:
    """Compute ``{reply_inbox.id: is_unanswered}`` for all rows in a handful of batch queries.

    Semantics match ``app.mcp_campaigns._is_unanswered``: a reply is unanswered iff
    no manual (non-campaign) outbound message from one of our inboxes in the lead's
    thread(s) has a timestamp strictly after the lead's latest inbound message
    (or ``lead_reply.replied_at`` if no inbound mirror row exists).

    Rows whose ``lead_id`` or ``lead_reply_id`` does not exist are omitted from the
    returned mapping (so callers can distinguish missing rows via ``.get(row.id)``).
    """
    if not reply_rows:
        return {}

    from app.mcp_campaigns import _addr, _gmail_header, _naive_utc

    lead_ids = {r.lead_id for r in reply_rows if r.lead_id is not None}
    reply_ids = {r.lead_reply_id for r in reply_rows if r.lead_reply_id is not None}
    if not lead_ids or not reply_ids:
        return {}

    # 1. Batch-load Leads (id, email)
    lead_email_by_id: dict[int, str] = {}
    email_to_lead_ids: dict[str, set[int]] = {}
    for lid, email in (await db.execute(select(Lead.id, Lead.email).where(Lead.id.in_(lead_ids)))).all():
        norm = (email or "").strip().lower()
        lead_email_by_id[lid] = norm
        if norm:
            email_to_lead_ids.setdefault(norm, set()).add(lid)
    if not lead_email_by_id:
        return {}

    # 2. Batch-load LeadReplies (id, replied_at)
    reply_at_by_id: dict[int, datetime | None] = {
        rid: replied_at
        for rid, replied_at in (
            await db.execute(select(LeadReply.id, LeadReply.replied_at).where(LeadReply.id.in_(reply_ids)))
        ).all()
    }
    if not reply_at_by_id:
        return {}

    # 3. Load all Inboxes (small table: email + provider)
    inbox_info: dict[int, tuple[str, str]] = {
        iid: ((email or "").strip().lower(), (provider or "gmail").lower())
        for iid, email, provider in (await db.execute(select(Inbox.id, Inbox.email, Inbox.provider))).all()
    }
    active_providers = {prov for _, prov in inbox_info.values()}

    # 4. Batch-load EmailLogs for these leads (campaign RFC IDs + known threads)
    campaign_rfcs_by_lead: dict[int, set[str]] = {}
    thread_to_leads: dict[tuple[str, int, str], set[int]] = {}
    o365_threads: set[str] = set()
    smtp_threads: set[str] = set()
    gmail_threads: set[str] = set()
    leads_with_gmail_thread: set[int] = set()

    valid_lead_ids = set(lead_email_by_id.keys())
    for lid, iid, tid, mid in (
        await db.execute(
            select(EmailLog.lead_id, EmailLog.inbox_id, EmailLog.thread_id, EmailLog.message_id).where(
                EmailLog.lead_id.in_(valid_lead_ids)
            )
        )
    ).all():
        if mid:
            campaign_rfcs_by_lead.setdefault(lid, set()).add(mid)
        if iid and tid:
            prov = inbox_info[iid][1] if iid in inbox_info else "gmail"
            thread_to_leads.setdefault((prov, iid, tid), set()).add(lid)
            if prov == "office365":
                o365_threads.add(tid)
            elif prov == "smtp":
                smtp_threads.add(tid)
            else:
                gmail_threads.add(tid)
                leads_with_gmail_thread.add(lid)

    max_inbound_dt: dict[int, datetime] = {}
    max_manual_dt: dict[int, datetime] = {}

    def _record(lids: set[int] | None, inbox_id: int, dt: datetime | None, from_raw: str | None, rfc: str | None):
        if not lids or dt is None:
            return
        ndt = _naive_utc(dt)
        if ndt is None:
            return
        sender = _addr(from_raw)
        if not sender:
            return
        inbox_email = inbox_info[inbox_id][0] if inbox_id in inbox_info else ""
        for lid in lids:
            lemail = lead_email_by_id.get(lid, "")
            if lemail and sender == lemail:
                prev = max_inbound_dt.get(lid)
                if prev is None or ndt > prev:
                    max_inbound_dt[lid] = ndt
            elif inbox_email and sender == inbox_email:
                if rfc and rfc in campaign_rfcs_by_lead.get(lid, ()):
                    continue
                prev = max_manual_dt.get(lid)
                if prev is None or ndt > prev:
                    max_manual_dt[lid] = ndt

    emails = set(email_to_lead_ids.keys())

    # 5a. Office365 messages (metadata only, single batch query)
    if "office365" in active_providers and (o365_threads or emails):
        o365_conds = []
        if o365_threads:
            o365_conds.append(Office365Message.conversation_id.in_(o365_threads))
        if emails:
            o365_subq = select(Office365Message.conversation_id).where(
                func.lower(Office365Message.from_address).in_(emails)
            )
            o365_conds.append(Office365Message.conversation_id.in_(o365_subq))
        o365_rows = (
            await db.execute(
                select(
                    Office365Message.inbox_id,
                    Office365Message.conversation_id,
                    Office365Message.internet_message_id,
                    Office365Message.received_at,
                    Office365Message.from_address,
                ).where(or_(*o365_conds))
            )
        ).all()
        for iid, cid, _rfc, _dt, frm in o365_rows:
            lids = email_to_lead_ids.get(_addr(frm))
            if lids:
                thread_to_leads.setdefault(("office365", iid, cid), set()).update(lids)
        for iid, cid, rfc, dt, frm in o365_rows:
            _record(thread_to_leads.get(("office365", iid, cid)), iid, dt, frm, rfc)

    # 5b. SMTP messages (metadata only, single batch query)
    if "smtp" in active_providers and (smtp_threads or emails):
        smtp_conds = []
        if smtp_threads:
            smtp_conds.append(SmtpMessage.thread_key.in_(smtp_threads))
        if emails:
            smtp_subq = select(SmtpMessage.thread_key).where(
                func.lower(SmtpMessage.from_address).in_(emails),
                SmtpMessage.direction == "received",
            )
            smtp_conds.append(SmtpMessage.thread_key.in_(smtp_subq))
        smtp_rows = (
            await db.execute(
                select(
                    SmtpMessage.inbox_id,
                    SmtpMessage.thread_key,
                    SmtpMessage.rfc_message_id,
                    SmtpMessage.received_at,
                    SmtpMessage.from_address,
                    SmtpMessage.direction,
                ).where(or_(*smtp_conds))
            )
        ).all()
        for iid, tkey, _rfc, _dt, frm, direction in smtp_rows:
            if direction == "received":
                lids = email_to_lead_ids.get(_addr(frm))
                if lids:
                    thread_to_leads.setdefault(("smtp", iid, tkey), set()).update(lids)
        for iid, tkey, rfc, dt, frm, _direction in smtp_rows:
            _record(thread_to_leads.get(("smtp", iid, tkey)), iid, dt, frm, rfc)

    # 5c. Gmail messages (metadata only, single batch query)
    if "gmail" in active_providers:
        missing_gmail_emails = [
            e for e, lids in email_to_lead_ids.items() if not (lids & leads_with_gmail_thread)
        ]
        gmail_conds = []
        if gmail_threads:
            gmail_conds.append(GmailMessage.thread_id.in_(gmail_threads))
        if missing_gmail_emails:
            like_clauses = [func.lower(GmailMessage.headers_json).like(f"%{e}%") for e in missing_gmail_emails]
            gmail_subq = select(GmailMessage.thread_id).where(or_(*like_clauses))
            gmail_conds.append(GmailMessage.thread_id.in_(gmail_subq))
        if gmail_conds:
            gmail_rows = (
                await db.execute(
                    select(
                        GmailMessage.inbox_id,
                        GmailMessage.thread_id,
                        GmailMessage.internal_date,
                        GmailMessage.headers_json,
                    ).where(or_(*gmail_conds))
                )
            ).all()
            parsed_gmail: list[tuple[int, str, datetime | None, str, str]] = []
            for iid, tid, internal_date, hj in gmail_rows:
                frm = _gmail_header(hj or "[]", "from")
                rfc = _gmail_header(hj or "[]", "message-id")
                dt = datetime.fromtimestamp(internal_date / 1000, timezone.utc) if internal_date else None
                lids = email_to_lead_ids.get(_addr(frm))
                if lids:
                    thread_to_leads.setdefault(("gmail", iid, tid), set()).update(lids)
                parsed_gmail.append((iid, tid, dt, frm, rfc))
            for iid, tid, dt, frm, rfc in parsed_gmail:
                _record(thread_to_leads.get(("gmail", iid, tid)), iid, dt, frm, rfc)

    result: dict[int, bool] = {}
    for row in reply_rows:
        if row.lead_id not in lead_email_by_id or row.lead_reply_id not in reply_at_by_id:
            continue
        ref = max_inbound_dt.get(row.lead_id) or _naive_utc(reply_at_by_id[row.lead_reply_id])
        if ref is None:
            result[row.id] = True
        else:
            manual_dt = max_manual_dt.get(row.lead_id)
            result[row.id] = not (manual_dt is not None and manual_dt > ref)
    return result


@router.get("/replies")
async def list_replies(
    filter: ReplyFilter = Query(default="unanswered"),
    include_auto: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    stmt = select(ReplyInbox).order_by(ReplyInbox.received_at.desc().nullslast(), ReplyInbox.id.desc())
    if filter == "done":
        stmt = stmt.where(ReplyInbox.status == "erledigt")
    else:
        stmt = stmt.where(ReplyInbox.status != "erledigt")
    if not include_auto:
        stmt = stmt.where(ReplyInbox.status != "auto")
    rows = list((await db.execute(stmt.limit(500))).scalars())

    if not rows:
        return {"count": 0, "filter": filter, "include_auto": include_auto, "items": []}

    campaign_ids = {r.campaign_id for r in rows if r.campaign_id is not None}
    names = {
        c.id: c.name
        for c in (
            await db.execute(select(Campaign).where(Campaign.id.in_(campaign_ids or {0})))
        ).scalars()
    }

    unanswered_map: dict[int, bool] = {}
    if filter in ("unanswered", "all"):
        unanswered_map = await batch_unanswered_map(db, rows)

    fallback_previews = await _batch_fallback_previews(db, rows)

    items: list[dict] = []
    for row in rows:
        if len(items) >= limit:
            break
        fb = fallback_previews.get(row.id)
        ndr = is_ndr_bounce(row.from_email, row.subject) or bool(fb and fb["is_ndr"])
        if not include_auto and ndr:
            continue
        unanswered: bool | None = None
        if filter in ("unanswered", "all"):
            unanswered = unanswered_map.get(row.id)
            if filter == "unanswered" and unanswered is False:
                continue
        items.append(
            _item(
                row,
                names.get(row.campaign_id),
                unanswered,
                fallback_snippet=fb["snippet"] if fb else None,
                fallback_subject=fb["subject"] if fb else None,
                is_ndr=ndr,
            )
        )
    return {"count": len(items), "filter": filter, "include_auto": include_auto, "items": items}


async def _row_or_404(db: AsyncSession, reply_inbox_id: int) -> ReplyInbox:
    row = await db.get(ReplyInbox, reply_inbox_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Antwort nicht gefunden")
    return row


@router.get("/replies/{reply_inbox_id}")
async def get_reply(
    reply_inbox_id: int, db: AsyncSession = Depends(get_db), user=Depends(get_current_user)
):
    """One reply with the full thread (all mails with this lead in this campaign).

    Opening a ``neu`` reply transitions its status to ``gesehen`` automatically;
    ``PATCH /api/mobile/replies/{id}`` can still set ``neu`` / ``gesehen`` / ``erledigt``.
    """
    from app.mcp_campaigns import ToolError, get_reply_thread_core

    row = await _row_or_404(db, reply_inbox_id)
    try:
        thread = await get_reply_thread_core(db, reply_id=row.lead_reply_id)
    except ToolError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if row.status == "neu":
        row.status = "gesehen"
        row.updated_at = time_provider.utcnow()
        await db.commit()
    camp = await db.get(Campaign, row.campaign_id)
    return {
        "reply": _item(row, camp.name if camp else None, None),
        "note": row.note or "",
        "lead": thread["lead"],
        "messages": [_split_mobile_message(m) for m in thread["messages"]],
    }


class SendRequest(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    subject: Optional[str] = Field(default=None, max_length=500)
    # The app sets this only after the user pressed "Ja, senden" in the
    # confirmation dialog.  Without it nothing is sent.
    confirm: bool = False


@router.post("/replies/{reply_inbox_id}/send-preview")
async def send_preview(
    reply_inbox_id: int,
    data: SendRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Dry run: shows from which mailbox, to whom and with which subject.  Sends nothing."""
    from app.mcp_campaigns import send_reply_core

    row = await _row_or_404(db, reply_inbox_id)
    result = await send_reply_core(
        db, row.lead_reply_id, data.body, True, data.subject, True, {"user": user.username, "api_key_id": None}
    )
    await db.commit()
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error") or "Vorschau nicht möglich")
    return result["plan"]


@router.post("/replies/{reply_inbox_id}/send")
async def send_answer(
    reply_inbox_id: int,
    data: SendRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Send ONE answer in the original thread.  Requires ``confirm: true``."""
    from app.mcp_campaigns import send_reply_core

    if data.confirm is not True:
        raise HTTPException(status_code=400, detail="Senden muss ausdrücklich bestätigt werden.")
    row = await _row_or_404(db, reply_inbox_id)
    result = await send_reply_core(
        db, row.lead_reply_id, data.body, True, data.subject, False, {"user": user.username, "api_key_id": None}
    )
    if not result.get("ok"):
        await db.commit()  # keep the audit row of the refusal
        raise HTTPException(status_code=422, detail=result.get("error") or "Senden fehlgeschlagen")
    # Sent: the thread is answered, take it off the "open" list.
    if row.status in ("neu", "gesehen"):
        row.status = "erledigt"
    await db.commit()
    from app.routers.command_center import invalidate_quickly_stats_cache

    invalidate_quickly_stats_cache()
    return {
        "ok": True,
        "thread_id": result.get("thread_id"),
        "from_inbox": result["plan"]["from_inbox"]["email"],
        "to": result["plan"]["to"],
        "followups_stopped_by": result.get("followups_stopped_by"),
    }


class ReplyPatch(BaseModel):
    status: Optional[Literal["neu", "gesehen", "erledigt"]] = None
    note: Optional[str] = Field(default=None, max_length=5000)


@router.patch("/replies/{reply_inbox_id}")
async def patch_reply(
    reply_inbox_id: int,
    data: ReplyPatch,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    row = await _row_or_404(db, reply_inbox_id)
    if data.status is not None:
        row.status = data.status
    if data.note is not None:
        row.note = data.note.strip() or None
    await db.commit()
    from app.routers.command_center import invalidate_quickly_stats_cache

    invalidate_quickly_stats_cache()
    return {"ok": True, "status": row.status, "note": row.note or ""}
