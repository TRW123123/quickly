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
