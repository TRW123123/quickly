"""FastAPI application and web UI."""
# // BEACON SYNC: This file handles tracking logic that Beacon mirrors.
# // Any changes to tracking behavior, event types, metadata collected, or URL structure
# // must also be reflected in the Beacon service (/beacon or the separate Beacon repo).
# // If you are an AI agent, add a TODO at the end of your response listing what needs to be updated in Beacon.

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import asyncio
import urllib.parse as _urlparse

# Configure logging so our debug messages show up
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logging.getLogger("quickly").setLevel(logging.DEBUG)

# Redact the Gmail push shared secret before uvicorn's access logger renders
# the request path (``POST /api/unibox/gmail/push?token=<secret>``).
from app.log_redaction import install_log_redaction

install_log_redaction()
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.client_ip import client_ip_from_request
from app.database import init_db, db_url
from app.settings_manager import settings
from app.routers import inbox, leads, campaigns, test_mode
from app.routers import gmail_oauth
from app.routers import office365_oauth
from app.routers import office365_webhook as office365_webhook_router
from app.routers import schedule as schedule_router
from app.routers import settings as settings_router
from app.routers import backup as backup_router
from app.routers import unibox as unibox_router
from app.routers import tracking as tracking_router
from app.routers import beacon_ingest as beacon_ingest_router
from app.routers import email_provider as email_provider_router
from app.routers import smtp as smtp_router
from app.routers import app_oauth as app_oauth_router
from app.routers import notifications as notifications_router
from app.routers import notices as notices_router
from app.routers import system_health as system_health_router
from app.routers import analytics as analytics_router
from app.routers import blocklist as blocklist_router
from app.routers import reply_inbox as reply_inbox_router
from app.routers import mobile as mobile_router
from app.routers import command_center as command_center_router
from app.routers import cockpit_api as cockpit_api_router
from app.routers import crm_leads as crm_leads_router
from app.jobs import run_send_job, run_slot_scan_job, last_send_job_run, last_send_job_sent_count, run_telemetry_heartbeat_job
from app.unibox import queue_sync_for_all_inboxes, run_unibox_sync_job
from app.push import run_mobile_push_job
from app.reply_inbox import SYNC_INTERVAL_MINUTES as REPLY_INBOX_INTERVAL_MINUTES, run_reply_inbox_sync_job
from app.crm_leads import SYNC_INTERVAL_MINUTES as CRM_LEADS_INTERVAL_MINUTES, run_crm_leads_sync_job
from app import time as time_provider
import app.scheduler as scheduler_mod


