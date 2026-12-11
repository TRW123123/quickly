"""Web Push and Telegram notifications for new lead replies (mobile app).

SAFETY: this module only announces replies.  It never sends, answers or
queues an email, and must not import ``app.sender`` / ``app.jobs`` (enforced
by ``tests/test_mobile_push.py``).

Configuration (environment, never committed):
  VAPID_PRIVATE_KEY   private key: PEM text, a path to a PEM file, or the
                      urlsafe-base64 raw key printed by ``scripts/generate_vapid_keys.py``
  VAPID_PUBLIC_KEY    urlsafe-base64 public key (also served to the browser)
  VAPID_SUBJECT       ``mailto:you@example.com`` (contact for the push service)
  TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID   optional fallback channel

Trigger: ``notify_new_replies`` runs after the reply-inbox sync.  A row is
*claimed* (``reply_inbox.push_notified_at``) before sending, so a reply is
announced at most once even when two jobs overlap.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import app_settings
from app import database as _database
from app import time as time_provider
from app.models import Campaign, PushSubscription, ReplyInbox

log = logging.getLogger("quickly.push")

# Settings (app_setting keys)
KEY_ENABLED = "mobile_push_enabled"            # default on
KEY_INCLUDE_AUTO = "mobile_push_include_auto"  # default off: no bounces / auto-replies
KEY_TELEGRAM = "mobile_push_telegram"          # default off

MAX_AGE = timedelta(hours=48)   # never announce replies older than this
MAX_INDIVIDUAL = 5              # more new replies in one run are summarised
APP_PATH = "/m"                 # mobile UI base path


def _truthy(raw: str | None, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


async def get_push_settings(db: AsyncSession) -> dict[str, bool]:
    return {
        "enabled": _truthy(await app_settings.get_setting(db, KEY_ENABLED), True),
        "include_auto": _truthy(await app_settings.get_setting(db, KEY_INCLUDE_AUTO), False),
        "telegram": _truthy(await app_settings.get_setting(db, KEY_TELEGRAM), False),
    }


async def save_push_settings(db: AsyncSession, values: dict[str, bool]) -> dict[str, bool]:
    keys = {"enabled": KEY_ENABLED, "include_auto": KEY_INCLUDE_AUTO, "telegram": KEY_TELEGRAM}
    for name, key in keys.items():
        if name in values and values[name] is not None:
            await app_settings.put_setting(db, key, "true" if values[name] else "false")
    return await get_push_settings(db)


# ── VAPID ────────────────────────────────────────────────────────────────────

def vapid_public_key() -> str:
    return os.getenv("VAPID_PUBLIC_KEY", "").strip()


def vapid_private_key() -> str:
    """Return the private key in a form pywebpush accepts (PEM text or raw b64)."""
    raw = os.getenv("VAPID_PRIVATE_KEY", "").strip()
    if raw and "\n" not in raw and not raw.startswith("-----") and os.path.isfile(raw):
        with open(raw, "r", encoding="utf-8") as fh:
            return fh.read()
    return raw.replace("\\n", "\n")


def vapid_subject() -> str:
    return os.getenv("VAPID_SUBJECT", "").strip() or "mailto:admin@localhost"


def push_configured() -> bool:
    return bool(vapid_public_key() and vapid_private_key())


def telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and os.getenv("TELEGRAM_CHAT_ID", "").strip())


# ── payload ──────────────────────────────────────────────────────────────────

def first_line(text: str, limit: int = 140) -> str:
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if line:
            return line if len(line) <= limit else line[: limit - 1] + "…"
    return ""


def build_payload(row: ReplyInbox, campaign_name: str | None) -> dict[str, Any]:
    who = (row.from_name or "").strip() or (row.company or "").strip() or (row.from_email or "").strip() or "Neue Antwort"
    parts = []
    if campaign_name:
        parts.append(f"Kampagne: {campaign_name}")
    line = first_line(row.snippet or "")
    if line:
        parts.append(line)
    return {
        "title": who,
        "body": "\n".join(parts) or (row.subject or "Neue Antwort"),
        "url": f"{APP_PATH}/replies/{row.id}",
        "tag": f"reply-{row.id}",
        "reply_inbox_id": row.id,
    }


# ── sending ──────────────────────────────────────────────────────────────────

def _send_one_blocking(sub: dict[str, str], payload: dict[str, Any]) -> tuple[bool, int | None, str]:
    """Blocking pywebpush call.  Returns (ok, http_status, error_text)."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=vapid_private_key(),
            vapid_claims={"sub": vapid_subject()},
            ttl=60 * 60 * 24,
        )
        return True, None, ""
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return False, status, str(exc)[:500]
    except Exception as exc:  # network, bad key, …
        return False, None, f"{type(exc).__name__}: {exc}"[:500]


