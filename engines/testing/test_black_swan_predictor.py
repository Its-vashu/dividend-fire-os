"""
Task #4 — deterministic OFFLINE coverage for the black-swan risk overlay (best_effort, registry).
Pure cycle helpers are tested directly; the aggregate score is tested with ALL network signal
functions monkeypatched, so no live market call is made.

M3 adds the read-boundary contract: every index / FX / commodity series is fetched
through shared.market_data.fetch_history with an explicit `ticker=` and `suffix=None`, and each
signal that needs N bars passes min_rows=N — so a short or holed series yields the existing
'UNKNOWN' state instead of a statistic averaged over fewer bars than it claims.
"""
import ast
import os

import pandas as pd

import engines.scanning.black_swan_predictor as bs


def test_kondratiev_season_boundaries():
    assert bs.get_kondratiev_season(1949) == "SPRING_GROWTH"
    assert bs.get_kondratiev_season(1949 + 14) == "SUMMER_PEAK"
    assert bs.get_kondratiev_season(1949 + 28) == "AUTUMN_DEFLATION"
    assert bs.get_kondratiev_season(1949 + 42) == "WINTER_DEPRESSION"


def test_decennial_phase_all_buckets():
    assert bs.get_decennial_phase(2020) == "WEAK"       # 0
    assert bs.get_decennial_phase(2023) == "RECOVERY"   # 3
    assert bs.get_decennial_phase(2025) == "STRONG"     # 5
    assert bs.get_decennial_phase(2028) == "PEAK_RISK"  # 8


def _patch_signals(monkeypatch, level):
    if level == "high":
        vals = {"estimate_market_cape": ("OVERVALUED", 35.0),
                "get_volatility_regime": ("EXTREME_COMPLACENT", 10.0),
                "check_trend_breakdown": ("MAJOR_BREAKDOWN", -12.0),
                "check_smart_money_exit": ("HEAVY_FII_SELLING", -4000.0),
                "check_currency_stress": ("INR_CRASH", 90.0),
                "check_gold_signal": ("GOLD_RALLYING", 10.0)}
    else:
        vals = {"estimate_market_cape": ("UNKNOWN", 0),
                "get_volatility_regime": ("UNKNOWN", 0),
                "check_trend_breakdown": ("NORMAL", 0.0),
                "check_smart_money_exit": ("UNKNOWN", 0),
                "check_currency_stress": ("STABLE", 0.0),
                "check_gold_signal": ("GOLD_STABLE", 0.0)}
    for name, v in vals.items():
        monkeypatch.setattr(bs, name, lambda *a, _v=v, **k: _v)


def test_score_extreme_when_all_signals_fire(monkeypatch):
    _patch_signals(monkeypatch, "high")
    out = bs.calculate_black_swan_probability()
    # network signals alone contribute 70; year-cycle can only shift it within [-10, +30]
    assert out["risk_score"] >= 60
    assert out["verdict"] in ("EXTREME_RISK", "HIGH_RISK")
    assert "warning signs" in out["action"]
    assert len(out["frameworks_used"]) == 9
    assert out["signals"]


def test_score_low_when_signals_neutral(monkeypatch):
    _patch_signals(monkeypatch, "low")
    out = bs.calculate_black_swan_probability()
    # only the (small) deterministic year-cycle signals remain
    assert 0 <= out["risk_score"] < 40
    assert out["verdict"] in ("OPPORTUNITY_ZONE", "LOW_RISK", "MODERATE_RISK")
    assert {"date", "risk_score", "verdict", "action", "signals", "note", "frameworks_used"} <= set(out)


def test_estimate_cape_failsafe_on_network_error(monkeypatch):
    def boom(sym):
        raise RuntimeError("no net")
    monkeypatch.setattr(bs.yf, "Ticker", boom)
    label, pe = bs.estimate_market_cape()
    assert label == "UNKNOWN" and pe == 0


# ---------------------------------------------------------------------------
# M3 — the read boundary: index/FX tickers, and honest min_rows floors
# ---------------------------------------------------------------------------

def _frame(closes):
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="B")
    return pd.DataFrame({"Close": [float(c) for c in closes]}, index=idx)


def _record_fetch(monkeypatch, result=None):
    """Replace the boundary with a recorder. Returns the list of captured kwargs."""
    calls = []

    def fake_fetch(symbol, **kw):
        calls.append(kw)
        return result

    monkeypatch.setattr(bs, "fetch_history", fake_fetch)
    return calls


