"""
A2 — the market-data READ boundary. Offline and deterministic: clean_ohlcv is pure, and
the fetch path is exercised with a monkeypatched yfinance (no network anywhere).

The headline case is the incident class: one NaN close must never reach an aggregate.
"""
import logging
import threading
import time

import numpy as np
import pandas as pd
import pytest

from shared import market_data as md


def _frame(closes, highs=None, vols=None, start="2024-01-01"):
    n = len(closes)
    idx = pd.date_range(start, periods=n)
    return pd.DataFrame({"Close": closes,
                         "High": highs if highs is not None else closes,
                         "Low": closes,
                         "Volume": vols if vols is not None else [1000] * n}, index=idx)


# ----------------------------------------------------------------- clean_ohlcv (pure)
def test_drops_nan_rows_in_required_columns():
    df = _frame([100.0, float("nan"), 102.0, 103.0])
    out = md.clean_ohlcv(df, required=("Close",))
    assert len(out) == 3
    assert not out["Close"].isna().any()
    assert np.isfinite(out["Close"].values).all()


def test_drops_infinite_rows():
    df = _frame([100.0, float("inf"), 102.0])
    out = md.clean_ohlcv(df, required=("Close",))
    assert len(out) == 2
    assert np.isfinite(out["Close"].values).all()


def test_drops_non_positive_prices():
    df = _frame([100.0, 0.0, -5.0, 103.0])
    out = md.clean_ohlcv(df, required=("Close",))
    assert len(out) == 2
    assert (out["Close"] > 0).all()


def test_row_is_dropped_when_any_required_column_is_bad():
    df = _frame([100.0, 101.0, 102.0], highs=[100.0, float("nan"), 102.0])
    assert len(md.clean_ohlcv(df, required=("Close", "High"))) == 2
    # ...but High is irrelevant if it is not required
    assert len(md.clean_ohlcv(df, required=("Close",))) == 3


def test_min_rows_returns_none_when_too_short():
    df = _frame([100.0] * 5)
    assert md.clean_ohlcv(df, min_rows=10) is None
    assert md.clean_ohlcv(df, min_rows=5) is not None


def test_missing_required_column_returns_none():
    df = pd.DataFrame({"Open": [1.0, 2.0]}, index=pd.date_range("2024-01-01", periods=2))
    assert md.clean_ohlcv(df, required=("Close",)) is None


def test_empty_or_none_input_returns_none():
    assert md.clean_ohlcv(None) is None
    assert md.clean_ohlcv(pd.DataFrame()) is None


def test_all_rows_bad_returns_none():
    assert md.clean_ohlcv(_frame([float("nan"), float("nan")])) is None


def test_tz_aware_index_is_stripped():
    df = _frame([100.0, 101.0])
    df.index = df.index.tz_localize("UTC")
    out = md.clean_ohlcv(df)
    assert out.index.tz is None


def test_input_frame_is_not_mutated():
    df = _frame([100.0, float("nan"), 102.0])
    before = len(df)
    md.clean_ohlcv(df)
    assert len(df) == before          # caller's frame untouched (we copy)


def test_no_fabricated_prices():
    """We drop bad rows; we never fill/interpolate (that would invent a price)."""
    df = _frame([100.0, float("nan"), 300.0])
    out = md.clean_ohlcv(df)
    assert list(out["Close"]) == [100.0, 300.0]


# ----------------------------------------------------------------- staleness
def test_last_bar_age_and_is_stale():
    df = _frame([100.0] * 3, start="2026-07-01")   # last bar 2026-07-03
    assert md.last_bar_age_days(df, today="2026-07-10") == 7
    assert md.is_stale(df, max_age_days=5, today="2026-07-10")
    assert not md.is_stale(df, max_age_days=10, today="2026-07-10")


def test_unknown_age_counts_as_stale():
    assert md.is_stale(None, max_age_days=1) is True
    assert md.last_bar_age_days(None) is None


