"""Sync SEO, Keywords & GEO Citations into `cockpit.seo_daily`, `seo_keywords`, `seo_pages`.

Sources:
1. Local Keyword Planner CSVs (`Claude/topics/keyword-recherche/*.csv`, semicolon-separated)
2. Local GEO / AI-Klicks JSON (`Projects/system/seo/ergebnisse/ki-klicks/*.json`)
   — 28-day Google AI Overview summaries ONLY (never injected as single-day `seo_daily` rows!)
3. Supabase NanoBanana:
   - `public.gsc_daily_summary` (`total_clicks`, `total_impressions`, `avg_ctr`, `avg_position`)
   - `public.bing_ai_citations_daily` (`citations` -> daily `geo_citations`)
   - `public.gsc_url_index_status` (latest `snapshot_date` per URL) + `public.gsc_history` (28d page metrics)
   - `claw.unique_pages` (fallback inventory for `pages_built`)
4. Live Sitemaps (`https://<domain>/sitemap-index.xml` / `/sitemap.xml`) for `pages_built`
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

import httpx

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

_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)
_SITEMAP_SKIP_TOKENS = ("image", "video", "news")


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
    """Parse `ki-klicks/YYYY-MM-DD.json` as 28-day Google AI Overview summaries.

    IMPORTANT: These values are 28-day rolling sums (not single-day metrics) and
    must NEVER be merged into `cockpit.seo_daily` as a single calendar day.
    """
    raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    window_end = parse_date(raw.get("ende")) or date.today()
    window_start = parse_date(raw.get("start"))
    window_days = (
        (window_end - window_start).days + 1
        if (window_start and window_end >= window_start)
        else (safe_int(raw.get("tage"), 28) or 28)
    )
    domains = raw.get("domains") or {}
    out: list[dict[str, Any]] = []

    for domain, payload in domains.items():
        if not isinstance(payload, dict):
            continue
        ki = payload.get("ki") or {}
        gesamt = payload.get("gesamt") or {}
        clicks_28d = safe_int(gesamt.get("klicks"), 0) or 0
        impressions_28d = safe_int(gesamt.get("einblendungen"), 0) or 0
        ai_clicks_28d = safe_int(ki.get("klicks"), 0) or 0
        ai_impressions_28d = safe_int(ki.get("einblendungen"), 0) or 0
        ctr_28d = round(clicks_28d / impressions_28d, 5) if impressions_28d > 0 else None
        out.append(
            {
                "domain": domain.strip().lower(),
                "window_end": window_end,
                "window_days": window_days,
                "clicks_28d": clicks_28d,
                "impressions_28d": impressions_28d,
                "ctr_28d": ctr_28d,
                "google_ai_clicks_28d": ai_clicks_28d,
                "google_ai_impressions_28d": ai_impressions_28d,
                "source_system": "local_ki_klicks_json",
            }
        )
    return out


def _count_single_domain_sitemap(domain: str, timeout_s: float = 8.0) -> int:
    """Fetch live web-URL count from a domain's XML sitemap (fail-soft, 0 on error)."""
    dom = domain.strip().lower()
    if not dom or "." not in dom:
        return 0
    headers = {"User-Agent": "CLAW-CockpitSync/1.0 (+https://ki-automatisieren.de)"}
    try:
        with httpx.Client(timeout=timeout_s, follow_redirects=True, headers=headers) as client:
            for path in ("/sitemap-index.xml", "/sitemap.xml", "/sitemap_index.xml"):
                try:
                    resp = client.get(f"https://{dom}{path}")
                except Exception:  # noqa: BLE001
                    continue
                if resp.status_code != 200:
                    continue
                body = resp.text or ""
                head = body[:400].lower()
                if "<sitemapindex" in body.lower():
                    child_locs = _LOC_RE.findall(body)
                    urls: set[str] = set()
                    for child_url in child_locs:
                        low = child_url.lower()
                        if any(tok in low for tok in _SITEMAP_SKIP_TOKENS):
                            continue
                        try:
                            cresp = client.get(child_url)
                            if cresp.status_code == 200 and "<urlset" in (cresp.text or "").lower():
                                urls.update(_LOC_RE.findall(cresp.text))
                        except Exception:  # noqa: BLE001
                            continue
                    if urls:
                        return len(urls)
                elif "<urlset" in body.lower() and "<" in head:
                    urls = set(_LOC_RE.findall(body))
                    if urls:
                        return len(urls)
    except Exception:  # noqa: BLE001
        return 0
    return 0


