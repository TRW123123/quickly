"""MCP update_campaign_inboxes + shared PATCH /api/campaigns/{id} inbox path. No network."""

import json

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select

from app.mcp_campaigns import update_campaign_inboxes_core
from app.mcp_leads import leads_mcp
from app.models import CampaignInbox, CampaignStartLog
from app.routers.campaigns import update_campaign
from app.routers.schedule import run_recalculate_all_in_new_session
from app.schemas import CampaignUpdate
from tests.conftest import make_campaign, make_campaign_inbox, make_campaign_lead, make_inbox, make_lead

ADMIN = "SafakTepecik@STAutomatisierung.onmicrosoft.com"


async def _setup(session, with_lead=True):
    """Campaign sending via inboxes a, b; c and d are free; p is paused."""
    ib = {k: await make_inbox(session, email=f"{k}@example.com") for k in ("a", "b", "c", "d", "p")}
    ib["p"].paused = True
    camp = await make_campaign(session, name="Kampagne 5", paused=False)
    await make_campaign_inbox(session, camp.id, ib["a"].id, position=0)
    await make_campaign_inbox(session, camp.id, ib["b"].id, position=1)
    if with_lead:
        lead = await make_lead(session, email="lead@example.com")
        await make_campaign_lead(session, camp.id, lead.id)
    await session.flush()
    return camp, ib


async def _assigned(session, campaign_id):
    rows = (
        await session.execute(
            select(CampaignInbox.inbox_id)
            .where(CampaignInbox.campaign_id == campaign_id)
            .order_by(CampaignInbox.position)
        )
    ).all()
    return [r[0] for r in rows]


async def _audit(session):
    return (
        await session.execute(
            select(CampaignStartLog).where(CampaignStartLog.action == "update_campaign_inboxes")
        )
    ).scalars().all()


@pytest.mark.asyncio
async def test_replace_success(session):
    camp, ib = await _setup(session)
    new = [ib["c"].id, ib["a"].id, ib["b"].id, ib["d"].id]
    res = await update_campaign_inboxes_core(session, camp.id, new, True, caller={"user": "t@x", "api_key_id": 7})
    assert res["ok"] and res["changed"] and res["recalculation_needed"] is True
    assert await _assigned(session, camp.id) == new
    assert [i["id"] for i in res["current_inboxes"]] == [ib["a"].id, ib["b"].id]
    assert [i["id"] for i in res["new_inboxes"]] == new
    assert {i["email"] for i in res["added"]} == {"c@example.com", "d@example.com"}
    assert res["removed"] == [] and res["campaign"]["status"] == "active"
    row = (await _audit(session))[0]
    assert row.result.startswith("updated:") and row.approved_by_safak is True
    assert row.user == "t@x" and row.api_key_id == 7 and row.campaign_id == camp.id
    assert f"old={[ib['a'].id, ib['b'].id]}" in row.result and f"new={new}" in row.result


@pytest.mark.asyncio
async def test_replace_removes_and_no_recalc_without_leads(session):
    camp, ib = await _setup(session, with_lead=False)
    res = await update_campaign_inboxes_core(session, camp.id, [ib["c"].id], True)
    assert res["ok"] and res["recalculation_needed"] is False
    assert {i["id"] for i in res["removed"]} == {ib["a"].id, ib["b"].id}
    assert await _assigned(session, camp.id) == [ib["c"].id]


@pytest.mark.asyncio
async def test_add_mode_keeps_existing(session):
    camp, ib = await _setup(session)
    res = await update_campaign_inboxes_core(session, camp.id, [ib["c"].id, ib["a"].id], True, mode="add")
    assert res["ok"]
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id, ib["c"].id]
    bad = await update_campaign_inboxes_core(session, camp.id, [ib["c"].id], True, mode="merge")
    assert bad["ok"] is False and "mode" in bad["error"]


@pytest.mark.asyncio
async def test_unchanged(session):
    camp, ib = await _setup(session)
    res = await update_campaign_inboxes_core(session, camp.id, [ib["a"].id, ib["b"].id], True)
    assert res["ok"] and res["changed"] is False and res["recalculation_needed"] is False
    assert (await _audit(session))[0].result.startswith("unchanged:")


@pytest.mark.asyncio
async def test_dry_run_writes_nothing(session):
    camp, ib = await _setup(session)
    res = await update_campaign_inboxes_core(session, camp.id, [ib["a"].id, ib["c"].id], True, dry_run=True)
    assert res["ok"] and res["dry_run"] and res["changed"]
    assert res["would_recalculate"] is True and res["recalculation_needed"] is False
    assert res["campaign"] == {"id": camp.id, "name": "Kampagne 5", "status": "active", "paused": False}
    assert [i["email"] for i in res["added"]] == ["c@example.com"]
    assert [i["email"] for i in res["removed"]] == ["b@example.com"]
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id]
    rows = await _audit(session)
    assert len(rows) == 1 and rows[0].result.startswith("dry_run ok")