# ----------------------------------------------------------------- fetch (mocked)
class _FakeTicker:
    def __init__(self, df, raise_exc=None, log=None, ticker=None, delay=0.0):
        self._df, self._raise = df, raise_exc
        self._log, self._ticker, self._delay = log, ticker, delay

    def history(self, **kwargs):
        if self._delay:
            time.sleep(self._delay)      # stand-in for network latency
        if self._log is not None:
            self._log.append({"ticker": self._ticker,
                              "kwargs": dict(kwargs),
                              "thread": threading.get_ident()})
        if self._raise:
            raise self._raise
        return self._df


def _patch_yf(monkeypatch, df=None, raise_exc=None):
    import sys
    import types
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: _FakeTicker(df, raise_exc)
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def _install_fake_yf(monkeypatch, frames, raise_for=(), calls=None, delay=0.0):
    """Fake yfinance whose Ticker(t).history(**kw) serves `frames[t]` and records the call.

    `calls` is the ledger the tests assert on: one entry per NETWORK fetch, so a cache hit
    is visible as an entry that never appears.
    """
    import sys
    import types
    ledger = [] if calls is None else calls

    def _mk(t):
        exc = RuntimeError("vendor down") if t in raise_for else None
        return _FakeTicker(frames.get(t), raise_exc=exc, log=ledger, ticker=t, delay=delay)

    fake = types.ModuleType("yfinance")
    fake.Ticker = _mk
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    return ledger


def test_fetch_history_cleans_the_frame(monkeypatch):
    _patch_yf(monkeypatch, _frame([100.0, float("nan"), 102.0]))
    out = md.fetch_history("COALINDIA", period="1y")
    assert len(out) == 2 and np.isfinite(out["Close"].values).all()


def test_fetch_history_returns_none_and_never_raises_on_vendor_error(monkeypatch):
    _patch_yf(monkeypatch, raise_exc=RuntimeError("IP blocked"))
    assert md.fetch_history("COALINDIA") is None


def test_fetch_history_respects_min_rows(monkeypatch):
    _patch_yf(monkeypatch, _frame([100.0] * 3))
    assert md.fetch_history("X", min_rows=10) is None
    assert md.fetch_history("X", min_rows=3) is not None


def test_fetch_history_ticker_override_for_indices(monkeypatch):
    seen = {}
    import sys
    import types
    fake = types.ModuleType("yfinance")

    def _mk(t):
        seen["ticker"] = t
        return _FakeTicker(_frame([100.0, 101.0]))
    fake.Ticker = _mk
    monkeypatch.setitem(sys.modules, "yfinance", fake)

    md.fetch_history("ignored", ticker="^NSEI")
    assert seen["ticker"] == "^NSEI"          # index tickers take no .NS suffix
    md.fetch_history("COALINDIA")
    assert seen["ticker"] == "COALINDIA.NS"


def test_fetch_many_skips_untrustworthy_symbols(monkeypatch):
    import sys
    import types
    frames = {"GOOD.NS": _frame([100.0] * 5),
              "SHORT.NS": _frame([100.0]),
              "BAD.NS": _frame([float("nan")] * 5)}
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: _FakeTicker(frames.get(t))
    monkeypatch.setitem(sys.modules, "yfinance", fake)

    got = md.fetch_many(["GOOD", "SHORT", "BAD"], min_rows=5)
    assert set(got) == {"GOOD"}               # caller can compare len() to detect a block


# ------------------------------------------------- E1: bounded-parallel fetch_many
def _universe_frames(n=12):
    """A mixed universe: good, too-short, all-NaN and a vendor error — so the
    serial/concurrent equality check covers every code path, not just the happy one."""
    frames, raise_for = {}, set()
    for i in range(n):
        t = f"S{i}.NS"
        if i % 5 == 0:
            frames[t] = _frame([100.0 + i], start="2024-01-01")        # too short
        elif i % 5 == 1:
            frames[t] = _frame([float("nan")] * 6)                     # untrustworthy
        elif i % 5 == 2:
            raise_for.add(t)                                           # vendor error
        else:
            frames[t] = _frame([100.0 + i + j for j in range(6)])      # good
    return frames, raise_for


