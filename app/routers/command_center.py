"""Owner-only, optionally connected Kommandozentrale read APIs."""
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth import get_current_user
from app.command_center_lab import is_publishable_key, rpc_endpoint, summarize_recent_clicks

router = APIRouter(prefix="/api/command-center", tags=["command-center"])


@router.get("/profilfoto/daily")
async def profilfoto_daily(request: Request, response: Response, user=Depends(get_current_user)):
    # Default deny; the dedicated user ID is configured server-side, never in the browser.
    bearer = request.headers.get("authorization", "")
    if (
        not user or str(user.id) != os.getenv("COMMAND_CENTER_OWNER_ID", "")
        or request.headers.get("x-api-key")
        or not bearer.startswith("Bearer ") or bearer[7:].count(".") != 2
    ):
        raise HTTPException(status_code=404, detail="Nicht gefunden")
    response.headers["Cache-Control"] = "private, no-store"
    url = os.getenv("COMMAND_CENTER_LAB_SUPABASE_URL", "")
    key = os.getenv("COMMAND_CENTER_LAB_PUBLISHABLE_KEY", "")
    if not url or not is_publishable_key(key):
        return {"status": "disconnected", "value": None}
    try:
        endpoint = rpc_endpoint(url)
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            upstream = await client.post(endpoint, headers={"apikey": key}, json={"p_days": 7})
            upstream.raise_for_status()
        return summarize_recent_clicks(upstream.json())
    except (ValueError, TypeError, KeyError, httpx.HTTPError):
        return {"status": "error", "value": None}
