"""Owner-only, optionally connected Kommandozentrale read APIs."""
import os
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials

from app.auth import get_current_user, resolve_current_user
from app.database import get_db
from app.settings_manager import settings
from app.time import offset_days
from app.command_center_quickly import campaign_allowlist, dispatch_series, dispatch_statement, utc_window
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from app.command_center_crm import crm_summary_endpoint, parse_crm_snapshot
from app.command_center_lab import (
    LAB_RPC_LOOKBACK_DAYS, LAB_RPC_ROW_CAP, is_publishable_key, require_complete_lab_page,
    rpc_endpoint, summarize_recent_clicks,
)

router = APIRouter(prefix="/api/command-center", tags=["command-center"])


def require_owner(request: Request, response: Response, user):
    # Default deny; the dedicated user ID is configured server-side, never in the browser.
    bearer = request.headers.get("authorization", "")
    if (
        not user or str(user.id) != os.getenv("COMMAND_CENTER_OWNER_ID", "")
        or request.headers.get("x-api-key")
        or not bearer.startswith("Bearer ") or bearer[7:].count(".") != 2
    ):
        raise HTTPException(status_code=404, detail="Nicht gefunden")
    response.headers["Cache-Control"] = "private, no-store"


@router.get("/access")
async def command_center_access(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Determine visibility using only a verified current owner JWT; no source read."""
    no_store = {"Cache-Control": "private, no-store"}
    bearer = request.headers.get("authorization", "")
    if request.headers.get("x-api-key"):
        raise HTTPException(404, "Nicht gefunden", headers=no_store)
    if not bearer.startswith("Bearer ") or bearer[7:].count(".") != 2:
        raise HTTPException(401, "Not authenticated", headers=no_store)
    try:
        # Never pass an API key/cookie fallback to the general resolver.
        user = await resolve_current_user(
            request, db, HTTPAuthorizationCredentials(scheme="Bearer", credentials=bearer[7:])
        )
        require_owner(request, response, user)
    except HTTPException as error:
        raise HTTPException(error.status_code, error.detail, headers=no_store) from None
    return {"allowed": True}


@router.get("/profilfoto/daily")
async def profilfoto_daily(request: Request, response: Response, user=Depends(get_current_user)):
    require_owner(request, response, user)
    url = os.getenv("COMMAND_CENTER_LAB_SUPABASE_URL", "")
    key = os.getenv("COMMAND_CENTER_LAB_PUBLISHABLE_KEY", "")
    if not url or not is_publishable_key(key):
        return {"status": "disconnected", "value": None}
    try:
        # Capture the calendar window before the RPC, even across midnight.
        as_of = datetime.now(timezone.utc)
        endpoint = rpc_endpoint(url)
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            upstream = await client.post(
                endpoint,
                headers={"apikey": key, "Prefer": "count=exact"},
                params={"limit": LAB_RPC_ROW_CAP + 1},
                json={"p_days": LAB_RPC_LOOKBACK_DAYS},
            )
            upstream.raise_for_status()
        rows = upstream.json()
        require_complete_lab_page(rows, upstream.headers.get("Content-Range"))
        return summarize_recent_clicks(rows, as_of)
    except (ValueError, TypeError, KeyError, httpx.HTTPError):
        return {"status": "error", "value": None}

@router.get("/quickly/dispatches")
async def quickly_dispatches(
    request: Request,
    response: Response,
    hours: int = Query(6),
    user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    require_owner(request, response, user)
    try:
        start, end = utc_window(hours)
    except ValueError:
        raise HTTPException(status_code=422, detail="Zeitraum: 4 oder 6 Stunden") from None
    ids = campaign_allowlist(os.getenv("COMMAND_CENTER_QUICKLY_CAMPAIGN_IDS", ""))
    if not ids:
        return {"status": "disconnected", "value": None}
    if settings.test_mode or offset_days() != 0:
        return {"status": "partial", "value": None}
    try:
        covered, dispatches, *counts = (await db.execute(dispatch_statement(ids, start, end))).one()
        if covered != len(ids):
            return {"status": "partial", "value": None}
        hourly = dispatch_series(start, end, dispatches, counts)
    except (SQLAlchemyError, ValueError, TypeError):
        return {"status": "error", "value": None}
    return {
        "status": "fresh", "value": dispatches, "hours": hours,
        "start": start.isoformat() + "Z", "end": end.isoformat() + "Z",
        "series": {"dispatches": hourly},
    }


@router.get("/crm/snapshot")
async def crm_snapshot(request: Request, response: Response, user=Depends(get_current_user)):
    """Current CRM workspace status totals, never activity within the 4h/6h filter."""
    require_owner(request, response, user)
    url = os.getenv("COMMAND_CENTER_CRM_SUPABASE_URL", "")
    key = os.getenv("COMMAND_CENTER_CRM_PUBLISHABLE_KEY", "")
    if not url or not is_publishable_key(key):
        return {"status": "disconnected", "scope": "snapshot", "metrics": None}
    try:
        endpoint = crm_summary_endpoint(url)
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            upstream = await client.post(endpoint, headers={"apikey": key}, json={})
            if upstream.status_code != 200:
                raise ValueError("Incomplete CRM snapshot response")
        return parse_crm_snapshot(upstream.json())
    except (ValueError, KeyError, TypeError, httpx.HTTPError):
        return {"status": "error", "scope": "snapshot", "metrics": None}
