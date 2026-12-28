"""Sync CRM Deals, Offers, Product Orders, Stripe Charges & App Downloads into `cockpit.revenue_events`.

Sources:
1. Supabase NanoBanana `claw.angebote` (`source='angebot'`)
2. Supabase NanoBanana `crm.deals` (`source='sonstige'` / `'kikarte'`)
3. Supabase NanoBanana `public.app_downloads_daily` (`source='appstore'`)
4. Supabase `profilfoto-v2` `public.orders` (`source='profilfoto_v2'`)
5. Stripe read-only `GET /v1/charges` + `checkout/sessions` (`source='stripe'`, non-profilfoto only)
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from typing import Any, Optional

import httpx

from .common import (
    SupabaseRestClient,
    SyncConfig,
    SyncResult,
    parse_date,
    safe_float,
    safe_int,
)

# Conservative fallback FX rates to EUR (overridable via STRIPE_FX_TO_EUR_JSON / fx_to_eur).
_DEFAULT_FX_TO_EUR: dict[str, float] = {
    "EUR": 1.0,
    "USD": 0.92,
    "GBP": 1.18,
    "CHF": 1.06,
    "TRY": 0.026,
}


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
        ext_id = str(r.get("id") or r.get("number") or r.get("angebotsnummer") or "")
        if not ext_id:
            continue
        d = parse_date(r.get("datum") or r.get("created_at")) or date.today()
        # Real `claw.angebote` schema uses `amount_net` (and `company`, `client_name`, `doc_type`).
        # Keep fallbacks (`netto_eur`, `summe_netto`, `betrag_netto`, `amount_eur`, `summe`) for backwards-compat.
        amount = None
        for col in ("amount_net", "netto_eur", "summe_netto", "betrag_netto", "amount_eur", "summe"):
            if r.get(col) is not None:
                amount = safe_float(r.get(col), 0.0)
                break
        amount = amount if amount is not None else 0.0
        marke = str(r.get("company") or r.get("marke") or r.get("brand") or "angebot").strip()
        doc_type = str(r.get("doc_type") or "angebot").strip().lower()
        out.append(
            {
                "source": "angebot",
                "product": f"{doc_type}_{marke}" if doc_type == "rechnung" else f"angebot_{marke}",
                "day": d,
                "amount_eur": round(amount, 2),
                "quantity": 1,
                "status": _normalize_status(r.get("status"), default="sent"),
                "utm_source": r.get("utm_source"),
                "external_id": f"angebot:{ext_id}",
                "metadata": {
                    "kunde": r.get("client_name") or r.get("kunde"),
                    "marke": marke,
                    "doc_type": doc_type,
                    "number": r.get("number"),
                    "title": r.get("title"),
                    "deal_id": r.get("deal_id"),
                    "offer_id": r.get("offer_id") or r.get("angebot_id") or r.get("source_offer_id"),
                },
            }
        )
    return out


def parse_crm_deals_rows(rows: list[dict[str, Any]], *, today: date | None = None) -> list[dict[str, Any]]:
    ref_today = today or date.today()
    out: list[dict[str, Any]] = []
    for r in rows:
        ext_id = str(r.get("id") or "")
        if not ext_id:
            continue
        parsed_d = parse_date(r.get("closed_at") or r.get("updated_at") or r.get("created_at"))
        d = parsed_d or ref_today
        amount = 0.0
        for col in ("value", "amount", "amount_eur"):
            if r.get(col) is not None:
                amount = safe_float(r.get(col), 0.0) or 0.0
                break
        segment = str(r.get("segment") or r.get("pipeline") or "crm_deal").strip()
        source = "kikarte" if "karte" in segment.lower() else "sonstige"
        norm_status = _normalize_status(r.get("status") or r.get("stage"), default="open")
        is_zombie = bool(
            norm_status == "open"
            and parsed_d is not None
            and (ref_today - parsed_d).days > 90
        )
        out.append(
            {
                "source": source,
                "product": str(r.get("title") or segment or "crm_deal")[:120],
                "day": d,
                "amount_eur": round(amount, 2),
                "quantity": 1,
                "status": norm_status,
                "utm_source": r.get("utm_source") or r.get("source"),
                "external_id": f"crm_deal:{ext_id}",
                "metadata": {
                    "stage": r.get("stage"),
                    "offer_id": r.get("offer_id"),
                    "is_zombie": is_zombie,
                },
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
        # Q-05: Strict unit-based conversion (never use magic `> 200` heuristics!)
        # - `amount_eur`: already in EUR (e.g. 299 -> 299.00)
        # - `amount_cents`: always in cents (e.g. 199 -> 1.99, 200 -> 2.00, 990 -> 9.90, -199 -> -1.99)
        # - `amount`: treated as EUR unless explicit unit column says cents
        amount_eur: float
        if r.get("amount_eur") is not None:
            amount_eur = safe_float(r.get("amount_eur"), 0.0) or 0.0
        elif r.get("amount_cents") is not None:
            cents_val = safe_float(r.get("amount_cents"), 0.0) or 0.0
            amount_eur = cents_val / 100.0
        elif r.get("amount") is not None:
            raw_amount = safe_float(r.get("amount"), 0.0) or 0.0
            unit = str(r.get("amount_unit") or "").strip().lower()
            amount_eur = raw_amount / 100.0 if unit in ("cent", "cents", "eur_cents") else raw_amount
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
        platform = str(r.get("platform") or "ios").strip().lower() or "ios"
        out.append(
            {
                "source": "appstore",
                "product": app_name,
                "day": d,
                "amount_eur": round(revenue, 2),
                "quantity": downloads,
                "status": "paid",
                "utm_source": "appstore",
                "external_id": f"appstore:{platform}:{app_name}:{d.isoformat()}",
                "metadata": {"platform": platform},
            }
        )
    return out


def _load_fx_rates(override: Optional[dict[str, float]] = None) -> dict[str, float]:
    rates = dict(_DEFAULT_FX_TO_EUR)
    env_raw = os.getenv("STRIPE_FX_TO_EUR_JSON", "").strip()
    if env_raw:
        try:
            parsed = json.loads(env_raw)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    fv = safe_float(v)
                    if fv and fv > 0:
                        rates[str(k).upper()] = fv
        except ValueError:
            pass
    if override:
        for k, v in override.items():
            fv = safe_float(v)
            if fv and fv > 0:
                rates[str(k).upper()] = fv
    return rates


def _infer_stripe_brand(charge: dict[str, Any], session: Optional[dict[str, Any]]) -> str:
    parts = [
        str((session or {}).get("success_url") or ""),
        str((session or {}).get("cancel_url") or ""),
        json.dumps((session or {}).get("metadata") or {}, ensure_ascii=False),
        str(charge.get("description") or ""),
        str(charge.get("calculated_statement_descriptor") or ""),
        str(charge.get("statement_descriptor") or ""),
        json.dumps(charge.get("metadata") or {}, ensure_ascii=False),
    ]
    hay = " ".join(parts).lower()
    if "profilfoto" in hay:
        return "profilfoto"
    if "autohaus-video" in hay or "autohaus" in hay:
        return "autohaus"
    if "aicarvideo" in hay:
        return "aicarvideo"
    if "buero.ki-automatisieren" in hay or "buero_helfer" in hay or "bh_" in hay:
        return "buero"
    if "vorlagenregal" in hay:
        return "vorlagenregal"
    if "ki-lebenslauf" in hay:
        return "ki_lebenslauf"
    if "erinnerungenretten" in hay:
        return "erinnerungenretten"
    if "film.ki-automatisieren" in hay:
        return "geschenkfilm"
    if "kasse.ki-automatisieren" in hay or "zentralkasse" in hay:
        return "zentralkasse"
    if "lovable.app" in hay or "nanobanana-logo-viz" in hay:
        return "lovable"
    return "sonstige"


def fetch_stripe_list(
    api_key: str,
    path: str,
    *,
    api_base: str = "https://api.stripe.com",
    timeout_s: float = 15.0,
    max_pages: int = 10,
) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
    """Read-only paginated GET against Stripe API (never raises, never leaks key)."""
    if not api_key:
        return None, "Stripe API-Key fehlt"
    collected: list[dict[str, Any]] = []
    starting_after: Optional[str] = None
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        with httpx.Client(timeout=timeout_s) as client:
            for _ in range(max_pages):
                params: dict[str, Any] = {"limit": 100}
                if starting_after:
                    params["starting_after"] = starting_after
                resp = client.get(f"{api_base.rstrip('/')}{path}", headers=headers, params=params)
                if resp.status_code >= 400:
                    return None, f"Stripe HTTP {resp.status_code} fuer {path}"
                payload = resp.json()
                batch = payload.get("data")
                if not isinstance(batch, list):
                    return None, f"Unerwartetes Stripe-Antwortformat fuer {path}"
                collected.extend(batch)
                if not payload.get("has_more") or not batch:
                    break
                starting_after = str(batch[-1].get("id") or "")
                if not starting_after:
                    break
        return collected, None
    except Exception as exc:  # noqa: BLE001
        return None, f"Stripe Netzwerk-/Clientfehler fuer {path}: {type(exc).__name__}"


def parse_stripe_charges_rows(
    charges: list[dict[str, Any]],
    *,
    sessions: Optional[list[dict[str, Any]]] = None,
    pf_order_ids: Optional[set[str]] = None,
    fx_to_eur: Optional[dict[str, float]] = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Normalize paid non-Profilfoto Stripe charges into `cockpit.revenue_events`.

    Deduplication guarantees:
    - Any charge matched to `profilfoto` via Checkout Session URL/metadata/descriptor is skipped
      (already represented by `pf_order:*` from `profilfoto-v2 public.orders`).
    - Any charge whose `id`, `payment_intent`, or matched `session.id` appears in `pf_order_ids`
      is also skipped as an explicit ID-level guard.
    - Unpaid, failed, or fully refunded charges are skipped.
    """
    rates = _load_fx_rates(fx_to_eur)
    known_pf = {str(x).strip() for x in (pf_order_ids or set()) if str(x).strip()}
    sess_by_pi: dict[str, dict[str, Any]] = {}
    for s in sessions or []:
        pi = s.get("payment_intent")
        if pi:
            sess_by_pi[str(pi)] = s

    out: list[dict[str, Any]] = []
    stats = {
        "total": len(charges),
        "included": 0,
        "skipped_profilfoto": 0,
        "skipped_unpaid_or_refunded": 0,
        "skipped_unknown_currency": 0,
    }
    for c in charges:
        cid = str(c.get("id") or "").strip()
        if not cid:
            continue
        is_paid = bool(c.get("paid")) and str(c.get("status") or "").lower() == "succeeded"
        raw_amount = safe_int(c.get("amount"), 0) or 0
        raw_refunded = safe_int(c.get("amount_refunded"), 0) or 0
        net_cents = raw_amount - raw_refunded
        if not is_paid or net_cents <= 0:
            stats["skipped_unpaid_or_refunded"] += 1
            continue

        pi = str(c.get("payment_intent") or "").strip()
        session = sess_by_pi.get(pi) if pi else None
        sid = str((session or {}).get("id") or "").strip()
        brand = _infer_stripe_brand(c, session)

        if (
            brand == "profilfoto"
            or cid in known_pf
            or (pi and pi in known_pf)
            or (sid and sid in known_pf)
        ):
            stats["skipped_profilfoto"] += 1
            continue

        currency = str(c.get("currency") or "eur").strip().upper()
        fx_rate = rates.get(currency)
        if fx_rate is None:
            stats["skipped_unknown_currency"] += 1
            continue

        orig_amount = round(net_cents / 100.0, 2)
        amount_eur = round(orig_amount * fx_rate, 2)

        created_ts = safe_int(c.get("created"), 0) or 0
        if created_ts > 0:
            d = datetime.fromtimestamp(created_ts, tz=timezone.utc).date()
        else:
            d = parse_date(c.get("created_at")) or date.today()

        out.append(
            {
                "source": "stripe",
                "product": f"stripe_{brand}",
                "day": d,
                "amount_eur": amount_eur,
                "quantity": 1,
                "status": "paid",
                "utm_source": "stripe",
                "external_id": f"stripe:{cid}",
                "metadata": {
                    "brand": brand,
                    "original_currency": currency,
                    "original_amount": orig_amount,
                    "fx_rate_to_eur": fx_rate,
                    "payment_intent": pi or None,
                    "session_id": sid or None,
                },
            }
        )
        stats["included"] += 1
    return out, stats


