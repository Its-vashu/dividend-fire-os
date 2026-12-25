"""Lock the conviction funnel's honesty + gate logic (no network — pure functions).

Also locks the M4 fetch-boundary migration for this engine: the ^NSEI index site and the
per-symbol site must ask the boundary for the right ticker/suffix/min_rows, and
precision_engine_v8.signal_v8 (which _score_technical reuses, and which the CORE
walkforward_validator also imports) must keep its plain-DataFrame input contract.
"""
import sys
import types

import numpy as np
import pandas as pd
import pytest

from engines.prediction import phased_conviction_engine as E


def _bundle(cmp_, high20, ma200, info=None):
    return {"symbol": "TEST", "cap": "LARGE", "cmp": cmp_, "high20": high20,
            "ma200": ma200, "ma50": ma200, "ma20": ma200, "vol20": 1_000_000,
            "close": np.array([cmp_] * 300, dtype=float), "info": info or {}}


def test_dip_trend_gate():
    # above 200MA + >=5% dip -> DIP_READY
    assert E._gate_dip_trend(_bundle(94, 100, 80))[0] == "DIP_READY"
    # shallow dip -> NEAR
    assert E._gate_dip_trend(_bundle(97, 100, 80))[0] == "NEAR"
    # extended (no dip) -> FAIL
    assert E._gate_dip_trend(_bundle(100, 100, 80))[0] == "FAIL"
    # below 200MA -> FAIL (trend broken)
    assert E._gate_dip_trend(_bundle(94, 100, 96))[0] == "FAIL"


def test_liquidity_budget_gate():
    assert E._gate_liquidity_budget(_bundle(400, 420, 380))[0] is True
    # too expensive for budget
    assert E._gate_liquidity_budget(_bundle(9000, 9500, 8000))[0] is False
    # illiquid
    b = _bundle(400, 420, 380); b["vol20"] = 100
    assert E._gate_liquidity_budget(b)[0] is False


def test_research_score_is_a_bounded_pass_through_composite():
    """Replaces test_calibration_never_exceeds_ceiling — _calibrate/HONEST_CEILING were
    removed 28-Aug-2026 along with the falsified dip-hold anchor they blended toward (see
    phased_conviction_engine's module docstring). research_score_pct is the SAME 6-factor
    weighted composite that already existed, with no cap/floor/prior — bounded 0-100
    naturally because WEIGHTS sums to 1.0 and every phase score is already 0-100."""
    lo = E._research_score({k: 0.0 for k in E.WEIGHTS})
    hi = E._research_score({k: 100.0 for k in E.WEIGHTS})
    assert lo == 0.0 and hi == 100.0
    # a genuine weighted average, not a flat average — technical (0.28) dominates fundamental_div (0.22)
    mix = E._research_score({"technical": 100.0, "fundamental_div": 0.0, "macro": 50.0,
                             "framework": 50.0, "institutional": 50.0, "news": 50.0})
    assert mix == round(100 * 0.28 + 0 * 0.22 + 50 * (0.16 + 0.14 + 0.10 + 0.10), 1)


def test_mentor_panel_range():
    score = E._mentor_panel({"trailingPE": 20, "returnOnEquity": 0.2,
                             "debtToEquity": 30, "beta": 0.8, "sector": "Energy",
                             "revenueGrowth": 0.15})
    assert 0 <= score <= 100


def test_fundamental_score_range_and_strings_safe():
    s, detail = E._score_fundamental_div(_bundle(400, 420, 380,
        info={"trailingPE": 12, "returnOnEquity": 0.2, "debtToEquity": 30,
              "dividendYield": 0.05, "payoutRatio": 0.4}))
    assert 0 <= s <= 100
    assert "div_yield" in detail


def test_assert_honest_blocks_forbidden_token():
    bad = {"candidates": [], "x": "this is a guaranteed 100% sure shot"}
    with pytest.raises(AssertionError):
        E._assert_honest(bad)
    # clean output passes
    E._assert_honest({"candidates": [{"research_score_pct": 88.0}]})


def test_assert_honest_blocks_out_of_range_score():
    """Replaces test_assert_honest_blocks_over_ceiling — there is no HONEST_CEILING any
    more (that capped a probability-shaped claim; research_score_pct makes no such claim),
    but a score outside its natural 0-100 bound would still mean a phase score misbehaved."""
    with pytest.raises(AssertionError):
        E._assert_honest({"candidates": [{"research_score_pct": 150.0}]})


