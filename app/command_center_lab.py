"""Read-only, daily Profilfoto-Lab adapter. No data writes or CRM/Quickly changes."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import base64
import json
import re

# RPC bounds are rolling, not local dates: near the end of a 25-hour
# Berlin day, even eight 24-hour days can omit part of the earliest day.
LAB_RPC_LOOKBACK_DAYS = 9
LAB_RPC_ROW_CAP = 1000
_MAX_CLICKS_PER_ROW = 1_000_000_000
_BERLIN = ZoneInfo("Europe/Berlin")


def is_publishable_key(key: str) -> bool:
    if key.startswith("sb_publishable_"):
        return bool(re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key))
    try:
        parts = key.split(".")
        if len(parts) != 3:
            return False
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("role") == "anon"
    except (ValueError, AttributeError, TypeError):
        return False


def rpc_endpoint(url: str) -> str:
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co/?", url):
        raise ValueError("Invalid Lab endpoint")
    return url.rstrip("/") + "/rest/v1/rpc/lab_clicks_daily"


def require_complete_lab_page(rows: object, content_range: str | None) -> None:
    """Refuse HTTP pagination or an unknown count rather than infer a zero.

    The RPC separately caps its SQL output at 2000 groups, strictly above
    our own cap, so an accepted exact single page cannot hit the SQL limit.
    """
    if not isinstance(rows, list) or len(rows) > LAB_RPC_ROW_CAP:
        raise ValueError("Invalid aggregate response")
    expected = f"0-{len(rows) - 1}/{len(rows)}" if rows else "*/0"
    if content_range != expected:
        raise ValueError("Incomplete aggregate response")


def summarize_recent_clicks(rows: object, now: datetime | None = None) -> dict:
    if not isinstance(rows, list) or len(rows) > LAB_RPC_ROW_CAP:
        raise ValueError("Invalid aggregate response")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    today = now.astimezone(_BERLIN).date()
    start = today - timedelta(days=7)
    closed_days = [start + timedelta(days=offset) for offset in range(7)]
    observed = {}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid aggregate row")
        day = date.fromisoformat(row["day"])
        if day.isoformat() != row["day"]:
            raise ValueError("Invalid aggregate date")
        utm, clicks = row["is_utm"], row["clicks"]
        if type(utm) is not bool or type(clicks) is not int or not 0 <= clicks <= _MAX_CLICKS_PER_ROW:
            raise ValueError("Invalid aggregate row")
        dimensions = tuple(row[k] for k in ("source", "medium", "campaign"))
        if any(v is not None and not isinstance(v, str) for v in dimensions):
            raise ValueError("Invalid aggregate dimensions")
        key = (day, utm, *dimensions)
        if key in seen:
            raise ValueError("Duplicate aggregate dimension")
        seen.add(key)
        # No day row is not evidence that the source recorded zero clicks.
        # With a complete RPC result, a non-UTM-only observed day does prove
        # zero for the UTM cohort under this RPC's definition.
        if start <= day < today:
            observed[day] = observed.get(day, 0) + (clicks if utm else 0)
    return {
        "status": "fresh" if len(observed) == 7 else "partial",
        "value": sum(observed.values()) if len(observed) == 7 else None,
        "covered_days": len(observed),
        "start": start.isoformat(),
        "end": (today - timedelta(days=1)).isoformat(),
        "source": "Profilfoto-Lab",
        "series": {
            "utm_closed_days": [{"date": day.isoformat(), "value": observed.get(day)} for day in closed_days],
        },
    }
