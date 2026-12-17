"""Read-only CRM current snapshot. Never infer events from current state."""
from datetime import datetime, timezone
import re


def crm_summary_endpoint(url: str) -> str:
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co/?", url):
        raise ValueError("Invalid CRM endpoint")
    return url.rstrip("/") + "/rest/v1/rpc/profilfoto_lab_get_deal_summary"


def parse_crm_snapshot(rows: object, read_at: datetime | None = None) -> dict:
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("Invalid CRM aggregate response")
    date = read_at or datetime.now(timezone.utc)
    if date.tzinfo is None or date.utcoffset() is None:
        raise ValueError("Timezone-aware read time required")
    result = {}
    for key in ("open_count", "won_count"):
        value = rows[0][key]
        if type(value) is not int or not 0 <= value <= 2_147_483_647:
            raise ValueError("Invalid CRM count")
        result[key] = value
    return {
        "status": "fresh", "scope": "snapshot", "metrics": result,
        "read_at": date.astimezone(timezone.utc).isoformat(),
    }
