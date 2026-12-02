"""Office 365 Graph send paths.

Replies in an existing thread use createReply → PATCH JSON → send.
New campaign mail keeps sendMail with base64 MIME and Content-Type text/plain.
"""
from __future__ import annotations

import base64
import io
import json
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote

import http.client
import pytest
import urllib.error
from fastapi import HTTPException
from sqlalchemy import select

from app.models import Office365Account, Office365Message, Office365Thread
from app.routers.unibox import UniboxSendRequest, send_unibox_email
from app.sender import (
    SendFailure,
    SendResult,
    _graph_message_url,
    _public_graph_error,
    _send_via_office365,
)
from app.unibox import get_thread_messages
from tests.conftest import make_inbox


_TOKEN = "super-secret-token"
_JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJzdWIiOiIxMjM0NTY3ODkwIn0"
    ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
)


def _graph_error(code: str, message: str) -> bytes:
    return json.dumps({"error": {"code": code, "message": message}}).encode()


class _Resp:
    def __init__(self, code: int, body: bytes):
        self._code = code
        self._body = body

    def getcode(self):
        return self._code

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class GraphHTTP:
    """urllib.request.urlopen stand-in that records Graph calls."""

    def __init__(self):
        self.calls: list[dict] = []
        self.draft_id = "draft-1"
        self.fail_create: tuple[int, bytes] | None = None
        self.fail_patch: tuple[int, bytes] | None = None
        self.fail_send: tuple[int, bytes] | None = None
        self.fail_sendmail: tuple[int, bytes] | None = None
        self.fail_delete: tuple[int, bytes] | None = None
        self.send_urlerror = False
        self.create_count = 0
        self.send_count = 0
        self.sent_internet_id = "<sent@contoso.com>"
        self.sent_conversation_id = "conv-existing"

    def __call__(self, req, timeout=None):
        method = req.get_method()
        url = req.full_url
        data = req.data or b""
        headers = {k.lower(): v for k, v in req.header_items()}
        self.calls.append({
            "method": method,
            "url": url,
            "data": data,
            "headers": headers,
        })
        if method == "POST" and url.endswith("/createReply"):
            self.create_count += 1
            if self.fail_create and self.create_count == 1:
                self._raise(url, *self.fail_create)
            draft_id = self.draft_id if self.create_count == 1 else f"{self.draft_id}-retry"
            body = json.dumps({
                "id": draft_id,
                "conversationId": "conv-existing",
            }).encode()
            return _Resp(201, body)
        if method == "PATCH":
            if self.fail_patch:
                err = self.fail_patch
                self.fail_patch = None
                self._raise(url, *err)
            return _Resp(200, b"{}")
        if method == "POST" and url.rstrip("/").endswith("/sendMail"):
            if self.fail_sendmail:
                self._raise(url, *self.fail_sendmail)
            return _Resp(202, b"")
        if method == "POST" and url.rstrip("/").endswith("/send"):
            self.send_count += 1
            if self.send_urlerror and self.send_count == 1:
                raise urllib.error.URLError("connection reset")
            if self.fail_send and self.send_count == 1:
                self._raise(url, *self.fail_send)
            return _Resp(202, b"")
        if method == "DELETE":
            if self.fail_delete:
                self._raise(url, *self.fail_delete)
            return _Resp(204, b"")
        if method == "GET" and "SentItems" in url:
            payload = {
                "value": [{
                    "internetMessageId": self.sent_internet_id,
                    "conversationId": self.sent_conversation_id,
                }]
            }
            return _Resp(200, json.dumps(payload).encode())
        raise urllib.error.URLError(f"unexpected {method} {url}")

    @staticmethod
    def _raise(url: str, code: int, body: bytes) -> None:
        raise urllib.error.HTTPError(
            url,
            code,
            "error",
            http.client.HTTPMessage(),
            io.BytesIO(body),
        )


def _account(token: str = "tok"):
    return SimpleNamespace(
        access_token=token,
        refresh_token="refresh-tok",
    )


def _install(monkeypatch, graph: GraphHTTP | None = None) -> GraphHTTP:
    graph = graph or GraphHTTP()
    monkeypatch.setattr("app.sender.urllib.request.urlopen", graph)
    return graph


