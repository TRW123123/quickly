"""Sync Retention & Content into `cockpit.content_pieces` and `cockpit.content_snapshots`.

Sources:
1. Local S21 OCR measurements (`Projects/system/s21/ergebnisse/stats-24h.jsonl`)
2. Supabase NanoBanana YouTube stats (`claw.yt_video_stats`, 100-point curves)
3. Supabase NanoBanana 6 brand reel tables (`claw.reel_posts`, `claw.autohaus_reels`,
   `claw.kiauto_reels`, `claw.kikarte_reels`, `claw.pratik_reels`, `claw.seo_geo_reel_stats`)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .common import (
    SupabaseRestClient,
    SyncConfig,
    SyncResult,
    compute_retention_metrics,
    normalize_curve_20,
    normalize_piece_key,
    normalize_platform,
    normalize_window_label,
    parse_timestamp,
    safe_float,
    safe_int,
)

ACCOUNT_TO_BRAND: dict[str, str] = {
    "ki_automatisieren": "kiauto",
    "ki.karte": "kikarte",
    "autohaus.video": "autohaus",
    "autohausvideo": "autohaus",
    "carvideo_ai": "aicarvideo",
    "aicarvideo": "aicarvideo",
    "profilfoto_ki": "profilfoto",
    "profilfoto_ki.de": "profilfoto",
    "profilphoto.ki": "profilfoto",
    "headshots.ai": "profilfoto",
    "pratikyapayzeka": "pratik",
    "pratik": "pratik",
    "seo.geo.mit.claude": "seogeo",
    "seogeo": "seogeo",
    "yoga.by.linda": "linda",
    "linda": "linda",
}

BRAND_TABLES: list[tuple[str, str, str]] = [
    ("reel_posts", "profilfoto", "ig"),
    ("autohaus_reels", "autohaus", "ig"),
    ("kiauto_reels", "kiauto", "ig"),
    ("kikarte_reels", "kikarte", "ig"),
    ("pratik_reels", "pratik", "ig"),
    ("seo_geo_reel_stats", "seogeo", "ig"),
]


def map_brand(account_or_channel: Any, fallback: str = "unknown") -> str:
    if not account_or_channel:
        return fallback
    key = str(account_or_channel).strip().lstrip("@").lower()
    if key in ACCOUNT_TO_BRAND:
        return ACCOUNT_TO_BRAND[key]
    for prefix, brand in ACCOUNT_TO_BRAND.items():
        if key.startswith(prefix):
            return brand
    return key or fallback


def parse_s21_stats_jsonl(
    path: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Parse `stats-24h.jsonl` into normalized `(pieces, snapshots, stats)`."""
    pieces_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    snaps_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    stats = {"lines": 0, "measured": 0, "with_curve": 0, "skipped": 0}

    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            stats["lines"] += 1
            try:
                rec = json.loads(line)
            except ValueError:
                stats["skipped"] += 1
                continue

            if rec.get("ergebnis") not in ("gemessen", "db-eingetragen"):
                stats["skipped"] += 1
                continue

            platform = normalize_platform(rec.get("plattform"))
            if not platform:
                stats["skipped"] += 1
                continue

            raw_stueck = rec.get("stueck") or rec.get("job")
            piece_key, lang = normalize_piece_key(raw_stueck, fallback_id=rec.get("job"))
            brand = map_brand(rec.get("konto"), fallback="unknown")
            daten = rec.get("daten") if isinstance(rec.get("daten"), dict) else {}

            published_at = parse_timestamp(rec.get("gepostet_um"))
            measured_at = parse_timestamp(rec.get("zeit")) or datetime.now(timezone.utc)
            window_label = normalize_window_label(
                raw_window=rec.get("stufe") or daten.get("stufe"),
                alter_h=safe_float(rec.get("alter_h")),
            )

            raw_curve = (
                daten.get("curve")
                or daten.get("retention_curve")
                or daten.get("slide_curve_pct")
            )
            curve_20 = normalize_curve_20(raw_curve)
            duration_s = safe_float(daten.get("duration_seconds"))
            ret_3s, ret_50, completion = compute_retention_metrics(
                curve_20,
                duration_s=duration_s,
                explicit_ret_3s=daten.get("ret_3s") or daten.get("ret_3s_pct"),
                explicit_completion=daten.get("completion_rate"),
            )

            pkey = (piece_key, platform, lang)
            existing_piece = pieces_map.get(pkey)
            piece_row = {
                "piece_key": piece_key,
                "brand": brand,
                "platform": platform,
                "lang": lang,
                "hook_type": None,
                "script_text": None,
                "published_at": published_at
                or (existing_piece["published_at"] if existing_piece else None),
                "external_id": str(rec.get("job") or ""),
                "source_url": rec.get("url") or daten.get("url"),
                "account_handle": rec.get("konto"),
                "raw_stueck": str(raw_stueck or ""),
                "source_system": "s21_stats_jsonl",
                "metadata": {"db_status": daten.get("db")},
            }
            pieces_map[pkey] = piece_row

            skey = (piece_key, platform, lang, window_label)
            snap_row = {
                "piece_key": piece_key,
                "platform": platform,
                "lang": lang,
                "window_label": window_label,
                "measured_at": measured_at,
                "views": safe_int(daten.get("views"), 0) or 0,
                "likes": safe_int(daten.get("likes"), 0) or 0,
                "comments": safe_int(daten.get("comments"), 0) or 0,
                "shares": safe_int(daten.get("shares"), 0) or 0,
                "saves": safe_int(daten.get("saves"), 0) or 0,
                "avg_watch_s": safe_float(daten.get("avg_watch_seconds")),
                "duration_s": duration_s,
                "ret_3s_pct": ret_3s,
                "ret_50_pct": ret_50,
                "completion_rate": completion,
                "skip_rate": safe_float(daten.get("skip_rate")),
                "utm_clicks": 0,
                "curve_20": curve_20,
                "raw_curve": raw_curve if isinstance(raw_curve, list) else None,
                "source_system": "s21_stats_jsonl",
            }
            # Keep the most recent or highest-view snapshot per window
            prev = snaps_map.get(skey)
            if prev is None or (
                snap_row["measured_at"] >= prev["measured_at"]
                and (snap_row["curve_20"] is not None or prev["curve_20"] is None)
            ):
                snaps_map[skey] = snap_row

            stats["measured"] += 1
            if curve_20 is not None:
                stats["with_curve"] += 1

    return list(pieces_map.values()), list(snaps_map.values()), stats


