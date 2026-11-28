"""Regression checks for the K1/H1–H7 security fixes."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.auth import scope_allows
from app.client_ip import client_ip_from_request
from app.security import decrypt, encrypt, init_encryption, validate_webhook_url


class _Headers(dict):
    def get(self, key, default=None):
        return super().get(key.lower(), default)


def _request(peer: str, **headers: str):
    return SimpleNamespace(headers=_Headers({k.lower(): v for k, v in headers.items()}), client=SimpleNamespace(host=peer))


def test_public_peer_ignores_forwarded_headers():
    request = _request(
        "203.0.113.8",
        **{"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "198.51.100.2", "CF-Connecting-IP": "198.51.100.9"},
    )
    assert client_ip_from_request(request) == "203.0.113.8"


def test_private_peer_trusts_x_real_ip_only():
    request = _request(
        "172.18.0.2",
        **{"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "203.0.113.9", "CF-Connecting-IP": "198.51.100.9"},
    )
    assert client_ip_from_request(request) == "203.0.113.9"


def test_metadata_literal_is_rejected():
    assert validate_webhook_url("http://169.254.169.254/latest/meta-data")
    assert validate_webhook_url("https://169.254.169.254/")


def test_empty_api_key_scopes_grant_nothing_privileged():
    assert scope_allows([], "send") is False
    assert scope_allows([], "settings") is False
    assert scope_allows(["send"], "send") is True
    assert scope_allows(["*"], "smtp") is True
    assert scope_allows(["admin"], "test_mode") is True
    assert scope_allows(None, "send") is True


def test_production_refuses_to_start_without_encryption_key(monkeypatch):
    from app import security

    previous = security._fernet
    monkeypatch.setenv("QUICKLY_MODE", "production")
    try:
        with pytest.raises(RuntimeError):
            init_encryption("")
    finally:
        monkeypatch.delenv("QUICKLY_MODE", raising=False)
        security._fernet = previous


@pytest.mark.asyncio
async def test_bootstrap_keeps_encryption_key_plaintext_and_readable(engine, monkeypatch):
    """Generating a key must not rotate an active cipher or encrypt the key row."""
    monkeypatch.delenv("QUICKLY_ENCRYPTION_KEY", raising=False)
    from sqlalchemy import text

    from app.database import AsyncSessionLocal
    from app.security import encryption_is_active, init_encryption
    from app.settings_manager import initialize_settings, settings

    init_encryption("")
    assert encryption_is_active() is False

    async with AsyncSessionLocal() as db:
        await initialize_settings(db)
        raw = (
            await db.execute(
                text("SELECT value FROM app_setting WHERE key = 'quickly_encryption_key'")
            )
        ).scalar_one()
        assert raw
        assert not str(raw).startswith("gAAAAA")
        interval = (
            await db.execute(
                text("SELECT value FROM app_setting WHERE key = 'queue_check_interval_minutes'")
            )
        ).scalar_one()
    assert isinstance(settings.queue_check_interval_minutes, int)
    assert str(interval).startswith("gAAAAA")

    async with AsyncSessionLocal() as db:
        await initialize_settings(db)
    assert settings.queue_check_interval_minutes >= 1


def test_encryption_roundtrip_leaves_legacy_plaintext(monkeypatch):
    from app import security

    previous = security._fernet
    try:
        init_encryption("unit-test-encryption-key")
        token = encrypt("mailbox-secret")
        assert token.startswith("gAAAAA")
        assert token != "mailbox-secret"
        assert decrypt(token) == "mailbox-secret"
        assert decrypt("legacy-plain") == "legacy-plain"
    finally:
        security._fernet = previous


def test_gmail_log_does_not_store_raw_mime(tmp_path, monkeypatch):
    from app import sender

    path = tmp_path / "gmail.log"
    monkeypatch.setattr(sender, "_GMAIL_LOG_PATH", path)
    sender._log_gmail_call(
        "to@example.com",
        "from@example.com",
        "Hello",
        mime_bytes=42,
        error="access_token=sekrit refresh_token=other",
    )
    text = path.read_text(encoding="utf-8")
    assert "raw_mime" not in text
    assert "sekrit" not in text
    assert "other" not in text
    assert "mime_bytes" in text
    assert "REDACTED" in text


@pytest.mark.asyncio
async def test_direct_send_respects_minimum_gap(session):
    from app.models import Inbox
    from app.send_quota import reserve_direct_send

    inbox = Inbox(email="quota@example.com", max_emails_per_day=25, wait_minutes_between=3)
    session.add(inbox)
    await session.flush()

    await reserve_direct_send(session, inbox, "unibox")
    with pytest.raises(HTTPException) as exc:
        await reserve_direct_send(session, inbox, "unibox")
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_register_requires_setup_token_and_closes(engine, monkeypatch):
    monkeypatch.setenv("QUICKLY_SETUP_TOKEN", "bootstrap-token")
    from fastapi.testclient import TestClient

    from app.main import app

    payload = {
        "username": "firstadmin",
        "email": "first@example.com",
        "password": "Sup3rSecret",
    }
    with TestClient(app) as client:
        missing = client.post("/api/auth/register", json=payload)
        assert missing.status_code == 403
        created = client.post(
            "/api/auth/register",
            json=payload,
            headers={"X-Quickly-Setup-Token": "bootstrap-token"},
        )
        assert created.status_code == 201, created.text
        assert created.json()["role"] == "admin"
        again = client.post(
            "/api/auth/register",
            json={
                "username": "secondadmin",
                "email": "second@example.com",
                "password": "Sup3rSecret",
            },
            headers={"X-Quickly-Setup-Token": "bootstrap-token"},
        )
        assert again.status_code == 403
