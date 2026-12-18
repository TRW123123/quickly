"""Tests for clean HTML->text parsing, Clean-on-Read, quoted-reply splitting,
email_log HTML cleanup, Gmail HTML fallback, and Mobile Replies API behavior.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app import time as time_provider
from app.mcp_campaigns import get_reply_thread_core
from app.models import (
    GmailAccount,
    GmailMessage,
    GmailThread,
    LeadReply,
    Office365Message,
    Office365Thread,
    ReplyInbox,
)
from app.reply_inbox import html_to_text, reply_text
from app.routers import mobile as mobile_router
from app.unibox import (
    _strip_html_tags,
    clean_email_body,
    clean_snippet,
    looks_like_dirty_email_text,
    split_quoted_reply,
)
from tests.conftest import make_campaign, make_campaign_lead, make_email_log, make_inbox, make_lead

USER = SimpleNamespace(id=1, username="safak")
T0 = datetime(2026, 12, 18, 9, 0, 0)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _hdr(frm: str, to: str, subject: str, mid: str, irt: str = "") -> str:
    h = [
        {"name": "From", "value": frm},
        {"name": "To", "value": to},
        {"name": "Subject", "value": subject},
        {"name": "Message-ID", "value": mid},
    ]
    if irt:
        h.append({"name": "In-Reply-To", "value": irt})
    return json.dumps(h)


OUTLOOK_MSO_HTML = """
<html xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
  <title>AW: Anfrage</title>
  <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
  <style>
    <!--
    /* Font Definitions */
    @font-face {font-family:"Cambria Math"; panose-1:2 4 5 3 5 4 6 3 2 4;}
    p.MsoNormal, li.MsoNormal, div.MsoNormal {margin:0cm; font-size:11.0pt; font-family:"Calibri",sans-serif;}
    -->
  </style>
  <!--[if gte mso 9]><xml>
    <o:shapedefaults v:ext="edit" spidmax="1026"/>
  </xml><![endif]-->
  <script>alert("ignore me")</script>
</head>
<body>
  <div style="display:none">Hidden Preheader</div>
  <![if !supportLists]><span>•</span><![endif]>
  <div class="WordSection1">
    <h2>Rückmeldung &amp; Termin</h2>
    <p class="MsoNormal">   Hallo Herr Tepecik,<o:p></o:p></p>
    <p class="MsoNormal"><o:p>&nbsp;</o:p></p>
    <p class="MsoNormal">   klingt sehr interessant &ndash; passt Dienstag um 10:00 Uhr?<o:p></o:p></p>
    <ul>
      <li>Punkt 1</li>
      <li>Punkt 2</li>
    </ul>
    <p class="MsoNormal">Viele Grüße<br/>Max Mustermann</p>
  </div>
