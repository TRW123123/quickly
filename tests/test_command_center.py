"""Tests for the Mobile Command Center API (`/api/mobile/hub/*`).

No real network calls: `httpx.AsyncClient` is mocked via `httpx.MockTransport`
(by patching `command_center.httpx.AsyncClient` to inject the transport).
Covers:
- Auth enforcement (every route requires login -> 401 without session)
- `/overview` full aggregation + 180s in-memory analytics cache
- Fail-soft HTTP 402 and Timeout fallbacks on every external source
- `/crm?tab=overdue|today|deals|offers` filtering, sorting, and offer dedupe
- `/crm/action` (snooze, complete, note)
- `/crm/from-reply/{reply_id}` (create vs email dedupe, 404)
- `/numbers?days=14` (revenue funnel, utm_daily, utm_by_channel, kikarte steps)
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, Callable

import httpx
import pytest
from fastapi import HTTPException

from app import time as time_provider
from app.models import LeadReply, ReplyInbox
from app.routers import command_center as cc
from tests.conftest import make_campaign, make_email_log, make_lead

USER = SimpleNamespace(id=1, username="safak")
FIXED_TODAY = date(2026, 12, 18)


@pytest.fixture(autouse=True)
def _hub_env_and_cache(monkeypatch):
    cc.clear_cache()
    monkeypatch.setenv("CRM_SUPABASE_URL", "https://crm.example.test")
    monkeypatch.setenv("CRM_SUPABASE_KEY", "test-crm-key")
    monkeypatch.setenv("PFAPP_SUPABASE_URL", "https://pfapp.example.test")
    monkeypatch.setenv("PFAPP_SUPABASE_KEY", "test-pfapp-key")
    monkeypatch.setattr(cc, "_berlin_today", lambda: FIXED_TODAY)
    yield
    cc.clear_cache()


_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _patch_httpx(monkeypatch, handler: Callable[[httpx.Request], httpx.Response]):
    """Route all httpx.AsyncClient calls inside command_center through a MockTransport."""
    transport = httpx.MockTransport(handler)

    def _factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(cc.httpx, "AsyncClient", _factory)


def _default_mock_handler(
    *,
    crm_status: int = 200,
    pfapp_status: int = 200,
    pfapp_timeout: bool = False,
    angebot_events_status: int = 200,
    existing_contacts: list[dict[str, Any]] | None = None,
    recorded_calls: list[tuple[str, str, Any]] | None = None,
):
    yesterday = (FIXED_TODAY - timedelta(days=1)).isoformat()
    today_s = FIXED_TODAY.isoformat()
    tomorrow = (FIXED_TODAY + timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        path = request.url.path
        body = None
        if request.content:
            try:
                body = json.loads(request.content.decode("utf-8"))
            except Exception:
                body = request.content.decode("utf-8", errors="ignore")
        if recorded_calls is not None:
            recorded_calls.append((request.method, url, body))

        is_pfapp = request.url.host == "pfapp.example.test"
        if is_pfapp:
            if pfapp_timeout:
                raise httpx.ReadTimeout("simulated timeout", request=request)
            if pfapp_status != 200:
                return httpx.Response(pfapp_status, json={"message": "quota exceeded"}, request=request)
            if path.endswith("/rpc/lab_product_funnel"):
                return httpx.Response(
                    200,
                    json=[
                        {
                            "visits": 1200,
                            "signups": 180,
                            "generations": 95,
                            "buyers": 12,
                            "orders_paid": 14,
                            "tracking_since": "2026-10-01",
                            "by_channel": [],
                        }
                    ],
                    request=request,
                )
            if path.endswith("/rpc/lab_funnel_by_source"):
                return httpx.Response(
                    200,
                    json=[
                        {"source": "instagram", "signups": 100, "generating_users": 50, "buyers": 8, "revenue_cents": 23200, "cvr_pct": 8.0},
                        {"source": "direct", "signups": 80, "generating_users": 45, "buyers": 4, "revenue_cents": 11600, "cvr_pct": 5.0},
                    ],
                    request=request,
                )
            if path.endswith("/rest/v1/orders"):
                return httpx.Response(
                    200,
                    json=[
                        {"amount_cents": 2900, "status": "paid", "created_at": f"{today_s}T08:00:00Z"},
                        {"amount_cents": 4900, "status": "paid", "created_at": f"{yesterday}T10:00:00Z"},
                    ],
                    request=request,
                )
            if path.endswith("/rpc/lab_clicks_daily"):
                return httpx.Response(
                    200,
                    json=[
                        {"day": today_s, "source": "instagram", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 15},
                        {"day": today_s, "source": "newsletter", "medium": "email", "campaign": "launch", "is_utm": True, "clicks": 5},
                        {"day": yesterday, "source": "tiktok", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 10},
                    ],
                    request=request,
                )
            return httpx.Response(404, json={"message": "unknown pfapp route"}, request=request)

        # NanoBanana CRM / public RPCs
        if crm_status != 200:
            return httpx.Response(crm_status, json={"message": "payment required"}, request=request)

        if path.endswith("/rpc/lab_app_downloads_daily"):
            return httpx.Response(200, json=[{"day": today_s, "app_name": "Motor Check NVH", "downloads": 3}])
        if path.endswith("/rpc/lab_site_clicks_daily"):
            return httpx.Response(
                200,
                json=[
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "ig", "medium": "social", "campaign": "bio", "is_utm": True, "clicks": 20},
                    {"day": today_s, "site": "autohaus-video.de", "source": "youtube", "medium": "video", "campaign": "desc", "is_utm": True, "clicks": 7},
                    {"day": yesterday, "site": "ki-automatisieren.de", "source": "facebook", "medium": "", "campaign": "", "is_utm": False, "clicks": 4},
                ],
                request=request,
            )
        if path.endswith("/rpc/profilfoto_lab_get_kikarte_trichter"):
            return httpx.Response(
                200,
                json=[
                    {
                        "ist_gesamt": True,
                        "aufrufe": 14500,
                        "kommentiert": 64,
                        "erste_dm": 58,
                        "gefolgt_pdf": 41,
                        "rollenfrage": 36,
                        "rolle_beantwortet": 19,
                        "rolle_betrieb": 9,
                        "rolle_arbeit": 6,
                        "rolle_stoebern": 4,
                        "nachfass_beantwortet": 11,
                        "crm_heiss": 6,
                    }
                ],
                request=request,
            )
        if path.endswith("/rest/v1/contacts"):
            if request.method == "GET":
                if "email" in request.url.params:
                    return httpx.Response(200, json=existing_contacts or [], request=request)
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "c-over",
                            "first_name": "Max",
                            "last_name": "Alt",
                            "email": "max@alt.de",
                            "reminder_date": yesterday,
                            "overall_status": "hot",
                            "temperature": "hot",
                            "campaign": "Auto-Q4",
                            "preferred_channel": "email",
                            "account": {"name": "Autohaus Alt"},
                        },
                        {
                            "id": "c-today",
                            "first_name": "Lena",
                            "last_name": "Heute",
                            "email": "lena@heute.de",
                            "reminder_date": today_s,
                            "overall_status": "warm",
                            "temperature": "warm",
                            "campaign": "SMB-Q4",
                            "preferred_channel": "instagram",
                            "account": {"name": "Studio Heute"},
                        },
                    ],
                    request=request,
                )
            if request.method == "POST":
                return httpx.Response(201, json=[{"id": "c-new-123", "account_id": None}], request=request)
            if request.method == "PATCH":
                return httpx.Response(200, json=[{"id": "c-over"}], request=request)
        if path.endswith("/rest/v1/deals"):
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "d-1",
                            "title": "Autohaus Video Paket",
                            "value": 2500,
                            "status": "open",
                            "stage": "offer_sent",
                            "next_step": "Nachfassen",
                            "reminder_date": yesterday,
                            "offer_id": "ANG-2026-01",
                            "account": {"name": "Autohaus Nord"},
                            "contact": {"first_name": "Tom", "last_name": "Nord", "preferred_channel": "phone"},
                        },
                        {
                            "id": "d-2",
                            "title": "KI-Beratung KMU",
                            "value": 4000,
                            "status": "open",
                            "stage": "negotiation",
                            "next_step": "Termin",
                            "reminder_date": tomorrow,
                            "offer_id": None,
                            "account": {"name": "KMU Süd"},
                            "contact": {"first_name": "Eva", "last_name": "Süd", "preferred_channel": "email"},
                        },
                        {
                            "id": "d-3",
                            "title": "Website-Relaunch",
                            "value": 1800,
                            "status": "open",
                            "stage": "offer_sent",
                            "next_step": "Feedback",
                            "reminder_date": today_s,
                            "offer_id": "ANG-2026-02",
                            "account": {"name": "Praxis West"},
                            "contact": {"first_name": "Jan", "last_name": "West", "preferred_channel": "whatsapp"},
                        },
                    ],
                    request=request,
                )
            if request.method == "PATCH":
                return httpx.Response(200, json=[{"id": "d-1"}], request=request)
        if path.endswith("/rest/v1/activities"):
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "t-1",
                            "type": "call",
                            "subject": "Angebot besprechen",
                            "notes": "Preisfrage klären",
                            "status": "Nicht gestartet",
                            "priority": "high",
                            "activity_date": f"{yesterday}T10:00:00Z",
                            "is_task": True,
                            "deal": {"title": "Autohaus Video Paket"},
                            "contact": None,
                            "account": {"name": "Autohaus Nord"},
                        },
                        {
                            "id": "t-2",
                            "type": "email",
                            "subject": "Unterlagen senden",
                            "notes": "",
                            "status": "Wird ausgeführt",
                            "priority": "normal",
                            "activity_date": f"{today_s}T15:00:00Z",
                            "is_task": True,
                            "deal": None,
                            "contact": {"first_name": "Lena", "last_name": "Heute"},
                            "account": None,
                        },
                    ],
                    request=request,
                )
            if request.method in ("POST", "PATCH"):
                return httpx.Response(201, json=[{"id": "act-1"}], request=request)
        if path.endswith("/rest/v1/angebot_events"):
            if angebot_events_status != 200:
                return httpx.Response(angebot_events_status, json={"message": "relation not found"}, request=request)
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ev-1",
                        "deal_id": "d-1",
                        "angebot_nr": "ANG-2026-01",
                        "title": "Angebot Autohaus Video",
                        "customer_name": "Autohaus Nord",
                        "status": "viewed",
                        "amount_eur": 2500,
                        "created_at": f"{today_s}T09:00:00Z",
                    },
                    {
                        "id": "ev-old",
                        "deal_id": "d-99",
                        "angebot_nr": "ANG-2026-00",
                        "title": "Altes Angebot",
                        "status": "rejected",
                        "amount_eur": 900,
                        "created_at": f"{yesterday}T09:00:00Z",
                    },
                ],
                request=request,
            )

        return httpx.Response(404, json={"message": f"unhandled {path}"}, request=request)

    return handler


# ── Auth tests ───────────────────────────────────────────────────────────────

def test_command_center_routes_all_require_auth():
    from app.auth import get_current_user

    assert len(cc.router.routes) == 5
    for route in cc.router.routes:
        deps = {d.call for d in route.dependant.dependencies}
        assert get_current_user in deps, route.path


def test_hub_api_needs_login():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    for method, path in [
        ("get", "/api/mobile/hub/overview"),
        ("get", "/api/mobile/hub/crm"),
        ("post", "/api/mobile/hub/crm/action"),
        ("post", "/api/mobile/hub/crm/from-reply/1"),
        ("get", "/api/mobile/hub/numbers"),
    ]:
        assert getattr(client, method)(path).status_code == 401, path


# ── Overview + Cache ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_overview_aggregates_all_sources_and_caches_analytics(session, monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    camp_active = await make_campaign(session, name="Aktiv", paused=False)
    await make_campaign(session, name="Pausiert", paused=True)
    lead = await make_lead(session, email="lead@firma.de", name="Karin Lead")
    await make_email_log(session, lead_id=lead.id, campaign_id=camp_active.id, sent_at=time_provider.utcnow())

    lr = LeadReply(lead_id=lead.id, campaign_id=camp_active.id)
    session.add(lr)
    await session.flush()
    session.add(
        ReplyInbox(
            lead_reply_id=lr.id,
            lead_id=lead.id,
            campaign_id=camp_active.id,
            from_email=lead.email,
            from_name=lead.name,
            company="Firma GmbH",
            subject="Re: Angebot",
            snippet="Klingt spannend!",
            status="neu",
            is_positive=True,
        )
    )
    await session.flush()

    res = await cc.hub_overview(db=session, user=USER)

    assert res["quickly"] == {
        "unanswered_count": 1,
        "positive_count": 1,
        "sent_today": 1,
        "active_campaigns": 1,
    }
    assert res["crm"] == {
        "available": True,
        "overdue_count": 3,  # c-over + d-1 + t-1
        "today_count": 4,    # c-today + d-3 + t-1 + t-2
        "open_tasks_count": 2,
        "open_deals_count": 3,
        "open_deals_value": 8300.0,
        "open_offers_count": 2,  # ev-1 (ANG-2026-01) + d-3 (ANG-2026-02); ev-old rejected excluded
    }
    assert res["revenue"] == {
        "available": True,
        "total_eur": 348.0,
        "paying_customers": 12,
        "avg_eur": 29.0,
        "orders_30d": 2,
        "eur_30d": 78.0,
    }
    assert len(res["clicks_7d"]) == 7
    today_click = res["clicks_7d"][-1]
    assert today_click == {
        "date": "2026-12-18",
        "ki_automatisieren": 20,
        "profilfoto": 20,
        "autohaus": 7,
        "total": 47,
    }
    assert res["kikarte"] == {
        "available": True,
        "comments_14d": 64,
        "pdfs_14d": 41,
        "warm_leads": 6,
    }
    assert res["warnings"] == []

    # Second call should reuse the 180s cache for PFAPP/sites/kikarte
    pfapp_calls_before = sum(1 for _, u, _ in calls if "pfapp.example.test" in u)
    await cc.hub_overview(db=session, user=USER)
    pfapp_calls_after = sum(1 for _, u, _ in calls if "pfapp.example.test" in u)
    assert pfapp_calls_after == pfapp_calls_before


# ── Fail-soft 402 & Timeout tests ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_overview_fail_soft_on_crm_402_and_pfapp_timeout(session, monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler(crm_status=402, pfapp_timeout=True))
    await make_campaign(session, name="Aktiv", paused=False)

    res = await cc.hub_overview(db=session, user=USER)

    assert res["quickly"]["active_campaigns"] == 1
    assert res["crm"]["available"] is False
    assert res["crm"]["overdue_count"] == 0
    assert res["revenue"]["available"] is False
    assert res["revenue"]["total_eur"] == 0
    assert res["kikarte"]["available"] is False
    assert len(res["clicks_7d"]) == 7
    assert res["source_status"]["crm"]["ok"] is False
    assert "402" in res["source_status"]["crm"]["error"]
    assert res["source_status"]["pfapp"]["ok"] is False
    assert "Timeout" in res["source_status"]["pfapp"]["error"]
    assert len(res["warnings"]) >= 2


@pytest.mark.asyncio
async def test_crm_endpoint_fail_soft_on_402(monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler(crm_status=402))
    res = await cc.hub_crm(tab="overdue", user=USER)
    assert res["available"] is False
    assert res["items"] == []
    assert res["counts"] == {"overdue": 0, "today": 0, "deals": 0, "offers": 0}
    assert "402" in res["source_status"]["crm"]["error"]


@pytest.mark.asyncio
async def test_missing_env_vars_fail_soft_without_crashing(session, monkeypatch):
    monkeypatch.delenv("CRM_SUPABASE_URL", raising=False)
    monkeypatch.delenv("PFAPP_SUPABASE_URL", raising=False)
    res = await cc.hub_overview(db=session, user=USER)
    assert res["crm"]["available"] is False
    assert res["revenue"]["available"] is False
    assert res["kikarte"]["available"] is False
    assert len(res["warnings"]) >= 3


# ── CRM tabs ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crm_tabs_filter_sort_and_dedupe_offers(monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler())

    overdue = await cc.hub_crm(tab="overdue", user=USER)
    assert overdue["available"] is True
    assert overdue["counts"] == {"overdue": 3, "today": 4, "deals": 3, "offers": 2}
    assert {i["id"] for i in overdue["items"]} == {"c-over", "d-1", "t-1"}

    today = await cc.hub_crm(tab="today", user=USER)
    assert {i["id"] for i in today["items"]} == {"c-today", "d-3", "t-1", "t-2"}

    deals = await cc.hub_crm(tab="deals", user=USER)
    # Sorted by reminder_date ASC: d-1 (yesterday), d-3 (today), d-2 (tomorrow)
    assert [i["id"] for i in deals["items"]] == ["d-1", "d-3", "d-2"]

    offers = await cc.hub_crm(tab="offers", user=USER)
    # ev-1 deduplicates d-1 (ANG-2026-01); d-3 (ANG-2026-02) added; ev-old (rejected) excluded
    assert [i["id"] for i in offers["items"]] == ["d-1", "d-3"]
    assert all(i["entity_type"] == "offer" for i in offers["items"])


@pytest.mark.asyncio
async def test_crm_offers_falls_back_to_deals_when_angebot_events_404(monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler(angebot_events_status=404))
    offers = await cc.hub_crm(tab="offers", user=USER)
    assert offers["available"] is True
    assert {i["id"] for i in offers["items"]} == {"d-1", "d-3"}


# ── CRM actions ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crm_actions_snooze_complete_note(monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    res_snooze = await cc.hub_crm_action(
        cc.CrmActionRequest(entity_type="contact", id="c-over", action="snooze", days=3),
        user=USER,
    )
    assert res_snooze["ok"] is True
    assert res_snooze["due_date"] == "2026-12-21"
    assert calls[-1][0] == "PATCH"
    assert calls[-1][2] == {"reminder_date": "2026-12-21"}

    res_complete = await cc.hub_crm_action(
        cc.CrmActionRequest(entity_type="task", id="t-1", action="complete"),
        user=USER,
    )
    assert res_complete["ok"] is True
    assert calls[-1][0] == "PATCH"
    assert calls[-1][2] == {"status": "Abgeschlossen"}

    res_note = await cc.hub_crm_action(
        cc.CrmActionRequest(entity_type="deal", id="d-1", action="note", note="Kunde meldet sich Montag"),
        user=USER,
    )
    assert res_note["ok"] is True
    assert calls[-1][0] == "POST"
    assert calls[-1][2]["deal_id"] == "d-1"
    assert calls[-1][2]["notes"] == "Kunde meldet sich Montag"

    with pytest.raises(HTTPException) as exc:
        await cc.hub_crm_action(
            cc.CrmActionRequest(entity_type="deal", id="d-1", action="note", note="   "),
            user=USER,
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_crm_action_fail_soft_on_402(monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler(crm_status=402))
    res = await cc.hub_crm_action(
        cc.CrmActionRequest(entity_type="deal", id="d-1", action="snooze", days=2),
        user=USER,
    )
    assert res["ok"] is False
    assert "402" in res["source_status"]["crm"]["error"]


# ── CRM from-reply ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crm_from_reply_creates_and_deduplicates_by_email(session, monkeypatch):
    camp = await make_campaign(session, name="Automotive-DE")
    lead = await make_lead(session, email="chef@autohaus-test.de", name="Peter Schmidt")
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id)
    session.add(lr)
    await session.flush()
    row = ReplyInbox(
        lead_reply_id=lr.id,
        lead_id=lead.id,
        campaign_id=camp.id,
        from_email="chef@autohaus-test.de",
        from_name="Peter Schmidt",
        company="Autohaus Schmidt",
        subject="Re: Video-Demo",
        snippet="Bitte schicken Sie mir Infos.",
        status="neu",
        is_positive=True,
    )
    session.add(row)
    await session.flush()

    # 1. Contact does not exist -> creates contact + activity
    calls_new: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(existing_contacts=[], recorded_calls=calls_new))
    res1 = await cc.hub_crm_from_reply(row.id, db=session, user=USER)
    assert res1["ok"] is True
    assert res1["created_contact"] is True
    assert res1["contact_id"] == "c-new-123"
    assert res1["activity_created"] is True
    post_contacts = [c for c in calls_new if c[0] == "POST" and "/contacts" in c[1]]
    assert len(post_contacts) == 1
    assert post_contacts[0][2]["first_name"] == "Peter"
    assert post_contacts[0][2]["last_name"] == "Schmidt"

    # 2. Contact already exists -> reuses contact_id, only creates activity
    calls_dup: list[tuple[str, str, Any]] = []
    _patch_httpx(
        monkeypatch,
        _default_mock_handler(
            existing_contacts=[{"id": "c-existing-77", "email": "chef@autohaus-test.de", "account_id": "acc-1"}],
            recorded_calls=calls_dup,
        ),
    )
    res2 = await cc.hub_crm_from_reply(row.id, db=session, user=USER)
    assert res2["ok"] is True
    assert res2["created_contact"] is False
    assert res2["contact_id"] == "c-existing-77"
    assert not any(c[0] == "POST" and "/contacts" in c[1] for c in calls_dup)
    assert any(c[0] == "POST" and "/activities" in c[1] for c in calls_dup)

    # 3. Unknown reply_id -> 404
    with pytest.raises(HTTPException) as exc:
        await cc.hub_crm_from_reply(999999, db=session, user=USER)
    assert exc.value.status_code == 404


# ── Numbers endpoint ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_numbers_returns_funnel_utm_channels_and_kikarte_steps(monkeypatch):
    _patch_httpx(monkeypatch, _default_mock_handler())
    res = await cc.hub_numbers(days=14, user=USER)

    assert res["revenue"] == {
        "available": True,
        "total_eur": 348.0,
        "paying_customers": 12,
        "avg_eur": 29.0,
        "funnel": {"visits": 1200, "signups": 180, "generations": 95, "buyers": 12},
    }
    assert len(res["utm_daily"]) == 14
    assert res["utm_daily"][-1]["total"] == 47

    by_site = {r["site"]: r for r in res["utm_by_channel"]}
    assert by_site["ki-automatisieren.de"] == {
        "site": "ki-automatisieren.de",
        "instagram": 20,
        "tiktok": 0,
        "facebook": 4,
        "youtube": 0,
        "other_utm": 0,
        "total": 24,
    }
    assert by_site["profilfoto-ki.de"] == {
        "site": "profilfoto-ki.de",
        "instagram": 15,
        "tiktok": 10,
        "facebook": 0,
        "youtube": 0,
        "other_utm": 5,
        "total": 30,
    }
    assert by_site["autohaus-video.de"] == {
        "site": "autohaus-video.de",
        "instagram": 0,
        "tiktok": 0,
        "facebook": 0,
        "youtube": 7,
        "other_utm": 0,
        "total": 7,
    }
    assert res["period"] == "14d"
    assert res["period_label"] == "Letzte 14 Tage"
    assert res["date_from"] == "2026-12-05"
    assert res["date_to"] == "2026-12-18"
    assert res["kikarte"] == {
        "available": True,
        "period_label": "Letzte 14 Tage",
        "total_views": 14500,
        "steps": [
            {"key": "comments", "label": "Kommentare", "count": 64},
            {"key": "dm1", "label": "1. Auto-DM", "count": 58},
            {"key": "pdf", "label": "Gefolgt & PDF", "count": 41},
            {"key": "role_asked", "label": "Rollenfrage", "count": 36},
            {"key": "role_replied", "label": "Antwort Rolle", "count": 19},
            {"key": "followup_replied", "label": "Pers. Antwort", "count": 11},
            {"key": "crm_warm", "label": "Warm / Heiß CRM", "count": 6},
        ],
        "roles": {"business": 9, "work": 6, "browsing": 4},
    }
    assert res["warnings"] == []


# ── Perf & Bugfix regression tests ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_contacts_select_and_post_omit_nonexistent_temperature_column(session, monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    await cc.hub_crm(tab="overdue", user=USER)
    contact_gets = [u for m, u, _ in calls if m == "GET" and "/rest/v1/contacts" in u]
    assert len(contact_gets) == 1
    assert "temperature" not in contact_gets[0]

    camp = await make_campaign(session, name="TempTest")
    lead = await make_lead(session, email="no-temp@example.de", name="Max Tester")
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id)
    session.add(lr)
    await session.flush()
    ri = ReplyInbox(
        lead_reply_id=lr.id,
        lead_id=lead.id,
        campaign_id=camp.id,
        from_email=lead.email,
        from_name=lead.name,
        subject="Re: Hi",
        snippet="Interessiert",
        status="neu",
        is_positive=True,
    )
    session.add(ri)
    await session.flush()

    res = await cc.hub_crm_from_reply(ri.id, db=session, user=USER)
    assert res["ok"] is True
    contact_posts = [body for m, u, body in calls if m == "POST" and "/rest/v1/contacts" in u]
    assert len(contact_posts) == 1
    assert "temperature" not in contact_posts[0]


@pytest.mark.asyncio
async def test_overview_shares_14d_analytics_cache_with_numbers(session, monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    ov = await cc.hub_overview(db=session, user=USER)
    assert len(ov["clicks_7d"]) == 7
    calls_after_overview = len(calls)

    # Switching to /numbers?days=14 must be a 0-HTTP-call cache hit
    nums = await cc.hub_numbers(days=14, user=USER)
    assert len(nums["utm_daily"]) == 14
    assert nums["app_downloads"][0]["days_30"] == 3
    assert len(calls) == calls_after_overview
    assert ov["clicks_7d"] == nums["utm_daily"][-7:]


@pytest.mark.asyncio
async def test_crm_cache_hits_and_invalidates_on_mutations(session, monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    await cc.hub_crm(tab="overdue", user=USER)
    crm_gets_1 = sum(1 for m, u, _ in calls if m == "GET" and "crm.example.test" in u)
    assert crm_gets_1 == 4

    # Tab switch uses 45s in-memory cache -> 0 new CRM GETs
    await cc.hub_crm(tab="deals", user=USER)
    crm_gets_2 = sum(1 for m, u, _ in calls if m == "GET" and "crm.example.test" in u)
    assert crm_gets_2 == crm_gets_1

    # Mutation via /crm/action invalidates cache -> next GET re-fetches
    await cc.hub_crm_action(
        cc.CrmActionRequest(entity_type="contact", id="c-over", action="snooze", days=2),
        user=USER,
    )
    await cc.hub_crm(tab="overdue", user=USER)
    crm_gets_3 = sum(1 for m, u, _ in calls if m == "GET" and "crm.example.test" in u)
    assert crm_gets_3 == crm_gets_2 + 4


@pytest.mark.asyncio
async def test_quickly_stats_cache_and_mobile_patch_invalidation(session, monkeypatch):
    from app.routers import mobile as mobile_router

    _patch_httpx(monkeypatch, _default_mock_handler())
    camp = await make_campaign(session, name="CacheCamp", paused=False)
    lead = await make_lead(session, email="cache@firma.de", name="Cache Lead")
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id)
    session.add(lr)
    await session.flush()
    ri = ReplyInbox(
        lead_reply_id=lr.id,
        lead_id=lead.id,
        campaign_id=camp.id,
        from_email=lead.email,
        from_name=lead.name,
        subject="Re: Test",
        snippet="Hallo",
        status="neu",
        is_positive=True,
    )
    session.add(ri)
    await session.flush()

    stats1 = await cc._fetch_quickly_stats(session)
    assert stats1["unanswered_count"] == 1

    # Patching reply to erledigt via mobile router invalidates quickly_stats cache
    await mobile_router.patch_reply(
        ri.id,
        mobile_router.ReplyPatch(status="erledigt"),
        db=session,
        user=USER,
    )
    stats2 = await cc._fetch_quickly_stats(session)
    assert stats2["unanswered_count"] == 0


def test_gzip_middleware_and_immutable_assets_cache_header():
    from pathlib import Path
    from fastapi.testclient import TestClient
    from app.main import BASE_DIR, app

    # GZipMiddleware must be registered with minimum_size=500
    gzip_mw = [m for m in app.user_middleware if m.cls.__name__ == "GZipMiddleware"]
    assert len(gzip_mw) == 1
    assert gzip_mw[0].kwargs.get("minimum_size") == 500

    # If built frontend assets exist, verify immutable Cache-Control + gzip encoding
    assets_dir = Path(BASE_DIR) / "frontend" / "dist" / "assets"
    js_files = sorted(assets_dir.glob("*.js")) if assets_dir.is_dir() else []
    if js_files:
        client = TestClient(app)
        resp = client.get(f"/assets/{js_files[0].name}", headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "public, max-age=31536000, immutable"
        if len(resp.content) >= 500:
            assert resp.headers.get("content-encoding") == "gzip"


@pytest.mark.asyncio
async def test_utm_clicks_exclude_unknown_direct_and_organic_bots(monkeypatch):
    today_s = FIXED_TODAY.isoformat()
    base_handler = _default_mock_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/rpc/lab_clicks_daily"):
            return httpx.Response(
                200,
                json=[
                    {"day": today_s, "source": "instagram", "is_utm": True, "clicks": 12},
                    {"day": today_s, "source": "unknown", "is_utm": False, "clicks": 647},
                    {"day": today_s, "source": "direct", "is_utm": False, "clicks": 120},
                    {"day": today_s, "source": "google", "is_utm": False, "clicks": 85},
                    {"day": today_s, "source": "unknown", "is_utm": True, "clicks": 33},
                    {"day": today_s, "source": "newsletter", "is_utm": True, "clicks": 3},
                ],
                request=request,
            )
        if request.url.path.endswith("/rpc/lab_site_clicks_daily"):
            return httpx.Response(
                200,
                json=[
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "tiktok", "is_utm": False, "clicks": 8},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "google", "is_utm": False, "clicks": 200},
                    {"day": today_s, "site": "ki-automatisieren.de", "source": "direct", "is_utm": False, "clicks": 90},
                    {"day": today_s, "site": "autohaus-video.de", "source": "unknown", "is_utm": False, "clicks": 400},
                    {"day": today_s, "site": "autohaus-video.de", "source": "youtube", "is_utm": True, "clicks": 5},
                ],
                request=request,
            )
        return base_handler(request)

    _patch_httpx(monkeypatch, handler)
    res = await cc.hub_numbers(period="7d", user=USER)

    assert res["period"] == "7d"
    assert res["period_label"] == "Letzte 7 Tage"
    assert res["date_from"] == "2026-12-12"
    assert res["date_to"] == "2026-12-18"
    assert len(res["utm_daily"]) == 7
    assert res["utm_daily"][-1] == {
        "date": today_s,
        "ki_automatisieren": 8,
        "profilfoto": 15,  # 12 instagram + 3 newsletter; 647+120+85+33 excluded!
        "autohaus": 5,
        "total": 28,
    }
    by_site = {r["site"]: r for r in res["utm_by_channel"]}
    assert by_site["profilfoto-ki.de"]["total"] == 15
    assert by_site["ki-automatisieren.de"]["total"] == 8
    assert by_site["autohaus-video.de"]["total"] == 5


@pytest.mark.asyncio
async def test_numbers_period_all_and_30d_pass_correct_kikarte_dates(monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    _patch_httpx(monkeypatch, _default_mock_handler(recorded_calls=calls))

    res_all = await cc.hub_numbers(period="all", user=USER)
    assert res_all["period"] == "all"
    assert res_all["period_label"] == "Gesamt"
    assert res_all["date_from"] == "2025-01-01"
    assert res_all["date_to"] == "2026-12-18"
    assert len(res_all["utm_daily"]) == 90
    assert res_all["kikarte"]["period_label"] == "Gesamt"
    assert res_all["kikarte"]["roles"] == {"business": 9, "work": 6, "browsing": 4}

    kikarte_all_calls = [b for _, u, b in calls if "profilfoto_lab_get_kikarte_trichter" in u]
    assert kikarte_all_calls[-1] == {"p_von": "2025-01-01", "p_bis": "2026-12-18"}

    res_30 = await cc.hub_numbers(period="30d", user=USER)
    assert res_30["period"] == "30d"
    assert res_30["period_label"] == "Letzte 30 Tage"
    assert res_30["date_from"] == "2026-11-19"
    assert len(res_30["utm_daily"]) == 30
    kikarte_30_calls = [b for _, u, b in calls if "profilfoto_lab_get_kikarte_trichter" in u]
    assert kikarte_30_calls[-1] == {"p_von": "2026-11-19", "p_bis": "2026-12-18"}
