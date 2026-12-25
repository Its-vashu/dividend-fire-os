"""Pure-logic unit tests for engines/validation/edge_finder.backtest_dip_hold
(~line 103) — the honest, non-overlapping dip-entry + patient-hold backtest.

backtest_dip_hold(hist, target_pct, max_hold_days, dip_min, dip_max) is PURE: it
operates on a pandas DataFrame (Close/High/Volume + DatetimeIndex). We build a
synthetic uptrending series with ONE gated dip entry and a KNOWN outcome, so the
win/loss + exit-day are asserted exactly. No network, no yfinance.

Gate (defaults dip_min=-15, dip_max=-3): price > 200MA  AND  price is 3-15% below
the 30-day close-high  AND  volume[i] > 20-day avg volume.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
import pandas as pd

from engines.validation import edge_finder as ef


def _frame(close, high, vol):
    # Daily calendar dates so (idx[j]-idx[i]).days == (j - i) exactly.
    idx = pd.date_range("2020-01-01", periods=len(close), freq="D")
    return pd.DataFrame({"Close": close, "High": high, "Volume": vol}, index=idx)


def _dip_series():
    """Long low base (80) then a 100 plateau, one -5% dip to 95 at idx 229 with a
    volume spike -> the ONLY gated entry. 200MA there ~83 (uptrend holds), 30-day
    high = 100 so dip = -5% (inside [-15,-3])."""
    n = 260
    close = np.full(n, 100.0)
    close[:200] = 80.0            # low base -> keeps the 200MA well below 95
    close[229] = 95.0             # the -5% dip vs the 30-day (100) high
    close[230:] = 98.0            # afterwards: dip only -2% -> never re-gates
    high = close.copy()
    high[231] = 100.0             # placeholder; test sets the target-hit bar
    vol = np.full(n, 1000.0)
    vol[229] = 2000.0             # volume confirmation ONLY on the entry bar
    return close, high, vol


def test_dip_hold_single_win_exact_exit_day():
    close, high, vol = _dip_series()
    high[231] = 100.0             # >= entry 95 * 1.05 = 99.75  -> WIN on day 2
    r = ef.backtest_dip_hold(_frame(close, high, vol),
                             target_pct=5.0, max_hold_days=180)
    assert r["trades"] == 1
    assert r["wins"] == 1
    assert r["win_rate"] == 100.0
    assert r["avg_days_to_win"] == 2.0     # idx 231 - idx 229 = 2 calendar days


def test_dip_hold_single_loss_on_timeout():
    close, high, vol = _dip_series()
    # target 50% is unreachable (highs <= 100); a 5-day max hold forces a timeout LOSS.
    r = ef.backtest_dip_hold(_frame(close, high, vol),
                             target_pct=50.0, max_hold_days=5)
    assert r["trades"] == 1
    assert r["wins"] == 0
    assert r["win_rate"] == 0.0
    assert r["avg_days_to_win"] == 6.0     # first bar with day-diff > 5 is idx 235 (+6d)


def test_dip_hold_no_entries_when_gate_never_opens():
    # Flat series: no dip, no volume spike -> zero trades -> zeroed result.
    n = 260
    flat = np.full(n, 100.0)
    r = ef.backtest_dip_hold(_frame(flat, flat.copy(), np.full(n, 1000.0)),
                             target_pct=5.0, max_hold_days=180)
    assert r == {"trades": 0, "wins": 0, "win_rate": 0.0, "avg_days_to_win": 0}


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