def test_fetch_many_concurrent_result_is_identical_to_serial(monkeypatch):
    """The whole point of E1: concurrency changes WHEN we fetch, never WHAT we return."""
    frames, raise_for = _universe_frames()
    syms = [f"S{i}" for i in range(12)]

    _install_fake_yf(monkeypatch, frames, raise_for=raise_for)
    serial = md.fetch_many(syms, min_rows=5, workers=1)

    _install_fake_yf(monkeypatch, frames, raise_for=raise_for)
    concurrent = md.fetch_many(syms, min_rows=5, workers=8)

    assert set(serial) == set(concurrent)
    assert list(serial) == list(concurrent)          # same insertion order too
    assert serial                                     # the fixture must not be all-empty
    for s in serial:
        pd.testing.assert_frame_equal(serial[s], concurrent[s])


def test_fetch_many_workers_1_is_strictly_serial(monkeypatch):
    calls = _install_fake_yf(monkeypatch, {f"S{i}.NS": _frame([100.0] * 4) for i in range(6)})
    md.fetch_many([f"S{i}" for i in range(6)], workers=1)
    assert len(calls) == 6
    assert {c["thread"] for c in calls} == {threading.get_ident()}   # no worker threads


def test_fetch_many_concurrent_actually_uses_multiple_threads(monkeypatch):
    """A slow fake fetch forces the pool to grow — proving the work really overlaps."""
    calls = _install_fake_yf(monkeypatch,
                             {f"S{i}.NS": _frame([100.0] * 4) for i in range(12)},
                             delay=0.02)
    t0 = time.perf_counter()
    md.fetch_many([f"S{i}" for i in range(12)], workers=4)
    elapsed = time.perf_counter() - t0
    assert len(calls) == 12
    assert len({c["thread"] for c in calls}) > 1
    assert elapsed < 12 * 0.02          # serial would need >=0.24s; 4 workers ~0.06s


class _UnvalidatableFrame:
    """A vendor payload that survives the emptiness check and then blows up validation.

    Stands in for the malformed-dtype/shape frames yfinance occasionally returns. The point
    is not this exact object — it is that `clean_ohlcv` raising must be indistinguishable
    from an outage, on BOTH fetch_many paths.
    """
    empty = False

    def copy(self):
        raise ValueError("malformed vendor payload")


def test_fetch_history_never_raises_even_when_validation_explodes(monkeypatch):
    """`fetch_history` NEVER raises is an absolute contract, not "unless pandas chokes".

    Validation sits inside the try for this reason: if it did not, a raising symbol would
    propagate on the serial path but be swallowed to a warning on the concurrent path, and
    the serial==concurrent guarantee would be conditional rather than absolute.
    """
    _install_fake_yf(monkeypatch, {"BOOM.NS": _UnvalidatableFrame()})
    assert md.fetch_history("BOOM") is None


def test_fetch_many_serial_and_concurrent_agree_on_a_raising_symbol(monkeypatch):
    """The path the concurrent collector's `except` is defending: both must drop it."""
    frames = {"BOOM.NS": _UnvalidatableFrame(), "GOOD.NS": _frame([100.0] * 5)}
    syms = ["BOOM", "GOOD"]

    _install_fake_yf(monkeypatch, frames)
    serial = md.fetch_many(syms, workers=1)
    _install_fake_yf(monkeypatch, frames)
    concurrent = md.fetch_many(syms, workers=4)

    assert list(serial) == list(concurrent) == ["GOOD"]
    pd.testing.assert_frame_equal(serial["GOOD"], concurrent["GOOD"])


def test_fetch_many_forwards_extra_kwargs(monkeypatch):
    """deep_value_alert-style call: actions=True + auto_adjust must reach yfinance."""
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4)})
    md.fetch_many(["A"], period="5y", actions=True, auto_adjust=False, workers=1)
    kw = calls[0]["kwargs"]
    assert kw["actions"] is True and kw["auto_adjust"] is False and kw["period"] == "5y"


