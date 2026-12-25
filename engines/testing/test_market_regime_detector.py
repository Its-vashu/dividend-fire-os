"""
Task #4 — deterministic OFFLINE coverage for the market-regime detector (best_effort, registry).
The pure strategy-adjustment map is tested directly; the regime classifier is driven by a
monkeypatched yfinance returning synthetic price series (no live call).
"""
import pandas as pd
import engines.data.market_regime_detector as mr


def _patch_market_data(monkeypatch, closes=None, raise_exc=None):
    """Patch the yfinance module the A2 boundary imports lazily, so the full real path
    (fetch_history -> clean_ohlcv -> engine) is exercised offline."""
    import sys
    import types
    idx = pd.date_range("2025-01-01", periods=len(closes or []))
    df = pd.DataFrame({"Close": [float(c) for c in (closes or [])]}, index=idx)

    class FT:
        def history(self, **kwargs):
            if raise_exc:
                raise raise_exc
            return df

    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: FT()
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def test_strategy_adjustment_all_branches():
    expected = {"BULL": 0, "BEAR": 15, "CORRECTION": 5, "SIDEWAYS": 10, "MIXED": 5, "UNKNOWN": 5}
    for regime, qa in expected.items():
        adj = mr.get_regime_strategy_adjustment(regime)
        assert adj["quality_adjustment"] == qa
        assert {"target_multiplier", "stop_multiplier", "recommendation"} <= set(adj)
    # BEAR is the most defensive (smaller targets, tighter stops than BULL)
    assert mr.get_regime_strategy_adjustment("BEAR")["target_multiplier"] < \
        mr.get_regime_strategy_adjustment("BULL")["target_multiplier"]


def test_detect_regime_bull_on_uptrend(monkeypatch):
    _patch_market_data(monkeypatch, range(100, 360))   # strong steady uptrend
    d = mr.detect_nifty_regime()
    assert d["regime"] == "BULL"
    assert d["above_200ma"] is True and d["mom_3m_pct"] > 5


def test_detect_regime_bear_on_downtrend(monkeypatch):
    _patch_market_data(monkeypatch, range(360, 100, -1))   # steady downtrend
    d = mr.detect_nifty_regime()
    assert d["regime"] == "BEAR"
    assert d["above_200ma"] is False and d["mom_3m_pct"] < -5


def test_detect_regime_unknown_on_error(monkeypatch):
    _patch_market_data(monkeypatch, [100.0], raise_exc=RuntimeError("net down"))
    d = mr.detect_nifty_regime()
    assert d["regime"] == "UNKNOWN" and "error" in d
