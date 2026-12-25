"""
Network-free tests for B1 vol-targeting overlay (synthetic index series; no research.db/yfinance).
Guards: metrics math, realized vol, the overlay backtest (net <= gross always; costs+STCG bite on
de-risking; the band limits churn), the pre-registered condition logic, and prereg hashing.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from engines.research import vol_targeting_test as B1


def _series(n=460, seed=1):
    """Deterministic: gentle uptrend with a HIGH-VOL patch (days 120-200) so the overlay de-risks
    and — since the trend is up — sells equity at a gain (triggers STCG in the net run)."""
    rng = np.random.RandomState(seed)
    rets = np.full(n, 0.0008)                       # ~+0.08%/day drift
    rets[120:200] += rng.normal(0, 0.03, 80)        # turbulent stretch
    lv = list(100 * np.cumprod(1 + rets))
    dts = [(date(2010, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]
    return lv, dts


def test_metrics_on_known_series():
    lv = [100 * (1.0004 ** i) for i in range(300)]   # steady riser
    m = B1._metrics(lv, rf=0)
    assert m["cagr_pct"] > 0 and m["vol_pct"] >= 0
    assert m["maxdd_pct"] <= 0 and m["maxdd_pct"] > -1     # steady riser -> ~0 drawdown


def test_realized_vol():
    assert B1.realized_vol_ann(np.zeros(30)) == 0.0                 # constant -> 0 vol
    assert B1.realized_vol_ann(np.array([0.02, -0.02] * 20)) > 0    # oscillating -> positive


def test_overlay_net_never_exceeds_gross_and_costs_bite():
    lv, dts = _series()
    tv = B1.realized_vol_ann(np.asarray(lv[1:120], float) / np.asarray(lv[:119], float) - 1)
    gross = B1.overlay_backtest(lv, dts, tv, cap=1.0, lookback=21, net=False)
    net = B1.overlay_backtest(lv, dts, tv, cap=1.0, lookback=21, net=True)
    assert gross["switches"] > 0                                    # the vol patch forces de-risking
    assert net["values"][-1] <= gross["values"][-1] + 1e-9         # costs/tax only subtract
    assert net["cost_drag_pct"] > 0                                # switches -> real cost
    assert net["tax_drag_pct"] >= 0


def test_band_limits_churn():
    lv, dts = _series()
    tv = B1.realized_vol_ann(np.asarray(lv[1:120], float) / np.asarray(lv[:119], float) - 1)
    tight = B1.overlay_backtest(lv, dts, tv, cap=1.0, lookback=21, net=True, band=0.05)
    wide = B1.overlay_backtest(lv, dts, tv, cap=1.0, lookback=21, net=True, band=0.50)
    assert wide["switches"] <= tight["switches"]                    # a wider band -> fewer/equal trades


def test_prereg_condition_logic():
    bh = {"sharpe": 0.20, "maxdd_pct": -50.0, "cagr_pct": 10.0}
    good = B1._cond({"sharpe": 0.35, "maxdd_pct": -35.0, "cagr_pct": 9.7}, bh)  # +0.15 / +30% / cost0.3
    assert good["all_pass"] is True
    bad_sharpe = B1._cond({"sharpe": 0.25, "maxdd_pct": -35.0, "cagr_pct": 9.7}, bh)  # +0.05 < 0.10
    assert bad_sharpe["sharpe_ok"] is False and bad_sharpe["all_pass"] is False
    bad_cost = B1._cond({"sharpe": 0.35, "maxdd_pct": -35.0, "cagr_pct": 9.0}, bh)  # cost 1.0 > 0.5
    assert bad_cost["cagr_ok"] is False


def test_prereg_hash_stable_and_declares_4_variants():
    from engines.research.edge_harness import prereg_hash
    assert prereg_hash(B1.PREREG) == prereg_hash(B1.PREREG)
    assert len(B1.LOOKBACKS) * len(B1.CAPS) == 4                    # 2x2 declared upfront (no post-hoc grid)
    assert B1.CAPS["info_only_1.25"] > 1.0 and B1.CAPS["no_leverage_1.0"] == 1.0


def test_build_runs_and_has_verdict():
    out = B1.build(write=False)                                    # empty research.db in CI -> KILLED, still structured
    assert out["prereg_hash"] and out["prereg_locked_at"] <= out["computed_at"]
    assert out["verdict"] in ("KILLED",) or out["verdict"].startswith("ADOPT")
    assert out["multiple_testing"]["family_size"] == 4
    assert "core INDEX sleeve" in out["applies_to"]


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
