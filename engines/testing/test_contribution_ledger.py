"""Network-free tests for engines/analysis/contribution_ledger.py.

The point of this suite is the DATE. The paused-SIP watchdog is worthless if it only
works on the day someone happens to look, so every watchdog test FAKES `today` and
asserts the alarm state that date must produce — including the 28-Feb-2027 resume that
this engine exists to catch.
"""
import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import assets_store, canonical
from engines.analysis.contribution_ledger import (
    parse_date, classify_sip_row, build_ledger, reconcile, watchdog, build,
    LEAD_DAYS_NOTICE, LEAD_DAYS_URGENT,
)

# --- made-up rows in the same shape as assets.json / income.json ---------------------
DSP = {"key": "DSP_SMALLCAP", "name": "Dsp Smallcap", "sip_amount": 1000.0}
UTI = {"key": "UTI_NIFTY_NEXT50", "name": "Uti Nifty Next 50 Index", "sip_amount": 3000.0}
DEMO_PAUSED = {
    "key": "DEMO_SMALLCAP", "name": "Demo Smallcap", "sip_amount": 0.0,
    "sip_paused_until": "2027-02-28", "sip_amount_when_resumed": 1000.0,
}
IDLE = {"key": "INVESCO_MIDCAP", "name": "Invesco Midcap", "sip_amount": 0.0}

ASSETS = {"mf": [DSP, DEMO_PAUSED, IDLE, UTI]}
INCOME = {"sip": {"amount": 4000.0, "stepup_pct": 10.0}}

TODAY = date(2026, 8, 27)


# ----------------------------------------------------------------- date parsing
def test_parse_date_reads_store_format():
    assert parse_date("2027-02-28") == date(2027, 2, 28)


def test_parse_date_returns_none_on_junk_never_raises():
    assert parse_date("28-Feb-2027") is None
    assert parse_date("") is None
    assert parse_date(None) is None


# ----------------------------------------------------------------- row classification
def test_running_row_counts_toward_running():
    r = classify_sip_row(DSP, TODAY)
    assert r["status"] == "RUNNING"
    assert r["running_inr"] == 1000.0 and r["paused_inr"] == 0.0


def test_paused_row_contributes_zero_now_but_is_still_configured():
    r = classify_sip_row(DEMO_PAUSED, TODAY)
    assert r["status"] == "PAUSED"
    assert r["running_inr"] == 0.0          # NOT debiting today
    assert r["paused_inr"] == 1000.0        # but Rs 1,000/mo is configured
    assert r["resume_on"] == "2027-02-28"


def test_idle_row_is_not_a_paused_sip():
    r = classify_sip_row(IDLE, TODAY)
    assert r["status"] == "IDLE"
    assert r["running_inr"] == 0.0 and r["paused_inr"] == 0.0
    assert r["resume_on"] is None


def test_row_is_overdue_when_resume_date_passed_and_sip_still_zero():
    r = classify_sip_row(DEMO_PAUSED, date(2027, 3, 11))
    assert r["status"] == "RESUME_OVERDUE"
    assert r["paused_inr"] == 1000.0


def test_row_is_running_again_once_the_sip_actually_resumed():
    resumed = {**DEMO_PAUSED, "sip_amount": 1000.0}
    r = classify_sip_row(resumed, date(2027, 3, 11))
    assert r["status"] == "RUNNING"
    assert r["running_inr"] == 1000.0 and r["paused_inr"] == 0.0


def test_paused_row_without_resume_amount_is_flagged_never_fabricated():
    row = {"key": "X", "name": "X", "sip_amount": 0.0, "sip_paused_until": "2027-02-28"}
    r = classify_sip_row(row, TODAY)
    assert r["paused_inr"] == 0.0                       # no number invented
    assert any("resume amount" in c.lower() for c in r["conflicts"])


def test_paused_row_that_is_also_debiting_is_flagged_as_a_conflict():
    row = {**DEMO_PAUSED, "sip_amount": 500.0}
    r = classify_sip_row(row, TODAY)
    assert r["running_inr"] == 500.0                    # sip_amount is what debits
    assert r["conflicts"]                               # ...but the store contradicts itself


