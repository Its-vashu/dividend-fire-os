"""Pure-logic unit tests for engines/analysis/portfolio_risk_engine.detect_red_flags
(~line 334). detect_red_flags is a PURE function over a metrics dict (no network),
so we hand-build metrics and assert the EXACT red flags produced.

Thresholds under test (from the module docstring / code):
  single-stock weight > 15%   -> HIGH   STOCK_CONCENTRATION
  sector weight       > 35%   -> HIGH   SECTOR_CONCENTRATION
  beta                > 1.3   -> MEDIUM HIGH_BETA
  avg correlation     > 0.7   -> MEDIUM HIGH_CORRELATION
  max drawdown        < -25%  -> MEDIUM HIGH_DRAWDOWN
  sharpe              < 0.5   -> LOW    POOR_SHARPE
  num holdings        < 5     -> MEDIUM UNDER_DIVERSIFIED
"""
import copy
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import portfolio_risk_engine as pre


def _balanced():
    """A well-diversified portfolio that must trip NO red flags."""
    return {
        "holdings": [{"symbol": f"S{i}", "weight_pct": 10.0} for i in range(8)],
        "sector_concentration": {
            "ENERGY": {"pct": 30.0}, "POWER": {"pct": 25.0},
            "BANKING": {"pct": 25.0}, "FMCG": {"pct": 20.0},
        },
        "beta_vs_nifty": 0.9,
        "avg_correlation": 0.45,
        "max_drawdown_pct": -12.0,
        "sharpe_ratio": 1.1,
        "num_holdings": 8,
    }


def test_balanced_portfolio_has_no_flags():
    assert pre.detect_red_flags(_balanced()) == []


def test_single_stock_over_15pct_is_high_flag():
    m = copy.deepcopy(_balanced())
    m["holdings"][0]["weight_pct"] = 20.0          # S0 now 20% of book
    flags = pre.detect_red_flags(m)
    stock_flags = [f for f in flags if f["type"] == "STOCK_CONCENTRATION"]
    assert len(stock_flags) == 1
    assert stock_flags[0]["severity"] == "HIGH"
    assert "S0" in stock_flags[0]["msg"]


def test_sector_over_35pct_is_high_flag():
    m = copy.deepcopy(_balanced())
    m["sector_concentration"]["ENERGY"]["pct"] = 40.0
    flags = pre.detect_red_flags(m)
    sector_flags = [f for f in flags if f["type"] == "SECTOR_CONCENTRATION"]
    assert len(sector_flags) == 1
    assert sector_flags[0]["severity"] == "HIGH"
    assert "ENERGY" in sector_flags[0]["msg"]


def test_boundary_values_are_not_flagged():
    # Conditions are strict '>' — exactly 15% / 35% must NOT flag.
    m = copy.deepcopy(_balanced())
    m["holdings"][0]["weight_pct"] = 15.0
    m["sector_concentration"]["ENERGY"]["pct"] = 35.0
    assert pre.detect_red_flags(m) == []


def test_multiple_risks_produce_expected_flag_set():
    bad = {
        "holdings": [{"symbol": "BIG", "weight_pct": 40.0},
                     {"symbol": "B2", "weight_pct": 30.0}],
        "sector_concentration": {"ENERGY": {"pct": 70.0}},
        "beta_vs_nifty": 1.8,
        "avg_correlation": 0.9,
        "max_drawdown_pct": -40.0,
        "sharpe_ratio": 0.2,
        "num_holdings": 2,
    }
    flags = pre.detect_red_flags(bad)
    types = [f["type"] for f in flags]
    # both over-weight stocks flagged individually
    assert types.count("STOCK_CONCENTRATION") == 2
    assert {"SECTOR_CONCENTRATION", "HIGH_BETA", "HIGH_CORRELATION",
            "HIGH_DRAWDOWN", "POOR_SHARPE", "UNDER_DIVERSIFIED"} <= set(types)
    # severities are wired correctly
    by_type = {f["type"]: f["severity"] for f in flags}
    assert by_type["SECTOR_CONCENTRATION"] == "HIGH"
    assert by_type["HIGH_BETA"] == "MEDIUM"
    assert by_type["POOR_SHARPE"] == "LOW"


