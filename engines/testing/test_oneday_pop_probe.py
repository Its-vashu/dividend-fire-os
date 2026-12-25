"""
Task #4 — deterministic OFFLINE coverage for the one-day pop probe (best_effort, registry).
_probe_symbol() is pure (takes a DataFrame); run()'s network guard is tested via a monkeypatched
yfinance that fails every fetch. No live call, real artifact never overwritten.
"""
import pandas as pd
import pytest
import engines.validation.oneday_pop_probe as pp


def _frame(closes, highs=None, lows=None, vols=None):
    n = len(closes)
    idx = pd.date_range("2023-01-01", periods=n)
    return pd.DataFrame({"Close": closes,
                         "High": highs if highs is not None else closes,
                         "Low": lows if lows is not None else closes,
                         "Volume": vols if vols is not None else [1000.0] * n}, index=idx)


def test_probe_symbol_no_entries_on_flat_series():
    entries, hit, w, l, o, rets = pp._probe_symbol(_frame([100.0] * 300))
    assert entries == 0 and w == 0 and l == 0 and o == 0 and rets == []
    assert all(v == 0 for v in hit.values())
    assert set(hit.keys()) == {(t, win) for t in pp.TARGETS for win in pp.HOLD_DAYS}


def test_probe_symbol_detects_one_entry_and_pop():
    # baseline 90, a run-up to 110, then a -9% dip to 100 WITH a volume spike -> one dip entry
    base = [90.0] * 205
    tail = [100.0, 102.0, 104.0, 106.0, 108.0, 110.0, 100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0]
    closes = base + tail
    vols = [1000.0] * len(closes)
    vols[211] = 5000.0                         # spike only on the dip-entry day (index 211 = 100.0)
    entries, hit, w, l, o, rets = pp._probe_symbol(_frame(closes, vols=vols))
    assert entries == 1
    assert hit[(1.0, 1)] == 1                   # popped +1% the very next session (101 >= 100*1.01)
    assert (w + l + o) == 1 and len(rets) == 1


def test_run_refuses_on_network_block(monkeypatch):
    """A2: fetches now go through the market-data boundary, which swallows vendor errors and
    returns None — so an IP block shows up as too-few-stocks, and the probe must still refuse
    to overwrite the good artifact."""
    import sys
    import types

    class _Boom:
        def history(self, **kwargs):
            raise RuntimeError("blocked")

    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: _Boom()
    monkeypatch.setitem(sys.modules, "yfinance", fake)

    with pytest.raises(RuntimeError, match="REFUSING to overwrite"):
        pp.run()
