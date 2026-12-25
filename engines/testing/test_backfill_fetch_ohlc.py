"""
Tests for `backfill_outcome_verifier.fetch_ohlc`. Offline: yfinance is monkeypatched, and no committed artifact is read or written.

Two real defects are pinned here:
  * a ONE-symbol batch still returns a column MultiIndex on yfinance >= 0.2.66, which the
    old hand-rolled `raw.dropna(subset=[...])` path raised KeyError on — the sole symbol
    was then silently recorded UNVERIFIABLE_NO_DATA;
  * a corrupt 0.0 Low used to survive `dropna` and reach `float(row["Low"]) <= stop`,
    fabricating a permanent STOP_HIT in live_predictions.json / mass_paper_trades.json.

And the flag that must never drift: `auto_adjust=False`. This engine walks TRADED rupee
levels; an adjusted series would silently re-price every historical outcome.
"""
import sys
import types

import pandas as pd

import engines.validation.backfill_outcome_verifier as bov


def _ohlcv(closes, *, lows=None, start="2026-06-01"):
    idx = pd.date_range(start, periods=len(closes))
    return pd.DataFrame({"Open": closes, "High": closes,
                         "Low": lows if lows is not None else closes,
                         "Close": closes, "Adj Close": closes,
                         "Volume": [1000] * len(closes)}, index=idx)


def _multi(frames_by_ticker):
    return pd.concat(frames_by_ticker.values(), axis=1, sort=True,
                     keys=list(frames_by_ticker), names=["Ticker", "Price"])


def _patch_yf(monkeypatch, result, seen=None):
    fake = types.ModuleType("yfinance")

    def _download(tickers, **kwargs):
        if seen is not None:
            seen["tickers"], seen["kwargs"] = tickers, kwargs
        return result
    fake.download = _download
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def test_single_symbol_multiindex_shape_is_handled(monkeypatch):
    """yfinance >= 0.2.66 returns a MultiIndex even for one ticker — the old bug."""
    _patch_yf(monkeypatch, _multi({"COALINDIA.NS": _ohlcv([400.0, 405.0])}))
    out = bov.fetch_ohlc(["COALINDIA"], "2026-05-28", "2026-06-10")
    assert list(out) == ["COALINDIA"]
    assert list(out["COALINDIA"]["Close"]) == [400.0, 405.0]


def test_multi_symbol_split_and_normalised_index(monkeypatch):
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "BBB.NS": _ohlcv([200.0, 202.0])}))
    out = bov.fetch_ohlc(["AAA", "BBB"], "2026-05-28", "2026-06-10")
    assert set(out) == {"AAA", "BBB"}
    idx = out["AAA"].index
    assert idx.tz is None
    assert (idx == idx.normalize()).all()          # whole-day stamps, the date math needs it


def test_symbol_with_no_data_is_absent_so_it_stays_unverifiable(monkeypatch):
    """Absence is the honest signal: the caller records UNVERIFIABLE_NO_DATA rather than
    closing the trade against a fabricated bar."""
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "DELISTED.NS": _ohlcv([float("nan")] * 2)}))
    out = bov.fetch_ohlc(["AAA", "DELISTED"], "2026-05-28", "2026-06-10")
    assert set(out) == {"AAA"}


def test_corrupt_zero_low_is_dropped_before_the_stop_test(monkeypatch):
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0, 102.0],
                                                    lows=[99.0, 0.0, 101.0])}))
    out = bov.fetch_ohlc(["AAA"], "2026-05-28", "2026-06-10")
    df = out["AAA"]
    assert (df["Low"] > 0).all()
    res = bov.verify_outcome(df, "2026-05-31", "2026-06-03", target=105.0, stop=95.0)
    assert res["outcome"] == "EXPIRED_FLAT"        # would have been a fabricated STOP_HIT


def test_auto_adjust_stays_false_and_the_window_is_passed_through(monkeypatch):
    seen = {}
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0])}), seen=seen)
    bov.fetch_ohlc(["AAA"], "2026-05-28", "2026-06-10")
    assert seen["kwargs"]["auto_adjust"] is False, "traded prices, never dividend-adjusted"
    assert seen["kwargs"]["start"] == "2026-05-28"
    assert seen["kwargs"]["end"] == "2026-06-10"
    assert seen["kwargs"]["interval"] == "1d"
    assert seen["tickers"] == ["AAA.NS"]


def test_vendor_outage_yields_no_frames_and_does_not_raise(monkeypatch):
    fake = types.ModuleType("yfinance")

    def _boom(tickers, **kw):
        raise RuntimeError("IP blocked")
    fake.download = _boom
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    assert bov.fetch_ohlc(["AAA", "BBB"], "2026-05-28", "2026-06-10") == {}
