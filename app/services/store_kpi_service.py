"""Lesesicht fuer den Cockpit-Tab "Apps": Kennzahlen je App und Store aus `cockpit.store_*`."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

PERIOD_DAYS = {"7d": 7, "14d": 14, "30d": 30, "90d": 90, "all": 800}
# Tageswerte, die man addiert; bei den uebrigen zaehlt der juengste Stand.
SUM_METRICS = (
    "downloads", "redownloads", "updates", "uninstalls", "purchases", "revenue_eur",
    "proceeds_eur", "sessions", "store_views", "crashes",
)
LAST_METRICS = ("active_devices", "crash_rate", "anr_rate")


async def _rows(db: AsyncSession, sql: str, params: Optional[dict] = None) -> list[dict[str, Any]]:
    result = await db.execute(text(sql), params or {})
    return [dict(r._mapping) for r in result]


def build_store_view(
    apps: list[dict], daily: list[dict], reviews: list[dict], gaps: list[dict],
    period: str, today: date,
) -> dict[str, Any]:
    days = PERIOD_DAYS.get(period, 30)
    since = today - timedelta(days=days)
    before = since - timedelta(days=days)

    by_app: dict[str, dict] = {}
    for row in apps:
        entry = by_app.setdefault(row["app_id"], {"app_id": row["app_id"], "name": row["name"], "stores": {}})
        if row["store"] == "google":
            entry["name"] = row["name"]
        entry["stores"][row["store"]] = {
            "live_version": row["live_version"],
            "pending_version": row["pending_version"],
            "status": row["status"],
            "rating_avg": float(row["rating_avg"]) if row["rating_avg"] is not None else None,
            "rating_count": row["rating_count"],
            "metrics": {},
            "data_until": None,
        }

    series: dict[date, dict] = {}
    totals = {"downloads": 0.0, "downloads_prev": 0.0, "revenue_eur": 0.0, "purchases": 0.0, "active_devices": 0.0}
    latest_seen: dict[tuple, date] = {}
    for row in sorted(daily, key=lambda r: r["day"]):
        store_entry = by_app.get(row["app_id"], {}).get("stores", {}).get(row["store"])
        if store_entry is None:
            continue
        metric, day, value = row["metric"], row["day"], float(row["value"])
        if metric == "downloads" and before < day <= since:
            totals["downloads_prev"] += value
        if metric == "downloads":
            store_entry["data_until"] = day.isoformat()
        if metric in LAST_METRICS:
            store_entry["metrics"][metric] = value
            latest_seen[(row["app_id"], row["store"], metric)] = day
        if day <= since:
            continue
        if metric in SUM_METRICS:
            store_entry["metrics"][metric] = store_entry["metrics"].get(metric, 0) + value
            if metric in totals:
                totals[metric] += value
            if metric == "downloads":
                point = series.setdefault(day, {"day": day.isoformat(), "apple": 0, "google": 0})
                point[row["store"]] += value

    for app in by_app.values():
        for store, entry in app["stores"].items():
            totals["active_devices"] += entry["metrics"].get("active_devices", 0)
            seen = latest_seen.get((app["app_id"], store, "active_devices"))
            entry["active_as_of"] = seen.isoformat() if seen else None

    def weight(app: dict) -> tuple:
        live = any(s["live_version"] for s in app["stores"].values())
        loads = sum(s["metrics"].get("downloads", 0) for s in app["stores"].values())
        return (not live, -loads, app["name"])

    return {
        "period": period,
        "totals": {k: round(v, 2) for k, v in totals.items()},
        "series": [series[d] for d in sorted(series)],
        "apps": sorted(by_app.values(), key=weight),
        "reviews": [
            {**r, "created_at": r["created_at"].isoformat() if r["created_at"] else None} for r in reviews
        ],
        "gaps": [g["reason"] for g in gaps],
        "updated_at": max((r["updated_at"] for r in apps), default=None) and
            max(r["updated_at"] for r in apps).isoformat(),
    }


async def get_store_cockpit(db: AsyncSession, *, period: str = "30d") -> dict[str, Any]:
    exists = await _rows(db, "SELECT to_regclass('cockpit.store_apps') AS t")
    if not exists or not exists[0]["t"]:
        return build_store_view([], [], [], [], period, date.today())
    days = PERIOD_DAYS.get(period, 30)
    apps = await _rows(db, "SELECT * FROM cockpit.store_apps")
    daily = await _rows(
        db,
        "SELECT store, app_id, day, metric, value FROM cockpit.store_daily WHERE day > :start",
        {"start": date.today() - timedelta(days=days * 2 + 30)},
    )
    reviews = await _rows(
        db,
        "SELECT store, app_id, rating, title, body, author, territory, app_version, created_at "
        "FROM cockpit.store_reviews ORDER BY created_at DESC NULLS LAST LIMIT 30",
    )
    gaps = await _rows(db, "SELECT reason FROM cockpit.data_gaps WHERE area = 'apps'")
    return build_store_view(apps, daily, reviews, gaps, period, date.today())
