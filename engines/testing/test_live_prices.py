"""
A2-batch — shared/live_prices.py, the cached-CMP layer.

`extract_last_close` was documented as "pure + unit-tested" and had no test anywhere; the
batch migration is the moment to actually pin its contract, because it is now fed a frame
this module rebuilds (`close_frame`) rather than one yfinance hands over directly.

Everything here is offline: the network is reached only through
`shared.market_data_batch.fetch_batch`, which is exercised with a monkeypatched yfinance.
"""
import sys
import types

import pandas as pd

from shared import live_prices as lp


def _ohlcv(closes, start="2026-06-01"):
    idx = pd.date_range(start, periods=len(closes))
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes,
                         "Close": closes, "Volume": [1000] * len(closes)}, index=idx)


def _multi(frames_by_ticker):
    return pd.concat(frames_by_ticker.values(), axis=1, sort=True,
                     keys=list(frames_by_ticker), names=["Ticker", "Price"])


def _patch_yf(monkeypatch, result):
    fake = types.ModuleType("yfinance")
    fake.download = lambda tickers, **kw: result
    monkeypatch.setitem(sys.modules, "yfinance", fake)


# ----------------------------------------------------------------- extract_last_close (pure)
def test_extract_last_close_multi_symbol_frame():
    frame = pd.DataFrame({"AAA.NS": [100.0, 101.5], "BBB.NS": [200.0, 202.25]},
                         index=pd.date_range("2026-06-01", periods=2))
    assert lp.extract_last_close(frame, ["AAA", "BBB"]) == {"AAA": 101.5, "BBB": 202.25}


def test_extract_last_close_skips_nan_and_non_positive():
    frame = pd.DataFrame({"AAA.NS": [100.0, float("nan")],
                          "BBB.NS": [200.0, 0.0],
                          "CCC.NS": [300.0, -5.0],
                          "DDD.NS": [400.0, 404.0]},
                         index=pd.date_range("2026-06-01", periods=2))
    assert lp.extract_last_close(frame, ["AAA", "BBB", "CCC", "DDD"]) == {"DDD": 404.0}


def test_extract_last_close_skips_symbol_absent_from_the_frame():
    frame = pd.DataFrame({"AAA.NS": [100.0, 101.0]},
                         index=pd.date_range("2026-06-01", periods=2))
    assert lp.extract_last_close(frame, ["AAA", "MISSING"]) == {"AAA": 101.0}


def test_extract_last_close_single_symbol_series():
    s = pd.Series([100.0, 123.456], index=pd.date_range("2026-06-01", periods=2))
    assert lp.extract_last_close(s, ["AAA"]) == {"AAA": 123.46}      # rounded to paise
    assert lp.extract_last_close(s, ["AAA", "BBB"]) == {}            # ambiguous -> nothing


def test_extract_last_close_none_and_empty():
    assert lp.extract_last_close(None, ["AAA"]) == {}
    assert lp.extract_last_close(pd.DataFrame(), ["AAA"]) == {}


# ----------------------------------------------------------------- close_frame (pure)
def test_close_frame_rebuilds_the_wide_shape_on_the_union_index():
    frames = {"AAA": _ohlcv([100.0, 101.0]), "BBB": _ohlcv([200.0])}
    wide = lp.close_frame(frames)
    assert list(wide.columns) == ["AAA.NS", "BBB.NS"]
    assert len(wide) == 2
    # BBB did not print on the newest bar -> NaN there -> skipped, cache left alone
    assert pd.isna(wide["BBB.NS"].iloc[-1])
    assert lp.extract_last_close(wide, ["AAA", "BBB"]) == {"AAA": 101.0}


def test_close_frame_empty_input():
    assert lp.close_frame({}) is None
    assert lp.close_frame(None) is None


# ----------------------------------------------------------------- refresh (mocked vendor)
def test_refresh_prices_writes_cache_and_returns_fetched(monkeypatch, tmp_path):
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "BBB.NS": _ohlcv([200.0, 202.0])}))
    path = str(tmp_path / "live_prices.json")
    got = lp.refresh_prices(["AAA", "BBB"], path=path)
    assert got == {"AAA": 101.0, "BBB": 202.0}
    prices, as_of = lp.get_cached_prices(path=path)
    assert prices == {"AAA": 101.0, "BBB": 202.0} and as_of


