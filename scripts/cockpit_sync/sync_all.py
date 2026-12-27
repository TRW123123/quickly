"""CLI orchestrator for Cockpit Sync (`cockpit.*` on VM-Postgres `claw-pg`).

Usage:
    python -m scripts.cockpit_sync.sync_all --dry-run
    python -m scripts.cockpit_sync.sync_all --only retention --dry-run
    python -m scripts.cockpit_sync.sync_all --apply-schema
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

# Allow direct execution via `python scripts/cockpit_sync/sync_all.py`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.cockpit_sync.common import (
    CockpitPostgresWriter,
    GapRecord,
    SyncConfig,
    SyncResult,
)
from scripts.cockpit_sync.sync_outreach import collect_outreach
from scripts.cockpit_sync.sync_retention import collect_retention
from scripts.cockpit_sync.sync_revenue import collect_revenue
from scripts.cockpit_sync.sync_seo import collect_seo

log = logging.getLogger("cockpit_sync")

VALID_AREAS = ("retention", "seo", "outreach", "revenue", "gaps")


def run_sync(
    config: SyncConfig,
    only: Optional[str] = None,
    dry_run: bool = False,
    apply_schema: bool = False,
) -> dict[str, Any]:
    """Run selected sync areas, collect gaps, and optionally write to Postgres."""
    if only and only not in VALID_AREAS:
        raise ValueError(f"Ungueltiger --only Bereich: {only}. Erlaubt: {VALID_AREAS}")

    areas_to_run = (
        ["retention", "seo", "outreach", "revenue"]
        if only in (None, "gaps")
        else [only]
    )

    results: dict[str, SyncResult] = {}
    all_gaps: list[GapRecord] = []

    collectors = {
        "retention": collect_retention,
        "seo": collect_seo,
        "outreach": collect_outreach,
        "revenue": collect_revenue,
    }

    for area in areas_to_run:
        res = collectors[area](config)
        results[area] = res
        all_gaps.extend(res.gaps)

    # Deduplicate gaps by (area, metric)
    gap_map: dict[tuple[str, str], GapRecord] = {}
    for g in all_gaps:
        gap_map[(g.area, g.metric)] = g
    unique_gaps = list(gap_map.values())

    written: dict[str, int] = {}
    errors: list[str] = []
    if not dry_run:
        if not config.pg_dsn:
            err_msg = "COCKPIT_DATABASE_URL / DATABASE_URL nicht gesetzt — Schreibvorgang fehlgeschlagen"
            log.error(err_msg)
            errors.append(err_msg)
            unique_gaps.append(
                GapRecord(
                    area="system",
                    metric="cockpit_pg_dsn",
                    reason=err_msg,
                    action="Postgres-DSN fuer claw-pg setzen oder --dry-run nutzen",
                    severity="high",
                )
            )
        else:
            try:
                writer = CockpitPostgresWriter(config.pg_dsn)
                if apply_schema:
                    writer.apply_schema()
                if only != "gaps":
                    if "retention" in results:
                        p_cnt, s_cnt = writer.upsert_content_pieces_and_snapshots(
                            results["retention"].records.get("content_pieces", []),
                            results["retention"].records.get("content_snapshots", []),
                        )
                        written["content_pieces"] = p_cnt
                        written["content_snapshots"] = s_cnt
                        ret_gap_metrics = {g.metric for g in results["retention"].gaps}
                        resolved_ret = [
                            ("retention", m)
                            for m in (
                                "claw_yt_video_stats",
                                "claw_reel_posts",
                                "claw_autohaus_reels",
                                "claw_kiauto_reels",
                                "claw_kikarte_reels",
                                "claw_pratik_reels",
                                "claw_seo_geo_reel_stats",
                            )
                            if m not in ret_gap_metrics
                        ]
                        if resolved_ret:
                            writer.delete_data_gaps(resolved_ret)
                    if "seo" in results:
                        written["seo_daily"] = writer.upsert_seo_daily(
                            results["seo"].records.get("seo_daily", [])
                        )
                        written["seo_keywords"] = writer.upsert_seo_keywords(
                            results["seo"].records.get("seo_keywords", [])
                        )
                        written["seo_pages"] = writer.upsert_seo_pages(
                            results["seo"].records.get("seo_pages", [])
                        )
                        seo_gap_metrics = {g.metric for g in results["seo"].gaps}
                        resolved_seo = [
                            ("seo", m)
                            for m in (
                                "gsc_daily_summary",
                                "gsc_url_index_status",
                                "bing_geo_citations",
                            )
                            if m not in seo_gap_metrics
                        ]
                        if resolved_seo:
                            writer.delete_data_gaps(resolved_seo)
                    if "outreach" in results:
                        written["outreach_daily"] = writer.upsert_outreach_daily(
                            results["outreach"].records.get("outreach_daily", [])
                        )
                        outreach_gap_metrics = {g.metric for g in results["outreach"].gaps}
                        if "quickly_pg_outreach" not in outreach_gap_metrics:
                            writer.delete_data_gaps([("outreach", "quickly_pg_outreach")])
                    if "revenue" in results:
                        written["revenue_events"] = writer.upsert_revenue_events(
                            results["revenue"].records.get("revenue_events", [])
                        )
                written["data_gaps"] = writer.upsert_data_gaps(unique_gaps)
            except Exception as exc:
                err_msg = f"Postgres-Schreib-/Verbindungsfehler: {type(exc).__name__}: {exc}"
                log.exception(err_msg)
                errors.append(err_msg)

    summary = {
        "dry_run": dry_run,
        "only": only or "all",
        "areas": {name: r.counts for name, r in results.items()},
        "gaps_count": len(unique_gaps),
        "gaps": [
            {
                "area": g.area,
                "metric": g.metric,
                "severity": g.severity,
                "reason": g.reason,
                "action": g.action,
            }
            for g in unique_gaps
        ],
        "written": written,
        "errors": errors,
    }
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Idempotenter Sync fuer das zentrale Cockpit-Schema (cockpit.* auf claw-pg)."
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Nur einlesen, normalisieren und Luecken melden — nichts in Postgres schreiben.",
    )
    p.add_argument(
        "--only",
        choices=VALID_AREAS,
        default=None,
        help="Nur einen Teilbereich ausfuehren (retention|seo|outreach|revenue|gaps).",
    )
    p.add_argument(
        "--apply-schema",
        action="store_true",
        help="Vor dem Sync sql/cockpit_schema.sql idempotent ausfuehren.",
    )
    p.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Ergebnis als kompaktes JSON auf stdout ausgeben.",
    )
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    config = SyncConfig.from_env()
    summary = run_sync(
        config,
        only=args.only,
        dry_run=args.dry_run,
        apply_schema=args.apply_schema,
    )
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        mode = "DRY-RUN" if summary["dry_run"] else "LIVE"
        print(f"=== Cockpit Sync [{mode}] (only={summary['only']}) ===")
        for area, counts in summary["areas"].items():
            parts = ", ".join(f"{k}={v}" for k, v in counts.items())
            print(f"  [{area}] {parts}")
        print(f"  [data_gaps] {summary['gaps_count']} erkannt")
        for g in summary["gaps"]:
            print(f"    - ({g['severity']}) {g['area']}.{g['metric']}: {g['reason']}")
        if summary["written"]:
            w_parts = ", ".join(f"{k}={v}" for k, v in summary["written"].items())
            print(f"  [written] {w_parts}")
        if summary.get("errors"):
            for err in summary["errors"]:
                print(f"  [ERROR] {err}", file=sys.stderr)
    return 1 if summary.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
