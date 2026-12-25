"""Network-free tests for engines/analysis/passive_benchmark.py (pure return math + verdict)."""
import os
import sys
import types

import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import passive_benchmark as pb
from engines.analysis.passive_benchmark import (
    window_return_pct, weighted_portfolio_return, summarize,
    return_on_cost, earliest_inception,
)
from shared.honesty_guard import find_direction_claims


def test_window_return_pct():
    assert window_return_pct(100, 110) == 10.0
    assert window_return_pct(200, 150) == -25.0
    assert window_return_pct(0, 100) is None       # bad base -> None, never fabricated
    assert window_return_pct(None, 100) is None


def test_weighted_portfolio_return_mv_weighted():
    # 5000 @ +10%, 15000 @ +2%  -> (5000*10 + 15000*2)/20000 = 4.0
    r = weighted_portfolio_return({"A": 10.0, "B": 2.0}, {"A": 5000, "B": 15000})
    assert abs(r - 4.0) < 1e-9


def test_weighted_skips_unpriced_and_zero_weight():
    r = weighted_portfolio_return({"A": 10.0, "B": None, "C": 5.0},
                                  {"A": 1000, "B": 9999, "C": 0})
    assert r == 10.0                                # only A counts
    assert weighted_portfolio_return({}, {}) is None


def test_summarize_alpha_and_verdict():
    win = summarize(12.0, 8.0)
    assert win["alpha_pct"] == 4.0 and "kept pace or ahead" in win["verdict"]
    lose = summarize(5.0, 11.0)
    assert lose["alpha_pct"] == -6.0 and "passive index matched or beat" in lose["verdict"]
    assert summarize(None, 8.0)["alpha_pct"] is None


def test_return_on_cost_since_inception():
    assert return_on_cost(10000, 12000) == 20.0     # +20% blended on cost
    assert return_on_cost(10000, 8000) == -20.0
    assert return_on_cost(0, 5000) is None          # no cost -> None, never fabricated
    assert return_on_cost(None, 5000) is None


def test_earliest_inception_prefers_real_buy_date():
    lots = [{"buy_date": "2026-05-21"}, {"buy_date": None}, {"buy_date": "2025-11-03"}]
    assert earliest_inception(lots) == ("2025-11-03", "earliest_buy_date")
    # no buy_dates -> assumed config (labelled) or unknown, never invented
    assert earliest_inception([{"buy_date": None}], fallback="2025-01-01") == ("2025-01-01", "assumed_config")
    assert earliest_inception([{"buy_date": None}]) == (None, "unknown")


def test_verdicts_have_no_direction_claims():
    # decision-quality statement, never a price forecast (Rule #65)
    for p, b in [(12, 8), (5, 11), (None, 8)]:
        assert find_direction_claims(summarize(p, b)["verdict"]) == []


# --------------------------------------------------------------------------------------
# All THREE bar-fetch sites go through the validated read boundary, keep
# auto_adjust=True EXPLICIT (total return on both sides) and keep their start= windows.
# The live quote deliberately stays on fast_info (B2 owns the quote helper), so the
# benchmark anchors on exactly the price it always did.
# --------------------------------------------------------------------------------------
def _frame(closes, start="2025-01-01"):
    return pd.DataFrame({"Close": [float(c) for c in closes]},
                        index=pd.date_range(start, periods=len(closes), freq="D"))


def _wire(monkeypatch, *, lots, quotes, frames):
    """quotes: {symbol_with_suffix: last_price|None}. frames: fetch_history return by key
    (bare symbol for holdings, the benchmark ticker for the index). Returns the call log."""
    from shared import holdings_store as hs
    holdings = [{"symbol": l["symbol"], "shares": l["qty"], "avg_price": l["buy_avg"]}
                for l in lots]
    monkeypatch.setattr(hs, "as_holdings", lambda *a, **k: holdings)
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: lots)

    def _ticker(t):
        p = quotes.get(t)
        if p is None:
            raise RuntimeError(f"no quote for {t}")
        return types.SimpleNamespace(fast_info=types.SimpleNamespace(last_price=p))

    fake_yf = types.ModuleType("yfinance")
    fake_yf.Ticker = _ticker
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)

    calls = []

    def fake_fetch(symbol=None, ticker=None, start=None, auto_adjust=None,
                   required=None, min_rows=0, **kw):
        calls.append({"symbol": symbol, "ticker": ticker, "start": start,
                      "auto_adjust": auto_adjust, "required": required,
                      "min_rows": min_rows})
        return frames.get(ticker or symbol)

    monkeypatch.setattr(pb, "fetch_history", fake_fetch)
    return calls