@pytest.mark.asyncio
async def test_requires_approval_also_for_dry_run(session):
    camp, ib = await _setup(session)
    for bad in (False, None, "true", 1):
        for dry in (False, True):
            res = await update_campaign_inboxes_core(session, camp.id, [ib["c"].id], bad, dry_run=dry)
            assert res["ok"] is False and "approved_by_safak" in res["error"]
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id]
    rows = await _audit(session)
    assert len(rows) == 8 and all("rejected" in r.result for r in rows)


@pytest.mark.asyncio
async def test_unknown_campaign(session):
    _, ib = await _setup(session)
    res = await update_campaign_inboxes_core(session, 99999, [ib["c"].id], True)
    assert res["ok"] is False and res["error"] == "campaign not found"
    row = (await _audit(session))[0]
    assert row.campaign_id == 99999 and row.result.startswith("rejected: campaign not found")


@pytest.mark.asyncio
async def test_unknown_and_inactive_inbox(session):
    camp, ib = await _setup(session)
    res = await update_campaign_inboxes_core(session, camp.id, [ib["a"].id, 4242], True)
    assert res["ok"] is False and "unknown inbox ids: [4242]" in res["error"]
    res = await update_campaign_inboxes_core(session, camp.id, [ib["a"].id, ib["p"].id], True)
    assert res["ok"] is False and "inactive" in res["error"] and "p@example.com" in res["error"]
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id]


@pytest.mark.asyncio
async def test_bad_lists(session):
    camp, ib = await _setup(session)
    for bad, msg in (
        ([], "non-empty"),
        (None, "non-empty"),
        ("5,6", "non-empty"),
        ([ib["c"].id, ib["c"].id], "duplicate"),
        ([ib["c"].id, "6"], "only integers"),
        ([True], "only integers"),
    ):
        res = await update_campaign_inboxes_core(session, camp.id, bad, True)
        assert res["ok"] is False and msg in res["error"], (bad, res)
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id]
    assert len(await _audit(session)) == 6


@pytest.mark.asyncio
async def test_admin_inbox_refused_case_insensitive(session):
    camp, ib = await _setup(session)
    admin = await make_inbox(session, email=ADMIN.lower())
    for mode in ("replace", "add"):
        res = await update_campaign_inboxes_core(session, camp.id, [ib["a"].id, admin.id], True, mode=mode)
        assert res["ok"] is False and "never be assigned" in res["error"]
    admin.email = ADMIN.upper()
    await session.flush()
    res = await update_campaign_inboxes_core(session, camp.id, [admin.id], True, dry_run=True)
    assert res["ok"] is False
    assert await _assigned(session, camp.id) == [ib["a"].id, ib["b"].id]


@pytest.mark.asyncio
async def test_patch_endpoint_unchanged(session):
    """PATCH still replaces the list as given (no MCP validation) and enqueues the global recalc."""
    camp, ib = await _setup(session)
    bt = BackgroundTasks()
    resp = await update_campaign(camp.id, CampaignUpdate(inbox_ids=[ib["d"].id, ib["p"].id]), bt, session)
    assert resp.inbox_ids == [ib["d"].id, ib["p"].id]
    assert await _assigned(session, camp.id) == [ib["d"].id, ib["p"].id]
    assert [t.func for t in bt.tasks] == [run_recalculate_all_in_new_session]
    # empty list still allowed via the UI path; no leads -> no recalc
    camp2, _ = await _setup_no_lead_campaign(session, ib)
    bt2 = BackgroundTasks()
    resp2 = await update_campaign(camp2.id, CampaignUpdate(inbox_ids=[]), bt2, session)
    assert resp2.inbox_ids == [] and bt2.tasks == []
    assert await _audit(session) == []


async def _setup_no_lead_campaign(session, ib):
    camp = await make_campaign(session, name="Leer")
    await make_campaign_inbox(session, camp.id, ib["a"].id)
    return camp, ib


@pytest.mark.asyncio
async def test_tool_registered_and_schedules_recalc(engine, session, monkeypatch):
    camp, ib = await _setup(session)
    await session.commit()
    calls = []
    monkeypatch.setattr("app.mcp_campaigns._schedule_global_recalc", lambda: calls.append(1))
    assert "update_campaign_inboxes" in {t.name for t in await leads_mcp.list_tools()}

    async def call(args):
        res = await leads_mcp.call_tool("update_campaign_inboxes", args)
        if isinstance(res, tuple):
            res = res[0]
        return json.loads(res[0].text)

    new = [ib["a"].id, ib["b"].id, ib["c"].id]
    out = await call({"campaign_id": camp.id, "inbox_ids": new, "approved_by_safak": "true"})
    assert out["ok"] is False and calls == []
    out = await call({"campaign_id": camp.id, "inbox_ids": new, "approved_by_safak": True, "dry_run": True})
    assert out["ok"] and out["dry_run"] and calls == []
    out = await call({"campaign_id": camp.id, "inbox_ids": new, "approved_by_safak": True})
    assert out["ok"] and out["recalculation_scheduled"] is True and calls == [1]
    out = await call({"campaign_id": camp.id, "inbox_ids": new, "approved_by_safak": True})
    assert out["ok"] and out["changed"] is False and calls == [1]
    assert await _assigned(session, camp.id) == new
    assert len(await _audit(session)) == 4
