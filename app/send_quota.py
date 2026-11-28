"""Daily, hourly, and minimum-gap limits for direct send APIs.

Campaign queue sends already enforce these in ``app.jobs``. Unibox send,
campaign test-send, and SMTP test-send used to skip them. This module counts
both ``email_log`` rows and ``direct_send_event`` reservations so a manual
send consumes the same inbox budget.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import time as time_provider
from app.models import DirectSendEvent, EmailLog
from app.queue_logic import compute_effective_daily_limit
from app.send_compliance import effective_wait_minutes


def hourly_cap_for(inbox, daily_cap: int) -> int:
    """How many sends the minimum gap allows in one hour, never above the daily cap."""
    if daily_cap <= 0:
        return 0
    per_hour = max(1, 60 // effective_wait_minutes(inbox))
    return max(1, min(daily_cap, per_hour))


async def _count_since(db: AsyncSession, inbox_id: int, since: datetime) -> int:
    email_n = await db.scalar(
        select(func.count(EmailLog.id)).where(
            EmailLog.inbox_id == inbox_id,
            EmailLog.sent_at >= since,
        )
    )
    direct_n = await db.scalar(
        select(func.count(DirectSendEvent.id)).where(
            DirectSendEvent.inbox_id == inbox_id,
            DirectSendEvent.sent_at >= since,
        )
    )
    return int(email_n or 0) + int(direct_n or 0)


async def _last_sent_at(db: AsyncSession, inbox_id: int) -> datetime | None:
    last_email = await db.scalar(
        select(func.max(EmailLog.sent_at)).where(EmailLog.inbox_id == inbox_id)
    )
    last_direct = await db.scalar(
        select(func.max(DirectSendEvent.sent_at)).where(DirectSendEvent.inbox_id == inbox_id)
    )
    candidates = [ts for ts in (last_email, last_direct) if ts is not None]
    if not candidates:
        return None
    return max(candidates)


async def reserve_direct_send(db: AsyncSession, inbox, kind: str) -> DirectSendEvent:
    """Record a send attempt or raise 429 when the inbox is over quota.

    The row is the reservation. Callers delete it when the provider rejects
    the message so a failed attempt does not consume the budget. A successful
    send keeps the row.
    """
    now = time_provider.utcnow()
    daily_cap = compute_effective_daily_limit(inbox)
    start_today = datetime(now.year, now.month, now.day)
    sent_today = await _count_since(db, inbox.id, start_today)
    if daily_cap <= 0 or sent_today >= daily_cap:
        raise HTTPException(
            status_code=429,
            detail="Daily send limit reached for this inbox",
        )

    hour_cap = hourly_cap_for(inbox, daily_cap)
    sent_hour = await _count_since(db, inbox.id, now - timedelta(hours=1))
    if sent_hour >= hour_cap:
        raise HTTPException(
            status_code=429,
            detail="Hourly send limit reached for this inbox",
        )

    last = await _last_sent_at(db, inbox.id)
    wait = timedelta(minutes=effective_wait_minutes(inbox))
    if last is not None and (now - last) < wait:
        raise HTTPException(
            status_code=429,
            detail="Minimum wait between sends has not elapsed for this inbox",
        )

    event = DirectSendEvent(inbox_id=inbox.id, kind=kind[:32], sent_at=now)
    db.add(event)
    await db.flush()
    return event


async def release_direct_send(db: AsyncSession, event: DirectSendEvent | None) -> None:
    """Drop a reservation after the provider did not accept the message."""
    if event is None:
        return
    await db.delete(event)
    await db.flush()