def collect_revenue(config: SyncConfig) -> SyncResult:
    """Collect all revenue, offer, deal, Stripe charge, and app-download events (fail-soft)."""
    res = SyncResult(area="revenue")
    events_map: dict[tuple[str, str], dict[str, Any]] = {}
    pf_order_ids: set[str] = set()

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
        parsed_angebote: list[dict[str, Any]] = []
        paid_rechnung_deal_ids: set[str] = set()
        paid_rechnung_ids: set[str] = set()
        paid_rechnung_offer_ids: set[str] = set()
        angebot_deal_by_id: dict[str, str] = {}
        angebote_ok = False

        ang_rows, err = nb.fetch_table("angebote", schema="claw", limit=2000)
        if err or ang_rows is None:
            res.add_gap(
                metric="claw_angebote",
                reason=f"Abruf claw.angebote fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf claw.angebote pruefen",
                severity="high",
            )
        else:
            angebote_ok = True
            parsed_angebote = parse_angebote_rows(ang_rows)
            for ev in parsed_angebote:
                meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}
                raw_aid = ev["external_id"].removeprefix("angebot:")
                if meta.get("doc_type") == "angebot" and meta.get("deal_id") is not None:
                    angebot_deal_by_id[raw_aid] = str(meta["deal_id"])
                if ev.get("status") == "paid" and meta.get("doc_type") == "rechnung":
                    paid_rechnung_ids.add(raw_aid)
                    if meta.get("deal_id") is not None:
                        paid_rechnung_deal_ids.add(str(meta["deal_id"]))
                    if meta.get("offer_id") is not None and str(meta["offer_id"]).strip():
                        paid_rechnung_offer_ids.add(str(meta["offer_id"]).strip())
            for offer_ref in paid_rechnung_offer_ids:
                if offer_ref in angebot_deal_by_id:
                    paid_rechnung_deal_ids.add(angebot_deal_by_id[offer_ref])
            _add(parsed_angebote)
            res.counts["angebote_rows"] = len(ang_rows)

        deal_rows, err = nb.fetch_table("deals", schema="crm", limit=2000)
        if err or deal_rows is None:
            res.add_gap(
                metric="crm_deals",
                reason=f"Abruf crm.deals fehlgeschlagen: {err}",
                action="NanoBanana Zugriff auf crm.deals pruefen",
                severity="medium",
            )
        elif not angebote_ok:
            # Fail-closed: never emit un-deduplicated crm_deal rows when claw.angebote fetch failed
            res.add_gap(
                metric="crm_deals_skipped_angebote_unavailable",
                reason="crm.deals uebersprungen, weil claw.angebote nicht geladen werden konnte (Doppelzaehlungs-Schutz)",
                action="claw.angebote Zugriff wiederherstellen und Sync erneut starten",
                severity="high",
            )
            res.counts["crm_deals_skipped_angebote_unavailable"] = len(deal_rows)
        else:
            parsed_deals = parse_crm_deals_rows(deal_rows)
            deduped_deals = 0
            for ev in parsed_deals:
                meta = ev.setdefault("metadata", {})
                deal_id = ev["external_id"].removeprefix("crm_deal:")
                offer_id = str(meta.get("offer_id")) if meta.get("offer_id") is not None else ""
                if (
                    deal_id in paid_rechnung_deal_ids
                    or (offer_id and (offer_id in paid_rechnung_ids or offer_id in paid_rechnung_offer_ids))
                ):
                    # Q-01: Mark deal as superseded by its paid invoice so paid_eur is never double-counted
                    meta["superseded_by_angebot"] = True
                    deduped_deals += 1
            _add(parsed_deals)
            res.counts["crm_deals_rows"] = len(deal_rows)
            res.counts["crm_deals_superseded_by_rechnung"] = deduped_deals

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
                action="PFAPP_SUPABASE_SERVICE_ROLE_KEY Zugriff auf orders pruefen",
                severity="high",
            )
        else:
            for row in ord_rows:
                for col in ("id", "stripe_session_id", "stripe_payment_intent_id", "payment_intent"):
                    val = row.get(col)
                    if val is not None and str(val).strip():
                        pf_order_ids.add(str(val).strip())
            _add(parse_profilfoto_orders_rows(ord_rows))
            res.counts["profilfoto_orders_rows"] = len(ord_rows)
            if len(ord_rows) == 0:
                res.add_gap(
                    metric="profilfoto_v2_orders_rls_zero",
                    reason="profilfoto-v2 public.orders lieferte 0 Zeilen (HTTP 200 []) — wahrscheinliche RLS-Sperre seit Security-Fix 02ec3fb",
                    action="PFAPP_SUPABASE_SERVICE_ROLE_KEY im VM-Container auf echten service_role-Key stellen",
                    severity="high",
                )

    # 3. Stripe read-only charges (deduplicated against profilfoto-v2)
    if not config.stripe_secret_key:
        res.add_gap(
            metric="stripe_charges_sync",
            reason="STRIPE_READONLY_KEY / STRIPE_SECRET_KEY nicht gesetzt (direkter Stripe-Sync uebersprungen)",
            action="Read-only Key fuer acct_1SGIE9Ky4s6vTpaE als STRIPE_READONLY_KEY setzen",
            severity="low",
        )
    else:
        charges, ch_err = fetch_stripe_list(
            config.stripe_secret_key,
            "/v1/charges",
            api_base=config.stripe_api_base,
            timeout_s=config.http_timeout_s,
        )
        sessions, sess_err = fetch_stripe_list(
            config.stripe_secret_key,
            "/v1/checkout/sessions",
            api_base=config.stripe_api_base,
            timeout_s=config.http_timeout_s,
        )
        if ch_err or charges is None:
            res.add_gap(
                metric="stripe_charges_sync",
                reason=f"Stripe Charges-Abruf fehlgeschlagen: {ch_err}",
                action="STRIPE_READONLY_KEY Berechtigung charge_read pruefen",
                severity="medium",
            )
        elif sess_err or sessions is None:
            # Fail-closed against double-counting profilfoto orders when session URLs aren't available
            res.add_gap(
                metric="stripe_sessions_unavailable",
                reason=f"Stripe Checkout-Sessions nicht geladen ({sess_err}) — Stripe-Sync uebersprungen (Doppelzaehlungs-Schutz)",
                action="STRIPE_READONLY_KEY Berechtigung checkout_session_read pruefen",
                severity="medium",
            )
        else:
            stripe_events, stripe_stats = parse_stripe_charges_rows(
                charges,
                sessions=sessions,
                pf_order_ids=pf_order_ids,
            )
            _add(stripe_events)
            res.counts["stripe_charges_total"] = stripe_stats["total"]
            res.counts["stripe_charges_included"] = stripe_stats["included"]
            res.counts["stripe_charges_skipped_profilfoto"] = stripe_stats["skipped_profilfoto"]

    res.records["revenue_events"] = list(events_map.values())
    res.counts["revenue_events"] = len(res.records["revenue_events"])
    return res
