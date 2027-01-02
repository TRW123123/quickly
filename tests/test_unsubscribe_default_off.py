"""Campaigns never carry unsubscribe links/headers (off by default and not enableable)."""
import pytest
from sqlalchemy import select

from app.models import Campaign
from app.schemas import CampaignCreate
from tests.test_send_compliance import _setup, sent  # noqa: F401


@pytest.mark.asyncio
async def test_rest_mcp_and_model_default_to_no_unsubscribe(session):
    from app.routers.campaigns import create_campaign
    from app.mcp_campaigns import create_campaign_core

    data = CampaignCreate(name="REST default", inbox_ids=[], paused=True)
    assert data.add_unsubscribe_header is False
    assert data.add_one_click_unsubscribe is False
    rest = await create_campaign(data, db=session)
    assert rest.add_unsubscribe_header is False
    assert rest.add_one_click_unsubscribe is False

    mcp = await create_campaign_core(session, name="MCP default")
    model = Campaign(name="Model default", paused=True)
    session.add(model)
    await session.flush()

    for cid in (rest.id, mcp["id"], model.id):
        c = (await session.execute(select(Campaign).where(Campaign.id == cid))).scalar_one()
        await session.refresh(c)
        assert c.add_unsubscribe_header is False
        assert c.add_one_click_unsubscribe is False

    explicit = CampaignCreate(
        name="Explicit opt-in", inbox_ids=[], paused=True,
        add_unsubscribe_header=True, add_one_click_unsubscribe=True,
    )
    opted = await create_campaign(explicit, db=session)
    # hard block (2027-01-02): an explicit opt-in is forced back to False
    assert opted.add_unsubscribe_header is False
    assert opted.add_one_click_unsubscribe is False


@pytest.mark.asyncio
async def test_default_campaign_mail_keeps_imprint_without_unsubscribe(session, sent):
    import app.jobs as jobs_mod

    _, _, _, _, slot = await _setup(session)
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1
    call = sent[0]
    assert "Teststr. 1, 12345 Teststadt" in call["body"]
    assert "Keine weiteren E-Mails erhalten" not in call["body"]
    assert "/u/" not in call["body"]
    assert not call["list_unsubscribe_url"]
    assert not call["list_unsubscribe_one_click"]
