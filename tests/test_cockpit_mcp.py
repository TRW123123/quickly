"""Tests for the 6 read-only System Cockpit MCP tools on ``/api/mcp``.

Covers:
- Real JSON-RPC over Streamable HTTP (``POST /api/mcp`` with ``X-API-Key`` auth)
  for ``tools/list`` and ``tools/call``
- All 6 new Cockpit tools registered + all 17 existing Quickly MCP tools untouched (23 total)
- Unified compact JSON contract (``area``, ``period``, ``updated_at``, ``kpis``,
  ``funnel``, ``series``, ``breakdown``, ``alerts``, ``gaps``)
- Realistic local Quickly DB queries, mocked Supabase RPCs, fail-soft handling
  when env vars are missing or upstream fails, input validation, and seamless
  delegation to ``app.services.cockpit_service`` once merged.
"""

from __future__ import annotations

import contextlib
import json
import sys
import types
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from starlette.applications import Starlette
from starlette.routing import Route

from app import mcp_cockpit_tools as mct
from app.services import cockpit_service as cs
from app.auth import hash_api_key
from app.mcp_leads import leads_mcp, leads_mcp_http_asgi
from app.models import (
    APIKey,
    BlocklistEntry,
    BounceEvent,
    LeadReply,
    Notification,
    ReplyInbox,
    User,
)
from app.routers import command_center as cc
from tests.conftest import (
    make_campaign,
    make_campaign_lead,
    make_email_log,
    make_inbox,
    make_lead,
)

EXPECTED_EXISTING_17_TOOLS = {
    "list_leads",
    "get_lead",
    "update_lead",
    "delete_lead",
    "add_campaign_leads",
    "list_campaigns",
    "create_campaign",
    "add_leads",
    "get_stats",
    "list_replies",
    "get_reply_thread",
    "pause_campaign",
    "start_campaign",
    "resume_campaign",
    "send_reply",
    "update_campaign_inboxes",
    "recheck_campaign_leads",
}

EXPECTED_COCKPIT_7_TOOLS = {
    "cockpit_overview",
    "cockpit_outreach",
    "cockpit_seo",
    "cockpit_retention",
    "cockpit_crm_revenue",
    "cockpit_data_gaps",
    "gehirn_add_signal",
}

CONTRACT_KEYS = {
    "area",
    "period",
    "updated_at",
    "kpis",
    "funnel",
    "series",
    "breakdown",
    "alerts",
    "gaps",
}


def _assert_contract(payload: dict, expected_area: str) -> None:
    missing = CONTRACT_KEYS - set(payload.keys())
    assert not missing, f"Missing contract keys: {missing}"
    assert payload["area"] == expected_area
    assert isinstance(payload["kpis"], list)
    assert isinstance(payload["funnel"], dict)
    assert "stages" in payload["funnel"]
    assert isinstance(payload["series"], list)
    assert isinstance(payload["breakdown"], list)
    assert isinstance(payload["alerts"], list)
    assert isinstance(payload["gaps"], list)


def _parse_mcp_http_body(resp: httpx.Response) -> dict:
    """Parse either plain JSON or Streamable-HTTP SSE ``data: {...}`` response."""
    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        return resp.json()
    for line in resp.text.splitlines():
        if line.startswith("data:"):
            raw = line[5:].strip()
            if raw:
                return json.loads(raw)
    raise AssertionError(f"Could not parse MCP response ({ct}): {resp.text[:300]}")


async def _create_api_key(session) -> str:
    user = User(
        email="mcp-test@example.com",
        username="mcptest",
        password_hash="not-used",
        is_active=True,
    )
    session.add(user)
    await session.flush()
    raw_key = "qk_test_cockpit_mcp_key_1234567890"
    session.add(
        APIKey(
            user_id=user.id,
            name="cockpit-test",
            prefix=raw_key[:12],
            key_hash=hash_api_key(raw_key),
        )
    )
    await session.commit()
    return raw_key