def parse_yt_video_stats_rows(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Normalize rows from Supabase `claw.yt_video_stats` (100-pt curves -> `curve_20`)."""
    pieces_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    snaps_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    for row in rows:
        raw_stueck = (
            row.get("stueck")
            or row.get("reel_id")
            or row.get("video_id")
            or row.get("titel")
            or row.get("title")
        )
        piece_key, lang = normalize_piece_key(raw_stueck, fallback_id=row.get("video_id"))
        brand = map_brand(row.get("kanal") or row.get("channel"), fallback="youtube")
        platform = "yt"
        window_label = normalize_window_label(
            row.get("stufe") or row.get("window_label"),
            alter_h=safe_float(row.get("alter_h")),
        )

        raw_curve = row.get("kurve") or row.get("retention_curve")
        curve_20 = normalize_curve_20(raw_curve)
        duration_s = safe_float(
            row.get("dauer_s")
            or row.get("duration_s")
            or row.get("duration_seconds")
            or (raw_curve.get("dauer_s") if isinstance(raw_curve, dict) else None)
        )
        ret_3s, ret_50, completion = compute_retention_metrics(
            curve_20,
            duration_s=duration_s,
            explicit_ret_3s=row.get("ret_3s_pct") or row.get("ret_3s"),
            explicit_completion=row.get("completion_rate"),
        )

        pkey = (piece_key, platform, lang)
        pieces_map[pkey] = {
            "piece_key": piece_key,
            "brand": brand,
            "platform": platform,
            "lang": lang,
            "hook_type": row.get("hook_type"),
            "script_text": row.get("script_text"),
            "published_at": parse_timestamp(
                row.get("veroeffentlicht_um") or row.get("published_at")
            ),
            "external_id": str(row.get("video_id") or ""),
            "source_url": (
                f"https://www.youtube.com/shorts/{row['video_id']}"
                if row.get("video_id")
                else None
            ),
            "account_handle": row.get("kanal") or row.get("channel"),
            "raw_stueck": str(raw_stueck or ""),
            "source_system": "supabase_yt_video_stats",
            "metadata": {
                "video_id": row.get("video_id"),
                "title": row.get("titel") or row.get("title"),
            },
        }

        skey = (piece_key, platform, lang, window_label)
        snap_row = {
            "piece_key": piece_key,
            "platform": platform,
            "lang": lang,
            "window_label": window_label,
            "measured_at": parse_timestamp(
                row.get("gemessen_um")
                or row.get("measured_at")
                or row.get("abgerufen_am")
                or row.get("updated_at")
            )
            or datetime.now(timezone.utc),
            "views": safe_int(row.get("views"), 0) or 0,
            "likes": safe_int(row.get("likes"), 0) or 0,
            "comments": safe_int(row.get("comments"), 0) or 0,
            "shares": safe_int(row.get("shares"), 0) or 0,
            "saves": safe_int(row.get("saves"), 0) or 0,
            "avg_watch_s": safe_float(
                row.get("avg_view_s")
                or row.get("avg_watch_s")
                or row.get("average_view_duration")
            ),
            "duration_s": duration_s,
            "ret_3s_pct": ret_3s,
            "ret_50_pct": ret_50,
            "completion_rate": completion,
            "skip_rate": safe_float(row.get("skip_rate")),
            "utm_clicks": safe_int(row.get("utm_clicks"), 0) or 0,
            "curve_20": curve_20,
            "raw_curve": raw_curve if isinstance(raw_curve, (list, dict)) else None,
            "source_system": "supabase_yt_video_stats",
        }
        prev = snaps_map.get(skey)
        if prev is None or (
            (snap_row["curve_20"] is not None and prev["curve_20"] is None)
            or (
                (snap_row["curve_20"] is not None) == (prev["curve_20"] is not None)
                and snap_row["measured_at"] >= prev["measured_at"]
            )
        ):
            snaps_map[skey] = snap_row

    return list(pieces_map.values()), list(snaps_map.values())


def _extract_nested_perf(row: dict[str, Any]) -> dict[str, Any]:
    """Extract latest nested performance entry (e.g. `instagram_performance` in `kikarte_reels`)."""
    for field in ("instagram_performance", "tiktok_performance", "youtube_performance"):
        perf = row.get(field)
        if isinstance(perf, dict) and perf:
            if "views" in perf:
                return perf
            # Entries keyed like `s21_2026-12-17_film_...` -> pick last sorted key with dict value
            dict_entries = [
                (k, v) for k, v in perf.items() if isinstance(v, dict)
            ]
            if dict_entries:
                dict_entries.sort(key=lambda kv: str(kv[0]))
                return dict_entries[-1][1]
    return {}


def parse_brand_reel_rows(
    rows: list[dict[str, Any]],
    brand: str,
    default_platform: str,
    table_name: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Normalize rows from one of the 6 Supabase `claw.*_reels` brand tables."""
    pieces: list[dict[str, Any]] = []
    snaps: list[dict[str, Any]] = []

    for row in rows:
        nested = _extract_nested_perf(row)
        raw_stueck = (
            row.get("reel_id")
            or row.get("stueck")
            or row.get("code")
            or row.get("slug")
            or nested.get("stueck")
            or row.get("id")
        )
        piece_key, lang = normalize_piece_key(raw_stueck, fallback_id=row.get("id"))
        platform = normalize_platform(row.get("platform") or row.get("plattform")) or default_platform

        script_parts = [
            row.get("script_text"),
            row.get("skript"),
            row.get("script_clip1"),
            row.get("script_clip2"),
            row.get("hook_text"),
            row.get("hook_overlay"),
        ]
        script_text = "\n".join(str(p).strip() for p in script_parts if p and str(p).strip()) or None

        raw_curve = row.get("retention_curve") or row.get("curve") or nested.get("curve")
        curve_20 = normalize_curve_20(raw_curve)
        duration_s = safe_float(
            row.get("duration_s")
            or row.get("duration_seconds")
            or nested.get("duration_seconds")
        )
        ret_3s, ret_50, completion = compute_retention_metrics(
            curve_20,
            duration_s=duration_s,
            explicit_ret_3s=row.get("ret_3s_pct") or row.get("ret_3s"),
            explicit_completion=row.get("completion_rate") or nested.get("completion_rate"),
        )
        alter_h = safe_float(row.get("alter_h") if row.get("alter_h") is not None else nested.get("alter_h"))
        window_label = normalize_window_label(
            raw_window=row.get("stufe") or row.get("window_label"),
            alter_h=alter_h,
        )

        pieces.append(
            {
                "piece_key": piece_key,
                "brand": brand,
                "platform": platform,
                "lang": lang,
                "hook_type": row.get("hook_type") or row.get("psych_mechanic") or row.get("psych_trigger"),
                "script_text": script_text,
                "published_at": parse_timestamp(
                    row.get("published_at")
                    or row.get("posted_at")
                    or row.get("gepostet_um")
                    or row.get("instagram_posted_at")
                    or row.get("first_posted_at")
                    or nested.get("gepostet_um")
                    or row.get("created_at")
                ),
                "external_id": str(row.get("id") or raw_stueck or ""),
                "source_url": (
                    row.get("ig_url")
                    or row.get("instagram_url")
                    or row.get("url")
                    or row.get("tiktok_url")
                    or row.get("youtube_url")
                    or nested.get("url")
                ),
                "account_handle": row.get("konto") or row.get("account") or nested.get("konto"),
                "raw_stueck": str(raw_stueck or ""),
                "source_system": f"supabase_{table_name}",
                "metadata": {"source_table": table_name},
            }
        )

        snaps.append(
            {
                "piece_key": piece_key,
                "platform": platform,
                "lang": lang,
                "window_label": window_label,
                "measured_at": parse_timestamp(
                    row.get("gemessen_um")
                    or row.get("updated_at")
                    or row.get("measured_at")
                    or row.get("created_at")
                )
                or datetime.now(timezone.utc),
                "views": safe_int(row.get("views") or row.get("ig_views") or nested.get("views"), 0) or 0,
                "likes": safe_int(row.get("likes") or row.get("ig_likes") or nested.get("likes"), 0) or 0,
                "comments": safe_int(row.get("comments") or row.get("ig_comments") or nested.get("comments"), 0) or 0,
                "shares": safe_int(row.get("shares") or row.get("ig_shares") or nested.get("shares"), 0) or 0,
                "saves": safe_int(row.get("saves") or row.get("ig_saves") or nested.get("saves"), 0) or 0,
                "avg_watch_s": safe_float(
                    row.get("avg_watch_s")
                    or row.get("avg_watch_seconds")
                    or row.get("avg_watch_time")
                    or nested.get("avg_watch_seconds")
                ),
                "duration_s": duration_s,
                "ret_3s_pct": ret_3s,
                "ret_50_pct": ret_50,
                "completion_rate": completion,
                "skip_rate": safe_float(row.get("skip_rate") or nested.get("skip_rate")),
                "utm_clicks": safe_int(row.get("utm_clicks"), 0) or 0,
                "curve_20": curve_20,
                "raw_curve": raw_curve if isinstance(raw_curve, (list, dict)) else None,
                "source_system": f"supabase_{table_name}",
            }
        )

    return pieces, snaps


def collect_retention(config: SyncConfig) -> SyncResult:
    """Collect and normalize all retention/content sources (fail-soft)."""
    res = SyncResult(area="retention")
    merged_pieces: dict[tuple[str, str, str], dict[str, Any]] = {}
    merged_snaps: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def _merge(pieces: list[dict[str, Any]], snaps: list[dict[str, Any]]) -> None:
        for p in pieces:
            k = (p["piece_key"], p["platform"], p.get("lang", "de"))
            prev = merged_pieces.get(k)
            if prev is None:
                merged_pieces[k] = p
            else:
                # Preserve non-null script/hook_type/published_at across sources
                for fld in ("hook_type", "script_text", "published_at", "source_url"):
                    if not prev.get(fld) and p.get(fld):
                        prev[fld] = p[fld]
        for s in snaps:
            k = (s["piece_key"], s["platform"], s.get("lang", "de"), s["window_label"])
            prev = merged_snaps.get(k)
            if prev is None or (s.get("curve_20") is not None and prev.get("curve_20") is None):
                merged_snaps[k] = s

    # 1. Local S21 stats-24h.jsonl
    s21_path = config.projects_dir / "system" / "s21" / "ergebnisse" / "stats-24h.jsonl"
    if s21_path.exists():
        pieces, snaps, s21_stats = parse_s21_stats_jsonl(s21_path)
        _merge(pieces, snaps)
        res.counts["s21_lines"] = s21_stats["lines"]
        res.counts["s21_measured"] = s21_stats["measured"]
        res.counts["s21_with_curve"] = s21_stats["with_curve"]
    else:
        res.add_gap(
            metric="s21_stats_jsonl",
            reason=f"Lokale S21-Datei nicht gefunden: {s21_path}",
            action="Pfad pruefen oder S21-Stats-Export auf diesen Host spiegeln",
            severity="high",
        )

    # 2. Supabase NanoBanana: yt_video_stats + 6 brand tables
    nb = SupabaseRestClient(config.nb_supabase_url, config.nb_supabase_key, config.http_timeout_s)
    if not nb.configured:
        res.add_gap(
            metric="supabase_nanobanana_retention",
            reason="CRM_SUPABASE_URL / CRM_SUPABASE_KEY nicht gesetzt (YT + 6 Markentabellen uebersprungen)",
            action="Env-Vars CRM_SUPABASE_URL und CRM_SUPABASE_KEY setzen fuer Voll-Sync",
            severity="medium",
        )
    else:
        yt_rows, err = nb.fetch_table("yt_video_stats", schema="claw", limit=5000)
        if err or yt_rows is None:
            res.add_gap(
                metric="claw_yt_video_stats",
                reason=f"Abruf claw.yt_video_stats fehlgeschlagen: {err}",
                action="Supabase Service-Role-Key / Schema-Freigabe `claw` pruefen",
                severity="high",
            )
        else:
            p, s = parse_yt_video_stats_rows(yt_rows)
            _merge(p, s)
            res.counts["yt_rows"] = len(yt_rows)

        for table_name, brand, default_plat in BRAND_TABLES:
            rows, err = nb.fetch_table(table_name, schema="claw", limit=2000)
            if err or rows is None:
                res.add_gap(
                    metric=f"claw_{table_name}",
                    reason=f"Abruf claw.{table_name} fehlgeschlagen: {err}",
                    action=f"Zugriff auf claw.{table_name} in NanoBanana pruefen",
                    severity="medium",
                )
            else:
                p, s = parse_brand_reel_rows(rows, brand, default_plat, table_name)
                _merge(p, s)
                res.counts[f"brand_{table_name}"] = len(rows)

    res.records["content_pieces"] = list(merged_pieces.values())
    res.records["content_snapshots"] = list(merged_snaps.values())
    res.counts["content_pieces"] = len(res.records["content_pieces"])
    res.counts["content_snapshots"] = len(res.records["content_snapshots"])
    return res
