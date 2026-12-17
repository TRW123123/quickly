"""Read-only, campaign-scoped dispatch record aggregation (not delivery)."""
from datetime import datetime, timedelta, timezone
import re

from sqlalchemy import func, select

from app.models import Campaign, EmailLog


def campaign_allowlist(raw: str) -> tuple[int, ...]:
    if len(raw) > 400 or not re.fullmatch(r"[1-9][0-9]{0,9}(?:,[1-9][0-9]{0,9}){0,31}", raw):
        return ()
    ids = tuple(map(int, raw.split(",")))
    if len(set(ids)) != len(ids) or any(i > 2_147_483_647 for i in ids):
        return ()
    return ids


def utc_window(hours: int, now: datetime | None = None) -> tuple[datetime, datetime]:
    if hours not in (4, 6):
        raise ValueError("Invalid metrics window")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    end = now.astimezone(timezone.utc).replace(tzinfo=None)
    return end - timedelta(hours=hours), end


def dispatch_statement(ids: tuple[int, ...], start: datetime, end: datetime):
    covered = select(func.count()).select_from(Campaign).where(Campaign.id.in_(ids)).scalar_subquery()
    provider_id = func.trim(func.replace(func.replace(func.replace(EmailLog.message_id, "\t", ""), "\n", ""), "\r", ""))
    count = select(func.count()).select_from(EmailLog).where(
        EmailLog.campaign_id.in_(ids), EmailLog.sent_at >= start, EmailLog.sent_at < end,
        EmailLog.message_id.is_not(None), provider_id != "",
    ).scalar_subquery()
    return select(covered.label("covered"), count.label("dispatches"))
