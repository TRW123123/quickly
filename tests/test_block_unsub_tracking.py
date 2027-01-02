"""Hard block (2027-01-02): no unsubscribe link, no tracking, no Quickly URL in mail.

The Quickly domain (``*.sslip.io``) is on a blocklist, so outgoing mail must
never contain it — regardless of old DB flags, campaign settings or env vars.
"""
from __future__ import annotations

import email
import email.policy

import pytest

import app.jobs as jobs_mod
from app import outbound_guard as og
from app import sender as sender_mod
from app.models import Campaign, EmailLog
from app.schemas import CampaignCreate, CampaignResponse, CampaignUpdate
from tests.test_send_compliance import _setup, sent  # noqa: F401

BASE = "https://quickly.136.92.29.163.sslip.io"
USER_LINK = "https://www.example-portfolio.de/projekte?ref=cold#top"
TOKEN = "Ab3dEfGh1jKlMnOpQrStUv"
UNSUB_TOKEN = "Zy9xWvUtSrQpOnMlKjIhGfEdCbA1234567890abcdef"


def _assert_clean(text: str):
    low = text.lower()
    assert "sslip.io" not in low
    assert "quickly.136" not in low
    assert "unsubscribe" not in low
    assert "abmelden" not in low
    assert "/o/" not in low and "/u/" not in low
    assert f"{BASE}/c/" not in text


@pytest.fixture(autouse=True)
def _base_env(monkeypatch):
    # Everything an operator could set to "switch it on" again.
    for name, value in {
        "BASE_URL": BASE,
        "TRACKING_BASE_URL": BASE,
        "QUICKLY_TRACK_OPENS": "1",
        "QUICKLY_TRACK_CLICKS": "true",
        "QUICKLY_UNSUBSCRIBE": "1",
        "QUICKLY_ADD_UNSUBSCRIBE_HEADER": "true",
        "QUICKLY_PLAINTEXT_ONLY": "0",
    }.items():
        monkeypatch.setenv(name, value)


# ── Sanitizer (send-time filter) ────────────────────────────────────────────

OLD_HTML = (
    "<html><body><p>Hallo Anna,</p>"
    f'<p>Mein Portfolio: <a href="{USER_LINK}">hier</a> und {USER_LINK}</p>'
    f'<p>Klick: <a href="{BASE}/c/{TOKEN}">Angebot</a></p>'
    f'<div class="quickly-footer"><div>Test GmbH<br>Teststr. 1</div>'
    f'<div>Keine weiteren E-Mails erhalten: <a href="{BASE}/u/{UNSUB_TOKEN}">Abmelden</a></div></div>'
    f'<img src="{BASE}/o/{TOKEN}" width="1" height="1" alt="" />'
    "</body></html>"
)

OLD_PLAIN = (
    "Hallo Anna,\n\n"
    f"Mein Portfolio: {USER_LINK}\n"
    f"Angebot: {BASE}/c/{TOKEN}\n\n"
    "--\nTest GmbH\nTeststr. 1\n\n"
    f"Keine weiteren E-Mails erhalten: {BASE}/u/{UNSUB_TOKEN}"
)


def test_sanitizer_cleans_stored_html_and_keeps_user_links():
    out = og.sanitize_outbound_body(OLD_HTML, True)
    _assert_clean(out)
    assert f'<a href="{USER_LINK}">hier</a>' in out
    assert f"und {USER_LINK}</p>" in out
    assert "Teststr. 1" in out and "Hallo Anna" in out


def test_sanitizer_cleans_stored_plaintext_and_keeps_user_links():
    out = og.sanitize_outbound_body(OLD_PLAIN, False)
    _assert_clean(out)
    assert USER_LINK in out
    assert "Teststr. 1" in out
    assert "Keine weiteren E-Mails" not in out


def test_click_redirect_is_resolved_back_to_original_url():
    resolver = {TOKEN: "https://kunde.example/preise"}.get
    html = og.sanitize_outbound_body(OLD_HTML, True, click_resolver=resolver)
    assert 'href="https://kunde.example/preise"' in html
    plain = og.sanitize_outbound_body(OLD_PLAIN, False, click_resolver=resolver)
    assert "Angebot: https://kunde.example/preise" in plain
    _assert_clean(html)
    _assert_clean(plain)


