"""Store-Kennzahlen (Google Play, App Store) aus dem Desktop-Export nach `cockpit.store_*` schreiben."""
from __future__ import annotations

from pathlib import Path
from typing import Any

STORE_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "store_kpi.sql"
RETENTION_DAYS = 800


def upsert_store_payload(pg_dsn: str, payload: dict[str, Any]) -> dict[str, int]:
    """Idempotent. Ein fehlgeschlagener Teilabruf ueberschreibt nie vorhandene Werte mit leeren."""
    apps = payload.get("store_apps") or []
    daily = payload.get("store_daily") or []
    reviews = payload.get("store_reviews") or []
    errors = payload.get("store_errors")
    if not (apps or daily or reviews or errors is not None):
        return {}

    import psycopg2
    import psycopg2.extras

    conn = psycopg2.connect(pg_dsn)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(STORE_SCHEMA_PATH.read_text(encoding="utf-8"))
            for app in apps:
                cur.execute(
                    """
                    INSERT INTO cockpit.store_apps AS t (store, app_id, name, live_version,
                        pending_version, status, rating_avg, rating_count, updated_at)
                    VALUES (%(store)s, %(app_id)s, %(name)s, %(live_version)s,
                        %(pending_version)s, %(status)s, %(rating_avg)s, %(rating_count)s, NOW())
                    ON CONFLICT (store, app_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        live_version = CASE WHEN EXCLUDED.status IS NULL THEN t.live_version ELSE EXCLUDED.live_version END,
                        pending_version = CASE WHEN EXCLUDED.status IS NULL THEN t.pending_version ELSE EXCLUDED.pending_version END,
                        status = COALESCE(EXCLUDED.status, t.status),
                        rating_avg = COALESCE(EXCLUDED.rating_avg, t.rating_avg),
                        rating_count = COALESCE(EXCLUDED.rating_count, t.rating_count),
                        updated_at = NOW()
                    """,
                    app,
                )
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO cockpit.store_daily (store, app_id, day, metric, value) VALUES %s
                ON CONFLICT (store, app_id, day, metric) DO UPDATE SET value = EXCLUDED.value
                """,
                [(r["store"], r["app_id"], r["day"], r["metric"], r["value"]) for r in daily],
            )
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO cockpit.store_reviews (store, app_id, review_id, rating, title, body,
                    author, territory, app_version, created_at) VALUES %s
                ON CONFLICT (store, review_id) DO UPDATE SET
                    rating = EXCLUDED.rating, title = EXCLUDED.title, body = EXCLUDED.body,
                    created_at = EXCLUDED.created_at
                """,
                [
                    (r["store"], r["app_id"], r["review_id"], r["rating"], r["title"], r["body"],
                     r["author"], r["territory"], r["app_version"], r["created_at"] or None)
                    for r in reviews
                ],
            )
            cur.execute("DELETE FROM cockpit.store_daily WHERE day < CURRENT_DATE - %s", (RETENTION_DAYS,))
            cur.execute("DELETE FROM cockpit.data_gaps WHERE area = 'apps'")
            if errors:
                cur.execute(
                    """
                    INSERT INTO cockpit.data_gaps (area, metric, reason, action, severity)
                    VALUES ('apps', 'store_abruf', %s, 'cockpit-store-export.mjs am Desktop pruefen', 'high')
                    """,
                    ("; ".join(errors)[:900],),
                )
    finally:
        conn.close()
    return {"store_apps": len(apps), "store_daily": len(daily), "store_reviews": len(reviews)}
