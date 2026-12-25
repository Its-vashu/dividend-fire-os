"""Pure-logic unit tests for engines/validation/walkforward_validator.py.

Two PURE pieces + the run() math are tested offline:
  * calculate_metrics(results_per_tf) (~line 134) — per-timeframe hit-rate math.
  * aggregate_walkforward(stocks_data) (~line 121) — concatenates per-stock results.
  * run()'s avg-hit-rate + overfitting-gap arithmetic (~line 192).

calculate_metrics is fully pure. For aggregate_walkforward / run we replace the
module's OWN orchestrators (walkforward_test, _load_universe, aggregate_walkforward)
with canned returns via unittest.mock — this is NOT mocking yfinance (the network
call lives inside those functions); it keeps the test deterministic + offline while
exercising the real aggregation + gap math. run()'s output path is redirected to a
temp file so the real walkforward_results.json artifact is never clobbered.
"""
import os
import sys
import tempfile
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.validation import walkforward_validator as wf


def _r(outcome, date):
    return {"outcome": outcome, "date": date, "symbol": "X"}


# ------------------------------------------------------------- calculate_metrics
def test_calculate_metrics_hit_rate_and_unique_dates():
    per_tf = {
        15: [_r("WIN", "2026-01-01"), _r("LOSS", "2026-01-02"),
             _r("WIN", "2026-01-01"), _r("FLAT", "2026-01-03")],
        30: [],
        60: [_r("WIN", "2026-02-01"), _r("WIN", "2026-02-02")],
        90: [_r("LOSS", "2026-03-01")],
    }
    m = wf.calculate_metrics(per_tf)

    assert m[15] == {"hit_rate": 50.0, "total": 4, "wins": 2, "losses": 1,
                     "flat": 1, "unique_dates": 3}
    assert m[30] == {"hit_rate": 0, "total": 0}          # empty -> inconclusive, not 0%-with-data
    assert m[60]["hit_rate"] == 100.0 and m[60]["total"] == 2
    assert m[90]["hit_rate"] == 0.0 and m[90]["losses"] == 1


# ---------------------------------------------------------- aggregate_walkforward
def test_aggregate_walkforward_concatenates_per_stock():
    per_stock = {
        "AAA": {15: [_r("WIN", "d1")], 30: [], 60: [], 90: []},
        "BBB": {15: [_r("LOSS", "d2")], 30: [_r("WIN", "d3")], 60: [], 90: []},
    }
    stocks_data = {"AAA": (None, None), "BBB": (None, None)}
    with mock.patch.object(wf, "walkforward_test", lambda sym, h, i: per_stock[sym]):
        agg = wf.aggregate_walkforward(stocks_data)

    assert [x["outcome"] for x in agg[15]] == ["WIN", "LOSS"]  # both stocks, in order
    assert [x["outcome"] for x in agg[30]] == ["WIN"]
    assert agg[60] == [] and agg[90] == []
    # and the aggregate feeds calculate_metrics correctly
    m = wf.calculate_metrics(agg)
    assert m[15]["total"] == 2 and m[15]["wins"] == 1 and m[15]["hit_rate"] == 50.0
    assert m[30]["hit_rate"] == 100.0


# --------------------------------------------------------- run(): avg + gap math
def test_run_avg_hit_rate_and_overfitting_gap():
    canned = {
        15: [_r("WIN", "a"), _r("WIN", "b"), _r("LOSS", "c")],   # 2/3 = 66.7%
        30: [_r("WIN", "d"), _r("LOSS", "e")],                   # 1/2 = 50.0%
        60: [],                                                  # excluded from avg
        90: [_r("LOSS", "f"), _r("LOSS", "g")],                  # 0/2 = 0.0%
    }
    with tempfile.TemporaryDirectory() as d:
        logpath = os.path.join(d, "wf.json")
        with mock.patch.object(wf, "_load_universe",
                               lambda stocks=None: {"A": (None, None), "B": (None, None),
                                                    "C": (None, None)}), \
             mock.patch.object(wf, "aggregate_walkforward", lambda data: canned), \
             mock.patch.object(wf, "WALKFORWARD_LOG", logpath):
            out = wf.run(stocks=["ignored"])

    # D1 (Rule #67): the artifact declares its provenance. Additive — the numbers below
    # are unchanged by the stamp.
    assert out["_meta"]["artifact_type"] == "canonical"
    assert out["_meta"]["generated_by"] == "engines/validation/walkforward_validator.py"

    assert wf.CLAIMED_BACKTEST == 76.6
    assert out["total_signals"] == 7
    # avg of the 3 timeframes that have data: (66.7 + 50.0 + 0.0) / 3 = 38.9
    assert out["avg_hit_rate"] == 38.9
    assert out["overfitting_gap"] == round(76.6 - 38.9, 1) == 37.7


def test_run_insufficient_data_short_circuits():
    with mock.patch.object(wf, "_load_universe", lambda stocks=None: {"A": (None, None)}):
        out = wf.run(stocks=["A"])
    assert out["error"] == "insufficient_data"
    assert out["stocks_tested"] == 1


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