def test_sanitizer_is_idempotent_and_leaves_clean_text_untouched():
    clean = f'<p>Hi <a href="{USER_LINK}">Portfolio</a></p>'
    assert og.sanitize_outbound_body(clean, True) == clean
    once = og.sanitize_outbound_body(OLD_HTML, True)
    assert og.sanitize_outbound_body(once, True) == once
    assert og.sanitize_outbound_body("Hallo, keine Links.", False) == "Hallo, keine Links."


def test_custom_tracking_domain_pixel_and_unsub_are_removed():
    html = (
        '<p>x <a href="https://mail.kunde.de/u/' + UNSUB_TOKEN + '">Abmelden</a></p>'
        f'<img src="https://mail.kunde.de/o/{TOKEN}" width="1" height="1">'
    )
    out = og.sanitize_outbound_body(html, True)
    assert "mail.kunde.de" not in out and "Abmelden" not in out


def test_unsubscribe_placeholders_render_empty():
    from app.sender import render_body

    for key in ("unsubscribe", "unsubscribe_url", "unsubscribe_link", "UNSUBSCRIBE_LINK", "abmelden", "abmeldelink"):
        out = render_body("Hallo {{name}} {{" + key + "}}|", {"name": "Anna", key: "https://x/u/1"})
        assert out == "Hallo Anna |", key
    # ordinary placeholders still work
    assert render_body("{{name}}", {"name": "Anna"}) == "Anna"


def test_inject_tracking_is_a_noop():
    from app.tracking import inject_tracking_html

    html = f'<p><a href="{USER_LINK}">x</a></p>'
    out, pairs = inject_tracking_html(html, 1, BASE, track_opens=True, track_clicks=True, open_token="t")
    assert out == html and pairs == []


# ── Headers / MIME ──────────────────────────────────────────────────────────

def test_build_message_never_has_list_unsubscribe_headers():
    msg = sender_mod._build_email_message(
        to_email="a@b.de", subject="Hi", body=OLD_HTML, from_email="x@y.de",
        is_html=True, message_id="<m1@y.de>", reply_to_msg_id="<prev@y.de>",
        references="<root@y.de> <prev@y.de>",
        list_unsubscribe_url=f"{BASE}/u/{UNSUB_TOKEN}", list_unsubscribe_one_click=True,
    )
    assert msg["List-Unsubscribe"] is None
    assert msg["List-Unsubscribe-Post"] is None
    raw = msg.as_bytes().decode("utf-8", "replace")
    parsed = email.message_from_string(raw, policy=email.policy.default)
    for part in parsed.walk():
        if part.get_content_type() in ("text/plain", "text/html"):
            _assert_clean(part.get_content())
    assert not any(k.lower().startswith("list-unsubscribe") for k in parsed.keys())
    assert "sslip.io" not in raw.lower()
    # reply / bounce threading headers stay intact
    assert parsed["Message-ID"] == "<m1@y.de>"
    assert parsed["In-Reply-To"] == "<prev@y.de>"
    assert parsed["References"] == "<root@y.de> <prev@y.de>"
    # user link survived the quoted-printable round trip
    html_part = parsed.get_body(preferencelist=("html",)).get_content()
    assert USER_LINK in html_part


def test_send_email_passes_clean_body_and_no_unsub_url_to_provider(monkeypatch):
    seen = {}

    def fake_smtp(**kw):
        seen.update(kw)
        return "ok"

    monkeypatch.setattr(sender_mod, "_send_via_smtp", fake_smtp)
    monkeypatch.setattr(sender_mod.settings, "test_mode", False, raising=False)
    sender_mod.send_email(
        to_email="a@b.de", subject="Hi", body=OLD_HTML, from_email="x@y.de", is_html=True,
        provider="smtp", smtp_account=object(),
        list_unsubscribe_url=f"{BASE}/u/{UNSUB_TOKEN}", list_unsubscribe_one_click=True,
    )
    assert seen["list_unsubscribe_url"] is None
    assert not seen["list_unsubscribe_one_click"]
    _assert_clean(seen["body"])
    assert USER_LINK in seen["body"]


