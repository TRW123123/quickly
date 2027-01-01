"""Extended Cockpit API endpoints under `/api/mobile/hub/*`.

Implements the shared `ki.karte`-style funnel JSON contract across all 5
Cockpit areas (`outreach`, `seo`, `retention`, `crm_revenue`, `funnels`) plus
the consolidated `/gaps` endpoint.

Authentication is identical to `command_center.py` (`Depends(get_current_user)`).
Existing `/overview`, `/crm`, `/crm/action`, `/crm/from-reply/{reply_id}`, and
`/numbers` routes remain untouched in `app/routers/command_center.py`.
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.services.cockpit_service import (
    CashPeriod,
    CockpitPeriod,
    GehirnPersistenceError,
    add_gehirn_timeline_entry,
    get_cash_summary_cockpit,
    get_crm_revenue_cockpit,
    get_funnels_cockpit,
    get_gaps_cockpit,
    get_gehirn_cockpit,
    get_outreach_cockpit,
    get_retention_channels,
    get_retention_cockpit,
    get_retention_thumbnail,
    get_seo_cockpit,
)
from app.services.store_kpi_service import get_store_cockpit

router = APIRouter(prefix="/api/mobile/hub", tags=["mobile-hub-cockpit"])
public_router = APIRouter(prefix="/api/mobile/hub", tags=["mobile-hub-cockpit-public"])


@router.get("/outreach")
async def hub_outreach(
    period: CockpitPeriod = Query(default="30d"),
    channel: str = Query(default="all", min_length=1, max_length=64),
    campaign_id: Optional[int] = Query(default=None, ge=1),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Outreach funnel, campaign/channel breakdown, inbox-health & reply alerts."""
    return await get_outreach_cockpit(
        db,
        period=period,
        channel=channel,
        campaign_id=campaign_id,
    )


@router.get("/apps")
async def hub_apps(
    period: CockpitPeriod = Query(default="30d"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """App-Kennzahlen aus Google Play und App Store (Downloads, Umsatz, Versionen, Rezensionen)."""
    return await get_store_cockpit(db, period=period)


@router.get("/seo")
async def hub_seo(
    period: CockpitPeriod = Query(default="30d"),
    domain: str = Query(default="all", min_length=1, max_length=128),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """SEO & GEO funnel, per-domain breakdown (winners/losers, pages_built)."""
    return await get_seo_cockpit(db, period=period, domain=domain)


@router.get("/retention/channels")
async def hub_retention_channels(
    period: CockpitPeriod = Query(default="30d"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Per-brand channel overview for the 2-step Channel -> Reel picker."""
    return await get_retention_channels(db, period=period)


@router.get("/retention")
async def hub_retention(
    period: CockpitPeriod = Query(default="30d"),
    brand: str = Query(default="all", min_length=1, max_length=128),
    platform: str = Query(default="all", min_length=1, max_length=64),
    piece_key: Optional[str] = Query(default=None, max_length=128),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Short-form retention funnel, normalized 20-point curves, and reel breakdown."""
    return await get_retention_cockpit(
        db,
        period=period,
        brand=brand,
        platform=platform,
        piece_key=piece_key,
    )


@router.get("/crm-revenue")
async def hub_crm_revenue(
    period: CockpitPeriod = Query(default="30d"),
    segment: str = Query(default="all", min_length=1, max_length=64),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """CRM pipeline, claw.angebote, paid revenue, app downloads, and due follow-ups."""
    return await get_crm_revenue_cockpit(db, period=period, segment=segment)


@router.get("/funnels")
async def hub_funnels(
    period: CockpitPeriod = Query(default="30d"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """ki.karte 11-stage cohort funnel + profilfoto-ki.de product funnel + UTM clicks."""
    return await get_funnels_cockpit(db, period=period)


@router.get("/gaps")
async def hub_gaps(
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Consolidated live data-gaps list across all cockpit areas."""
    return await get_gaps_cockpit(db)


@router.get("/cash-summary")
async def hub_cash_summary(
    period: CashPeriod = Query(default="14d"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """5-Number Cash Header + 3 Spur-Ampeln + honest cash gaps for `/m/zahlen`."""
    return await get_cash_summary_cockpit(db, period=period)


class GehirnTimelineCreate(BaseModel):
    projekt_id: str = Field(..., min_length=1, max_length=32)
    datum: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    typ: Literal[
        "SWARM", "MD", "STRATEGIE", "AUDIT", "DECISION", "RELEASE", "MILESTONE", "BLOCKER"
    ] = "DECISION"
    titel: str = Field(..., min_length=2, max_length=200)
    zusammenfassung: str = Field(default="", max_length=2000)
    quelle: str = Field(default="", max_length=500)
    author_modell: str = Field(default="safak", max_length=64)


@router.get("/gehirn")
async def hub_gehirn(
    status: str = Query(default="all", min_length=1, max_length=32),
    typ: str = Query(default="all", min_length=1, max_length=32),
    q: Optional[str] = Query(default=None, max_length=120),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """1-Gehirn-System project index (Zeiger + Zeitstrahl + Live-Schalter) for `/m/gehirn`."""
    return await get_gehirn_cockpit(db, status=status, typ=typ, q=q)


@router.post("/gehirn/timeline", status_code=201)
async def hub_gehirn_timeline_add(
    body: GehirnTimelineCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """Append a new milestone to a project's strategy timeline (protected)."""
    try:
        return await add_gehirn_timeline_entry(
            db,
            projekt_id=body.projekt_id,
            datum=body.datum,
            typ=body.typ,
            titel=body.titel,
            zusammenfassung=body.zusammenfassung,
            quelle=body.quelle,
            author_modell=body.author_modell,
        )
    except GehirnPersistenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@public_router.get("/thumb")
async def hub_retention_thumb(
    brand: str = Query(..., pattern=r"^[a-z0-9_-]{1,32}$"),
    piece_key: str = Query(..., pattern=r"^[A-Za-z0-9._-]{1,80}$"),
    yt_id: Optional[str] = Query(default=None, pattern=r"^[A-Za-z0-9_-]{6,20}$"),
):
    """Public ultra-compact WebP mini-thumbnail proxy (72x128, ~2-4 KB).

    Mounted without Bearer auth so `<img src="/api/mobile/hub/thumb?..." />`
    works directly inside the mobile PWA/TWA. Strict regex allowlist prevents
    SSRF and path traversal; proxies ONLY allowlisted Supabase `ugc-assets`
    and `i.ytimg.com` URLs.
    """
    if ".." in piece_key:
        raise HTTPException(status_code=400, detail="Invalid piece_key")

    webp_bytes = await get_retention_thumbnail(brand=brand, piece_key=piece_key, yt_id=yt_id)
    if webp_bytes is None:
        return Response(
            status_code=404,
            headers={"Cache-Control": "public, max-age=3600"},
        )
    return Response(
        content=webp_bytes,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )
