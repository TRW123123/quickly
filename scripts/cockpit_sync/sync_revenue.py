"""Sync CRM Deals, Offers, Product Orders & App Downloads into `cockpit.revenue_events`.

Sources:
1. Supabase NanoBanana `claw.angebote` (`source='angebot'`)
2. Supabase NanoBanana `crm.deals` (`source='sonstige'` / `'kikarte'`)
3. Supabase NanoBanana `public.app_downloads_daily` (`source='appstore'`)
4. Supabase `profilfoto-v2` `public.orders` (`source='profilfoto_v2'`)
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .common import (
    SupabaseRestClient,
    SyncConfig,
    SyncResult,
    parse_date,
    safe_float,
    safe_int,
)


def _normalize_status(raw: Any, default: str = "open") -> str:
    s = str(raw or "").strip().lower()
    if s in ("paid", "bezahlt", "succeeded", "complete", "completed", "won", "gewonnen"):
        return "paid"
    if s in ("sent", "gesendet", "gesehen", "viewed", "offer_sent"):
        return "sent"
    if s in ("failed", "canceled", "cancelled", "lost", "verloren", "refunded", "expired"):
        return "failed"
    if s in ("open", "neu", "new", "pending", "qualifying", "diagnosed", "archiviert"):
        return "open"
    return default


def parse_angebote_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        ext_id = str(r.get("id") or r.get("angebotsnummer") or "")
        if not ext_id:
            continue
        d = parse_date(r.get("datum") or r.get("created_at")) or date.today()
        amount = safe_float(
            r.get("netto_eur") or r.get("betrag_netto") or r.get("amount_eur") or r.get("summe"),
            0.0,
        ) or 0.0
        marke = str(r.get("marke") or r.get("brand") or "angebot").strip()
        out.append(
            {
                "source": "angebot",
                "product": f"angebot_{marke}",
                "day": d,
                "amount_eur": round(amount, 2),
                "quantity": 1,
                "status": _normalize_status(r.get("status"), default="sent"),
                "utm_source": r.get("utm_source"),
                "external_id": f"angebot:{ext_id}",
                "metadata": {"kunde": r.get("kunde"), "marke": marke},
            }
        )
    return out


def parse_crm_deals_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        ext_id = str(r.get("id") or "")
        if not ext_id:
            continue
        d = parse_date(r.get("closed_at") or r.get("updated_at") or r.get("created_at")) or date.today()
        amount = safe_float(r.get("value") or r.get("amount") or r.get("amount_eur"), 0.0) or 0.0
        segment = str(r.get("segment") or r.get("pipeline") or "crm_deal").strip()
        source = "kikarte" if "karte" in segment.lower() else "sonstige"
        out.append(
            {
                "source": source,
                "product": str(r.get("title") or segment or "crm_deal")[:120],
                "day": d,
                "amount_eur": round(amount, 2),
                "quantity": 1,
                "status": _normalize_status(r.get("status") or r.get("stage"), default="open"),
                "utm_source": r.get("utm_source") or r.get("source"),
                "external_id": f"crm_deal:{ext_id}",
                "metadata": {"stage": r.get("stage"), "offer_id": r.get("offer_id")},
            }
        )
    return out


def parse_profilfoto_orders_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        ext_id = str(r.get("id") or r.get("stripe_session_id") or "")
        if not ext_id:
            continue
        d = parse_date(r.get("paid_at") or r.get("created_at")) or date.today()
        # Handle cents vs euros cleanly
        amount_eur = safe_float(r.get("amount_eur"))
        if amount_eur is None:
            cents = safe_float(r.get("amount_cents") or r.get("amount"))
            if cents is not None:
                amount_eur = cents / 100.0 if cents > 200 else cents
            else:
                amount_eur = 0.0
        out.append(
            {
                "source": "profilfoto_v2",
                "product": str(r.get("package_name") or r.get("plan") or "profilfoto_order"),
                "day": d,
                "amount_eur": round(amount_eur, 2),
                "quantity": 1,
                "status": _normalize_status(r.get("status"), default="open"),
                "utm_source": r.get("utm_source") or r.get("signup_source"),
                "external_id": f"pf_order:{ext_id}",
                "metadata": {"currency": r.get("currency", "EUR")},
            }
        )
    return out


def parse_app_downloads_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        app_name = str(r.get("app_name") or r.get("app") or r.get("bundle_id") or "ios_app").strip()
        d = parse_date(r.get("day") or r.get("date"))
        if not d:
            continue
        downloads = safe_int(r.get("downloads") or r.get("units") or r.get("count"), 0) or 0
        revenue = safe_float(r.get("revenue_eur") or r.get("proceeds_eur"), 0.0) or 0.0
        out.append(
            {
                "source": "appstore",
                "product": app_name,
                "day": d,
                "amount_eur": round(revenue, 2),
                "quantity": downloads,
                "status": "paid",
                "utm_source": "appstore",
                "external_id": f"appstore:{app_name}:{d.isoformat()}",
                "metadata": {"platform": r.get("platform", "ios")},
            }
        )
    return out


def collect_revenue(config: SyncConfig) -> SyncResult:
    """Collect all revenue, offer, deal, and app-download events (fail-soft)."""
    res = SyncResult(area="revenue")
    events_map: dict[tuple[str, str], dict[str, Any]] = {}

    def _add(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            events_map[(r["source"], r["external_id"])] = r

    # 1. NanoBanana: claw.angebote, crm.deals, public.app_downloads_daily
    nb = SupabaseRestClient(config.nb_supabase_url, config.nb_supabase_key, config.http_timeout_s)
    if not nb.configured:
        res.add_gap(
            metric="supabase_nanobanana_revenue",
            reason="CRM_SUPABASE_URL / CRM_SUPABASE_KEY nicht gesetzt (Angebote, Deals & AppStore uebersprungen)",
            action="Env-Vars CRM_SUPABASE_URL und CRM_SUPABASE_KEY setzen",
            severity="medium",
        )
    else:
        ang_rows, err = nb.fetch_table("angebote", schema="claw", limit=2000)
        if err or ang_rows is None:
            res.add_gap(
                metric="claw_angebote",
                reason=f"Abruf claw.angebote fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf claw.angebote pruefen",
                severity="high",
            )
        else:
            _add(parse_angebote_rows(ang_rows))
            res.counts["angebote_rows"] = len(ang_rows)

        deal_rows, err = nb.fetch_table("deals", schema="crm", limit=2000)
        if err or deal_rows is None:
            res.add_gap(
                metric="crm_deals",
                reason=f"Abruf crm.deals fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf crm.deals pruefen",
                severity="medium",
            )
        else:
            _add(parse_crm_deals_rows(deal_rows))
            res.counts["crm_deals_rows"] = len(deal_rows)

        app_rows, err = nb.fetch_table("app_downloads_daily", schema="public", limit=5000)
        if err or app_rows is None:
            res.add_gap(
                metric="app_downloads_daily",
                reason=f"Abruf public.app_downloads_daily fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf public.app_downloads_daily pruefen",
                severity="low",
            )
        else:
            _add(parse_app_downloads_rows(app_rows))
            res.counts["app_downloads_rows"] = len(app_rows)

    # 2. profilfoto-v2: public.orders
    pf = SupabaseRestClient(config.pf_supabase_url, config.pf_supabase_key, config.http_timeout_s)
    if not pf.configured:
        res.add_gap(
            metric="supabase_profilfoto_v2_orders",
            reason="PFAPP_SUPABASE_URL / PFAPP_SUPABASE_KEY nicht gesetzt (profilfoto-v2 Orders uebersprungen)",
            action="Env-Vars PFAPP_SUPABASE_URL und PFAPP_SUPABASE_KEY setzen",
            severity="medium",
        )
    else:
        ord_rows, err = pf.fetch_table("orders", schema="public", limit=5000)
        if err or ord_rows is None:
            res.add_gap(
                metric="profilfoto_v2_orders",
                reason=f"Abruf profilfoto-v2 public.orders fehlgeschlagen: {err}",
                action="PFAPP_SUPABASE_KEY / Service-Role-Zugriff auf orders pruefen",
                severity="high",
            )
        else:
            _add(parse_profilfoto_orders_rows(ord_rows))
            res.counts["profilfoto_orders_rows"] = len(ord_rows)

    res.records["revenue_events"] = list(events_map.values())
    res.counts["revenue_events"] = len(res.records["revenue_events"])
    return res