</body>
</html>
"""


# ── 1. HTML -> Text & Outlook MSO cleanup ────────────────────────────────────

def test_strip_html_outlook_mso_and_blocks():
    text = _strip_html_tags(OUTLOOK_MSO_HTML)
    for forbidden in (
        "MsoNormal",
        "@font-face",
        "Cambria Math",
        "margin:0cm",
        "alert(",
        "Hidden Preheader",
        "AW: Anfrage",
        "<p",
        "<style",
        "<!--",
        "<![if",
    ):
        assert forbidden not in text, f"Unexpected leak: {forbidden!r} in {text!r}"

    assert "Rückmeldung & Termin\nHallo Herr Tepecik,\n\nklingt sehr interessant – passt Dienstag um 10:00 Uhr?" in text
    assert "Punkt 1\nPunkt 2" in text
    assert "Viele Grüße\nMax Mustermann" in text
    assert "\n\n\n" not in text
    # No leading HTML indentation
    for line in text.splitlines():
        assert line == line.strip()


def test_reply_inbox_html_to_text_consistent_and_drops_blockquote():
    html = (
        "<style>p.MsoNormal {margin:0cm;}</style>"
        "<p>Ja, gern!</p>"
        "<blockquote><p>Bitte abmelden</p></blockquote>"
    )
    cleaned = html_to_text(html)
    assert cleaned == "Ja, gern!"
    assert "MsoNormal" not in cleaned
    assert "abmelden" not in cleaned


def test_clean_on_read_dirty_plain_with_html_and_without_html():
    dirty_plain = (
        '<!-- /* Font Definitions */ @font-face {font-family:"Calibri";} '
        'p.MsoNormal, li.MsoNormal {margin:0cm; font-size:11.0pt;} --> '
        "Hallo Herr Tepecik, gerne!"
    )
    assert looks_like_dirty_email_text(dirty_plain) is True

    # With body_html: re-parses body_html cleanly
    from_html = clean_email_body(dirty_plain, OUTLOOK_MSO_HTML)
    assert "MsoNormal" not in from_html
    assert "Hallo Herr Tepecik," in from_html
    assert "Viele Grüße\nMax Mustermann" in from_html

    # Without body_html (e.g. legacy snippet column): strips leaked CSS directly
    snippet_only = clean_snippet(
        '/* Style Definitions */ @font-face {font-family:"Calibri";} '
        'p.MsoNormal, li.MsoNormal {margin:0cm; font-size:11.0pt;} Hallo Herr Tepecik, gerne!'
    )
    assert snippet_only == "Hallo Herr Tepecik, gerne!"

    # reply_text also applies Clean-on-Read
    assert "Hallo Herr Tepecik," in reply_text(dirty_plain, OUTLOOK_MSO_HTML)
    assert "MsoNormal" not in reply_text(dirty_plain, OUTLOOK_MSO_HTML)


# ── 2. Quoted-Reply Splitting ────────────────────────────────────────────────

@pytest.mark.parametrize(
    "full_text,expected_main,expected_quote_prefix",
    [
        (
            "Ja, passt sehr gut!\n\nAm 18.12.2026 um 10:15 schrieb Safak Tepecik <s@example.com>:\n> Hallo Max",
            "Ja, passt sehr gut!",
            "Am 18.12.2026 um 10:15 schrieb",
        ),
        (
            "Sounds great, let's talk.\n\nOn Fri, Dec 18, 2026 at 10:15 AM Safak <s@example.com> wrote:\nHi John",
            "Sounds great, let's talk.",
            "On Fri, Dec 18, 2026 at 10:15 AM",
        ),
        (
            "Danke für die Mail.\n\nVon: Safak <s@example.com>\nGesendet: Freitag, 18. Dezember 2026 10:15\nAn: Max",
            "Danke für die Mail.",
            "Von: Safak <s@example.com>",
        ),
        (
            "Thanks!\n\nFrom: Safak <s@example.com>\nSent: Friday, December 18, 2026 10:15 AM\nTo: John",
            "Thanks!",
            "From: Safak <s@example.com>",
        ),
        (
            "Gerne nächste Woche.\n\n-----Original Message-----\nFrom: Safak",
            "Gerne nächste Woche.",
            "-----Original Message-----",
        ),
        (
            "Klingt gut.\n\n> Ursprüngliche Nachricht\n> Zeile 2",
            "Klingt gut.",
            "> Ursprüngliche Nachricht",
        ),
    ],
)
def test_split_quoted_reply_variants(full_text, expected_main, expected_quote_prefix):
    main, quoted = split_quoted_reply(full_text)
    assert main == expected_main
    assert quoted is not None
    assert quoted.startswith(expected_quote_prefix)


def test_split_quoted_reply_without_quote_or_only_quote():
    main, quoted = split_quoted_reply("Nur eine normale Nachricht.\n\nMit zwei Absätzen.")
    assert main == "Nur eine normale Nachricht.\n\nMit zwei Absätzen."
    assert quoted is None

    # Purely quoted text keeps body non-empty instead of returning an empty bubble
    main2, quoted2 = split_quoted_reply("> Nur zitiert\n> Zeile 2")
    assert main2 == "> Nur zitiert\n> Zeile 2"
    assert quoted2 is None


# ── 3, 4, 5. Integration: O365 Clean-on-Read, email_log HTML, Gmail HTML, Mobile API ─

@pytest.mark.asyncio
async def test_mobile_detail_cleans_o365_and_email_log_and_splits_quotes_and_marks_seen(session):
    inbox = await make_inbox(session, email="sales@example.com", provider="office365")
    camp = await make_campaign(session, name="Kälte-Kampagne")
    lead = await make_lead(session, email="max@firma.de", name="Max Mustermann")
    await make_campaign_lead(session, camp.id, lead.id)

    # Outbound email_log with raw HTML (not mirrored in O365)
    log = await make_email_log(session, lead.id, camp.id, inbox_id=inbox.id, sent_at=T0, subject="Kurze Frage")
    log.message_id = "<camp1@example.com>"
    log.thread_id = "conv-o365"
    log.body = "<p>Hallo Herr Mustermann,<br/>haben Sie kurz Zeit?</p><div>Viele Grüße<br>Safak</div>"

    # Legacy O365 row with dirty Outlook CSS in body_plain + full HTML in body_html incl. German quote
    o365_html = (
        OUTLOOK_MSO_HTML.replace(
            "Viele Grüße<br/>Max Mustermann",
            "Viele Grüße<br/>Max Mustermann</p>"
            "<p class='MsoNormal'>Von: Safak &lt;sales@example.com&gt;<br/>"
            "Gesendet: Freitag, 18. Dezember 2026 09:00<br/>"
            "Betreff: Kurze Frage</p><p>Hallo Herr Mustermann,",
        )
    )
    session.add(Office365Thread(inbox_id=inbox.id, conversation_id="conv-o365", subject="Kurze Frage"))
    await session.flush()
    session.add(
        Office365Message(
            inbox_id=inbox.id,
            message_id="o365-m1",
            conversation_id="conv-o365",
            internet_message_id="<reply1@firma.de>",
            received_at=T0 + timedelta(hours=1),
            subject="AW: Kurze Frage",
            from_address="max@firma.de",
            to_addresses='["sales@example.com"]',
            body_plain='p.MsoNormal {margin:0cm; font-family:"Calibri";} @font-face {font-family:"Cambria";} broken',
            body_html=o365_html,
        )
    )
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))
    session.add(lr)
    await session.flush()

    ri = ReplyInbox(
        lead_reply_id=lr.id,
        lead_id=lead.id,
        campaign_id=camp.id,
        inbox_id=inbox.id,
        inbox_email=inbox.email,
        from_email=lead.email,
        from_name=lead.name,
        subject="AW: Kurze Frage",
        snippet='@font-face {font-family:"Calibri";} p.MsoNormal {margin:0cm;} Hallo Herr Tepecik, gerne!',
        received_at=T0 + timedelta(hours=1),
        classification="interested",
        classification_source="quickly",
        is_positive=True,
        status="neu",
        created_at=time_provider.utcnow(),
        updated_at=time_provider.utcnow(),
    )
    session.add(ri)
    await session.flush()

    # List endpoint: cleans legacy snippet, includes campaign_name, classification, is_positive
    lst = await mobile_router.list_replies(filter="unanswered", include_auto=False, limit=50, db=session, user=USER)
    assert lst["count"] == 1
    assert lst["include_auto"] is False
    item = lst["items"][0]
    assert item["campaign_name"] == "Kälte-Kampagne"
    assert item["classification"] == "interested"
    assert item["is_positive"] is True
    assert item["status"] == "neu"
    assert "MsoNormal" not in item["snippet"]
    assert item["snippet"] == "Hallo Herr Tepecik, gerne!"

    # Detail endpoint: cleans email_log HTML, cleans O365 via Clean-on-Read, splits quote, sets neu -> gesehen
    detail = await mobile_router.get_reply(ri.id, db=session, user=USER)
    assert detail["reply"]["status"] == "gesehen"
    assert (await session.get(ReplyInbox, ri.id)).status == "gesehen"

    msgs = detail["messages"]
    assert len(msgs) == 2

    outbound, inbound = msgs
    assert outbound["direction"] == "outbound"
    assert "<p>" not in outbound["body"] and "<br" not in outbound["body"] and "<div>" not in outbound["body"]
    assert "Hallo Herr Mustermann,\nhaben Sie kurz Zeit?\nViele Grüße\nSafak" == outbound["body"]
    assert outbound["quoted_body"] is None

    assert inbound["direction"] == "inbound"
    assert "MsoNormal" not in inbound["body"]
    assert "Hallo Herr Tepecik," in inbound["body"]
    assert "Von: Safak" not in inbound["body"]
    assert inbound["quoted_body"] is not None
    assert inbound["quoted_body"].startswith("Von: Safak <sales@example.com>")


@pytest.mark.asyncio
async def test_gmail_html_only_parses_html_instead_of_100char_snippet(session):
    inbox = await make_inbox(session, email="sales@example.com", provider="gmail")
    session.add(GmailAccount(inbox_id=inbox.id, google_email="sales@example.com", access_token="t", refresh_token="r"))
    camp = await make_campaign(session, name="Gmail-Camp")
    lead = await make_lead(session, email="anna@kunde.de", name="Anna")
    await make_campaign_lead(session, camp.id, lead.id)

    long_tail = "Wir haben 14 Standorte in NRW und suchen eine Lösung ab Januar 2027."
    html_body = (
        f"<html><head><style>body {{margin:0;}}</style></head><body>"
        f"<p>Sehr geehrter Herr Tepecik,</p>"
        f"<p>vielen Dank für Ihre Nachricht. {long_tail}</p>"
        f"<p>Beste Grüße<br>Anna</p>"
        f"</body></html>"
    )
    short_snippet = "Sehr geehrter Herr Tepecik, vielen Dank für Ihre Nachricht. Wir haben 14 Standorte..."

    session.add(GmailThread(inbox_id=inbox.id, thread_id="gth1", snippet=short_snippet, last_internal_date=_ms(T0)))
    await session.flush()
    session.add(
        GmailMessage(
            inbox_id=inbox.id,
            message_id="gm-html-only",
            thread_id="gth1",
            internal_date=_ms(T0),
            headers_json=_hdr("Anna <anna@kunde.de>", "sales@example.com", "Re: Anfrage", "<gm1@kunde.de>"),
            body_fetched=True,
            body_plain="",
            body_html=html_body,
            snippet=short_snippet,
            label_ids_json='["INBOX"]',
        )
    )
    lr = LeadReply(lead_id=lead.id, campaign_id=camp.id, replied_at=T0)
    session.add(lr)
    await session.flush()

    thread = await get_reply_thread_core(session, reply_id=lr.id)
    assert len(thread["messages"]) == 1
    msg = thread["messages"][0]
    assert msg["body_complete"] is True
    assert long_tail in msg["body"]
    assert "margin:0" not in msg["body"]
    assert "<p>" not in msg["body"]
    assert "Beste Grüße\nAnna" in msg["body"]


@pytest.mark.asyncio
async def test_mobile_list_include_auto_toggle(session):
    inbox = await make_inbox(session, email="sales@example.com", provider="gmail")
    camp = await make_campaign(session, name="Auto-Test")
    lead1 = await make_lead(session, email="real@example.com", name="Real")
    lead2 = await make_lead(session, email="ooo@example.com", name="OOO")
    lr1 = LeadReply(lead_id=lead1.id, campaign_id=camp.id, replied_at=T0)
    lr2 = LeadReply(lead_id=lead2.id, campaign_id=camp.id, replied_at=T0 + timedelta(minutes=5))
    session.add_all([lr1, lr2])
    await session.flush()

    now = time_provider.utcnow()
    session.add_all(
        [
            ReplyInbox(
                lead_reply_id=lr1.id, lead_id=lead1.id, campaign_id=camp.id, inbox_id=inbox.id,
                from_email=lead1.email, from_name="Real", subject="Re: Hi", snippet="Gerne!",
                received_at=T0, classification="unklassifiziert_echt", status="neu", is_positive=None,
                created_at=now, updated_at=now,
            ),
            ReplyInbox(
                lead_reply_id=lr2.id, lead_id=lead2.id, campaign_id=camp.id, inbox_id=inbox.id,
                from_email=lead2.email, from_name="OOO", subject="Abwesend", snippet="Bin im Urlaub",
                received_at=T0 + timedelta(minutes=5), classification="out_of_office", status="auto",
                is_positive=False, created_at=now, updated_at=now,
            ),
        ]
    )
    await session.flush()

    without_auto = await mobile_router.list_replies(filter="unanswered", include_auto=False, limit=50, db=session, user=USER)
    assert [i["from_email"] for i in without_auto["items"]] == ["real@example.com"]

    with_auto = await mobile_router.list_replies(filter="unanswered", include_auto=True, limit=50, db=session, user=USER)
    assert {i["from_email"] for i in with_auto["items"]} == {"real@example.com", "ooo@example.com"}


@pytest.mark.asyncio
async def test_batch_unanswered_map_o365_and_gmail_and_query_count(session):
    """batch_unanswered_map matches _is_unanswered across providers without N+1 queries."""
    from sqlalchemy import event

    o365_inbox = await make_inbox(session, email="sales@o365.test", provider="office365")
    gmail_inbox = await make_inbox(session, email="sales@gmail.test", provider="gmail")
    camp = await make_campaign(session, name="BatchCamp")

    # Lead 1 (O365): campaign sent -> lead replied -> NO manual reply => unanswered=True
    l1 = await make_lead(session, email="l1@kunde.de", name="L1")
    log1 = await make_email_log(session, l1.id, camp.id, inbox_id=o365_inbox.id, sent_at=T0)
    log1.message_id = "<c1@o365.test>"
    log1.thread_id = "conv-1"
    session.add(Office365Thread(inbox_id=o365_inbox.id, conversation_id="conv-1", subject="Hi"))
    await session.flush()
    session.add_all([
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m1-out", conversation_id="conv-1",
            internet_message_id="<c1@o365.test>", received_at=T0,
            from_address="sales@o365.test", to_addresses='["l1@kunde.de"]',
        ),
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m1-in", conversation_id="conv-1",
            internet_message_id="<r1@kunde.de>", received_at=T0 + timedelta(hours=1),
            from_address="l1@kunde.de", to_addresses='["sales@o365.test"]',
        ),
    ])
    lr1 = LeadReply(lead_id=l1.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))

    # Lead 2 (O365): campaign sent -> lead replied -> manual reply AFTER => unanswered=False
    l2 = await make_lead(session, email="l2@kunde.de", name="L2")
    log2 = await make_email_log(session, l2.id, camp.id, inbox_id=o365_inbox.id, sent_at=T0)
    log2.message_id = "<c2@o365.test>"
    log2.thread_id = "conv-2"
    session.add(Office365Thread(inbox_id=o365_inbox.id, conversation_id="conv-2", subject="Hi"))
    await session.flush()
    session.add_all([
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m2-in", conversation_id="conv-2",
            internet_message_id="<r2@kunde.de>", received_at=T0 + timedelta(hours=1),
            from_address="l2@kunde.de", to_addresses='["sales@o365.test"]',
        ),
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m2-man", conversation_id="conv-2",
            internet_message_id="<man2@o365.test>", received_at=T0 + timedelta(hours=2),
            from_address="sales@o365.test", to_addresses='["l2@kunde.de"]',
        ),
    ])
    lr2 = LeadReply(lead_id=l2.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))

    # Lead 3 (Gmail): lead replied -> manual reply -> lead replied AGAIN => unanswered=True
    l3 = await make_lead(session, email="l3@kunde.de", name="L3")
    session.add(GmailThread(inbox_id=gmail_inbox.id, thread_id="gth-3", snippet="", last_internal_date=_ms(T0)))
    await session.flush()
    session.add_all([
        GmailMessage(
            inbox_id=gmail_inbox.id, message_id="g3-in1", thread_id="gth-3",
            internal_date=_ms(T0 + timedelta(hours=1)),
            headers_json=_hdr("L3 <l3@kunde.de>", "sales@gmail.test", "Re: Hi", "<g3-1@kunde.de>"),
        ),
        GmailMessage(
            inbox_id=gmail_inbox.id, message_id="g3-man", thread_id="gth-3",
            internal_date=_ms(T0 + timedelta(hours=2)),
            headers_json=_hdr("Sales <sales@gmail.test>", "l3@kunde.de", "Re: Hi", "<g3-2@gmail.test>"),
        ),
        GmailMessage(
            inbox_id=gmail_inbox.id, message_id="g3-in2", thread_id="gth-3",
            internal_date=_ms(T0 + timedelta(hours=3)),
            headers_json=_hdr("L3 <l3@kunde.de>", "sales@gmail.test", "Re: Hi", "<g3-3@kunde.de>"),
        ),
    ])
    lr3 = LeadReply(lead_id=l3.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))

    session.add_all([lr1, lr2, lr3])
    await session.flush()

    now = time_provider.utcnow()
    ri1 = ReplyInbox(
        lead_reply_id=lr1.id, lead_id=l1.id, campaign_id=camp.id, inbox_id=o365_inbox.id,
        from_email=l1.email, from_name="L1", subject="Re: Hi", snippet="S1",
        received_at=T0 + timedelta(hours=1), status="neu", created_at=now, updated_at=now,
    )
    ri2 = ReplyInbox(
        lead_reply_id=lr2.id, lead_id=l2.id, campaign_id=camp.id, inbox_id=o365_inbox.id,
        from_email=l2.email, from_name="L2", subject="Re: Hi", snippet="S2",
        received_at=T0 + timedelta(hours=1), status="neu", created_at=now, updated_at=now,
    )
    ri3 = ReplyInbox(
        lead_reply_id=lr3.id, lead_id=l3.id, campaign_id=camp.id, inbox_id=gmail_inbox.id,
        from_email=l3.email, from_name="L3", subject="Re: Hi", snippet="S3",
        received_at=T0 + timedelta(hours=1), status="neu", created_at=now, updated_at=now,
    )
    session.add_all([ri1, ri2, ri3])
    await session.flush()

    query_count = 0
    sync_engine = session.bind.sync_engine if hasattr(session.bind, "sync_engine") else session.bind

    def _count_queries(*_args, **_kwargs):
        nonlocal query_count
        query_count += 1

    event.listen(sync_engine, "before_cursor_execute", _count_queries)
    try:
        res = await mobile_router.batch_unanswered_map(session, [ri1, ri2, ri3])
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count_queries)

    assert res == {ri1.id: True, ri2.id: False, ri3.id: True}
    # Fixed batch query count (Lead, LeadReply, Inbox, EmailLog, O365, Gmail) — never N+1
    assert query_count <= 7


def test_clean_email_body_prefers_html_over_collapsed_single_line_o365_plain():
    """O365 single-line body_plain (>120 chars, no newlines) must fall back to body_html so quote-splitting works."""
    collapsed_plain = (
        "Hi, danke, aktuell kein Bedarf. "
        "Viele Grüße Christian Muster — Familienvideos Machen GmbH | Musterstr. 1 | 12345 Berlin "
        "Am 18.12.2026 um 12:43 schrieb Safak <sales@ki-automatisieren.com>: "
        "Hallo Christian, wir helfen YouTube-Creatorn beim Schnitt..."
    )
    assert "\n" not in collapsed_plain
    assert len(collapsed_plain) > 120

    structured_html = (
        "<html><body>"
        "<div>Hi, danke, aktuell kein Bedarf.</div>"
        "<div>Viele Grüße<br>Christian</div>"
        "<div>Am 18.12.2026 um 12:43 schrieb Safak &lt;sales@ki-automatisieren.com&gt;:</div>"
        "<blockquote><div>Hallo Christian, wir helfen YouTube-Creatorn beim Schnitt...</div></blockquote>"
        "</body></html>"
    )
    cleaned = clean_email_body(collapsed_plain, structured_html)
    assert "\n" in cleaned

    main, quoted = split_quoted_reply(cleaned)
    assert main == "Hi, danke, aktuell kein Bedarf.\nViele Grüße\nChristian"
    assert quoted is not None
    assert quoted.startswith("Am 18.12.2026 um 12:43 schrieb")


@pytest.mark.asyncio
async def test_mobile_list_fallback_preview_for_alias_and_hides_o365_ndr_bounce(session):
    """Empty snippet gets filled from thread alias reply; Exchange NDR bounce is hidden unless include_auto=True."""
    o365_inbox = await make_inbox(session, email="sales@ki-automatisieren.com", provider="office365")
    camp = await make_campaign(session, name="YouTube-Creator")

    # Case 1: Reply from alias (abaalhorn@netfonds.de) in same O365 conversation, ReplyInbox.snippet == ""
    lead_alias = await make_lead(session, email="info@ftd.de", name="FTD")
    log_alias = await make_email_log(session, lead_alias.id, camp.id, inbox_id=o365_inbox.id, sent_at=T0)
    log_alias.thread_id = "conv-alias"
    session.add(Office365Thread(inbox_id=o365_inbox.id, conversation_id="conv-alias", subject="Frage"))
    await session.flush()
    session.add(
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m-alias-in", conversation_id="conv-alias",
            received_at=T0 + timedelta(hours=1),
            subject="AW: Frage",
            from_address="abaalhorn@netfonds.de",
            to_addresses='["sales@ki-automatisieren.com"]',
            body_plain="Nein, aktuell kein Interesse.\n\nAm 18.12.2026 um 09:00 schrieb Safak:\nHallo",
            body_html="",
        )
    )
    lr_alias = LeadReply(lead_id=lead_alias.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))

    # Case 2: O365 NDR bounce from microsoftexchange@... with empty ReplyInbox.snippet
    lead_ndr = await make_lead(session, email="cecilie@wondershare.com", name="Cecilie")
    log_ndr = await make_email_log(session, lead_ndr.id, camp.id, inbox_id=o365_inbox.id, sent_at=T0)
    log_ndr.thread_id = "conv-ndr"
    session.add(Office365Thread(inbox_id=o365_inbox.id, conversation_id="conv-ndr", subject="Undeliverable: Frage"))
    await session.flush()
    session.add(
        Office365Message(
            inbox_id=o365_inbox.id, message_id="m-ndr-in", conversation_id="conv-ndr",
            received_at=T0 + timedelta(hours=1),
            subject="Undeliverable: Frage",
            from_address="microsoftexchange329e71ec88ae4615bbc36ab6ce41109e@ki-automatisieren.com",
            to_addresses='["sales@ki-automatisieren.com"]',
            body_plain="Delivery has failed to these recipients or groups: cecilie@wondershare.com",
            body_html="",
        )
    )
    lr_ndr = LeadReply(lead_id=lead_ndr.id, campaign_id=camp.id, replied_at=T0 + timedelta(hours=1))

    session.add_all([lr_alias, lr_ndr])
    await session.flush()

    now = time_provider.utcnow()
    ri_alias = ReplyInbox(
        lead_reply_id=lr_alias.id, lead_id=lead_alias.id, campaign_id=camp.id,
        from_email=lead_alias.email, from_name="FTD", subject="", snippet="",
        received_at=T0 + timedelta(hours=1), classification="unklassifiziert_echt",
        status="neu", created_at=now, updated_at=now,
    )
    ri_ndr = ReplyInbox(
        lead_reply_id=lr_ndr.id, lead_id=lead_ndr.id, campaign_id=camp.id,
        from_email=lead_ndr.email, from_name="Cecilie", subject="", snippet="",
        received_at=T0 + timedelta(hours=1), classification="unklassifiziert_echt",
        status="neu", created_at=now, updated_at=now,
    )
    session.add_all([ri_alias, ri_ndr])
    await session.flush()

    # Default (include_auto=False): alias gets fallback preview+subject; NDR bounce is hidden
    res_no_auto = await mobile_router.list_replies(
        filter="unanswered", include_auto=False, limit=50, db=session, user=USER
    )
    assert [i["from_email"] for i in res_no_auto["items"]] == ["info@ftd.de"]
    assert res_no_auto["items"][0]["snippet"] == "Nein, aktuell kein Interesse."
    assert res_no_auto["items"][0]["subject"] == "AW: Frage"

    # With include_auto=True: NDR bounce is included and classified as bounce
    res_with_auto = await mobile_router.list_replies(
        filter="unanswered", include_auto=True, limit=50, db=session, user=USER
    )
    by_email = {i["from_email"]: i for i in res_with_auto["items"]}
    assert set(by_email.keys()) == {"info@ftd.de", "cecilie@wondershare.com"}
    assert by_email["cecilie@wondershare.com"]["classification"] == "bounce"
    assert "Undeliverable" in by_email["cecilie@wondershare.com"]["subject"]
