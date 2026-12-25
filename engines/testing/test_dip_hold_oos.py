"""Pure-logic unit tests for engines/validation/dip_hold_oos.py — the dip-hold
base-rate backtest (Rule #65). The two pieces that matter are PURE and offline:

  * _ma(c, i, n)                 — trailing moving-average helper (~line 72)
  * backtest(data, target, lo, hi) — the non-overlapping dip-buy+hold backtest (~line 77)

We hand-build synthetic price series where the dip-gate + target-hit outcome is KNOWN,
so we can assert exact win-count / net-return / hold-days. No network, no yfinance.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np

from engines.validation import dip_hold_oos as dho


# --------------------------------------------------------------------------- _ma
def test_ma_trailing_window_excludes_current_index():
    # _ma averages c[max(0,i-n):i] — the n closes BEFORE i (i itself excluded).
    c = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
    assert dho._ma(c, 3, 2) == 25.0        # mean(c[1:3]) = mean(20,30)
    assert dho._ma(c, 4, 100) == 25.0      # window clamps to c[0:4] = mean(10,20,30,40)


def test_ma_degenerate_returns_current_value():
    # When i == lo (i==0, or n==0) the window is empty -> return c[i] itself.
    c = np.array([10.0, 20.0, 30.0])
    assert dho._ma(c, 0, 5) == 10.0        # i==0 -> c[0]
    assert dho._ma(c, 2, 0) == 30.0        # n==0 -> lo==i -> c[2]


# --------------------------------------------------------- backtest: WIN scenario
def _win_dataset():
    """One clean dip-buy that hits +target on day 2.

    Baseline flat 100. A high spike at idx 219 makes the 20-day high = 200, so the
    close 130 at idx 220 is a >5% 'dip' vs that high AND above the 200MA (100) ->
    the ONLY entry. High spike at idx 222 (>= 130*1.05=136.5) => target hit day 2.
    The 130 close nudges the 200MA to 100.15 forever after, so the flat-100 closes
    never re-trigger (uptrend fails) -> exactly ONE trade.
    """
    n = 240
    c = np.full(n, 100.0)
    hi = np.full(n, 100.0)
    c[220] = 130.0        # entry bar close (dip vs the 200-high, above 200MA)
    hi[219] = 200.0       # inside [200,220) -> 20-day high = 200 at t=220
    hi[222] = 200.0       # >= target 136.5 -> WIN at day 2
    return {"WIN": {"c": c, "hi": hi}}


def test_backtest_single_win_exact_stats():
    res = dho.backtest(_win_dataset(), target=5.0, lo_frac=0.0, hi_frac=1.0)
    assert res is not None
    assert res["trades"] == 1
    assert res["win_rate_pct"] == 100.0
    assert res["avg_days_to_resolve"] == 2.0
    # net per trade = target - round-trip COST (0.66)
    assert res["net_pct_per_trade"] == round(5.0 - dho.COST, 3) == 4.34


# -------------------------------------------------------- backtest: LOSS scenario
def _loss_dataset():
    """Same single dip-entry at idx 220, but target 50% is never reached, so it
    holds to the last bar and exits at the close. Exit close == entry (130) =>
    realized return = -COST, and outcome is a LOSS (no days-to-win recorded)."""
    n = 240
    c = np.full(n, 100.0)
    hi = np.full(n, 100.0)
    c[220] = 130.0
    hi[219] = 200.0       # dip gate at t=220
    c[239] = 130.0        # exit-bar close == entry -> realized -COST
    return {"LOSS": {"c": c, "hi": hi}}


def test_backtest_single_loss_holds_to_exit():
    res = dho.backtest(_loss_dataset(), target=50.0, lo_frac=0.0, hi_frac=1.0)
    assert res is not None
    assert res["trades"] == 1
    assert res["win_rate_pct"] == 0.0
    assert res["avg_days_to_resolve"] is None            # no wins -> no days recorded
    assert res["net_pct_per_trade"] == round(-dho.COST, 3) == -0.66


def test_backtest_window_excludes_trade_returns_none():
    # The lone trade sits at idx 220; a first-half slice (0.0-0.5) never reaches it
    # (start is clamped to >=200, end=120) -> zero trades -> None.
    res = dho.backtest(_win_dataset(), target=5.0, lo_frac=0.0, hi_frac=0.5)
    assert res is None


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
