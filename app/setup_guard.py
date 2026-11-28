"""One-time bootstrap guard for the first admin and pre-setup restore.

While no user exists, registration and backup restore would otherwise be
public. Both require ``QUICKLY_SETUP_TOKEN`` (header ``X-Quickly-Setup-Token``)
and hold a lock so two concurrent requests cannot both become the first admin.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("quickly.setup")

SETUP_TOKEN_HEADER = "x-quickly-setup-token"
# Stable advisory-lock key. Released when the transaction commits or rolls back.
_SETUP_ADVISORY_LOCK_KEY = 8724311
_process_lock = asyncio.Lock()


def setup_token_configured() -> bool:
    return bool(os.getenv("QUICKLY_SETUP_TOKEN", "").strip())


def assert_setup_token(presented: str | None) -> None:
    """Reject the request unless *presented* matches ``QUICKLY_SETUP_TOKEN``."""
    expected = os.getenv("QUICKLY_SETUP_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Setup is disabled until QUICKLY_SETUP_TOKEN is set on the server.",
        )
    got = (presented or "").strip()
    if not got or not hmac.compare_digest(got.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="Invalid setup token")


def presented_setup_token(headers) -> str | None:
    if headers is None:
        return None
    return headers.get(SETUP_TOKEN_HEADER)


async def acquire_setup_lock(db: AsyncSession) -> None:
    """Serialize first-admin creation for this transaction.

    PostgreSQL holds ``pg_advisory_xact_lock`` until commit or rollback.
    Other databases rely on the process-wide asyncio lock the caller holds
    around the same critical section (SQLite tests, single worker).
    """
    bind = db.get_bind()
    dialect = bind.dialect.name if bind is not None else ""
    if dialect == "postgresql":
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:k)"),
            {"k": _SETUP_ADVISORY_LOCK_KEY},
        )


def setup_process_lock() -> asyncio.Lock:
    return _process_lock