# --------------------------------------------------------------------------------------
# The read boundary. fetch_price_history must go through
# shared.market_data.fetch_history, name every column it consumes, and treat a None
# return as a SKIP — never as a zero contribution to any aggregate.
# --------------------------------------------------------------------------------------
def _series(vals, start="2026-01-01"):
    return pd.Series(vals, index=pd.date_range(start, periods=len(vals), freq="D"))


def _frame(vals, start="2026-01-01"):
    return pd.DataFrame({"Close": vals},
                        index=pd.date_range(start, periods=len(vals), freq="D"))


def test_fetch_price_history_goes_through_the_boundary(monkeypatch):
    seen = []

    def fake(symbol, period=None, ticker=None, required=None, min_rows=0):
        seen.append({"symbol": symbol, "period": period, "ticker": ticker,
                     "required": required, "min_rows": min_rows})
        return _frame([100.0 + i for i in range(40)])

    monkeypatch.setattr(pre, "fetch_history", fake)
    out = pre.fetch_price_history(["COALINDIA", "^NSEI"])
    assert set(out) == {"COALINDIA", "^NSEI"}
    # every consumed column is declared, and the min_rows floor is the maths' own floor
    assert all(c["required"] == ("Close",) for c in seen)
    assert all(c["min_rows"] == pre.MIN_BARS >= 31 for c in seen)
    # index tickers must NOT get a .NS suffix; equities must
    assert seen[0]["ticker"] is None and seen[1]["ticker"] == "^NSEI"


def test_fetch_price_history_none_is_a_skip_not_a_zero(monkeypatch):
    monkeypatch.setattr(pre, "fetch_history",
                        lambda symbol, **kw: None if symbol == "BROKEN"
                        else _frame([100.0 + i for i in range(40)]))
    out = pre.fetch_price_history(["GOOD", "BROKEN"])
    assert list(out) == ["GOOD"]          # absent, never a zeroed series


def _two_stock_portfolio():
    return [{"symbol": "AAA", "shares": 10, "avg_price": 100.0},
            {"symbol": "BBB", "shares": 5, "avg_price": 200.0}]


def _fake_prices(n=60):
    a = _series([100.0 + i + (2.0 if i % 2 else 0.0) for i in range(n)])
    b = _series([200.0 + 0.5 * i - (3.0 if i % 3 else 0.0) for i in range(n)])
    nifty = _series([20000.0 + 12 * i + (60.0 if i % 4 else 0.0) for i in range(n)])
    return {"AAA": a, "BBB": b}, {"^NSEI": nifty}


def test_beta_is_none_not_zero_when_nifty_history_is_missing(monkeypatch):
    stocks, _ = _fake_prices()
    monkeypatch.setattr(pre, "fetch_price_history",
                        lambda syms, period="1y": {} if syms == ["^NSEI"] else stocks)
    m = pre.calculate_metrics(_two_stock_portfolio())
    # a defaulted 0 would read as "zero market risk" — a fabricated number
    assert m["beta_vs_nifty"] is None
    # the stress test still degrades to the un-levered -30%/-50% scenario (unchanged)
    assert m["stress_test"]["30pct_crash_loss_pct"] == -30.0
    flags = pre.detect_red_flags(m)
    assert [f["type"] for f in flags].count("BETA_UNAVAILABLE") == 1
    assert not any(f["type"] == "HIGH_BETA" for f in flags)   # never silently "passes"


def test_beta_is_measured_when_nifty_history_is_present(monkeypatch):
    stocks, nifty = _fake_prices()
    monkeypatch.setattr(pre, "fetch_price_history",
                        lambda syms, period="1y": nifty if syms == ["^NSEI"] else stocks)
    m = pre.calculate_metrics(_two_stock_portfolio())
    assert isinstance(m["beta_vs_nifty"], float)
    assert m["avg_correlation"] is not None
    assert not any(f["type"] == "BETA_UNAVAILABLE" for f in pre.detect_red_flags(m))