# ── API schemas: old clients keep working, flags are forced off ─────────────

def test_schemas_force_blocked_flags_off():
    c = CampaignCreate(
        name="x", inbox_ids=[], track_opens=True, track_clicks=True,
        add_unsubscribe_header=True, add_one_click_unsubscribe=True,
    )
    assert (c.track_opens, c.track_clicks, c.add_unsubscribe_header, c.add_one_click_unsubscribe) == (
        False, False, False, False,
    )
    u = CampaignUpdate(track_opens=True, add_unsubscribe_header=True)
    assert u.track_opens is False and u.add_unsubscribe_header is False
    assert u.track_clicks is None  # untouched fields stay "not sent"


@pytest.mark.asyncio
async def test_api_reports_flags_off_even_if_row_says_on(session):
    from app.routers.campaigns import _campaign_to_response, create_campaign

    created = await create_campaign(
        CampaignCreate(name="old client", inbox_ids=[], paused=True,
                       track_opens=True, track_clicks=True,
                       add_unsubscribe_header=True, add_one_click_unsubscribe=True),
        db=session,
    )
    row = await session.get(Campaign, created.id)
    assert (row.track_opens, row.track_clicks, row.add_unsubscribe_header) == (False, False, False)
    # simulate an old DB row that still has the flags on
    row.track_opens = row.track_clicks = row.add_unsubscribe_header = row.add_one_click_unsubscribe = True
    resp = _campaign_to_response(row, [])
    assert isinstance(resp, CampaignResponse)
    assert not (resp.track_opens or resp.track_clicks or resp.add_unsubscribe_header
                or resp.add_one_click_unsubscribe)


# ── Whole send job with old flags = True ────────────────────────────────────

ALL_ON = {
    "track_opens": True, "track_clicks": True,
    "add_unsubscribe_header": True, "add_one_click_unsubscribe": True,
}


@pytest.mark.asyncio
@pytest.mark.parametrize("is_html", [False, True])
async def test_send_job_with_old_flags_on_has_no_unsubscribe_or_tracking(session, sent, is_html):
    body = (
        f'<p>Hallo {{{{name}}}}, mein <a href="{USER_LINK}">Portfolio</a>. {{{{unsubscribe_link}}}}</p>'
        if is_html else f"Hallo {{{{name}}}}, Portfolio: {USER_LINK}\n{{{{unsubscribe_url}}}}"
    )
    inbox, campaign, lead, cl, slot = await _setup(
        session, body=body, is_html=is_html, campaign_kwargs=ALL_ON,
    )
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1
    call = sent[0]
    _assert_clean(call["body"])
    assert USER_LINK in call["body"]
    assert "Teststr. 1, 12345 Teststadt" in call["body"]  # imprint stays
    assert not call["list_unsubscribe_url"]
    assert not call["list_unsubscribe_one_click"]
    # what goes to the provider after the send-time filter is clean as well
    final = sender_mod.sanitize_outbound_body(call["body"], call["is_html"])
    assert final == call["body"] or USER_LINK in final
    _assert_clean(final)
    # no tracked links / unsubscribe token rows were created
    from sqlalchemy import select
    from app.models import LeadUnsubscribeToken, TrackedLink

    assert (await session.execute(select(TrackedLink))).first() is None
    assert (await session.execute(select(LeadUnsubscribeToken))).first() is None
    log_row = (await session.execute(select(EmailLog))).scalars().first()
    _assert_clean(log_row.body)


@pytest.mark.asyncio
async def test_follow_up_quote_of_old_mail_with_unsubscribe_link_is_cleaned(session, monkeypatch):
    """Quoted history may still carry an old unsubscribe URL; the provider layer strips it."""
    quoted = f'<div>Hallo</div><div>Keine weiteren E-Mails erhalten: <a href="{BASE}/u/{UNSUB_TOKEN}">Abmelden</a></div>'
    out = og.sanitize_outbound_body(quoted, True)
    _assert_clean(out)
    assert "Hallo" in out
