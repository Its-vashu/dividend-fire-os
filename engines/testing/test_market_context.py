"""
Task #3 guard — the market-context cron engine that pre-builds the /valuation /seasonality
/scorecard cache artifacts (so those pages are READ-ONLY, no request-time fetch).

Offline only: we never let the build_* bodies touch the network. `nsepython` is stubbed via
sys.modules and `fetch_history` is monkeypatched, so the tests verify the module's shape, the
orchestration logic, the registry wiring — and (M3) that every index price series is fetched
through the validated market-data boundary with an explicit index ticker.
"""
import ast
import os
import sys
import types
from datetime import date, timedelta

import pandas as pd
import pytest

from engines.analysis import market_context as mc
from shared import engine_registry as reg


def test_engine_exposes_three_sections():
    assert set(mc._SECTIONS) == {"valuation", "seasonality", "scorecard"}
    assert all(callable(f) for f in mc._SECTIONS.values())
    for fn in ("build", "build_valuation", "build_seasonality", "build_scorecard"):
        assert callable(getattr(mc, fn))


def test_build_orchestration_is_offline_for_empty_or_unknown():
    # empty list -> nothing built; unknown section -> skipped. Neither touches the network.
    assert mc.build(sections=[], write=False) == {}
    assert mc.build(sections=["bogus"], write=False) == {}


def test_build_section_ok_wraps_result_and_errors():
    assert mc.build_section_ok(lambda write: {"x": 1}, False) is True
    assert mc.build_section_ok(lambda write: None, False) is False

    def boom(write):
        raise RuntimeError("nse blocked")
    assert mc.build_section_ok(boom, False) is False


def test_registry_rows_point_at_this_engine_and_cache_artifacts():
    expected = {
        "valuation": "outputs/cache/valuation.json",
        "seasonality": "outputs/cache/seasonality.json",
        "scorecard": "outputs/cache/scorecard.json",
    }
    for eid, art in expected.items():
        e = reg.by_id(eid)
        assert e is not None, f"{eid} not registered"
        assert e["artifact"] == art
        assert e["module"] == "engines.analysis.market_context"
        assert e["criticality"] == "best_effort"


# ---------------------------------------------------------------------------
# M3 — every price series goes through the validated boundary, as an INDEX ticker
# ---------------------------------------------------------------------------

def _monthly_frame(n, start="2010-01-31", first=1000.0):
    """n monthly bars with a gently rising close (enough shape for the pure math)."""
    idx = pd.date_range(start, periods=n, freq="ME")
    closes = [first * (1.0 + 0.01 * (i % 7)) + i for i in range(n)]
    return pd.DataFrame({"Close": closes}, index=idx)


def _record_fetch(monkeypatch, result=None):
    """Replace the boundary with a recorder. Returns the list of captured kwargs."""
    calls = []

    def fake_fetch(symbol, **kw):
        calls.append(kw)
        return result

    monkeypatch.setattr(mc, "fetch_history", fake_fetch)
    return calls


def _stub_nsepython(monkeypatch, n=320):
    """Stub the NSE P/E feed so build_valuation runs fully offline."""
    d0 = date(2010, 1, 1)
    rows = [{"DATE": (d0 + timedelta(days=7 * i)).strftime("%d %b %Y"),
             "pe": 15.0 + (i % 11),          # varied, so the forward analysis is meaningful
             "pb": 3.0,
             "divYield": 1.2} for i in range(n)]
    mod = types.ModuleType("nsepython")
    mod.index_pe_pb_div = lambda *a, **k: pd.DataFrame(rows)
    monkeypatch.setitem(sys.modules, "nsepython", mod)


def _assert_index_ticker(kw, ticker):
    """The one invariant M3 exists for: index/FX tickers never get an NSE suffix."""
    assert kw["ticker"] == ticker
    assert kw["suffix"] is None
    assert not kw["ticker"].endswith(".NS")
    assert kw["required"] == ("Close",)


def test_valuation_fetches_nifty_through_boundary_as_index_ticker(monkeypatch):
    _stub_nsepython(monkeypatch)
    calls = _record_fetch(monkeypatch, result=None)

    d = mc.build_valuation(write=False)

    assert d is not None                       # P/E section survives a dead price feed
    assert len(calls) == 1
    _assert_index_ticker(calls[0], "^NSEI")
    assert calls[0]["period"] == "max"
    # old guard was `len(h) > 250`; now enforced on TRUSTWORTHY rows
    assert calls[0]["min_rows"] == 251
    # boundary said "no trustworthy series" -> the forward block stays honestly empty
    assert d["forward"]["n"] == 0 and d["forward"]["corr"] is None


def test_valuation_forward_block_uses_the_cleaned_series(monkeypatch):
    _stub_nsepython(monkeypatch)
    idx = pd.date_range("2010-01-01", periods=2500, freq="D")
    frame = pd.DataFrame({"Close": [5000.0 + i for i in range(len(idx))]}, index=idx)
    _record_fetch(monkeypatch, result=frame)

    d = mc.build_valuation(write=False)

    assert d is not None
    assert d["forward"]["n"] >= 12             # real alignment happened, no fabrication
    assert d["forward"]["horizon_years"] == 3.0


def test_seasonality_fetches_monthly_nifty_through_boundary(monkeypatch):
    calls = _record_fetch(monkeypatch, result=_monthly_frame(120))

    d = mc.build_seasonality(write=False)

    assert len(calls) == 1
    _assert_index_ticker(calls[0], "^NSEI")
    assert calls[0]["period"] == "max"
    assert calls[0]["interval"] == "1mo"       # monthly interval must survive the migration
    assert calls[0]["min_rows"] == 24
    assert d is not None and len(d["rows"]) == 12


def test_seasonality_returns_none_when_boundary_has_nothing(monkeypatch):
    _record_fetch(monkeypatch, result=None)
    assert mc.build_seasonality(write=False) is None


def test_monthly_series_uses_index_ticker_and_60_bar_floor(monkeypatch):
    calls = _record_fetch(monkeypatch, result=_monthly_frame(72))

    dates, closes = mc._monthly_series("^GSPC")

    assert len(calls) == 1
    _assert_index_ticker(calls[0], "^GSPC")
    assert calls[0]["period"] == "max"
    assert calls[0]["interval"] == "1mo"
    assert calls[0]["min_rows"] == 60
    assert len(dates) == len(closes) == 72
    assert all(isinstance(x, date) for x in dates)


def test_monthly_series_raises_instead_of_returning_a_short_series(monkeypatch):
    _record_fetch(monkeypatch, result=None)
    with pytest.raises(ValueError):
        mc._monthly_series("^NSEI")


def test_scorecard_degrades_honestly_when_index_history_is_unavailable(monkeypatch):
    _record_fetch(monkeypatch, result=None)     # every index fetch fails the floor

    d = mc.build_scorecard(write=False)

    assert d is not None                        # the Benner audit is pure math, still valid
    assert d["momentum"] == {"india": None, "global": None}
    assert d["presidential"] is None
    assert d["benner"] and "generated" in d


def test_no_raw_bar_fetch_remains_in_the_engine():
    """M3 acceptance, guarded structurally (AST, so comments/docstrings cannot trip it)."""
    path = os.path.join(os.path.dirname(mc.__file__), "market_context.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    raw = [n.lineno for n in ast.walk(tree)
           if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
           and n.func.attr == "history"]
    assert raw == [], f"raw bar fetch still present at line(s) {raw}"
