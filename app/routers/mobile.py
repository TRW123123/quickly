"""Mobile app API (PWA / Android app): push subscriptions, reply list, thread, answer.

Every route requires the normal Quickly login (``_auth_deps`` in main.py); there
is no public endpoint here.  Nothing is ever sent automatically: ``/send``
only answers a reply when the request carries ``confirm: true`` (the app sets it
after the "Wirklich senden?" dialog) and then goes through the existing
``send_reply_core`` path (same mailbox, same thread, stop_on_reply stays).
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import push as push_mod
from app import time as time_provider
from app.auth import get_current_user
from app.database import get_db
from app.models import Campaign, Lead, LeadReply, PushSubscription, ReplyInbox
from app.unibox import clean_snippet, split_quoted_reply

log = logging.getLogger("quickly.mobile")

router = APIRouter(prefix="/api/mobile", tags=["mobile"])

AUTO_CLASSES = ("bounce", "out_of_office", "auto_reply")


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


def _item(row: ReplyInbox, campaign_name: str | None, unanswered: bool | None) -> dict:
    return {
        "id": row.id,
        "lead_reply_id": row.lead_reply_id,
        "lead_id": row.lead_id,
        "from_name": row.from_name,
        "from_email": row.from_email,
        "company": row.company,
        "campaign_id": row.campaign_id,
        "campaign_name": campaign_name,
        "subject": row.subject,
        "snippet": clean_snippet(row.snippet, max_len=500),
        "received_at": row.received_at,
        "classification": row.classification,
        "status": row.status,
        "is_positive": row.is_positive,
        "has_note": bool((row.note or "").strip()),
        "unanswered": unanswered,
    }


def _split_mobile_message(msg: dict) -> dict:
    main_body, quoted_body = split_quoted_reply(msg.get("body") or "")
    return {
        **msg,
        "body": main_body,
        "quoted_body": quoted_body,
    }


@router.get("/replies")
async def list_replies(
    filter: ReplyFilter = Query(default="unanswered"),
    include_auto: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    from app.mcp_campaigns import _lead_thread_messages, _naive_utc  # read-only helpers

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

    replies_by_id: dict[int, LeadReply] = {}
    leads_by_id: dict[int, Lead] = {}
    if filter in ("unanswered", "all"):
        reply_ids = {r.lead_reply_id for r in rows if r.lead_reply_id is not None}
        lead_ids = {r.lead_id for r in rows if r.lead_id is not None}
        if reply_ids:
            replies_by_id = {
                lr.id: lr
                for lr in (await db.execute(select(LeadReply).where(LeadReply.id.in_(reply_ids)))).scalars()
            }
        if lead_ids:
            leads_by_id = {
                ld.id: ld
                for ld in (await db.execute(select(Lead).where(Lead.id.in_(lead_ids)))).scalars()
            }

    thread_cache: dict[int, list[dict]] = {}
    items: list[dict] = []
    for row in rows:
        if len(items) >= limit:
            break
        unanswered: bool | None = None
        if filter in ("unanswered", "all"):
            reply = replies_by_id.get(row.lead_reply_id)
            lead = leads_by_id.get(row.lead_id)
            if reply is not None and lead is not None:
                msgs = thread_cache.get(lead.id)
                if msgs is None:
                    msgs = (await _lead_thread_messages(db, lead))["messages"]
                    thread_cache[lead.id] = msgs
                inbound = [m["_dt"] for m in msgs if m["direction"] == "inbound" and m["_dt"]]
                ref = max(inbound) if inbound else _naive_utc(reply.replied_at)
                if ref is None:
                    unanswered = True
                else:
                    unanswered = not any(m["kind"] == "manual_reply" and m["_dt"] and m["_dt"] > ref for m in msgs)
            if filter == "unanswered" and unanswered is False:
                continue
        items.append(_item(row, names.get(row.campaign_id), unanswered))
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
    return {"ok": True, "status": row.status, "note": row.note or ""}
