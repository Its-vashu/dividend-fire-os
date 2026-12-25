"""
TEST SEASONALITY — honest historical month-by-month pattern math.
Built: 15 Jun 2026.

Protects (100% network-free, deterministic):
  1. monthly_returns: month-end close-to-close % returns, NaN/non-positive skipped.
  2. seasonality: per-calendar-month n / avg / median / win_rate / best / worst;
     months with no data report n=0 + None (never fabricated).
  3. rank_months / summary: ordering + best/worst headline.

Run: python -m pytest engines/testing/test_seasonality.py -q
"""
import os
import sys
from datetime import date

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from shared import seasonality as sz


def test_monthly_returns_uses_month_end_close():
    # Jan end 100, Feb end 110 (+10%), Mar end 99 (-10%)
    dates = [date(2025, 1, 15), date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31)]
    closes = [105, 100, 110, 99]
    mr = sz.monthly_returns(dates, closes)
    assert mr == [(2025, 2, 10.0), (2025, 3, -10.0)]


def test_monthly_returns_skips_bad_values():
    dates = [date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31)]
    closes = [100, 0, 120]      # Feb close 0 -> skipped, so Jan->Mar = +20%
    mr = sz.monthly_returns(dates, closes)
    assert mr == [(2025, 3, 20.0)]


def test_seasonality_aggregates_by_calendar_month():
    month_rets = [
        (2023, 6, 2.0), (2024, 6, -1.0), (2025, 6, 5.0),   # June: +2,-1,+5
        (2023, 12, 4.0),                                    # Dec: +4
    ]
    s = sz.seasonality(month_rets)
    assert s[6]["n"] == 3
    assert s[6]["avg"] == round((2 - 1 + 5) / 3, 2)         # 2.0
    assert s[6]["win_rate"] == round(2 / 3 * 100, 1)        # 66.7
    assert s[6]["best"] == 5.0 and s[6]["worst"] == -1.0
    assert s[12]["n"] == 1 and s[12]["avg"] == 4.0
    assert s[1]["n"] == 0 and s[1]["avg"] is None           # no Jan data -> honest None


def test_rank_months_orders_by_avg():
    s = sz.seasonality([(2024, 3, 5.0), (2024, 9, -2.0), (2024, 11, 1.0)])
    ranked = sz.rank_months(s, "avg")
    assert ranked[0][0] == 3 and ranked[-1][0] == 9          # Mar best, Sep worst


def test_summary_headline():
    s = sz.seasonality([(2024, 3, 6.0), (2024, 5, -4.0), (2024, 5, -2.0)])
    head = sz.summary(s)
    assert head["best"]["month"] == "Mar" and head["worst"]["month"] == "May"
    assert head["n_total"] == 3


def test_empty_is_safe():
    assert sz.monthly_returns([], []) == []
    s = sz.seasonality([])
    assert all(s[m]["n"] == 0 for m in range(1, 13))
    assert sz.summary(s)["n_total"] == 0