@contextlib.asynccontextmanager
async def _mcp_http_client(monkeypatch):
    """Mount the real ``leads_mcp_http_asgi`` at ``/api/mcp`` with a fresh session manager."""
    from mcp.server.fastmcp.server import StreamableHTTPASGIApp
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from app import database as _adb

    # ``app.mcp_leads`` binds ``AsyncSessionLocal`` at import time; point it at the test engine.
    monkeypatch.setattr("app.mcp_leads.AsyncSessionLocal", _adb.AsyncSessionLocal)

    # FastMCP's session_manager.run() is single-use across tests; recreate cleanly per test.
    sm = StreamableHTTPSessionManager(
        app=leads_mcp._mcp_server,
        json_response=True,
        stateless=True,
    )
    inner_asgi = StreamableHTTPASGIApp(sm)
    auth_asgi = type(leads_mcp_http_asgi)(inner_asgi)
    starlette_app = Starlette(
        routes=[Route("/api/mcp", auth_asgi, methods=["GET", "POST", "DELETE", "OPTIONS"])]
    )
    async with sm.run():
        transport = httpx.ASGITransport(app=starlette_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client


@pytest.fixture(autouse=True)
def _clear_supabase_env_and_cache(monkeypatch):
    """Default to offline/unconfigured Supabase so tests never hit the network."""
    for var in (
        "CRM_SUPABASE_URL",
        "CRM_SUPABASE_KEY",
        "CRM_SUPABASE_SERVICE_ROLE_KEY",
        "PFAPP_SUPABASE_URL",
        "PFAPP_SUPABASE_KEY",
        "PFAPP_SUPABASE_SERVICE_ROLE_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    cc.clear_cache()
    cs.clear_cache()
    yield
    cc.clear_cache()
    cs.clear_cache()


# ── JSON-RPC HTTP: auth, tools/list, tools/call ─────────────────────────────

@pytest.mark.asyncio
async def test_mcp_http_requires_auth_and_lists_all_23_tools(session, monkeypatch):
    raw_key = await _create_api_key(session)
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    list_req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    async with _mcp_http_client(monkeypatch) as client:
        # Unauthenticated -> 401
        r_unauth = await client.post("/api/mcp", headers=headers, json=list_req)
        assert r_unauth.status_code == 401

        # Authenticated -> 200 with all 17 existing + 6 cockpit tools
        r_ok = await client.post(
            "/api/mcp",
            headers={**headers, "X-API-Key": raw_key},
            json=list_req,
        )
        assert r_ok.status_code == 200
        body = _parse_mcp_http_body(r_ok)
        tools = body["result"]["tools"]
        names = {t["name"] for t in tools}

        assert EXPECTED_EXISTING_17_TOOLS.issubset(names)
        assert EXPECTED_COCKPIT_7_TOOLS.issubset(names)
        assert len(names) == 24

        # Existing approved_by_safak guard schema untouched
        start_tool = next(t for t in tools if t["name"] == "start_campaign")
        assert "approved_by_safak" in start_tool["inputSchema"]["properties"]


@pytest.mark.asyncio
async def test_mcp_http_tools_call_all_6_cockpit_tools_fail_soft(session, monkeypatch):
    """Every cockpit tool succeeds fail-soft over JSON-RPC even when Supabase env vars are missing."""
    raw_key = await _create_api_key(session)
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "X-API-Key": raw_key,
    }
    cases = [
        ("cockpit_overview", {"period": "30d"}, "overview"),
        ("cockpit_outreach", {"period": "30d", "channel": "all"}, "outreach"),
        ("cockpit_seo", {"period": "30d", "domain": "all"}, "seo"),
        ("cockpit_retention", {"period": "30d", "brand": "all", "platform": "all"}, "retention"),
        ("cockpit_crm_revenue", {"period": "30d", "segment": "all"}, "crm_revenue"),
        ("cockpit_data_gaps", {}, "data_gaps"),
    ]

    async with _mcp_http_client(monkeypatch) as client:
        for idx, (tool_name, args, expected_area) in enumerate(cases, start=10):
            resp = await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": idx,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": args},
                },
            )
            assert resp.status_code == 200
            rpc = _parse_mcp_http_body(resp)
            assert "result" in rpc, f"{tool_name} returned error: {rpc}"
            text = rpc["result"]["content"][0]["text"]
            payload = json.loads(text)
            _assert_contract(payload, expected_area)
            # With Supabase unconfigured, fail-soft gaps should be reported for external tools
            if expected_area in ("seo", "retention", "crm_revenue", "data_gaps"):
                assert len(payload["gaps"]) >= 1