def test_fetch_many_empty_input_short_circuits(monkeypatch):
    calls = _install_fake_yf(monkeypatch, {})
    assert md.fetch_many([]) == {}
    assert calls == []


@pytest.mark.parametrize("env,expected", [("1", 1), ("6", 6), ("0", 1), ("-3", 1),
                                          ("junk", md.DEFAULT_FETCH_WORKERS),
                                          ("", md.DEFAULT_FETCH_WORKERS)])
def test_resolve_workers_env_tunable(monkeypatch, env, expected):
    monkeypatch.setenv(md.WORKERS_ENV, env)
    assert md.resolve_workers() == expected


def test_resolve_workers_explicit_arg_wins_and_is_capped(monkeypatch):
    monkeypatch.setenv(md.WORKERS_ENV, "16")
    assert md.resolve_workers(2) == 2                  # explicit beats env
    assert md.resolve_workers(None, n_items=3) == 3    # never more workers than symbols
    monkeypatch.delenv(md.WORKERS_ENV, raising=False)
    assert md.resolve_workers() == md.DEFAULT_FETCH_WORKERS
    assert md.DEFAULT_FETCH_WORKERS <= 6               # stay polite to the vendor


# ------------------------------------------------- E1: run-scoped bar cache
@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """Redirect the bar cache into tmp and start with caching OFF (no run token).

    Redirecting CACHE_ROOT is what UNLOCKS caching under pytest — see
    `test_the_test_suite_can_never_write_into_the_production_cache`.
    """
    root = tmp_path / "bars"
    monkeypatch.setattr(md, "CACHE_ROOT", root)
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("GITHUB_RUN_ATTEMPT", raising=False)
    return root


def test_the_test_suite_can_never_write_into_the_production_cache(monkeypatch):
    """CI sets GITHUB_RUN_ID for the pytest job too — the cache must still stay OFF here.

    Two separate harms if it did not:
      1. cross-test leak — a frame fabricated by one test served to the next, which broke
         the pre-existing vendor-error and ticker-override contract tests above;
      2. a synthetic bar written under `outputs/cache/bars/<token>/` at EXACTLY the key a
         real engine uses (COALINDIA.NS + period=1y/interval=1d), i.e. a fabricated price
         parked in a production cache path (Rule #1/#30, and Acceptance #4's "cached bars
         must not become a shadow data source").

    Note this test deliberately does NOT use the `cache_dir` fixture: it asserts the
    behaviour of the *un-redirected*, production CACHE_ROOT.
    """
    monkeypatch.setenv("GITHUB_RUN_ID", "ci-run-id")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    assert md.CACHE_ROOT == md._PRODUCTION_CACHE_ROOT     # nothing redirected it
    assert md._run_token() is None                        # ...so caching is off

    before = set(md._PRODUCTION_CACHE_ROOT.rglob("*")) if md._PRODUCTION_CACHE_ROOT.exists() else set()
    calls = _install_fake_yf(monkeypatch, {"COALINDIA.NS": _frame([100.0] * 4)})
    md.fetch_history("COALINDIA", period="1y")
    md.fetch_history("COALINDIA", period="1y")
    after = set(md._PRODUCTION_CACHE_ROOT.rglob("*")) if md._PRODUCTION_CACHE_ROOT.exists() else set()

    assert len(calls) == 2        # no cache => no cross-test leak, every fetch is real
    assert after == before        # and not one byte written to the production cache path


def test_cache_is_still_live_for_a_real_engine_process(monkeypatch):
    """The guard above must not disable the feature itself. A real cron process has a run
    id and no PYTEST_CURRENT_TEST, so it gets a token and caches against the production
    root — which is the entire point of E1."""
    monkeypatch.setenv("GITHUB_RUN_ID", "ci-run-id")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert md.CACHE_ROOT == md._PRODUCTION_CACHE_ROOT
    assert md._run_token() == "ci-run-id-2"


