"""Unit tests for shared.theory_scorecard — pure math, no network."""
from datetime import date

import numpy as np

from shared import theory_scorecard as ts


def test_max_drawdown():
    assert ts.max_drawdown([100, 120, 60, 90]) == -50.0   # 120 -> 60
    assert ts.max_drawdown([100, 110, 120]) == 0.0        # monotonic up
    assert ts.max_drawdown([100]) is None


def test_annual_returns():
    dates = [date(2020, 12, 1), date(2021, 12, 1), date(2022, 12, 1)]
    prices = [100.0, 110.0, 99.0]
    ar = ts.annual_returns(dates, prices)
    assert ar[2021] == 10.0
    assert ar[2022] == -10.0
    assert 2020 not in ar  # first year has no prior


def test_momentum_cuts_drawdown_on_trendy_data():
    """A long bull then a crash: momentum should sidestep most of the crash, so
    its max drawdown is shallower than buy-and-hold's."""
    dates = [date(2000 + i // 12, i % 12 + 1, 1) for i in range(180)]
    prices = []
    p = 100.0
    for i in range(180):
        if i < 120:
            p *= 1.01          # 10 years up
        elif i < 135:
            p *= 0.93          # sharp crash
        else:
            p *= 1.008         # recovery
        prices.append(p)
    res = ts.momentum_backtest(dates, prices, lookback=12)
    assert res["n_months"] > 100
    assert res["hit_rate"] is not None
    # the whole point: momentum's drawdown is shallower (less negative) than BH's
    assert res["strat_mdd"] > res["bh_mdd"]


def test_cycle_position_returns_finds_strong_position():
    # build years where position-3 of a 4-cycle (anchor 2000) is the strongest
    ymap = {}
    for y in range(2001, 2025):
        pos = (y - 2000) % 4
        ymap[y] = 20.0 if pos == 3 else 2.0
    res = ts.cycle_position_returns(ymap, period=4, anchor=2000)
    assert res["best_pos"] == 3
    assert res["by_pos"][3]["avg"] > res["by_pos"][1]["avg"]
    assert res["by_pos"][3]["n"] >= 5


def test_named_year_audit_benner_like():
    """Predicted years catch some crashes within tolerance, miss others, and the
    reverse check flags a false alarm."""
    preds = [1999, 2019, 2040]           # 2040 = a future false alarm in-window
    events = [
        {"year": 2000, "name": "Dot-com", "region": "Global"},   # near 1999 -> hit (gap +1 early? 1999-2000=-1 late)
        {"year": 2008, "name": "GFC", "region": "Global"},       # nearest 1999/2019 -> miss
        {"year": 2020, "name": "COVID", "region": "Global"},     # near 2019 -> hit
    ]
    res = ts.named_year_audit(preds, events, tolerance=2, data_from=1995, data_to=2045)
    assert res["n_events"] == 3
    assert res["n_hits"] == 2                       # 2000 & 2020 caught, 2008 missed
    assert res["hit_rate"] == round(2 / 3 * 100, 0)
    # 2008 row is a miss
    gfc = [r for r in res["events"] if r["year"] == 2008][0]
    assert gfc["hit"] is False
    # 2040 predicted with no event nearby -> false alarm
    assert 2040 in res["false_alarms"]
    # none were exact (all 1 yr off)
    assert res["exact_hits"] == 0
    assert res["avg_hit_lateness"] == 1.0


def test_named_year_audit_empty_safe():
    res = ts.named_year_audit([], [{"year": 2008, "name": "x", "region": "G"}])
    assert res["n_events"] == 0 and res["hit_rate"] is None
