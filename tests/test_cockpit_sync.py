"""Tests for Cockpit Schema SQL and idempotent `scripts/cockpit_sync` package."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from scripts.cockpit_sync.common import (
    SCHEMA_SQL_PATH,
    SyncConfig,
    compute_retention_metrics,
    normalize_curve_20,
    normalize_piece_key,
    normalize_window_label,
    parse_search_volume,
)
from scripts.cockpit_sync.sync_all import main as sync_all_main
from scripts.cockpit_sync.sync_all import run_sync
from scripts.cockpit_sync.sync_outreach import (
    _fetch_quickly_daily_from_pg,
    parse_initiativ_work_dir,
    parse_ki_karte_dm_csv,
    parse_linkedin_send_log,
    parse_seo_geo_dm_csv,
)
from scripts.cockpit_sync.sync_retention import (
    parse_brand_reel_rows,
    parse_s21_stats_jsonl,
    parse_yt_video_stats_rows,
)
from scripts.cockpit_sync.sync_revenue import (
    parse_angebote_rows,
    parse_app_downloads_rows,
    parse_crm_deals_rows,
    parse_profilfoto_orders_rows,
    parse_stripe_charges_rows,
)
from scripts.cockpit_sync.sync_seo import (
    infer_domain_from_filename,
    parse_keyword_csv,
    parse_ki_klicks_json,
)


# ── 1. Curve Normalization & Retention Metrics ───────────────────────────────


def test_normalize_curve_100_to_20_ratio_scale():
    # 100-point YouTube audienceWatchRatio in [0.0, 1.0]: linear decay 1.0 -> 0.01
    yt_100 = [round(1.0 - (i / 99.0) * 0.9, 4) for i in range(100)]
    c20 = normalize_curve_20(yt_100)
    assert c20 is not None
    assert len(c20) == 20
    assert c20[0] == pytest.approx(100.0, abs=0.1)
    assert c20[-1] == pytest.approx(10.0, abs=0.1)
    # Monotonically decreasing
    assert all(c20[i] >= c20[i + 1] for i in range(19))


def test_normalize_curve_100_dict_youtube_format():
    yt_dicts = [
        {"elapsedVideoTimeRatio": i / 99.0, "audienceWatchRatio": 0.95 - (i / 99.0) * 0.5}
        for i in range(100)
    ]
    c20 = normalize_curve_20(yt_dicts)
    assert c20 is not None
    assert len(c20) == 20
    assert c20[0] == pytest.approx(95.0, abs=0.1)
    assert c20[-1] == pytest.approx(45.0, abs=0.1)


def test_normalize_curve_nanobanana_yt_envelope():
    """NanoBanana `claw.yt_video_stats.kurve` stores `{art, dauer_s, punkte: [{t, w, x, rel}]}`."""
    yt_envelope = {
        "art": "audienceWatchRatio",
        "dauer_s": 42,
        "punkte": [
            {"t": round(0.42 * (i + 1), 2), "w": round(1.60 - (i / 99.0) * 1.10, 4), "x": round((i + 1) / 100.0, 2)}
            for i in range(100)
        ],
    }
    c20 = normalize_curve_20(yt_envelope)
    assert c20 is not None
    assert len(c20) == 20
    assert c20[0] == pytest.approx(160.0, abs=0.1)
    assert c20[-1] == pytest.approx(50.0, abs=0.1)


def test_normalize_curve_18_point_ocr_to_20():
    ocr_18 = [68, 56, 44, 39, 35, 32, 30, 29, 27, 26, 22, 21, 20, 18, 16, 15, 14, 12]
    c20 = normalize_curve_20(ocr_18)
    assert c20 is not None
    assert len(c20) == 20
    assert c20[0] == 68.0
    assert c20[-1] == 12.0


def test_normalize_curve_20_passthrough_and_invalid():
    raw_20 = [100, 80, 70, 65, 60, 55, 50, 48, 45, 42, 40, 38, 35, 33, 30, 28, 25, 22, 20, 18]
    assert normalize_curve_20(raw_20) == [float(x) for x in raw_20]
    assert normalize_curve_20([]) is None
    assert normalize_curve_20([100]) is None
    assert normalize_curve_20(None) is None


def test_compute_retention_metrics_ret3s_and_ret50():
    # Linear curve from 100 down to 5 in 20 steps (5 pts per step)
    curve = [round(100.0 - i * 5.0, 2) for i in range(20)]
    ret_3s, ret_50, comp = compute_retention_metrics(curve, duration_s=30.0)
    # At 3s / 30s = 10% -> pos = 0.1 * 19 = 1.9 -> 100 - 1.9*5 = 90.5
    assert ret_3s == pytest.approx(90.5, abs=0.05)
    # 50% midpoint = avg(curve[9], curve[10]) = avg(55, 50) = 52.5
    assert ret_50 == pytest.approx(52.5, abs=0.05)
    assert comp == 5.0

    # Explicit overrides win
    r3, r50, c = compute_retention_metrics(
        curve, duration_s=30.0, explicit_ret_3s=77.7, explicit_completion=12.3
    )
    assert r3 == 77.7
    assert r50 == pytest.approx(52.5, abs=0.05)
    assert c == 12.3


# ── 2. Piece-Key & Window Normalization ──────────────────────────────────────


@pytest.mark.parametrize(
    "raw,expected_key,expected_lang",
    [
        ("KIA-093-FILM-IG", "KIA-093", "de"),
        ("KIA-093-FILM-TT", "KIA-093", "de"),
        ("KIA-093-FILM-YT", "KIA-093", "de"),
        ("PFS-061-Chefin-FILM-TT", "PFS-061", "de"),
        ("PFS040-Slideshow", "PFS-040", "de"),
        ("PFS-024-Derya-EN", "PFS-024", "en"),
        ("KIA-058-TR", "KIA-058", "tr"),
        ("AHV-104", "AHV-104", "de"),
        ("SEO-020", "SEO-020", "de"),
    ],
)
def test_normalize_piece_key(raw: str, expected_key: str, expected_lang: str):
    key, lang = normalize_piece_key(raw)
    assert key == expected_key
    assert lang == expected_lang


def test_normalize_window_label():
    assert normalize_window_label("24h") == "24h"
    assert normalize_window_label("tag3") == "72h"
    assert normalize_window_label("tag7") == "7d"
    assert normalize_window_label("tag28") == "28d"
    assert normalize_window_label(alter_h=24) == "24h"
    assert normalize_window_label(alter_h=71) == "72h"
    assert normalize_window_label(alter_h=170) == "7d"
    assert normalize_window_label(alter_h=600) == "28d"
    assert normalize_window_label(alter_h=900) == "latest"


# ── 3. CSV / JSONL / Row Parsers ─────────────────────────────────────────────


def test_parse_search_volume_and_keyword_csv(tmp_path: Path):
    assert parse_search_volume("10-100") == (55, "10-100")
    assert parse_search_volume("1K-10K") == (5500, "1K-10K")
    assert parse_search_volume("1.000") == (1000, "1.000")
    assert parse_search_volume("") == (None, None)

    assert infer_domain_from_filename("profilfoto-ki_planner_DE_2026-12-26.csv") == "profilfoto-ki.de"
    assert infer_domain_from_filename("ki-lebenslauf_planner_2026-12-20.csv") == "ki-lebenslauf.de"
    assert infer_domain_from_filename("3d-app-discovery_planner_DE_2026-12-26.csv") == "3d-app-discovery"

    csv_file = tmp_path / "profilfoto-ki_planner_2026-12-26.csv"
    csv_file.write_text(
        "keyword;avg_monthly_searches;competition;competition_index;cpc_low;cpc_high;currency;language;geo;source;fetched_at\n"
        "bewerbungsfoto ki;100-1K;Mittel;42;0.25;1.40;EUR;de;Germany;google_ads_keyword_planner;2026-12-26T10:00:00Z\n"
        "ki portrait;;;;;;EUR;de;Germany;google_ads_keyword_planner;2026-12-26T10:00:00Z\n",
        encoding="utf-8",
    )
    rows = parse_keyword_csv(csv_file)
    assert len(rows) == 2
    assert rows[0]["domain"] == "profilfoto-ki.de"
    assert rows[0]["keyword"] == "bewerbungsfoto ki"
    assert rows[0]["avg_monthly_searches"] == 550
    assert rows[0]["cpc_low"] == 0.25
    assert rows[0]["cpc_high"] == 1.40
    assert rows[1]["avg_monthly_searches"] is None


def test_parse_ki_klicks_json(tmp_path: Path):
    f = tmp_path / "2026-12-21.json"
    f.write_text(
        json.dumps(
            {
                "start": "2026-11-24",
                "ende": "2026-12-21",
                "domains": {
                    "profilfoto-ki.de": {
                        "ki": {"klicks": 453, "einblendungen": 27146},
                        "gesamt": {"klicks": 1773, "einblendungen": 267525},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    rows = parse_ki_klicks_json(f)
    assert len(rows) == 1
    assert rows[0]["domain"] == "profilfoto-ki.de"
    assert rows[0]["window_end"] == date(2026, 12, 21)
    assert rows[0]["window_days"] == 28
    assert rows[0]["clicks_28d"] == 1773
    assert rows[0]["impressions_28d"] == 267525
    assert rows[0]["google_ai_clicks_28d"] == 453
    assert rows[0]["google_ai_impressions_28d"] == 27146


def test_parse_s21_stats_jsonl_and_yt_and_brands(tmp_path: Path):
    jsonl = tmp_path / "stats-24h.jsonl"
    rec1 = {
        "zeit": "2026-12-26T13:51:00Z",
        "job": "j1",
        "plattform": "tiktok",
        "konto": "profilfoto_ki",
        "stueck": "PFS-061-Chefin-FILM-TT",
        "gepostet_um": "2026-12-23T12:36:17Z",
        "alter_h": 73,
        "ergebnis": "gemessen",
        "daten": {
            "views": 429,
            "likes": 1,
            "avg_watch_seconds": 5.9,
            "duration_seconds": 28,
            "completion_rate": 7.19,
            "curve": [100, 45, 29, 24, 23, 22, 20, 19, 18, 16, 15, 14, 14, 14, 12, 12, 10, 8, 7, 7],
        },
    }
    rec2 = {"ergebnis": "nicht-messbar", "plattform": "instagram", "stueck": "X-1"}
    jsonl.write_text(json.dumps(rec1) + "\n" + json.dumps(rec2) + "\n", encoding="utf-8")

    pieces, snaps, stats = parse_s21_stats_jsonl(jsonl)
    assert stats["measured"] == 1
    assert stats["with_curve"] == 1
    assert pieces[0]["piece_key"] == "PFS-061"
    assert pieces[0]["brand"] == "profilfoto"
    assert snaps[0]["window_label"] == "72h"
    assert len(snaps[0]["curve_20"]) == 20
    assert snaps[0]["ret_50_pct"] == pytest.approx(15.5, abs=0.05)

    yt_p, yt_s = parse_yt_video_stats_rows(
        [
            {
                "video_id": "abc123",
                "kanal": "ki-automatisieren",
                "stueck": "KIA-093-FILM-YT",
                "stufe": "tag7",
                "views": 1200,
                "duration_seconds": 30,
                "kurve": [round(1.0 - i * 0.008, 4) for i in range(100)],
            }
        ]
    )
    assert yt_p[0]["piece_key"] == "KIA-093"
    assert yt_p[0]["platform"] == "yt"
    assert yt_s[0]["window_label"] == "7d"
    assert len(yt_s[0]["curve_20"]) == 20

    br_p, br_s = parse_brand_reel_rows(
        [{"id": 1, "reel_id": "KIA-093", "views": 500, "script_clip1": "Hook Satz"}],
        brand="kiauto",
        default_platform="ig",
        table_name="kiauto_reels",
    )
    assert br_p[0]["piece_key"] == "KIA-093"
    assert br_p[0]["script_text"] == "Hook Satz"
    assert br_s[0]["views"] == 500

    # NanoBanana real German schema for claw.yt_video_stats (kurve dict + dauer_s + avg_view_s + gemessen_um)
    yt_de_p, yt_de_s = parse_yt_video_stats_rows(
        [
            {
                "video_id": "OZmcaIzhNDs",
                "kanal": "seogeo",
                "titel": "Firmenname mit Werbezeile #Shorts",
                "veroeffentlicht_um": "2026-12-04T14:13:19Z",
                "gemessen_um": "2026-12-08T14:13:19Z",
                "dauer_s": 42,
                "stufe": "tag3",
                "alter_h": 95.4,
                "views": 372,
                "avg_view_s": 23,
                "kurve": {
                    "art": "audienceWatchRatio",
                    "dauer_s": 42,
                    "punkte": [
                        {"t": 0.4 * (i + 1), "w": round(1.13 - (i / 99.0) * 0.97, 4), "x": (i + 1) / 100.0}
                        for i in range(100)
                    ],
                },
            }
        ]
    )
    assert yt_de_p[0]["piece_key"] == "OZMC-AIZH-NDS" or yt_de_p[0]["external_id"] == "OZmcaIzhNDs"
    assert yt_de_p[0]["brand"] == "seogeo"
    assert yt_de_s[0]["window_label"] == "72h"
    assert yt_de_s[0]["duration_s"] == 42.0
    assert yt_de_s[0]["avg_watch_s"] == 23.0
    assert yt_de_s[0]["curve_20"] is not None
    assert len(yt_de_s[0]["curve_20"]) == 20
    assert yt_de_s[0]["curve_20"][0] == pytest.approx(113.0, abs=0.2)

    # NanoBanana real schema for claw.kikarte_reels (nested instagram_performance)
    kk_p, kk_s = parse_brand_reel_rows(
        [
            {
                "id": "4290b319-9286-4957-b504-2da989a2bf4f",
                "reel_id": "KK-024",
                "skript": "Test Skript",
                "instagram_performance": {
                    "s21_2026-12-17_film_079a9fb1": {
                        "views": 235,
                        "likes": 2,
                        "comments": 4,
                        "shares": 1,
                        "saves": 3,
                        "alter_h": 26,
                        "avg_watch_seconds": 5,
                        "gepostet_um": "2026-12-16T16:26:54Z",
                    }
                },
            }
        ],
        brand="kikarte",
        default_platform="ig",
        table_name="kikarte_reels",
    )
    assert kk_p[0]["piece_key"] == "KK-024"
    assert kk_p[0]["script_text"] == "Test Skript"
    assert kk_s[0]["views"] == 235
    assert kk_s[0]["window_label"] == "24h"
    assert kk_s[0]["avg_watch_s"] == 5.0

    # NanoBanana real schema for claw.seo_geo_reel_stats (gepostet_um, gemessen_um, alter_h, avg_watch_seconds)
    sg_p, sg_s = parse_brand_reel_rows(
        [
            {
                "id": 1,
                "stueck": "SEO-001",
                "plattform": "tiktok",
                "konto": "seo.geo.mit.claude",
                "gepostet_um": "2026-11-26T13:14:00Z",
                "gemessen_um": "2026-11-28T11:55:03Z",
                "alter_h": 47,
                "views": 185,
                "avg_watch_seconds": 5.8,
                "duration_seconds": 43.37,
                "completion_rate": 2.17,
            }
        ],
        brand="seogeo",
        default_platform="ig",
        table_name="seo_geo_reel_stats",
    )
    assert sg_p[0]["piece_key"] == "SEO-001"
    assert sg_p[0]["platform"] == "tt"
    assert sg_s[0]["window_label"] == "24h"
    assert sg_s[0]["avg_watch_s"] == 5.8
    assert sg_s[0]["completion_rate"] == 2.17


def test_collect_seo_queries_bing_ai_citations_daily(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Verify `collect_seo` maps real GSC columns, avoids 28d ki-klicks spike, and fills pages_built + seo_pages."""
    from scripts.cockpit_sync import sync_seo
    from scripts.cockpit_sync.common import SupabaseRestClient

    # Create a real ki-klicks 28d JSON file that MUST NOT pollute seo_daily
    ki_dir = tmp_path / "projects" / "system" / "seo" / "ergebnisse" / "ki-klicks"
    ki_dir.mkdir(parents=True)
    (ki_dir / "2026-12-21.json").write_text(
        json.dumps(
            {
                "start": "2026-11-24",
                "ende": "2026-12-21",
                "domains": {
                    "profilfoto-ki.de": {
                        "ki": {"klicks": 453, "einblendungen": 27146},
                        "gesamt": {"klicks": 1773, "einblendungen": 267525},
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    called_tables: list[tuple[str, str, object]] = []

    def _fake_fetch(self, table: str, schema: str = "public", select: str = "*", params=None, limit=5000):
        called_tables.append((schema, table, limit))
        if table == "gsc_daily_summary":
            return [
                {
                    "domain": "profilfoto-ki.de",
                    "date": "2026-12-21",
                    "total_clicks": 46,
                    "total_impressions": 8100,
                    "avg_ctr": 0.0057,
                    "avg_position": 9.4,
                    "page_count": 310,
                },
                {
                    "domain": "profilfoto-ki.de",
                    "date": "2026-12-25",
                    "total_clicks": 48,
                    "total_impressions": 8400,
                    "avg_ctr": 0.0057,
                    "avg_position": 9.2,
                    "page_count": 315,
                },
            ], None
        if table == "gsc_url_index_status":
            return [
                {
                    "domain": "profilfoto-ki.de",
                    "url": "https://www.profilfoto-ki.de/",
                    "snapshot_date": "2026-12-07",
                    "verdict": "NEUTRAL",
                },
                {
                    "domain": "profilfoto-ki.de",
                    "url": "https://www.profilfoto-ki.de/",
                    "snapshot_date": "2026-12-14",
                    "verdict": "PASS",
                    "last_crawl_time": "2026-12-13T10:00:00Z",
                },
            ], None
        if table == "gsc_history":
            return [
                {
                    "domain": "profilfoto-ki.de",
                    "date": "2026-12-24",
                    "page": "https://www.profilfoto-ki.de/",
                    "clicks": 30,
                    "impressions": 1000,
                    "position": 5.0,
                },
                {
                    "domain": "profilfoto-ki.de",
                    "date": "2026-12-25",
                    "page": "https://www.profilfoto-ki.de/",
                    "clicks": 20,
                    "impressions": 1000,
                    "position": 7.0,
                },
            ], None
        if table == "bing_ai_citations_daily":
            return [
                {"domain": "profilfoto-ki.de", "date": "2026-12-21", "citations": 109},
                {"domain": "profilfoto-ki.de", "date": "2026-12-25", "citations": 42},
            ], None
        if table == "unique_pages" and schema == "claw":
            return [{"domain": "profilfoto-ki.de"}] * 512, None
        return None, f"HTTP 404 fuer {schema}.{table}"

    monkeypatch.setattr(SupabaseRestClient, "fetch_table", _fake_fetch)
    monkeypatch.setattr(
        sync_seo,
        "fetch_live_sitemap_counts",
        lambda domains, timeout_s=8.0, max_workers=6: {"profilfoto-ki.de": 515},
    )

    cfg = SyncConfig(
        nb_supabase_url="https://example.supabase.co",
        nb_supabase_key="test-key",
        claude_dir=tmp_path / "missing_c",
        projects_dir=tmp_path / "projects",
        skills_dir=tmp_path / "missing_s",
    )
    res = sync_seo.collect_seo(cfg)
    assert ("public", "bing_ai_citations_daily", None) in called_tables
    assert ("public", "gsc_daily_summary", None) in called_tables
    assert not any(g.metric == "bing_geo_citations" for g in res.gaps)
    assert res.counts["bing_citation_rows"] == 2
    assert res.counts["total_pages_built"] == 515

    daily = {(r["domain"], r["day"]): r for r in res.records["seo_daily"]}
    # 2026-12-21 MUST reflect real daily GSC (46) & Bing (109), NOT 28d ki-klicks (1773 / 453)!
    d21 = daily[("profilfoto-ki.de", date(2026, 12, 21))]
    assert d21["clicks"] == 46
    assert d21["impressions"] == 8100
    assert d21["ctr"] == pytest.approx(0.0057)
    assert d21["geo_citations"] == 109
    assert d21["pages_built"] == 515
    assert d21["source_system"] == "supabase_gsc_daily_summary+bing"

    d25 = daily[("profilfoto-ki.de", date(2026, 12, 25))]
    assert d25["clicks"] == 48
    assert d25["geo_citations"] == 42
    assert d25["pages_built"] == 515

    # seo_pages keeps latest snapshot verdict ('PASS') and merges 28d metrics from gsc_history
    assert len(res.records["seo_pages"]) == 1
    p0 = res.records["seo_pages"][0]
    assert p0["status"] == "PASS"
    assert p0["clicks_28d"] == 50
    assert p0["impressions_28d"] == 2000
    assert p0["position_28d"] == pytest.approx(6.0)

    # 28d Google AI clicks remain separated in seo_google_ai_28d
    assert len(res.records["seo_google_ai_28d"]) == 1
    assert res.records["seo_google_ai_28d"][0]["google_ai_clicks_28d"] == 453


def test_outreach_parsers(tmp_path: Path):
    # LinkedIn send-log.jsonl
    li_log = tmp_path / "send-log.jsonl"
    li_log.write_text(
        json.dumps({"ts": "2026-12-20T10:00:00Z", "segment": "S2", "batch": "2026-12-20", "replied": True, "reply_class": "positive"}) + "\n"
        + json.dumps({"ts": "2026-12-20T10:05:00Z", "segment": "S2", "batch": "2026-12-20", "replied": None, "reply_class": None}) + "\n",
        encoding="utf-8",
    )
    li_rows = parse_linkedin_send_log(li_log, "li_pratik")
    assert len(li_rows) == 1
    assert li_rows[0]["sent"] == 2
    assert li_rows[0]["replied"] == 1
    assert li_rows[0]["positive_replies"] == 1

    # initiativ-apply work dir
    day_dir = tmp_path / "work" / "2026-12-26"
    day_dir.mkdir(parents=True)
    (day_dir / "status-sent.json").write_text(
        json.dumps(
            [
                {"email": "a@b.de", "status": "sent", "sende_datum": "2026-12-26"},
                {"email": "c@d.de", "status": "bounced", "sende_datum": "2026-12-26"},
                {"email": "e@f.de", "status": "sent", "sende_datum": "2026-12-26", "reply_typ": "positiv"},
            ]
        ),
        encoding="utf-8",
    )
    init_rows = parse_initiativ_work_dir(tmp_path / "work")
    assert len(init_rows) == 1
    assert init_rows[0]["sent"] == 3
    assert init_rows[0]["bounced"] == 1
    assert init_rows[0]["replied"] == 1
    assert init_rows[0]["positive_replies"] == 1

    # seo-geo-dm CSV
    sg_csv = tmp_path / "protokoll.csv"
    sg_csv.write_text(
        "datum,uhrzeit,test,arm,betrieb,antwort,klasse,gespraech,auftrag\n"
        "2026-12-01,10:00,H,A,Firma 1,ja,positiv,ja,nein\n"
        "2026-12-01,11:00,H,A,Firma 2,nein,,,\n",
        encoding="utf-8",
    )
    sg_rows = parse_seo_geo_dm_csv(sg_csv)
    assert len(sg_rows) == 1
    assert sg_rows[0]["campaign_key"] == "H-A"
    assert sg_rows[0]["sent"] == 2
    assert sg_rows[0]["replied"] == 1
    assert sg_rows[0]["positive_replies"] == 1

    # ki-karte-dm CSV
    kk_csv = tmp_path / "dm-protokoll.csv"
    kk_csv.write_text(
        "datum,uhrzeit,empfaenger,anlass,text_kurz,zugestellt\n"
        "2026-12-11,19:20,user1,PRAXIS,Link,ja\n"
        "2026-12-11,19:22,user2,PRAXIS,Link,nein\n",
        encoding="utf-8",
    )
    kk_rows = parse_ki_karte_dm_csv(kk_csv)
    assert len(kk_rows) == 1
    assert kk_rows[0]["sent"] == 2
    assert kk_rows[0]["delivered"] == 1


def test_fetch_quickly_daily_from_pg_resolves_bounce_without_bounce_campaign_id(
    monkeypatch: pytest.MonkeyPatch,
):
    """Ensure bounce_event query joins via lead/email_log (bounce_event has no campaign_id)."""
    import sys
    import types

    executed_sql: list[str] = []

    class _FakeCursor:
        def __init__(self) -> None:
            self._rows: list[tuple] = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql: str):
            executed_sql.append(sql)
            if "FROM quickly.campaign_lead" in sql:
                self._rows = [("5", date(2026, 12, 20), 12)]
            elif "FROM quickly.bounce_event" in sql:
                # Must never select campaign_id directly from bounce_event
                assert "SELECT COALESCE(campaign_id" not in sql
                assert "JOIN quickly.email_log" in sql
                self._rows = [
                    ("5", date(2026, 12, 20), 2),
                    ("unknown", date(2026, 12, 21), 1),
                ]
            elif "FROM quickly.email_log" in sql:
                self._rows = [("5", date(2026, 12, 20), 10)]
            elif "FROM quickly.reply_inbox" in sql:
                assert "is_positive IS TRUE" in sql
                self._rows = [("5", date(2026, 12, 20), 3, 1)]
            else:
                self._rows = []

        def fetchall(self):
            return list(self._rows)

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return _FakeCursor()

    fake_pg = types.SimpleNamespace(connect=lambda dsn: _FakeConn())
    monkeypatch.setitem(sys.modules, "psycopg2", fake_pg)

    rows, err = _fetch_quickly_daily_from_pg("postgresql://example/quickly")
    assert err is None
    assert len(executed_sql) == 4
    by_key = {(r["campaign_key"], r["day"]): r for r in rows}

    r5 = by_key[("camp_5", date(2026, 12, 20))]
    assert r5["leads_added"] == 12
    assert r5["sent"] == 10
    assert r5["bounced"] == 2
    assert r5["delivered"] == 8
    assert r5["replied"] == 3
    assert r5["positive_replies"] == 1

    r_unk = by_key[("camp_unknown", date(2026, 12, 21))]
    assert r_unk["bounced"] == 1
    assert r_unk["delivered"] == 0


def test_revenue_parsers():
    ang = parse_angebote_rows([{"id": 10, "marke": "ki", "datum": "2026-12-18", "netto_eur": 1500, "status": "gesehen"}])
    assert ang[0]["source"] == "angebot"
    assert ang[0]["amount_eur"] == 1500.0
    assert ang[0]["status"] == "sent"

    deals = parse_crm_deals_rows([{"id": "d1", "segment": "ki.karte", "value": 660, "status": "won", "updated_at": "2026-08-04"}])
    assert deals[0]["source"] == "kikarte"
    assert deals[0]["status"] == "paid"

    pf = parse_profilfoto_orders_rows([{"id": "o1", "amount_cents": 1900, "status": "paid", "created_at": "2026-12-20", "utm_source": "ig"}])
    assert pf[0]["source"] == "profilfoto_v2"
    assert pf[0]["amount_eur"] == 19.0
    assert pf[0]["utm_source"] == "ig"

    apps = parse_app_downloads_rows([{"app_name": "ViceDex", "day": "2026-12-23", "downloads": 12}])
    assert apps[0]["source"] == "appstore"
    assert apps[0]["quantity"] == 12


def test_parse_stripe_charges_deduplicates_profilfoto_and_converts_currency():
    sessions = [
        {
            "id": "cs_pf_1",
            "payment_intent": "pi_pf_1",
            "success_url": "https://app.profilfoto-ki.de/app/photos?payment=success",
            "metadata": {"tier": "professional"},
        },
        {
            "id": "cs_ah_1",
            "payment_intent": "pi_ah_1",
            "success_url": "https://app.autohaus-video.de/done",
            "metadata": {"app": "autohaus"},
        },
        {
            "id": "cs_lov_1",
            "payment_intent": "pi_lov_1",
            "success_url": "https://nanobanana-logo-viz.lovable.app/ok",
            "metadata": {"plan": "starter"},
        },
        {
            "id": "cs_pf_id_match",
            "payment_intent": "pi_pf_id_match",
            "success_url": "https://unknown-domain.example/ok",
            "metadata": {},
        },
    ]
    charges = [
        # Must be SKIPPED (profilfoto via URL)
        {"id": "ch_pf", "paid": True, "status": "succeeded", "amount": 2900, "amount_refunded": 0, "currency": "eur", "created": 1798475160, "payment_intent": "pi_pf_1"},
        # Must be SKIPPED (explicit pf_order_ids guard)
        {"id": "ch_pf_id", "paid": True, "status": "succeeded", "amount": 499, "amount_refunded": 0, "currency": "eur", "created": 1798475160, "payment_intent": "pi_pf_id_match"},
        # Must be SKIPPED (failed)
        {"id": "ch_fail", "paid": False, "status": "failed", "amount": 4900, "amount_refunded": 0, "currency": "eur", "created": 1798475160, "payment_intent": "pi_ah_1"},
        # Must be SKIPPED (fully refunded)
        {"id": "ch_ref", "paid": True, "status": "succeeded", "amount": 4900, "amount_refunded": 4900, "currency": "eur", "created": 1798475160, "payment_intent": "pi_ah_1"},
        # Must be INCLUDED (autohaus 49 EUR)
        {"id": "ch_ah", "paid": True, "status": "succeeded", "amount": 4900, "amount_refunded": 0, "currency": "eur", "created": 1786527768, "payment_intent": "pi_ah_1"},
        # Must be INCLUDED (lovable 250 TRY -> EUR converted cleanly)
        {"id": "ch_lov", "paid": True, "status": "succeeded", "amount": 25000, "amount_refunded": 0, "currency": "try", "created": 1760530000, "payment_intent": "pi_lov_1"},
        # Must be INCLUDED (partial refund -> net amount)
        {"id": "ch_part", "paid": True, "status": "succeeded", "amount": 10000, "amount_refunded": 2500, "currency": "eur", "created": 1786527768, "payment_intent": "pi_ah_1"},
    ]
    rows, stats = parse_stripe_charges_rows(
        charges,
        sessions=sessions,
        pf_order_ids={"pi_pf_id_match"},
        fx_to_eur={"EUR": 1.0, "TRY": 0.026},
    )
    assert stats["included"] == 3
    assert stats["skipped_profilfoto"] == 2
    assert stats["skipped_unpaid_or_refunded"] == 2

    by_id = {r["external_id"]: r for r in rows}
    assert by_id["stripe:ch_ah"]["source"] == "stripe"
    assert by_id["stripe:ch_ah"]["product"] == "stripe_autohaus"
    assert by_id["stripe:ch_ah"]["amount_eur"] == 49.0
    assert by_id["stripe:ch_ah"]["status"] == "paid"

    assert by_id["stripe:ch_lov"]["product"] == "stripe_lovable"
    assert by_id["stripe:ch_lov"]["amount_eur"] == pytest.approx(6.5, abs=0.01)
    assert by_id["stripe:ch_lov"]["metadata"]["original_currency"] == "TRY"
    assert by_id["stripe:ch_lov"]["metadata"]["original_amount"] == 250.0

    assert by_id["stripe:ch_part"]["amount_eur"] == 75.0


def test_collect_revenue_stripe_fail_closed_without_sessions(monkeypatch: pytest.MonkeyPatch):
    from scripts.cockpit_sync import sync_revenue

    def _fake_stripe(api_key, path, **kwargs):
        if path == "/v1/charges":
            return [{"id": "ch_1", "paid": True, "status": "succeeded", "amount": 2900, "currency": "eur", "created": 1798475160}], None
        return None, "Stripe HTTP 403 fuer /v1/checkout/sessions"

    monkeypatch.setattr(sync_revenue, "fetch_stripe_list", _fake_stripe)
    cfg = SyncConfig(stripe_secret_key="rk_test_dummy")
    res = sync_revenue.collect_revenue(cfg)
    assert res.records["revenue_events"] == []
    assert any(g.metric == "stripe_sessions_unavailable" for g in res.gaps)


# ── 4. Fail-Soft Orchestrator & CLI Dry-Run ──────────────────────────────────


def test_run_sync_fail_soft_records_gaps(tmp_path: Path):
    cfg = SyncConfig(
        pg_dsn=None,
        nb_supabase_url=None,
        nb_supabase_key=None,
        pf_supabase_url=None,
        pf_supabase_key=None,
        claude_dir=tmp_path / "missing_claude",
        projects_dir=tmp_path / "missing_projects",
        skills_dir=tmp_path / "missing_skills",
    )
    summary = run_sync(cfg, dry_run=True)
    assert summary["dry_run"] is True
    assert summary["gaps_count"] >= 5
    areas_with_gaps = {g["area"] for g in summary["gaps"]}
    assert {"retention", "seo", "outreach", "revenue"} <= areas_with_gaps


def test_sync_all_cli_dry_run_exits_zero(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys):
    monkeypatch.setenv("COCKPIT_CLAUDE_DIR", str(tmp_path / "c"))
    monkeypatch.setenv("COCKPIT_PROJECTS_DIR", str(tmp_path / "p"))
    monkeypatch.setenv("COCKPIT_SKILLS_DIR", str(tmp_path / "s"))
    monkeypatch.delenv("COCKPIT_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CRM_SUPABASE_URL", raising=False)
    monkeypatch.delenv("PFAPP_SUPABASE_URL", raising=False)

    rc = sync_all_main(["--dry-run", "--only", "seo", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["only"] == "seo"
    assert payload["dry_run"] is True


def test_import_desktop_payload_loads_gzip_and_json(tmp_path: Path):
    import gzip
    from scripts.cockpit_sync.import_desktop_payload import load_payload

    sample = {"outreach_daily": [{"channel": "initiativ", "sent": 3}]}
    gz_file = tmp_path / "payload.json.gz"
    with gzip.open(gz_file, "wt", encoding="utf-8") as fh:
        json.dump(sample, fh)
    assert load_payload(gz_file) == sample

    plain_file = tmp_path / "payload.json"
    plain_file.write_text(json.dumps(sample), encoding="utf-8")
    assert load_payload(plain_file) == sample


# ── 5. SQL Schema Syntax & Safety Checks ─────────────────────────────────────


def test_cockpit_schema_sql_syntax_and_idempotency():
    sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    assert "CREATE SCHEMA IF NOT EXISTS cockpit;" in sql

    required_tables = [
        "cockpit.content_pieces",
        "cockpit.content_snapshots",
        "cockpit.seo_daily",
        "cockpit.seo_keywords",
        "cockpit.seo_pages",
        "cockpit.outreach_daily",
        "cockpit.revenue_events",
        "cockpit.data_gaps",
    ]
    for tbl in required_tables:
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in sql, f"Missing {tbl}"

    # Must NEVER drop tables or touch existing quickly.* / content_studio.* schemas
    sql_no_comments = "\n".join(
        line for line in sql.splitlines() if not line.strip().startswith("--")
    )
    assert not re.search(r"\bDROP\s+(TABLE|SCHEMA)\b", sql_no_comments, re.IGNORECASE)
    assert "quickly." not in sql_no_comments
    assert "content_studio." not in sql_no_comments

    # Balanced parentheses and single quotes
    assert sql_no_comments.count("(") == sql_no_comments.count(")")
    assert sql_no_comments.count("'") % 2 == 0
