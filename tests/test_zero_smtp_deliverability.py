"""Zero-SMTP deliverability: SPRT/Wilson pause rule, 5.1.1 vs 5.7.x split, lab adapter.

Offline: no sockets, no mail.  The lab CLI is exercised only through a tiny stub
package written into tmp_path (plus the real lab when QUICKLY_LAB_DIR_FOR_TESTS is set).
"""
from __future__ import annotations

import json
import os
import textwrap

import pytest
from sqlalchemy import select

from app import deliverability_lab as lab
from app.blocklist import is_blocked
from app.bounces import classify_bounce_detail, record_bounce, record_dsn_bounce
from app.models import BounceEvent
from app.pause_rule import (
    HARD_RATES,
    POLICY_RATES,
    SPRT_MIN_SENT,
    sprt_crossed,
    stream_verdict,
    wilson_lower,
)
from app.warmup import auto_pause_reason, health_thresholds, inbox_health

TH = dict(window_days=14, min_sends=20, max_bounce_rate=0.03, max_complaint_rate=0.003, max_policy_rate=0.05)


def _health(sends, hard=0, policy=0, complaints=0):
    return {
        "sends": sends, "hard_bounces": hard, "policy_blocks": policy, "complaints": complaints,
        "bounce_rate": hard / sends, "policy_rate": policy / sends, "complaint_rate": complaints / sends,
    }


# ── pause rule ──────────────────────────────────────────────────────────────

def test_wilson_bounds():
    assert wilson_lower(0, 0) == 0.0
    assert wilson_lower(9, 41) > 0.03          # 22 % of 41 is clearly above 3 %
    assert wilson_lower(1, 20) < 0.03          # one bounce in 20 is noise
    assert 0 <= wilson_lower(20, 20) <= 1


def test_sprt_needs_minimum_sample():
    assert not sprt_crossed(SPRT_MIN_SENT - 1, 10, HARD_RATES)
    assert sprt_crossed(SPRT_MIN_SENT, 10, HARD_RATES)
    assert not sprt_crossed(200, 3, HARD_RATES)


def test_legacy_vs_sprt_on_small_noise(monkeypatch):
    # 1 hard bounce in 20 = 5 % > 3 %: legacy pauses, SPRT/Wilson keeps sending.
    assert stream_verdict(20, 1, HARD_RATES, max_rate=0.03, min_sends=20, mode="legacy")
    assert stream_verdict(20, 1, HARD_RATES, max_rate=0.03, min_sends=20, mode="sprt") is None


def test_sprt_default_catches_campaign_9_shape():
    # real shape: 9 bounces in 41 sends, below the SPRT minimum of 50 -> Wilson early stop.
    assert stream_verdict(41, 9, HARD_RATES, max_rate=0.03, min_sends=20, mode="sprt") == "wilson"


def test_hard_and_policy_are_separate_alarms():
    hard = auto_pause_reason(_health(60, hard=9), TH)
    policy = auto_pause_reason(_health(60, policy=12), TH)
    assert hard and "hard bounce (5.1.x)" in hard and "policy" not in hard
    assert policy and "policy block (5.7.x)" in policy and "hard bounce" not in policy
    # below both limits
    assert auto_pause_reason(_health(200, hard=3, policy=4), TH) is None


def test_complaints_still_pause():
    assert "complaint rate" in auto_pause_reason(_health(100, complaints=2), TH)


def test_policy_stream_is_less_sensitive_than_hard():
    # 3 % policy blocks are tolerated (limit 5 %), 3 % hard bounces are the limit.
    assert auto_pause_reason(_health(100, policy=3), TH) is None


def test_mode_env_defaults_to_sprt(monkeypatch):
    from app.pause_rule import pause_rule_mode
    monkeypatch.delenv("QUICKLY_PAUSE_RULE", raising=False)
    assert pause_rule_mode() == "sprt"
    monkeypatch.setenv("QUICKLY_PAUSE_RULE", "legacy")
    assert pause_rule_mode() == "legacy"
    monkeypatch.setenv("QUICKLY_PAUSE_RULE", "nonsense")
    assert pause_rule_mode() == "sprt"


# ── classification ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("550 5.1.1 <a@b.de>: Recipient address rejected: User unknown", "hard"),
    ("554 5.7.1 Service unavailable; Client host blocked using zen.spamhaus.org", "policy"),
    ("550 5.7.1 Message rejected due to URL on blocklist", "policy"),
    ("554 Message refused: sender listed at spamhaus", "policy"),
    ("550 5.4.4 Unable to route", "hard"),
    ("452 4.2.2 Mailbox full", "soft"),
    ("421 4.7.0 Try again later", "soft"),
    ("554 no such user here", "hard"),
])
def test_classify_bounce_detail(text, expected):
    assert classify_bounce_detail(text) == expected


def test_split_flag_off_keeps_old_behaviour(monkeypatch):
    monkeypatch.setenv("QUICKLY_SPLIT_POLICY_BOUNCES", "0")
    assert classify_bounce_detail("554 5.7.1 blocked using zen.spamhaus.org") == "hard"


