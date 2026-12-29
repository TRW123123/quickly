"""Pytest suite for the extended Cockpit API (`/api/mobile/hub/*`).

Covers:
- Auth protection (all 6 endpoints return 401 without session)
- Existing `/overview`, `/crm`, `/numbers` routes untouched
- Shared `ki.karte`-style JSON contract across all 5 area endpoints + `/gaps`
- Period filters (`7d`, `14d`, `30d`, `90d`, `all` + 422 on invalid)
- Channel/domain/brand/platform/segment filters
- Local Quickly alerts (auto-paused inbox >3% bounce, `unklassifiziert_echt` replies)
- Corrected `profilfoto-v2` uploader count from `photo_generations`
- 100-point YT retention curve normalization to 20 points
- Schema-first `cockpit.*` preference with automatic live fallback
- Strict fail-soft behavior when env vars are missing or upstreams fail (HTTP 402 / timeout)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import get_db
from app.main import app
from app.models import BounceEvent, CampaignLead, Inbox, LeadReply, ReplyInbox
from app.services import cockpit_service as svc
from tests.conftest import make_campaign, make_email_log, make_inbox, make_lead

USER = SimpleNamespace(id=1, username="safak", role="admin")
FIXED_TODAY = date(2026, 12, 26)
_REAL_ASYNC_CLIENT = httpx.AsyncClient


@pytest.fixture(autouse=True)
def _cockpit_env_and_cache(monkeypatch):
    svc.clear_cache()
    monkeypatch.setenv("CRM_SUPABASE_URL", "https://crm.example.test")
    monkeypatch.setenv("CRM_SUPABASE_SERVICE_ROLE_KEY", "test-crm-service-key")
    monkeypatch.setenv("PFAPP_SUPABASE_URL", "https://pfapp.example.test")
    monkeypatch.setenv("PFAPP_SUPABASE_SERVICE_ROLE_KEY", "test-pfapp-service-key")
    monkeypatch.setattr(svc, "_berlin_today", lambda: FIXED_TODAY)
    yield
    svc.clear_cache()
    app.dependency_overrides.clear()


def _patch_httpx(monkeypatch, handler: Callable[[httpx.Request], httpx.Response]):
    transport = httpx.MockTransport(handler)

    def _factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(svc.httpx, "AsyncClient", _factory)


def _mock_supabase_handler(
    *,
    crm_status: int = 200,
    pfapp_status: int = 200,
    crm_timeout: bool = False,
):
    today_s = FIXED_TODAY.isoformat()
    yesterday_s = (FIXED_TODAY - timedelta(days=1)).isoformat()
    prev_day_s = (FIXED_TODAY - timedelta(days=35)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        is_pfapp = request.url.host == "pfapp.example.test"

        if is_pfapp:
            if pfapp_status != 200:
                return httpx.Response(pfapp_status, json={"message": "quota exceeded"}, request=request)
            if path.endswith("/rpc/lab_product_funnel"):
                return httpx.Response(
                    200,
                    json=[{"visits": 28322, "signups": 640, "generations": 631, "buyers": 45}],
                    request=request,
                )
            if path.endswith("/rpc/lab_funnel_by_source"):
                return httpx.Response(
                    200,
                    json=[
                        {"source": "instagram", "signups": 220, "generating_users": 150, "buyers": 25, "revenue_cents": 40000},
                        {"source": "direct", "signups": 420, "generating_users": 264, "buyers": 20, "revenue_cents": 25362},
                    ],
                    request=request,
                )
            if path.endswith("/rpc/lab_clicks_daily"):
                return httpx.Response(
                    200,
                    json=[
                        {"day": today_s, "source": "instagram", "is_utm": True, "clicks": 35},
                        {"day": yesterday_s, "source": "tiktok", "is_utm": True, "clicks": 20},
                        {"day": today_s, "source": "unknown", "is_utm": False, "clicks": 500},
                    ],
                    request=request,
                )
            if path.endswith("/rest/v1/photo_generations"):
                return httpx.Response(
                    200,
                    json=[
                        {"user_id": "u-1"},
                        {"user_id": "u-1"},
                        {"user_id": "u-2"},
                        {"user_id": "u-3"},
                        {"user_id": "u-4"},
                    ],
                    request=request,
                )
            if path.endswith("/rest/v1/orders"):
                return httpx.Response(
                    200,
                    json=[
                        {"amount_cents": 2900, "status": "paid", "created_at": f"{today_s}T10:00:00Z"},
                        {"amount_cents": 4900, "status": "paid", "created_at": f"{yesterday_s}T12:00:00Z"},
                    ],
                    request=request,
                )
            return httpx.Response(404, json={"message": "unknown pfapp route"}, request=request)

        # NanoBanana (`CRM`)
        if crm_timeout:
            raise httpx.ReadTimeout("simulated timeout", request=request)
        if crm_status != 200:
            return httpx.Response(crm_status, json={"message": "payment required"}, request=request)

        if path.endswith("/rpc/profilfoto_lab_get_outreach_stats"):
            return httpx.Response(
                200,
                json=[
                    {
                        "channel": "insta_autohaus",
                        "label": "IG Autohaus",
                        "leads_researched": 2500,
                        "dms_sent": 2182,
                        "replies": 140,
                        "positive_replies": 32,
                        "warm_hot": 18,
                        "updated_at": yesterday_s,
                    },
                    {
                        "channel": "li_meltem",
                        "label": "LinkedIn Meltem",
                        "leads_researched": 500,
                        "dms_sent": 439,
                        "replies": 22,
                        "positive_replies": 5,
                        "warm_hot": 3,
                        "updated_at": "2026-12-08",
                    },
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_crm_funnel"):
            return httpx.Response(
                200,
                json=[{"channel": "insta_autohaus", "warm_hot": 18, "deals": 4}],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_seo_daily"):
            return httpx.Response(
                200,
                json=[
                    {"domain": "profilfoto-ki.de", "day": today_s, "clicks": 120, "impressions": 4000, "avg_position": 7.2},
                    {"domain": "profilfoto-ki.de", "day": prev_day_s, "clicks": 80, "impressions": 3000, "avg_position": 9.1},
                    {"domain": "autohaus-video.de", "day": today_s, "clicks": 20, "impressions": 1500, "avg_position": 14.5},
                    {"domain": "autohaus-video.de", "day": prev_day_s, "clicks": 60, "impressions": 2000, "avg_position": 11.0},
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_seo_extras"):
            return httpx.Response(
                200,
                json=[
                    {"domain": "profilfoto-ki.de", "geo_citations": 1307, "pages_built": 512},
                    {"domain": "autohaus-video.de", "geo_citations": 45, "pages_built": 0},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/gsc_url_index_status"):
            return httpx.Response(
                200,
                json=[
                    {"domain": "profilfoto-ki.de", "verdict": "PASS"},
                    {"domain": "profilfoto-ki.de", "verdict": "PASS"},
                    {"domain": "autohaus-video.de", "verdict": "FAIL"},
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_reels"):
            return httpx.Response(
                200,
                json=[
                    {
                        "piece_key": "PFS-080-IG",
                        "platform": "ig",
                        "views": 12000,
                        "ret_3s_pct": 68.5,
                        "completion_rate": 24.0,
                        "avg_watch_s": 14.2,
                        "utm_clicks": 42,
                        "hook_type": "contrast",
                        "published_at": yesterday_s,
                        "retention_curve": [100 - i * 4 for i in range(20)],
                    }
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_autohaus_reels"):
            return httpx.Response(200, json=[], request=request)
        if path.endswith("/rpc/profilfoto_lab_get_kiauto_reels"):
            return httpx.Response(200, json=[], request=request)
        if path.endswith("/rest/v1/yt_video_stats"):
            return httpx.Response(
                200,
                json=[
                    {
                        "video_id": "yt123",
                        "channel": "profilfoto",
                        "piece_key": "PFS-080-YT",
                        "views": 8000,
                        "avg_view_duration_s": 18.5,
                        "kurve": [round(1.0 - i * 0.007, 4) for i in range(100)],
                        "measured_at": today_s,
                    }
                ],
                request=request,
            )
        if path.endswith("/rest/v1/contacts"):
            return httpx.Response(
                200,
                json=[
                    {"id": "c1", "overall_status": "hot", "reminder_date": yesterday_s, "account": {"segment": "autohaus"}},
                    {"id": "c2", "overall_status": "warm", "reminder_date": today_s, "account": {"segment": "pratikyapayzeka"}},
                    {"id": "c3", "overall_status": "cold", "reminder_date": None, "account": {"segment": "pratikyapayzeka"}},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/deals"):
            return httpx.Response(
                200,
                json=[
                    {"id": "d1", "title": "Deal 1", "value": 3500, "status": "open", "stage": "qualifying", "offer_id": None, "reminder_date": yesterday_s, "account": {"segment": "autohaus"}},
                    {"id": "d2", "title": "Deal Won", "value": 660, "status": "won", "stage": "won", "offer_id": None, "reminder_date": None, "account": {"segment": "website"}},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/angebote"):
            return httpx.Response(
                200,
                json=[
                    {"id": "a1", "marke": "ki", "status": "neu", "netto_eur": 19033, "created_at": yesterday_s},
                    {"id": "a2", "marke": "st", "status": "neu", "netto_eur": 26900, "created_at": today_s},
                ],
                request=request,
            )
        if path.endswith("/rest/v1/app_downloads_daily"):
            return httpx.Response(
                200,
                json=[
                    {"app_name": "Motor Check NVH", "day": today_s, "downloads": 121},
                    {"app_name": "ViceDex", "day": today_s, "downloads": 118},
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_kikarte_trichter"):
            return httpx.Response(
                200,
                json=[
                    {
                        "ist_gesamt": True,
                        "aufrufe": 73444,
                        "kommentiert": 996,
                        "erste_dm": 986,
                        "knopf_geklickt": 479,
                        "gefolgt_pdf": 417,
                        "rollenfrage": 380,
                        "rolle_beantwortet": 181,
                        "nachfass_gesendet": 335,
                        "nachfass_beantwortet": 61,
                        "crm_kontakt": 88,
                        "crm_heiss": 8,
                    }
                ],
                request=request,
            )
        if path.endswith("/rpc/lab_site_clicks_daily"):
            return httpx.Response(
                200,
                json=[
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "ig", "is_utm": True, "clicks": 40},
                    {"day": yesterday_s, "site": "autohaus-video.de", "source": "youtube", "is_utm": True, "clicks": 15},
                ],
                request=request,
            )
        return httpx.Response(404, json={"message": f"unhandled {path}"}, request=request)

    return handler


def _assert_cockpit_contract(data: dict[str, Any], expected_area: str, expected_period: str = "30d"):
    assert data["area"] == expected_area
    assert data["period"] == expected_period
    assert isinstance(data["updated_at"], str) and "T" in data["updated_at"]

    assert isinstance(data["kpis"], list) and len(data["kpis"]) >= 1
    for k in data["kpis"]:
        assert {"key", "label", "value", "unit", "delta_pct"} <= set(k.keys())
        assert k["unit"] in {"count", "eur", "pct", "pos", "sec"}

    assert isinstance(data["funnel"], dict)
    assert isinstance(data["funnel"]["title"], str)
    assert isinstance(data["funnel"]["stages"], list) and len(data["funnel"]["stages"]) >= 1
    for st in data["funnel"]["stages"]:
        assert {"key", "label", "count", "parent", "rate_pct", "missing_reason"} <= set(st.keys())

    assert isinstance(data["series"], list)
    assert isinstance(data["breakdown"], list)
    assert isinstance(data["alerts"], list)
    for a in data["alerts"]:
        assert a["severity"] in {"warn", "error", "info"}
        assert "title" in a and "detail" in a
    assert isinstance(data["gaps"], list)
    for g in data["gaps"]:
        assert {"metric", "reason", "action"} <= set(g.keys())


# ── 1. Auth protection & existing routes ─────────────────────────────────────

def test_all_six_cockpit_endpoints_require_auth():
    client = TestClient(app)
    paths = [
        "/api/mobile/hub/outreach",
        "/api/mobile/hub/seo",
        "/api/mobile/hub/retention",
        "/api/mobile/hub/retention/channels",
        "/api/mobile/hub/crm-revenue",
        "/api/mobile/hub/funnels",
        "/api/mobile/hub/gaps",
        # Existing command_center routes must remain intact and protected
        "/api/mobile/hub/overview",
        "/api/mobile/hub/crm",
        "/api/mobile/hub/numbers",
    ]
    for path in paths:
        resp = client.get(path)
        assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"


# ── 2. Period filter validation ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_period_filter_validation_and_all_valid_periods(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    for p in ("7d", "14d", "30d", "90d", "all"):
        resp = client.get(f"/api/mobile/hub/seo?period={p}")
        assert resp.status_code == 200
        assert resp.json()["period"] == p

    bad = client.get("/api/mobile/hub/seo?period=999d")
    assert bad.status_code == 422


# ── 3. Outreach endpoint ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_outreach_endpoint_aggregates_quickly_and_supabase_with_alerts(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())

    inbox = await make_inbox(session, email="paused@ki-automatisieren.de")
    inbox.paused = True
    inbox.auto_paused_at = datetime(2026, 12, 25, 10, 0, 0)
    inbox.auto_pause_reason = "Bounce-Rate 4.2% > 3%"

    camp = await make_campaign(session, name="YouTube-Creator DACH")
    lead = await make_lead(session, email="creator@example.de")
    session.add(CampaignLead(campaign_id=camp.id, lead_id=lead.id))
    await make_email_log(
        session,
        lead_id=lead.id,
        campaign_id=camp.id,
        inbox_id=inbox.id,
        sent_at=datetime(2026, 12, 25, 9, 0, 0),
    )
    session.add(
        BounceEvent(
            email="bad@example.de",
            inbox_id=inbox.id,
            kind="hard",
            source="dsn",
            created_at=datetime(2026, 12, 25, 11, 0, 0),
        )
    )
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=datetime(2026, 12, 25, 12, 0, 0))
    session.add(lr)
    await session.flush()
    session.add(
        ReplyInbox(
            lead_reply_id=lr.id,
            lead_id=lead.id,
            campaign_id=camp.id,
            from_email="creator@example.de",
            subject="Re: Anfrage",
            snippet="Klingt interessant",
            received_at=datetime(2026, 12, 25, 12, 0, 0),
            classification="unklassifiziert_echt",
            is_positive=None,
            status="neu",
        )
    )
    await session.commit()

    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/outreach?period=30d&channel=all")
    assert resp.status_code == 200
    data = resp.json()
    _assert_cockpit_contract(data, "outreach", "30d")

    stages = {s["key"]: s for s in data["funnel"]["stages"]}
    assert stages["sent"]["count"] == 1 + 2182 + 439
    assert stages["replied"]["count"] == 1 + 140 + 22
    assert len(data["breakdown"]) == 3

    alert_titles = " ".join(a["title"] for a in data["alerts"])
    assert "auto-pausiert" in alert_titles.lower()
    assert "unklassifizierte" in alert_titles.lower()
    assert "li_meltem" in alert_titles.lower()

    # Channel filter: quickly only
    resp_q = client.get("/api/mobile/hub/outreach?period=30d&channel=quickly")
    assert resp_q.status_code == 200
    assert all(b["channel"] == "quickly" for b in resp_q.json()["breakdown"])


# ── 4. SEO endpoint ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_seo_endpoint_domains_winners_losers_and_pages_built(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/seo?period=30d&domain=all")
    assert resp.status_code == 200
    data = resp.json()
    _assert_cockpit_contract(data, "seo", "30d")

    by_dom = {b["domain"]: b for b in data["breakdown"]}
    assert by_dom["profilfoto-ki.de"]["trend"] == "winner"
    assert by_dom["profilfoto-ki.de"]["pages_built"] == 512
    assert by_dom["profilfoto-ki.de"]["geo_citations"] == 1307
    assert by_dom["autohaus-video.de"]["trend"] == "loser"

    # Domain filter
    resp_dom = client.get("/api/mobile/hub/seo?period=30d&domain=profilfoto-ki.de")
    assert resp_dom.status_code == 200
    assert len(resp_dom.json()["breakdown"]) == 1
    assert resp_dom.json()["breakdown"][0]["domain"] == "profilfoto-ki.de"
    assert resp_dom.json()["breakdown"][0]["domain_type"] == "own"
    assert resp_dom.json()["breakdown"][0]["is_client"] is False


@pytest.mark.asyncio
async def test_seo_endpoint_separates_own_and_client_domains(session, monkeypatch):
    today_s = FIXED_TODAY.isoformat()

    async def _fake_cockpit_query(db, sql, params=None):
        if "cockpit.seo_daily" in sql:
            return [
                {
                    "domain": "profilfoto-ki.de",
                    "day": today_s,
                    "clicks": 60,
                    "impressions": 9000,
                    "ctr": 0.0067,
                    "avg_position": 9.2,
                    "geo_citations": 120,
                    "pages_built": 515,
                },
                {
                    "domain": "bernsteincafe.de",
                    "day": today_s,
                    "clicks": 80,
                    "impressions": 2000,
                    "ctr": 0.04,
                    "avg_position": 5.1,
                    "geo_citations": 4,
                    "pages_built": 177,
                },
            ]
        return []

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_cockpit_query)
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    r_all = client.get("/api/mobile/hub/seo?period=30d&domain=all")
    assert r_all.status_code == 200
    d_all = r_all.json()
    _assert_cockpit_contract(d_all, "seo", "30d")
    by_dom = {b["domain"]: b for b in d_all["breakdown"]}
    assert by_dom["profilfoto-ki.de"]["domain_type"] == "own"
    assert by_dom["profilfoto-ki.de"]["is_client"] is False
    assert by_dom["bernsteincafe.de"]["domain_type"] == "client"
    assert by_dom["bernsteincafe.de"]["is_client"] is True
    assert d_all["segments"]["own"]["clicks"] == 60
    assert d_all["segments"]["client"]["clicks"] == 80

    svc.clear_cache()
    r_own = client.get("/api/mobile/hub/seo?period=30d&domain=own")
    assert r_own.status_code == 200
    assert [b["domain"] for b in r_own.json()["breakdown"]] == ["profilfoto-ki.de"]

    svc.clear_cache()
    r_client = client.get("/api/mobile/hub/seo?period=30d&domain=client")
    assert r_client.status_code == 200
    assert [b["domain"] for b in r_client.json()["breakdown"]] == ["bernsteincafe.de"]


# ── 5. Retention endpoint ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_retention_endpoint_normalizes_20pt_curves_and_filters(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/retention?period=30d&brand=profilfoto&platform=all")
    assert resp.status_code == 200
    data = resp.json()
    _assert_cockpit_contract(data, "retention", "30d")

    assert len(data["breakdown"]) == 2
    platforms_in_series = {s["platform"]: s for s in data["series"]}
    assert "ig" in platforms_in_series
    assert "yt" in platforms_in_series
    assert len(platforms_in_series["ig"]["points"]) == 20
    assert len(platforms_in_series["yt"]["points"]) == 20
    assert platforms_in_series["yt"]["points"][0] == pytest.approx(100.0, abs=0.5)

    # Platform filter
    resp_yt = client.get("/api/mobile/hub/retention?period=30d&brand=profilfoto&platform=yt")
    assert resp_yt.status_code == 200
    assert all(b["platform"] == "yt" for b in resp_yt.json()["breakdown"])


# ── 6. CRM & Revenue endpoint ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crm_revenue_endpoint_includes_angebote_paid_and_followups(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/crm-revenue?period=30d&segment=all")
    assert resp.status_code == 200
    data = resp.json()
    _assert_cockpit_contract(data, "crm_revenue", "30d")

    kpis = {k["key"]: k["value"] for k in data["kpis"]}
    assert kpis["angebote_eur"] == pytest.approx(45933.0)
    # 660 won deal + 78 EUR profilfoto-v2 orders
    assert kpis["paid_revenue_eur"] == pytest.approx(738.0)
    assert kpis["app_downloads"] == 239
    assert kpis["due_followups"] >= 2


# ── 7. Funnels endpoint ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_funnels_endpoint_11_stage_kikarte_and_corrected_uploaders(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/funnels?period=30d")
    assert resp.status_code == 200
    data = resp.json()
    _assert_cockpit_contract(data, "funnels", "30d")

    assert len(data["funnel"]["stages"]) == 11
    stages = {s["key"]: s for s in data["funnel"]["stages"]}
    assert stages["views"]["count"] == 73444
    assert stages["crm_hot"]["count"] == 8

    # Corrected uploader count from photo_generations: 4 distinct user_ids
    kpis = {k["key"]: k["value"] for k in data["kpis"]}
    assert kpis["pf_uploaders_corrected"] == 4
    assert kpis["utm_clicks_total"] == 35 + 20 + 40 + 15

    pf_item = next(b for b in data["breakdown"] if b.get("kind") == "product_funnel")
    assert pf_item["uploaders_corrected"] == 4
    assert pf_item["buyers"] == 45


# ── 8. Gaps endpoint ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_gaps_endpoint_consolidates_all_areas(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/gaps")
    assert resp.status_code == 200
    data = resp.json()
    assert data["area"] == "gaps"
    assert data["total_gaps"] == len(data["gaps"])
    assert data["total_gaps"] > 0
    assert isinstance(data["by_area"], dict)


# ── 9. Fail-soft: missing env vars & HTTP 402 / timeouts ─────────────────────

@pytest.mark.asyncio
async def test_fail_soft_when_env_vars_missing(session, monkeypatch):
    for var in (
        "CRM_SUPABASE_URL",
        "CRM_SUPABASE_KEY",
        "CRM_SUPABASE_SERVICE_ROLE_KEY",
        "PFAPP_SUPABASE_URL",
        "PFAPP_SUPABASE_KEY",
        "PFAPP_SUPABASE_SERVICE_ROLE_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    for path, area in (
        ("/api/mobile/hub/outreach", "outreach"),
        ("/api/mobile/hub/seo", "seo"),
        ("/api/mobile/hub/retention", "retention"),
        ("/api/mobile/hub/crm-revenue", "crm_revenue"),
        ("/api/mobile/hub/funnels", "funnels"),
    ):
        resp = client.get(path)
        assert resp.status_code == 200, f"Fail-soft failed for {path}: {resp.text}"
        data = resp.json()
        _assert_cockpit_contract(data, area, "30d")
        assert len(data["gaps"]) >= 1

    gaps_resp = client.get("/api/mobile/hub/gaps")
    assert gaps_resp.status_code == 200
    assert gaps_resp.json()["total_gaps"] >= 1


@pytest.mark.asyncio
async def test_fail_soft_on_http_402_and_timeout(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler(crm_status=402, pfapp_status=402))
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/seo?period=30d")
    assert resp.status_code == 200
    assert any("402" in g["reason"] for g in resp.json()["gaps"])

    svc.clear_cache()
    _patch_httpx(monkeypatch, _mock_supabase_handler(crm_timeout=True))
    resp2 = client.get("/api/mobile/hub/funnels?period=14d")
    assert resp2.status_code == 200
    assert any("Timeout" in g["reason"] for g in resp2.json()["gaps"])


# ── 10. Schema-first preference & curve normalization unit tests ─────────────

@pytest.mark.asyncio
async def test_schema_first_cockpit_outreach_daily_preferred(session, monkeypatch):
    async def _fake_cockpit_query(db, sql, params=None):
        if "cockpit.outreach_daily" in sql:
            return [
                {
                    "channel": "initiativ",
                    "campaign_key": "initiativ-gmx",
                    "day": FIXED_TODAY,
                    "leads_added": 40,
                    "sent": 38,
                    "delivered": 36,
                    "bounced": 2,
                    "replied": 5,
                    "positive_replies": 2,
                    "crm_converted": 1,
                    "deals_won": 0,
                }
            ]
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_cockpit_query)
    data = await svc.get_outreach_cockpit(session, period="30d", channel="all")
    _assert_cockpit_contract(data, "outreach", "30d")
    assert data["breakdown"][0]["channel"] == "initiativ"
    assert data["breakdown"][0]["sent"] == 38


def test_normalize_curve_20():
    yt_100 = [1.0 - i * 0.005 for i in range(100)]
    c20 = svc.normalize_curve_20(yt_100)
    assert len(c20) == 20
    assert c20[0] == 100.0
    assert c20[-1] == pytest.approx(50.5, abs=0.5)
    assert svc.normalize_curve_20([]) == []


# ── 11. Retention Channels, Selected Reel & Cross-Platform Enrichments ───────

@pytest.mark.asyncio
async def test_retention_channels_and_selected_reel_from_cockpit_schema(session, monkeypatch):
    today_s = FIXED_TODAY.isoformat()
    ig_curve = [100.0 - i * 3.0 for i in range(20)]
    yt_curve = [100.0 - i * 2.5 for i in range(20)]

    fake_rows = [
        {
            "piece_key": "KIA-093",
            "brand": "kiauto",
            "platform": "ig",
            "hook_type": "pain",
            "script_text": "Warum 90% der Betriebe Zeit verlieren\nUnd wie KI es löst.",
            "published_at": today_s,
            "external_id": "ig_93",
            "source_url": "https://instagram.com/reel/abc",
            "account_handle": "@ki_automatisieren",
            "metadata": {},
            "window_label": "latest",
            "measured_at": f"{today_s}T12:00:00Z",
            "views": 12000,
            "likes": 400,
            "comments": 20,
            "shares": 80,
            "saves": 50,
            "avg_watch_s": 14.2,
            "ret_3s_pct": 74.5,
            "ret_50_pct": 42.1,
            "completion_rate": 24.0,
            "skip_rate": 25.5,
            "utm_clicks": 12,
            "curve_20": ig_curve,
        },
        {
            "piece_key": "KIA-093",
            "brand": "kiauto",
            "platform": "yt",
            "hook_type": "pain",
            "script_text": "Warum 90% der Betriebe Zeit verlieren\nUnd wie KI es löst.",
            "published_at": today_s,
            "external_id": "dQw4w9WgXcQ",
            "source_url": "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "account_handle": "@ki_automatisieren",
            "metadata": {"video_id": "dQw4w9WgXcQ"},
            "window_label": "latest",
            "measured_at": f"{today_s}T12:00:00Z",
            "views": 5000,
            "likes": 180,
            "comments": 9,
            "shares": 15,
            "saves": 0,
            "avg_watch_s": 16.0,
            "ret_3s_pct": 80.0,
            "ret_50_pct": 51.0,
            "completion_rate": 31.0,
            "skip_rate": 20.0,
            "utm_clicks": 3,
            "curve_20": yt_curve,
        },
        {
            "piece_key": "PFS-101",
            "brand": "profilfoto",
            "platform": "tt",
            "hook_type": "contrast",
            "script_text": "Selfie vs Studio-Porträt",
            "published_at": today_s,
            "external_id": "tt_101",
            "source_url": None,
            "account_handle": "@profilfoto_ki",
            "metadata": {},
            "window_label": "latest",
            "measured_at": f"{today_s}T12:00:00Z",
            "views": 30000,
            "likes": 900,
            "comments": 30,
            "shares": 120,
            "saves": 70,
            "avg_watch_s": 11.5,
            "ret_3s_pct": 78.4,
            "ret_50_pct": 39.0,
            "completion_rate": 19.0,
            "skip_rate": 21.6,
            "utm_clicks": 40,
            "curve_20": None,
        },
        {
            "piece_key": "NEW-001",
            "brand": "custombrand",
            "platform": "ig",
            "hook_type": None,
            "script_text": None,
            "published_at": today_s,
            "external_id": "ig_new",
            "source_url": None,
            "account_handle": "custom.handle",
            "metadata": {},
            "window_label": "latest",
            "measured_at": f"{today_s}T12:00:00Z",
            "views": 1000,
            "likes": 10,
            "comments": 1,
            "shares": 2,
            "saves": 3,
            "avg_watch_s": 8.0,
            "ret_3s_pct": 60.0,
            "ret_50_pct": 30.0,
            "completion_rate": 15.0,
            "skip_rate": 40.0,
            "utm_clicks": 0,
            "curve_20": None,
        },
    ]

    async def _fake_cockpit_query(db, sql, params=None):
        if "cockpit.content_pieces" in sql:
            return fake_rows
        return None

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_cockpit_query)
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    # 1. Channels overview
    ch_resp = client.get("/api/mobile/hub/retention/channels?period=30d")
    assert ch_resp.status_code == 200
    ch_data = ch_resp.json()
    assert ch_data["period"] == "30d"
    by_brand = {c["brand"]: c for c in ch_data["channels"]}
    assert by_brand["profilfoto"]["label"] == "Profilfoto KI"
    assert by_brand["profilfoto"]["handle"] == "@profilfoto_ki"
    assert by_brand["profilfoto"]["reels_count"] == 1
    assert by_brand["profilfoto"]["curves_count"] == 0
    assert by_brand["profilfoto"]["total_views"] == 30000
    assert by_brand["profilfoto"]["avg_ret_3s_pct"] == pytest.approx(78.4, abs=0.1)

    assert by_brand["kiauto"]["label"] == "KI Automatisieren"
    assert by_brand["kiauto"]["handle"] == "@ki_automatisieren"
    assert by_brand["kiauto"]["reels_count"] == 1
    assert by_brand["kiauto"]["curves_count"] == 1
    assert by_brand["kiauto"]["total_views"] == 17000
    assert by_brand["kiauto"]["platforms"] == ["ig", "yt"]

    assert by_brand["custombrand"]["label"] == "Custombrand"
    assert by_brand["custombrand"]["handle"] == "@custom.handle"

    # 2. Retention with specific piece_key -> selected_reel + per-platform curves + thumb_url with yt_id
    r_resp = client.get("/api/mobile/hub/retention?period=30d&brand=kiauto&platform=all&piece_key=KIA-093")
    assert r_resp.status_code == 200
    r_data = r_resp.json()
    _assert_cockpit_contract(r_data, "retention", "30d")

    assert len(r_data["breakdown"]) == 2
    for row in r_data["breakdown"]:
        assert row["platforms"] == ["ig", "yt"]
        assert row["hook_text"] == "Warum 90% der Betriebe Zeit verlieren"
        assert row["thumb_url"] == "/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093&yt_id=dQw4w9WgXcQ"

    series_by_pl = {s["platform"]: s for s in r_data["series"]}
    assert set(series_by_pl.keys()) == {"ig", "yt"}
    assert series_by_pl["ig"]["sample_size"] == 1
    assert series_by_pl["ig"]["points"] == ig_curve
    assert series_by_pl["yt"]["points"] == yt_curve

    sr = r_data["selected_reel"]
    assert sr is not None
    assert sr["piece_key"] == "KIA-093"
    assert sr["brand"] == "kiauto"
    assert sr["thumb_url"] == "/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093&yt_id=dQw4w9WgXcQ"
    assert sr["hook_text"] == "Warum 90% der Betriebe Zeit verlieren"
    assert "Und wie KI es löst." in sr["script_text"]
    assert len(sr["platforms_detail"]) == 2
    ig_det = next(p for p in sr["platforms_detail"] if p["platform"] == "ig")
    assert ig_det["views"] == 12000
    assert ig_det["likes"] == 400
    assert ig_det["comments"] == 20
    assert ig_det["shares"] == 80
    assert ig_det["saves"] == 50
    assert ig_det["utm_clicks"] == 12


# ── 12. Public Mini-Thumbnail Proxy (SSRF guard, WebP resize, cache, 404) ───

def test_thumb_proxy_public_ssrf_webp_resize_fallback_and_404(monkeypatch, tmp_path):
    import io
    from PIL import Image

    monkeypatch.setattr(svc, "THUMB_CACHE_DIR", tmp_path / "thumb-cache")

    # Build a synthetic 720x1280 JPEG image
    src_img = Image.new("RGB", (720, 1280), color=(40, 120, 210))
    buf = io.BytesIO()
    src_img.save(buf, format="JPEG", quality=90)
    sample_jpg = buf.getvalue()

    calls: list[str] = []

    def _thumb_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if url == "https://crm.example.test/storage/v1/object/public/ugc-assets/lab-thumbs/kiauto/KIA-093.jpg":
            return httpx.Response(200, content=sample_jpg, headers={"Content-Type": "image/jpeg"}, request=request)
        if url == "https://i.ytimg.com/vi/dQw4w9WgXcQ/default.jpg":
            return httpx.Response(200, content=sample_jpg, headers={"Content-Type": "image/jpeg"}, request=request)
        return httpx.Response(404, content=b"not found", request=request)

    _patch_httpx(monkeypatch, _thumb_handler)

    # IMPORTANT: NO auth override! Must work publicly without Bearer token.
    app.dependency_overrides.clear()
    client = TestClient(app)

    # 1. SSRF / invalid parameter rejection (400 or 422)
    for bad_url in (
        "/api/mobile/hub/thumb?brand=../etc&piece_key=KIA-093",
        "/api/mobile/hub/thumb?brand=http://evil&piece_key=KIA-093",
        "/api/mobile/hub/thumb?brand=kiauto&piece_key=../../secret",
        "/api/mobile/hub/thumb?brand=kiauto&piece_key=a/b",
        "/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093&yt_id=../bad",
        "/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093&yt_id=ab",
    ):
        bad_resp = client.get(bad_url)
        assert bad_resp.status_code in (400, 422), f"Expected 400/422 for {bad_url}, got {bad_resp.status_code}"
    assert len(calls) == 0

    # 2. Primary Supabase hit -> WebP <= 72x128 and < 10 KB + immutable Cache-Control
    ok = client.get("/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093")
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "image/webp"
    assert "max-age=604800" in ok.headers["cache-control"]
    assert "immutable" in ok.headers["cache-control"]
    assert len(ok.content) < 10_000
    with Image.open(io.BytesIO(ok.content)) as out_im:
        assert out_im.format == "WEBP"
        assert out_im.size == (72, 128)
    assert len(calls) == 1

    # 3. Second request served from local disk cache (no extra upstream call)
    ok_cached = client.get("/api/mobile/hub/thumb?brand=kiauto&piece_key=KIA-093")
    assert ok_cached.status_code == 200
    assert ok_cached.content == ok.content
    assert len(calls) == 1

    # 4. Fallback to YouTube i.ytimg.com when Supabase 404s
    yt_resp = client.get("/api/mobile/hub/thumb?brand=kiauto&piece_key=MISSING-1&yt_id=dQw4w9WgXcQ")
    assert yt_resp.status_code == 200
    assert yt_resp.headers["content-type"] == "image/webp"
    assert len(yt_resp.content) < 10_000
    assert any("i.ytimg.com/vi/dQw4w9WgXcQ/default.jpg" in u for u in calls)

    # 5. Missing on both upstreams -> 404 with 1h Cache-Control
    miss = client.get("/api/mobile/hub/thumb?brand=kiauto&piece_key=DOES-NOT-EXIST")
    assert miss.status_code == 404
    assert "max-age=3600" in miss.headers["cache-control"]


# ── 13. Funnels UTM split: ki-automatisieren.de (KI Automatisieren vs ki.karte) ──

@pytest.mark.asyncio
async def test_funnels_splits_ki_automatisieren_and_ki_karte_utm_clicks(session, monkeypatch):
    today_s = FIXED_TODAY.isoformat()
    base_handler = _mock_supabase_handler()

    def _split_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "crm.example.test" and request.url.path.endswith("/rpc/lab_site_clicks_daily"):
            return httpx.Response(
                200,
                json=[
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "instagram", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 19},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "tiktok", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 22},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "instagram", "medium": "social", "campaign": "ki-karte-bio", "is_utm": True, "clicks": 65},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "instagram", "medium": "dm", "campaign": "ki-karte-dm", "is_utm": True, "clicks": 11},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "instagram", "medium": "social", "campaign": "(leer)", "path": "/karte", "is_utm": True, "clicks": 4},
                    {"day": today_s, "site": "autohaus-video.de", "source": "youtube", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 15},
                ],
                request=request,
            )
        return base_handler(request)

    _patch_httpx(monkeypatch, _split_handler)
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/funnels?period=30d")
    assert resp.status_code == 200
    data = resp.json()

    utm_rows = {b["site"]: b for b in data["breakdown"] if b.get("kind") == "utm_site"}
    assert "ki-automatisieren.de" not in utm_rows
    assert "ki-automatisieren.de (KI Automatisieren)" in utm_rows
    assert "ki-automatisieren.de (ki.karte)" in utm_rows

    kia = utm_rows["ki-automatisieren.de (KI Automatisieren)"]
    assert kia["instagram"] == 19
    assert kia["tiktok"] == 22
    assert kia["total"] == 41

    kk = utm_rows["ki-automatisieren.de (ki.karte)"]
    assert kk["instagram"] == 65 + 11 + 4
    assert kk["total"] == 80

    # Sum check: no double counting (35+20 profilfoto + 41 kia + 80 ki.karte + 15 autohaus = 191)
    kpis = {k["key"]: k["value"] for k in data["kpis"]}
    assert kpis["utm_clicks_total"] == sum(r["total"] for r in utm_rows.values())
    assert kpis["utm_clicks_total"] == 35 + 20 + 41 + 80 + 15


# ── 14. Regression tests: Cache-Control, brand dedupe & 3s cap, SEO funnel ───

def test_index_and_spa_fallback_send_no_store_cache_control(tmp_path, monkeypatch):
    import app.main as main_mod

    dist_dir = tmp_path / "frontend" / "dist"
    dist_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html></html>", encoding="utf-8")
    monkeypatch.setattr(main_mod, "BASE_DIR", tmp_path)

    client = TestClient(app)
    for route in ("/", "/m/heute", "/m/zahlen"):
        resp = client.get(route)
        assert resp.status_code == 200
        cc = resp.headers.get("cache-control", "")
        assert "no-cache" in cc and "no-store" in cc and "must-revalidate" in cc


@pytest.mark.asyncio
async def test_retention_channels_dedupe_kiauto_aliases_and_cap_ret_3s_at_100(session, monkeypatch):
    today_s = FIXED_TODAY.isoformat()

    async def _fake_cockpit_table(_db, _sql, _params=None):
        return [
            {
                "piece_key": "KIA-001",
                "brand": "ki-automatisieren",
                "platform": "yt",
                "views": 10000,
                "ret_3s_pct": 124.5,
                "curve_20": [125.0] * 20,
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
            {
                "piece_key": "KIA-002",
                "brand": "ki_automatisieren",
                "platform": "ig",
                "views": 5000,
                "ret_3s_pct": 64.0,
                "curve_20": [64.0] * 20,
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
            {
                "piece_key": "KIA-003",
                "brand": "kiauto",
                "platform": "tt",
                "views": 2000,
                "ret_3s_pct": 70.0,
                "curve_20": [70.0] * 20,
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
        ]

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_cockpit_table)
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/retention/channels?period=30d")
    assert resp.status_code == 200
    channels = resp.json()["channels"]
    assert len(channels) == 1
    assert channels[0]["brand"] == "kiauto"
    assert channels[0]["handle"] == "@ki_automatisieren"
    assert channels[0]["reels_count"] == 3
    assert channels[0]["total_views"] == 17000
    assert channels[0]["avg_ret_3s_pct"] <= 100.0


@pytest.mark.asyncio
async def test_seo_funnel_starts_at_impressions_not_indexed(session, monkeypatch):
    _patch_httpx(monkeypatch, _mock_supabase_handler())
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/api/mobile/hub/seo?period=30d")
    assert resp.status_code == 200
    stages = resp.json()["funnel"]["stages"]
    assert [s["key"] for s in stages] == ["impressions", "clicks", "geo_citations"]
    assert stages[0]["rate_pct"] == 100.0
    assert stages[1]["parent"] == "impressions"


@pytest.mark.asyncio
async def test_retention_multi_platform_overlay_and_summary(session, monkeypatch):
    today_s = FIXED_TODAY.isoformat()

    async def _fake_cockpit_table(_db, _sql, _params=None):
        return [
            {
                "piece_key": "R-001",
                "brand": "kiauto",
                "platform": "yt",
                "views": 10000,
                "ret_3s_pct": 95.0,
                "ret_50_pct": 65.0,
                "completion_rate": 42.0,
                "avg_watch_s": 24.0,
                "curve_20": [122.0 - i * 4 for i in range(20)],
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
            {
                "piece_key": "R-002",
                "brand": "kiauto",
                "platform": "ig",
                "views": 6000,
                "ret_3s_pct": 72.0,
                "ret_50_pct": 40.0,
                "completion_rate": 22.0,
                "avg_watch_s": 14.0,
                "curve_20": [99.0 - i * 4 for i in range(20)],
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
            {
                "piece_key": "R-003",
                "brand": "kiauto",
                "platform": "tt",
                "views": 3000,
                "ret_3s_pct": 80.0,
                "ret_50_pct": 55.0,
                "completion_rate": 35.0,
                "avg_watch_s": 18.0,
                "curve_20": [100.0 - i * 3 for i in range(20)],
                "published_at": today_s,
                "window_label": "latest",
                "measured_at": f"{today_s}T12:00:00Z",
            },
        ]

    monkeypatch.setattr(svc, "_query_cockpit_table", _fake_cockpit_table)
    app.dependency_overrides[get_current_user] = lambda: USER

    async def _override_db():
        yield session

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    # Multi-platform comma filter: IG + YT overlaid
    resp = client.get("/api/mobile/hub/retention?period=30d&platform=instagram,youtube")
    assert resp.status_code == 200
    body = resp.json()
    assert sorted(s["platform"] for s in body["series"]) == ["ig", "yt"]
    # all_series & platform_summary still expose all 3 platforms so UI toggles never disappear
    assert sorted(s["platform"] for s in body["all_series"]) == ["ig", "tt", "yt"]
    assert sorted(p["platform"] for p in body["platform_summary"]) == ["ig", "tt", "yt"]
    # Views KPI reflects only IG + YT (10000 + 6000)
    views_kpi = next(k for k in body["kpis"] if k["key"] == "views")
    assert views_kpi["value"] == 16000
    # Breakdown includes curve_20 for individual reel overlay/comparison
    assert len(body["breakdown"]) == 2
    assert all(isinstance(r.get("curve_20"), list) and len(r["curve_20"]) == 20 for r in body["breakdown"])
    # Channel-first curves & summary are also returned
    assert len(body["channel_series"]) == 1
    assert body["channel_series"][0]["brand"] == "kiauto"
    assert body["channel_summary"][0]["brand"] == "kiauto"
    assert body["channel_summary"][0]["views"] == 16000