def _pkls(root):
    return sorted(p.name for p in root.rglob("*.pkl"))


def test_cache_is_off_without_a_run_id(cache_dir, monkeypatch):
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4)})
    md.fetch_history("A")
    md.fetch_history("A")
    assert len(calls) == 2                 # every local run goes to the network
    assert not cache_dir.exists()          # and leaves no state behind


def test_cache_serves_second_fetch_within_the_same_run(cache_dir, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "123456")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0, 101.0, 102.0])})

    first = md.fetch_history("A", period="5y")
    second = md.fetch_history("A", period="5y")

    assert len(calls) == 1                            # second one never hit the vendor
    pd.testing.assert_frame_equal(first, second)      # ...and is byte-identical
    assert len(_pkls(cache_dir)) == 1


def test_cache_hit_reapplies_the_callers_own_contract(cache_dir, monkeypatch):
    """A hit re-runs clean_ohlcv, so min_rows/required still bind — the cache stores the
    RAW vendor frame, never a frame validated for someone else's contract."""
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0, float("nan"), 102.0])})

    assert len(md.fetch_history("A")) == 2            # NaN row dropped, raw cached
    assert md.fetch_history("A", min_rows=10) is None  # stricter caller still gets None
    assert md.fetch_history("A", required=("Close", "Nope")) is None
    assert len(calls) == 1


def test_none_results_are_never_cached(cache_dir, monkeypatch):
    """An outage must not be frozen into the cache where it would mask a coverage alarm."""
    monkeypatch.setenv("GITHUB_RUN_ID", "88")
    frames = {"DEAD.NS": _frame([float("nan")] * 4), "SHORT.NS": _frame([100.0])}
    calls = _install_fake_yf(monkeypatch, frames, raise_for={"BOOM.NS"})

    for _ in range(2):
        assert md.fetch_history("BOOM") is None       # vendor error
        assert md.fetch_history("DEAD") is None       # all rows untrustworthy
        assert md.fetch_history("SHORT", min_rows=5) is None   # too short

    assert len(calls) == 6                            # every attempt re-hit the vendor
    assert not cache_dir.exists() or _pkls(cache_dir) == []


@pytest.mark.parametrize("a,b", [
    ({"period": "1y"}, {"period": "5y"}),
    ({"interval": "1d"}, {"interval": "1wk"}),
    ({"auto_adjust": True}, {"auto_adjust": False}),
    ({}, {"auto_adjust": False}),                     # default != explicit
    ({}, {"actions": True}),                          # any extra vendor flag
    ({"start": "2024-01-01"}, {"start": "2024-06-01"}),
    ({"start": "2024-01-01", "end": "2024-02-01"}, {"start": "2024-01-01", "end": "2024-03-01"}),
])
def test_cache_key_covers_every_parameter_that_changes_the_data(cache_dir, monkeypatch, a, b):
    monkeypatch.setenv("GITHUB_RUN_ID", "99")
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4)})
    md.fetch_history("A", **a)
    md.fetch_history("A", **b)
    assert len(calls) == 2                            # different params -> different bars
    assert len(_pkls(cache_dir)) == 2


def test_cache_key_covers_the_ticker(cache_dir, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "99")
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4),
                                           "^NSEI": _frame([200.0] * 4)})
    md.fetch_history("A")
    md.fetch_history("ignored", ticker="^NSEI")
    md.fetch_history("A")
    assert len(calls) == 2


def test_separate_runs_never_share_bars(cache_dir, monkeypatch):
    """Pre-close and post-close cron jobs are different runs -> different bars."""
    frames = {"A.NS": _frame([100.0] * 4)}
    calls = _install_fake_yf(monkeypatch, frames)

    monkeypatch.setenv("GITHUB_RUN_ID", "1000")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    md.fetch_history("A")
    md.fetch_history("A")
    assert len(calls) == 1

    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")     # a re-run of the same workflow
    md.fetch_history("A")
    assert len(calls) == 2

    monkeypatch.setenv("GITHUB_RUN_ID", "1001")       # a different job entirely
    md.fetch_history("A")
    assert len(calls) == 3
    assert len(list(cache_dir.iterdir())) == 3        # one directory per run token


