"""
Network-free tests for A3 exit-framework validation (event study) + the drop-DELETEd-rule mechanism.
Uses a synthetic price panel + index (no research.db, no yfinance). Guards: the valuation trigger,
IndexSeries math, per-event LTCG/STCG tax, the event study runs + computes exit-vs-hold, the
pre-registered verdict logic (material timing-edge over random), and that a DELETEd rule is dropped.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from engines.research import exit_framework_validation as V
from engines.position import exit_framework as XF


def _dates(n, start=date(2005, 1, 1)):
    return [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


# ----------------------------------------------------------------- primitives
def test_index_series_math():
    dts = _dates(5)
    idx = V.IndexSeries(dts, [100, 110, 90, 120, 130])
    assert idx.asof(dts[3]) == 120
    assert abs(idx.ret(dts[0], dts[4]) - 0.30) < 1e-9          # 100 -> 130
    assert abs(idx.maxdd(dts[0], dts[4]) - (-0.10)) < 1e-9      # min 90 vs start 100


def test_tax_frac_ltcg_stcg_and_loss():
    assert abs(V._tax_frac(0.54, 756) - (0.125 * 0.54 / 1.54)) < 1e-9   # LTCG (>=1y)
    assert abs(V._tax_frac(0.20, 100) - (0.20 * 0.20 / 1.20)) < 1e-9    # STCG (<1y)
    assert V._tax_frac(-0.30, 756) == 0.0                               # losses untaxed


def test_valuation_trigger():
    c = np.array([100.0] * 756 + [160.0])          # +60% over 756 -> >= 1.54x
    assert bool(V.trig_valuation_excess(c, 756, 756)) is True
    c2 = np.array([100.0] * 756 + [140.0])         # +40% -> below 1.54x
    assert bool(V.trig_valuation_excess(c2, 756, 756)) is False


def test_event_study_runs_and_computes_exit_vs_hold():
    n = 756 + 520
    c = np.linspace(100, 260, n)                    # steady riser -> triggers valuation_excess; hold wins
    dts = _dates(n)
    arrays = {"AAA": {"c": c, "dates": dts}}
    idx = V.IndexSeries(dts, list(np.linspace(100, 150, n)))   # index rises LESS than the stock
    res = V.event_study(arrays, idx, V.trig_valuation_excess, 756)
    assert res["n_events"] >= 1
    h = res["horizons"]["+12m"]
    assert h["n"] >= 1
    assert isinstance(h["mean_delta_ret_pct"], float)
    # a steadily-rising stock: HOLD return is positive; exiting to the slower index HURTS -> delta < 0
    assert h["hold_ret_pct"] > 0 and h["mean_delta_ret_pct"] < 0


# ----------------------------------------------------------------- verdict logic
def _res(n, dret, ddd, consistent=True):
    hz = {hname: {"n": n, "mean_delta_ret_pct": dret, "mean_delta_dd_pct": ddd,
                  "subperiod_consistent": consistent} for hname in V.HORIZONS}
    return {"n_events": n, "horizons": hz}


def test_verdict_keep_unvalidated_when_no_timing_edge():
    # exit hurts return, dd better than hold, but random-exit does just as well -> generic, not timing
    rule = _res(851, -14.0, 6.25)
    rand = _res(851, -14.3, 7.0)
    v = V._verdict(rule, rand)
    assert v["verdict"] == "KEEP-UNVALIDATED"
    assert v["timing_edge_vs_random"]["drawdown_pp"] < V.MATERIAL_MARGIN


def test_verdict_delete_when_worse_on_both():
    rule = _res(120, -8.0, -3.0)                     # worse than hold on BOTH, >=30 events
    rand = _res(120, -6.0, -2.0)
    assert V._verdict(rule, rand)["verdict"] == "DELETE"


def test_verdict_validated_needs_material_edge_over_random():
    rule = _res(200, 1.0, 5.0)                        # beats hold on return + dd
    rand = _res(200, -2.0, 1.0)                       # rule beats random by >=2pp on both
    assert V._verdict(rule, rand)["verdict"] == "VALIDATED"


def test_verdict_insufficient_when_few_events():
    assert V._verdict(_res(10, 5.0, 5.0), _res(10, 0.0, 0.0))["verdict"] == "INSUFFICIENT-EVIDENCE-KEEP"


# ----------------------------------------------------------------- drop mechanism
def test_evaluate_drops_disabled_rule():
    ctx = {"yield_on_cost": 6.0, "current_yield": 2.0, "weight": 5.0}   # triggers valuation_excess
    fired = {r["rule"] for r in XF.evaluate(ctx)}
    assert "valuation_excess" in fired
    dropped = {r["rule"] for r in XF.evaluate(ctx, disabled={"valuation_excess"})}
    assert "valuation_excess" not in dropped


def test_validated_deletions_returns_set():
    d = XF.validated_deletions()
    assert isinstance(d, set)     # empty when the artifact has no DELETE verdicts (the honest A3 result)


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