# ── Input Validation ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cockpit_input_validation(session):
    async def _call(name: str, args: dict) -> dict:
        res = await leads_mcp.call_tool(name, args)
        if isinstance(res, tuple):
            res = res[0]
        return json.loads(res[0].text)

    bad_period = await _call("cockpit_overview", {"period": "999y"})
    assert bad_period["code"] == "validation_error" and "period" in bad_period["error"]

    bad_channel = await _call("cockpit_outreach", {"channel": "carrier_pigeon"})
    assert bad_channel["code"] == "validation_error" and "channel" in bad_channel["error"]

    bad_cid = await _call("cockpit_outreach", {"campaign_id": -5})
    assert bad_cid["code"] == "validation_error" and "campaign_id" in bad_cid["error"]

    bad_plat = await _call("cockpit_retention", {"platform": "myspace"})
    assert bad_plat["code"] == "validation_error" and "platform" in bad_plat["error"]


# ── Outreach & Data Gaps against real SQLite test DB ────────────────────────

@pytest.mark.asyncio
async def test_cockpit_outreach_and_data_gaps_local_db(session, monkeypatch):
    # Exercise the local fallback collector directly (service delegation is tested below).
    async def _no_service(*_args, **_kwargs):
        return None

    monkeypatch.setattr(mct, "_try_cockpit_service", _no_service)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    ib_ok = await make_inbox(session, email="ok@example.com")
    ib_bad = await make_inbox(session, email="paused@example.com")
    ib_bad.paused = True
    ib_bad.auto_paused_at = now - timedelta(hours=2)
    ib_bad.auto_pause_reason = "Bounce rate 4.2% > 3%"

    camp1 = await make_campaign(session, name="YouTube DACH", paused=False)
    camp2 = await make_campaign(session, name="NRW Betriebe", paused=True)
    lead1 = await make_lead(session, email="a@creator.de")
    lead2 = await make_lead(session, email="b@creator.de")
    await make_campaign_lead(session, camp1.id, lead1.id)
    await make_campaign_lead(session, camp1.id, lead2.id)
    await make_email_log(session, lead1.id, camp1.id, inbox_id=ib_ok.id, sent_at=now - timedelta(days=1))
    await make_email_log(session, lead2.id, camp1.id, inbox_id=ib_ok.id, sent_at=now - timedelta(days=1))

    lr = LeadReply(lead_id=lead1.id, campaign_id=camp1.id, replied_at=now - timedelta(hours=5))
    session.add(lr)
    await session.flush()
    session.add(
        ReplyInbox(
            lead_reply_id=lr.id,
            lead_id=lead1.id,
            campaign_id=camp1.id,
            inbox_id=ib_ok.id,
            from_email="a@creator.de",
            classification="unklassifiziert_echt",
            is_positive=None,
            status="neu",
            created_at=now - timedelta(hours=5),
        )
    )
    session.add(BounceEvent(email="b@creator.de", inbox_id=ib_bad.id, kind="hard", created_at=now - timedelta(hours=4)))
    session.add(BlocklistEntry(value="init@firma.de", kind="email", reason="initiativ-apply 2026-12-26"))
    await session.commit()

    # Full outreach query
    out = await mct.cockpit_outreach_core(session, period="30d", channel="all")
    _assert_contract(out, "outreach")
    kpi_map = {k["key"]: k["value"] for k in out["kpis"]}
    assert kpi_map["sent"] == 2
    assert kpi_map["replied"] == 1
    assert kpi_map["unclassified_replies"] == 1
    assert kpi_map["inboxes_auto_paused"] == 1
    assert any("auto-pausiert" in a["title"].lower() for a in out["alerts"])
    assert any("unklassifizierte" in a["title"].lower() for a in out["alerts"])
    assert len(out["series"]) >= 1

    # Filtered by campaign_id
    out_c1 = await mct.cockpit_outreach_core(session, period="30d", channel="quickly", campaign_id=camp1.id)
    assert len(out_c1["breakdown"]) == 1
    assert out_c1["breakdown"][0]["campaign_id"] == camp1.id

    # Data gaps detects unclassified reply, auto-paused inbox, empty crm_leads, missing Supabase envs
    gaps_res = await mct.cockpit_data_gaps_core(session)
    _assert_contract(gaps_res, "data_gaps")
    gap_metrics = {g["metric"] for g in gaps_res["gaps"]}
    assert "reply_inbox_unclassified" in gap_metrics
    assert "inboxes_auto_paused" in gap_metrics
    assert "quickly_crm_leads_empty" in gap_metrics