def fetch_live_sitemap_counts(
    domains: Sequence[str],
    timeout_s: float = 8.0,
    max_workers: int = 6,
) -> dict[str, int]:
    """Fetch live web-URL counts across all domains concurrently (fail-soft)."""
    unique = sorted({d.strip().lower() for d in domains if d and "." in d})
    if not unique:
        return {}
    counts: dict[str, int] = {}
    workers = max(1, min(max_workers, len(unique)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_count_single_domain_sitemap, dom, timeout_s): dom
            for dom in unique
        }
        for fut, dom in futures.items():
            try:
                cnt = int(fut.result() or 0)
                if cnt > 0:
                    counts[dom] = cnt
            except Exception:  # noqa: BLE001
                continue
    return counts


def _first_non_none(rec: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in rec and rec[k] is not None:
            return rec[k]
    return None


def collect_seo(config: SyncConfig) -> SyncResult:
    """Collect all SEO daily metrics, keywords, and indexed pages (fail-soft)."""
    res = SyncResult(area="seo")
    daily_map: dict[tuple[str, date], dict[str, Any]] = {}
    kw_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    pages_map: dict[tuple[str, str], dict[str, Any]] = {}
    page_snapshot_dates: dict[tuple[str, str], date] = {}
    ai_28d_records: list[dict[str, Any]] = []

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

    # 2. Local ki-klicks JSON (28d Google AI Overview summaries — NEVER mixed into seo_daily!)
    ki_klicks_dir = config.projects_dir / "system" / "seo" / "ergebnisse" / "ki-klicks"
    if ki_klicks_dir.exists():
        json_files = sorted(ki_klicks_dir.glob("*.json"))
        if json_files:
            latest = json_files[-1]
            try:
                ai_28d_records = parse_ki_klicks_json(latest)
                res.counts["ki_klicks_files"] = len(json_files)
                res.counts["ki_klicks_domains"] = len(ai_28d_records)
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

    # 3. Supabase NanoBanana: gsc_daily_summary, gsc_url_index_status, gsc_history (28d), bing_*
    gsc_ok = False
    bing_ok = False
    unique_pages_counts: dict[str, int] = {}

    nb = SupabaseRestClient(config.nb_supabase_url, config.nb_supabase_key, config.http_timeout_s)
    if not nb.configured:
        res.add_gap(
            metric="supabase_gsc_bing",
            reason="CRM_SUPABASE_URL / CRM_SUPABASE_KEY nicht gesetzt (GSC & Bing uebersprungen)",
            action="Env-Vars CRM_SUPABASE_URL und CRM_SUPABASE_KEY setzen",
            severity="medium",
        )
    else:
        gsc_rows, err = nb.fetch_table(
            "gsc_daily_summary",
            schema="public",
            params={"order": "date.asc,domain.asc"},
            limit=None,
        )
        if err or gsc_rows is None:
            res.add_gap(
                metric="gsc_daily_summary",
                reason=f"Abruf public.gsc_daily_summary fehlgeschlagen: {err}",
                action="NanoBanana PostgREST Zugriff auf gsc_daily_summary pruefen",
                severity="high",
            )
        else:
            gsc_ok = True
            res.counts["gsc_daily_rows"] = len(gsc_rows)
            for r in gsc_rows:
                dom = (r.get("domain") or r.get("site") or "").strip().lower()
                d = parse_date(r.get("date") or r.get("day"))
                if not dom or not d:
                    continue
                clicks = safe_int(_first_non_none(r, "total_clicks", "clicks"), 0) or 0
                impressions = safe_int(_first_non_none(r, "total_impressions", "impressions"), 0) or 0
                ctr = safe_float(_first_non_none(r, "avg_ctr", "ctr"))
                avg_pos = safe_float(_first_non_none(r, "avg_position", "position"))
                pages_built = safe_int(r.get("pages_built"), 0) or 0
                _merge_daily(
                    {
                        "domain": dom,
                        "day": d,
                        "clicks": clicks,
                        "impressions": impressions,
                        "ctr": ctr,
                        "avg_position": avg_pos,
                        "geo_citations": 0,
                        "pages_built": pages_built,
                        "source_system": "supabase_gsc_daily_summary",
                    }
                )

        idx_rows, err = nb.fetch_table(
            "gsc_url_index_status",
            schema="public",
            select="domain,url,snapshot_date,verdict,coverage_state,last_crawl_time",
            params={"order": "snapshot_date.asc"},
            limit=None,
        )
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
                snap_d = parse_date(r.get("snapshot_date")) or date.min
                prev_d = page_snapshot_dates.get((dom, url))
                if prev_d is not None and snap_d < prev_d:
                    continue
                page_snapshot_dates[(dom, url)] = snap_d
                pages_map[(dom, url)] = {
                    "domain": dom,
                    "url": url,
                    "status": r.get("verdict") or r.get("coverage_state") or r.get("status"),
                    "clicks_28d": safe_int(_first_non_none(r, "clicks_28d", "clicks"), 0) or 0,
                    "impressions_28d": safe_int(_first_non_none(r, "impressions_28d", "impressions"), 0) or 0,
                    "position_28d": safe_float(_first_non_none(r, "position_28d", "position")),
                    "last_crawled": parse_timestamp(r.get("last_crawl_time") or r.get("last_crawled")),
                    "source_system": "supabase_gsc_url_index_status",
                }

        # Enrich `seo_pages` with real 28-day page metrics from `public.gsc_history`
        since_30d = (date.today() - timedelta(days=30)).isoformat()
        hist_rows, hist_err = nb.fetch_table(
            "gsc_history",
            schema="public",
            select="domain,date,page,clicks,impressions,position",
            params={"date": f"gte.{since_30d}", "order": "date.asc,domain.asc"},
            limit=None,
        )
        if not hist_err and hist_rows:
            res.counts["gsc_history_28d_rows"] = len(hist_rows)
            parsed_hist: list[tuple[str, date, str, int, int, Optional[float]]] = []
            max_hist_date: Optional[date] = None
            for r in hist_rows:
                dom = (r.get("domain") or r.get("site") or "").strip().lower()
                d = parse_date(r.get("date") or r.get("day"))
                url = (r.get("page") or r.get("url") or "").strip()
                if not dom or not d or not url:
                    continue
                if max_hist_date is None or d > max_hist_date:
                    max_hist_date = d
                parsed_hist.append(
                    (
                        dom,
                        d,
                        url,
                        safe_int(r.get("clicks"), 0) or 0,
                        safe_int(r.get("impressions"), 0) or 0,
                        safe_float(r.get("position")),
                    )
                )

            if max_hist_date is not None:
                min_28d = max_hist_date - timedelta(days=27)
                page_agg: dict[tuple[str, str], dict[str, Any]] = {}
                for dom, d, url, clk, imp, pos in parsed_hist:
                    if d < min_28d:
                        continue
                    agg = page_agg.setdefault(
                        (dom, url),
                        {
                            "clicks": 0,
                            "impressions": 0,
                            "pos_w": 0.0,
                            "pos_wt": 0,
                            "pos_sum": 0.0,
                            "pos_n": 0,
                        },
                    )
                    agg["clicks"] += clk
                    agg["impressions"] += imp
                    if pos is not None and pos > 0:
                        if imp > 0:
                            agg["pos_w"] += pos * imp
                            agg["pos_wt"] += imp
                        agg["pos_sum"] += pos
                        agg["pos_n"] += 1

                for (dom, url), agg in page_agg.items():
                    if agg["pos_wt"] > 0:
                        pos_28d = round(agg["pos_w"] / agg["pos_wt"], 2)
                    elif agg["pos_n"] > 0:
                        pos_28d = round(agg["pos_sum"] / agg["pos_n"], 2)
                    else:
                        pos_28d = None

                    existing = pages_map.get((dom, url))
                    if existing is not None:
                        existing["clicks_28d"] = agg["clicks"]
                        existing["impressions_28d"] = agg["impressions"]
                        existing["position_28d"] = pos_28d
                    else:
                        pages_map[(dom, url)] = {
                            "domain": dom,
                            "url": url,
                            "status": "indexed" if agg["impressions"] > 0 else None,
                            "clicks_28d": agg["clicks"],
                            "impressions_28d": agg["impressions"],
                            "position_28d": pos_28d,
                            "last_crawled": None,
                            "source_system": "supabase_gsc_history_28d",
                        }

        bing_rows, err = nb.fetch_table(
            "bing_ai_citations_daily",
            schema="public",
            params={"order": "date.asc,domain.asc"},
            limit=None,
        )
        if err or bing_rows is None:
            res.add_gap(
                metric="bing_geo_citations",
                reason=f"Abruf public.bing_ai_citations_daily fehlgeschlagen: {err}",
                action="Tabellenname/Zugriff fuer Bing GEO-Citations in NanoBanana pruefen",
                severity="low",
            )
        else:
            bing_ok = True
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

        # Optional DB inventory fallback (`claw.unique_pages`) for domains whose sitemap fails
        up_rows, up_err = nb.fetch_table(
            "unique_pages",
            schema="claw",
            select="domain",
            limit=None,
        )
        if not up_err and up_rows:
            for r in up_rows:
                dom = (r.get("domain") or "").strip().lower()
                if dom:
                    unique_pages_counts[dom] = unique_pages_counts.get(dom, 0) + 1

    # 4. Populate `pages_built` from live sitemaps (with DB inventory fallback)
    known_domains = sorted({dom for (dom, _day) in daily_map.keys()})
    sitemap_counts: dict[str, int] = {}
    if known_domains and config.fetch_live_sitemaps:
        sitemap_counts = fetch_live_sitemap_counts(
            known_domains,
            timeout_s=min(config.http_timeout_s, 8.0),
        )
        res.counts["sitemap_domains_counted"] = len(sitemap_counts)

    # Fallback counts from `claw.unique_pages` or distinct `gsc_url_index_status` URLs
    idx_url_counts: dict[str, int] = {}
    for (dom, _url), rec in pages_map.items():
        if rec.get("source_system") == "supabase_gsc_url_index_status":
            idx_url_counts[dom] = idx_url_counts.get(dom, 0) + 1

    pages_built_by_domain: dict[str, int] = {}
    for dom in known_domains:
        cnt = sitemap_counts.get(dom) or unique_pages_counts.get(dom) or idx_url_counts.get(dom) or 0
        if cnt > 0:
            pages_built_by_domain[dom] = cnt
    res.counts["total_pages_built"] = sum(pages_built_by_domain.values())

    # Apply `pages_built` to the latest day(s) of each domain (within last 7d of domain's max day)
    latest_day_by_domain: dict[str, date] = {}
    for dom, d in daily_map.keys():
        if dom not in latest_day_by_domain or d > latest_day_by_domain[dom]:
            latest_day_by_domain[dom] = d

    # Tag authoritative `source_system` so DB upserts overwrite stale/corrupted values cleanly
    auth_source = (
        "supabase_gsc_daily_summary+bing"
        if (gsc_ok and bing_ok)
        else (
            "supabase_gsc_daily_summary"
            if gsc_ok
            else ("supabase_bing_ai_citations_daily" if bing_ok else None)
        )
    )
    for (dom, d), row in daily_map.items():
        if auth_source:
            row["source_system"] = auth_source
        pb = pages_built_by_domain.get(dom, 0)
        if pb > 0:
            max_d = latest_day_by_domain[dom]
            if d >= max_d - timedelta(days=6):
                row["pages_built"] = max(row["pages_built"], pb)

    res.records["seo_daily"] = list(daily_map.values())
    res.records["seo_keywords"] = list(kw_map.values())
    res.records["seo_pages"] = list(pages_map.values())
    res.records["seo_google_ai_28d"] = ai_28d_records
    res.counts["seo_daily"] = len(res.records["seo_daily"])
    res.counts["seo_keywords"] = len(res.records["seo_keywords"])
    res.counts["seo_pages"] = len(res.records["seo_pages"])
    return res
