"""Pre-send address check (app/email_check.py, app/send_precheck.py) and the
recheck_campaign_leads MCP tool.  DNS is always mocked; no network, no mail."""
import json

import pytest
from sqlalchemy import func, select

import app.email_check as ec
from app.app_settings import EMAIL_PRECHECK_RISKY_POLICY, put_setting
from app.mcp_campaigns import recheck_campaign_leads_core
from app.mcp_leads import leads_mcp
from app.models import CampaignLead, CampaignStartLog, Lead, QueueSlot
from tests.conftest import make_campaign, make_campaign_lead, make_lead
from tests.test_deliverability_defaults import _setup_slot, sent  # noqa: F401  (fixture)
import app.jobs as jobs_mod

DNS = {
    "dead.example": ec.DOMAIN_NONE,
    "nomx.example": ec.DOMAIN_A,
    "flaky.example": ec.DOMAIN_UNKNOWN,
}


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    async def lookup(domain):
        return DNS.get(domain, ec.DOMAIN_MX)

    monkeypatch.setattr(ec, "_dns_lookup", lookup)
    ec.clear_cache()


# ── classification ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_statuses_and_reasons():
    r = await ec.check_emails([
        "max@firma.de", "info@firma.de", "bad@@x.de", "max@dead.example", "max@nomx.example",
        "max@flaky.example", "max@gmial.com", "x@mailinator.com",
    ])
    assert r["max@firma.de"].status == "valid"
    assert r["info@firma.de"].status == "risky" and "role" in r["info@firma.de"].reason
    assert r["bad@@x.de"].status == "invalid"
    assert r["max@dead.example"].status == "invalid"
    assert r["max@nomx.example"].status == "risky"
    assert r["max@flaky.example"].status == "unknown"  # DNS failure is never invalid
    t = r["max@gmial.com"]
    assert t.status == "risky" and t.suggestion == "max@gmail.com" and "typo_domain" in t.flags
    assert r["x@mailinator.com"].status == "risky" and r["x@mailinator.com"].skip_reason == "disposable"


@pytest.mark.asyncio
@pytest.mark.parametrize("local", ["jobs", "karriere", "bewerbung", "bewerbungen", "Careers", "personal", "hr"])
async def test_hiring_addresses_are_not_risky(local):
    res = await ec.check_email(f"{local}@firma.de")
    assert res.status == "valid" and "role" in res.flags and "hiring" in res.flags


@pytest.mark.asyncio
async def test_role_typo_unknown_domain_combination_is_risky_not_unknown():
    res = await ec.check_email("info@flaky.example")
    assert res.status == "risky"  # a concrete risk beats "DNS failed"


@pytest.mark.asyncio
async def test_real_domains_next_to_typos_untouched():
    for good in ("a@gmx.at", "a@gmx.ch", "a@gmail.com", "a@web.de"):
        assert (await ec.check_email(good)).status == "valid"


@pytest.mark.asyncio
async def test_dns_cache_one_lookup_per_domain(monkeypatch):
    calls = []

    async def lookup(domain):
        calls.append(domain)
        return ec.DOMAIN_MX

    monkeypatch.setattr(ec, "_dns_lookup", lookup)
    ec.clear_cache()
    await ec.check_emails(["a@x.de", "b@x.de"])
    await ec.check_email("c@x.de")
    assert calls == ["x.de"]


@pytest.mark.asyncio
async def test_dns_crash_is_unknown(monkeypatch):
    async def boom(domain):
        raise RuntimeError("resolver exploded")

    monkeypatch.setattr(ec, "_dns_lookup", boom)
    ec.clear_cache()
    assert (await ec.check_email("a@y.de")).status == "unknown"


# ── send time ───────────────────────────────────────────────────────────────

async def _lead_and_cl(session, slot, email):
    cl = await session.get(CampaignLead, slot.campaign_lead_id)
    lead = await session.get(Lead, cl.lead_id)
    lead.email = email
    await session.flush()
    return cl, lead


async def _slots(session):
    return (await session.execute(select(func.count(QueueSlot.id)))).scalar()


