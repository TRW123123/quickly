"""Tests for app.tracking — inject_tracking_html and helpers.

The module is intentionally free of DB/async dependencies so all tests are
plain synchronous unit tests with no fixtures required.
"""
from __future__ import annotations

import re

import pytest

from app.tracking import (
    PIXEL_GIF,
    inject_tracking_html,
    make_tracking_token,
)

BASE = "https://track.example.com"


# ---------------------------------------------------------------------------
# PIXEL_GIF constant
# ---------------------------------------------------------------------------


class TestPixelGif:
    def test_is_bytes(self):
        assert isinstance(PIXEL_GIF, bytes)

    def test_starts_with_gif_header(self):
        # All GIF files start with "GIF8"
        assert PIXEL_GIF[:4] == b"GIF8"

    def test_non_empty(self):
        assert len(PIXEL_GIF) > 0


# ---------------------------------------------------------------------------
# make_tracking_token
# ---------------------------------------------------------------------------


class TestMakeTrackingToken:
    def test_returns_string(self):
        assert isinstance(make_tracking_token(), str)

    def test_non_empty(self):
        assert len(make_tracking_token()) > 0

    def test_url_safe_characters_only(self):
        token = make_tracking_token()
        assert re.match(r'^[A-Za-z0-9_\-]+$', token), f"Unsafe chars in token: {token}"

    def test_unique_each_call(self):
        tokens = {make_tracking_token() for _ in range(50)}
        assert len(tokens) == 50, "Collision detected in 50 tokens"


# ---------------------------------------------------------------------------
# inject_tracking_html — click tracking
# ---------------------------------------------------------------------------


# ── inject_tracking_html is permanently disabled (hard block 2027-01-02) ────

class TestInjectionDisabled:
    HTML = (
        '<html><body><p><a href="https://example.com/x">x</a> https://example.com/bare</p>'
        "</body></html>"
    )

    @pytest.mark.parametrize("opens", [True, False])
    @pytest.mark.parametrize("clicks", [True, False])
    def test_returns_html_unchanged_and_no_links(self, opens, clicks):
        out, pairs = inject_tracking_html(
            self.HTML, 42, "https://tracking.example.com/",
            track_opens=opens, track_clicks=clicks, open_token="tok",
        )
        assert out == self.HTML
        assert pairs == []
        assert "<img" not in out and "/c/" not in out and "/o/" not in out