# ── SEO, Retention (curve normalization) & CRM/Revenue with mocked Supabase ──

@pytest.mark.asyncio
async def test_cockpit_seo_retention_crm_with_mocked_supabase(session, monkeypatch):
    # Exercise the local fallback collectors directly (real service delegation is tested below).
    async def _no_service(*_args, **_kwargs):
        return None

    monkeypatch.setattr(mct, "_try_cockpit_service", _no_service)

    today = cc._berlin_today()
    cur_day = (today - timedelta(days=2)).isoformat()
    prev_day = (today - timedelta(days=35)).isoformat()

    async def fake_sb_rpc_ro(client, prefix, fn_name, payload=None):
        if fn_name == "profilfoto_lab_get_seo_daily":
            return [
                {"domain": "profilfoto-ki.de", "day": cur_day, "clicks": 200, "impressions": 4000, "avg_position": 8.4, "geo_citations": 50},
                {"domain": "profilfoto-ki.de", "day": prev_day, "clicks": 100, "impressions": 2000, "avg_position": 10.0, "geo_citations": 20},
                {"domain": "autohaus-video.de", "day": cur_day, "clicks": 40, "impressions": 1000, "avg_position": 14.2, "geo_citations": 5},
                {"domain": "autohaus-video.de", "day": prev_day, "clicks": 80, "impressions": 1500, "avg_position": 12.0, "geo_citations": 10},
            ]
        if fn_name == "profilfoto_lab_get_seo_extras":
            return [{"domain": "profilfoto-ki.de", "pages_built": 512}, {"domain": "autohaus-video.de", "pages_built": 0}]
        if fn_name == "profilfoto_lab_get_reels":
            return [
                {
                    "piece_key": "PF-042",
                    "platform": "instagram",
                    "title": "Bewerbungsfoto Fehler",
                    "views": 12000,
                    "retention_curve": [100 - i * 0.6 for i in range(100)],
                    "script_clip1": "Hook text",
                }
            ]
        if fn_name in ("profilfoto_lab_get_autohaus_reels", "profilfoto_lab_get_kiauto_reels"):
            return []
        if fn_name == "lab_app_downloads_daily":
            return [{"day": cur_day, "downloads": 18}]
        return []

    async def fake_sb_get_ro(client, prefix, table, params, *, schema="claw"):
        if table == "angebote":
            return [{"id": 1, "status": "sent", "brutto_eur": 4500.0}]
        return []

    async def fake_fetch_crm_raw(client):
        return {
            "contacts": [{"id": 1, "overall_status": "warm", "reminder_date": cur_day}],
            "deals": [{"id": 10, "value": 3000.0, "reminder_date": cur_day}],
            "tasks": [],
            "angebot_events": [],
        }

    async def fake_load_analytics_bundle(days=None, *, period=None):
        return {
            "revenue": {"total_eur": 653.62, "paid_orders": 56},
            "kikarte": {"warm_leads": 8, "pdfs_14d": 417},
        }

    monkeypatch.setattr(mct, "_sb_rpc_ro", fake_sb_rpc_ro)
    monkeypatch.setattr(mct, "_sb_get_ro", fake_sb_get_ro)
    monkeypatch.setattr(cc, "_fetch_crm_raw", fake_fetch_crm_raw)
    monkeypatch.setattr(cc, "_load_analytics_bundle", fake_load_analytics_bundle)

    # SEO
    seo = await mct.cockpit_seo_core(session, period="30d", domain="all")
    _assert_contract(seo, "seo")
    assert {r["domain"]: r["trend"] for r in seo["breakdown"]} == {
        "profilfoto-ki.de": "winner",
        "autohaus-video.de": "loser",
    }
    assert any("autohaus-video.de" in a["title"] for a in seo["alerts"])

    # Retention (100-point -> 20-point normalization + piece_key filter)
    ret = await mct.cockpit_retention_core(session, period="30d", brand="profilfoto", platform="ig", piece_key="PF-042")
    _assert_contract(ret, "retention")
    assert len(ret["series"]) == 20
    assert ret["series"][0]["pct_progress"] == 0.0
    assert ret["series"][-1]["pct_progress"] == 100.0
    assert any(r.get("piece_key") == "PF-042" for r in ret["breakdown"])

    # CRM & Revenue
    crm = await mct.cockpit_crm_revenue_core(session, period="30d", segment="all")
    _assert_contract(crm, "crm_revenue")
    kpi_map = {k["key"]: k["value"] for k in crm["kpis"]}
    assert kpi_map["revenue_eur"] == 653.62
    assert kpi_map["angebote_eur"] == 4500.0
    assert kpi_map["open_deals_eur"] == 3000.0
    assert kpi_map["due_followups"] == 2
    assert kpi_map["kikarte_warm"] == 8
    assert kpi_map["app_downloads"] == 18


