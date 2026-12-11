"""Mobile app: push subscription, push trigger, reply list and answer sending.

No network: pywebpush and Telegram are mocked, mail sending is mocked.
"""
import ast
import json
import pathlib
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

import app.push as push_mod
from app import time as time_provider
from app.models import CampaignStartLog, GmailMessage, GmailThread, LeadReply, PushSubscription, ReplyInbox
from app.routers import mobile as mobile_router
from tests.conftest import make_campaign, make_lead
from tests.test_mcp_inbox_reply import _setup, sent_calls  # noqa: F401  (fixture re-use)

USER = SimpleNamespace(id=1, username="safak")
NOW = datetime(2026, 12, 11, 12, 0, 0)


@pytest.fixture(autouse=True)
def _vapid_env(monkeypatch):
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "BPublicKeyForTests")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private-key-for-tests")
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:test@example.com")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)


@pytest.fixture
def web_pushes(monkeypatch):
    """Capture every Web Push instead of calling the push service."""
    sent = []

    def fake(sub, payload):
        sent.append((sub["endpoint"], payload))
        return True, None, ""

    monkeypatch.setattr(push_mod, "_send_one_blocking", fake)
    return sent


async def _subscribe(session, endpoint="https://push.example/abc"):
    return await mobile_router.push_subscribe(
        mobile_router.PushSubscribeRequest(
            endpoint=endpoint, keys=mobile_router.PushKeys(p256dh="p256", auth="auth"), user_agent="UA"
        ),
        db=session, user=USER,
    )


def _row(session, **kw):
    values = dict(
        lead_reply_id=kw.pop("lead_reply_id"), lead_id=1, campaign_id=1, from_email="lea@example.com",
        from_name="Lea Muster", subject="Re: Hallo", snippet="Ja, gerne.", classification="unklassifiziert_echt",
        status="neu", created_at=time_provider.utcnow(), updated_at=time_provider.utcnow(),
    )
    values.update(kw)
    row = ReplyInbox(**values)
    session.add(row)
    return row


# ── subscription ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_subscribe_is_idempotent_and_unsubscribe_removes(session):
    await _subscribe(session)
    await _subscribe(session)  # same device again: no duplicate
    assert len((await session.execute(select(PushSubscription))).scalars().all()) == 1
    await mobile_router.push_unsubscribe(
        mobile_router.PushUnsubscribeRequest(endpoint="https://push.example/abc"), db=session, user=USER
    )
    assert (await session.execute(select(PushSubscription))).first() is None


@pytest.mark.asyncio
async def test_subscribe_refused_without_vapid(session, monkeypatch):
    monkeypatch.delenv("VAPID_PRIVATE_KEY")
    with pytest.raises(HTTPException) as exc:
        await _subscribe(session)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_config_exposes_only_the_public_key(session):
    cfg = await mobile_router.push_config(db=session, user=USER)
    assert cfg["public_key"] == "BPublicKeyForTests"
    assert "private" not in json.dumps(cfg, default=str).lower()
    assert cfg["settings"] == {"enabled": True, "include_auto": False, "telegram": False}


def test_mobile_routes_all_require_auth():
    """Every route of the mobile router depends on get_current_user."""
    from app.auth import get_current_user

    for route in mobile_router.router.routes:
        deps = {d.call for d in route.dependant.dependencies}
        assert get_current_user in deps, route.path


