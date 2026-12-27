"""Regression tests for Fix-S3: /health slot_scan check, Dockerfile sql/, sync_all exit code."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from scripts.cockpit_sync import sync_all
from scripts.cockpit_sync.common import SyncConfig, SyncResult


def _mock_session_ok():
    sess = AsyncMock()
    sess.execute = AsyncMock(return_value=None)
    cm = AsyncMock()
    cm.__aenter__ = AsyncMock(return_value=sess)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


@pytest.mark.asyncio
async def test_health_fails_when_slot_scan_missing_even_if_scheduler_running(monkeypatch):
    monkeypatch.delenv("QUICKLY_SCHEDULER_ENABLED", raising=False)
    fake_sched = MagicMock()
    fake_sched.running = True
    fake_sched.get_job.side_effect = lambda job_id: object() if job_id == "send_queue" else None
    old_sched = getattr(app.state, "schedule", None)
    app.state.schedule = fake_sched
    try:
        with patch("app.database.AsyncSessionLocal", return_value=_mock_session_ok()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.get("/health")
        assert resp.status_code == 503
        data = resp.json()
        assert data["status"] == "degraded"
        assert data["database"] is True
        assert data["scheduler"] is False
        assert data["scheduler_job"] == "slot_scan"
        assert data["scheduler_job_present"] is False
    finally:
        app.state.schedule = old_sched


@pytest.mark.asyncio
async def test_health_ok_when_slot_scan_present(monkeypatch):
    monkeypatch.delenv("QUICKLY_SCHEDULER_ENABLED", raising=False)
    fake_sched = MagicMock()
    fake_sched.running = True
    fake_sched.get_job.side_effect = lambda job_id: SimpleNamespace(id="slot_scan") if job_id == "slot_scan" else None
    old_sched = getattr(app.state, "schedule", None)
    app.state.schedule = fake_sched
    try:
        with patch("app.database.AsyncSessionLocal", return_value=_mock_session_ok()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["database"] is True
        assert data["scheduler"] is True
        assert data["scheduler_job"] == "slot_scan"
        assert data["scheduler_job_present"] is True
    finally:
        app.state.schedule = old_sched


@pytest.mark.asyncio
async def test_health_fails_when_scheduler_none_and_expected(monkeypatch):
    monkeypatch.delenv("QUICKLY_SCHEDULER_ENABLED", raising=False)
    old_sched = getattr(app.state, "schedule", None)
    app.state.schedule = None
    try:
        with patch("app.database.AsyncSessionLocal", return_value=_mock_session_ok()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.get("/health")
        assert resp.status_code == 503
        data = resp.json()
        assert data["status"] == "degraded"
        assert data["scheduler"] is False
    finally:
        app.state.schedule = old_sched


def test_sync_all_returns_nonzero_when_pg_dsn_missing(monkeypatch):
    empty_cfg = SyncConfig(pg_dsn=None)
    monkeypatch.setattr(sync_all.SyncConfig, "from_env", classmethod(lambda cls: empty_cfg))
    monkeypatch.setattr(
        sync_all,
        "collect_revenue",
        lambda cfg: SyncResult(area="revenue", records={"revenue_events": []}, counts={"events": 0}, gaps=[]),
    )
    rc = sync_all.main(["--only", "revenue", "--json"])
    assert rc == 1


def test_sync_all_returns_nonzero_on_db_exception(monkeypatch):
    cfg = SyncConfig(pg_dsn="postgresql://user:pass@127.0.0.1:1/nonexistent")
    monkeypatch.setattr(sync_all.SyncConfig, "from_env", classmethod(lambda cls: cfg))
    monkeypatch.setattr(
        sync_all,
        "collect_revenue",
        lambda c: SyncResult(area="revenue", records={"revenue_events": []}, counts={"events": 0}, gaps=[]),
    )

    class _BoomWriter:
        def __init__(self, dsn):
            raise ConnectionError("db unreachable")

    monkeypatch.setattr(sync_all, "CockpitPostgresWriter", _BoomWriter)
    rc = sync_all.main(["--only", "revenue", "--json"])
    assert rc == 1


def test_dockerfile_copies_sql_directory():
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY sql/ ./sql/" in dockerfile
    assert (root / "sql" / "cockpit_schema.sql").is_file()
