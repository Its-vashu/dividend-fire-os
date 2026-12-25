"""Guard: the daily Telegram brief must carry the owner's headline KPIs — WITHOUT
broadcasting the absolute rupee net worth.

Why: a brief can be delivered fine (outputs/.notify_enabled = 1) and still carry the
wrong payload — many sections, but none with net worth, monthly dividend, goal % or SIP,
which are the numbers the reader actually wants.

Three things are locked here and must never regress:
  1. The KPI block EXISTS and is the first content block of the message.
  2. It emits PERCENTAGES / DELTAS / STATES only — never the absolute rupee net worth.
     Telegram is a third-party broadcast channel (Rule #10 data sovereignty).
  3. Every number carries its artifact's age; missing/stale artifacts say so instead of
     printing a stale number as current (Rule #1 / #65).
"""
import os
import re
import sys
import importlib.util
from datetime import datetime, timezone, timedelta

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

NET_WORTH = 512345.5   # the value in the seeded money_cockpit.json


def _load_brief():
    spec = importlib.util.spec_from_file_location(
        "_brief_kpi_under_test", os.path.join(_ROOT, "scripts", "autonomous_brief.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ist():
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


def _files(stamp):
    """Canonical artifacts shaped exactly like the real ones, stamped `stamp`."""
    return {
        "outputs/reports/money_cockpit.json": {
            "_meta": {"artifact_type": "derived", "last_verified": stamp},
            "generated": stamp[:10] + " 20:46",
            "net_worth": NET_WORTH,
            "networth_breakdown": {
                "equity": {"value": 307000.0, "pct": 59.9},
                "mutual_funds": {"value": 197345.5, "pct": 38.5},
                "us_stocks": {"value": 8000.0, "pct": 1.6},
            },
            "emergency": {"funded_pct": 100.0, "ok": True},
        },
        "outputs/reports/dividend_roadmap.json": {
            "_meta": {"artifact_type": "canonical", "last_verified": stamp},
            "target_monthly": 25000,
            "progress_pct": 1.24,
            "current_state": {"monthly_dividend": 310.5, "capital_gain_pct": 15.4},
            "trajectory": {"days_tracked": 90, "growth_pct": 60.0},
        },
        "outputs/reports/goal_timeline.json": {
            "_meta": {"artifact_type": "canonical", "last_verified": stamp},
            "target_monthly_real": 50000.0,          # the STRETCH mission — must NOT be shown
            "years_to_goal": {"p50": 33.1, "p10": 28.2, "p90": 38.4},
            "primary_goal": {                        # the STATED goal — this is the headline
                "target_monthly_real": 25000.0,
                "target_source": "outputs/reports/dividend_roadmap.json:target_monthly (canonical)",
                "swr": {"plan_pct": 3.5, "needed_corpus_plan": 8571429},
                "at_running_sip": {"monthly": 4000.0, "stepup_real_pct": 0.0,
                                   "years_det": 40.2,
                                   "years_mc": {"p10": 30.1, "p50": 43.5, "p90": 65.8}},
                "at_configured_sip": {"monthly": 4000.0, "stepup_real_pct": 10.0,
                                      "years_det": 26.3,
                                      "years_mc": {"p10": 22.4, "p50": 27.1, "p90": 31.9}},
                "cost_of_the_stepup_assumption_years": 15.0,
            },
        },
        "assets.json": {
            "updated_at": stamp,
            "mf": [
                {"name": "Dsp Smallcap", "sip_amount": 1000.0},
                {"name": "Uti Nifty Next 50 Index", "sip_amount": 3000.0},
                {"name": "Demo Smallcap", "sip_amount": 0.0,
                 "sip_paused_until": "2027-02-28", "sip_amount_when_resumed": 1000.0},
                {"name": "Edelweiss Midcap", "sip_amount": 0.0},
            ],
        },
        "outputs/reports/system_health.json": {
            "generated": stamp[:10] + " 17:40",
            "health_score": 97, "verdict": "HEALTHY",
            "artifacts": {"fresh": 61, "total": 62},
        },
    }


@pytest.fixture
def kpi(monkeypatch):
    """Render _kpi_lines against seeded artifacts stamped `age_days` ago."""
    def _render(age_days=0, files=None):
        brief = _load_brief()
        stamp = (_ist() - timedelta(days=age_days)).strftime("%Y-%m-%dT%H:%M:%S")
        seeded = _files(stamp) if files is None else files
        monkeypatch.setattr(brief, "_load", lambda rel: seeded.get(rel))
        return "\n".join(brief._kpi_lines(_ist()))
    return _render


def _numbers(text):
    """Every numeric token in the text, commas stripped (1,23,456.78 -> 123456.78)."""
    return [float(t.replace(",", "")) for t in re.findall(r"\d[\d,]*\.?\d*", text)]


def test_kpi_block_exists_and_leads_the_brief():
    """These numbers must be the first thing shown on the phone."""
    brief = _load_brief()
    lines = [ln for ln in brief.build().splitlines() if ln.strip()]
    idx = [i for i, ln in enumerate(lines) if "KPI" in ln]
    assert idx, "brief carries no KPI block at all"
    assert idx[0] <= 3, f"KPI block is buried at line {idx[0]}, must lead the message"


def test_absolute_rupee_net_worth_is_never_broadcast(kpi):
    """Telegram is a third-party channel (Rule #10). Percentages yes, position size no."""
    out = kpi()
    leaked = [n for n in _numbers(out) if NET_WORTH * 0.90 <= n <= NET_WORTH * 1.10]
    assert not leaked, f"absolute net worth leaked into the brief: {leaked}"
    assert not re.search(r"\d\.?\d*\s*(L\b|lakh|Lakh|Cr\b)", out), \
        "net worth leaked in lakh/crore shorthand"
    assert "%" in out, "block must still carry the percentage view"


def test_missing_artifacts_say_so_instead_of_vanishing(kpi):
    """Rule #1/#65: absence must be disclosed, never silently skipped."""
    out = kpi(files={})
    assert out.strip(), "with no artifacts the block vanished silently"
    low = out.lower()
    assert "missing" in low or "nahi mila" in low, \
        "missing artifacts must be named, not silently dropped"


def test_stale_artifacts_are_flagged_not_printed_as_current(kpi):
    """An 11-day-old number must never be relayed as today's position."""
    low = kpi(age_days=11).lower()
    assert "stale" in low or "purana" in low, "stale artifacts were relayed as current"
    assert "11d" in low, "the actual age must be shown, not just a stale flag"


def test_every_kpi_bullet_carries_its_artifact_age(kpi):
    """No number without its age — the owner must see how old each figure is."""
    bullets = [ln for ln in kpi().splitlines() if ln.startswith("•")]
    assert len(bullets) >= 4, f"expected the KPI bullets, got {len(bullets)}"
    for b in bullets:
        assert re.search(r"\(\d+d[^)]*\)", b), f"bullet carries no artifact age: {b}"


def test_sip_counts_only_what_is_actually_running(kpi):
    """assets.json is the authority: Rs 4,000 running; the paused Rs 1,000 is not."""
    sip = [ln for ln in kpi().splitlines() if ln.startswith("•") and "SIP running" in ln]
    assert sip, "no SIP line"
    assert "4,000" in sip[0], f"running SIP must read Rs 4,000: {sip[0]}"
    assert "5,000" not in sip[0], "paused SIP must not be counted as running"
    assert "paus" in sip[0].lower(), "the paused SIP must still be disclosed"


def test_dividend_is_shown_against_the_25k_goal(kpi):
    div = [ln for ln in kpi().splitlines() if "ividend" in ln]
    assert div, "no dividend line"
    assert "1.2" in div[0] and "25,000" in div[0], f"dividend vs goal missing: {div[0]}"


def test_dates_use_the_house_format(kpi):
    """Rule #23: 28-Feb-2027, never the ambiguous 2027-02-28."""
    sip = [ln for ln in kpi().splitlines()
           if ln.startswith("•") and "SIP running" in ln][0]
    assert "28-Feb-2027" in sip, f"paused-SIP date not in DD-MMM-YYYY: {sip}"


def test_kpi_block_survives_the_4096_char_trim(monkeypatch):
    """The brief runs ~30 chars under Telegram's cap. When a busy day forces the
    trimmer to shed bullets, it must shed the INFO-ONLY tail — never the scoreboard."""
    brief = _load_brief()
    seeded = _files(_ist().strftime("%Y-%m-%dT%H:%M:%S"))     # its own data, no local files
    monkeypatch.setattr(brief, "_load", lambda rel: seeded.get(rel))
    monkeypatch.setattr(brief, "_deep_value_lines",
                        lambda ist: ["• " + "x" * 120 for _ in range(60)])
    msg = brief.build()
    assert len(msg) <= brief.TELEGRAM_LIMIT, "trimmer failed to fit the message"
    assert "KPI" in msg, "the KPI header was trimmed away"
    assert "SIP running" in msg and "Dividend:" in msg, \
        "KPI bullets were trimmed before the low-value tail"


def _goal_line(out):
    return [ln for ln in out.splitlines() if ln.startswith("•") and "Goal" in ln][0]


def test_the_goal_line_shows_the_stated_25k_goal_not_the_50k_stretch(kpi):
    """The phone must headline the goal the user SET.
    goal_timeline also carries a Rs 50,000 stretch mission; broadcasting that as 'the
    goal' would answer a question nobody asked."""
    line = _goal_line(kpi())
    assert "25,000" in line, f"goal line does not show the stated Rs 25,000 goal: {line}"
    assert "50,000" not in line, f"the Rs 50,000 stretch target leaked into the headline: {line}"


def test_the_goal_line_uses_the_sip_actually_running_not_the_stepup_scenario(kpi):
    """40.2y (flat, real) is the honest answer; 26.3y assumes a 10%/yr real step-up, i.e.
    a career. The honest number is the headline; the optimistic one must not be."""
    line = _goal_line(kpi())
    assert "40.2" in line or "43.5" in line, f"headline is not the running-SIP answer: {line}"
    assert "26.3" not in line, "the step-up scenario must not be the headline number"


def test_the_goal_line_names_the_withdrawal_rate_it_assumes(kpi):
    """A years-to-goal figure is meaningless without the withdrawal rate behind it."""
    assert "3.5%" in _goal_line(kpi()), "the plan withdrawal rate is not disclosed"


def test_the_stepup_alternative_is_disclosed_not_hidden(kpi):
    """Publishing only the worse number would hide a real, actionable lever. Show both —
    but label the better one as what it costs: a career change."""
    out = kpi()
    assert "26.3" in out, "the step-up scenario must still be visible somewhere"
    low = out.lower()
    assert "career" in low or "income" in low, \
        "the faster number must be labelled as the career assumption it is"
