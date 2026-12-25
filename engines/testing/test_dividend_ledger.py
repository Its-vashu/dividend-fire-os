"""Offline tests for the dividend-received ledger (the literal goal metric)."""
from datetime import date
from shared import dividend_ledger as dl


def test_add_and_summary_fy_and_runrate():
    s = {"entries": []}
    s = dl.add_entry(s, {"symbol": "rec", "rs_received": 108, "pay_date": "2026-06-20"})
    s = dl.add_entry(s, {"symbol": "ITC", "rs_received": 92, "pay_date": "2026-05-10"})
    summ = dl.summary(s, today=date(2026, 6, 22))
    assert summ["fy"] == "2026-27"            # Apr2026-Mar2027
    assert summ["fy_total"] == 200.0          # both in FY26-27
    assert summ["trailing_12m"] == 200.0
    assert summ["run_rate_monthly"] == round(200 / 12, 2)
    assert summ["entries_count"] == 2


def test_old_entry_excluded_from_trailing_12m():
    s = {"entries": []}
    s = dl.add_entry(s, {"symbol": "X", "rs_received": 500, "pay_date": "2024-01-01"})
    summ = dl.summary(s, today=date(2026, 6, 22))
    assert summ["trailing_12m"] == 0.0        # >365 days ago
    assert summ["fy_total"] == 0.0


def test_validation_rejects_bad_rows():
    for bad in ({"symbol": "", "rs_received": 10}, {"symbol": "X", "rs_received": 0},
                {"symbol": "X", "rs_received": 10, "pay_date": "not-a-date"}):
        try:
            dl.add_entry({"entries": []}, bad)
            assert False, "should raise"
        except ValueError:
            pass


def test_delete_entry():
    s = dl.add_entry({"entries": []}, {"symbol": "X", "rs_received": 10})
    eid = s["entries"][0]["id"]
    s = dl.delete_entry(s, eid)
    assert s["entries"] == []
