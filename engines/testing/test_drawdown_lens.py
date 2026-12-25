"""Offline tests for the price fall vs profit lens."""
import sys
import types

import pandas as pd

from engines.analysis import drawdown_lens as dl


def test_earnings_trend():
    # newest-first: latest 300 < oldest 450 = DECLINING
    assert dl.earnings_trend([300, 420, 500, 450]) == "DECLINING"
    assert dl.earnings_trend([700, 600, 500, 400]) == "GROWING"   # latest 700 > oldest 400
    assert dl.earnings_trend([510, 500, 505, 500]) == "FLAT"      # within +/-15%
    assert dl.earnings_trend([100]) == "UNKNOWN"
    assert dl.earnings_trend([]) == "UNKNOWN"


def test_classify_deep_fall_with_falling_profit_is_value_trap():
    # far below the peak + declining earnings
    assert dl.classify(-61.5, "DECLINING")["label"] == "VALUE_TRAP"


def test_classify_quality_dip():
    assert dl.classify(-40, "GROWING")["label"] == "QUALITY_DIP"
    assert dl.classify(-40, "FLAT")["label"] == "QUALITY_DIP"


def test_classify_near_peak_and_mild():
    assert dl.classify(-5, "GROWING")["label"] == "NEAR_PEAK"
    assert dl.classify(-20, "GROWING")["label"] == "MILD_DIP"   # between -15 and -25


def test_classify_deep_drop_unknown_earnings():
    assert dl.classify(-50, "UNKNOWN")["label"] == "DEEP_DROP_UNKNOWN_EARNINGS"


def test_classify_none_drawdown():
    assert dl.classify(None, "GROWING")["label"] == "UNKNOWN"


def test_round_trip_gives_back_most_of_the_gain():
    # bought 600.0, peaked 2294, now 888.85 -> was +282%, now +48%, gave back ~234 pts
    rt = dl.round_trip(600.0, 2294, 888.85)
    assert rt["gain_at_peak_pct"] == 282.3
    assert rt["gain_now_pct"] == 48.1
    assert rt["given_back_pts"] == 234.2
    assert rt["round_tripped"] is True


def test_round_trip_not_flagged_when_small_gain():
    # a stock that never ran up much shouldn't be a 'round-trip'
    rt = dl.round_trip(100, 110, 95)
    assert rt["round_tripped"] is False


def test_round_trip_guards_bad_input():
    assert dl.round_trip(0, 100, 50) == {}
    assert dl.round_trip(100, None, 50) == {}


# --------------------------------------------------------------------------------------
# Analyze_symbol's bars must come from the validated read boundary
# (shared.market_data.fetch_history), declaring every column it consumes.
# --------------------------------------------------------------------------------------
def _frame(closes, start="2020-01-01"):
    return pd.DataFrame({"Close": [float(c) for c in closes]},
                        index=pd.date_range(start, periods=len(closes), freq="D"))


def _stub_income_stmt(monkeypatch, stmt=None):
    """yfinance is still used for the income statement (metadata, not bars) — stub it so
    analyze_symbol never touches the network in tests."""
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: types.SimpleNamespace(income_stmt=stmt)
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def test_analyze_symbol_declares_close_only_and_a_real_min_rows(monkeypatch):
    seen = {}
    _stub_income_stmt(monkeypatch)

    def fake(symbol, period=None, required=None, min_rows=0):
        seen.update(symbol=symbol, period=period, required=required, min_rows=min_rows)
        return _frame([100.0] * 40)

    monkeypatch.setattr(dl, "fetch_history", fake)
    dl.analyze_symbol("COFORGE")
    assert seen["symbol"] == "COFORGE" and seen["period"] == "5y"
    assert seen["required"] == ("Close",)          # the only column the maths reads
    assert seen["min_rows"] == dl.MIN_BARS == 30


def test_analyze_symbol_computes_peak_and_drawdown_from_clean_bars(monkeypatch):
    _stub_income_stmt(monkeypatch)
    # runs 100 -> 200 -> 80: peak 200, last 80 => -60.0%
    closes = list(range(100, 201)) + list(range(199, 79, -1))
    monkeypatch.setattr(dl, "fetch_history", lambda *a, **k: _frame(closes))
    r = dl.analyze_symbol("COFORGE")
    assert r["peak"] == 200 and r["price"] == 80
    assert r["drawdown_pct"] == -60.0
    assert r["bars"] == len(closes)
    assert r["label"] == "DEEP_DROP_UNKNOWN_EARNINGS"    # no income stmt stubbed in


def test_analyze_symbol_none_is_unknown_never_a_guessed_peak(monkeypatch):
    _stub_income_stmt(monkeypatch)
    monkeypatch.setattr(dl, "fetch_history", lambda *a, **k: None)
    r = dl.analyze_symbol("NEWLIST")
    assert r["label"] == "UNKNOWN"
    assert "insufficient trustworthy price history" in r["verdict"]
    # no fabricated peak / price / drawdown leaks into the row
    assert "peak" not in r and "price" not in r and "drawdown_pct" not in r