# ── trigger ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_new_reply_triggers_one_push_with_name_campaign_first_line(session, web_pushes):
    camp = await make_campaign(session, name="Herbst-Kampagne")
    _row(session, lead_reply_id=1, campaign_id=camp.id, snippet="Ja, gerne!\nZweite Zeile")
    await _subscribe(session)
    await session.flush()
    stats = await push_mod.notify_new_replies(session)
    assert stats["claimed"] == 1 and len(web_pushes) == 1
    payload = web_pushes[0][1]
    assert payload["title"] == "Lea Muster"
    assert "Herbst-Kampagne" in payload["body"] and "Ja, gerne!" in payload["body"]
    assert "Zweite Zeile" not in payload["body"]
    row = (await session.execute(select(ReplyInbox))).scalar_one()
    assert payload["url"] == f"/m/replies/{row.id}"
    # second run: already announced, nothing more
    await push_mod.notify_new_replies(session)
    assert len(web_pushes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("cls,status", [("bounce", "auto"), ("out_of_office", "auto"), ("auto_reply", "auto")])
async def test_no_push_for_bounces_and_auto_replies(session, web_pushes, cls, status):
    _row(session, lead_reply_id=1, classification=cls, status=status,
         created_at=time_provider.utcnow() - timedelta(hours=3))
    await _subscribe(session)
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert web_pushes == []
    row = (await session.execute(select(ReplyInbox))).scalar_one()
    assert row.push_notified_at is not None  # silently closed, never announced later


@pytest.mark.asyncio
async def test_auto_replies_can_be_enabled(session, web_pushes):
    _row(session, lead_reply_id=1, classification="out_of_office", status="auto",
         created_at=time_provider.utcnow() - timedelta(hours=3))
    await _subscribe(session)
    await push_mod.save_push_settings(session, {"include_auto": True})
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert len(web_pushes) == 1


@pytest.mark.asyncio
async def test_push_can_be_switched_off(session, web_pushes):
    _row(session, lead_reply_id=1)
    await _subscribe(session)
    await push_mod.save_push_settings(session, {"enabled": False})
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert web_pushes == []


@pytest.mark.asyncio
async def test_old_replies_are_never_announced(session, web_pushes):
    _row(session, lead_reply_id=1, created_at=time_provider.utcnow() - timedelta(days=5))
    await _subscribe(session)
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert web_pushes == []


@pytest.mark.asyncio
async def test_many_replies_are_summarised(session, web_pushes):
    for i in range(8):
        _row(session, lead_reply_id=i + 1, lead_id=i + 1)
    await _subscribe(session)
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert len(web_pushes) == push_mod.MAX_INDIVIDUAL + 1
    assert "3 weitere" in web_pushes[-1][1]["title"]


@pytest.mark.asyncio
async def test_dead_subscription_is_removed(session, monkeypatch):
    monkeypatch.setattr(push_mod, "_send_one_blocking", lambda sub, payload: (False, 410, "gone"))
    await _subscribe(session)
    res = await push_mod.send_web_push(session, {"title": "x"})
    assert res["removed"] == 1
    assert (await session.execute(select(PushSubscription))).first() is None


@pytest.mark.asyncio
async def test_telegram_fallback_only_when_enabled(session, web_pushes, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    texts = []

    async def fake_tg(text):
        texts.append(text)
        return True

    monkeypatch.setattr(push_mod, "send_telegram", fake_tg)
    _row(session, lead_reply_id=1)
    await session.flush()
    await push_mod.notify_new_replies(session)           # telegram off by default
    assert texts == []
    _row(session, lead_reply_id=2, lead_id=2)
    await push_mod.save_push_settings(session, {"telegram": True})
    await session.flush()
    await push_mod.notify_new_replies(session)
    assert len(texts) == 1 and "Lea Muster" in texts[0]


def test_push_module_never_imports_the_send_path():
    tree = ast.parse(pathlib.Path(push_mod.__file__).read_text(encoding="utf-8"))
    banned = {"app.sender", "app.jobs", "app.mcp_campaigns", "app.routers.unibox"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module not in banned
        if isinstance(node, ast.Import):
            assert not any(a.name in banned for a in node.names)


# ── reply list, answer, done, note ───────────────────────────────────────────

async def _mobile_setup(session):
    inbox, camp, lead, cl, reply = await _setup(session)
    row = _row(session, lead_reply_id=reply.id, lead_id=lead.id, campaign_id=camp.id,
               from_email=lead.email, inbox_id=inbox.id, inbox_email=inbox.email)
    await session.flush()
    return inbox, camp, lead, reply, row


@pytest.mark.asyncio
async def test_list_default_is_unanswered_and_answered_drops_out(session, sent_calls):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    res = await mobile_router.list_replies(
        filter="unanswered", include_auto=False, limit=50, db=session, user=USER)
    assert [i["id"] for i in res["items"]] == [row.id]
    assert res["items"][0]["campaign_name"] == "Camp"

    await mobile_router.send_answer(row.id, mobile_router.SendRequest(body="Gerne!", confirm=True), db=session, user=USER)
    res = await mobile_router.list_replies(
        filter="unanswered", include_auto=False, limit=50, db=session, user=USER)
    assert res["items"] == []
    done = await mobile_router.list_replies(filter="done", include_auto=False, limit=50, db=session, user=USER)
    assert [i["id"] for i in done["items"]] == [row.id]


@pytest.mark.asyncio
async def test_thread_contains_all_messages(session):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    data = await mobile_router.get_reply(row.id, db=session, user=USER)
    assert [m["direction"] for m in data["messages"]] == ["outbound", "inbound"]
    assert data["reply"]["from_name"] == "Lea Muster"


@pytest.mark.asyncio
async def test_send_requires_explicit_confirm_and_sends_nothing_without(session, sent_calls):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    with pytest.raises(HTTPException) as exc:
        await mobile_router.send_answer(row.id, mobile_router.SendRequest(body="Hi"), db=session, user=USER)
    assert exc.value.status_code == 400
    assert sent_calls == []


@pytest.mark.asyncio
async def test_preview_sends_nothing(session, sent_calls):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    plan = await mobile_router.send_preview(row.id, mobile_router.SendRequest(body="Hi"), db=session, user=USER)
    assert plan["from_inbox"]["email"] == "sender@example.com" and plan["to"] == "lead@example.com"
    assert sent_calls == []


@pytest.mark.asyncio
async def test_confirmed_send_uses_same_mailbox_and_thread_and_is_audited(session, sent_calls):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    out = await mobile_router.send_answer(
        row.id, mobile_router.SendRequest(body="Gerne, Dienstag?", confirm=True), db=session, user=USER)
    assert out["ok"] and out["from_inbox"] == "sender@example.com" and out["to"] == "lead@example.com"
    assert len(sent_calls) == 1
    call = sent_calls[0]
    assert call["thread_id"] == "th1" and call["body"] == "Gerne, Dienstag?"
    assert out["followups_stopped_by"] == "stop_on_reply"
    log = (await session.execute(
        select(CampaignStartLog).where(CampaignStartLog.action == "send_reply", CampaignStartLog.result.like("sent:%"))
    )).scalar_one()
    assert log.user == "safak" and log.approved_by_safak is True
    assert (await session.get(ReplyInbox, row.id)).status == "erledigt"


@pytest.mark.asyncio
async def test_send_failure_is_reported(session, monkeypatch):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    monkeypatch.setattr("app.routers.unibox.send_email", lambda **kw: None)
    with pytest.raises(HTTPException) as exc:
        await mobile_router.send_answer(row.id, mobile_router.SendRequest(body="Hi", confirm=True), db=session, user=USER)
    assert exc.value.status_code == 422
    assert (await session.get(ReplyInbox, row.id)).status == "neu"


@pytest.mark.asyncio
async def test_mark_done_and_note(session):
    inbox, camp, lead, reply, row = await _mobile_setup(session)
    out = await mobile_router.patch_reply(
        row.id, mobile_router.ReplyPatch(status="erledigt", note="Dienstag anrufen"), db=session, user=USER)
    assert out["status"] == "erledigt" and out["note"] == "Dienstag anrufen"
    data = await mobile_router.get_reply(row.id, db=session, user=USER)
    assert data["note"] == "Dienstag anrufen"
    with pytest.raises(HTTPException) as exc:
        await mobile_router.get_reply(9999, db=session, user=USER)
    assert exc.value.status_code == 404


# ── PWA files and public surface ─────────────────────────────────────────────

def test_pwa_files_are_served_not_swallowed_by_spa():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.json()["start_url"] == "/m/replies"
    assert r.json()["display"] == "standalone" and r.json()["name"] == "Quickly"
    r = client.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert "showNotification" in r.text and r.headers["cache-control"] == "no-cache"
    r = client.get("/icons/icon-192.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/icons/notthere.png").status_code == 404


def test_assetlinks_is_empty_without_env_and_filled_with_env(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    monkeypatch.delenv("ANDROID_PACKAGE_NAME", raising=False)
    assert client.get("/.well-known/assetlinks.json").json() == []
    monkeypatch.setenv("ANDROID_PACKAGE_NAME", "de.example.quickly")
    monkeypatch.setenv("ANDROID_CERT_SHA256", "AA:BB")
    body = client.get("/.well-known/assetlinks.json").json()
    assert body[0]["target"]["package_name"] == "de.example.quickly"
    assert body[0]["target"]["sha256_cert_fingerprints"] == ["AA:BB"]


def test_mobile_api_needs_login():
    """No public endpoint: without a session every /api/mobile route answers 401."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    for method, path in [
        ("get", "/api/mobile/replies"),
        ("get", "/api/mobile/replies/1"),
        ("post", "/api/mobile/replies/1/send"),
        ("post", "/api/mobile/replies/1/send-preview"),
        ("patch", "/api/mobile/replies/1"),
        ("get", "/api/mobile/push/config"),
        ("post", "/api/mobile/push/subscribe"),
        ("post", "/api/mobile/push/test"),
    ]:
        assert getattr(client, method)(path).status_code == 401, path
