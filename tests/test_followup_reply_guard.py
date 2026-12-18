"""Unit tests for the pre-send thread-reply guard against unrecorded alias replies.

Covers the production incident where a lead replied inside the same Outlook /
Gmail / SMTP thread from an alias or colleague address different from
``lead.email``.  Because sync had not created a ``LeadReply`` row, the
follow-up step would otherwise have been sent anyway.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

import app.jobs as jobs_mod
from app.models import (
    EmailLog,
    GmailAccount,
    GmailMessage,
    GmailThread,
    LeadReply,
    Office365Account,
    Office365Message,
    Office365Thread,
    QueueSlot,
    SmtpAccount,
    SmtpMessage,
    SmtpThread,
)
from app.sender import SendResult
from tests.conftest import (
    make_campaign,
    make_campaign_inbox,
    make_campaign_lead,
    make_inbox,
    make_lead,
    make_queue_slot,
    make_sequence,
)


class _SessionCtx:
    """Mimics ``AsyncSessionLocal()`` on top of the test session."""

    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        await self.session.rollback()
        return None


async def _setup_followup_scenario(
    session,
    *,
    provider: str = "office365",
    inbox_email: str = "vertrieb@unsere-firma.de",
    lead_email: str = "tobias@kunde-gmbh.de",
    thread_id: str = "AAQk-conv-tobias-001",
    step0_msg_id: str = "<step0-tobias@unsere-firma.de>",
    step0_sent_at: datetime | None = None,
):
    sent_at = step0_sent_at or (datetime.utcnow() - timedelta(days=3))
    inbox = await make_inbox(
        session,
        email=inbox_email,
        provider=provider,
        max_emails_per_day=10,
        wait_minutes_between=5,
    )
    if provider == "office365":
        session.add(
            Office365Account(
                inbox_id=inbox.id,
                microsoft_email=inbox_email,
                access_token="tok-o365",
                refresh_token="ref-o365",
            )
        )
    elif provider == "gmail":
        session.add(
            GmailAccount(
                inbox_id=inbox.id,
                google_email=inbox_email,
                access_token="tok-gmail",
                refresh_token="ref-gmail",
            )
        )
    elif provider == "smtp":
        session.add(
            SmtpAccount(
                inbox_id=inbox.id,
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_username="u",
                smtp_password="p",
                smtp_use_tls=True,
            )
        )

    campaign = await make_campaign(
        session,
        sending_days=[0, 1, 2, 3, 4, 5, 6],
        sending_hours_start="00:00",
        sending_hours_end="23:59",
        stop_on_reply=True,
    )
    await make_sequence(session, campaign.id, position=0, subject="Kurze Frage")
    await make_sequence(session, campaign.id, position=1, subject="", body="Hallo nochmal!")
    lead = await make_lead(session, email=lead_email)
    cl = await make_campaign_lead(session, campaign.id, lead.id)
    cl.enrollment_status = "contacted"
    await make_campaign_inbox(session, campaign.id, inbox.id)

    session.add(
        EmailLog(
            lead_id=lead.id,
            campaign_id=campaign.id,
            inbox_id=inbox.id,
            sequence_index=0,
            subject="Kurze Frage",
            message_id=step0_msg_id,
            thread_id=thread_id,
            sent_at=sent_at,
        )
    )
    slot = await make_queue_slot(
        session,
        cl.id,
        inbox.id,
        sequence_index=1,
        scheduled_date=datetime.utcnow() - timedelta(minutes=5),
    )
    await session.commit()
    return {
        "inbox_id": inbox.id,
        "inbox_email": inbox_email,
        "campaign_id": campaign.id,
        "lead_id": lead.id,
        "lead_email": lead_email,
        "cl_id": cl.id,
        "slot_id": slot.id,
        "thread_id": thread_id,
        "step0_msg_id": step0_msg_id,
        "step0_sent_at": sent_at,
    }


def _patch_send(monkeypatch, session, sent: list, *, thread_id: str):
    def fake_send(**kwargs):
        sent.append(kwargs)
        return SendResult(
            message_id=f"<sent-{len(sent)}@unsere-firma.de>",
            thread_id=thread_id,
        )

    async def quiet_webhook(db, event, data):
        return None

    monkeypatch.setattr(jobs_mod, "send_email", fake_send)
    monkeypatch.setattr(jobs_mod, "fire_webhook_event", quiet_webhook)
    monkeypatch.setattr(jobs_mod, "AsyncSessionLocal", lambda: _SessionCtx(session))
    monkeypatch.setattr(jobs_mod, "_rate_limited", lambda delta, required: False)


@pytest.mark.asyncio
async def test_o365_alias_reply_in_same_conversation_stops_followup(session, monkeypatch):
    """O365 reply from an alias address in the same conversation_id without LeadReply stops step 1."""
    ctx = await _setup_followup_scenario(
        session,
        provider="office365",
        thread_id="AAQk-conv-tobias-o365",
    )
    reply_time = ctx["step0_sent_at"] + timedelta(hours=4)

    session.add(
        Office365Thread(
            inbox_id=ctx["inbox_id"],
            conversation_id=ctx["thread_id"],
            subject="Kurze Frage",
            last_received_at=reply_time,
        )
    )
    # Our own outbound step 0
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-sent-0",
            conversation_id=ctx["thread_id"],
            internet_message_id=ctx["step0_msg_id"],
            received_at=ctx["step0_sent_at"],
            subject="Kurze Frage",
            from_address=ctx["inbox_email"],
        )
    )
    # Alias reply from Tobias (different email than lead.email, NO LeadReply row!)
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-reply-alias-1",
            conversation_id=ctx["thread_id"],
            internet_message_id="<reply-alias@kunde-gmbh.de>",
            received_at=reply_time,
            subject="Re: Kurze Frage",
            from_address="Tobias Alias <t.mueller-alias@kunde-gmbh.de>",
            body_plain="Danke, schick mir gerne Infos!",
        )
    )
    await session.commit()

    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])

    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert sent == [], "Follow-up must be stopped when an O365 alias reply exists in the thread"
    remaining_slots = (await session.execute(select(QueueSlot))).scalars().all()
    assert remaining_slots == [], "Follow-up slot should be dropped"

    # LeadReply must be backfilled so future checks stop immediately
    replies = (
        await session.execute(
            select(LeadReply).where(
                LeadReply.lead_id == ctx["lead_id"],
                LeadReply.campaign_id == ctx["campaign_id"],
            )
        )
    ).scalars().all()
    assert len(replies) == 1


@pytest.mark.asyncio
async def test_gmail_alias_reply_in_same_thread_stops_followup(session, monkeypatch):
    """Gmail reply from an alias/colleague in the same thread_id without LeadReply stops step 1."""
    ctx = await _setup_followup_scenario(
        session,
        provider="gmail",
        thread_id="gmail-thread-998877",
    )
    reply_time = ctx["step0_sent_at"] + timedelta(hours=6)
    reply_ms = int(reply_time.replace(tzinfo=timezone.utc).timestamp() * 1000)

    session.add(
        GmailThread(
            inbox_id=ctx["inbox_id"],
            thread_id=ctx["thread_id"],
            last_internal_date=reply_ms,
        )
    )
    session.add(
        GmailMessage(
            inbox_id=ctx["inbox_id"],
            message_id="gm-alias-reply-1",
            thread_id=ctx["thread_id"],
            internal_date=reply_ms,
            headers_json=json.dumps(
                [
                    {"name": "From", "value": "Kollegin <assistenz@kunde-gmbh.de>"},
                    {"name": "Subject", "value": "Re: Kurze Frage"},
                    {"name": "In-Reply-To", "value": ctx["step0_msg_id"]},
                ]
            ),
            label_ids_json=json.dumps(["INBOX", "UNREAD"]),
        )
    )
    await session.commit()

    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])

    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert sent == [], "Follow-up must be stopped when a Gmail alias reply exists in the thread"
    remaining_slots = (await session.execute(select(QueueSlot))).scalars().all()
    assert remaining_slots == []

    replies = (
        await session.execute(
            select(LeadReply).where(
                LeadReply.lead_id == ctx["lead_id"],
                LeadReply.campaign_id == ctx["campaign_id"],
            )
        )
    ).scalars().all()
    assert len(replies) == 1


@pytest.mark.asyncio
async def test_own_outbound_mail_in_thread_does_not_block(session, monkeypatch):
    """Our own outbound messages in the same thread must NOT block the follow-up."""
    ctx = await _setup_followup_scenario(
        session,
        provider="office365",
        thread_id="AAQk-conv-own-only",
    )
    sent_ts = ctx["step0_sent_at"] + timedelta(minutes=2)

    session.add(
        Office365Thread(
            inbox_id=ctx["inbox_id"],
            conversation_id=ctx["thread_id"],
            subject="Kurze Frage",
            last_received_at=sent_ts,
        )
    )
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-sent-synced",
            conversation_id=ctx["thread_id"],
            internet_message_id=ctx["step0_msg_id"],
            received_at=sent_ts,
            subject="Kurze Frage",
            from_address=f"Vertrieb <{ctx['inbox_email']}>",
        )
    )
    await session.commit()

    # Direct helper check
    found = await jobs_mod._find_unrecorded_thread_reply(
        session,
        ctx["campaign_id"],
        ctx["lead_id"],
        ctx["lead_email"],
        {ctx["inbox_email"]},
    )
    assert found is None

    # Full send_slot_job check: follow-up sends normally
    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])
    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert len(sent) == 1
    replies = (await session.execute(select(LeadReply))).scalars().all()
    assert replies == []


@pytest.mark.asyncio
async def test_ndr_bounce_not_treated_as_human_reply(session, monkeypatch):
    """Technical bounces / NDRs (Undeliverable:, mailer-daemon, postmaster, microsoftexchange) do not trigger reply-stop."""
    ctx = await _setup_followup_scenario(
        session,
        provider="office365",
        thread_id="AAQk-conv-ndr-only",
    )
    bounce_time = ctx["step0_sent_at"] + timedelta(minutes=10)

    session.add(
        Office365Thread(
            inbox_id=ctx["inbox_id"],
            conversation_id=ctx["thread_id"],
            subject="Undeliverable: Kurze Frage",
            last_received_at=bounce_time,
        )
    )
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-ndr-1",
            conversation_id=ctx["thread_id"],
            received_at=bounce_time,
            subject="Undeliverable: Kurze Frage",
            from_address="MicrosoftExchange329e71ec@kunde-gmbh.onmicrosoft.com",
        )
    )
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-ndr-2",
            conversation_id=ctx["thread_id"],
            received_at=bounce_time + timedelta(minutes=1),
            subject="Mail Delivery Subsystem",
            from_address="mailer-daemon@googlemail.com",
        )
    )
    session.add(
        Office365Message(
            inbox_id=ctx["inbox_id"],
            message_id="o365-ndr-3",
            conversation_id=ctx["thread_id"],
            received_at=bounce_time + timedelta(minutes=2),
            subject="Unzustellbar: Kurze Frage",
            from_address="postmaster@outlook.com",
        )
    )
    await session.commit()

    found = await jobs_mod._find_unrecorded_thread_reply(
        session,
        ctx["campaign_id"],
        ctx["lead_id"],
        ctx["lead_email"],
        {ctx["inbox_email"]},
    )
    assert found is None

    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])
    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert len(sent) == 1
    replies = (await session.execute(select(LeadReply))).scalars().all()
    assert replies == []


@pytest.mark.asyncio
async def test_no_reply_in_thread_allows_followup(session, monkeypatch):
    """Without any reply in the thread, the follow-up sends normally."""
    ctx = await _setup_followup_scenario(
        session,
        provider="smtp",
        thread_id="<step0-tobias@unsere-firma.de>",
        step0_msg_id="<step0-tobias@unsere-firma.de>",
    )

    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])

    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert len(sent) == 1
    replies = (await session.execute(select(LeadReply))).scalars().all()
    assert replies == []


@pytest.mark.asyncio
async def test_smtp_alias_reply_via_in_reply_to_stops_followup(session, monkeypatch):
    """SMTP/IMAP alias reply referencing our step 0 Message-ID stops follow-up."""
    ctx = await _setup_followup_scenario(
        session,
        provider="smtp",
        thread_id="<step0-smtp@unsere-firma.de>",
        step0_msg_id="<step0-smtp@unsere-firma.de>",
    )
    reply_time = ctx["step0_sent_at"] + timedelta(hours=3)

    session.add(
        SmtpThread(
            inbox_id=ctx["inbox_id"],
            thread_key=ctx["thread_id"],
            subject="Kurze Frage",
            last_received_at=reply_time,
        )
    )
    session.add(
        SmtpMessage(
            inbox_id=ctx["inbox_id"],
            message_id="1:42",
            thread_key=ctx["thread_id"],
            rfc_message_id="<alias-reply-42@kunde-gmbh.de>",
            in_reply_to=ctx["step0_msg_id"],
            received_at=reply_time,
            subject="Re: Kurze Frage",
            from_address="info@kunde-gmbh.de",
            direction="received",
        )
    )
    await session.commit()

    sent: list = []
    _patch_send(monkeypatch, session, sent, thread_id=ctx["thread_id"])

    await jobs_mod.send_slot_job(ctx["slot_id"])

    assert sent == []
    replies = (
        await session.execute(
            select(LeadReply).where(
                LeadReply.lead_id == ctx["lead_id"],
                LeadReply.campaign_id == ctx["campaign_id"],
            )
        )
    ).scalars().all()
    assert len(replies) == 1
