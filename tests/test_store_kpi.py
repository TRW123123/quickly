from datetime import date, datetime

from app.services.store_kpi_service import build_store_view


def test_store_view_sums_period_and_keeps_latest_levels():
    apps = [{"store": "google", "app_id": "a", "name": "A", "live_version": "1.0", "pending_version": "1.1",
             "status": "Eingereicht", "rating_avg": None, "rating_count": None, "updated_at": datetime(2026, 1, 31)}]
    row = lambda d, m, v: {"store": "google", "app_id": "a", "day": date(2026, 1, d), "metric": m, "value": v}
    daily = [row(10, "downloads", 5), row(28, "downloads", 2), row(29, "downloads", 3),
             row(28, "active_devices", 40), row(29, "active_devices", 41)]
    view = build_store_view(apps, daily, [], [], "7d", date(2026, 1, 31))
    store = view["apps"][0]["stores"]["google"]
    assert store["metrics"] == {"downloads": 5, "active_devices": 41}
    assert view["totals"]["downloads"] == 5
    assert view["totals"]["active_devices"] == 41
    assert [p["google"] for p in view["series"]] == [2, 3]
