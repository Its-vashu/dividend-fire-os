"""
Network-free tests for B3 regime-guard (synthetic series; no research.db/yfinance). Guards: repo
direction, composite RED/GREEN (>=2 of 4), the 21-session hysteresis (churn limit), the regime
backtest (net<=gross; switches on state change), condition logic, and the DO-NOT-RETEST payload.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from engines.research import regime_guard_test as B3


def _dates(n, start=date(2015, 1, 1)):
    return [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def test_repo_direction_point_in_time():
    assert B3._repo_rising("2022-09-01") is True         # 2022 hiking cycle (4.0 -> 5.4)
    assert B3._repo_rising("2020-06-01") is False         # 2020 cut cycle (falling)
    assert B3._repo_at("2016-11-01") == 6.25              # after the Oct-2016 cut


def test_composite_red_needs_two_stressed():
    # a falling series (below its 200DMA => trend stressed) + high VIX => 2 stressed => RED
    lv = list(np.linspace(200, 100, 300))
    dts = _dates(300)
    vix_hi = {d: 30.0 for d in dts}                       # VIX > 20 => stressed
    raw, _ = B3.composite_states(dts, lv, vix_hi)
    assert raw[-1] == "RED"                               # trend + VIX (+ maybe repo) >= 2
    vix_lo = {d: 12.0 for d in dts}                       # VIX calm
    raw2, _ = B3.composite_states(dts, lv, vix_lo)
    # only trend stressed here (repo flat in 2015) -> < 2 -> GREEN
    assert raw2[-1] == "GREEN"


def test_hysteresis_requires_persistence():
    raw = ["GREEN"] * 30 + ["RED"] * 10 + ["GREEN"] * 30   # a 10-day RED blip (< 21)
    eff = B3.apply_hysteresis(raw, k=21)
    assert set(eff) == {"GREEN"}                           # too short -> never switches
    raw2 = ["GREEN"] * 30 + ["RED"] * 25                   # 25-day RED run (>= 21)
    eff2 = B3.apply_hysteresis(raw2, k=21)
    assert eff2[-1] == "RED" and eff2[0] == "GREEN"        # switches after persistence


def test_regime_backtest_net_below_gross_and_switches():
    lv = list(200 - 100 * np.sin(np.linspace(0, 6, 400)) / 6 + np.linspace(0, 50, 400))
    dts = _dates(400)
    eff = ["GREEN"] * 100 + ["RED"] * 150 + ["GREEN"] * 150
    gross = B3.regime_backtest(lv, dts, eff, net=False)
    net = B3.regime_backtest(lv, dts, eff, net=True)
    assert gross["switches"] == 2                          # GREEN->RED->GREEN
    assert net["values"][-1] <= gross["values"][-1] + 1e-9
    assert net["cost_drag_pct"] > 0


def test_condition_logic():
    bh = {"maxdd_pct": -50.0, "cagr_pct": 10.0}
    ok = B3._cond({"maxdd_pct": -30.0, "cagr_pct": 9.7}, bh)   # 40% dd improve, cost 0.3
    assert ok["maxdd_ok"] and ok["cagr_ok"]
    bad = B3._cond({"maxdd_pct": -45.0, "cagr_pct": 8.0}, bh)  # 10% dd, cost 2.0
    assert not bad["maxdd_ok"] and not bad["cagr_ok"]


def test_build_runs_and_dnr_on_kill():
    out = B3.build(write=False)                            # empty DB in CI -> KILLED/error, still structured
    assert out["prereg_hash"] and out["prereg_locked_at"] <= out["computed_at"]
    assert out["multiple_testing"]["family_size"] == 1
    # if KILLED, the exit-on-macro-stress class must be marked DO-NOT-RETEST citing B1
    if out["verdict"] == "KILLED" and out.get("do_not_retest"):
        assert out["do_not_retest"]["status"] == "DO-NOT-RETEST"
        assert any("vol_targeting" in c for c in out["do_not_retest"]["citations"])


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