def test_days_to_resume_is_an_exact_dated_countdown():
    assert classify_sip_row(DEMO_PAUSED, date(2027, 2, 18))["days_to_resume"] == 10
    assert classify_sip_row(DEMO_PAUSED, date(2027, 2, 28))["days_to_resume"] == 0


# ----------------------------------------------------------------- ledger totals
def test_ledger_separates_running_from_configured():
    led = build_ledger(ASSETS, TODAY)
    assert led["running_monthly_inr"] == 4000.0        # DSP 1000 + Uti 3000
    assert led["paused_monthly_inr"] == 1000.0         # Demo Smallcap
    assert led["configured_monthly_inr"] == 5000.0
    assert led["paused_share_pct"] == 20.0


def test_ledger_lists_every_fund_row():
    led = build_ledger(ASSETS, TODAY)
    assert len(led["rows"]) == 4
    assert {r["status"] for r in led["rows"]} == {"RUNNING", "PAUSED", "IDLE"}


def test_ledger_survives_an_empty_store():
    led = build_ledger({"mf": []}, TODAY)
    assert led["running_monthly_inr"] == 0.0 and led["rows"] == []
    assert led["paused_share_pct"] == 0.0



# ----------------------------------------------------------------- watchdog (DATE-FAKED)
# 28-Feb-2027 is the whole point of this engine, so every case below pins a real date.
RESUME = date(2027, 2, 28)


def _wd(today, assets=ASSETS):
    return watchdog(build_ledger(assets, today)["rows"], today)


def test_watchdog_is_dated_but_silent_far_from_the_resume_date():
    w = _wd(TODAY)                                    # 27-Aug-2026, 185 days out
    assert w["alarm"] is False and w["level"] is None
    assert len(w["watchlist"]) == 1
    item = w["watchlist"][0]
    assert item["due_date"] == "2027-02-28" and item["days_to_resume"] == 185
    assert item["amount_inr"] == 1000.0                # the countdown is visible even when quiet
    assert w["next_due_date"] == "2027-02-28"


def test_watchdog_fires_a_notice_thirty_days_before_the_resume_date():
    w = _wd(date(2027, 1, 29))                        # exactly 30 days out
    assert w["alarm"] is True and w["level"] == "NOTICE"
    assert w["firing"][0]["days_to_resume"] == LEAD_DAYS_NOTICE


def test_watchdog_stays_silent_one_day_outside_the_notice_window():
    w = _wd(date(2027, 1, 28))                        # 31 days out
    assert w["alarm"] is False and w["firing"] == []


def test_watchdog_escalates_to_urgent_inside_the_final_week():
    w = _wd(date(2027, 2, 23))                        # 5 days out
    assert w["alarm"] is True and w["level"] == "URGENT"


def test_urgent_boundary_is_inclusive():
    assert _wd(date(2027, 2, 21))["level"] == "URGENT"   # exactly 7 days
    assert _wd(date(2027, 2, 20))["level"] == "NOTICE"   # 8 days


def test_watchdog_is_overdue_once_the_resume_date_passes_unactioned():
    w = _wd(date(2027, 3, 11))
    assert w["alarm"] is True and w["level"] == "OVERDUE"
    assert w["firing"][0]["amount_inr"] == 1000.0


def test_watchdog_goes_quiet_once_the_sip_is_actually_resumed():
    resumed = {"mf": [DSP, {**DEMO_PAUSED, "sip_amount": 1000.0}, IDLE, UTI]}
    w = _wd(date(2027, 3, 11), assets=resumed)
    assert w["alarm"] is False and w["watchlist"] == []


def test_watchdog_message_names_the_fund_the_amount_and_the_date():
    msg = _wd(date(2027, 2, 23))["firing"][0]["message"]
    assert "1,000" in msg or "1000" in msg
    assert "2027-02-28" in msg
    assert "Demo Smallcap" in msg or "DEMO_SMALLCAP" in msg


