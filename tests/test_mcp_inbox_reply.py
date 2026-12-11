"""MCP inbox tools: get_reply_thread, send_reply, list_replies(unanswered_only). No network, mocked send."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.mcp_campaigns import (
    _reply_subject,
    get_reply_thread_core,
    list_replies_core,
    send_reply_core,
)
from app.mcp_leads import leads_mcp
from app.models import (
    CampaignLead,
    CampaignStartLog,
    GmailAccount,
    GmailMessage,
    GmailThread,
    LeadReply,
    Office365Account,
    Office365Message,
    Office365Thread,
)
from app.sender import SendResult
from tests.conftest import make_campaign, make_campaign_lead, make_email_log, make_inbox, make_lead

T0 = datetime(2026, 11, 1, 10, 0, 0)


def _ms(dt):
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _hdr(frm, to, subject, mid, irt=""):
    h = [
        {"name": "From", "value": frm},
        {"name": "To", "value": to},
        {"name": "Subject", "value": subject},
        {"name": "Message-ID", "value": mid},
    ]
    if irt:
        h.append({"name": "In-Reply-To", "value": irt})
    return json.dumps(h)


async def _setup(session, stop_on_reply=True, inbox_email="sender@example.com"):
    inbox = await make_inbox(session, email=inbox_email, provider="gmail")
    session.add(GmailAccount(inbox_id=inbox.id, google_email=inbox_email, access_token="t", refresh_token="r"))
    camp = await make_campaign(session, name="Camp")
    camp.stop_on_reply = stop_on_reply
    lead = await make_lead(session, email="lead@example.com", name="Lea")
    cl = await make_campaign_lead(session, camp.id, lead.id)
    log = await make_email_log(session, lead.id, camp.id, inbox_id=inbox.id, sent_at=T0, subject="Hallo")
    log.message_id = "<c1@example.com>"
    log.thread_id = "th1"
    log.body = "Unsere erste Mail"
    session.add(GmailThread(inbox_id=inbox.id, thread_id="th1", snippet="x", last_internal_date=_ms(T0)))
    await session.flush()
    session.add_all(
        [
            GmailMessage(inbox_id=inbox.id, message_id="g-out", thread_id="th1", internal_date=_ms(T0),
                         headers_json=_hdr(inbox_email, "lead@example.com", "Hallo", "<c1@example.com>"),
                         body_fetched=True, body_plain="Unsere erste Mail", label_ids_json="[]"),
            GmailMessage(inbox_id=inbox.id, message_id="g-in", thread_id="th1",
                         internal_date=_ms(T0 + timedelta(hours=2)),
                         headers_json=_hdr("Lea <lead@example.com>", inbox_email, "Re: Hallo", "<l1@lead.com>", "<c1@example.com>"),
                         body_fetched=True, body_plain="Ja, bitte melden Sie sich.", label_ids_json="[]"),
        ]
    )
    reply = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=2))
    session.add(reply)
    await session.flush()
    return inbox, camp, lead, cl, reply


@pytest.fixture
def sent_calls(monkeypatch):
    calls = []

    def fake_send_email(**kwargs):
        calls.append(kwargs)
        return SendResult(message_id="<out1@example.com>", thread_id=kwargs.get("thread_id"), gmail_message_id="g-new")

    monkeypatch.setattr("app.routers.unibox.send_email", fake_send_email)
    return calls


def test_reply_subject_no_double_re():
    assert _reply_subject("Hallo") == "Re: Hallo"
    assert _reply_subject("Re: Hallo") == "Re: Hallo"
    assert _reply_subject("AW: Hallo") == "AW: Hallo"


@pytest.mark.asyncio
async def test_get_reply_thread(session):
    inbox, camp, lead, cl, reply = await _setup(session)
    for kw in ({"reply_id": reply.id}, {"lead_id": lead.id}):
        data = await get_reply_thread_core(session, **kw)
        msgs = data["messages"]
        assert [m["direction"] for m in msgs] == ["outbound", "inbound"]
        assert msgs[0]["kind"] == "campaign" and msgs[1]["kind"] == "lead_reply"
        assert msgs[1]["body"] == "Ja, bitte melden Sie sich."
        assert msgs[1]["message_id"] == "<l1@lead.com>" and msgs[1]["in_reply_to"] == "<c1@example.com>"
        assert msgs[1]["provider_message_id"] == "g-in" and msgs[1]["inbox_id"] == inbox.id
        assert msgs[1]["inbox_email"] == "sender@example.com" and msgs[1]["campaign"]["id"] == camp.id
        assert msgs[0]["body"] == "Unsere erste Mail" and data["replies"][0]["reply_id"] == reply.id
    from app.mcp_campaigns import ToolError
    with pytest.raises(ToolError):
        await get_reply_thread_core(session)
    with pytest.raises(ToolError):
        await get_reply_thread_core(session, reply_id=99999)


@pytest.mark.asyncio
async def test_send_reply_requires_approval(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session)
    for bad in (False, None, "true", 1):
        res = await send_reply_core(session, reply.id, "Hallo", bad)
        assert res["ok"] is False and "approved_by_safak" in res["error"]
    assert sent_calls == []
    logs = (await session.execute(select(CampaignStartLog).where(CampaignStartLog.action == "send_reply"))).scalars().all()
    assert len(logs) == 4 and all(l.result.startswith("rejected") for l in logs)


@pytest.mark.asyncio
async def test_send_reply_dry_run(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session)
    res = await send_reply_core(session, reply.id, "Gerne!", True, dry_run=True)
    assert res["ok"] and res["dry_run"] and res["sent"] is False
    plan = res["plan"]
    assert plan["from_inbox"]["email"] == "sender@example.com" and plan["to"] == "lead@example.com"
    assert plan["subject"] == "Re: Hallo" and plan["thread_id"] == "th1" and plan["in_reply_to"] == "<l1@lead.com>"
    assert sent_calls == []
    assert (await session.execute(select(GmailMessage).where(GmailMessage.message_id == "g-new"))).first() is None
    row = (await session.execute(select(CampaignStartLog).where(CampaignStartLog.action == "send_reply"))).scalar_one()
    assert row.result.startswith("dry_run ok") and row.approved_by_safak is True


@pytest.mark.asyncio
async def test_send_reply_success_thread_and_followup_stop(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session)
    assert await _unanswered(session)
    res = await send_reply_core(session, reply.id, "Gerne, Dienstag 10 Uhr?", True, caller={"user": "t@x"})
    assert res["ok"] and res["sent"]
    assert len(sent_calls) == 1
    kw = sent_calls[0]
    assert kw["from_email"] == "sender@example.com" and kw["to_email"] == "lead@example.com"
    assert kw["subject"] == "Re: Hallo" and kw["thread_id"] == "th1" and kw["reply_to_msg_id"] == "<l1@lead.com>"
    # visible in the thread as a manual reply
    data = await get_reply_thread_core(session, reply_id=reply.id)
    last = data["messages"][-1]
    assert last["kind"] == "manual_reply" and last["direction"] == "outbound"
    assert last["body"] == "Gerne, Dienstag 10 Uhr?" and last["provider_message_id"] == "g-new"
    # follow-ups stopped: stop_on_reply campaign + existing LeadReply
    assert res["followups_stopped_by"] == "stop_on_reply"
    from app.campaign_lead_status import campaign_lead_may_receive_sends
    assert (await session.get(CampaignLead, cl.id)).sending_paused is False
    row = (await session.execute(select(CampaignStartLog).where(CampaignStartLog.action == "send_reply"))).scalar_one()
    assert row.result.startswith("sent:") and row.user == "t@x"
    assert "Dienstag" in row.result and len(row.result) < 400
    # now answered
    assert not await _unanswered(session)


async def _unanswered(session):
    return (await list_replies_core(session, unanswered_only=True))["count"] == 1


@pytest.mark.asyncio
async def test_send_reply_pauses_when_stop_on_reply_disabled(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session, stop_on_reply=False)
    res = await send_reply_core(session, reply.id, "Hi", True, subject="Eigener Betreff")
    assert res["ok"] and res["followups_stopped_by"] == "sending_paused"
    assert sent_calls[0]["subject"] == "Eigener Betreff"
    cl2 = await session.get(CampaignLead, cl.id)
    from app.campaign_lead_status import campaign_lead_may_receive_sends
    assert cl2.sending_paused is True and not campaign_lead_may_receive_sends(cl2, lead)


@pytest.mark.asyncio
async def test_send_reply_refuses_admin_inbox_case_insensitive(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session, inbox_email="SafakTepecik@STAutomatisierung.onmicrosoft.com")
    for dry in (True, False):
        res = await send_reply_core(session, reply.id, "Hi", True, dry_run=dry)
        assert res["ok"] is False and "blocked" in res["error"]
    assert sent_calls == []


@pytest.mark.asyncio
async def test_send_reply_failure_is_reported_and_logged(session, monkeypatch):
    inbox, camp, lead, cl, reply = await _setup(session, stop_on_reply=False)
    monkeypatch.setattr("app.routers.unibox.send_email", lambda **kw: None)
    res = await send_reply_core(session, reply.id, "Hi", True)
    assert res["ok"] is False and "send failed" in res["error"]
    assert (await session.get(CampaignLead, cl.id)).sending_paused is False
    row = (await session.execute(select(CampaignStartLog).where(CampaignStartLog.action == "send_reply"))).scalar_one()
    assert row.result.startswith("rejected: send failed")


@pytest.mark.asyncio
async def test_send_reply_office365_plan_uses_graph_reply_target(session, sent_calls):
    inbox = await make_inbox(session, email="o@example.com", provider="office365")
    camp = await make_campaign(session)
    lead = await make_lead(session, email="lead@example.com")
    await make_campaign_lead(session, camp.id, lead.id)
    session.add(Office365Thread(inbox_id=inbox.id, conversation_id="conv1", subject="Hi"))
    await session.flush()
    session.add(Office365Message(inbox_id=inbox.id, message_id="graph-1", conversation_id="conv1",
                                 internet_message_id="<g1@lead.com>", received_at=T0, subject="AW: Hi",
                                 from_address="lead@example.com", to_addresses='["o@example.com"]',
                                 body_plain="Ja"))
    reply = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=T0)
    session.add(reply)
    await session.flush()
    res = await send_reply_core(session, reply.id, "Danke", True, dry_run=True)
    assert res["ok"]
    assert res["plan"]["graph_reply_to_message_id"] == "graph-1"
    assert res["plan"]["subject"] == "AW: Hi" and res["plan"]["from_inbox"]["provider"] == "office365"


@pytest.mark.asyncio
async def test_list_replies_unanswered_only(session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session)
    base = await list_replies_core(session)
    assert base["count"] == 1 and base["replies"][0]["reply_id"] == reply.id
    assert (await list_replies_core(session, unanswered_only=True))["count"] == 1
    await send_reply_core(session, reply.id, "Antwort", True)
    assert (await list_replies_core(session, unanswered_only=True))["count"] == 0
    assert (await list_replies_core(session))["count"] == 1  # default unchanged
    # new lead message after our answer -> unanswered again
    session.add(GmailMessage(inbox_id=inbox.id, message_id="g-in2", thread_id="th1",
                             internal_date=_ms(datetime.utcnow() + timedelta(hours=1)),
                             headers_json=_hdr("lead@example.com", "sender@example.com", "Re: Hallo", "<l2@lead.com>"),
                             body_fetched=True, body_plain="Noch eine Frage", label_ids_json="[]"))
    await session.flush()
    assert (await list_replies_core(session, unanswered_only=True))["count"] == 1


@pytest.mark.asyncio
async def test_tools_registered_and_reject_without_approval(engine, session, sent_calls):
    inbox, camp, lead, cl, reply = await _setup(session)
    await session.commit()
    names = {t.name for t in await leads_mcp.list_tools()}
    assert {"get_reply_thread", "send_reply", "list_replies"} <= names

    async def call(name, args):
        res = await leads_mcp.call_tool(name, args)
        if isinstance(res, tuple):
            res = res[0]
        return json.loads(res[0].text)

    out = await call("send_reply", {"reply_id": reply.id, "body": "x", "approved_by_safak": "true"})
    assert out["ok"] is False and sent_calls == []
    out = await call("send_reply", {"reply_id": reply.id, "body": "x", "approved_by_safak": True, "dry_run": True})
    assert out["ok"] and out["dry_run"]
    out = await call("get_reply_thread", {"reply_id": reply.id})
    assert out["message_count"] == 2
