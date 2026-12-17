import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.command_center_lab import (
    LAB_RPC_LOOKBACK_DAYS, LAB_RPC_ROW_CAP, is_publishable_key, require_complete_lab_page,
    rpc_endpoint, summarize_recent_clicks,
)


def row(day, clicks=1, utm=True):
    return {"day": day, "is_utm": utm, "clicks": clicks, "source": "ig", "medium": "bio", "campaign": "launch"}


class LabClickAdapterTest(unittest.TestCase):
    now = datetime(2026, 12, 16, 23, 30, tzinfo=timezone.utc)  # 17 Dec in Berlin

    def test_exact_closed_berlin_days_and_non_utm_excluded(self):
        rows = [row(f"2026-12-{day}") for day in range(10, 17)]
        rows += [row("2026-12-17", 999), row("2026-12-16", 999, False), row("2026-12-09", 999)]
        metric = summarize_recent_clicks(rows, self.now)
        self.assertEqual((metric["value"], metric["start"], metric["end"]), (7, "2026-12-10", "2026-12-16"))
        self.assertEqual(metric["status"], "fresh")

    def test_missing_days_and_empty_results_never_become_zero(self):
        for rows in ([row("2026-12-10")], []):
            result = summarize_recent_clicks(rows, self.now)
            self.assertIsNone(result["value"])
            self.assertEqual(result["status"], "partial")

    def test_full_scope_can_explicitly_return_zero(self):
        rows = [row(f"2026-12-{day}", 50, False) for day in range(10, 17)]
        result = summarize_recent_clicks(rows, self.now)
        self.assertEqual((result["value"], result["status"]), (0, "fresh"))
        self.assertEqual([x["value"] for x in result["series"]["utm_closed_days"]], [0] * 7)

    def test_rejects_bad_counts_and_duplicate_dimensions(self):
        for rows in ([row("2026-12-11", -1)], [row("2026-12-11"), row("2026-12-11")]):
            with self.assertRaises(ValueError):
                summarize_recent_clicks(rows, self.now)

    def test_ordered_points_keep_gaps_and_confirmed_zero_distinct(self):
        rows = [row("2026-12-16", 4), row("2026-12-12", 8, False), row("2026-12-10", 2),
                row("2026-12-10", 3) | {"campaign": "other"}, row("2026-12-13", 0)]
        result = summarize_recent_clicks(rows, self.now)
        values = [5, None, 0, 0, None, None, 4]
        self.assertEqual(result["series"], {
            "utm_closed_days": [{"date": f"2026-12-{day}", "value": v} for day, v in zip(range(10,17), values)]
        })
        self.assertEqual((result["status"], result["value"], result["covered_days"]), ("partial", None, 4))
        result = summarize_recent_clicks([], self.now)
        self.assertTrue(all(x["value"] is None for x in result["series"]["utm_closed_days"]))

    def test_dst_window_end_and_source_lookback_avoid_partial_oldest_day(self):
        berlin = ZoneInfo("Europe/Berlin")
        # At 23:30 local on the fall-back day, the oldest closed date starts
        # 192.5 hours earlier, before even an eight-day rolling cutoff.
        autumn = datetime(2026, 10, 25, 22, 30, tzinfo=timezone.utc)
        oldest = datetime(2026, 10, 18, tzinfo=berlin).astimezone(timezone.utc)
        self.assertGreater(autumn-oldest, timedelta(days=8))
        self.assertLess(autumn-oldest, timedelta(days=LAB_RPC_LOOKBACK_DAYS))
        for now, expected in (
            (autumn, ("2026-10-18", "2026-10-24")),
            (datetime(2026, 3, 29, 22, 30, tzinfo=timezone.utc), ("2026-03-23", "2026-03-29")),
        ):
            result = summarize_recent_clicks([], now)
            points = result["series"]["utm_closed_days"]
            self.assertEqual((points[0]["date"], points[-1]["date"]), expected)
            self.assertEqual((result["start"], result["end"]), expected)
            self.assertEqual(len({p["date"] for p in points}), 7)

    def test_refuses_unproven_or_truncated_postgrest_page(self):
        require_complete_lab_page([], "*/0")
        require_complete_lab_page([row("2026-12-11")], "0-0/1")
        for malformed in (None, "0-0/*", "0-0/2", "1-1/1", "*/0", "0-1/2"):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                require_complete_lab_page([row("2026-12-11")], malformed)
        with self.assertRaises(ValueError):
            require_complete_lab_page([{}] * (LAB_RPC_ROW_CAP + 1), f"0-{LAB_RPC_ROW_CAP}/{LAB_RPC_ROW_CAP+1}")
        for malformed in (row("20261211"), row("2026-12-11", True), row("2026-12-11") | {"source":123}):
            with self.assertRaises(ValueError):
                summarize_recent_clicks([malformed], self.now)

    def test_only_publishable_key_and_fixed_recipient(self):
        self.assertTrue(is_publishable_key("sb_publishable_Example"))
        self.assertFalse(is_publishable_key("sb_secret_Example"))
        self.assertFalse(is_publishable_key("a.b.c"))
        self.assertEqual(rpc_endpoint("https://abcdefghijklmnopqrst.supabase.co/"),
                         "https://abcdefghijklmnopqrst.supabase.co/rest/v1/rpc/lab_clicks_daily")
        with self.assertRaises(ValueError):
            rpc_endpoint("https://abcdefghijklmnopqrst.supabase.co.evil.example")
