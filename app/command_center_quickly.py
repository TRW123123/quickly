"""Read-only, campaign-scoped dispatch record aggregation (not delivery)."""
from datetime import datetime, timedelta, timezone
import re

from sqlalchemy import and_, case, func, select

from app.models import Campaign, EmailLog


def campaign_allowlist(raw: str) -> tuple[int, ...]:
    if len(raw) > 400 or not re.fullmatch(r"[1-9][0-9]{0,9}(?:,[1-9][0-9]{0,9}){0,31}", raw):
        return ()
    ids = tuple(map(int, raw.split(",")))
    if len(set(ids)) != len(ids) or any(i > 2_147_483_647 for i in ids):
        return ()
    return ids


def utc_window(hours: int, now: datetime | None = None) -> tuple[datetime, datetime]:
    if type(hours) is not int or hours not in (4, 6):
        raise ValueError("Invalid metrics window")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    end = now.astimezone(timezone.utc).replace(tzinfo=None)
    return end - timedelta(hours=hours), end


def dispatch_intervals(start: datetime, end: datetime) -> tuple[tuple[datetime, datetime], ...]:
    """The database's UTC-naive rolling interval and its exact subintervals."""
    if start.tzinfo is not None or end.tzinfo is not None:
        raise ValueError("Database window must be UTC-naive")
    duration = end - start
    if duration not in (timedelta(hours=4), timedelta(hours=6)):
        raise ValueError("Invalid dispatch window")
    hours = duration // timedelta(hours=1)
    return tuple(
        (start + timedelta(hours=i), start + timedelta(hours=i+1)) for i in range(hours)
    )


def dispatch_statement(ids: tuple[int, ...], start: datetime, end: datetime):
    """Coverage and all counts share one SQL statement and one filtered scan."""
    covered = select(func.count()).select_from(Campaign).where(Campaign.id.in_(ids)).scalar_subquery()
    provider_id = func.trim(func.replace(func.replace(func.replace(EmailLog.message_id, "\t", ""), "\n", ""), "\r", ""))
    counts = [
        func.count(case((and_(EmailLog.sent_at >= a, EmailLog.sent_at < b), 1))).label(f"hour_{i}")
        for i, (a, b) in enumerate(dispatch_intervals(start, end))
    ]
    return select(covered.label("covered"), func.count().label("dispatches"), *counts).select_from(EmailLog).where(
        EmailLog.campaign_id.in_(ids), EmailLog.sent_at >= start, EmailLog.sent_at < end,
        EmailLog.message_id.is_not(None), provider_id != "",
    )


def dispatch_series(start: datetime, end: datetime, total: int, counts: list[int]) -> list[dict]:
    """Expose logged-at clock buckets only, never provider metadata or IDs."""
    windows = dispatch_intervals(start, end)
    if (len(counts) != len(windows) or type(total) is not int or total < 0
            or any(type(n) is not int or n < 0 for n in counts) or sum(counts) != total):
        raise ValueError("Inconsistent dispatch aggregate")
    return [
        {"start": a.isoformat() + "Z", "end": b.isoformat() + "Z", "value": n}
        for (a, b), n in zip(windows, counts)
    ]