def test_refresh_prices_keeps_the_previous_price_for_a_failed_symbol(monkeypatch, tmp_path):
    path = str(tmp_path / "live_prices.json")
    lp.save_cache({"AAA": 90.0, "DEAD": 55.0}, path=path)
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "DEAD.NS": _ohlcv([float("nan"), float("nan")])}))
    got = lp.refresh_prices(["AAA", "DEAD"], path=path)
    assert got == {"AAA": 101.0}                       # DEAD is absent, not zero
    prices, _ = lp.get_cached_prices(path=path)
    assert prices == {"AAA": 101.0, "DEAD": 55.0}      # its old price is untouched


def test_refresh_prices_survives_a_vendor_outage(monkeypatch, tmp_path):
    path = str(tmp_path / "live_prices.json")
    lp.save_cache({"AAA": 90.0}, path=path)
    fake = types.ModuleType("yfinance")

    def _boom(tickers, **kw):
        raise RuntimeError("IP blocked")
    fake.download = _boom
    monkeypatch.setitem(sys.modules, "yfinance", fake)

    assert lp.refresh_prices(["AAA"], path=path) == {}
    prices, _ = lp.get_cached_prices(path=path)
    assert prices == {"AAA": 90.0}


def test_refresh_prices_with_no_symbols_does_not_touch_the_vendor(tmp_path):
    path = str(tmp_path / "live_prices.json")
    assert lp.refresh_prices([], path=path) == {}


def test_regression_infinite_price_can_no_longer_reach_the_write_gate(monkeypatch, tmp_path):
    """`_is_pos` accepted inf (inf > 0 and inf == inf), so an inf close reached write_json,
    which fail-closes on non-finite values — a 500 on the synchronous refresh action.
    The boundary now drops the corrupt bar before it is ever considered."""
    assert lp._is_pos(float("inf")) is True                    # the latent hole
    path = str(tmp_path / "live_prices.json")
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "BAD.NS": _ohlcv([200.0, float("inf")])}))
    got = lp.refresh_prices(["AAA", "BAD"], path=path)         # must not raise
    assert got == {"AAA": 101.0}
    prices, _ = lp.get_cached_prices(path=path)
    assert prices == {"AAA": 101.0}


# ------------------------------------------------------- honest staleness (no stale-as-live)
def test_empty_fetch_does_not_bump_the_global_timestamp(monkeypatch, tmp_path):
    """A vendor outage (fetched == {}) must NOT restamp updated_at to now — otherwise
    days-old prices are served under an 'as of now' label (the brief buy-target-HIT bug)."""
    path = str(tmp_path / "live_prices.json")
    lp.save_cache({"AAA": 90.0}, path=path, as_of={"AAA": "2026-07-14T15:00:00"})
    before = lp.load_cache(path)["updated_at"]
    fake = types.ModuleType("yfinance")
    fake.download = lambda tickers, **kw: (_ for _ in ()).throw(RuntimeError("IP blocked"))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    assert lp.refresh_prices(["AAA"], path=path) == {}
    after = lp.load_cache(path)["updated_at"]
    assert after == before == "2026-07-14T15:00:00", "stale cache must keep its old timestamp"


def test_partial_fetch_keeps_per_symbol_ages_honest(monkeypatch, tmp_path):
    path = str(tmp_path / "live_prices.json")
    lp.save_cache({"AAA": 90.0, "OLD": 55.0}, path=path,
                  as_of={"AAA": "2026-07-14T15:00:00", "OLD": "2026-07-14T15:00:00"})
    _patch_yf(monkeypatch, _multi({"AAA.NS": _ohlcv([100.0, 101.0]),
                                   "OLD.NS": _ohlcv([float("nan"), float("nan")])}))
    lp.refresh_prices(["AAA", "OLD"], path=path)
    ages = lp.price_as_of(path)
    assert ages["AAA"] > "2026-07-14", "refreshed symbol gets a new as_of"
    assert ages["OLD"] == "2026-07-14T15:00:00", "un-refreshed symbol keeps its old as_of"


def test_legacy_cache_without_as_of_migrates_its_global_timestamp(tmp_path):
    path = str(tmp_path / "live_prices.json")
    # simulate an old-schema cache (no as_of field)
    lp.write_json(path, {"updated_at": "2026-07-10T12:00:00", "prices": {"AAA": 90.0}})
    ages = lp.price_as_of(path)  # reading is fine
    lp.save_cache({"AAA": 90.0}, path=path, as_of={"AAA": "2026-07-10T12:00:00"})
    assert lp.price_as_of(path)["AAA"] == "2026-07-10T12:00:00"
