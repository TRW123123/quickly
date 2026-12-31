"""Import a desktop-exported JSON (or .json.gz) payload into `cockpit.*` on `claw-pg`.

Designed to run inside the `quickly` container on the VM where `DATABASE_URL`
is already present in the environment (zero secrets transferred over the wire).

Usage:
    python -m scripts.cockpit_sync.import_desktop_payload /tmp/cockpit-desktop.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.cockpit_sync.common import CockpitPostgresWriter, SyncConfig
from scripts.cockpit_sync.store import upsert_store_payload


def load_payload(path: Path) -> dict[str, Any]:
    """Load a plain JSON or gzip-compressed JSON desktop export payload."""
    if path.suffix.lower() == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Desktop-Payload muss ein JSON-Objekt sein")
    return data


def import_payload(payload: dict[str, Any], pg_dsn: str) -> dict[str, int]:
    """Upsert all present desktop record groups idempotently via CockpitPostgresWriter."""
    writer = CockpitPostgresWriter(pg_dsn)
    written: dict[str, int] = {}

    pieces = payload.get("content_pieces") or []
    snaps = payload.get("content_snapshots") or []
    if pieces or snaps:
        p_cnt, s_cnt = writer.upsert_content_pieces_and_snapshots(pieces, snaps)
        written["content_pieces"] = p_cnt
        written["content_snapshots"] = s_cnt

    seo_daily = payload.get("seo_daily") or []
    if seo_daily:
        written["seo_daily"] = writer.upsert_seo_daily(seo_daily)

    seo_keywords = payload.get("seo_keywords") or []
    if seo_keywords:
        written["seo_keywords"] = writer.upsert_seo_keywords(seo_keywords)

    seo_pages = payload.get("seo_pages") or []
    if seo_pages:
        written["seo_pages"] = writer.upsert_seo_pages(seo_pages)

    outreach_daily = payload.get("outreach_daily") or []
    if outreach_daily:
        written["outreach_daily"] = writer.upsert_outreach_daily(outreach_daily)

    revenue_events = payload.get("revenue_events") or []
    if revenue_events:
        written["revenue_events"] = writer.upsert_revenue_events(revenue_events)

    written.update(upsert_store_payload(pg_dsn, payload))

    resolved_gaps = payload.get("resolved_gaps") or []
    if resolved_gaps:
        pairs = [
            (item["area"], item["metric"])
            for item in resolved_gaps
            if isinstance(item, dict) and item.get("area") and item.get("metric")
        ]
        if pairs:
            written["resolved_gaps"] = writer.delete_data_gaps(pairs)

    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Importiert ein Desktop-Export-JSON (.json/.json.gz) idempotent in cockpit.*"
    )
    parser.add_argument("payload_path", type=Path, help="Pfad zur JSON- oder JSON.GZ-Datei")
    parser.add_argument(
        "--delete-after",
        action="store_true",
        help="Payload-Datei nach erfolgreichem Import loeschen.",
    )
    args = parser.parse_args(argv)

    config = SyncConfig.from_env()
    if not config.pg_dsn:
        print("FEHLER: COCKPIT_DATABASE_URL / DATABASE_URL nicht gesetzt", file=sys.stderr)
        return 2

    payload = load_payload(args.payload_path)
    written = import_payload(payload, config.pg_dsn)
    if args.delete_after:
        try:
            args.payload_path.unlink(missing_ok=True)
        except OSError:
            pass

    print(json.dumps({"status": "ok", "written": written}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
