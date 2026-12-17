import unittest
from datetime import datetime, timezone

from app.command_center_lab import is_publishable_key, rpc_endpoint, summarize_recent_clicks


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
        self.assertEqual(summarize_recent_clicks(rows, self.now)["value"], 0)

    def test_rejects_bad_counts_and_duplicate_dimensions(self):
        for rows in ([row("2026-12-11", -1)], [row("2026-12-11"), row("2026-12-11")]):
            with self.assertRaises(ValueError):
                summarize_recent_clicks(rows, self.now)

    def test_only_publishable_key_and_fixed_recipient(self):
        self.assertTrue(is_publishable_key("sb_publishable_Example"))
        self.assertFalse(is_publishable_key("sb_secret_Example"))
        self.assertFalse(is_publishable_key("a.b.c"))
        self.assertEqual(rpc_endpoint("https://abcdefghijklmnopqrst.supabase.co/"),
                         "https://abcdefghijklmnopqrst.supabase.co/rest/v1/rpc/lab_clicks_daily")
        with self.assertRaises(ValueError):
            rpc_endpoint("https://abcdefghijklmnopqrst.supabase.co.evil.example")
