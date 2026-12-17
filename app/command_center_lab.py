"""Read-only, daily Profilfoto-Lab adapter. No data writes or CRM/Quickly changes."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import base64
import json
import re

_MAX_ROWS = 1000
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


def summarize_recent_clicks(rows: object, now: datetime | None = None) -> dict:
    if not isinstance(rows, list) or len(rows) > _MAX_ROWS:
        raise ValueError("Invalid aggregate response")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    today = now.astimezone(_BERLIN).date()
    start = today - timedelta(days=7)
    observed = {}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid aggregate row")
        day = date.fromisoformat(row["day"])
        if day >= today or day < start:
            continue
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
        observed[day] = observed.get(day, 0) + (clicks if utm else 0)
    return {
        "status": "fresh" if len(observed) == 7 else "partial",
        "value": sum(observed.values()) if len(observed) == 7 else None,
        "covered_days": len(observed),
        "start": start.isoformat(),
        "end": (today - timedelta(days=1)).isoformat(),
        "source": "Profilfoto-Lab",
    }
