"""
MARKET DATA BOUNDARY — the single validated entry point for fetched price history (A2).

WHY (correctness)
--------------------------
A1 stops corrupt numbers at the WRITE boundary. This module stops them at the READ
boundary — the other half of the same defence. The 11-Jul-2026 incident began when one
NaN close from yfinance entered `dip_hold_oos`'s backtest and `np.mean()` turned the whole
result into `nan`. That was fixed locally, but the same raw pattern

    h = yf.Ticker(f"{s}.NS").history(period="5y")
    if h.index.tz is not None:
        h.index = h.index.tz_localize(None)
    if len(h) >= 400:
        ...aggregate...

was hand-rolled in ~50 engines, each with its own (or no) NaN handling. One vendor glitch
in any of them silently poisons an aggregate. This module makes the safe path the easy path:

    h = fetch_history(sym, period="5y", required=("Close", "High"), min_rows=400)
    if h is None:
        continue          # not enough trustworthy data — skip, never aggregate junk

CONTRACT
--------
* `clean_ohlcv` is PURE (takes a DataFrame) so it is fully unit-testable offline.
* `fetch_history` NEVER raises — it returns None when data is missing, too short, or
  untrustworthy. Callers already treat "no data" as skip, so migration is behaviour-
  preserving for the happy path and strictly safer for the corrupt path.
* Rows are dropped (not filled/interpolated): fabricating a price would be a worse lie
  than having fewer bars. We never invent data (Rule #1/#30).

THROUGHPUT (E1, 19-Jul-2026)
---------------------------
The cron makes ~71 separate python invocations, several of which serially fetch
overlapping universes of 100-200 symbols. That is the dominant wall-clock cost and the
main driver of yfinance rate-limit blocks — which is itself what makes the universe-outage
failure mode fire. Both fixes live HERE so every caller benefits without touching engines:

* `fetch_many` fetches with BOUNDED concurrency (small default, env-tunable,
  `workers=1` => strictly serial). Results are byte-identical to the serial path — same
  keys, same frames, same insertion order.
* `fetch_history` can serve a bar from a RUN-SCOPED on-disk cache
  (`outputs/cache/bars/<run_token>/`). The token comes from GITHUB_RUN_ID +
  GITHUB_RUN_ATTEMPT; with no run id (i.e. every local run) caching is OFF. So the
  pre-close and post-close cron jobs can never share bars, and a cache can never become a
  shadow data source that outlives the run that produced it (Rule #10 — local, transient,
  gitignored). Only a SUCCESSFUL fetch is cached; a None result never is, so an outage is
  never frozen into the cache where it would mask a coverage alarm.

KNOWN TRADE-OFF OF THE RUN-SCOPED CACHE (disclosed, deliberate)
---------------------------------------------------------------
Inside ONE workflow run, a repeated identical (ticker, period, interval, ...) fetch is
served from the first snapshot rather than re-downloading. During a market-OPEN pre-close
job that means the second reader sees the same partial intraday bar as the first, not a
few-minutes-fresher one. Concretely, `phased_conviction_engine` runs twice in the same
`autonomous_daily` job and both use period="2y" — the second now reuses the first's bars.
This is accepted because (a) all four cron schedules are separate workflow runs with
separate run ids, so no EOD/decision boundary is crossed, (b) every engine in a run then
sees a CONSISTENT snapshot instead of drifting against each other mid-job, and (c) the
alternative (dozens of duplicate downloads) is what triggers the rate-limit blocks this
change exists to reduce. Anything that must see a fresher intraday tick must not reuse an
identical fetch signature inside one run.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

# Columns that must be strictly positive when present: a 0/negative equity price is
# corrupt vendor data, never a real quote.
PRICE_COLS = ("Open", "High", "Low", "Close", "Adj Close")

DEFAULT_SUFFIX = ".NS"          # NSE, the universe this system trades

# --- E1 throughput knobs -------------------------------------------------------------
# Deliberately LOW: concurrency that helps wall-clock also invites harder vendor
# throttling, and a rate-limit block is the exact failure this is meant to reduce.
DEFAULT_FETCH_WORKERS = 4
WORKERS_ENV = "MARKET_DATA_FETCH_WORKERS"

# Run-scoped raw-bar cache. Module-level so tests can redirect it; never committed.
# `_PRODUCTION_CACHE_ROOT` is the immutable reference used to tell "a real engine writing
# real bars" apart from "a test that has redirected the cache into tmp" (see _run_token).
_PRODUCTION_CACHE_ROOT = Path(__file__).resolve().parent.parent / "outputs" / "cache" / "bars"
CACHE_ROOT = _PRODUCTION_CACHE_ROOT


class MarketDataError(ValueError):
    """Raised only by the strict helpers; the normal fetch path returns None instead."""


def clean_ohlcv(df, *, symbol: str | None = None, required=("Close",), min_rows: int = 0):
    """PURE. Return a trustworthy copy of `df`, or None if it cannot be trusted.

    Steps, in order:
      1. tz-strip a tz-aware DatetimeIndex (every engine did this by hand);
      2. drop rows whose `required` columns are NaN/inf (the incident class);
      3. drop rows whose PRICE columns are <= 0 (corrupt vendor rows);
      4. return None if fewer than `min_rows` rows survive.

    Dropping (never filling) is deliberate: a shorter honest series beats an interpolated
    one. The caller decides what to do with None.
    """
    if df is None or not hasattr(df, "empty") or df.empty:
        return None

    out = df.copy()

    # 1. normalise the index so downstream date math is comparable across engines
    try:
        if getattr(out.index, "tz", None) is not None:
            out.index = out.index.tz_localize(None)
    except (TypeError, AttributeError):
        pass

    present_required = [c for c in required if c in out.columns]
    missing = [c for c in required if c not in out.columns]
    if missing:
        log.warning("market_data: %s missing required column(s) %s", symbol or "?", missing)
        return None

    before = len(out)

    # 2. non-finite in a required column -> unusable row (NaN AND +-inf)
    if present_required:
        finite = out[present_required].apply(pd.to_numeric, errors="coerce")
        out = out[finite.notna().all(axis=1) & finite.abs().ne(float("inf")).all(axis=1)]

    # 3. a non-positive price is corrupt data, not a real quote.
    #    NaN in a NON-required price column is left alone: `required` is the contract, and
    #    silently dropping an otherwise-good Close because an unused High is missing would
    #    throw away honest data. (NaN in a required column already went in step 2.)
    price_present = [c for c in PRICE_COLS if c in out.columns]
    if price_present and len(out):
        prices = out[price_present].apply(pd.to_numeric, errors="coerce")
        out = out[((prices > 0) | prices.isna()).all(axis=1)]

    dropped = before - len(out)
    if dropped:
        log.warning("market_data: %s dropped %d/%d untrustworthy row(s)",
                    symbol or "?", dropped, before)

    if len(out) < min_rows or out.empty:
        return None
    return out


def last_bar_age_days(df, today=None) -> int | None:
    """Calendar age of the newest bar, or None if it cannot be determined."""
    if df is None or not len(df):
        return None
    try:
        last = pd.Timestamp(df.index[-1]).normalize()
        now = pd.Timestamp(today).normalize() if today is not None else pd.Timestamp.now().normalize()
        return int((now - last).days)
    except (TypeError, ValueError, AttributeError):
        return None


def is_stale(df, max_age_days: int, today=None) -> bool:
    """True when the newest bar is older than `max_age_days` (unknown age counts as stale)."""
    age = last_bar_age_days(df, today=today)
    return True if age is None else age > max_age_days


# ------------------------------------------------------------------ run-scoped bar cache
def _run_token() -> str | None:
    """Identity of the CI run, or None when caching must stay off.

    Only a GitHub Actions run has a token, so a developer's laptop (and any ad-hoc script)
    always goes to the network — no invisible local state, no stale bars in a debugging
    session. The attempt number is part of the token so a re-run never inherits the
    previous attempt's bars, and separate cron jobs (pre-close vs post-close) get separate
    run ids and therefore separate caches.

    THE PYTEST CARVE-OUT IS A CORRECTNESS REQUIREMENT, NOT A CONVENIENCE. GitHub Actions
    sets GITHUB_RUN_ID for the *pytest* job too. Without this guard a CI test run would:
      1. leak fabricated frames between tests (a frame built by one test served to the next,
         breaking the pre-existing vendor-error and ticker-override contract tests), and
      2. write synthetic bars into `outputs/cache/bars/<token>/` under EXACTLY the key real
         engines use (e.g. COALINDIA.NS + {"period":"1y","interval":"1d"}) — a fabricated
         price sitting in a production cache path is precisely the shadow data source this
         cache must never become (Rule #1/#30).
    So under pytest the cache is OFF unless the test has deliberately redirected CACHE_ROOT
    into a tmp dir. A test can therefore exercise caching, but can never write a made-up
    bar where an engine could read it.
    """
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    if not run_id:
        return None
    if os.environ.get("PYTEST_CURRENT_TEST") and CACHE_ROOT == _PRODUCTION_CACHE_ROOT:
        return None
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "").strip() or "1"
    return re.sub(r"[^A-Za-z0-9_.-]", "_", f"{run_id}-{attempt}")


def _cache_file(token: str, tkr: str, vendor_kwargs: dict) -> Path:
    """Path for one cached vendor frame.

    The key covers EVERY parameter that changes the data yfinance returns — the ticker plus
    the whole kwargs dict actually sent (period/interval/start/end/auto_adjust and any extra
    flag such as actions=True). `required`/`min_rows` are deliberately NOT in the key: the
    cache stores the RAW vendor frame and `clean_ohlcv` re-runs on every hit, so a hit is
    validated against the *calling* engine's own contract, exactly as a network fetch is.
    """
    payload = json.dumps({"ticker": tkr, "kwargs": vendor_kwargs},
                         sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    safe_tkr = re.sub(r"[^A-Za-z0-9_.-]", "_", tkr)[:32]
    return CACHE_ROOT / token / f"{safe_tkr}-{digest}.pkl"


def _cache_load(path: Path):
    """Cached raw frame, or None. A cache problem is never allowed to fail a fetch."""
    try:
        if not path.exists():
            return None
        df = pd.read_pickle(path)
    except Exception as e:                      # unreadable/corrupt/partial -> refetch
        log.debug("market_data: bar-cache read failed for %s: %s", path.name, type(e).__name__)
        return None
    return df if isinstance(df, pd.DataFrame) else None


def _cache_store(path: Path, df) -> None:
    """Persist a raw frame atomically (tmp + replace) so a concurrent reader never sees
    a half-written pickle. Best-effort: a failure here is logged and ignored."""
    tmp = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_pickle(tmp)
        os.replace(tmp, path)
    except Exception as e:
        log.debug("market_data: bar-cache write failed for %s: %s", path.name, type(e).__name__)
        try:
            tmp.unlink()
        except OSError:
            pass


def fetch_history(symbol: str, period: str = "1y", interval: str = "1d", *,
                  required=("Close",), min_rows: int = 0, suffix: str | None = DEFAULT_SUFFIX,
                  ticker: str | None = None, start=None, end=None, auto_adjust=None,
                  **extra):
    """Fetch validated OHLCV history. Returns a clean DataFrame, or None — never raises.

    `symbol` is a bare NSE symbol ("COALINDIA"); `suffix` is appended. Pass `ticker` to
    override completely (indices like "^NSEI", or foreign tickers), or `suffix=None`.
    `start`/`end`/`auto_adjust` are passed through to yfinance when given (a `start` window
    takes precedence over `period`, matching yfinance's own semantics).
    yfinance is imported lazily so this module stays cheap to import (CI import-smoke).

    Inside a GitHub Actions run the raw vendor frame is cached under
    `outputs/cache/bars/<run_token>/` and reused by later invocations of the SAME run, so
    the ~71 cron processes stop re-downloading the same overlapping universes. Locally
    (no GITHUB_RUN_ID) the cache is off and this behaves exactly as before.
    """
    tkr = ticker if ticker is not None else (f"{symbol}{suffix}" if suffix else symbol)
    kwargs = {"interval": interval}
    if start is not None:
        kwargs["start"] = start
        if end is not None:
            kwargs["end"] = end
    else:
        kwargs["period"] = period
    if auto_adjust is not None:
        kwargs["auto_adjust"] = auto_adjust
    kwargs.update(extra)          # passthrough for yfinance flags such as actions=True

    token = _run_token()
    cache_path = _cache_file(token, tkr, kwargs) if token else None
    if cache_path is not None:
        cached = _cache_load(cache_path)
        if cached is not None:
            log.info("market_data: bar-cache HIT %s (run %s)", tkr, token)
            try:
                return clean_ohlcv(cached, symbol=tkr, required=required, min_rows=min_rows)
            except Exception as e:
                log.warning("market_data: clean failed for cached %s: %s", tkr, type(e).__name__)
                return None

    # The validation step is INSIDE the try on purpose. "fetch_history never raises" has to
    # be absolute, not "absolute unless pandas chokes on a malformed vendor payload":
    # fetch_many's concurrent collector can only be a byte-for-byte match for its serial
    # path if a raising symbol resolves to None on BOTH paths. A vendor frame with an
    # unexpected dtype/shape must degrade to "no data", exactly like an outage does.
    try:
        import yfinance as yf
        raw = yf.Ticker(tkr).history(**kwargs)
        log.debug("market_data: network fetch %s", tkr)
        out = clean_ohlcv(raw, symbol=tkr, required=required, min_rows=min_rows)
    except Exception as e:                      # network/vendor/parse — all non-fatal
        log.warning("market_data: fetch failed for %s: %s", tkr, type(e).__name__)
        return None

    # Cache ONLY a successful fetch. A None result (outage, empty payload, all-untrustworthy
    # rows, too short) is never cached, so a bad minute can never be replayed for the rest
    # of the run — which would mask an outage from the coverage monitor.
    if cache_path is not None and out is not None:
        _cache_store(cache_path, raw)
    return out


def resolve_workers(workers=None, n_items: int | None = None) -> int:
    """Effective worker count: explicit arg > $MARKET_DATA_FETCH_WORKERS > default.

    Always >= 1, and never more than the number of items to fetch. A garbage env value
    falls back to the default rather than exploding a cron job.
    """
    if workers is None:
        raw = os.environ.get(WORKERS_ENV, "").strip()
        if raw:
            try:
                workers = int(raw)
            except ValueError:
                log.warning("market_data: ignoring non-integer %s=%r", WORKERS_ENV, raw)
                workers = DEFAULT_FETCH_WORKERS
        else:
            workers = DEFAULT_FETCH_WORKERS
    try:
        workers = int(workers)
    except (TypeError, ValueError):
        workers = DEFAULT_FETCH_WORKERS
    workers = max(1, workers)
    if n_items is not None:
        workers = max(1, min(workers, int(n_items)))
    return workers


def fetch_many(symbols, period: str = "1y", interval: str = "1d", *,
               required=("Close",), min_rows: int = 0, suffix: str | None = DEFAULT_SUFFIX,
               workers=None, **extra) -> dict:
    """{symbol: clean DataFrame} for the symbols that returned trustworthy data.

    Symbols that fail or are too short are simply absent — callers can compare
    len(result) against a minimum to detect an IP block instead of silently
    aggregating a handful of stocks (the dip_hold_oos MIN_STOCKS pattern).

    Fetches run on a small bounded thread pool (`workers`, else $MARKET_DATA_FETCH_WORKERS,
    else DEFAULT_FETCH_WORKERS); `workers=1` takes a strictly serial path with no threads
    at all. Concurrency changes only WHEN each symbol is fetched, never WHAT is returned:
    every symbol still goes through `fetch_history` -> `clean_ohlcv` on its own, and results
    are collected in input order, so the dict is identical to the serial one.

    `**extra` is forwarded to `fetch_history`, so a caller can pass `auto_adjust=False`,
    `start=`/`end=`, or a yfinance flag such as `actions=True` for the whole universe.
    """
    syms = list(symbols)
    if not syms:
        return {}

    n_workers = resolve_workers(workers, len(syms))

    def _one(s):
        return fetch_history(s, period=period, interval=interval, required=required,
                             min_rows=min_rows, suffix=suffix, **extra)

    out = {}
    if n_workers == 1:
        for s in syms:
            df = _one(s)
            if df is not None:
                out[s] = df
        return out

    with ThreadPoolExecutor(max_workers=n_workers, thread_name_prefix="fetch_many") as pool:
        pending = [(s, pool.submit(_one, s)) for s in syms]
        for s, fut in pending:      # input order -> same insertion order as the serial path
            try:
                df = fut.result()
            except Exception as e:  # fetch_history never raises; defensive only
                log.warning("market_data: fetch worker failed for %s: %s", s, type(e).__name__)
                df = None
            if df is not None:
                out[s] = df
    return out
