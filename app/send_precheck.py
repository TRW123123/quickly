"""Address pre-check right before a send, and for already imported leads.

Builds on the free check in ``app/email_check.py`` (syntax, MX/A with a per-domain
DNS cache, disposable, typo, role) and decides what the sender does:

* ``invalid``  -> never sent (syntax/IDN, NXDOMAIN/Null-MX, disposable domain,
  typo domain, or hard-blocked noreply/postmaster/abuse/mailer-daemon role).
  The enrollment is marked ``sending_paused`` (the repo's existing "do not send"
  flag; slots are dropped, nothing is deleted) and the lead keeps
  ``email_check_status/reason`` so the UI shows why.
* ``risky`` / ``catch_all`` -> sent by default.  With setting
  ``email_precheck_risky_policy = skip`` they are skipped like ``invalid``.
* ``unknown`` (DNS timeout / SERVFAIL) -> always sent, never marked invalid.
* Any exception inside the check -> sent (fail open).  A broken check must not
  stop campaigns.

The blocklist (hard bounce = never again, all campaigns) is checked separately by
the sender before this and stays authoritative.  Nothing here sends mail, opens a
mail-server connection or deletes data.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from app import time as time_provider
from app.email_check import (
    RISKY_STATUSES,
    STATUS_CATCH_ALL,
    STATUS_INVALID,
    STATUS_VALID,
    EmailCheckResult,
    apply_to_lead,
    check_email,
)

log = logging.getLogger("quickly.send_precheck")

# Do not rewrite an unchanged result on every send; refresh the timestamp daily.
_REFRESH_AFTER = timedelta(hours=24)


def overlay_known_catch_all(lead: Any, result: EmailCheckResult) -> EmailCheckResult:
    """Mark a ``valid`` result ``catch_all`` when an external verification said so.

    The free check cannot detect catch-all domains (that needs an SMTP probe).  The
    optional paid verification stores ``email_verification_status = catch_all``; we
    reuse it.  Never overrides ``invalid``.
    """
    if (
        result.status == STATUS_VALID
        and getattr(lead, "email_verification_status", None) == STATUS_CATCH_ALL
    ):
        return EmailCheckResult(
            result.email, STATUS_CATCH_ALL, list(result.flags),
            "catch-all domain (external verification)", result.suggestion,
        )
    return result


def decide(status: str | None, risky_policy: str) -> tuple[bool, str]:
    """``(skip, why)`` for a check status under the risky policy."""
    if status == STATUS_INVALID:
        return True, "invalid"
    if status in RISKY_STATUSES and risky_policy == "skip":
        return True, "risky (policy: skip)"
    return False, ""


def _changed(lead: Any, result: EmailCheckResult) -> bool:
    flags = ",".join(result.flags) if result.flags else None
    checked = getattr(lead, "email_checked_at", None)
    return (
        getattr(lead, "email_check_status", None) != result.status
        or getattr(lead, "email_check_flags", None) != flags
        or (getattr(lead, "email_check_reason", None) or "") != (result.reason or "")[:255]
        or checked is None
        or time_provider.utcnow() - checked > _REFRESH_AFTER
    )


async def _lab_skip(lead: Any) -> tuple[bool, str]:
    """Opt-in ``mail-deliverability-lab`` (cold_b2b): only its ``DROP`` skips a lead."""
    from app import deliverability_lab as lab

    if not lab.lab_enabled():
        return False, ""
    import asyncio

    res = await asyncio.to_thread(lab.check_recipient, lead.email, str(getattr(lead, "id", "1")))
    if res.blocks:
        return True, "lab:" + ",".join(res.reasons or [res.action])
    return False, ""


async def precheck_for_send(session: Any, cl: Any, lead: Any) -> tuple[bool, str]:
    """Check ``lead`` right before sending.  Returns ``(skip, why)``.

    On skip the enrollment ``cl`` is marked ``sending_paused`` (caller drops the
    slots and commits).  Never raises: any failure means "send".
    """
    try:
        from app.app_settings import get_email_precheck_risky_policy

        result = overlay_known_catch_all(lead, await check_email(lead.email))
        if _changed(lead, result):
            apply_to_lead(lead, result)
        policy = await get_email_precheck_risky_policy(session)
        skip, why = decide(result.status, policy)
        if not skip:
            skip, why = await _lab_skip(lead)
        if skip:
            cl.sending_paused = True
            log.info(
                "Pre-send check: lead_id=%s (%s) %s (%s) – skipping campaign_lead %s",
                lead.id, lead.email, why, result.reason, getattr(cl, "id", None),
            )
        return skip, why
    except Exception as exc:  # noqa: BLE001 - fail open: a broken check must not stop sends
        log.warning("Pre-send check failed for lead %s, sending anyway: %s", getattr(lead, "id", None), exc)
        return False, ""