def _reply(**overrides):
    kwargs = dict(
        to_email="lead@example.com",
        subject="Re: Hello",
        body="Thanks for the note",
        from_email="me@contoso.com",
        from_name="Me",
        office365_account=_account(),
        reply_graph_message_id="AAMkAGI2",
        conversation_id="conv-existing",
        is_html=False,
    )
    kwargs.update(overrides)
    return _send_via_office365(**kwargs)


def _patch_call(graph: GraphHTTP) -> dict:
    patches = [c for c in graph.calls if c["method"] == "PATCH"]
    assert len(patches) == 1, graph.calls
    return patches[0]


def test_public_graph_error_strips_tokens_and_prefers_code():
    raw = json.dumps({
        "error": {
            "code": "ErrorMimeContentInvalidBase64String",
            "message": f"Invalid base64. Bearer {_TOKEN} {_JWT}",
            "innererror": {"access_token": _TOKEN},
        }
    })
    text = _public_graph_error(raw)
    assert text.startswith("ErrorMimeContentInvalidBase64String:")
    assert "Invalid base64" in text
    assert _TOKEN not in text
    assert _JWT not in text
    assert "Bearer [redacted]" in text
    assert "[redacted]" in text

    jwt_only = _public_graph_error(f"access_token={_TOKEN} {_JWT}")
    assert _TOKEN not in jwt_only
    assert "eyJ" not in jwt_only
    assert "access_token=[redacted]" in jwt_only


def test_reply_uses_json_patch_not_mime_value(monkeypatch):
    graph = _install(monkeypatch)
    parent = "AAMk/AGI="
    graph.draft_id = "draft/1"

    result = _reply(reply_graph_message_id=parent, body="Thanks for the note")

    assert isinstance(result, SendResult)
    assert result.thread_id == "conv-existing"
    assert result.message_id == "<sent@contoso.com>"

    methods = [(c["method"], c["url"]) for c in graph.calls]
    assert methods[0] == ("POST", _graph_message_url(parent, "createReply"))
    assert methods[1] == ("PATCH", _graph_message_url("draft/1"))
    assert methods[2] == ("POST", _graph_message_url("draft/1", "send"))
    assert any(c["method"] == "GET" and "SentItems" in c["url"] for c in graph.calls)

    create = graph.calls[0]
    assert create["headers"]["content-type"] == "application/json"
    assert json.loads(create["data"].decode()) == {}

    patch = json.loads(_patch_call(graph)["data"].decode())
    assert patch["body"] == {"contentType": "Text", "content": "Thanks for the note"}
    assert patch["toRecipients"] == [{"emailAddress": {"address": "lead@example.com"}}]
    assert patch["subject"] == "Re: Hello"
    assert "conversationId" not in patch

    assert not any("$value" in c["url"] for c in graph.calls)
    assert not any(c["url"].rstrip("/").endswith("/sendMail") for c in graph.calls)
    assert not any(c["headers"].get("content-type") == "message/rfc822" for c in graph.calls)
    assert not any(c["headers"].get("content-type") == "text/plain" for c in graph.calls)
    assert not any(c["method"] == "DELETE" for c in graph.calls)
    # The id's slash must not become an extra path segment.
    assert "/messages/AAMk/AGI=" not in methods[0][1]
    assert quote("draft/1", safe="") in methods[1][1]


def test_reply_html_when_plaintext_only_is_off(monkeypatch):
    monkeypatch.setenv("QUICKLY_PLAINTEXT_ONLY", "0")
    graph = _install(monkeypatch)
    html = "<p>Hello <b>there</b></p>"

    result = _reply(is_html=True, body=html)

    assert isinstance(result, SendResult)
    patch = json.loads(_patch_call(graph)["data"].decode())
    assert patch["body"]["contentType"] == "HTML"
    assert patch["body"]["content"] == html


def test_reply_html_is_flattened_when_plaintext_only_default(monkeypatch):
    monkeypatch.delenv("QUICKLY_PLAINTEXT_ONLY", raising=False)
    graph = _install(monkeypatch)

    result = _reply(is_html=True, body="<b>Hello</b>")

    assert isinstance(result, SendResult)
    patch = json.loads(_patch_call(graph)["data"].decode())
    assert patch["body"]["contentType"] == "Text"
    assert patch["body"]["content"] == "Hello"
    assert "<b>" not in patch["body"]["content"]


