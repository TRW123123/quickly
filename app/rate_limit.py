"""Shared SlowAPI limiter.

Disabled when ``QUICKLY_RATE_LIMIT`` is ``0`` / ``false`` / ``off`` so the test
suite can import the app without tripping the global 200/minute ceiling.
Production leaves the variable unset, so limits stay on.
"""
from __future__ import annotations

import os

from slowapi import Limiter
from starlette.requests import Request

from app.client_ip import client_ip_from_request


def _rate_limit_enabled() -> bool:
    raw = os.getenv("QUICKLY_RATE_LIMIT", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def rate_limit_key(request: Request) -> str:
    return client_ip_from_request(request) or "unknown"


limiter = Limiter(
    key_func=rate_limit_key,
    default_limits=["200/minute"],
    enabled=_rate_limit_enabled(),
    headers_enabled=True,
)