# ── Delegation to app.services.cockpit_service when present ─────────────────

@pytest.mark.asyncio
async def test_delegates_to_cockpit_service_when_available(session, monkeypatch):
    fake_pkg = types.ModuleType("app.services")
    fake_mod = types.ModuleType("app.services.cockpit_service")

    async def get_seo_cockpit(db, period="30d", domain="all"):
        return {
            "area": "seo",
            "period": period,
            "updated_at": "2026-12-26T15:00:00Z",
            "kpis": [{"key": "clicks", "label": "Klicks", "value": 9999, "unit": "count", "delta_pct": 12.5}],
            "funnel": {"title": "From Service", "stages": []},
            "series": [],
            "breakdown": [{"domain": domain, "clicks": 9999}],
            "alerts": [],
            "gaps": [],
        }

    fake_mod.get_seo_cockpit = get_seo_cockpit
    monkeypatch.setitem(sys.modules, "app.services", fake_pkg)
    monkeypatch.setitem(sys.modules, "app.services.cockpit_service", fake_mod)

    res = await mct.cockpit_seo_core(session, period="14d", domain="profilfoto-ki.de")
    _assert_contract(res, "seo")
    assert res["source"] == "cockpit_service"
    assert res["kpis"][0]["value"] == 9999
    assert res["breakdown"][0]["domain"] == "profilfoto-ki.de"


