"""
A2-batch — the `yf.download` READ boundary. Fully offline and deterministic: the splitter
is pure, and the fetch path runs against a monkeypatched yfinance (no network anywhere).

Two vendor shapes must both work, because yfinance returns BOTH depending on version and
ticker count:

  * column MultiIndex — the default for ANY ticker count since 0.2.66
    (`multi_level_index=True`), in either level order (`group_by="ticker"|"column"`);
  * flat columns — older yfinance / `multi_level_index=False`, single ticker only.

The headline cases are the two live bugs this boundary retires:
  1. `backfill_outcome_verifier` assumed a 1-ticker download has FLAT columns. On 0.2.66 it
     is a MultiIndex, its `dropna(subset=[...])` raised KeyError, and the only symbol was
     silently recorded UNVERIFIABLE_NO_DATA.
  2. Neither site rejected 0/negative/inf prices — a corrupt 0.0 Low fabricates a STOP_HIT.
"""
import sys
import types

import numpy as np
import pandas as pd
import pytest

from shared import market_data_batch as mdb


# ----------------------------------------------------------------- synthetic vendor frames
def _ohlcv(closes, *, highs=None, lows=None, start="2026-06-01"):
    n = len(closes)
    idx = pd.date_range(start, periods=n)
    return pd.DataFrame({"Open": closes,
                         "High": highs if highs is not None else closes,
                         "Low": lows if lows is not None else closes,
                         "Close": closes,
                         "Volume": [1000] * n}, index=idx)


def _multi(frames_by_ticker, group_by="ticker", tz=None):
    """Mimic yfinance's own concat: keys=tickers, names=['Ticker','Price']."""
    raw = pd.concat(frames_by_ticker.values(), axis=1, sort=True,
                    keys=list(frames_by_ticker), names=["Ticker", "Price"])
    if group_by == "column":                       # yfinance swaps + sorts for group_by='column'
        raw.columns = raw.columns.swaplevel(0, 1)
        raw = raw.sort_index(level=0, axis=1)
    if tz is not None:
        raw.index = raw.index.tz_localize(tz)
    return raw


# ----------------------------------------------------------------- split (pure)
def test_split_multi_ticker_multiindex():
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0, 102.0]),
                  "BBB.NS": _ohlcv([200.0, 201.0, 202.0])})
    got = mdb.split_batch_frame(raw, ["AAA.NS", "BBB.NS"])
    assert set(got) == {"AAA.NS", "BBB.NS"}
    assert list(got["AAA.NS"]["Close"]) == [100.0, 101.0, 102.0]
    assert list(got["BBB.NS"]["Close"]) == [200.0, 201.0, 202.0]
    assert list(got["AAA.NS"].columns) == ["Open", "High", "Low", "Close", "Volume"]


def test_split_single_ticker_multiindex_is_the_0_2_66_default_shape():
    """The exact shape backfill_outcome_verifier mis-handled: 1 ticker, still MultiIndex."""
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0])})
    assert isinstance(raw.columns, pd.MultiIndex)
    got = mdb.split_batch_frame(raw, ["AAA.NS"], required=("High", "Low", "Close"))
    assert list(got["AAA.NS"]["Close"]) == [100.0, 101.0]


def test_split_single_ticker_flat_columns():
    """Older yfinance / multi_level_index=False: the whole frame belongs to the one ticker."""
    raw = _ohlcv([100.0, 101.0])
    got = mdb.split_batch_frame(raw, ["AAA.NS"])
    assert list(got["AAA.NS"]["Close"]) == [100.0, 101.0]


def test_split_handles_group_by_column_level_order():
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                  "BBB.NS": _ohlcv([200.0, 201.0])}, group_by="column")
    assert raw.columns.names == ["Price", "Ticker"]
    got = mdb.split_batch_frame(raw, ["AAA.NS", "BBB.NS"])
    assert list(got["BBB.NS"]["Close"]) == [200.0, 201.0]


def test_split_infers_ticker_level_without_index_names():
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                  "BBB.NS": _ohlcv([200.0, 201.0])})
    raw.columns = raw.columns.set_names([None, None])
    got = mdb.split_batch_frame(raw, ["AAA.NS", "BBB.NS"])
    assert set(got) == {"AAA.NS", "BBB.NS"}


# ----------------------------------------------------------------- absence, never fabrication
def test_all_nan_symbol_is_absent_not_zero_filled():
    """yfinance fills a FAILED ticker with an empty frame -> an all-NaN column block.

    That symbol must vanish from the result. Zero-filling it would fabricate a price of
    0.00, which downstream reads as a stop being hit.
    """
    nan = _ohlcv([float("nan")] * 3)
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0, 102.0]), "DEAD.NS": nan})
    got = mdb.split_batch_frame(raw, ["AAA.NS", "DEAD.NS"])
    assert set(got) == {"AAA.NS"}, "an all-NaN ticker must be absent"
    assert np.isfinite(got["AAA.NS"]["Close"].values).all()
    assert (got["AAA.NS"]["Close"] > 0).all()