def test_watchdog_has_nothing_to_say_when_no_sip_is_paused():
    w = watchdog(build_ledger({"mf": [DSP, UTI]}, TODAY)["rows"], TODAY)
    assert w["alarm"] is False and w["watchlist"] == [] and w["next_due_date"] is None


# ----------------------------------------------------------------- reconciliation (Rule #67)
def test_reconcile_passes_when_the_ledger_matches_the_canonical_sip():
    r = reconcile(4000.0, 4000.0)
    assert r["status"] == "RECONCILED" and r["delta_inr"] == 0.0


def test_reconcile_catches_a_canonical_sip_that_overstates_reality():
    # the 27-Aug-2026 bug: income.json claimed a higher SIP that no engine had verified
    r = reconcile(4000.0, 5000.0)
    assert r["status"] == "DRIFT" and r["delta_inr"] == -1000.0


def test_reconcile_tolerates_sub_rupee_rounding():
    assert reconcile(4000.0, 4000.4)["status"] == "RECONCILED"


def test_reconcile_reports_unknown_rather_than_inventing_a_delta():
    r = reconcile(4000.0, None)
    assert r["status"] == "UNKNOWN" and r["delta_inr"] is None


# ----------------------------------------------------------------- artifact / build()
def test_build_carries_a_valid_meta_block():
    out = build(write=False, today=TODAY)
    m = out["_meta"]
    assert m["artifact_type"] == "canonical-adjacent"
    assert m["generated_by"] == "engines/analysis/contribution_ledger.py"
    assert m["canonical_source"] and m["schema_version"] and m["last_verified"]


def test_build_never_republishes_the_canonical_sip_field_name():
    # Rule #67 #4: no second number under a canonical name.
    out = build(write=False, today=TODAY)
    assert "sip" not in out and "monthly_sip" not in out


def test_build_write_false_leaves_the_artifact_on_disk_untouched():
    from shared.paths import output_path as _op
    p = str(_op("contribution_ledger.json", "reports"))
    before = os.path.getmtime(p) if os.path.exists(p) else None
    build(write=False, today=TODAY)
    after = os.path.getmtime(p) if os.path.exists(p) else None
    assert before == after


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """Write made-up stores to a temp folder and point build() at them, so these tests read
    real files through the real loaders without needing anybody's own data."""
    (tmp_path / "assets.json").write_text(json.dumps(ASSETS), encoding="utf-8")
    (tmp_path / "income.json").write_text(json.dumps(INCOME), encoding="utf-8")
    monkeypatch.setattr(assets_store, "ASSETS_FILE", str(tmp_path / "assets.json"))
    monkeypatch.setattr(canonical, "_ROOT", str(tmp_path))


def test_build_on_stores_on_disk_sees_the_paused_sip(stores):
    out = build(write=False, today=TODAY)
    assert out["contribution"]["running_monthly_inr"] == 4000.0
    assert out["contribution"]["paused_monthly_inr"] == 1000.0
    assert out["reconciliation"]["status"] == "RECONCILED"
    assert [i["key"] for i in out["watchdog"]["watchlist"]] == ["DEMO_SMALLCAP"]


def test_build_on_stores_on_disk_fires_the_alarm_when_the_date_arrives(stores):
    # THE test this engine exists for: 28-Feb-2027 must not pass unnoticed.
    out = build(write=False, today=date(2027, 2, 25))
    assert out["watchdog"]["alarm"] is True
    assert out["watchdog"]["level"] == "URGENT"
    assert out["watchdog"]["firing"][0]["due_date"] == "2027-02-28"


def test_build_reports_rupees_forgone_as_plain_arithmetic_not_a_forecast(stores):
    out = build(write=False, today=date(2027, 1, 28))   # ~1 month of pause left
    f = out["contribution"]["forgone_inr_until_resume"]
    assert f == 1000.0                                   # 1 whole month x Rs 1,000

