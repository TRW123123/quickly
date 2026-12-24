"""Global opt-out: one "no more mails" counts for every campaign.

Used when a lead asks by REPLY to be left alone.  Does what the unsubscribe link
does (app/tracking_events.py): lead status plus blocklist entry, and removes the
queued mails of all campaigns.  Only writes flags; never sends anything.
"""
from __future__ import annotations

import logging

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.blocklist import add_email, normalize
from app.models import BlocklistEntry, CampaignLead, Lead, QueueSlot

log = logging.getLogger("quickly.optout")

REASON = "unsubscribed (Antwort)"
# Keyword match without AI.  Kept apart so a later "interested" can lift it again.
REASON_HEURISTIC = "unsubscribed (Antwort, Stichwort)"
_KEEP_STATUS = ("bounced", "invalid")


async def global_opt_out(db: AsyncSession, email: str | None, *, reason: str = REASON) -> bool:
    """Block *email* in all campaigns.  Idempotent; True when newly blocked. Caller commits."""
    value = normalize(email)
    if not value or "@" not in value:
        return False
    leads = (await db.execute(select(Lead).where(func.lower(Lead.email) == value))).scalars().all()
    for lead in leads:
        if lead.status not in _KEEP_STATUS:
            lead.status = "unsubscribed"
    if leads:
        await db.execute(
            delete(QueueSlot).where(
                QueueSlot.campaign_lead_id.in_(
                    select(CampaignLead.id).where(CampaignLead.lead_id.in_([x.id for x in leads]))
                )
            )
        )
    added = await add_email(db, value, reason)
    if added:
        log.info("Global opt-out by reply: lead_ids=%s", [x.id for x in leads])
    return added


async def lift_heuristic_opt_out(db: AsyncSession, email: str | None) -> bool:
    """Undo a keyword-only opt-out (never one from the link, the AI or a bounce)."""
    value = normalize(email)
    entry = (
        await db.execute(
            select(BlocklistEntry).where(
                BlocklistEntry.value == value, BlocklistEntry.reason == REASON_HEURISTIC
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        return False
    await db.delete(entry)
    for lead in (await db.execute(select(Lead).where(func.lower(Lead.email) == value))).scalars().all():
        if lead.status == "unsubscribed":
            lead.status = "active"
    return True
