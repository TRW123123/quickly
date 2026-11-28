"""Redact secrets from log output.

The Gmail Pub/Sub push endpoint authenticates callers with a shared secret in
the query string (``POST /api/unibox/gmail/push?token=<secret>``).  uvicorn's
access logger renders the *full* request path, so without this filter the
secret ends up in plain text in the access log of every deployment.

Only the ``token`` query parameter is rewritten; everything else in the record
is left byte-for-byte intact so the filter stays narrow and predictable.
"""
from __future__ import annotations

import logging
import re

__all__ = [
    "redact_token_in_path",
    "redact_secrets",
    "TokenRedactionFilter",
    "install_log_redaction",
]

#: Marker substituted for a secret value.
REDACTED = "REDACTED"

# Matches ``token=<value>`` anywhere in a request path, stopping at the next
# query separator (``&``), fragment (``#``) or whitespace.
_TOKEN_RE = re.compile(r"(?i)\btoken=[^&\s#\"']*")
# Capability URLs: /o/<id>, /c/<token>, /u/<token>
_PATH_SECRET_RE = re.compile(r"(?i)(/(?:o|c|u)/)[^/?\s#\"']+")
_BEARER_RE = re.compile(r"(?i)(authorization:\s*bearer\s+)\S+")
_KV_RE = re.compile(
    r"(?i)\b(access_token|refresh_token|client_secret|password|api_key)(=|:)\s*[^\s&,;\"']+"
)


def redact_secrets(value: str) -> str:
    """Redact query tokens, tracking-path secrets, bearer headers, and token fields."""
    value = _TOKEN_RE.sub(f"token={REDACTED}", value)
    value = _PATH_SECRET_RE.sub(rf"\1{REDACTED}", value)
    value = _BEARER_RE.sub(rf"\1{REDACTED}", value)
    value = _KV_RE.sub(rf"\1\2{REDACTED}", value)
    return value


def redact_token_in_path(value: str) -> str:
    """Return *value* with secret query values and capability paths redacted.

    >>> redact_token_in_path('/api/unibox/gmail/push?token=s3cret')
    '/api/unibox/gmail/push?token=REDACTED'
    >>> redact_token_in_path('/api/unibox/gmail/push?token=s&x=1')
    '/api/unibox/gmail/push?token=REDACTED&x=1'
    """
    return redact_secrets(value)


class TokenRedactionFilter(logging.Filter):
    """logging filter that redacts ``token=…`` in uvicorn access records.

    uvicorn's ``AccessFormatter.formatMessage`` unpacks ``record.args`` as
    ``(client_addr, method, full_path, http_version, status_code)``, so the
    secret lives in ``args[2]``.  For any other record that carries string
    arguments we redact each of them, which keeps non-uvicorn loggers that log
    a URL safe too without touching message templates.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            args = record.args
            if isinstance(args, tuple):
                if any(isinstance(a, str) and _looks_sensitive(a) for a in args):
                    record.args = tuple(
                        redact_secrets(a) if isinstance(a, str) else a
                        for a in args
                    )
            elif isinstance(args, dict):
                if any(isinstance(v, str) and _looks_sensitive(v) for v in args.values()):
                    record.args = {
                        k: (redact_secrets(v) if isinstance(v, str) else v)
                        for k, v in args.items()
                    }
            elif isinstance(args, str) and _looks_sensitive(args):
                record.args = redact_secrets(args)
            if isinstance(record.msg, str) and _looks_sensitive(record.msg):
                record.msg = redact_secrets(record.msg)
        except Exception:  # pragma: no cover - a filter must never break logging
            return True
        return True


def _looks_sensitive(value: str) -> bool:
    lowered = value.lower()
    return (
        "token=" in lowered
        or "/o/" in lowered
        or "/c/" in lowered
        or "/u/" in lowered
        or "authorization:" in lowered
        or "access_token" in lowered
        or "refresh_token" in lowered
    )


def install_log_redaction() -> TokenRedactionFilter:
    """Attach :class:`TokenRedactionFilter` to access and application loggers.

    Idempotent: repeated calls (e.g. after a dev-server reload) do not stack
    filters.  Should be called as early as possible during app startup, before
    uvicorn configures its own logging if possible.
    """
    names = ("uvicorn.access", "uvicorn", "quickly")
    existing = None
    for name in names:
        for current in logging.getLogger(name).filters:
            if isinstance(current, TokenRedactionFilter):
                existing = current
                break
        if existing is not None:
            break
    log_filter = existing or TokenRedactionFilter()
    for name in names:
        target = logging.getLogger(name)
        if any(isinstance(current, TokenRedactionFilter) for current in target.filters):
            continue
        target.addFilter(log_filter)
    return log_filter