def test_build_keeps_auto_adjust_and_start_windows_explicit(monkeypatch):
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    calls = _wire(monkeypatch, lots=lots, quotes={"AAA.NS": 120.0},
                  frames={"AAA": _frame([100.0, 120.0]),
                          pb.BENCHMARK_SYMBOL: _frame([200.0, 220.0])})
    pb.build(write=False)
    assert len(calls) == 3                                  # 1 holding + 2 benchmark windows
    assert all(c["auto_adjust"] is True for c in calls)      # TOTAL return on BOTH sides
    assert all(c["required"] == ("Close",) for c in calls)
    assert all(c["min_rows"] == pb.MIN_WINDOW_BARS == 2 for c in calls)
    assert all(c["start"] for c in calls)                   # start= window, never period=
    # the benchmark already carries its suffix -> ticker=, never "NIFTYBEES.NS.NS"
    bench = [c for c in calls if c["ticker"]]
    assert len(bench) == 2 and all(c["ticker"] == pb.BENCHMARK_SYMBOL for c in bench)
    assert calls[0]["ticker"] is None and calls[0]["symbol"] == "AAA"


def test_build_computes_alpha_from_both_windows(monkeypatch):
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    _wire(monkeypatch, lots=lots, quotes={"AAA.NS": 120.0},
          frames={"AAA": _frame([100.0, 120.0]),
                  pb.BENCHMARK_SYMBOL: _frame([200.0, 220.0])})
    out = pb.build(write=False)
    assert out["trailing"]["portfolio_return_pct"] == 20.0
    assert out["trailing"]["benchmark_return_pct"] == 10.0
    assert out["since_inception"]["portfolio_return_on_cost_pct"] == 20.0   # 1200 on 1000
    assert out["n_priced"] == 1


def test_missing_bars_skip_the_return_but_keep_the_real_market_value(monkeypatch):
    """A bars gap must not erase a holding's market value (the quote is a separate fact),
    and must never contribute a 0% return to the weighted average."""
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"},
            {"symbol": "NOBARS", "qty": 5, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    _wire(monkeypatch, lots=lots, quotes={"AAA.NS": 120.0, "NOBARS.NS": 200.0},
          frames={"AAA": _frame([100.0, 120.0]), "NOBARS": None,
                  pb.BENCHMARK_SYMBOL: _frame([200.0, 220.0])})
    out = pb.build(write=False)
    assert out["n_priced"] == 1                                   # NOBARS has no return
    assert out["trailing"]["portfolio_return_pct"] == 20.0        # AAA only, not diluted
    assert out["since_inception"]["current_value"] == 2200.0      # 10x120 + 5x200 counted


def test_unquotable_holding_is_skipped_not_zeroed(monkeypatch):
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"},
            {"symbol": "DEAD", "qty": 5, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    _wire(monkeypatch, lots=lots, quotes={"AAA.NS": 120.0},        # DEAD.NS raises
          frames={"AAA": _frame([100.0, 120.0]), "DEAD": _frame([100.0, 50.0]),
                  pb.BENCHMARK_SYMBOL: _frame([200.0, 220.0])})
    out = pb.build(write=False)
    assert out["since_inception"]["current_value"] == 1200.0       # no 0-valued DEAD row
    assert out["trailing"]["portfolio_return_pct"] == 20.0         # DEAD carries no weight


def test_nan_quote_never_poisons_the_aggregate(monkeypatch):
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    _wire(monkeypatch, lots=lots, quotes={"AAA.NS": float("nan")},
          frames={"AAA": _frame([100.0, 120.0]),
                  pb.BENCHMARK_SYMBOL: _frame([200.0, 220.0])})
    out = pb.build(write=False)
    assert out["since_inception"]["current_value"] == 0.0          # not NaN -> write-safe
    assert out["since_inception"]["portfolio_return_on_cost_pct"] is None


def test_missing_benchmark_bars_give_no_alpha_not_a_flat_index(monkeypatch):
    lots = [{"symbol": "AAA", "qty": 10, "buy_avg": 100.0, "buy_date": "2025-01-01"}]
    _wire(monkeypatch, lots=lots, quotes={"AAA.NS": 120.0},
          frames={"AAA": _frame([100.0, 120.0]), pb.BENCHMARK_SYMBOL: None})
    out = pb.build(write=False)
    assert out["trailing"]["benchmark_return_pct"] is None
    assert out["alpha_pct"] is None                                # never 20% "alpha"
    assert out["verdict"] == "insufficient data to compare"


if __name__ == "__main__":
    import inspect
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if not (name.startswith("test_") and callable(fn)):
            continue
        if inspect.signature(fn).parameters:      # needs a pytest fixture -> run via pytest
            print(f"  SKIP {name} (needs pytest fixtures)")
            continue
        n += 1
        try:
            fn(); q += 1; print(f"  PASS {name}")
        except Exception as e:
            print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