async def send_web_push(db: AsyncSession, payload: dict[str, Any], user_id: int | None = None) -> dict[str, int]:
    """Send ``payload`` to every stored subscription.  Dead ones (404/410) are removed."""
    result = {"sent": 0, "failed": 0, "removed": 0}
    if not push_configured():
        return result
    stmt = select(PushSubscription)
    if user_id is not None:
        stmt = stmt.where(PushSubscription.user_id == user_id)
    subs = list((await db.execute(stmt)).scalars())
    for sub in subs:
        ok, status, err = await asyncio.to_thread(
            _send_one_blocking,
            {"endpoint": sub.endpoint, "p256dh": sub.p256dh, "auth": sub.auth},
            payload,
        )
        if ok:
            sub.last_success_at = time_provider.utcnow()
            sub.last_error = None
            result["sent"] += 1
        elif status in (404, 410):
            await db.delete(sub)
            result["removed"] += 1
        else:
            sub.last_error = err
            result["failed"] += 1
            log.warning("web push failed (sub %s, status %s): %s", sub.id, status, err[:200])
    await db.commit()
    return result


async def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": text[:3500], "disable_web_page_preview": True},
            )
        if res.status_code != 200:
            # Never log the URL (it contains the token).
            log.warning("telegram push failed: HTTP %s", res.status_code)
            return False
        return True
    except Exception as exc:
        log.warning("telegram push failed: %s", type(exc).__name__)
        return False


# ── trigger ──────────────────────────────────────────────────────────────────

async def notify_new_replies(db: AsyncSession) -> dict[str, int]:
    """Announce reply_inbox rows that were not announced yet.  Never sends mail."""
    stats = {"claimed": 0, "skipped": 0, "pushed": 0}
    cfg = await get_push_settings(db)
    if not cfg["enabled"]:
        return stats
    use_web = push_configured()
    use_tg = cfg["telegram"] and telegram_configured()
    if not use_web and not use_tg:
        return stats

    now = time_provider.utcnow()
    rows = list(
        (
            await db.execute(
                select(ReplyInbox)
                .where(ReplyInbox.push_notified_at.is_(None))
                .order_by(ReplyInbox.id.asc())
                .limit(200)
            )
        ).scalars()
    )
    to_send: list[ReplyInbox] = []
    for row in rows:
        too_old = row.created_at is not None and now - row.created_at > MAX_AGE
        automatic = row.status == "auto" or row.classification in ("bounce", "out_of_office", "auto_reply")
        handled = row.status in ("erledigt", "gesehen")
        mute = too_old or handled or (automatic and not cfg["include_auto"])
        if mute and automatic and not too_old and not handled and row.created_at is not None \
                and now - row.created_at < timedelta(hours=1):
            # A heuristic "automatic" verdict can still flip when Quickly's own
            # classification arrives; stay unclaimed for the first hour.
            continue
        claim = await db.execute(
            update(ReplyInbox)
            .where(ReplyInbox.id == row.id, ReplyInbox.push_notified_at.is_(None))
            .values(push_notified_at=now)
        )
        if not claim.rowcount:
            continue  # another job claimed it
        if mute:
            stats["skipped"] += 1
        else:
            to_send.append(row)
            stats["claimed"] += 1
    await db.commit()  # claims are final before anything is sent (at most once)

    if not to_send:
        return stats

    names = {
        c.id: c.name
        for c in (
            await db.execute(select(Campaign).where(Campaign.id.in_({r.campaign_id for r in to_send})))
        ).scalars()
    }
    payloads = [build_payload(r, names.get(r.campaign_id)) for r in to_send[:MAX_INDIVIDUAL]]
    extra = len(to_send) - MAX_INDIVIDUAL
    if extra > 0:
        payloads.append({
            "title": f"{extra} weitere neue Antworten",
            "body": "Tippen, um die Liste zu öffnen.",
            "url": f"{APP_PATH}/replies",
            "tag": "reply-summary",
        })
    for payload in payloads:
        if use_web:
            await send_web_push(db, payload)
        if use_tg:
            await send_telegram(f"{payload['title']}\n{payload['body']}")
        stats["pushed"] += 1
    return stats


async def run_mobile_push_job() -> None:
    """APScheduler entry point: sync the reply inbox (read-only), then announce new replies."""
    try:
        from app.reply_inbox import sync_reply_inbox

        async with _database.AsyncSessionLocal() as db:
            await sync_reply_inbox(db)
        async with _database.AsyncSessionLocal() as db:
            stats = await notify_new_replies(db)
        if stats["claimed"] or stats["skipped"]:
            log.info("mobile push: %s", stats)
    except Exception:
        log.exception("mobile push job failed")