def test_reply_send_failure_deletes_draft_and_returns_graph_error(monkeypatch, caplog):
    graph = _install(monkeypatch)
    graph.fail_send = (
        400,
        _graph_error(
            "ErrorMimeContentInvalidBase64String",
            f"Invalid base64 string for MIME content. Bearer {_TOKEN}",
        ),
    )
    logged: list[str] = []

    def spy(*args, **kwargs):
        if kwargs.get("error"):
            logged.append(kwargs["error"])

    monkeypatch.setattr("app.sender._log_office365_call", spy)
    caplog.set_level(logging.ERROR, logger="quickly.sender")

    result = _reply(office365_account=_account(_TOKEN))

    assert isinstance(result, SendFailure)
    assert result.error_type == "bounce"
    assert "ErrorMimeContentInvalidBase64String" in result.message
    assert "Invalid base64 string" in result.message
    assert _TOKEN not in result.message
    assert _TOKEN not in caplog.text
    assert logged and _TOKEN not in " ".join(logged)
    assert "ErrorMimeContentInvalidBase64String" in " ".join(logged)

    deletes = [c for c in graph.calls if c["method"] == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0]["url"] == _graph_message_url("draft-1")
    assert not any("$value" in c["url"] for c in graph.calls)
    assert not any(c["method"] == "GET" for c in graph.calls)