def scheduler_enabled() -> bool:
    """QUICKLY_SCHEDULER_ENABLED: unset/empty/unrecognised -> True (default)."""
    raw = os.environ.get("QUICKLY_SCHEDULER_ENABLED", "").strip().lower()
    return raw not in {"false", "0", "no", "off"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    unibox_interval_minutes = 5

    from app.database import AsyncSessionLocal
    from app.app_settings import get_gmail_sync_config
    from app.mcp_leads import leads_mcp_lifespan

    async with AsyncSessionLocal() as db:
        try:
            sync_cfg = await get_gmail_sync_config(db)
            unibox_interval_minutes = max(1, int(sync_cfg.get("sync_interval_minutes", 5)))
        except Exception:
            logging.getLogger("quickly").exception("Failed loading unibox sync config; using default interval")
            unibox_interval_minutes = 5

    if not scheduler_enabled():
        # Web-only process: the send scheduler runs in a different process/host.
        logging.getLogger("quickly").info(
            "Scheduler disabled because QUICKLY_SCHEDULER_ENABLED is false"
        )
        scheduler_mod.set_scheduler(None)
        app.state.schedule = None
        async with leads_mcp_lifespan():
            yield
        return

    async with leads_mcp_lifespan():
        # Build the job store (Postgres when available, memory for SQLite/tests)
        jobstores = scheduler_mod.build_jobstores(db_url)
        schedule = AsyncIOScheduler(
            jobstores=jobstores,
            job_defaults={"misfire_grace_time": 120, "coalesce": True, "max_instances": 1},
        )

        # Register the scheduler singleton so routers can reach it.
        scheduler_mod.set_scheduler(schedule)
        app.state.schedule = schedule

        # Maintenance jobs (not changed: these are not per-slot)
        schedule.add_job(
            run_unibox_sync_job,
            "cron",
            minute=f"*/{unibox_interval_minutes}",
            second=10,
            id="unibox_sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=120,
        )
        schedule.add_job(
            office365_webhook_router.renew_expiring_subscriptions,
            "interval",
            hours=6,
            id="office365_graph_subscription_renewal",
            replace_existing=True,
        )
        # Copies lead replies into reply_inbox for external bots (app/reply_inbox.py).
        # Read/classify only: this job never sends or answers mail.
        schedule.add_job(
            run_reply_inbox_sync_job,
            "interval",
            minutes=REPLY_INBOX_INTERVAL_MINUTES,
            id="sync_reply_inbox",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Mobile app: announce new replies via Web Push / Telegram (app/push.py).
        # Runs the same read-only reply-inbox sync first.  Never sends or answers mail.
        schedule.add_job(
            run_mobile_push_job,
            "interval",
            minutes=2,
            id="mobile_push",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Copies positive reply_inbox rows into crm_leads (app/crm_leads.py). Never sends.
        schedule.add_job(
            run_crm_leads_sync_job,
            "interval",
            minutes=CRM_LEADS_INTERVAL_MINUTES,
            id="sync_crm_leads",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Deliverability auto-stop (app/warmup.py): pauses inboxes whose
        # bounce/complaint rate is above threshold. Never sends anything.
        from app.warmup import AUTO_PAUSE_CHECK_INTERVAL_MINUTES, run_auto_pause_job

        schedule.add_job(
            run_auto_pause_job,
            "interval",
            minutes=AUTO_PAUSE_CHECK_INTERVAL_MINUTES,
            id="inbox_auto_pause",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Anonymous usage heartbeat (app/telemetry.py). Disabled by the Settings
        # toggle or QUICKLY_TELEMETRY=false; enabled by default; fails open when the hub is
        # unreachable. Fires once shortly after boot, then every 12 hours.
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz

        schedule.add_job(
            run_telemetry_heartbeat_job,
            "interval",
            hours=12,
            id="telemetry_heartbeat",
            replace_existing=True,
            max_instances=1,
            next_run_time=_dt.now(_tz.utc) + _td(seconds=45),
        )
        # Single periodic worker: every minute it looks ahead 60 seconds and spawns
        # a lightweight asyncio.Task per slot timed to its exact scheduled_date.
        # Already-overdue slots are dispatched immediately (delay=0).
        # This keeps APScheduler cost flat (1 job regardless of queue size) while
        # preserving second-level precision for each individual slot.
        schedule.add_job(
            run_slot_scan_job,
            "interval",
            minutes=1,
            id="slot_scan",
            replace_existing=True,
            max_instances=1,
        )
        schedule.start()

        from app.backup_schedule import register_scheduled_backup_from_db

        await register_scheduled_backup_from_db(schedule)

        # Perform a global recalculation on startup to ensure the queue reflects
        # any configuration changes that may have occurred while the server was down.
        async def kickoff():
            await asyncio.sleep(1)
            try:
                from app.routers.schedule import run_recalculate_all_in_new_session

                await run_recalculate_all_in_new_session()
            except Exception as e:
                logging.getLogger("quickly.routes").error(
                    "startup recalculation failed: %s", e
                )

        # Track startup tasks so we can cancel them cleanly on shutdown.
        # Without this, rapid reloads leave open DB transactions which cause
        # "unexpected EOF on client connection with an open transaction" errors.
        startup_tasks = [
            asyncio.create_task(kickoff()),
            asyncio.create_task(queue_sync_for_all_inboxes(reason="startup")),
        ]

        yield

        # Cancel any still-running startup tasks before the event loop closes.
        for task in startup_tasks:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

        if schedule.running:
            schedule.shutdown()


app = FastAPI(title="Quickly", lifespan=lifespan)

# ---------------------------------------------------------------------------
# Security middleware (CSP, HSTS, X-Frame-Options, …)
# ---------------------------------------------------------------------------
from app.security import SecurityHeadersMiddleware  # noqa: E402

app.add_middleware(SecurityHeadersMiddleware)

# ---------------------------------------------------------------------------
# CORS – configurable from environment, defaults to localhost dev setup.
# ---------------------------------------------------------------------------
import os as _os
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

_cors_origins_str = _os.getenv("CORS_ORIGINS", "http://localhost:5173")
_cors_origins = [o.strip() for o in _cors_origins_str.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    # Explicit method list; add new HTTP methods here if needed in future routes.
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-API-Key",
        "mcp-session-id",
        "mcp-protocol-version",
        "X-Beacon-Signature",
    ],
    # Restore responses set this so the SPA can reload after DB replace (cross-origin dev).
    expose_headers=["X-Quickly-Reload"],
)

# ---------------------------------------------------------------------------
# Response compression (gzip for JSON + JS/CSS bundles >= 500 bytes)
# ---------------------------------------------------------------------------
app.add_middleware(GZipMiddleware, minimum_size=500)

# ---------------------------------------------------------------------------
# Rate limiting – 200 req/min per IP by default on all routes
# ---------------------------------------------------------------------------
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded


def _get_real_ip(request: Request) -> str:
    """Rate-limit key: client IP via common proxy/CDN headers, else the socket."""
    return client_ip_from_request(request) or "unknown"


limiter = Limiter(key_func=_get_real_ip, default_limits=["200/minute"])
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ---------------------------------------------------------------------------
# Auth router (public endpoints: login, register, setup-status, restore-setup, refresh)
# ---------------------------------------------------------------------------
from app.routers import auth as auth_router
app.include_router(auth_router.router)

# ---------------------------------------------------------------------------
# App OAuth routes (public — login/signup via Google & Microsoft)
# ---------------------------------------------------------------------------
app.include_router(app_oauth_router.router)

# ---------------------------------------------------------------------------
# Protected routers – all require authentication
# ---------------------------------------------------------------------------
from app.auth import get_current_user as _auth_dep

_auth_deps = [Depends(_auth_dep)]

# Gmail / Office365 OAuth: status is public; other routes set auth per-endpoint (see routers).
# Callback routes are public – the provider's redirect carries no auth cookie.
# office365_webhook_router has a public notification endpoint called by Microsoft,
# so auth is NOT applied globally.  Management routes enforce auth individually.
# tracking_router has public endpoints (open pixel, click redirect, unsubscribe)
# so it does NOT get global auth — individual endpoints handle auth internally.

app.include_router(inbox.router, dependencies=_auth_deps)
app.include_router(leads.router, dependencies=_auth_deps)
app.include_router(campaigns.router, dependencies=_auth_deps)
app.include_router(test_mode.router, dependencies=_auth_deps)
app.include_router(gmail_oauth.router)
app.include_router(gmail_oauth.callback_router)
app.include_router(office365_oauth.router)
app.include_router(office365_oauth.callback_router)
app.include_router(office365_webhook_router.router)
app.include_router(schedule_router.router, dependencies=_auth_deps)
app.include_router(settings_router.router, dependencies=_auth_deps)
app.include_router(backup_router.router, dependencies=_auth_deps)
app.include_router(unibox_router.router, dependencies=_auth_deps)
# Gmail Pub/Sub push endpoint is called by Google (no session cookie); it
# validates its own shared token — see gmail_push_webhook.
app.include_router(unibox_router.public_router)
app.include_router(smtp_router.router, dependencies=_auth_deps)
app.include_router(tracking_router.router)
app.include_router(beacon_ingest_router.router)
app.include_router(notifications_router.router, dependencies=_auth_deps)
app.include_router(notices_router.router, dependencies=_auth_deps)
app.include_router(system_health_router.router, dependencies=_auth_deps)
app.include_router(analytics_router.router, dependencies=_auth_deps)
app.include_router(blocklist_router.router, dependencies=_auth_deps)
app.include_router(reply_inbox_router.router, dependencies=_auth_deps)
app.include_router(mobile_router.router, dependencies=_auth_deps)
app.include_router(command_center_router.router, dependencies=_auth_deps)
app.include_router(cockpit_api_router.router, dependencies=_auth_deps)
app.include_router(cockpit_api_router.public_router)
app.include_router(crm_leads_router.router, dependencies=_auth_deps)

# lightweight public utility for MX-based provider detection
app.include_router(email_provider_router.router)

# ---------------------------------------------------------------------------
# Static assets and SPA fallback
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent

class _ImmutableAssetsStaticFiles(StaticFiles):
    """StaticFiles wrapper for content-hashed Vite assets under ``/assets/*``."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


# Serve compiled frontend assets.  Mounted at /assets so API routes are never
# shadowed.  The SPA entrypoint and catch-all are handled by explicit routes
# below so that /api/* is always matched by the routers first.
app.mount(
    "/assets",
    _ImmutableAssetsStaticFiles(
        directory=str(BASE_DIR / "frontend" / "dist" / "assets"),
        check_dir=False,
    ),
    name="assets",
)

if (BASE_DIR / "static").exists():
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

@app.get("/health")
async def health(request: Request):
    """Unauthenticated liveness probe: app up + database reachable + slot_scan job active."""
    from sqlalchemy import text as _text
    from app.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(_text("SELECT 1"))
        db_ok = True
    except Exception:
        logging.getLogger("quickly").warning("health: database check failed", exc_info=True)
        db_ok = False
    schedule = getattr(request.app.state, "schedule", None)
    sched_expected = scheduler_enabled()
    sched_running = bool(schedule is not None and schedule.running)
    slot_scan_job = schedule.get_job("slot_scan") if sched_running else None
    sched_ok = (sched_running and slot_scan_job is not None) if sched_expected else True
    overall_ok = db_ok and sched_ok
    body = {
        "status": "ok" if overall_ok else "degraded",
        "database": db_ok,
        "scheduler": bool(sched_running and slot_scan_job is not None),
        "scheduler_expected": sched_expected,
        "scheduler_job": "slot_scan",
        "scheduler_job_present": slot_scan_job is not None,
    }
    return JSONResponse(body, status_code=200 if overall_ok else 503)


@app.get("/api/status")
async def api_status(request: Request, user=Depends(_auth_dep)):
    """Schedule and send-job status so you can verify the worker is running."""
    import os
    schedule = getattr(request.app.state, "schedule", None)
    job = schedule.get_job("slot_scan") if (schedule and schedule.running) else None
    next_run = job.next_run_time.isoformat() if (job and getattr(job, "next_run_time", None)) else None
    return {
        "schedule_running": schedule is not None and schedule.running and job is not None,
        "scheduler_job": "slot_scan",
        "queue_check_interval_minutes": settings.queue_check_interval_minutes,
        "last_send_job_run": (last_send_job_run.isoformat() + "Z") if last_send_job_run else None,
        "last_send_job_sent_count": last_send_job_sent_count,
        "next_send_job_run": next_run,
        # include a server timestamp so the frontend can display true server time
        # (useful during development when the UI and backend may be running on
        # different machines or when the clock is offset via time_offset_days).
        # The 'Z' suffix lets browsers treat the value as UTC automatically.
        "server_time": time_provider.now().isoformat() + "Z",
        "test_mode": settings.test_mode,
        "app_mode": os.environ.get("QUICKLY_MODE", "development").lower(),
    }


@app.get("/darkmode-init.js")
async def darkmode_init_js():
    return FileResponse(
        str(BASE_DIR / "frontend" / "dist" / "darkmode-init.js"),
        media_type="application/javascript",
    )


# ── PWA / Android app files ─────────────────────────────────────────────────
# The service worker and manifest must live at fixed root paths.  Only this
# whitelist is served, so the SPA catch-all never answers them with index.html.
_PWA_FILES = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json", "no-cache"),
    "/sw.js": ("sw.js", "application/javascript", "no-cache"),
}


def _pwa_file_response(name: str, media_type: str, cache: str):
    path = BASE_DIR / "frontend" / "dist" / name
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(str(path), media_type=media_type, headers={"Cache-Control": cache})


def _register_pwa_routes() -> None:
    for url, (name, media_type, cache) in _PWA_FILES.items():
        async def _handler(_name=name, _mt=media_type, _cache=cache):
            return _pwa_file_response(_name, _mt, _cache)

        app.add_api_route(url, _handler, methods=["GET"], include_in_schema=False)


_register_pwa_routes()


@app.get("/.well-known/assetlinks.json", include_in_schema=False)
async def android_assetlinks():
    """Digital Asset Links: lets the Android app (Trusted Web Activity) open this site
    without a browser address bar.  Needs ANDROID_PACKAGE_NAME and ANDROID_CERT_SHA256
    (the signing certificate of the APK); empty list otherwise."""
    package = _os.getenv("ANDROID_PACKAGE_NAME", "").strip()
    prints = [p.strip() for p in _os.getenv("ANDROID_CERT_SHA256", "").split(",") if p.strip()]
    body = []
    if package and prints:
        body.append({
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": package, "sha256_cert_fingerprints": prints},
        })
    return JSONResponse(body, headers={"Cache-Control": "no-cache"})


@app.get("/icons/{icon_name}", include_in_schema=False)
async def pwa_icon(icon_name: str):
    if not _re_icon.fullmatch(icon_name):
        raise HTTPException(status_code=404)
    return _pwa_file_response(f"icons/{icon_name}", "image/png", "public, max-age=86400")


_NO_STORE_HEADERS = {"Cache-Control": "no-cache, no-store, must-revalidate"}


@app.get("/", response_class=FileResponse)
async def index(request: Request):
    # ── Custom tracking domain guard (same logic as the SPA catch-all) ────
    host = request.headers.get("host", "").split(":")[0]
    own_host = (
        _urlparse.urlparse(settings.base_url).netloc.split(":")[0]
        if settings.base_url
        else ""
    )
    if host and own_host and host != own_host:
        from app.database import AsyncSessionLocal
        from app.models import Inbox
        from sqlalchemy import select as _select
        async with AsyncSessionLocal() as _db:
            _res = await _db.execute(_select(Inbox).where(Inbox.tracking_domain == host))
            if _res.scalar_one_or_none() is not None:
                return JSONResponse({"ts": None, "ref": 0}, status_code=200)
    return FileResponse(
        str(BASE_DIR / "frontend" / "dist" / "index.html"),
        headers=_NO_STORE_HEADERS,
    )


import re as _re

_re_icon = _re.compile(r"[a-z0-9_-]+\.png")

# Reject any path that looks like a probe for sensitive files or a traversal.
# This ensures scanners get 404 instead of the SPA shell (200), which would
# falsely signal that a resource exists.
_SENSITIVE_PATH_RE = _re.compile(
    r"(\.\.|%2e%2e|%252e|%5c|%255c)"  # path traversal variants
    r"|/\.(env|git|aws|ssh|htaccess|htpasswd|dockerenv|npmrc|yarnrc|svn)"  # dot-files
    r"|(credentials|id_rsa|authorized_keys|passwd|shadow|\.pem|\.key|\.pfx|\.p12)"  # secrets
    r"|(wp-config|php\.ini|web\.config|server\.xml|\.DS_Store)"  # CMS / server configs
    r"|(info\.php|phpinfo|\.well-known/acme-challenge)",  # common scanner probes
    _re.IGNORECASE,
)


@app.get("/{full_path:path}", response_class=FileResponse)
async def spa(request: Request, full_path: str):
    # ── Custom tracking domain guard ─────────────────────────────────────────
    # Requests arriving on a custom tracking domain (CNAME'd to this server)
    # should only ever hit the known tracking routes (/o/, /c/, /u/, …).
    # Any other path is silently answered with a deliberately vague JSON so
    # a recipient who stumbles on the URL cannot tell what the server is.
    host = request.headers.get("host", "").split(":")[0]
    own_host = (
        _urlparse.urlparse(settings.base_url).netloc.split(":")[0]
        if settings.base_url
        else ""
    )
    if host and own_host and host != own_host:
        from app.database import AsyncSessionLocal
        from app.models import Inbox
        from sqlalchemy import select as _select
        async with AsyncSessionLocal() as _db:
            _res = await _db.execute(_select(Inbox).where(Inbox.tracking_domain == host))
            if _res.scalar_one_or_none() is not None:
                return JSONResponse({"ts": None, "ref": 0}, status_code=200)

    # ── Sensitive-path / path-traversal guard ─────────────────────────────────
    # Decode percent-encoding before pattern matching so %2e%2e == ..
    decoded_path = _urlparse.unquote(request.url.path)
    if _SENSITIVE_PATH_RE.search(decoded_path) or _SENSITIVE_PATH_RE.search(request.url.path):
        raise HTTPException(status_code=404)

    # ── Normal SPA / API routing ─────────────────────────────────────────────
    # Guard: let the normal routing machinery handle API / asset requests.
    if (
        request.url.path.startswith("/api")
        or request.url.path.startswith("/assets")
        or request.url.path.startswith("/oauth")
        or request.url.path.startswith("/o/")
        or request.url.path.startswith("/c/")
    ):
        raise HTTPException(status_code=404)
    return FileResponse(
        str(BASE_DIR / "frontend" / "dist" / "index.html"),
        headers=_NO_STORE_HEADERS,
    )


def _register_mcp_http_routes() -> None:
    """Wire /api/mcp without Starlette Mount — Mount only matches /api/mcp/<extra>, not /api/mcp."""
    from starlette.routing import Route

    from app.mcp_leads import leads_mcp_http_asgi

    routes = app.router.routes
    for i, r in enumerate(routes):
        if getattr(r, "path", None) == "/{full_path:path}":
            routes.insert(i, Route("/api/mcp/{path:path}", endpoint=leads_mcp_http_asgi))
            routes.insert(i, Route("/api/mcp", endpoint=leads_mcp_http_asgi))
            return
    raise RuntimeError("Could not find SPA catch-all route to insert MCP routes before")


_register_mcp_http_routes()

