"""Bounce pause rule: Wilson early-stop + SPRT, hard (5.1.1) and policy (5.7.x) apart.

Mirrors ``deliverability_engine.pause`` of ``mail-deliverability-lab`` (two
one-sided Bernoulli likelihood-ratio tests) and adds a Wilson lower-bound
early-stop so a clearly bad inbox is still caught before 50 sends.

``QUICKLY_PAUSE_RULE``: ``sprt`` (default) or ``legacy`` (plain ``rate > max`` once
``min_sends`` is reached, the old 3 %-at-20 rule).  Pure functions, no I/O.
"""
from __future__ import annotations

import os
from math import log, log1p, sqrt
from typing import Optional

SPRT_MIN_SENT = 50
SPRT_ALPHA = 0.025  # per stream; two streams -> <= 5 % false stop per campaign
LOG_BOUNDARY = -log(SPRT_ALPHA)
HARD_RATES = (0.03, 0.09)    # p0 (acceptable), p1 (unacceptable) for 5.1.1 style bounces
POLICY_RATES = (0.05, 0.15)  # same for 5.7.x policy blocks
WILSON_Z = 1.96              # 95 %
WILSON_MIN_SENT = 20


def pause_rule_mode() -> str:
    raw = os.getenv("QUICKLY_PAUSE_RULE", "sprt").strip().lower()
    return raw if raw in ("sprt", "legacy") else "sprt"


def wilson_lower(k: int, n: int, z: float = WILSON_Z) -> float:
    """Lower bound of the Wilson score interval for k events in n trials."""
    if n <= 0:
        return 0.0
    p = k / n
    z2 = z * z
    centre = p + z2 / (2 * n)
    margin = z * sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return max(0.0, (centre - margin) / (1 + z2 / n))


def sprt_crossed(n: int, k: int, rates: tuple[float, float]) -> bool:
    """True when the likelihood ratio favours the bad rate and n >= SPRT_MIN_SENT."""
    if n < SPRT_MIN_SENT or k <= 0:
        return False
    p0, p1 = rates
    llr = k * log(p1 / p0) + (n - k) * (log1p(-p1) - log1p(-p0))
    return llr >= LOG_BOUNDARY


def stream_verdict(
    n: int, k: int, rates: tuple[float, float], *, max_rate: float, min_sends: int, mode: Optional[str] = None
) -> Optional[str]:
    """``None`` (keep sending) or a short reason why this stream trips."""
    mode = mode or pause_rule_mode()
    if n < max(1, min_sends) or k <= 0:
        return None
    if mode == "legacy":
        return "rate above limit" if k / n > max_rate else None
    if sprt_crossed(n, k, rates):
        return "sprt"
    if n >= WILSON_MIN_SENT and wilson_lower(k, n) > max_rate:
        return "wilson"
    return None
