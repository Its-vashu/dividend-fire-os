"""Pure-logic guard for the weekly/monthly CFO report (V2.0). The period-delta + received-in-window
math and the report assembly are pure — tested offline with fixed dates."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.advisor import cfo_report as cr

TODAY = datetime(2026, 7, 13)


def test_period_delta_uses_trailing_window():
    snaps = [{"date": "2026-06-01", "monthly_dividend": 150},
             {"date": "2026-07-06", "monthly_dividend": 180},
             {"date": "2026-07-12", "monthly_dividend": 188}]
    d7 = cr.period_delta(snaps, "monthly_dividend", TODAY, 7)
    assert d7["latest"] == 188 and d7["prior"] == 180 and d7["delta"] == 8       # prior = last snap <= 7d ago
    d30 = cr.period_delta(snaps, "monthly_dividend", TODAY, 30)
    assert d30["prior"] == 150 and d30["delta"] == 38
    assert cr.period_delta([], "monthly_dividend", TODAY, 7) is None


def test_period_delta_nested_field():
    snaps = [{"date": "2026-06-01", "years_to_goal": {"p50": 33.0}},
             {"date": "2026-07-12", "years_to_goal": {"p50": 31.9}}]
    d = cr.period_delta(snaps, ("years_to_goal", "p50"), TODAY, 30)
    assert d["latest"] == 31.9 and d["delta"] == -1.1                              # timeline improved


def test_received_in_window():
    entries = [{"pay_date": "2026-07-10", "rs_received": 42},
               {"pay_date": "2026-07-01", "rs_received": 30},
               {"pay_date": "2026-05-01", "rs_received": 99}]
    assert cr.received_in_window(entries, TODAY, 7) == 42.0                        # only 10-Jul in last 7d
    assert cr.received_in_window(entries, TODAY, 30) == 72.0                       # 10-Jul + 01-Jul
    assert cr.received_in_window([], TODAY, 7) == 0.0


def test_build_report_shapes_and_outstanding():
    rm = {"snapshots": [{"date": "2026-06-13", "monthly_dividend": 150},
                        {"date": "2026-07-12", "monthly_dividend": 188}]}
    tl = {"recalcs": [{"date": "2026-06-13", "years_to_goal": {"p50": 33.0}},
                      {"date": "2026-07-12", "years_to_goal": {"p50": 31.9}}]}
    cfo = {"questions": [{"id": "today", "answer": "Do X"},
                         {"id": "risks", "answer": "cut-radar: TATAPOWER"},
                         {"id": "allocation_drift", "answer": "equity +8pp TRIM"},
                         {"id": "dividends_expected", "answer": "ITC ex-date soon"}]}
    ir = {"income_at_risk": {"pct": 12.0}}
    dr = {"needs_rebalance": True}
    rep = cr.build_report(rm, tl, [{"pay_date": "2026-07-10", "rs_received": 42}], cfo, ir, dr, TODAY)
    assert rep["weekly"]["window_days"] == 7 and rep["monthly"]["window_days"] == 30
    assert rep["monthly"]["monthly_dividend_change"]["delta"] == 38
    assert rep["monthly"]["years_to_goal_change"]["delta"] == -1.1
    assert rep["weekly"]["dividend_received_rs"] == 42.0
    o = rep["outstanding"]
    assert o["risks"] == "cut-radar: TATAPOWER" and o["needs_rebalance"] is True
    assert o["income_at_risk_pct"] == 12.0 and "Do X" in o["top_actions"]


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
