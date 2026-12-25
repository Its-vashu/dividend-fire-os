"""Tests for the holdings_calendar engine — pure assembly + date coercion.

No network: we feed synthetic records into assemble() and check the windowing,
rupee-value math, "soon" flag and data-gap honesty. Run: pytest engines/testing -q
"""
import os
import sys
from datetime import date, datetime, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.scanning import holdings_calendar as hc


TODAY = date(2026, 6, 19)


def test_to_date_handles_shapes():
    assert hc._to_date(date(2026, 6, 23)) == date(2026, 6, 23)
    assert hc._to_date(datetime(2026, 6, 23, 10, 0)) == date(2026, 6, 23)
    assert hc._to_date("2026-06-23") == date(2026, 6, 23)
    # epoch seconds for 2026-06-23 (UTC)
    epoch = int(datetime(2026, 6, 23, tzinfo=timezone.utc).timestamp())
    assert hc._to_date(epoch) == date(2026, 6, 23)
    assert hc._to_date(None) is None
    assert hc._to_date("garbage") is None


def test_dividend_value_and_soon_flag():
    recs = [
        {"symbol": "BERGEPAINT", "qty": 1, "ex_dividend_date": date(2026, 6, 23),
         "dividend_amount": 23.0, "next_results_date": None},
        {"symbol": "BANKBARODA", "qty": 5, "ex_dividend_date": date(2026, 6, 25),
         "dividend_amount": 10.0, "next_results_date": None},
    ]
    out = hc.assemble(recs, today=TODAY)
    by = {e["symbol"]: e for e in out["events"]}
    assert by["BERGEPAINT"]["value"] == 23.0 and by["BERGEPAINT"]["soon"] is True
    assert by["BERGEPAINT"]["status"] == "upcoming"
    assert by["BANKBARODA"]["value"] == 50.0          # 10 x 5
    assert out["totals"]["dividend_value"] == 73.0
    assert out["totals"]["upcoming_value"] == 73.0
    assert out["totals"]["dividend_events"] == 2


def test_dividend_status_upcoming_entitled_paid():
    """Status is date-based: future ex -> upcoming; ex-passed/pay-pending -> entitled;
    pay-date passed -> paid. (TODAY = 2026-06-19.)"""
    recs = [
        {"symbol": "UP", "qty": 1, "ex_dividend_date": date(2026, 6, 25),
         "dividend_amount": 10.0, "pay_date": date(2026, 7, 10), "next_results_date": None},
        {"symbol": "ENT", "qty": 2, "ex_dividend_date": date(2026, 6, 16),
         "dividend_amount": 5.0, "pay_date": date(2026, 7, 1), "next_results_date": None},
        {"symbol": "PAID", "qty": 3, "ex_dividend_date": date(2026, 6, 5),
         "dividend_amount": 2.0, "pay_date": date(2026, 6, 12), "next_results_date": None},
    ]
    out = hc.assemble(recs, today=TODAY)
    by = {e["symbol"]: e for e in out["events"]}
    assert by["UP"]["status"] == "upcoming"
    assert by["ENT"]["status"] == "entitled"     # ex passed, cash pending
    assert by["PAID"]["status"] == "paid"        # pay-date passed
    t = out["totals"]
    assert t["upcoming_value"] == 10.0           # 10 x 1
    assert t["locked_value"] == 10.0             # 5 x 2 (entitled)
    assert t["paid_value"] == 6.0                # 2 x 3 (paid)
    assert t["received_or_locked"] == 16.0


def test_horizon_excludes_far_events():
    recs = [{"symbol": "FAR", "qty": 1, "ex_dividend_date": date(2026, 9, 1),
             "dividend_amount": 5.0, "next_results_date": None}]
    out = hc.assemble(recs, today=TODAY, horizon_days=35)
    assert out["events"] == []          # Sep is >35 days out -> dropped
    assert any("FAR" in g for g in out["data_gaps"]) is False  # had a date, just far


def test_results_event_in_window():
    recs = [{"symbol": "HCLTECH", "qty": 3, "ex_dividend_date": None,
             "dividend_amount": None, "next_results_date": date(2026, 7, 13)}]
    out = hc.assemble(recs, today=TODAY)
    assert len(out["events"]) == 1
    e = out["events"][0]
    assert e["type"] == "results" and e["value"] is None and e["days"] == 24


def test_error_and_missing_become_gaps():
    recs = [
        {"symbol": "DEAD", "qty": 1, "error": "fetch failed (HTTPError)"},
        {"symbol": "QUIET", "qty": 3, "ex_dividend_date": None,
         "dividend_amount": None, "next_results_date": None},
    ]
    out = hc.assemble(recs, today=TODAY)
    assert out["events"] == []
    gaps = " ".join(out["data_gaps"])
    assert "DEAD" in gaps and "QUIET" in gaps


def test_events_sorted_by_date():
    recs = [
        {"symbol": "B", "qty": 1, "ex_dividend_date": date(2026, 7, 6),
         "dividend_amount": 1.0, "next_results_date": None},
        {"symbol": "A", "qty": 1, "ex_dividend_date": date(2026, 6, 22),
         "dividend_amount": 1.0, "next_results_date": None},
    ]
    out = hc.assemble(recs, today=TODAY)
    assert [e["symbol"] for e in out["events"]] == ["A", "B"]