@pytest.mark.asyncio
async def test_policy_bounce_does_not_blocklist_address(session):
    res = await record_bounce(session, "Good@Example.com", "policy", inbox_id=None, source="dsn",
                              reason="554 5.7.1 blocked using zen.spamhaus.org")
    assert res["blocklisted"] is False
    assert not await is_blocked(session, "good@example.com")
    kinds = (await session.execute(select(BounceEvent.kind))).scalars().all()
    assert kinds == ["policy"]


@pytest.mark.asyncio
async def test_dsn_policy_returns_policy_and_hard_still_blocklists(session):
    assert await record_dsn_bounce(session, "p@example.com", None, "550 5.7.1 URL listed at spamhaus") == "policy"
    assert await record_dsn_bounce(session, "h@example.com", None, "550 5.1.1 user unknown") == "hard"
    assert not await is_blocked(session, "p@example.com")
    assert await is_blocked(session, "h@example.com")


@pytest.mark.asyncio
async def test_inbox_health_counts_policy_apart(session):
    from tests.conftest import make_email_log, make_inbox, make_lead, make_campaign
    inbox = await make_inbox(session)
    for i in range(60):
        lead = await make_lead(session, email=f"l{i}@example.com")
        campaign = await make_campaign(session)
        await make_email_log(session, campaign_id=campaign.id, lead_id=lead.id, inbox_id=inbox.id)
    for i in range(12):
        await record_bounce(session, f"x{i}@example.com", "policy", inbox_id=inbox.id, source="dsn", reason="5.7.1 blocklist")
    await session.commit()
    h = await inbox_health(session, inbox)
    assert h["policy_blocks"] == 12 and h["hard_bounces"] == 0
    reason = auto_pause_reason(h, health_thresholds())
    assert reason and "policy block (5.7.x)" in reason


# ── lab adapter ─────────────────────────────────────────────────────────────

def _stub_lab(tmp_path, body: str):
    pkg = tmp_path / "deliverability_engine"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text(textwrap.dedent(body))
    return tmp_path


def test_adapter_disabled_and_missing_dir_fail_safe(monkeypatch, tmp_path):
    monkeypatch.delenv("QUICKLY_LAB_PRECHECK", raising=False)
    assert lab.lab_enabled() is False
    monkeypatch.delenv("QUICKLY_LAB_DIR", raising=False)
    assert lab.check_recipient("a@example.com").available is False
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(tmp_path / "nope"))
    assert lab.check_recipient("a@example.com").available is False


def test_adapter_reads_stub_result_and_drop_blocks(monkeypatch, tmp_path):
    out = {"results": [{"action": "DROP", "reasons": ["role_noreply"]}]}
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(_stub_lab(tmp_path, f"import sys; sys.stdin.read(); print({json.dumps(out)!r})")))
    res = lab.check_recipient("noreply@example.com")
    assert res.available and res.action == "DROP" and res.reasons == ["role_noreply"] and res.blocks


def test_adapter_non_blocking_actions_and_garbage(monkeypatch, tmp_path):
    out = {"results": [{"action": "QUARANTINE", "reasons": ["dns_unknown"]}]}
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(_stub_lab(tmp_path, f"print({json.dumps(out)!r})")))
    res = lab.check_recipient("a@example.com")
    assert res.available and not res.blocks
    bad = tmp_path / "bad"
    bad.mkdir()
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(_stub_lab(bad, "print('not json')")))
    assert lab.check_recipient("a@example.com").available is False
    crash = tmp_path / "crash"
    crash.mkdir()
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(_stub_lab(crash, "raise SystemExit(2)")))
    assert lab.check_recipient("a@example.com").available is False


@pytest.mark.skipif(not os.getenv("QUICKLY_LAB_DIR_FOR_TESTS"), reason="real lab checkout not configured")
def test_adapter_with_real_lab(monkeypatch):
    monkeypatch.setenv("QUICKLY_LAB_DIR", os.environ["QUICKLY_LAB_DIR_FOR_TESTS"])
    res = lab.check_recipient("info@example.de")
    assert res.available and res.action


@pytest.mark.asyncio
async def test_precheck_hook_is_off_by_default_and_drop_skips_when_on(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from app.send_precheck import _lab_skip
    lead = SimpleNamespace(id=5, email="a@example.com")
    monkeypatch.delenv("QUICKLY_LAB_PRECHECK", raising=False)
    assert await _lab_skip(lead) == (False, "")
    out = {"results": [{"action": "DROP", "reasons": ["hard_mailbox"]}]}
    monkeypatch.setenv("QUICKLY_LAB_PRECHECK", "1")
    monkeypatch.setenv("QUICKLY_LAB_DIR", str(_stub_lab(tmp_path, f"print({json.dumps(out)!r})")))
    assert await _lab_skip(lead) == (True, "lab:hard_mailbox")
