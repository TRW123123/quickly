"""A reply "please stop" must block the address in EVERY campaign (F2514/F3198)."""
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.blocklist import is_blocked
from app.models import BlocklistEntry, EmailLog, Lead, QueueSlot, ReplyInbox
from app.optout import REASON, REASON_HEURISTIC, global_opt_out
from app.reply_inbox import classify_heuristic, reply_text, sync_reply_inbox
from app.send_compliance import is_blocklisted
from tests.conftest import make_campaign, make_campaign_lead, make_lead
from tests.test_reply_inbox import NOW, _setup


async def _second_campaign(session, lead):
    other = await make_campaign(session)
    cl2 = await make_campaign_lead(session, other.id, lead.id)
    return other, cl2


@pytest.mark.asyncio
async def test_keyword_opt_out_blocks_other_campaigns(session):
    _, _, lead, _, _ = await _setup(session, body="Bitte keine weiteren Mails.")
    await _second_campaign(session, lead)
    assert not await is_blocklisted(session, lead.email)
    await sync_reply_inbox(session, now=NOW)
    # is_blocklisted is exactly what the send job asks before every mail
    assert await is_blocklisted(session, lead.email)
    assert (await session.get(Lead, lead.id)).status == "unsubscribed"
    await sync_reply_inbox(session, now=NOW)
    assert (await session.execute(select(func.count(BlocklistEntry.id)))).scalar() == 1


@pytest.mark.asyncio
async def test_ordinary_replies_do_not_block(session):
    _, _, lead, _, _ = await _setup(session, body="Danke, aber kein Interesse.")
    await sync_reply_inbox(session, now=NOW)
    assert not await is_blocked(session, lead.email)
    assert (await session.get(Lead, lead.id)).status == "active"


@pytest.mark.asyncio
async def test_opt_out_is_exact_address_and_case_insensitive(session):
    a = await make_lead(session, email="Chef@Firma.de")
    b = await make_lead(session, email="info@firma.de")
    assert await global_opt_out(session, " chef@firma.de ")
    assert (await session.get(Lead, a.id)).status == "unsubscribed"
    assert (await session.get(Lead, b.id)).status == "active"
    assert not await is_blocked(session, "info@firma.de")
    assert not await global_opt_out(session, "")
    assert not await global_opt_out(session, "chef@firma.de")


@pytest.mark.asyncio
async def test_later_ai_interested_lifts_keyword_block(session):
    _, _, lead, cl, _ = await _setup(session, body="Kann ich mich hier abmelden und stattdessen anrufen?")
    await sync_reply_inbox(session, now=NOW)
    entry = (await session.execute(select(BlocklistEntry))).scalar_one()
    assert entry.reason == REASON_HEURISTIC
    cl.interest_status = "interested"
    await session.flush()
    await sync_reply_inbox(session, now=NOW)
    assert not await is_blocked(session, lead.email)
    assert (await session.execute(select(ReplyInbox))).scalar_one().is_positive is True


@pytest.mark.asyncio
async def test_link_opt_out_is_never_lifted(session):
    _, _, lead, cl, _ = await _setup(session, body="Bitte abmelden")
    session.add(BlocklistEntry(value=lead.email, kind="email", reason="unsubscribed"))
    await session.flush()
    await sync_reply_inbox(session, now=NOW)
    cl.interest_status = "interested"
    await session.flush()
    await sync_reply_inbox(session, now=NOW)
    assert await is_blocked(session, lead.email)


@pytest.mark.asyncio
async def test_ai_result_blocks_globally(session, monkeypatch):
    import app.ai_classifier as ai
    import app.routers.schedule as schedule
    import app.unibox as unibox
    import app.webhooks as webhooks

    campaign = await make_campaign(session)
    lead = await make_lead(session, email="ki@firma.de")
    cl = await make_campaign_lead(session, campaign.id, lead.id)
    await _second_campaign(session, lead)

    async def _ja(*a, **k):
        return True

    async def _unsub(*a, **k):
        return "unsubscribed"

    async def _nichts(*a, **k):
        return None

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(ai, "is_ai_enabled", _ja)
    monkeypatch.setattr(ai, "classify_reply", _unsub)
    monkeypatch.setattr(webhooks, "fire_webhook_event", _nichts)
    monkeypatch.setattr(schedule, "recalculate_all_campaigns", _nichts)
    monkeypatch.setattr(unibox, "AsyncSessionLocal", lambda: _Ctx())
    # reply came from an alias: the address we write to must be blocked
    await unibox._classify_and_notify_bg(
        lead_id=lead.id, lead_email="alias@firma.de", lead_name="", campaign_ids=[campaign.id], reply_text="Stopp"
    )
    assert cl.enrollment_status == "unsubscribed"
    entry = (await session.execute(select(BlocklistEntry))).scalar_one()
    assert entry.value == "ki@firma.de" and entry.reason == REASON
    assert (await session.execute(select(func.count(EmailLog.id)))).scalar() == 0
    assert (await session.execute(select(func.count(QueueSlot.id)))).scalar() == 0


# Shapes taken from real replies (names replaced).
@pytest.mark.parametrize(
    "body,expected",
    [
        ("Hallo, wir haben keinen Bedarf.\nBitte sehen Sie in Zukunft von einer E- Mail Anfrage bei uns ab.", "unsubscribed"),
        ("Wir bitten Sie, von weiteren Anfragen abzusehen.", "unsubscribed"),
        ("Bitte löschen Sie unsere Daten.", "unsubscribed"),
        ("Hallo, sende uns deine Unterlagen bitte an jobs@firma.de. LG --------------- Ursprüngliche Nachricht --------------- "
         "Absender: S Gesendet: 17.11. An: x@firma.de Hallo ... Wenn Sie keine Mails mehr möchten: abmelden", "unklassifiziert_echt"),
        ("Leider haben wir derzeit keinen Bedarf. Kundenservice-Team      This email was sent to  s@x.de      unsubscribe from this list", "not_interested"),
        ("Hallo, hast du Anschauungsmaterial? Wie sind deine Preise? Gruß K   Von:  S T <s@x.de>  Datum:  Donnerstag, 10. Dezember 2026 um 09:20  "
         "An:  k@firma.de <k@firma.de>  Betreff:  Bewerbung  Wenn kein Bedarf ist, reicht ein kurzes Nein.", "unklassifiziert_echt"),
        ("Gern! Von meiner Seite passt Dienstag. Sehen Sie sich vorher unsere Seite an.", "unklassifiziert_echt"),
        ("Sehen Sie sich unsere Anfrage an, ich hole Sie am Bahnhof ab.", "unklassifiziert_echt"),
    ],
)
def test_real_shapes(body, expected):
    assert classify_heuristic("Re: Bewerbung", reply_text(body, ""), "k@firma.de") == expected
