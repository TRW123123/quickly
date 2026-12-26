"""Sync SEO, Keywords & GEO Citations into `cockpit.seo_daily`, `seo_keywords`, `seo_pages`.

Sources:
1. Local Keyword Planner CSVs (`Claude/topics/keyword-recherche/*.csv`, semicolon-separated)
2. Local GEO / AI-Klicks JSON (`Projects/system/seo/ergebnisse/ki-klicks/*.json`)
3. Supabase NanoBanana `public.gsc_daily_summary`, `public.gsc_url_index_status`, `public.bing_*`
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .common import (
    SupabaseRestClient,
    SyncConfig,
    SyncResult,
    parse_date,
    parse_search_volume,
    parse_timestamp,
    safe_float,
    safe_int,
)

FILENAME_DOMAIN_MAP: dict[str, str] = {
    "profilfoto-ki": "profilfoto-ki.de",
    "ki-lebenslauf": "ki-lebenslauf.de",
    "ki-automatisieren": "ki-automatisieren.de",
    "autohaus-video": "autohaus-video.de",
    "aicarvideo": "aicarvideo.com",
    "st-automatisierung": "st-automatisierung.de",
    "vorlagenregal": "vorlagenregal.de",
    "yapayzekapratik": "yapayzekapratik.com",
    "passform-shop": "passform-shop.de",
    "vicedex": "vicedex.pro",
    "bernsteincafe": "bernsteincafe.de",
    "erinnerungsretter": "erinnerungenretten.de",
    "mehrkostencheck": "mehrkostencheck.de",
}


def infer_domain_from_filename(filename: str) -> str:
    """Map a Keyword Planner CSV filename to its canonical domain or project slug."""
    stem = Path(filename).stem.lower()
    for prefix, domain in FILENAME_DOMAIN_MAP.items():
        if stem.startswith(prefix):
            return domain
    # Strip `_planner_...` or `_2026-...`
    slug = re.split(r"_planner_|_\d{4}-\d{2}", stem, maxsplit=1)[0]
    return slug or "unknown"


def parse_keyword_csv(path: Path, domain: Optional[str] = None) -> list[dict[str, Any]]:
    """Parse a single semicolon-delimited Keyword Planner CSV into `seo_keywords` rows."""
    dom = domain or infer_domain_from_filename(path.name)
    rows_out: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.DictReader(fh, delimiter=delimiter)
        for rec in reader:
            kw = (rec.get("keyword") or rec.get("Keyword") or "").strip()
            if not kw:
                continue
            vol_int, vol_raw = parse_search_volume(
                rec.get("avg_monthly_searches") or rec.get("Avg. monthly searches")
            )
            source = (rec.get("source") or "google_ads_keyword_planner").strip() or "google_ads_keyword_planner"
            rows_out.append(
                {
                    "domain": dom,
                    "keyword": kw,
                    "avg_monthly_searches": vol_int,
                    "search_volume_range": vol_raw,
                    "competition": (rec.get("competition") or "").strip() or None,
                    "competition_index": safe_int(rec.get("competition_index")),
                    "cpc_low": safe_float(rec.get("cpc_low")),
                    "cpc_high": safe_float(rec.get("cpc_high")),
                    "currency": (rec.get("currency") or "EUR").strip() or "EUR",
                    "language": (rec.get("language") or "").strip() or None,
                    "geo": (rec.get("geo") or "").strip() or None,
                    "source": source,
                    "fetched_at": parse_timestamp(rec.get("fetched_at")),
                }
            )
    return rows_out


def parse_ki_klicks_json(path: Path) -> list[dict[str, Any]]:
    """Parse `ki-klicks/YYYY-MM-DD.json` into `seo_daily` records (GEO citations + clicks)."""
    raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    snapshot_day = parse_date(raw.get("ende")) or date.today()
    domains = raw.get("domains") or {}
    out: list[dict[str, Any]] = []

    for domain, payload in domains.items():
        if not isinstance(payload, dict):
            continue
        ki = payload.get("ki") or {}
        gesamt = payload.get("gesamt") or {}
        clicks = safe_int(gesamt.get("klicks"), 0) or 0
        impressions = safe_int(gesamt.get("einblendungen"), 0) or 0
        geo_citations = safe_int(ki.get("klicks"), 0) or 0
        ctr = round(clicks / impressions, 5) if impressions > 0 else None
        out.append(
            {
                "domain": domain.strip().lower(),
                "day": snapshot_day,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": ctr,
                "avg_position": None,
                "geo_citations": geo_citations,
                "pages_built": 0,
                "source_system": "local_ki_klicks_json",
            }
        )
    return out


def collect_seo(config: SyncConfig) -> SyncResult:
    """Collect all SEO daily metrics, keywords, and indexed pages (fail-soft)."""
    res = SyncResult(area="seo")
    daily_map: dict[tuple[str, date], dict[str, Any]] = {}
    kw_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    pages_map: dict[tuple[str, str], dict[str, Any]] = {}

    def _merge_daily(row: dict[str, Any]) -> None:
        key = (row["domain"], row["day"])
        prev = daily_map.get(key)
        if prev is None:
            daily_map[key] = row
        else:
            prev["clicks"] = max(prev["clicks"], row["clicks"])
            prev["impressions"] = max(prev["impressions"], row["impressions"])
            prev["geo_citations"] = max(prev["geo_citations"], row["geo_citations"])
            prev["pages_built"] = max(prev["pages_built"], row["pages_built"])
            if prev["ctr"] is None and row["ctr"] is not None:
                prev["ctr"] = row["ctr"]
            if prev["avg_position"] is None and row["avg_position"] is not None:
                prev["avg_position"] = row["avg_position"]

    # 1. Local Keyword Planner CSVs
    kw_dir = config.claude_dir / "topics" / "keyword-recherche"
    if kw_dir.exists():
        csv_files = sorted(kw_dir.glob("*.csv"))
        res.counts["keyword_csv_files"] = len(csv_files)
        for csv_path in csv_files:
            try:
                for row in parse_keyword_csv(csv_path):
                    k = (row["domain"], row["keyword"], row["source"])
                    prev = kw_map.get(k)
                    if prev is None or (
                        row["avg_monthly_searches"] is not None
                        and prev["avg_monthly_searches"] is None
                    ):
                        kw_map[k] = row
            except Exception as exc:  # noqa: BLE001
                res.add_gap(
                    metric=f"keyword_csv_{csv_path.name}",
                    reason=f"CSV-Parse-Fehler in {csv_path.name}: {exc}",
                    action="CSV-Format pruefen",
                    severity="low",
                )
    else:
        res.add_gap(
            metric="keyword_recherche_dir",
            reason=f"Keyword-Verzeichnis nicht gefunden: {kw_dir}",
            action="Pfad COCKPIT_CLAUDE_DIR oder Keyword-Export pruefen",
            severity="medium",
        )

    # 2. Local ki-klicks JSON
    ki_klicks_dir = config.projects_dir / "system" / "seo" / "ergebnisse" / "ki-klicks"
    if ki_klicks_dir.exists():
        json_files = sorted(ki_klicks_dir.glob("*.json"))
        if json_files:
            latest = json_files[-1]
            try:
                for row in parse_ki_klicks_json(latest):
                    _merge_daily(row)
                res.counts["ki_klicks_files"] = len(json_files)
            except Exception as exc:  # noqa: BLE001
                res.add_gap(
                    metric="ki_klicks_json",
                    reason=f"JSON-Parse-Fehler in {latest.name}: {exc}",
                    action="ki-klicks JSON-Struktur pruefen",
                    severity="medium",
                )
        else:
            res.add_gap(
                metric="ki_klicks_json",
                reason=f"Keine JSON-Dateien in {ki_klicks_dir}",
                action="ki-klicks Auswertung neu erzeugen",
                severity="low",
            )
    else:
        res.add_gap(
            metric="ki_klicks_dir",
            reason=f"Verzeichnis nicht gefunden: {ki_klicks_dir}",
            action="Pfad COCKPIT_PROJECTS_DIR pruefen",
            severity="low",
        )

    # 3. Supabase NanoBanana: gsc_daily_summary, gsc_url_index_status, bing_*
    nb = SupabaseRestClient(config.nb_supabase_url, config.nb_supabase_key, config.http_timeout_s)
    if not nb.configured:
        res.add_gap(
            metric="supabase_gsc_bing",
            reason="CRM_SUPABASE_URL / CRM_SUPABASE_KEY nicht gesetzt (GSC & Bing uebersprungen)",
            action="Env-Vars CRM_SUPABASE_URL und CRM_SUPABASE_KEY setzen",
            severity="medium",
        )
    else:
        gsc_rows, err = nb.fetch_table("gsc_daily_summary", schema="public", limit=5000)
        if err or gsc_rows is None:
            res.add_gap(
                metric="gsc_daily_summary",
                reason=f"Abruf public.gsc_daily_summary fehlgeschlagen: {err}",
                action="NanoBanana PostgREST Zugriff auf gsc_daily_summary pruefen",
                severity="high",
            )
        else:
            res.counts["gsc_daily_rows"] = len(gsc_rows)
            for r in gsc_rows:
                dom = (r.get("domain") or r.get("site") or "").strip().lower()
                d = parse_date(r.get("date") or r.get("day"))
                if not dom or not d:
                    continue
                _merge_daily(
                    {
                        "domain": dom,
                        "day": d,
                        "clicks": safe_int(r.get("clicks"), 0) or 0,
                        "impressions": safe_int(r.get("impressions"), 0) or 0,
                        "ctr": safe_float(r.get("ctr")),
                        "avg_position": safe_float(r.get("avg_position") or r.get("position")),
                        "geo_citations": 0,
                        "pages_built": safe_int(r.get("pages_built"), 0) or 0,
                        "source_system": "supabase_gsc_daily_summary",
                    }
                )

        idx_rows, err = nb.fetch_table("gsc_url_index_status", schema="public", limit=5000)
        if err or idx_rows is None:
            res.add_gap(
                metric="gsc_url_index_status",
                reason=f"Abruf public.gsc_url_index_status fehlgeschlagen: {err}",
                action="NanoBanana PostgREST Zugriff auf gsc_url_index_status pruefen",
                severity="medium",
            )
        else:
            res.counts["gsc_pages_rows"] = len(idx_rows)
            for r in idx_rows:
                dom = (r.get("domain") or r.get("site") or "").strip().lower()
                url = (r.get("url") or "").strip()
                if not dom or not url:
                    continue
                pages_map[(dom, url)] = {
                    "domain": dom,
                    "url": url,
                    "status": r.get("verdict") or r.get("coverage_state") or r.get("status"),
                    "clicks_28d": safe_int(r.get("clicks_28d") or r.get("clicks"), 0) or 0,
                    "impressions_28d": safe_int(r.get("impressions_28d") or r.get("impressions"), 0) or 0,
                    "position_28d": safe_float(r.get("position_28d") or r.get("position")),
                    "last_crawled": parse_timestamp(r.get("last_crawl_time") or r.get("last_crawled")),
                    "source_system": "supabase_gsc_url_index_status",
                }

        bing_rows, err = nb.fetch_table("bing_ai_citations_daily", schema="public", limit=5000)
        if err or bing_rows is None:
            res.add_gap(
                metric="bing_geo_citations",
                reason=f"Abruf public.bing_ai_citations_daily fehlgeschlagen: {err}",
                action="Tabellenname/Zugriff fuer Bing GEO-Citations in NanoBanana pruefen",
                severity="low",
            )
        else:
            res.counts["bing_citation_rows"] = len(bing_rows)
            for r in bing_rows:
                dom = (r.get("domain") or r.get("site") or "").strip().lower()
                d = parse_date(r.get("date") or r.get("day"))
                if not dom or not d:
                    continue
                _merge_daily(
                    {
                        "domain": dom,
                        "day": d,
                        "clicks": 0,
                        "impressions": 0,
                        "ctr": None,
                        "avg_position": None,
                        "geo_citations": safe_int(r.get("citations") or r.get("count"), 0) or 0,
                        "pages_built": 0,
                        "source_system": "supabase_bing_ai_citations_daily",
                    }
                )

    res.records["seo_daily"] = list(daily_map.values())
    res.records["seo_keywords"] = list(kw_map.values())
    res.records["seo_pages"] = list(pages_map.values())
    res.counts["seo_daily"] = len(res.records["seo_daily"])
    res.counts["seo_keywords"] = len(res.records["seo_keywords"])
    res.counts["seo_pages"] = len(res.records["seo_pages"])
    return res