@pytest.mark.asyncio
async def test_cockpit_mcp_end_to_end_delegation_to_real_cockpit_service(session, monkeypatch):
    """Verify all 6 MCP tools delegate cleanly to real app.services.cockpit_service."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = cs._berlin_today()
    cur_day = (today - timedelta(days=1)).isoformat()

    ib = await make_inbox(session, email="integ@example.com")
    camp = await make_campaign(session, name="Integ Campaign", paused=False)
    lead = await make_lead(session, email="lead@example.com")
    await make_campaign_lead(session, camp.id, lead.id)
    await make_email_log(session, lead.id, camp.id, inbox_id=ib.id, sent_at=now - timedelta(hours=3))
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=now - timedelta(hours=1))
    session.add(lr)
    await session.flush()
    session.add(
        ReplyInbox(
            lead_reply_id=lr.id,
            lead_id=lead.id,
            campaign_id=camp.id,
            inbox_id=ib.id,
            from_email="lead@example.com",
            classification="unklassifiziert_echt",
            is_positive=None,
            status="neu",
            created_at=now - timedelta(hours=1),
        )
    )
    await session.commit()

    async def fake_sb_rpc(client, prefix, fn_name, payload=None):
        if fn_name == "profilfoto_lab_get_seo_daily":
            return [{"domain": "profilfoto-ki.de", "day": cur_day, "clicks": 150, "impressions": 3000, "avg_position": 7.5}]
        if fn_name == "profilfoto_lab_get_reels":
            return [
                {
                    "piece_key": "PFS-099",
                    "platform": "instagram",
                    "views": 5000,
                    "retention_curve": [100 - i for i in range(20)],
                }
            ]
        return []

    async def fake_sb_get(client, prefix, table, params, *, schema="public"):
        if table == "orders":
            return [{"amount_cents": 2900, "status": "paid", "created_at": f"{cur_day}T10:00:00Z"}]
        if table == "contacts":
            return [{"id": 1, "overall_status": "warm", "reminder_date": cur_day, "account": {"segment": "auto"}}]
        return []

    monkeypatch.setattr(cs, "_sb_rpc", fake_sb_rpc)
    monkeypatch.setattr(cs, "_sb_get", fake_sb_get)

    # 1. Retention with UI alias 'instagram' must match 'ig'
    ret = await mct.cockpit_retention_core(session, period="30d", brand="profilfoto", platform="instagram")
    _assert_contract(ret, "retention")
    assert ret["source"] == "cockpit_service"
    assert any(r["piece_key"] == "PFS-099" for r in ret["breakdown"])
    assert len(ret["series"]) == 1 and ret["series"][0]["sample_size"] == 1

    # 2. Overview runs all 4 pillars concurrently on the same AsyncSession without transaction collision
    overview = await mct.cockpit_overview_core(session, period="30d")
    _assert_contract(overview, "overview")
    ov_kpis = {k["key"]: k["value"] for k in overview["kpis"]}
    assert ov_kpis["outreach_sent"] == 1
    assert ov_kpis["outreach_replied"] == 1
    assert ov_kpis["seo_clicks"] == 150
    assert ov_kpis["retention_views"] == 5000
    assert ov_kpis["revenue_eur"] == 29.0
    assert ov_kpis["due_followups"] == 1

    # 3. Data gaps delegates to get_gaps_cockpit and preserves MCP area='data_gaps'
    gaps = await mct.cockpit_data_gaps_core(session)
    _assert_contract(gaps, "data_gaps")
    assert gaps["source"] == "cockpit_service"
    assert len(gaps["kpis"]) >= 1


# ── gehirn_add_signal MCP Tool ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_gehirn_add_signal_writes_append_only_and_scans_secrets(monkeypatch):
    import base64

    # 1. Credential scan blocks before any HTTP call (even without token)
    monkeypatch.delenv("GEHIRN_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(mct.CockpitValidationError, match="Secret"):
        await mct.gehirn_add_signal_core(
            titel="Audit Leak Check",
            inhalt="Token: ghp_1234567890abcdef1234567890abcdef1234",
            author="codex-cloud",
        )

    # 2. Missing token returns fail-soft not_configured
    no_tok = await mct.gehirn_add_signal_core(
        titel="Codex Befund",
        inhalt="Alles sauber geprüft.",
        author="codex-cloud",
    )
    assert no_tok["ok"] is False
    assert no_tok["code"] == "not_configured"

    # 3. Happy path PUT to GitHub Contents API (append-only: no sha!)
    monkeypatch.setenv("GEHIRN_GITHUB_TOKEN", "test-gh-token")
    monkeypatch.setenv("GEHIRN_GITHUB_REPO", "TRW123123/safak-gehirn")
    monkeypatch.setenv("GEHIRN_GITHUB_BRANCH", "main")

    captured: list[tuple[str, dict]] = []
    real_async_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append((request.url.path, body))
        # Simulate 422 collision on first path to test append-only suffix retry
        if len(captured) == 1:
            return httpx.Response(422, json={"message": "sha wasn't supplied"}, request=request)
        return httpx.Response(
            201,
            json={
                "content": {
                    "sha": "blob-sha-1",
                    "html_url": f"https://github.com/TRW123123/safak-gehirn/blob/main/{request.url.path.split('/contents/')[-1]}",
                },
                "commit": {"sha": "commit-sha-1"},
            },
            request=request,
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        mct.httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, transport=transport, **kw),
    )

    res = await mct.gehirn_add_signal_core(
        titel="CTR Drop auf Bewerbungsfoto",
        inhalt="Position stabil bei 3.1, CTR -32% vs 7d Median.",
        author="codex-cloud",
        typ="HEARTBEAT",
        projekt_id="P008",
        quelle="gsc_daily_summary:2027-01-01",
        datum="2027-01-01",
    )
    assert res["ok"] is True
    assert res["path"].startswith("eingang/2027-01-01-codex-cloud-ctr-drop-auf-bewerbungsfoto-")
    assert res["path"].endswith(".md")
    assert res["sha"] == "blob-sha-1"
    assert len(captured) == 2
    # Verify append-only: neither request sent a `sha` field
    for _path, req_body in captured:
        assert "sha" not in req_body
        assert req_body["branch"] == "main"

    decoded_md = base64.b64decode(captured[1][1]["content"]).decode("utf-8")
    assert 'projekt_id: "P008"' in decoded_md
    assert 'typ: "HEARTBEAT"' in decoded_md
    assert "# CTR Drop auf Bewerbungsfoto" in decoded_md
    assert "Position stabil bei 3.1" in decoded_md
