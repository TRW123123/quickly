"""Tests for 1-Gehirn-System (`/api/mobile/hub/gehirn`, `/gehirn/timeline`),
5-Number Cash Header (`/api/mobile/hub/cash-summary`), and Revenue Bugfixes.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import get_db
from app.main import app
from app.services import cockpit_service as svc
from scripts.cockpit_sync.common import SupabaseRestClient, SyncConfig
from scripts.cockpit_sync.sync_revenue import (
    collect_revenue,
    parse_angebote_rows,
    parse_app_downloads_rows,
    parse_crm_deals_rows,
    parse_profilfoto_orders_rows,
)

USER = SimpleNamespace(id=1, username="safak", role="admin")
FIXED_TODAY = date(2026, 12, 27)
_REAL_ASYNC_CLIENT = httpx.AsyncClient


@pytest.fixture(autouse=True)
def _reset_cockpit_state(monkeypatch):
    svc.clear_cache()
    svc.clear_gehirn_runtime_store()
    monkeypatch.delenv("GEHIRN_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("CRM_SUPABASE_URL", "https://crm.example.test")
    monkeypatch.setenv("CRM_SUPABASE_SERVICE_ROLE_KEY", "test-crm-service-key")
    monkeypatch.setenv("PFAPP_SUPABASE_URL", "https://pfapp.example.test")
    monkeypatch.setenv("PFAPP_SUPABASE_SERVICE_ROLE_KEY", "test-pfapp-service-key")
    monkeypatch.setattr(svc, "_berlin_today", lambda: FIXED_TODAY)
    yield
    svc.clear_cache()
    svc.clear_gehirn_runtime_store()
    app.dependency_overrides.clear()


def _patch_httpx(monkeypatch, handler):
    transport = httpx.MockTransport(handler)

    def _factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(svc.httpx, "AsyncClient", _factory)


def _mock_cash_handler(*, empty_pf_orders: bool = False):
    today_s = FIXED_TODAY.isoformat()
    yesterday_s = (FIXED_TODAY - timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "pfapp.example.test":
            if path.endswith("/rest/v1/orders"):
                if empty_pf_orders:
                    return httpx.Response(200, json=[], request=request)
                return httpx.Response(
                    200,
                    json=[
                        {"id": "o1", "amount_cents": 2900, "status": "paid", "created_at": f"{today_s}T09:00:00Z"},
                        {"id": "o2", "amount_cents": 499, "status": "paid", "created_at": f"{yesterday_s}T11:00:00Z"},
                        {"id": "o3", "amount_cents": 2900, "status": "pending", "created_at": f"{today_s}T10:00:00Z"},
                        {"id": "o4", "amount_cents": 2900, "status": "expired", "created_at": f"{yesterday_s}T15:00:00Z"},
                    ],
                    request=request,
                )
            if path.endswith("/rest/v1/photo_generations"):
                return httpx.Response(
                    200,
                    json=[
                        {"user_id": "u-1", "created_at": f"{today_s}T08:00:00Z"},
                        {"user_id": "u-2", "created_at": f"{yesterday_s}T12:00:00Z"},
                        {"user_id": "u-1", "created_at": f"{today_s}T08:10:00Z"},
                    ],
                    request=request,
                )
            return httpx.Response(404, json={}, request=request)

        # NanoBanana CRM
        if path.endswith("/rest/v1/angebote"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ang-1",
                        "doc_type": "angebot",
                        "title": "Social Media Paket",
                        "client_name": "Autohaus Test",
                        "amount_net": 1800,
                        "status": "neu",
                        "company": "ki",
                        "created_at": f"{today_s}T08:30:00Z",
                    },
                    {
                        "id": "rech-1",
                        "doc_type": "rechnung",
                        "title": "Monatsbetreuung",
                        "client_name": "Kunde Aktiv",
                        "amount_net": 600,
                        "status": "bezahlt",
                        "company": "ki",
                        "created_at": f"{yesterday_s}T09:00:00Z",
                    },
                ],
                request=request,
            )
        if path.endswith("/rest/v1/contacts"):
            return httpx.Response(
                200,
                json=[
                    {"id": "c1", "overall_status": "hot", "updated_at": f"{today_s}T10:00:00Z"},
                    {"id": "c2", "overall_status": "meeting", "updated_at": f"{yesterday_s}T14:00:00Z"},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/deals"):
            return httpx.Response(
                200,
                json=[
                    # June/July 2026 zombie deals (>90 days old)
                    {"id": "z1", "value": 3500, "status": "open", "created_at": "2026-07-29T10:00:00Z", "updated_at": "2026-07-29T10:00:00Z"},
                    {"id": "z2", "value": 0, "status": "open", "created_at": "2026-06-15T10:00:00Z", "updated_at": "2026-06-15T10:00:00Z"},
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_kikarte_trichter"):
            return httpx.Response(
                200,
                json=[{"ist_gesamt": True, "gefolgt_pdf": 12, "crm_heiss": 3}],
                request=request,
            )
        return httpx.Response(404, json={}, request=request)

    return handler


def _make_client(session):
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


# ── 1. Auth Protection ───────────────────────────────────────────────────────


def test_gehirn_and_cash_endpoints_require_auth():
    client = TestClient(app)
    assert client.get("/api/mobile/hub/gehirn").status_code == 401
    assert client.post(
        "/api/mobile/hub/gehirn/timeline",
        json={"projekt_id": "P099", "typ": "DECISION", "titel": "Test"},
    ).status_code == 401
    assert client.get("/api/mobile/hub/cash-summary").status_code == 401


# ── 2. /api/mobile/hub/gehirn & /timeline ────────────────────────────────────


@pytest.mark.asyncio
async def test_gehirn_index_loads_all_projects_and_filters(session):
    client = _make_client(session)
    resp = client.get("/api/mobile/hub/gehirn")
    assert resp.status_code == 200
    body = resp.json()
    assert body["area"] == "gehirn"
    assert body["counts"]["total"] >= 28
    assert body["live_schalter"]["bau_stopp"] is True
    assert "ki.karte" in body["live_schalter"]["s21_an"]

    ids = {p["id"] for p in body["projekte"]}
    for required in ("P001", "P003", "P008", "P013", "P022", "P099", "P100", "P101"):
        assert required in ids

    # Search filter #99
    r99 = client.get("/api/mobile/hub/gehirn", params={"q": "#99"})
    assert r99.status_code == 200
    p99_list = r99.json()["projekte"]
    assert len(p99_list) == 1
    assert p99_list[0]["id"] == "P099"
    assert len(p99_list[0]["timeline"]) >= 4
    assert any("linkedin_posts" in str(a.get("pfad_oder_url")) for a in p99_list[0]["daten_anker"])

    # Status filter GESPERRT
    r_locked = client.get("/api/mobile/hub/gehirn", params={"status": "GESPERRT"})
    assert r_locked.status_code == 200
    assert all(p["status"] == "GESPERRT" for p in r_locked.json()["projekte"])

    # Typ filter SWARM
    r_swarm = client.get("/api/mobile/hub/gehirn", params={"typ": "SWARM"})
    assert r_swarm.status_code == 200
    assert len(r_swarm.json()["projekte"]) >= 10


@pytest.mark.asyncio
async def test_gehirn_timeline_post_appends_and_validates(session):
    client = _make_client(session)

    # Append valid milestone
    post_resp = client.post(
        "/api/mobile/hub/gehirn/timeline",
        json={
            "projekt_id": "P099",
            "datum": "2026-12-27",
            "typ": "DECISION",
            "titel": "Walkthrough-Video Freigabe",
            "zusammenfassung": "Safak nimmt 60s EN-Walkthrough auf.",
            "quelle": "test-suite",
        },
    )
    assert post_resp.status_code == 201
    created = post_resp.json()
    assert created["ok"] is True
    assert created["projekt_id"] == "P099"
    assert created["entry"]["titel"] == "Walkthrough-Video Freigabe"

    # Verify visible in subsequent GET
    after = client.get("/api/mobile/hub/gehirn", params={"q": "P099"}).json()
    titles = [t["titel"] for t in after["projekte"][0]["timeline"]]
    assert "Walkthrough-Video Freigabe" in titles

    # Unknown project -> 404
    r404 = client.post(
        "/api/mobile/hub/gehirn/timeline",
        json={"projekt_id": "P999", "typ": "DECISION", "titel": "Missing"},
    )
    assert r404.status_code == 404

    # Secret blocked -> 400
    r400 = client.post(
        "/api/mobile/hub/gehirn/timeline",
        json={
            "projekt_id": "P099",
            "typ": "AUDIT",
            "titel": "Leaked key sk_live_1234567890abcdef",
        },
    )
    assert r400.status_code == 400


# ── 3. /api/mobile/hub/cash-summary & Revenue Fixes ─────────────────────────


@pytest.mark.asyncio
async def test_cash_summary_returns_5_numbers_excludes_zombies_and_counts_all_checkouts(
    monkeypatch, session
):
    _patch_httpx(monkeypatch, _mock_cash_handler(empty_pf_orders=False))
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/cash-summary", params={"period": "14d"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["area"] == "cash_summary"
    assert body["period"] == "14d"

    metrics = {m["key"]: m["value"] for m in body["metrics"]}
    assert set(metrics.keys()) == {
        "paid_revenue_eur",
        "checkouts_started",
        "warm_replies",
        "qualified_test_starts",
        "appointments_offers",
    }
    # 29.00 + 4.99 (profilfoto paid) + 600.00 (paid rechnung) = 633.99 (NO 3500 zombie deal!)
    assert metrics["paid_revenue_eur"] == pytest.approx(633.99, abs=0.01)
    # 4 orders total (paid + paid + pending + expired)
    assert metrics["checkouts_started"] == 4
    # 1 hot contact (fallback when outreach_daily empty)
    assert metrics["warm_replies"] == 1
    # 2 distinct photo_generations users + 12 ki.karte PDFs = 14
    assert metrics["qualified_test_starts"] == 14
    # 1 angebot + 1 meeting contact = 2
    assert metrics["appointments_offers"] == 2
    assert body["meta"]["zombie_deals_excluded"] == 2
    assert len(body["spuren"]) == 3


@pytest.mark.asyncio
async def test_cash_summary_surfaces_rls_zero_row_gap(monkeypatch, session):
    _patch_httpx(monkeypatch, _mock_cash_handler(empty_pf_orders=True))
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/cash-summary", params={"period": "yesterday"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["period"] == "yesterday"
    assert any("RLS" in g["metric"] for g in body["gaps"])


def test_sync_revenue_bugfixes_amount_net_zombies_and_rls_zero(monkeypatch):
    # Bug 2: real claw.angebote column names (`amount_net`, `company`, `client_name`, `doc_type`)
    rows = parse_angebote_rows(
        [
            {
                "id": "a-real",
                "doc_type": "rechnung",
                "number": "DE 2026-0086",
                "title": "Betreuung",
                "client_name": "Küchen Palast",
                "amount_net": 600,
                "status": "neu",
                "company": "ki",
                "created_at": "2026-12-07T09:37:43Z",
            }
        ]
    )
    assert len(rows) == 1
    assert rows[0]["amount_eur"] == 600.0
    assert rows[0]["product"] == "rechnung_ki"
    assert rows[0]["metadata"]["kunde"] == "Küchen Palast"

    # Bug 3: Zombie deal flag (>90 days old open deal)
    deals = parse_crm_deals_rows(
        [
            {"id": "old", "value": 3500, "status": "open", "updated_at": "2026-07-29"},
            {"id": "fresh", "value": 1200, "status": "open", "updated_at": "2026-12-20"},
        ],
        today=date(2026, 12, 27),
    )
    by_ext = {d["external_id"]: d for d in deals}
    assert by_ext["crm_deal:old"]["metadata"]["is_zombie"] is True
    assert by_ext["crm_deal:fresh"]["metadata"]["is_zombie"] is False

    # Bug 1: Zero-row RLS sanity gap in collect_revenue
    def _fake_fetch(self, table: str, schema: str = "public", select: str = "*", params=None, limit: int = 5000):
        if table == "orders":
            return [], None  # Silent HTTP 200 [] RLS block
        return [], None

    monkeypatch.setattr(SupabaseRestClient, "fetch_table", _fake_fetch)
    cfg = SyncConfig(
        nb_supabase_url="https://nb.example.test",
        nb_supabase_key="k",
        pf_supabase_url="https://pf.example.test",
        pf_supabase_key="k",
    )
    res = collect_revenue(cfg)
    assert any(g.metric == "profilfoto_v2_orders_rls_zero" for g in res.gaps)


# ── 4. Regression Tests for Brutal-Audit Q-01, Q-02, Q-03, Q-05, Q-19 ───────


def test_q05_parse_profilfoto_orders_strict_unit_conversion():
    rows = parse_profilfoto_orders_rows(
        [
            {"id": "c1", "amount_cents": 199, "status": "paid", "created_at": "2026-12-27"},
            {"id": "c2", "amount_cents": 200, "status": "paid", "created_at": "2026-12-27"},
            {"id": "c3", "amount_cents": 990, "status": "paid", "created_at": "2026-12-27"},
            {"id": "c4", "amount_cents": 0, "status": "paid", "created_at": "2026-12-27"},
            {"id": "c5", "amount_cents": -199, "status": "refunded", "created_at": "2026-12-27"},
            {"id": "e1", "amount_eur": 299, "status": "paid", "created_at": "2026-12-27"},
            {"id": "e2", "amount": 299, "status": "paid", "created_at": "2026-12-27"},
            {"id": "e3", "amount": 2990, "amount_unit": "cents", "status": "paid", "created_at": "2026-12-27"},
        ]
    )
    by_id = {r["external_id"]: r["amount_eur"] for r in rows}
    assert by_id["pf_order:c1"] == pytest.approx(1.99, abs=0.001)
    assert by_id["pf_order:c2"] == pytest.approx(2.00, abs=0.001)
    assert by_id["pf_order:c3"] == pytest.approx(9.90, abs=0.001)
    assert by_id["pf_order:c4"] == pytest.approx(0.00, abs=0.001)
    assert by_id["pf_order:c5"] == pytest.approx(-1.99, abs=0.001)
    assert by_id["pf_order:e1"] == pytest.approx(299.00, abs=0.001)
    assert by_id["pf_order:e2"] == pytest.approx(299.00, abs=0.001)
    assert by_id["pf_order:e3"] == pytest.approx(29.90, abs=0.001)


@pytest.mark.asyncio
async def test_q01_cash_summary_deduplicates_rechnung_and_linked_crm_deal(monkeypatch, session):
    _patch_httpx(monkeypatch, _mock_cash_handler(empty_pf_orders=False))

    # Simulate cockpit.revenue_events ALSO containing the same paid Rechnung (rech-1, 600 EUR)
    # AND a linked won CRM deal (deal-1, offer_id='rech-1', 600 EUR)
    # AND the same profilfoto orders (o1 29 EUR, o2 4.99 EUR).
    fake_rev_rows = [
        {
            "source": "angebot",
            "product": "rechnung_ki",
            "day": FIXED_TODAY - timedelta(days=1),
            "amount_eur": 600.0,
            "quantity": 1,
            "status": "paid",
            "external_id": "angebot:rech-1",
            "metadata": {"doc_type": "rechnung", "number": "DE 2026-0099"},
        },
        {
            "source": "sonstige",
            "product": "Monatsbetreuung",
            "day": FIXED_TODAY - timedelta(days=1),
            "amount_eur": 600.0,
            "quantity": 1,
            "status": "paid",
            "external_id": "crm_deal:deal-1",
            "metadata": {"offer_id": "rech-1", "is_zombie": False},
        },
        {
            "source": "profilfoto_v2",
            "product": "Pro",
            "day": FIXED_TODAY,
            "amount_eur": 29.0,
            "quantity": 1,
            "status": "paid",
            "external_id": "pf_order:o1",
            "metadata": {},
        },
    ]

    async def _fake_query(db, sql, params=None):
        if "cockpit.revenue_events" in sql:
            return fake_rev_rows
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_query)
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/cash-summary", params={"period": "14d"})
    assert resp.status_code == 200
    body = resp.json()
    metrics = {m["key"]: m["value"] for m in body["metrics"]}
    # MUST be 29.00 + 4.99 + 600.00 = 633.99 (NOT 1233.99 and NOT 1833.99!)
    assert metrics["paid_revenue_eur"] == pytest.approx(633.99, abs=0.01)
    assert body["meta"]["paid_dedup_skipped"] == 3


@pytest.mark.asyncio
async def test_q02_gehirn_timeline_returns_503_on_postgres_error_no_ram_fallback(monkeypatch, session):
    # Simulate Postgres dialect where memory fallback MUST be forbidden
    monkeypatch.setattr(svc, "_is_gehirn_memory_fallback_allowed", lambda db: False)

    class _FailingPostgresSession:
        def __init__(self):
            self.info = {}

        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        async def execute(self, *args, **kwargs):
            raise RuntimeError("simulated postgres connection refused")

        async def commit(self):
            pass

        async def rollback(self):
            pass

    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_failing_db():
        yield _FailingPostgresSession()

    app.dependency_overrides[get_db] = _override_failing_db

    # Ensure GET still reads seed JSON even when query returns None
    async def _fake_query(db, sql, params=None):
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_query)
    client = TestClient(app)

    resp = client.post(
        "/api/mobile/hub/gehirn/timeline",
        json={
            "projekt_id": "P099",
            "datum": "2026-12-27",
            "typ": "DECISION",
            "titel": "Darf nicht im RAM landen",
        },
    )
    assert resp.status_code == 503
    assert "Datenbank" in resp.json()["detail"]

    # Confirm nothing leaked into runtime RAM fallback store
    assert svc._gehirn_runtime_timeline == {}


@pytest.mark.asyncio
async def test_q03_and_q19_gehirn_merges_single_pg_row_with_all_31_seed_projects(monkeypatch, session):
    async def _fake_query(db, sql, params=None):
        if "FROM cockpit.gehirn_projekte" in sql:
            return [
                {
                    "id": "P099",
                    "nr": 99,
                    "name": "LinkedIn Safak (EN · safak-en)",
                    "kategorie": "LinkedIn & B2B Pipeline",
                    "status": "AKTIV",
                    "kurzstand": "Postgres Override Stand",
                    "owner_modell": "Codex (Astra) + Claude",
                    "daten_anker": [],
                }
            ]
        if "FROM cockpit.gehirn_timeline" in sql:
            return [
                {
                    "id": 42,
                    "projekt_id": "P099",
                    "datum": FIXED_TODAY,
                    "typ": "DECISION",
                    "titel": "Neuer Postgres Meilenstein",
                    "zusammenfassung": "Bleibt neben historischen JSON-Einträgen sichtbar.",
                    "quelle": "pg-test",
                    "author_modell": "safak",
                }
            ]
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_query)
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/gehirn")
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "postgres_merged"
    # All 31 projects MUST stay visible even though Postgres only has 1 row!
    assert body["counts"]["total"] == 31
    # Historical 72 entries + 1 new Postgres entry = 73!
    assert body["counts"]["timeline_total"] >= 73

    p99 = next(p for p in body["projekte"] if p["id"] == "P099")
    assert p99["kurzstand"] == "Postgres Override Stand"
    # Seed daten_anker preserved when Postgres row had []
    assert len(p99["daten_anker"]) > 0
    titles = [t["titel"] for t in p99["timeline"]]
    assert "Neuer Postgres Meilenstein" in titles
    # Historical JSON timeline entries for P099 MUST still be present!
    assert len(p99["timeline"]) >= 5


# ── 5. Regression Tests for Final Opus Re-Audit P0 Fixes ────────────────────


def test_appstore_platform_key_prevents_ios_android_collision():
    rows = parse_app_downloads_rows(
        [
            {"app_name": "Motor Check", "platform": "ios", "day": "2026-12-27", "downloads": 12, "revenue_eur": 49.99},
            {"app_name": "Motor Check", "platform": "android", "day": "2026-12-27", "downloads": 8, "revenue_eur": 29.99},
        ]
    )
    by_ext = {r["external_id"]: r for r in rows}
    assert "appstore:ios:Motor Check:2026-12-27" in by_ext
    assert "appstore:android:Motor Check:2026-12-27" in by_ext
    assert len(by_ext) == 2
    assert by_ext["appstore:ios:Motor Check:2026-12-27"]["amount_eur"] == pytest.approx(49.99)
    assert by_ext["appstore:android:Motor Check:2026-12-27"]["amount_eur"] == pytest.approx(29.99)


def test_collect_revenue_skips_crm_deals_when_angebote_fetch_fails(monkeypatch):
    def _fake_fetch(self, table: str, schema: str = "public", select: str = "*", params=None, limit: int = 5000):
        if table == "angebote":
            return None, "HTTP 500"
        if table == "deals":
            return [{"id": "d-100", "value": 999, "status": "won", "updated_at": "2026-12-27"}], None
        return [], None

    monkeypatch.setattr(SupabaseRestClient, "fetch_table", _fake_fetch)
    cfg = SyncConfig(
        nb_supabase_url="https://nb.example.test",
        nb_supabase_key="k",
        pf_supabase_url="https://pf.example.test",
        pf_supabase_key="k",
    )
    res = collect_revenue(cfg)
    assert all(not r["external_id"].startswith("crm_deal:") for r in res.records["revenue_events"])
    assert any(g.metric == "crm_deals_skipped_angebote_unavailable" for g in res.gaps)
    assert res.counts["crm_deals_skipped_angebote_unavailable"] == 1


@pytest.mark.asyncio
async def test_q01_cash_summary_deduplicates_deal_via_deal_id_and_offer_bridge(monkeypatch, session):
    today_s = FIXED_TODAY.isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "pfapp.example.test":
            return httpx.Response(200, json=[], request=request)
        if path.endswith("/rest/v1/angebote"):
            return httpx.Response(
                200,
                json=[
                    # Offer row linked to deal-77
                    {"id": "off-77", "doc_type": "angebot", "deal_id": "deal-77", "amount_net": 1200, "status": "gesendet", "created_at": f"{today_s}T08:00:00Z"},
                    # Paid invoice with NO deal_id, linked to off-77 via offer_id
                    {"id": "inv-77", "doc_type": "rechnung", "number": "DE 2026-077", "offer_id": "off-77", "amount_net": 1200, "status": "paid", "created_at": f"{today_s}T09:00:00Z"},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/deals"):
            return httpx.Response(
                200,
                json=[
                    {"id": "deal-77", "value": 1200, "status": "won", "offer_id": "off-77", "created_at": f"{today_s}T08:00:00Z", "updated_at": f"{today_s}T09:00:00Z"},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/contacts"):
            return httpx.Response(200, json=[], request=request)
        if path.endswith("/rpc/profilfoto_lab_get_kikarte_trichter"):
            return httpx.Response(200, json=[], request=request)
        return httpx.Response(404, json={}, request=request)

    _patch_httpx(monkeypatch, handler)

    async def _fake_query(db, sql, params=None):
        if "cockpit.revenue_events" in sql:
            return [
                {
                    "source": "sonstige",
                    "product": "CRM Deal 77",
                    "day": FIXED_TODAY,
                    "amount_eur": 1200.0,
                    "quantity": 1,
                    "status": "paid",
                    "external_id": "crm_deal:deal-77",
                    "metadata": {"offer_id": "off-77", "is_zombie": False},
                }
            ]
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_query)
    client = _make_client(session)
    resp = client.get("/api/mobile/hub/cash-summary", params={"period": "14d"})
    assert resp.status_code == 200
    metrics = {m["key"]: m["value"] for m in resp.json()["metrics"]}
    # MUST be 1200.00 (NOT 2400.00!)
    assert metrics["paid_revenue_eur"] == pytest.approx(1200.0, abs=0.01)


def test_gehirn_memory_fallback_hard_blocked_in_prod_and_postgres(monkeypatch):
    monkeypatch.setenv("GEHIRN_ALLOW_MEMORY_FALLBACK", "1")
    # Postgres session MUST never allow memory fallback even with env var = 1
    pg_session = SimpleNamespace(get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
    assert svc._is_gehirn_memory_fallback_allowed(pg_session) is False

    # APP_ENV=production MUST never allow memory fallback even with db=None
    monkeypatch.setenv("APP_ENV", "production")
    assert svc._is_gehirn_memory_fallback_allowed(None) is False
    sqlite_session = SimpleNamespace(get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    assert svc._is_gehirn_memory_fallback_allowed(sqlite_session) is False

    # SQLite in non-prod test env is allowed
    monkeypatch.setenv("APP_ENV", "test")
    assert svc._is_gehirn_memory_fallback_allowed(sqlite_session) is True


# ── 6. Phase 2: Live GitHub Pull, naechster_schritt, WARTET_AUF_SAFAK & Signal-Inbox ──


def _gh_b64_payload(path: str, text_content: str) -> dict:
    import base64

    return {
        "name": path.split("/")[-1],
        "path": path,
        "encoding": "base64",
        "content": base64.b64encode(text_content.encode("utf-8")).decode("ascii"),
        "html_url": f"https://github.com/TRW123123/safak-gehirn/blob/main/{path}",
    }


@pytest.mark.asyncio
async def test_gehirn_github_live_pull_caches_and_parses_signal_inbox(monkeypatch, session):
    import json

    monkeypatch.setenv("GEHIRN_GITHUB_TOKEN", "test-token-value")
    monkeypatch.setenv("GEHIRN_GITHUB_REPO", "TRW123123/safak-gehirn")
    monkeypatch.setenv("GEHIRN_GITHUB_BRANCH", "main")

    live_index = {
        "schema_version": 1,
        "updated_at": "2027-01-01T12:00:00Z",
        "projekte": [
            {
                "id": "P200",
                "nr": 200,
                "name": "Quickly Cockpit Phase 2",
                "kategorie": "System",
                "status": "WARTET_AUF_SAFAK",
                "kurzstand": "Live-Pull und Signal-Inbox lokal gebaut.",
                "naechster_schritt": "Safak gibt Go für Deploy auf n8n-eu-frankfurt.",
                "owner_modell": "Antigravity + Claude",
                "daten_anker": [],
                "timeline": [
                    {
                        "datum": "2027-01-01",
                        "typ": "MILESTONE",
                        "author": "codex-cloud",
                        "titel": "Phase 2 umgesetzt",
                        "zusammenfassung": "GitHub Live-Pull + Signal-Inbox aktiv.",
                        "quelle": "commit:abc1234",
                    }
                ],
            }
        ],
    }
    live_schalter = {
        "bau_stopp": True,
        "bau_stopp_bis": "2027-01-10",
        "guard_modus": "warn",
        "s21_an": ["ki.karte", "autohaus.video"],
        "s21_s9_gesperrt": ["seo.geo.mit.claude"],
        "cloud_fabriken": "AUS",
    }
    sig_hermes = """# Backlinks R3 profilfoto-ki.de

