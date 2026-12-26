"""Extended Cockpit API endpoints under `/api/mobile/hub/*`.

Implements the shared `ki.karte`-style funnel JSON contract across all 5
Cockpit areas (`outreach`, `seo`, `retention`, `crm_revenue`, `funnels`) plus
the consolidated `/gaps` endpoint.

Authentication is identical to `command_center.py` (`Depends(get_current_user)`).
Existing `/overview`, `/crm`, `/crm/action`, `/crm/from-reply/{reply_id}`, and
`/numbers` routes remain untouched in `app/routers/command_center.py`.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.services.cockpit_service import (
    CockpitPeriod,
    get_crm_revenue_cockpit,
    get_funnels_cockpit,
    get_gaps_cockpit,
    get_outreach_cockpit,
    get_retention_cockpit,
    get_seo_cockpit,
)

router = APIRouter(prefix="/api/mobile/hub", tags=["mobile-hub-cockpit"])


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


@router.get("/seo")
async def hub_seo(
    period: CockpitPeriod = Query(default="30d"),
    domain: str = Query(default="all", min_length=1, max_length=128),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    """SEO & GEO funnel, per-domain breakdown (winners/losers, pages_built)."""
    return await get_seo_cockpit(db, period=period, domain=domain)


@router.get("/retention")
async def hub_retention(
    period: CockpitPeriod = Query(default="30d"),
    brand: str = Query(default="all", min_length=1, max_length=64),
    platform: str = Query(default="all", min_length=1, max_length=32),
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