def test_assert_honest_blocks_a_leaked_sizing_field():
    """The removed real-money fields must never reappear even if some future change
    reintroduces them by accident."""
    with pytest.raises(AssertionError):
        E._assert_honest({"candidates": [{"research_score_pct": 80.0, "shares": 5}]})
    with pytest.raises(AssertionError):
        E._assert_honest({"candidates": [{"research_score_pct": 80.0, "capital": 4000.0}]})


# ---- M4: fetch boundary wiring (no network) ------------------------------------
def _price_frame(n=260, start=100.0, step=0.08):
    idx = pd.date_range("2024-01-01", periods=n, freq="B")
    close = start + step * np.arange(n)
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99,
                         "Close": close, "Volume": np.full(n, 1_000_000.0)}, index=idx)


def test_market_context_index_site_uses_index_ticker(monkeypatch):
    """^NSEI takes NO '.NS' suffix — the index site must pass ticker + suffix=None."""
    seen = {}

    def _fake(symbol, **kw):
        seen["symbol"] = symbol
        seen.update(kw)
        return None

    monkeypatch.setattr(E, "fetch_history", _fake)
    stub = types.ModuleType("engines.data.market_regime_detector")
    stub.detect_nifty_regime = lambda: {"regime": "SIDEWAYS"}
    monkeypatch.setitem(sys.modules, "engines.data.market_regime_detector", stub)

    ctx = E._market_context()
    assert seen["ticker"] == "^NSEI"
    assert seen["suffix"] is None
    assert seen["min_rows"] >= 200            # >= the 200-bar MA computed on it
    assert ctx["regime"] == "SIDEWAYS"


def test_fetch_bundle_per_symbol_site_uses_default_ns_path(monkeypatch):
    seen = {}

    def _fake(symbol, **kw):
        seen["symbol"] = symbol
        seen.update(kw)
        return None

    monkeypatch.setattr(E, "fetch_history", _fake)
    assert E._fetch_bundle("COALINDIA", "LARGE") is None       # None frame -> no bundle

    assert seen["symbol"] == "COALINDIA"
    assert "ticker" not in seen and "suffix" not in seen        # default ".NS" path
    assert seen["min_rows"] >= 210                             # >= the 200-bar MA + margin
    assert {"Close", "High", "Volume"}.issubset(set(seen["required"]))


def test_fetch_bundle_builds_from_boundary_frame(monkeypatch):
    df = _price_frame(260)
    monkeypatch.setattr(E, "fetch_history", lambda symbol, **kw: df)

    class _T:
        def __init__(self, _tkr):
            self.info = {"sector": "Energy"}

    monkeypatch.setattr(E.yf, "Ticker", _T)

    b = E._fetch_bundle("COALINDIA", "LARGE")
    assert b["symbol"] == "COALINDIA" and b["cap"] == "LARGE"
    assert b["sector"] == "Energy"
    assert b["cmp"] == pytest.approx(float(df["Close"].iloc[-1]))
    assert b["ma200"] == pytest.approx(float(df["Close"].iloc[-200:].mean()))
    assert b["vol20"] == pytest.approx(1_000_000.0)


def test_signal_v8_input_contract_unchanged():
    """_score_technical AND the core walkforward_validator both hand signal_v8 a plain
    OHLCV DataFrame. It must keep fetching nothing and returning the same 5 keys."""
    from engines.prediction.precision_engine_v8 import signal_v8

    df = _price_frame(300)
    df.iloc[-30:, df.columns.get_loc("Volume")] = 3_000_000.0   # volume confirmation
    info = {"sector": "Energy", "trailingPE": 12, "returnOnEquity": 0.18,
            "debtToEquity": 40}

    sig = signal_v8(df, info, "COALINDIA", 30)
    assert set(sig) == {"price", "target", "stop", "stock_type", "quality_score"}
    assert sig["stock_type"] == "MACRO_TAILWIND"
    assert sig["stop"] < sig["price"] < sig["target"]
    assert sig["price"] == pytest.approx(float(df["Close"].iloc[-1]))
    # MACRO_TAILWIND @ 30D = +2.5% target / -3.0% stop (unchanged calibration)
    assert sig["target"] == pytest.approx(sig["price"] * 1.025)
    assert sig["stop"] == pytest.approx(sig["price"] * 0.970)
    # too little history -> None, not an exception (the caller's only contract)
    assert signal_v8(df.iloc[:100], info, "COALINDIA", 30) is None