- **Bot:** `chief-bot`
- **Zeit (UTC):** 2026-12-30T10:00:00+00:00

3 Verzeichnisse eingereicht, keine Fehler.
"""
    sig_heartbeat = """---
titel: "Heartbeat: CTR Hebel auf profilfoto-ki.de"
datum: "2027-01-01"
zeit: "2027-01-01T08:05:00Z"
absender: "hermes-heartbeat"
typ: "HEARTBEAT"
status: "offen"
projekt_id: "P008"
---

# Heartbeat: CTR Hebel auf profilfoto-ki.de

CTR auf /bewerbungsfoto-ki fiel um 32% bei stabiler Position 3.1.
"""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        p = request.url.path
        if p.endswith("/contents/gehirn-index.json"):
            return httpx.Response(200, json=_gh_b64_payload("gehirn-index.json", json.dumps(live_index)), request=request)
        if p.endswith("/contents/LIVE-SCHALTER.json"):
            return httpx.Response(200, json=_gh_b64_payload("LIVE-SCHALTER.json", json.dumps(live_schalter)), request=request)
        if p.endswith("/contents/eingang"):
            return httpx.Response(
                200,
                json=[
                    {"type": "file", "name": "LIESMICH.md", "path": "eingang/LIESMICH.md"},
                    {"type": "file", "name": "hermes-2026-12-30-r3.md", "path": "eingang/hermes-2026-12-30-r3.md"},
                    {"type": "file", "name": "2027-01-01-heartbeat-ctr.md", "path": "eingang/2027-01-01-heartbeat-ctr.md"},
                ],
                request=request,
            )
        if p.endswith("/contents/eingang/hermes-2026-12-30-r3.md"):
            return httpx.Response(200, json=_gh_b64_payload("eingang/hermes-2026-12-30-r3.md", sig_hermes), request=request)
        if p.endswith("/contents/eingang/2027-01-01-heartbeat-ctr.md"):
            return httpx.Response(200, json=_gh_b64_payload("eingang/2027-01-01-heartbeat-ctr.md", sig_heartbeat), request=request)
        return httpx.Response(404, json={}, request=request)

    _patch_httpx(monkeypatch, handler)
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/gehirn")
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "github_live"
    assert body["github_sync"]["live"] is True
    assert body["counts"]["total"] == 1
    assert body["counts"]["by_status"]["WARTET_AUF_SAFAK"] == 1
    assert body["counts"]["eingang_total"] == 2
    assert body["counts"]["eingang_offen"] == 2

    proj = body["projekte"][0]
    assert proj["id"] == "P200"
    assert proj["status"] == "WARTET_AUF_SAFAK"
    assert proj["naechster_schritt"] == "Safak gibt Go für Deploy auf n8n-eu-frankfurt."
    assert proj["timeline"][0]["author_modell"] == "codex-cloud"

    # LIESMICH.md excluded, sorted newest first (Heartbeat 2027-01-01 before Hermes 2026-12-30)
    eingang = body["eingang"]
    assert len(eingang) == 2
    assert eingang[0]["datei"] == "2027-01-01-heartbeat-ctr.md"
    assert eingang[0]["typ"] == "HEARTBEAT"
    assert eingang[0]["projekt_id"] == "P008"
    assert "CTR auf /bewerbungsfoto-ki" in eingang[0]["auszug"]
    assert eingang[1]["typ"] == "HERMES"

    # Second request with different filter hits 5-minute GitHub snapshot cache (0 new GitHub calls)
    calls_before = len(calls)
    r_wait = client.get("/api/mobile/hub/gehirn", params={"status": "WARTET_AUF_SAFAK"})
    assert r_wait.status_code == 200
    assert len(r_wait.json()["projekte"]) == 1
    assert len(calls) == calls_before


@pytest.mark.asyncio
async def test_gehirn_github_offline_falls_back_cleanly_to_local_seed(monkeypatch, session):
    monkeypatch.setenv("GEHIRN_GITHUB_TOKEN", "test-token-value")

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "GitHub down"}, request=request)

    _patch_httpx(monkeypatch, failing_handler)
    client = _make_client(session)

    resp = client.get("/api/mobile/hub/gehirn")
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "seed_json"
    assert body["github_sync"]["enabled"] is True
    assert body["github_sync"]["live"] is False
    assert body["counts"]["total"] >= 28
