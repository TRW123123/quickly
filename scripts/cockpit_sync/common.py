"""Shared configuration, normalization helpers, and fail-soft DB/HTTP clients."""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import httpx

log = logging.getLogger("cockpit_sync")

DEFAULT_CLAUDE_DIR = Path(os.getenv("COCKPIT_CLAUDE_DIR", r"C:\Users\User\Claude"))
DEFAULT_PROJECTS_DIR = Path(os.getenv("COCKPIT_PROJECTS_DIR", r"C:\Users\User\Projects"))
DEFAULT_SKILLS_DIR = Path(
    os.getenv("COCKPIT_SKILLS_DIR", r"C:\Users\User\.claude\skills")
)
REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_SQL_PATH = REPO_ROOT / "sql" / "cockpit_schema.sql"


@dataclass
class SyncConfig:
    """Runtime paths and optional connection strings (all fail-soft)."""

    pg_dsn: Optional[str] = None
    nb_supabase_url: Optional[str] = None
    nb_supabase_key: Optional[str] = None
    pf_supabase_url: Optional[str] = None
    pf_supabase_key: Optional[str] = None
    stripe_secret_key: Optional[str] = None
    stripe_api_base: str = "https://api.stripe.com"
    claude_dir: Path = DEFAULT_CLAUDE_DIR
    projects_dir: Path = DEFAULT_PROJECTS_DIR
    skills_dir: Path = DEFAULT_SKILLS_DIR
    http_timeout_s: float = 10.0
    fetch_live_sitemaps: bool = True

    @classmethod
    def from_env(cls) -> "SyncConfig":
        pg_dsn = (
            os.getenv("COCKPIT_DATABASE_URL")
            or os.getenv("DATABASE_URL")
            or None
        )
        if pg_dsn:
            pg_dsn = pg_dsn.replace("postgresql+asyncpg://", "postgresql://", 1)
            pg_dsn = pg_dsn.replace("postgres://", "postgresql://", 1)

        nb_url = (
            os.getenv("CRM_SUPABASE_URL")
            or os.getenv("NANOBANANA_SUPABASE_URL")
            or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
            or None
        )
        nb_key = (
            os.getenv("CRM_SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("CRM_SUPABASE_KEY")
            or os.getenv("NANOBANANA_SUPABASE_KEY")
            or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
            or None
        )
        pf_url = (
            os.getenv("PFAPP_SUPABASE_URL")
            or os.getenv("NEXT_PUBLIC_PFAPP_SUPABASE_URL")
            or None
        )
        pf_key = (
            os.getenv("PFAPP_SUPABASE_KEY")
            or os.getenv("PFAPP_SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("NEXT_PUBLIC_PFAPP_SUPABASE_ANON_KEY")
            or None
        )
        stripe_key = (
            os.getenv("STRIPE_READONLY_KEY")
            or os.getenv("STRIPE_SECRET_KEY")
            or os.getenv("STRIPE_API_KEY")
            or None
        )
        return cls(
            pg_dsn=pg_dsn,
            nb_supabase_url=nb_url.rstrip("/") if nb_url else None,
            nb_supabase_key=nb_key,
            pf_supabase_url=pf_url.rstrip("/") if pf_url else None,
            pf_supabase_key=pf_key,
            stripe_secret_key=stripe_key,
            stripe_api_base=os.getenv("STRIPE_API_BASE", "https://api.stripe.com").rstrip("/"),
            claude_dir=Path(os.getenv("COCKPIT_CLAUDE_DIR", str(DEFAULT_CLAUDE_DIR))),
            projects_dir=Path(
                os.getenv("COCKPIT_PROJECTS_DIR", str(DEFAULT_PROJECTS_DIR))
            ),
            skills_dir=Path(os.getenv("COCKPIT_SKILLS_DIR", str(DEFAULT_SKILLS_DIR))),
        )


@dataclass
class GapRecord:
    area: str
    metric: str
    reason: str
    action: str
    severity: str = "medium"
    detected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class SyncResult:
    area: str
    records: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    gaps: list[GapRecord] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def add_gap(
        self,
        metric: str,
        reason: str,
        action: str,
        severity: str = "medium",
        area: Optional[str] = None,
    ) -> None:
        self.gaps.append(
            GapRecord(
                area=area or self.area,
                metric=metric,
                reason=reason,
                action=action,
                severity=severity,
            )
        )


# ── Type & Date Parsers ──────────────────────────────────────────────────────


def safe_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        return int(round(float(str(val).strip().replace(",", "."))))
    except (ValueError, TypeError):
        return default


def safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return float(val)
    try:
        return float(str(val).strip().replace(",", ".").replace("%", ""))
    except (ValueError, TypeError):
        return default


def parse_date(val: Any) -> Optional[date]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    # ISO date or datetime prefix
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    # German DD.MM.YYYY
    m = re.match(r"^(\d{2})\.(\d{2})\.(\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def parse_timestamp(val: Any) -> Optional[datetime]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=timezone.utc)
    s = str(val).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        d = parse_date(s)
        if d:
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        return None


def parse_search_volume(raw: Any) -> tuple[Optional[int], Optional[str]]:
    """Parse Keyword Planner volume strings like '10-100', '1K-10K', '1.000', '500'.

    Returns (midpoint_int, raw_string_or_none).
    """
    if raw is None:
        return None, None
    s = str(raw).strip()
    if not s:
        return None, None

    def _parse_num(token: str) -> Optional[float]:
        t = token.strip().upper().replace(" ", "")
        mult = 1.0
        if t.endswith("M") or t.endswith("MIO"):
            mult = 1_000_000.0
            t = re.sub(r"(MIO|M)$", "", t)
        elif t.endswith("K") or t.endswith("TSD"):
            mult = 1_000.0
            t = re.sub(r"(TSD|K)$", "", t)
        # Strip thousands dots if formatted like 1.000 or 10.000
        if re.match(r"^\d{1,3}(\.\d{3})+$", t):
            t = t.replace(".", "")
        else:
            t = t.replace(",", ".")
        try:
            return float(t) * mult
        except ValueError:
            return None

    # Range: "10-100", "100 – 1K", "1K-10K"
    parts = re.split(r"\s*[-–—]\s*", s)
    if len(parts) == 2:
        lo = _parse_num(parts[0])
        hi = _parse_num(parts[1])
        if lo is not None and hi is not None:
            return int(round((lo + hi) / 2.0)), s
    single = _parse_num(s)
    if single is not None:
        return int(round(single)), s
    return None, s


# ── Retention & Piece-Key Normalization ──────────────────────────────────────

_PLATFORM_ALIASES: dict[str, str] = {
    "ig": "ig",
    "instagram": "ig",
    "insta": "ig",
    "tt": "tt",
    "tiktok": "tt",
    "yt": "yt",
    "youtube": "yt",
    "shorts": "yt",
    "fb": "fb",
    "facebook": "fb",
}

_LANG_SUFFIX_RE = re.compile(r"(?:^|[-_])(EN|TR|DE|ES|FR)(?:$|[-_])", re.IGNORECASE)
_PIECE_KEY_RE = re.compile(r"\b([A-Za-z]{2,6})[-_]?(\d{2,4})\b")


def normalize_platform(raw: Any) -> Optional[str]:
    if not raw:
        return None
    key = str(raw).strip().lower()
    return _PLATFORM_ALIASES.get(key)


def normalize_piece_key(raw_stueck: Any, fallback_id: Any = None) -> tuple[str, str]:
    """Normalize a raw piece identifier into `(piece_key, lang)`.

    Examples:
        'KIA-093-FILM-IG'       -> ('KIA-093', 'de')
        'PFS-061-Chefin-FILM-TT'-> ('PFS-061', 'de')
        'PFS040-Slideshow'      -> ('PFS-040', 'de')
        'PFS-024-Derya-EN'      -> ('PFS-024', 'en')
        'KIA-058-TR'            -> ('KIA-058', 'tr')
        'AHV-104'               -> ('AHV-104', 'de')
    """
    text = str(raw_stueck or "").strip()
    if not text and fallback_id is not None:
        text = str(fallback_id).strip()
    if not text:
        return "UNKNOWN", "de"

    lang = "de"
    # Detect explicit language token (avoid matching platform tokens IG/TT/YT/FB)
    upper = text.upper()
    tokens = re.split(r"[-_\s/]+", upper)
    for tok in reversed(tokens):
        if tok in ("EN", "TR", "ES", "FR"):
            lang = tok.lower()
            break
        if tok == "DE":
            lang = "de"
            break

    m = _PIECE_KEY_RE.search(text)
    if m:
        prefix = m.group(1).upper()
        num = m.group(2)
        return f"{prefix}-{num}", lang

    # Fallback: strip trailing platform/format markers and normalize slug
    cleaned = re.sub(
        r"[-_](?:FILM|SLIDESHOW|SLIDE|REEL|SHORT|IG|TT|YT|FB|EN|TR|DE)+$",
        "",
        upper,
    )
    cleaned = re.sub(r"[^A-Z0-9]+", "-", cleaned).strip("-")
    return (cleaned or "UNKNOWN"), lang


def normalize_window_label(
    raw_window: Any = None, alter_h: Optional[float] = None
) -> str:
    """Map heterogeneous measurement windows ('tag3', 'tag7', alter_h) to standard labels."""
    if raw_window:
        w = str(raw_window).strip().lower()
        if w in ("24h", "tag1", "1d", "d1"):
            return "24h"
        if w in ("72h", "tag3", "3d", "d3"):
            return "72h"
        if w in ("7d", "tag7", "d7", "1w"):
            return "7d"
        if w in ("28d", "tag28", "d28", "30d", "4w"):
            return "28d"
        if w == "latest":
            return "latest"
    if alter_h is not None:
        if alter_h <= 48:
            return "24h"
        if alter_h <= 120:
            return "72h"
        if alter_h <= 240:
            return "7d"
        if alter_h <= 720:
            return "28d"
    return "latest"


def normalize_curve_20(raw_curve: Any) -> Optional[list[float]]:
    """Resample any numeric retention curve (e.g. 100-pt YT or 18/20-pt OCR) to 20 points (0..100).

    - Accepts list of floats/ints, list of dicts (`audienceWatchRatio`, `w`, `pct`, `y`, `value`),
      or NanoBanana YT dict envelopes like `{"art": "audienceWatchRatio", "punkte": [{"w": ...}]}`.
    - Detects 0..1 ratio scale (typical for YouTube `audienceWatchRatio`) and scales ×100.
    - Linearly interpolates onto 20 evenly spaced grid points across [0%, 100%].
    - Values are rounded to 2 decimals and clamped to [0.0, 200.0] (allowing >100% replay spikes).
    """
    if not raw_curve:
        return None
    if isinstance(raw_curve, str):
        try:
            raw_curve = json.loads(raw_curve)
        except ValueError:
            return None

    is_ratio_hint = False
    if isinstance(raw_curve, dict):
        is_ratio_hint = str(raw_curve.get("art") or "").lower() in (
            "audiencewatchratio",
            "watchratio",
        )
        raw_curve = (
            raw_curve.get("punkte")
            or raw_curve.get("points")
            or raw_curve.get("values")
            or raw_curve.get("curve")
        )

    if not isinstance(raw_curve, (list, tuple)) or len(raw_curve) < 2:
        return None

    vals: list[float] = []
    for item in raw_curve:
        if isinstance(item, dict):
            v = None
            for k in (
                "audienceWatchRatio",
                "watchRatio",
                "w",
                "pct",
                "value",
                "y",
                "retention",
            ):
                if k in item and item[k] is not None:
                    v = safe_float(item[k])
                    break
            if v is not None:
                vals.append(v)
        else:
            v = safe_float(item)
            if v is not None:
                vals.append(v)

    if len(vals) < 2:
        return None

    # Auto-detect 0..1 ratio scale (e.g. YouTube Analytics API audienceWatchRatio)
    max_val = max(vals)
    if (is_ratio_hint and 0.0 < max_val <= 5.0) or (0.0 < max_val <= 2.0):
        vals = [v * 100.0 for v in vals]

    n = len(vals)
    if n == 20:
        return [round(max(0.0, min(200.0, v)), 2) for v in vals]

    out: list[float] = []
    for i in range(20):
        pos = (i / 19.0) * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        frac = pos - lo
        interp = vals[lo] * (1.0 - frac) + vals[hi] * frac
        out.append(round(max(0.0, min(200.0, interp)), 2))
    return out


def compute_retention_metrics(
    curve_20: Optional[Sequence[float]],
    duration_s: Optional[float] = None,
    explicit_ret_3s: Optional[float] = None,
    explicit_completion: Optional[float] = None,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Compute `(ret_3s_pct, ret_50_pct, completion_rate)` from `curve_20` + optional overrides."""
    ret_3s = safe_float(explicit_ret_3s)
    ret_50: Optional[float] = None
    completion = safe_float(explicit_completion)

    if curve_20 and len(curve_20) == 20:
        # 50% midpoint: average of indices 9 and 10 (47.4% and 52.6%)
        ret_50 = round((float(curve_20[9]) + float(curve_20[10])) / 2.0, 2)

        if ret_3s is None:
            if duration_s and duration_s > 0:
                frac = min(1.0, max(0.0, 3.0 / float(duration_s)))
                pos = frac * 19.0
                lo = int(pos)
                hi = min(lo + 1, 19)
                rem = pos - lo
                ret_3s = round(
                    float(curve_20[lo]) * (1.0 - rem) + float(curve_20[hi]) * rem, 2
                )
            else:
                # Default heuristic when duration unknown: ~10% into a ~30s short (index 2)
                ret_3s = round(float(curve_20[2]), 2)

        if completion is None:
            completion = round(float(curve_20[-1]), 2)

    return ret_3s, ret_50, completion


# ── Fail-Soft Supabase REST Client ───────────────────────────────────────────


class SupabaseRestClient:
    """Minimal synchronous PostgREST client that never raises on network/auth errors."""

    def __init__(self, url: Optional[str], key: Optional[str], timeout_s: float = 10.0):
        self.url = url.rstrip("/") if url else None
        self.key = key
        self.timeout_s = timeout_s

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key)

    def fetch_table(
        self,
        table: str,
        schema: str = "public",
        select: str = "*",
        params: Optional[dict[str, str]] = None,
        limit: Optional[int] = 5000,
    ) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
        if not self.configured:
            return None, "Supabase URL/Key nicht konfiguriert"
        endpoint = f"{self.url}/rest/v1/{table}"
        base_headers = {
            "apikey": self.key or "",
            "Authorization": f"Bearer {self.key}",
            "Accept-Profile": schema,
            "Accept": "application/json",
        }
        query = {"select": select}
        if params:
            query.update(params)
        max_rows = 200_000 if (limit is None or limit <= 0) else limit
        page_size = min(1000, max(1, max_rows))
        collected: list[dict[str, Any]] = []
        offset = 0
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                while offset < max_rows:
                    end = min(max_rows - 1, offset + page_size - 1)
                    headers = {**base_headers, "Range": f"{offset}-{end}"}
                    resp = client.get(endpoint, headers=headers, params=query)
                    if resp.status_code == 416 and collected:
                        break
                    if resp.status_code >= 400:
                        return None, f"HTTP {resp.status_code} fuer {schema}.{table}"
                    data = resp.json()
                    if not isinstance(data, list):
                        return None, f"Unerwartetes Antwortformat fuer {schema}.{table}"
                    collected.extend(data)
                    if len(data) < page_size:
                        break
                    offset += len(data)
            return collected, None
        except Exception as exc:  # noqa: BLE001
            return None, f"Netzwerk-/Clientfehler fuer {schema}.{table}: {exc}"


# ── Idempotent Postgres Writer ───────────────────────────────────────────────


class CockpitPostgresWriter:
    """Writes normalized records idempotently into `cockpit.*` on `claw-pg`."""

    def __init__(self, dsn: str):
        self.dsn = dsn

    def _connect(self):
        import psycopg2

        return psycopg2.connect(self.dsn)

    def apply_schema(self, schema_path: Path = SCHEMA_SQL_PATH) -> None:
        sql = schema_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
            conn.commit()

    def upsert_content_pieces_and_snapshots(
        self,
        pieces: Iterable[dict[str, Any]],
        snapshots: Iterable[dict[str, Any]],
    ) -> tuple[int, int]:
        import psycopg2.extras

        piece_list = list(pieces)
        snap_list = list(snapshots)
        piece_id_map: dict[tuple[str, str, str], int] = {}
        pieces_written = 0
        snaps_written = 0

        with self._connect() as conn:
            with conn.cursor() as cur:
                for p in piece_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.content_pieces (
                            piece_key, brand, platform, lang, hook_type, script_text,
                            published_at, external_id, source_url, account_handle,
                            raw_stueck, source_system, metadata, updated_at
                        ) VALUES (
                            %(piece_key)s, %(brand)s, %(platform)s, %(lang)s, %(hook_type)s,
                            %(script_text)s, %(published_at)s, %(external_id)s, %(source_url)s,
                            %(account_handle)s, %(raw_stueck)s, %(source_system)s,
                            %(metadata)s::jsonb, NOW()
                        )
                        ON CONFLICT (piece_key, platform, lang) DO UPDATE SET
                            brand = COALESCE(EXCLUDED.brand, cockpit.content_pieces.brand),
                            hook_type = COALESCE(EXCLUDED.hook_type, cockpit.content_pieces.hook_type),
                            script_text = COALESCE(EXCLUDED.script_text, cockpit.content_pieces.script_text),
                            published_at = COALESCE(EXCLUDED.published_at, cockpit.content_pieces.published_at),
                            external_id = COALESCE(EXCLUDED.external_id, cockpit.content_pieces.external_id),
                            source_url = COALESCE(EXCLUDED.source_url, cockpit.content_pieces.source_url),
                            account_handle = COALESCE(EXCLUDED.account_handle, cockpit.content_pieces.account_handle),
                            raw_stueck = COALESCE(EXCLUDED.raw_stueck, cockpit.content_pieces.raw_stueck),
                            source_system = EXCLUDED.source_system,
                            metadata = cockpit.content_pieces.metadata || EXCLUDED.metadata,
                            updated_at = NOW()
                        RETURNING id
                        """,
                        {
                            "piece_key": p["piece_key"],
                            "brand": p["brand"],
                            "platform": p["platform"],
                            "lang": p.get("lang", "de"),
                            "hook_type": p.get("hook_type"),
                            "script_text": p.get("script_text"),
                            "published_at": p.get("published_at"),
                            "external_id": p.get("external_id"),
                            "source_url": p.get("source_url"),
                            "account_handle": p.get("account_handle"),
                            "raw_stueck": p.get("raw_stueck"),
                            "source_system": p.get("source_system"),
                            "metadata": json.dumps(p.get("metadata") or {}),
                        },
                    )
                    pid = cur.fetchone()[0]
                    piece_id_map[(p["piece_key"], p["platform"], p.get("lang", "de"))] = pid
                    pieces_written += 1

                for s in snap_list:
                    key = (s["piece_key"], s["platform"], s.get("lang", "de"))
                    pid = piece_id_map.get(key)
                    if pid is None:
                        continue
                    cur.execute(
                        """
                        INSERT INTO cockpit.content_snapshots (
                            piece_id, piece_key, platform, window_label, measured_at,
                            views, likes, comments, shares, saves, avg_watch_s, duration_s,
                            ret_3s_pct, ret_50_pct, completion_rate, skip_rate, utm_clicks,
                            curve_20, raw_curve, source_system, updated_at
                        ) VALUES (
                            %(piece_id)s, %(piece_key)s, %(platform)s, %(window_label)s,
                            %(measured_at)s, %(views)s, %(likes)s, %(comments)s, %(shares)s,
                            %(saves)s, %(avg_watch_s)s, %(duration_s)s, %(ret_3s_pct)s,
                            %(ret_50_pct)s, %(completion_rate)s, %(skip_rate)s, %(utm_clicks)s,
                            %(curve_20)s::jsonb, %(raw_curve)s::jsonb, %(source_system)s, NOW()
                        )
                        ON CONFLICT (piece_id, window_label) DO UPDATE SET
                            measured_at = GREATEST(cockpit.content_snapshots.measured_at, EXCLUDED.measured_at),
                            views = GREATEST(cockpit.content_snapshots.views, EXCLUDED.views),
                            likes = GREATEST(cockpit.content_snapshots.likes, EXCLUDED.likes),
                            comments = GREATEST(cockpit.content_snapshots.comments, EXCLUDED.comments),
                            shares = GREATEST(cockpit.content_snapshots.shares, EXCLUDED.shares),
                            saves = GREATEST(cockpit.content_snapshots.saves, EXCLUDED.saves),
                            avg_watch_s = COALESCE(EXCLUDED.avg_watch_s, cockpit.content_snapshots.avg_watch_s),
                            duration_s = COALESCE(EXCLUDED.duration_s, cockpit.content_snapshots.duration_s),
                            ret_3s_pct = COALESCE(EXCLUDED.ret_3s_pct, cockpit.content_snapshots.ret_3s_pct),
                            ret_50_pct = COALESCE(EXCLUDED.ret_50_pct, cockpit.content_snapshots.ret_50_pct),
                            completion_rate = COALESCE(EXCLUDED.completion_rate, cockpit.content_snapshots.completion_rate),
                            skip_rate = COALESCE(EXCLUDED.skip_rate, cockpit.content_snapshots.skip_rate),
                            utm_clicks = GREATEST(cockpit.content_snapshots.utm_clicks, EXCLUDED.utm_clicks),
                            curve_20 = COALESCE(EXCLUDED.curve_20, cockpit.content_snapshots.curve_20),
                            raw_curve = COALESCE(EXCLUDED.raw_curve, cockpit.content_snapshots.raw_curve),
                            source_system = EXCLUDED.source_system,
                            updated_at = NOW()
                        """,
                        {
                            "piece_id": pid,
                            "piece_key": s["piece_key"],
                            "platform": s["platform"],
                            "window_label": s["window_label"],
                            "measured_at": s.get("measured_at") or datetime.now(timezone.utc),
                            "views": s.get("views", 0),
                            "likes": s.get("likes", 0),
                            "comments": s.get("comments", 0),
                            "shares": s.get("shares", 0),
                            "saves": s.get("saves", 0),
                            "avg_watch_s": s.get("avg_watch_s"),
                            "duration_s": s.get("duration_s"),
                            "ret_3s_pct": s.get("ret_3s_pct"),
                            "ret_50_pct": s.get("ret_50_pct"),
                            "completion_rate": s.get("completion_rate"),
                            "skip_rate": s.get("skip_rate"),
                            "utm_clicks": s.get("utm_clicks", 0),
                            "curve_20": json.dumps(s["curve_20"]) if s.get("curve_20") is not None else None,
                            "raw_curve": json.dumps(s["raw_curve"]) if s.get("raw_curve") is not None else None,
                            "source_system": s.get("source_system"),
                        },
                    )
                    snaps_written += 1
            conn.commit()
        return pieces_written, snaps_written

    def upsert_seo_daily(self, rows: Iterable[dict[str, Any]]) -> int:
        row_list = list(rows)
        if not row_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for r in row_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.seo_daily (
                            domain, day, clicks, impressions, ctr, avg_position,
                            geo_citations, pages_built, source_system, updated_at
                        ) VALUES (
                            %(domain)s, %(day)s, %(clicks)s, %(impressions)s, %(ctr)s,
                            %(avg_position)s, %(geo_citations)s, %(pages_built)s,
                            %(source_system)s, NOW()
                        )
                        ON CONFLICT (domain, day) DO UPDATE SET
                            clicks = CASE
                                WHEN EXCLUDED.source_system LIKE '%%gsc%%' THEN EXCLUDED.clicks
                                ELSE GREATEST(cockpit.seo_daily.clicks, EXCLUDED.clicks)
                            END,
                            impressions = CASE
                                WHEN EXCLUDED.source_system LIKE '%%gsc%%' THEN EXCLUDED.impressions
                                ELSE GREATEST(cockpit.seo_daily.impressions, EXCLUDED.impressions)
                            END,
                            ctr = CASE
                                WHEN EXCLUDED.source_system LIKE '%%gsc%%' THEN EXCLUDED.ctr
                                ELSE COALESCE(EXCLUDED.ctr, cockpit.seo_daily.ctr)
                            END,
                            avg_position = CASE
                                WHEN EXCLUDED.source_system LIKE '%%gsc%%' THEN EXCLUDED.avg_position
                                ELSE COALESCE(EXCLUDED.avg_position, cockpit.seo_daily.avg_position)
                            END,
                            geo_citations = CASE
                                WHEN EXCLUDED.source_system LIKE '%%bing%%' THEN EXCLUDED.geo_citations
                                ELSE GREATEST(cockpit.seo_daily.geo_citations, EXCLUDED.geo_citations)
                            END,
                            pages_built = CASE
                                WHEN EXCLUDED.pages_built > 0 THEN EXCLUDED.pages_built
                                ELSE cockpit.seo_daily.pages_built
                            END,
                            source_system = EXCLUDED.source_system,
                            updated_at = NOW()
                        """,
                        r,
                    )
            conn.commit()
        return len(row_list)

    def upsert_seo_keywords(self, rows: Iterable[dict[str, Any]]) -> int:
        row_list = list(rows)
        if not row_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for r in row_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.seo_keywords (
                            domain, keyword, avg_monthly_searches, search_volume_range,
                            competition, competition_index, cpc_low, cpc_high,
                            currency, language, geo, source, fetched_at, updated_at
                        ) VALUES (
                            %(domain)s, %(keyword)s, %(avg_monthly_searches)s,
                            %(search_volume_range)s, %(competition)s, %(competition_index)s,
                            %(cpc_low)s, %(cpc_high)s, %(currency)s, %(language)s, %(geo)s,
                            %(source)s, %(fetched_at)s, NOW()
                        )
                        ON CONFLICT (domain, keyword, source) DO UPDATE SET
                            avg_monthly_searches = COALESCE(EXCLUDED.avg_monthly_searches, cockpit.seo_keywords.avg_monthly_searches),
                            search_volume_range = COALESCE(EXCLUDED.search_volume_range, cockpit.seo_keywords.search_volume_range),
                            competition = COALESCE(EXCLUDED.competition, cockpit.seo_keywords.competition),
                            competition_index = COALESCE(EXCLUDED.competition_index, cockpit.seo_keywords.competition_index),
                            cpc_low = COALESCE(EXCLUDED.cpc_low, cockpit.seo_keywords.cpc_low),
                            cpc_high = COALESCE(EXCLUDED.cpc_high, cockpit.seo_keywords.cpc_high),
                            fetched_at = GREATEST(COALESCE(cockpit.seo_keywords.fetched_at, EXCLUDED.fetched_at), EXCLUDED.fetched_at),
                            updated_at = NOW()
                        """,
                        r,
                    )
            conn.commit()
        return len(row_list)

    def upsert_seo_pages(self, rows: Iterable[dict[str, Any]]) -> int:
        row_list = list(rows)
        if not row_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for r in row_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.seo_pages (
                            domain, url, status, clicks_28d, impressions_28d,
                            position_28d, last_crawled, source_system, updated_at
                        ) VALUES (
                            %(domain)s, %(url)s, %(status)s, %(clicks_28d)s,
                            %(impressions_28d)s, %(position_28d)s, %(last_crawled)s,
                            %(source_system)s, NOW()
                        )
                        ON CONFLICT (domain, url) DO UPDATE SET
                            status = COALESCE(EXCLUDED.status, cockpit.seo_pages.status),
                            clicks_28d = EXCLUDED.clicks_28d,
                            impressions_28d = EXCLUDED.impressions_28d,
                            position_28d = COALESCE(EXCLUDED.position_28d, cockpit.seo_pages.position_28d),
                            last_crawled = COALESCE(EXCLUDED.last_crawled, cockpit.seo_pages.last_crawled),
                            source_system = EXCLUDED.source_system,
                            updated_at = NOW()
                        """,
                        r,
                    )
            conn.commit()
        return len(row_list)

    def upsert_outreach_daily(self, rows: Iterable[dict[str, Any]]) -> int:
        row_list = list(rows)
        if not row_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for r in row_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.outreach_daily (
                            channel, campaign_key, day, leads_added, sent, delivered,
                            bounced, replied, positive_replies, crm_converted, deals_won,
                            source_system, updated_at
                        ) VALUES (
                            %(channel)s, %(campaign_key)s, %(day)s, %(leads_added)s,
                            %(sent)s, %(delivered)s, %(bounced)s, %(replied)s,
                            %(positive_replies)s, %(crm_converted)s, %(deals_won)s,
                            %(source_system)s, NOW()
                        )
                        ON CONFLICT (channel, campaign_key, day) DO UPDATE SET
                            leads_added = EXCLUDED.leads_added,
                            sent = EXCLUDED.sent,
                            delivered = EXCLUDED.delivered,
                            bounced = EXCLUDED.bounced,
                            replied = EXCLUDED.replied,
                            positive_replies = EXCLUDED.positive_replies,
                            crm_converted = EXCLUDED.crm_converted,
                            deals_won = EXCLUDED.deals_won,
                            source_system = EXCLUDED.source_system,
                            updated_at = NOW()
                        """,
                        r,
                    )
            conn.commit()
        return len(row_list)

    def upsert_revenue_events(self, rows: Iterable[dict[str, Any]]) -> int:
        row_list = list(rows)
        if not row_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for r in row_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.revenue_events (
                            source, product, day, amount_eur, quantity, status,
                            utm_source, external_id, metadata, updated_at
                        ) VALUES (
                            %(source)s, %(product)s, %(day)s, %(amount_eur)s,
                            %(quantity)s, %(status)s, %(utm_source)s, %(external_id)s,
                            %(metadata)s::jsonb, NOW()
                        )
                        ON CONFLICT (source, external_id) DO UPDATE SET
                            product = EXCLUDED.product,
                            day = EXCLUDED.day,
                            amount_eur = EXCLUDED.amount_eur,
                            quantity = EXCLUDED.quantity,
                            status = EXCLUDED.status,
                            utm_source = COALESCE(EXCLUDED.utm_source, cockpit.revenue_events.utm_source),
                            metadata = cockpit.revenue_events.metadata || EXCLUDED.metadata,
                            updated_at = NOW()
                        """,
                        {
                            **r,
                            "metadata": json.dumps(r.get("metadata") or {}),
                        },
                    )
            conn.commit()
        return len(row_list)

    def upsert_data_gaps(self, gaps: Iterable[GapRecord]) -> int:
        gap_list = list(gaps)
        if not gap_list:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for g in gap_list:
                    cur.execute(
                        """
                        INSERT INTO cockpit.data_gaps (
                            area, metric, reason, action, detected_at, severity
                        ) VALUES (
                            %(area)s, %(metric)s, %(reason)s, %(action)s,
                            %(detected_at)s, %(severity)s
                        )
                        ON CONFLICT (area, metric) DO UPDATE SET
                            reason = EXCLUDED.reason,
                            action = EXCLUDED.action,
                            detected_at = EXCLUDED.detected_at,
                            severity = EXCLUDED.severity
                        """,
                        {
                            "area": g.area,
                            "metric": g.metric,
                            "reason": g.reason,
                            "action": g.action,
                            "detected_at": g.detected_at,
                            "severity": g.severity,
                        },
                    )
            conn.commit()
        return len(gap_list)

    def delete_data_gaps(self, keys: Iterable[tuple[str, str]]) -> int:
        """Remove explicitly resolved `(area, metric)` rows from `cockpit.data_gaps`."""
        key_list = [(str(a), str(m)) for a, m in keys]
        if not key_list:
            return 0
        deleted = 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for area, metric in key_list:
                    cur.execute(
                        "DELETE FROM cockpit.data_gaps WHERE area = %s AND metric = %s",
                        (area, metric),
                    )
                    deleted += cur.rowcount or 0
            conn.commit()
        return deleted