def test_all_nan_single_ticker_flat_frame_is_absent():
    got = mdb.split_batch_frame(_ohlcv([float("nan")] * 3), ["DEAD.NS"])
    assert got == {}


def test_ticker_missing_from_payload_is_absent():
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0])})
    got = mdb.split_batch_frame(raw, ["AAA.NS", "NOTTHERE.NS"])
    assert set(got) == {"AAA.NS"}


def test_partial_nan_rows_are_dropped_not_filled():
    raw = _multi({"AAA.NS": _ohlcv([100.0, float("nan"), 102.0])})
    got = mdb.split_batch_frame(raw, ["AAA.NS"])
    assert list(got["AAA.NS"]["Close"]) == [100.0, 102.0]      # never interpolated


def test_non_positive_and_infinite_prices_are_dropped():
    """The fabricated-STOP_HIT class: a 0.0 Low must never survive the boundary."""
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0, 102.0],
                                   lows=[99.0, 0.0, 101.0],
                                   highs=[101.0, float("inf"), 103.0])})
    got = mdb.split_batch_frame(raw, ["AAA.NS"], required=("High", "Low", "Close"))
    assert list(got["AAA.NS"]["Close"]) == [100.0, 102.0]
    assert (got["AAA.NS"]["Low"] > 0).all()
    assert np.isfinite(got["AAA.NS"]["High"].values).all()


def test_min_rows_and_required_are_honoured_per_symbol():
    raw = _multi({"LONG.NS": _ohlcv([100.0] * 4),
                  "SHORT.NS": _ohlcv([100.0, float("nan"), float("nan"), float("nan")])})
    got = mdb.split_batch_frame(raw, ["LONG.NS", "SHORT.NS"], min_rows=3)
    assert set(got) == {"LONG.NS"}


def test_missing_required_column_makes_the_symbol_absent():
    only_close = pd.DataFrame({"Close": [100.0, 101.0]},
                              index=pd.date_range("2026-06-01", periods=2))
    raw = _multi({"AAA.NS": only_close})
    assert mdb.split_batch_frame(raw, ["AAA.NS"], required=("High", "Low", "Close")) == {}
    assert set(mdb.split_batch_frame(raw, ["AAA.NS"], required=("Close",))) == {"AAA.NS"}


def test_tz_aware_index_is_stripped_by_the_boundary():
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0])}, tz="UTC")
    got = mdb.split_batch_frame(raw, ["AAA.NS"])
    assert got["AAA.NS"].index.tz is None


def test_split_never_raises_on_junk():
    for junk in (None, pd.DataFrame(), "not a frame", 42, [1, 2, 3]):
        assert mdb.split_batch_frame(junk, ["AAA.NS"]) == {}
    assert mdb.split_batch_frame(_ohlcv([100.0]), []) == {}


def test_flat_columns_with_many_tickers_is_unattributable_not_guessed():
    """Prices that cannot be attributed to a symbol must not be attributed at all."""
    assert mdb.split_batch_frame(_ohlcv([100.0, 101.0]), ["AAA.NS", "BBB.NS"]) == {}


def test_input_frame_is_not_mutated():
    raw = _multi({"AAA.NS": _ohlcv([100.0, float("nan"), 102.0])})
    before = raw.copy()
    mdb.split_batch_frame(raw, ["AAA.NS"])
    pd.testing.assert_frame_equal(raw, before)


# ----------------------------------------------------------------- fetch (mocked vendor)
def _patch_download(monkeypatch, result=None, raise_exc=None, seen=None):
    fake = types.ModuleType("yfinance")

    def _download(tickers, **kwargs):
        if seen is not None:
            seen["tickers"], seen["kwargs"] = tickers, kwargs
        if raise_exc is not None:
            raise raise_exc
        return result
    fake.download = _download
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def test_fetch_batch_returns_bare_symbol_keys(monkeypatch):
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0]), "BBB.NS": _ohlcv([200.0, 201.0])})
    seen = {}
    _patch_download(monkeypatch, result=raw, seen=seen)
    got = mdb.fetch_batch(["AAA", "BBB"], period="2d", auto_adjust=True)
    assert set(got) == {"AAA", "BBB"}                     # bare symbols out...
    assert seen["tickers"] == ["AAA.NS", "BBB.NS"]        # ...suffixed tickers in


def test_fetch_batch_requires_auto_adjust_to_be_stated():
    """The two call sites genuinely disagree; a default would silently re-price one."""
    with pytest.raises(TypeError):
        mdb.fetch_batch(["AAA"])                          # noqa: no auto_adjust


