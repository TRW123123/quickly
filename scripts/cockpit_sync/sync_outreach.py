"""Sync unified Outreach metrics into `cockpit.outreach_daily`.

Sources:
1. Quickly (`quickly.*` in `claw-pg`, when `pg_dsn` is configured)
2. Local `initiativ-apply` daily folders (`Claude/initiativ-apply/work/YYYY-MM-DD/status-sent.json`)
3. Local LinkedIn `send-log.jsonl` (`linkedin-pratik-dm`, `linkedin-meltem-dm`)
4. Local `seo-geo-dm` CSV (`Claude/sessions/seo-geo-test/protokoll.csv`)
5. Local `ki-karte-dm` CSV (`Projects/meine-projekte/ki-automatisieren/ki-karte/ergebnisse/dm-protokoll.csv`)
6. Supabase NanoBanana `claw.lab_outreach_stats` (Instagram/LinkedIn totals)
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from .common import (
    SupabaseRestClient,
    SyncConfig,
    SyncResult,
    parse_date,
    safe_int,
)

POSITIVE_REPLY_CLASSES = frozenset(
    {"positive", "positiv", "warm", "hot", "heiss", "interested", "interessiert", "meeting", "termin"}
)


def _blank_bucket(channel: str, campaign_key: str, day: date, source_system: str) -> dict[str, Any]:
    return {
        "channel": channel,
        "campaign_key": campaign_key,
        "day": day,
        "leads_added": 0,
        "sent": 0,
        "delivered": 0,
        "bounced": 0,
        "replied": 0,
        "positive_replies": 0,
        "crm_converted": 0,
        "deals_won": 0,
        "source_system": source_system,
    }


def parse_linkedin_send_log(path: Path, channel: str) -> list[dict[str, Any]]:
    """Aggregate a LinkedIn `send-log.jsonl` into `outreach_daily` rows."""
    buckets: dict[tuple[str, date], dict[str, Any]] = {}
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            d = parse_date(rec.get("batch") or rec.get("ts"))
            if not d:
                continue
            camp = str(rec.get("segment") or rec.get("opener") or "default").strip() or "default"
            key = (camp, d)
            if key not in buckets:
                buckets[key] = _blank_bucket(channel, camp, d, f"local_{channel}_send_log")
            b = buckets[key]
            b["sent"] += 1
            b["delivered"] += 1
            replied = rec.get("replied")
            reply_cls = str(rec.get("reply_class") or "").strip().lower()
            if replied is True or str(replied).lower() in ("true", "ja", "yes", "1") or reply_cls:
                b["replied"] += 1
                if reply_cls in POSITIVE_REPLY_CLASSES:
                    b["positive_replies"] += 1
    return list(buckets.values())


def parse_initiativ_work_dir(work_dir: Path) -> list[dict[str, Any]]:
    """Aggregate `Claude/initiativ-apply/work/YYYY-MM-DD/status-sent.json` files."""
    buckets: dict[date, dict[str, Any]] = {}
    for day_dir in sorted(work_dir.iterdir()):
        if not day_dir.is_dir():
            continue
        status_file = day_dir / "status-sent.json"
        if not status_file.exists():
            continue
        try:
            items = json.loads(status_file.read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(items, list):
            continue
        fallback_day = parse_date(day_dir.name)
        for item in items:
            if not isinstance(item, dict):
                continue
            d = parse_date(item.get("sende_datum")) or fallback_day
            if not d:
                continue
            if d not in buckets:
                buckets[d] = _blank_bucket("initiativ", "default", d, "local_initiativ_apply")
            b = buckets[d]
            status = str(item.get("status") or "").strip().lower()
            reply_typ = str(item.get("reply_typ") or "").strip().lower()
            if status in ("sent", "gesendet", "ok", "delivered"):
                b["sent"] += 1
                b["delivered"] += 1
            elif "bounce" in status:
                b["sent"] += 1
                b["bounced"] += 1
            if reply_typ:
                b["replied"] += 1
                if reply_typ in POSITIVE_REPLY_CLASSES:
                    b["positive_replies"] += 1
    return list(buckets.values())


def parse_seo_geo_dm_csv(path: Path) -> list[dict[str, Any]]:
    """Aggregate `Claude/sessions/seo-geo-test/protokoll.csv` into `outreach_daily` rows."""
    buckets: dict[tuple[str, date], dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for rec in reader:
            d = parse_date(rec.get("datum"))
            if not d:
                continue
            test_id = (rec.get("test") or "default").strip()
            arm = (rec.get("arm") or "").strip()
            camp = f"{test_id}-{arm}".strip("-") or "default"
            key = (camp, d)
            if key not in buckets:
                buckets[key] = _blank_bucket("seo_geo_dm", camp, d, "local_seo_geo_dm_csv")
            b = buckets[key]
            b["sent"] += 1
            b["delivered"] += 1
            antwort = (rec.get("antwort") or "").strip().lower()
            klasse = (rec.get("klasse") or "").strip().lower()
            gespraech = (rec.get("gespraech") or "").strip().lower()
            auftrag = (rec.get("auftrag") or "").strip().lower()
            if antwort in ("ja", "yes", "1", "true") or klasse:
                b["replied"] += 1
            if klasse in POSITIVE_REPLY_CLASSES or gespraech in ("ja", "yes", "1", "true"):
                b["positive_replies"] += 1
            if auftrag in ("ja", "yes", "1", "true"):
                b["deals_won"] += 1
    return list(buckets.values())


def parse_ki_karte_dm_csv(path: Path) -> list[dict[str, Any]]:
    """Aggregate `ki-karte/ergebnisse/dm-protokoll.csv` into `outreach_daily` rows."""
    buckets: dict[date, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for rec in reader:
            d = parse_date(rec.get("datum"))
            if not d:
                continue
            if d not in buckets:
                buckets[d] = _blank_bucket("ki_karte_dm", "default", d, "local_ki_karte_dm_csv")
            b = buckets[d]
            b["sent"] += 1
            zugestellt = (rec.get("zugestellt") or "").strip().lower()
            if zugestellt in ("ja", "yes", "true", "1", ""):
                b["delivered"] += 1
    return list(buckets.values())


def _fetch_quickly_daily_from_pg(pg_dsn: str) -> tuple[list[dict[str, Any]], str | None]:
    """Query `quickly.*` tables directly in `claw-pg` for daily campaign aggregates."""
    try:
        import psycopg2
    except ImportError as exc:
        return [], f"psycopg2 nicht installiert: {exc}"

    buckets: dict[tuple[str, date], dict[str, Any]] = {}
    try:
        with psycopg2.connect(pg_dsn) as conn:
            with conn.cursor() as cur:
                # Enrolled leads per campaign/day
                cur.execute(
                    """
                    SELECT COALESCE(campaign_id::text, 'unknown') AS camp,
                           DATE(enrolled_at) AS day,
                           COUNT(*) AS leads_cnt
                    FROM quickly.campaign_lead
                    WHERE enrolled_at IS NOT NULL
                    GROUP BY 1, 2
                    """
                )
                for camp, d, cnt in cur.fetchall():
                    if not d:
                        continue
                    key = (f"camp_{camp}", d)
                    if key not in buckets:
                        buckets[key] = _blank_bucket("quickly", f"camp_{camp}", d, "claw_pg_quickly")
                    buckets[key]["leads_added"] += int(cnt)

                # Sent emails per campaign/day
                cur.execute(
                    """
                    SELECT COALESCE(c.id::text, e.campaign_id::text, 'unknown') AS camp,
                           DATE(e.sent_at) AS day,
                           COUNT(*) AS sent_cnt
                    FROM quickly.email_log e
                    LEFT JOIN quickly.campaign c ON c.id = e.campaign_id
                    WHERE e.sent_at IS NOT NULL
                    GROUP BY 1, 2
                    """
                )
                for camp, d, cnt in cur.fetchall():
                    if not d:
                        continue
                    key = (f"camp_{camp}", d)
                    if key not in buckets:
                        buckets[key] = _blank_bucket("quickly", f"camp_{camp}", d, "claw_pg_quickly")
                    buckets[key]["sent"] += int(cnt)
                    buckets[key]["delivered"] += int(cnt)

                # Bounces per campaign/day (`bounce_event` has email + inbox_id, no campaign_id)
                cur.execute(
                    """
                    SELECT COALESCE(matched.campaign_id::text, 'unknown') AS camp,
                           DATE(b.created_at) AS day,
                           COUNT(*) AS bounce_cnt
                    FROM quickly.bounce_event b
                    LEFT JOIN LATERAL (
                        SELECT e.campaign_id
                        FROM quickly.lead l
                        JOIN quickly.email_log e ON e.lead_id = l.id
                        WHERE LOWER(l.email) = LOWER(b.email)
                          AND (e.sent_at IS NULL OR e.sent_at <= b.created_at + INTERVAL '1 day')
                        ORDER BY (e.inbox_id = b.inbox_id) DESC NULLS LAST,
                                 e.sent_at DESC NULLS LAST,
                                 e.id DESC
                        LIMIT 1
                    ) matched ON TRUE
                    WHERE b.created_at IS NOT NULL
                    GROUP BY 1, 2
                    """
                )
                for camp, d, cnt in cur.fetchall():
                    if not d:
                        continue
                    key = (f"camp_{camp}", d)
                    if key not in buckets:
                        buckets[key] = _blank_bucket("quickly", f"camp_{camp}", d, "claw_pg_quickly")
                    buckets[key]["bounced"] += int(cnt)
                    buckets[key]["delivered"] = max(0, buckets[key]["sent"] - buckets[key]["bounced"])

                # Replies per campaign/day (excluding automatic OOO/auto_reply rows)
                cur.execute(
                    """
                    SELECT COALESCE(campaign_id::text, 'unknown') AS camp,
                           DATE(COALESCE(received_at, created_at)) AS day,
                           COUNT(*) AS reply_cnt,
                           COUNT(*) FILTER (
                               WHERE is_positive IS TRUE
                                  OR LOWER(COALESCE(classification, '')) IN ('positive', 'interested')
                           ) AS pos_cnt
                    FROM quickly.reply_inbox
                    WHERE COALESCE(received_at, created_at) IS NOT NULL
                      AND COALESCE(status, '') <> 'auto'
                    GROUP BY 1, 2
                    """
                )
                for camp, d, cnt, pos_cnt in cur.fetchall():
                    if not d:
                        continue
                    key = (f"camp_{camp}", d)
                    if key not in buckets:
                        buckets[key] = _blank_bucket("quickly", f"camp_{camp}", d, "claw_pg_quickly")
                    buckets[key]["replied"] += int(cnt)
                    buckets[key]["positive_replies"] += int(pos_cnt or 0)
        return list(buckets.values()), None
    except Exception as exc:  # noqa: BLE001
        return [], f"Quickly PG-Abfrage fehlgeschlagen: {exc}"


def collect_outreach(config: SyncConfig) -> SyncResult:
    """Collect and normalize all outreach channels (fail-soft)."""
    res = SyncResult(area="outreach")
    merged: dict[tuple[str, str, date], dict[str, Any]] = {}

    def _add_rows(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            k = (r["channel"], r["campaign_key"], r["day"])
            merged[k] = r

    # 1. Quickly from Postgres
    if config.pg_dsn:
        q_rows, err = _fetch_quickly_daily_from_pg(config.pg_dsn)
        if err:
            res.add_gap(
                metric="quickly_pg_outreach",
                reason=err,
                action="COCKPIT_DATABASE_URL / Zugriff auf Schema `quickly` pruefen",
                severity="high",
            )
        else:
            _add_rows(q_rows)
            res.counts["quickly_rows"] = len(q_rows)
    else:
        res.add_gap(
            metric="quickly_pg_outreach",
            reason="COCKPIT_DATABASE_URL / DATABASE_URL nicht gesetzt (Quickly DB uebersprungen)",
            action="Postgres-DSN fuer claw-pg setzen",
            severity="medium",
        )

    # 2. initiativ-apply daily work folders
    init_dir = config.claude_dir / "initiativ-apply" / "work"
    if init_dir.exists():
        i_rows = parse_initiativ_work_dir(init_dir)
        _add_rows(i_rows)
        res.counts["initiativ_days"] = len(i_rows)
    else:
        res.add_gap(
            metric="initiativ_apply_work",
            reason=f"Ordner nicht gefunden: {init_dir}",
            action="Pfad COCKPIT_CLAUDE_DIR pruefen",
            severity="medium",
        )

    # 3. LinkedIn send-log.jsonl (Pratik + Meltem)
    for skill_name, channel in (
        ("linkedin-pratik-dm", "li_pratik"),
        ("linkedin-meltem-dm", "li_meltem"),
    ):
        log_path = config.skills_dir / skill_name / "data" / "send-log.jsonl"
        if log_path.exists():
            li_rows = parse_linkedin_send_log(log_path, channel)
            _add_rows(li_rows)
            res.counts[f"{channel}_rows"] = len(li_rows)
        else:
            res.add_gap(
                metric=f"{channel}_send_log",
                reason=f"send-log.jsonl nicht gefunden: {log_path}",
                action=f"Pfad fuer {skill_name} pruefen",
                severity="low",
            )

    # 4. seo-geo-dm CSV
    seo_geo_csv = config.claude_dir / "sessions" / "seo-geo-test" / "protokoll.csv"
    if seo_geo_csv.exists():
        sg_rows = parse_seo_geo_dm_csv(seo_geo_csv)
        _add_rows(sg_rows)
        res.counts["seo_geo_dm_rows"] = len(sg_rows)
    else:
        res.add_gap(
            metric="seo_geo_dm_csv",
            reason=f"CSV nicht gefunden: {seo_geo_csv}",
            action="Pfad fuer seo-geo-test/protokoll.csv pruefen",
            severity="low",
        )

    # 5. ki-karte-dm CSV
    kk_csv = (
        config.projects_dir
        / "meine-projekte"
        / "ki-automatisieren"
        / "ki-karte"
        / "ergebnisse"
        / "dm-protokoll.csv"
    )
    if kk_csv.exists():
        kk_rows = parse_ki_karte_dm_csv(kk_csv)
        _add_rows(kk_rows)
        res.counts["ki_karte_dm_rows"] = len(kk_rows)
    else:
        res.add_gap(
            metric="ki_karte_dm_csv",
            reason=f"CSV nicht gefunden: {kk_csv}",
            action="Pfad fuer ki-karte/ergebnisse/dm-protokoll.csv pruefen",
            severity="low",
        )

    # 6. Supabase NanoBanana claw.lab_outreach_stats (IG/LI sheet totals)
    nb = SupabaseRestClient(config.nb_supabase_url, config.nb_supabase_key, config.http_timeout_s)
    if not nb.configured:
        res.add_gap(
            metric="supabase_lab_outreach_stats",
            reason="CRM_SUPABASE_URL / CRM_SUPABASE_KEY nicht gesetzt (IG/LI Sheet-Totals uebersprungen)",
            action="Env-Vars CRM_SUPABASE_URL und CRM_SUPABASE_KEY setzen",
            severity="medium",
        )
    else:
        rows, err = nb.fetch_table("lab_outreach_stats", schema="claw", limit=500)
        if err or rows is None:
            res.add_gap(
                metric="claw_lab_outreach_stats",
                reason=f"Abruf claw.lab_outreach_stats fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf claw.lab_outreach_stats pruefen",
                severity="high",
            )
        else:
            res.counts["lab_outreach_rows"] = len(rows)
            channel_map = {
                "autohaus": "insta_autohaus",
                "insta_autohaus": "insta_autohaus",
                "kiauto": "insta_kiauto",
                "insta_kiauto": "insta_kiauto",
                "pratik": "li_pratik",
                "li_pratik": "li_pratik",
                "meltem": "li_meltem",
                "li_meltem": "li_meltem",
            }
            for r in rows:
                ch = channel_map.get(str(r.get("channel") or "").strip().lower())
                if not ch:
                    continue
                d = parse_date(r.get("synced_at") or r.get("updated_at")) or date.today()
                _add_rows(
                    [
                        {
                            "channel": ch,
                            "campaign_key": "sheet_snapshot",
                            "day": d,
                            "leads_added": safe_int(r.get("leads_total") or r.get("leads"), 0) or 0,
                            "sent": safe_int(r.get("dms_sent") or r.get("sent"), 0) or 0,
                            "delivered": safe_int(r.get("dms_sent") or r.get("sent"), 0) or 0,
                            "bounced": 0,
                            "replied": safe_int(r.get("replies") or r.get("replied"), 0) or 0,
                            "positive_replies": safe_int(r.get("positive_replies") or r.get("warm"), 0) or 0,
                            "crm_converted": safe_int(r.get("crm_converted"), 0) or 0,
                            "deals_won": safe_int(r.get("deals_won") or r.get("won"), 0) or 0,
                            "source_system": "supabase_lab_outreach_stats",
                        }
                    ]
                )

    res.records["outreach_daily"] = list(merged.values())
    res.counts["outreach_daily"] = len(res.records["outreach_daily"])
    return res