def test_cache_hit_is_logged_distinctly_from_a_network_fetch(cache_dir, monkeypatch, caplog):
    monkeypatch.setenv("GITHUB_RUN_ID", "555")
    _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4)})
    with caplog.at_level(logging.DEBUG, logger="shared.market_data"):
        md.fetch_history("A")
        md.fetch_history("A")
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("network fetch" in m for m in msgs) == 1
    assert sum("bar-cache HIT" in m for m in msgs) == 1


def test_corrupt_cache_entry_falls_back_to_the_network(cache_dir, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "666")
    calls = _install_fake_yf(monkeypatch, {"A.NS": _frame([100.0] * 4)})
    md.fetch_history("A")
    for p in cache_dir.rglob("*.pkl"):
        p.write_bytes(b"not a pickle")
    assert md.fetch_history("A") is not None          # never raises, just refetches
    assert len(calls) == 2


def test_fetch_many_uses_the_cache_too(cache_dir, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    syms = [f"S{i}" for i in range(6)]
    calls = _install_fake_yf(monkeypatch, {f"S{i}.NS": _frame([100.0] * 4) for i in range(6)})
    a = md.fetch_many(syms, workers=4)
    b = md.fetch_many(syms, workers=4)                # the next cron process, same run
    assert len(calls) == 6                            # 6 network fetches total, not 12
    assert list(a) == list(b)
    for s in a:
        pd.testing.assert_frame_equal(a[s], b[s])


# ----------------------------------------------------------------- the incident, at the read boundary
def test_regression_single_nan_no_longer_poisons_an_aggregate():
    """The 11-Jul mechanism, reproduced and prevented.

    Raw: one NaN close makes numpy's mean NaN, which is exactly what corrupted
    dip_hold_oos.json. Through the boundary the row is dropped and the aggregate is finite.
    """
    raw = _frame([100.0, 101.0, float("nan"), 103.0])
    assert np.isnan(np.mean(raw["Close"].values))          # the bug

    clean = md.clean_ohlcv(raw, required=("Close",))
    assert np.isfinite(np.mean(clean["Close"].values))     # the fix


# ----------------------------------------------------------------- E1 timing harness
def bench_fetch_many(n_symbols=40, latency=0.15, workers=md.DEFAULT_FETCH_WORKERS):
    """Wall-clock a 40-symbol serial vs concurrent fetch. NOT a test — reproduce it with:

        cd <repo root>
        python -c "from engines.testing.test_market_data import bench_fetch_many as b; \\
                   [print(f'{k:<28}{v[0]:6.2f}s  ({v[1]}/40 symbols)') for k,v in b().items()]"

    Latency is SIMULATED (a fixed sleep per fetch), never live network: a real 40-symbol
    yfinance scan is non-deterministic, rate-limited, and is exactly the kind of live scan
    that must not run from a test file. So this measures the SCHEDULING win only — it is
    not a claim about vendor latency, and it writes no artifact file (Rule #65: a number
    with no artifact behind it is not evidence, so it stays a runnable harness).
    """
    import sys
    import types

    frames = {f"S{i}.NS": _frame([100.0] * 5) for i in range(n_symbols)}
    syms = [f"S{i}" for i in range(n_symbols)]
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: _FakeTicker(frames.get(t), ticker=t, delay=latency)

    prev = sys.modules.get("yfinance")
    sys.modules["yfinance"] = fake
    try:
        results = {}
        for label, w in (("serial (workers=1)", 1),
                         (f"concurrent (workers={workers})", workers)):
            t0 = time.perf_counter()
            got = md.fetch_many(syms, workers=w)
            results[label] = (round(time.perf_counter() - t0, 2), len(got))
        return results
    finally:
        if prev is None:
            sys.modules.pop("yfinance", None)
        else:
            sys.modules["yfinance"] = prev