def test_fetch_batch_forwards_auto_adjust_exactly(monkeypatch):
    for mode in (True, False):
        seen = {}
        _patch_download(monkeypatch, result=_multi({"AAA.NS": _ohlcv([100.0, 101.0])}), seen=seen)
        mdb.fetch_batch(["AAA"], auto_adjust=mode)
        assert seen["kwargs"]["auto_adjust"] is mode


def test_fetch_batch_forces_group_by_ticker(monkeypatch):
    seen = {}
    _patch_download(monkeypatch, result=_multi({"AAA.NS": _ohlcv([100.0])}), seen=seen)
    mdb.fetch_batch(["AAA"], auto_adjust=True, group_by="column")
    assert seen["kwargs"]["group_by"] == "ticker"
    assert seen["kwargs"]["progress"] is False


def test_fetch_batch_start_end_window_beats_period(monkeypatch):
    seen = {}
    _patch_download(monkeypatch, result=_multi({"AAA.NS": _ohlcv([100.0])}), seen=seen)
    mdb.fetch_batch(["AAA"], start="2026-05-28", end="2026-06-10", auto_adjust=False)
    assert seen["kwargs"]["start"] == "2026-05-28" and seen["kwargs"]["end"] == "2026-06-10"
    assert "period" not in seen["kwargs"]

    seen.clear()
    _patch_download(monkeypatch, result=_multi({"AAA.NS": _ohlcv([100.0])}), seen=seen)
    mdb.fetch_batch(["AAA"], period="5d", auto_adjust=False)
    assert seen["kwargs"]["period"] == "5d" and "start" not in seen["kwargs"]


def test_fetch_batch_never_raises_on_vendor_error(monkeypatch):
    _patch_download(monkeypatch, raise_exc=RuntimeError("IP blocked"))
    assert mdb.fetch_batch(["AAA", "BBB"], auto_adjust=True) == {}


def test_fetch_batch_handles_none_and_empty_payload(monkeypatch):
    _patch_download(monkeypatch, result=None)
    assert mdb.fetch_batch(["AAA"], auto_adjust=True) == {}
    _patch_download(monkeypatch, result=pd.DataFrame())
    assert mdb.fetch_batch(["AAA"], auto_adjust=True) == {}


def test_fetch_batch_no_symbols_does_not_call_the_vendor(monkeypatch):
    seen = {}
    _patch_download(monkeypatch, result=None, seen=seen)
    assert mdb.fetch_batch([], auto_adjust=True) == {}
    assert seen == {}


def test_fetch_batch_dedupes_and_keeps_order(monkeypatch):
    seen = {}
    raw = _multi({"AAA.NS": _ohlcv([100.0]), "BBB.NS": _ohlcv([200.0])})
    _patch_download(monkeypatch, result=raw, seen=seen)
    got = mdb.fetch_batch(["BBB", "AAA", "BBB"], auto_adjust=True)
    assert seen["tickers"] == ["BBB.NS", "AAA.NS"]
    assert list(got) == ["BBB", "AAA"]


def test_fetch_batch_suffix_override(monkeypatch):
    seen = {}
    _patch_download(monkeypatch, result=_multi({"^NSEI": _ohlcv([100.0])}), seen=seen)
    got = mdb.fetch_batch(["^NSEI"], auto_adjust=True, suffix=None)
    assert seen["tickers"] == ["^NSEI"] and set(got) == {"^NSEI"}


def test_fetch_batch_dead_symbol_is_absent_not_empty_frame(monkeypatch):
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                  "DEAD.NS": _ohlcv([float("nan")] * 2)})
    _patch_download(monkeypatch, result=raw)
    got = mdb.fetch_batch(["AAA", "DEAD"], auto_adjust=False)
    assert set(got) == {"AAA"}
    assert all(len(df) for df in got.values())            # never an empty frame


# ----------------------------------------------------------------- the incident, at the batch boundary
def test_regression_corrupt_low_cannot_fabricate_a_stop_hit():
    """A 0.0 Low in the vendor payload used to reach `float(row['Low']) <= stop` in
    backfill_outcome_verifier and write a permanent fabricated loss into
    live_predictions.json / mass_paper_trades.json. It is now dropped at the boundary."""
    raw = _multi({"AAA.NS": _ohlcv([100.0, 101.0, 102.0], lows=[99.0, 0.0, 101.0])})
    stop = 95.0
    assert (raw[("AAA.NS", "Low")] <= stop).any()                         # the bug
    clean = mdb.split_batch_frame(raw, ["AAA.NS"], required=("High", "Low", "Close"))
    assert not (clean["AAA.NS"]["Low"] <= stop).any()                     # the fix