# (signal function, expected ticker, expected period, expected min_rows)
_SIGNAL_CONTRACT = [
    (bs.get_volatility_regime, "^INDIAVIX", "3mo", bs._MIN_BARS_VIX),
    (bs.check_trend_breakdown, "^NSEI", "1y", bs._MIN_BARS_200DMA),
    (bs.check_currency_stress, "INR=X", "3mo", bs._MIN_BARS_3M_MEAN),
    (bs.check_gold_signal, "GLD", "3mo", bs._MIN_BARS_3M_MEAN),
]


def test_every_signal_fetches_its_own_ticker_without_an_nse_suffix(monkeypatch):
    """^INDIAVIX / ^NSEI / INR=X / GLD are not NSE symbols — '.NS' must never be appended."""
    for fn, ticker, period, min_rows in _SIGNAL_CONTRACT:
        calls = _record_fetch(monkeypatch, result=None)
        fn()
        assert len(calls) == 1, fn.__name__
        kw = calls[0]
        assert kw["ticker"] == ticker, fn.__name__
        assert kw["suffix"] is None, fn.__name__
        assert not kw["ticker"].endswith(".NS"), fn.__name__
        assert kw["period"] == period, fn.__name__
        assert kw["required"] == ("Close",), fn.__name__
        assert kw["min_rows"] == min_rows, fn.__name__


def test_signals_return_unknown_instead_of_averaging_a_short_series(monkeypatch):
    """Boundary says "not enough trustworthy bars" -> the signal contributes nothing."""
    _record_fetch(monkeypatch, result=None)
    for fn, _t, _p, _m in _SIGNAL_CONTRACT:
        label, value = fn()
        assert label == "UNKNOWN", fn.__name__
        assert value == 0, fn.__name__


def test_200dma_floor_is_the_exact_window_it_claims():
    """The whole point of min_rows=200: the 200DMA must be 200 bars, never fewer."""
    assert bs._MIN_BARS_200DMA == 200


def test_trend_breakdown_averages_only_the_last_200_bars(monkeypatch):
    """A longer series must not drag the 200DMA: 50 stale ₹1 bars + 200 bars at ₹100
    is a 200DMA of exactly 100.00 (NORMAL). Averaging all 250 would give 80.20 and
    wrongly report OVEREXTENDED."""
    _record_fetch(monkeypatch, result=_frame([1.0] * 50 + [100.0] * 200))
    label, distance = bs.check_trend_breakdown()
    assert label == "NORMAL"
    assert abs(distance) < 1e-9


def test_trend_breakdown_reads_a_real_breakdown(monkeypatch):
    """200 bars at ₹100 then a last bar at ₹80 -> price below a ~₹99.9 200DMA."""
    _record_fetch(monkeypatch, result=_frame([100.0] * 200 + [80.0]))
    label, distance = bs.check_trend_breakdown()
    assert label == "MAJOR_BREAKDOWN"
    assert distance < -10


def test_vix_reads_the_latest_close_only(monkeypatch):
    """The VIX verdict is a level read; widening the fetch window changes no output."""
    _record_fetch(monkeypatch, result=_frame([25.0] * 40 + [10.5]))
    label, value = bs.get_volatility_regime()
    assert label == "EXTREME_COMPLACENT"
    assert value == 10.5


def test_currency_and_gold_means_use_the_returned_window(monkeypatch):
    """Behaviour preserved: the mean is over the whole fetched window (not a re-sliced
    one); min_rows only guards the SAMPLE SIZE."""
    _record_fetch(monkeypatch, result=_frame([100.0] * 49 + [110.0]))
    # mean = (49*100 + 110)/50 = 100.2 -> current 110 is +9.78% above it
    label, value = bs.check_currency_stress()
    assert label == "INR_CRASH" and value == 110.0
    label, change = bs.check_gold_signal()
    assert label == "GOLD_RALLYING" and change > 8


def test_no_raw_bar_fetch_remains_in_the_engine():
    """M3 acceptance, guarded structurally (AST, so comments/docstrings cannot trip it).

    `estimate_market_cape` keeps a direct `yf.Ticker(...).info` call on purpose — that is
    the metadata endpoint, not a bar fetch, so there is no price frame to validate.
    `check_smart_money_exit` keeps its direct NSE HTTP call (D2's boundary, not this one).
    """
    path = os.path.join(os.path.dirname(bs.__file__), "black_swan_predictor.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    raw = [n.lineno for n in ast.walk(tree)
           if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
           and n.func.attr == "history"]
    assert raw == [], f"raw bar fetch still present at line(s) {raw}"