def test_avg_correlation_is_none_with_a_single_priced_holding(monkeypatch):
    stocks, nifty = _fake_prices()
    monkeypatch.setattr(pre, "fetch_price_history",
                        lambda syms, period="1y": nifty if syms == ["^NSEI"]
                        else {"AAA": stocks["AAA"]})
    m = pre.calculate_metrics(_two_stock_portfolio())
    # pairwise correlation is undefined with one series: report None, never 0/NaN
    assert m["avg_correlation"] is None
    assert m["num_holdings"] == 1                       # BBB skipped, not zero-filled
    pre.detect_red_flags(m)                             # must not raise on the None


def test_build_output_carries_rule67_provenance():
    out = pre.build_output({"num_holdings": 1}, [])
    meta = out["_meta"]
    assert meta["artifact_type"] == "canonical"
    assert meta["generated_by"] == "engines/analysis/portfolio_risk_engine.py"
    assert meta["canonical_source"] == "holdings.json"
    assert "timestamp" in out and "metrics" in out      # artifact_integrity REQUIRED_KEYS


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


# ----------------------------------------------------- degraded coverage (survivor-weighting)
def _three_stock_portfolio():
    return [{"symbol": "AAA", "shares": 10, "avg_price": 100.0},
            {"symbol": "BBB", "shares": 5, "avg_price": 200.0},
            {"symbol": "CCC", "shares": 100, "avg_price": 50.0}]


def test_metrics_disclose_coverage_when_a_holding_is_unpriced(monkeypatch):
    stocks, nifty = _fake_prices()
    # CCC is dropped by the vendor this run -> only 2 of 3 holdings priced
    monkeypatch.setattr(pre, "fetch_price_history",
                        lambda syms, period="1y": nifty if syms == ["^NSEI"] else stocks)
    m = pre.calculate_metrics(_three_stock_portfolio())
    assert m["coverage"]["priced"] == 2 and m["coverage"]["total"] == 3
    assert m["coverage"]["complete"] is False


def test_concentration_flags_are_suppressed_on_incomplete_coverage():
    """A shrunken denominator inflates every surviving weight; firing a HIGH
    'over-concentration -> TRIM' flag off that is a false real-money signal."""
    m = {
        "coverage": {"priced": 1, "total": 3, "complete": False},
        "holdings": [{"symbol": "AAA", "weight_pct": 100.0}],   # inflated: it's really ~40%
        "sector_concentration": {"PSU": {"pct": 100.0, "value": 1, "stocks": ["AAA"]}},
        "beta_vs_nifty": 1.0, "avg_correlation": 0.3, "max_drawdown_pct": -10.0,
        "sharpe_ratio": 1.2, "num_holdings": 1,
    }
    flags = pre.detect_red_flags(m)
    types = [f["type"] for f in flags]
    assert "STOCK_CONCENTRATION" not in types
    assert "SECTOR_CONCENTRATION" not in types
    assert "DATA_COVERAGE" in types            # disclosed instead of silently trusted


def test_concentration_flags_still_fire_on_complete_coverage():
    m = {
        "coverage": {"priced": 3, "total": 3, "complete": True},
        "holdings": [{"symbol": "AAA", "weight_pct": 40.0}],
        "sector_concentration": {"PSU": {"pct": 40.0, "value": 1, "stocks": ["AAA"]}},
        "beta_vs_nifty": 1.0, "avg_correlation": 0.3, "max_drawdown_pct": -10.0,
        "sharpe_ratio": 1.2, "num_holdings": 8,
    }
    types = [f["type"] for f in pre.detect_red_flags(m)]
    assert "STOCK_CONCENTRATION" in types and "SECTOR_CONCENTRATION" in types
    assert "DATA_COVERAGE" not in types
