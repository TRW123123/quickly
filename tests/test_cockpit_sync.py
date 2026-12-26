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
    assert rows[0]["day"] == date(2026, 12, 21)
    assert rows[0]["clicks"] == 1773
    assert rows[0]["geo_citations"] == 453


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