@pytest.mark.asyncio
async def test_invalid_is_not_sent_but_marked(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    cl, lead = await _lead_and_cl(session, slot, "max@dead.example")
    await jobs_mod.send_slot_job(slot.id)
    assert sent == []
    await session.refresh(cl)
    await session.refresh(lead)
    assert cl.sending_paused is True and cl.enrollment_status == "active"
    assert lead.email_check_status == "invalid" and "no mail" in lead.email_check_reason
    assert await _slots(session) == 0
    assert (await session.get(Lead, lead.id)) is not None  # nothing deleted


@pytest.mark.asyncio
async def test_risky_sent_by_default_skipped_with_policy(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    _, lead = await _lead_and_cl(session, slot, "info@firma.de")
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1 and lead.email_check_status == "risky"


@pytest.mark.asyncio
async def test_risky_skipped_with_policy_skip(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    cl, _lead = await _lead_and_cl(session, slot, "info@firma.de")
    await put_setting(session, EMAIL_PRECHECK_RISKY_POLICY, "skip")
    await jobs_mod.send_slot_job(slot.id)
    assert sent == [] and cl.sending_paused is True and await _slots(session) == 0


@pytest.mark.asyncio
async def test_hiring_address_sent_even_with_skip_policy(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    await _lead_and_cl(session, slot, "karriere@firma.de")
    await put_setting(session, EMAIL_PRECHECK_RISKY_POLICY, "skip")
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_dns_failure_sends_even_with_skip_policy(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    cl, lead = await _lead_and_cl(session, slot, "max@flaky.example")
    await put_setting(session, EMAIL_PRECHECK_RISKY_POLICY, "skip")
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1 and cl.sending_paused is False and lead.email_check_status == "unknown"


@pytest.mark.asyncio
async def test_check_crash_fails_open(session, sent, monkeypatch):  # noqa: F811
    import app.send_precheck as sp

    async def boom(email):
        raise RuntimeError("x")

    monkeypatch.setattr(sp, "check_email", boom)
    _, slot = await _setup_slot(session, "Hallo")
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_known_catch_all_overlay(session, sent):  # noqa: F811
    _, slot = await _setup_slot(session, "Hallo")
    cl, lead = await _lead_and_cl(session, slot, "max@firma.de")
    lead.email_verification_status = "catch_all"
    await jobs_mod.send_slot_job(slot.id)
    assert len(sent) == 1 and lead.email_check_status == "catch_all"


# ── MCP recheck ─────────────────────────────────────────────────────────────

async def _campaign_with(session, emails):
    camp = await make_campaign(session, name="K")
    cls = []
    for e in emails:
        lead = await make_lead(session, email=e)
        cls.append(await make_campaign_lead(session, camp.id, lead.id))
    await session.flush()
    return camp, cls


EMAILS = ["ok@firma.de", "info@firma.de", "x@dead.example", "max@gmial.com", "jobs@firma.de"]


@pytest.mark.asyncio
async def test_recheck_requires_approval_and_audits(session):
    camp, _ = await _campaign_with(session, EMAILS)
    for bad in (None, "true", False, 1):
        out = await recheck_campaign_leads_core(session, camp.id, bad)
        assert out["ok"] is False
    out = await recheck_campaign_leads_core(session, 99999, True)
    assert out["ok"] is False
    rows = (await session.execute(
        select(CampaignStartLog).where(CampaignStartLog.action == "recheck_campaign_leads"))).scalars().all()
    assert len(rows) == 5


@pytest.mark.asyncio
async def test_recheck_dry_run_changes_nothing(session):
    camp, cls = await _campaign_with(session, EMAILS)
    out = await recheck_campaign_leads_core(session, camp.id, True)  # dry_run default true
    assert out["ok"] and out["dry_run"] is True and out["checked"] == 5
    assert out["counts"] == {"valid": 2, "risky": 2, "catch_all": 0, "invalid": 1, "unknown": 0}
    assert out["would_pause_sending"] == 1 and out["recalculation_needed"] is False
    assert any(s.get("suggestion") == "max@gmail.com" for s in out["samples"]["risky"])
    leads = (await session.execute(select(Lead))).scalars().all()
    assert all(l.email_check_status is None for l in leads)
    assert all(not cl.sending_paused for cl in cls)


@pytest.mark.asyncio
async def test_recheck_apply_pauses_invalid_only_by_default(session):
    camp, cls = await _campaign_with(session, EMAILS)
    out = await recheck_campaign_leads_core(session, camp.id, True, dry_run=False)
    assert out["ok"] and out["paused_sending"] == 1 and out["recalculation_needed"] is True
    await session.flush()
    paused = [cl for cl in cls if cl.sending_paused]
    assert len(paused) == 1 and paused[0].id == cls[2].id
    by = {l.email: l for l in (await session.execute(select(Lead))).scalars().all()}
    assert by["x@dead.example"].email_check_status == "invalid"
    assert by["max@gmial.com"].email_check_suggestion == "max@gmail.com"
    assert by["jobs@firma.de"].email_check_status == "valid"
    assert len(by) == 5  # nothing deleted

    await put_setting(session, EMAIL_PRECHECK_RISKY_POLICY, "skip")
    out = await recheck_campaign_leads_core(session, camp.id, True, dry_run=False)
    assert out["paused_sending"] == 2  # the two risky ones; invalid was already paused


@pytest.mark.asyncio
async def test_recheck_skips_finished_enrollments(session):
    camp, cls = await _campaign_with(session, ["x@dead.example"])
    cls[0].enrollment_status = "bounced"
    await session.flush()
    out = await recheck_campaign_leads_core(session, camp.id, True)
    assert out["checked"] == 0


@pytest.mark.asyncio
async def test_recheck_tool_registered_and_dry_run_default(engine, session):
    camp, _ = await _campaign_with(session, EMAILS)
    await session.commit()
    assert "recheck_campaign_leads" in {t.name for t in await leads_mcp.list_tools()}
    res = await leads_mcp.call_tool("recheck_campaign_leads", {"campaign_id": camp.id, "approved_by_safak": True})
    if isinstance(res, tuple):
        res = res[0]
    out = json.loads(res[0].text)
    assert out["ok"] and out["dry_run"] is True