def test_reply_patch_failure_deletes_draft_and_does_not_send(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_patch = (400, _graph_error("ErrorInvalidRecipients", "recipient rejected"))

    result = _reply()

    assert isinstance(result, SendFailure)
    assert "ErrorInvalidRecipients" in result.message
    assert any(c["method"] == "DELETE" for c in graph.calls)
    assert not any(c["url"].rstrip("/").endswith("/send") for c in graph.calls)


def test_reply_create_failure_does_not_delete(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_create = (404, _graph_error("ErrorItemNotFound", "the message is gone"))

    result = _reply()

    assert isinstance(result, SendFailure)
    assert result.error_type == "invalid_recipient"
    assert "ErrorItemNotFound" in result.message
    assert not any(c["method"] == "DELETE" for c in graph.calls)
    assert not any(c["method"] == "PATCH" for c in graph.calls)


def test_reply_server_error_deletes_draft_and_stays_transient(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_send = (503, _graph_error("ServiceNotAvailable", "try later"))

    result = _reply()

    assert result is None
    assert any(c["method"] == "DELETE" for c in graph.calls)


def test_reply_urlerror_after_draft_deletes_it(monkeypatch):
    graph = _install(monkeypatch)
    graph.send_urlerror = True

    result = _reply()

    assert result is None
    deletes = [c for c in graph.calls if c["method"] == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0]["url"] == _graph_message_url("draft-1")


def test_reply_delete_failure_does_not_hide_graph_error(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_send = (400, _graph_error("ErrorSendAsDenied", "send-as failed"))
    graph.fail_delete = (500, _graph_error("ErrorDelete", f"Bearer {_TOKEN}"))

    result = _reply()

    assert isinstance(result, SendFailure)
    assert "ErrorSendAsDenied" in result.message
    assert "send-as failed" in result.message
    assert _TOKEN not in result.message
    assert "ErrorDelete" not in result.message
    assert any(c["method"] == "DELETE" for c in graph.calls)


def test_reply_auth_failure_refreshes_and_drops_orphan_draft(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_send = (401, _graph_error("InvalidAuthenticationToken", "expired"))
    account = _account("old-token")

    def fake_refresh(acct, client_id, client_secret, tenant_id):
        acct.access_token = "new-token"
        return acct.access_token

    monkeypatch.setattr("app.sender.refresh_office365_token", fake_refresh)

    result = _reply(office365_account=account)

    assert isinstance(result, SendResult)
    assert result.thread_id == "conv-existing"
    assert account.access_token == "new-token"

    sends = [c for c in graph.calls if c["method"] == "POST" and c["url"].rstrip("/").endswith("/send")]
    assert len(sends) == 2
    assert sends[0]["headers"]["authorization"] == "Bearer old-token"
    assert sends[1]["headers"]["authorization"] == "Bearer new-token"

    deletes = [c for c in graph.calls if c["method"] == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0]["url"] == _graph_message_url("draft-1")
    assert deletes[0]["headers"]["authorization"] == "Bearer new-token"
    creates = [c for c in graph.calls if c["url"].endswith("/createReply")]
    assert len(creates) == 2
    assert creates[1]["headers"]["authorization"] == "Bearer new-token"


def test_sendmail_path_stays_base64_mime(monkeypatch):
    graph = _install(monkeypatch)

    result = _reply(
        reply_graph_message_id=None,
        conversation_id="conv-new",
        body="Campaign hello",
        list_unsubscribe_url="https://example.com/unsub",
        list_unsubscribe_one_click=True,
    )

    assert isinstance(result, SendResult)
    # SentItems in the mock reports conv-existing, but a conversation id we
    # already have is kept.  The HTTP call below is what must stay sendMail.
    assert result.thread_id == "conv-new"

    mail = [c for c in graph.calls if c["url"].rstrip("/").endswith("/sendMail")]
    assert len(mail) == 1
    assert mail[0]["method"] == "POST"
    assert mail[0]["headers"]["content-type"] == "text/plain"
    assert mail[0]["url"] == "https://graph.microsoft.com/v1.0/me/sendMail"
    decoded = base64.b64decode(mail[0]["data"])
    assert b"Campaign hello" in decoded
    assert b"List-Unsubscribe" in decoded
    assert b"https://example.com/unsub" in decoded
    assert b"List-Unsubscribe-Post" in decoded
    assert not decoded.startswith(b"eyJ")  # not a JSON body
    assert mail[0]["data"] != decoded

    assert not any("createReply" in c["url"] for c in graph.calls)
    assert not any("$value" in c["url"] for c in graph.calls)
    assert not any(c["method"] == "PATCH" for c in graph.calls)
    assert not any(c["method"] == "DELETE" for c in graph.calls)


def test_local_surrogate_id_uses_sendmail(monkeypatch):
    graph = _install(monkeypatch)

    result = _reply(reply_graph_message_id="local-abc123", body="Follow up")

    assert isinstance(result, SendResult)
    assert any(c["url"].rstrip("/").endswith("/sendMail") for c in graph.calls)
    assert not any("createReply" in c["url"] for c in graph.calls)
    decoded = base64.b64decode(
        next(c["data"] for c in graph.calls if c["url"].endswith("/sendMail"))
    )
    assert b"Follow up" in decoded
    assert next(
        c["headers"]["content-type"] for c in graph.calls if c["url"].endswith("/sendMail")
    ) == "text/plain"


def test_sendmail_http_error_is_not_a_draft_delete(monkeypatch):
    graph = _install(monkeypatch)
    graph.fail_sendmail = (400, _graph_error("ErrorInvalidRecipients", "bad recipient"))

    result = _reply(reply_graph_message_id=None)

    assert isinstance(result, SendFailure)
    assert "ErrorInvalidRecipients" in result.message
    assert not any(c["method"] == "DELETE" for c in graph.calls)
    assert not any("createReply" in c["url"] for c in graph.calls)


async def _seed_reply_thread(session):
    inbox = await make_inbox(
        session,
        email="me@contoso.com",
        display_name="Me",
        provider="office365",
    )
    session.add(Office365Account(
        inbox_id=inbox.id,
        microsoft_email="me@contoso.com",
        access_token="tok",
        refresh_token="refresh",
        token_expiry=datetime.utcnow() + timedelta(hours=1),
    ))
    session.add(Office365Thread(
        inbox_id=inbox.id,
        conversation_id="conv-existing",
        subject="Hello",
        last_received_at=datetime.utcnow(),
    ))
    await session.flush()
    session.add(Office365Message(
        inbox_id=inbox.id,
        message_id="AAMkAGI2",
        conversation_id="conv-existing",
        internet_message_id="<orig@contoso.com>",
        received_at=datetime.utcnow(),
        subject="Hello",
        from_address="lead@example.com",
        to_addresses=json.dumps(["me@contoso.com"]),
        body_plain="original",
        is_read=True,
    ))
    await session.flush()
    return inbox


def _patch_refresh(monkeypatch):
    def fake_refresh(account, client_id, client_secret, tenant_id):
        return account.access_token or "tok"

    monkeypatch.setattr("app.routers.office365_oauth.refresh_access_token", fake_refresh)


async def test_unibox_office365_reply_stores_message_in_thread(session, monkeypatch):
    inbox = await _seed_reply_thread(session)
    graph = _install(monkeypatch)
    _patch_refresh(monkeypatch)

    res = await send_unibox_email(
        UniboxSendRequest(
            inbox_id=inbox.id,
            to_email="lead@example.com",
            subject="Re: Hello",
            body="Thanks for the note",
            thread_id="conv-existing",
            is_html=False,
        ),
        db=session,
    )

    assert res["ok"] is True
    assert res["status"] == "sent"
    assert res["thread_id"] == "conv-existing"
    assert res["rfc_message_id"] == "<sent@contoso.com>"
    assert graph.calls[0]["url"].endswith("/createReply")
    assert not any("$value" in c["url"] for c in graph.calls)

    payload = await get_thread_messages(session, thread_id="conv-existing", inbox_id=inbox.id)
    assert payload is not None
    sent = [m for m in payload["messages"] if m["direction"] == "sent"]
    assert len(sent) == 1
    assert sent[0]["body_plain"] == "Thanks for the note"
    assert sent[0]["thread_id"] == "conv-existing"


async def test_unibox_office365_reply_error_detail_is_graph_text(session, monkeypatch, caplog):
    inbox = await _seed_reply_thread(session)
    graph = _install(monkeypatch)
    graph.fail_send = (
        400,
        _graph_error(
            "ErrorMimeContentInvalidBase64String",
            f"Invalid base64 string for MIME content. Bearer {_TOKEN}",
        ),
    )
    _patch_refresh(monkeypatch)
    caplog.set_level(logging.ERROR, logger="quickly.unibox.router")

    with pytest.raises(HTTPException) as exc:
        await send_unibox_email(
            UniboxSendRequest(
                inbox_id=inbox.id,
                to_email="lead@example.com",
                subject="Re: Hello",
                body="Thanks for the note",
                thread_id="conv-existing",
                is_html=False,
            ),
            db=session,
        )

    assert exc.value.status_code == 502
    assert "ErrorMimeContentInvalidBase64String" in exc.value.detail
    assert "Invalid base64 string" in exc.value.detail
    assert "message was not stored" not in exc.value.detail
    assert _TOKEN not in exc.value.detail
    assert _TOKEN not in caplog.text
    assert "ErrorMimeContentInvalidBase64String" in caplog.text
    assert any(c["method"] == "DELETE" for c in graph.calls)

    rows = (
        await session.execute(
            select(Office365Message).where(Office365Message.inbox_id == inbox.id)
        )
    ).scalars().all()
    assert [row.message_id for row in rows] == ["AAMkAGI2"]


async def test_unibox_send_failure_detail_redacts_token_even_from_send_result(session, monkeypatch):
    """The API detail is scrubbed again at the Unibox boundary."""
    inbox = await make_inbox(session, email="sender@example.com", provider="gmail")
    from app.models import GmailAccount

    session.add(GmailAccount(
        inbox_id=inbox.id,
        google_email="sender@example.com",
        access_token="token",
        refresh_token="refresh",
    ))
    await session.flush()

    def fake_send(**kwargs):
        return SendFailure(
            error_type="bounce",
            message=f"Microsoft rejected the message (400): Bearer {_TOKEN}",
        )

    monkeypatch.setattr("app.routers.unibox.send_email", fake_send)

    with pytest.raises(HTTPException) as exc:
        await send_unibox_email(
            UniboxSendRequest(
                inbox_id=inbox.id,
                to_email="lead@example.com",
                subject="Hello",
                body="Body",
            ),
            db=session,
        )

    assert exc.value.status_code == 502
    assert "Microsoft rejected the message (400)" in exc.value.detail
    assert _TOKEN not in exc.value.detail
    assert "Bearer [redacted]" in exc.value.detail
