"""
BATCH MARKET DATA BOUNDARY — the validated entry point for `yf.download` (A2-batch).

WHY A SECOND MODULE
-------------------
`shared/market_data.py` is the boundary for PER-SYMBOL history (`yf.Ticker(...).history()`).
Two sites need a BATCH download instead — one HTTP round-trip for N symbols:

  * `shared/live_prices.py`                     — 40+ symbols, on a synchronous page action
  * `engines/validation/backfill_outcome_verifier.py` — one window, many symbols

`yf.download` returns a genuinely different shape (a column MultiIndex keyed by ticker),
so it needs its own splitter. Both sites hand-rolled that shape logic, each with its own
(different, and in one case provably wrong) validation:

  * live_prices assumed a flat `Close` frame keyed "SYM.NS" and accepted `inf` as a price;
  * backfill assumed a 1-ticker download returns FLAT columns — false since yfinance
    0.2.66, where `multi_level_index=True` is the default, so its single-symbol path
    raised KeyError and silently marked the symbol UNVERIFIABLE_NO_DATA; and its local
    `dropna` let 0/negative prices through, which fabricates a STOP_HIT.

One splitter, one definition of "trustworthy bar" — the same `clean_ohlcv` the per-symbol
boundary uses. This module IMPORTS `market_data`; it never duplicates its rules.

CONTRACT
--------
* `split_batch_frame` is PURE (raw frame in, per-symbol frames out) and never raises, so
  every vendor shape is testable offline.
* `fetch_batch` never raises: a vendor/network/parse failure yields `{}`.
* A symbol with no trustworthy data is ABSENT from the result — never an empty frame and
  never a filled one. Rows are dropped, never fabricated (Rule #1/#30). Absence is the
  only failure signal, so callers can compare `len(result)` against a minimum to detect a
  vendor block instead of aggregating a handful of stocks.
* `auto_adjust` is a REQUIRED keyword argument with no default. The two call sites
  genuinely disagree (live CMP wants adjusted; outcome verification against traded
  rupee levels wants un-adjusted), and a default here would silently re-price one of
  them. Stating it is the caller's job.
"""
from __future__ import annotations

import logging

import pandas as pd

from shared.market_data import DEFAULT_SUFFIX, clean_ohlcv

log = logging.getLogger(__name__)


def _ticker_level(columns, wanted_upper) -> int:
    """Which MultiIndex level holds the ticker.

    `group_by="ticker"` gives (Ticker, Price); `group_by="column"` gives (Price, Ticker).
    yfinance names the levels, so use that when present; otherwise fall back to whichever
    level actually contains the requested tickers.
    """
    names = [str(n).lower() if n is not None else "" for n in (list(columns.names) or [])]
    if "ticker" in names:
        return names.index("ticker")
    best, best_hits = 0, -1
    for lvl in range(columns.nlevels):
        hits = sum(1 for v in set(columns.get_level_values(lvl))
                   if str(v).upper() in wanted_upper)
        if hits > best_hits:
            best, best_hits = lvl, hits
    return best


def split_batch_frame(raw, tickers, *, required=("Close",), min_rows: int = 0) -> dict:
    """PURE. Split a `yf.download` frame into {ticker: trustworthy DataFrame}.

    Handles both shapes yfinance can return:
      * column MultiIndex — the default for ANY ticker count since 0.2.66
        (`multi_level_index=True`), in either level order;
      * flat columns — older yfinance, or `multi_level_index=False`, and only
        interpretable when exactly one ticker was requested.

    Every per-ticker slice goes through `clean_ohlcv`, so a ticker that is absent from the
    payload, whose column is entirely NaN, that carries non-positive prices, or that has
    fewer than `min_rows` trustworthy rows is simply MISSING from the result. Never raises.
    """
    out: dict = {}
    if raw is None or not hasattr(raw, "columns") or getattr(raw, "empty", True):
        return out
    tickers = list(tickers)
    if not tickers:
        return out

    try:
        cols = raw.columns
        if isinstance(cols, pd.MultiIndex) and cols.nlevels >= 2:
            lvl = _ticker_level(cols, {str(t).upper() for t in tickers})
            level_values = [str(v).upper() for v in cols.get_level_values(lvl)]
            for tkr in tickers:
                want = str(tkr).upper()
                mask = [v == want for v in level_values]
                if not any(mask):
                    continue                    # ticker absent from the payload entirely
                sub = raw.loc[:, mask].copy()
                sub.columns = sub.columns.droplevel(lvl)
                clean = clean_ohlcv(sub, symbol=tkr, required=required, min_rows=min_rows)
                if clean is not None:
                    out[tkr] = clean
        elif len(tickers) == 1:
            clean = clean_ohlcv(raw, symbol=tickers[0], required=required, min_rows=min_rows)
            if clean is not None:
                out[tickers[0]] = clean
        else:
            # flat columns for N>1 tickers: the payload cannot be attributed to a symbol,
            # and guessing would mis-assign prices. Report nothing rather than something wrong.
            log.warning("market_data_batch: flat columns for %d tickers — unattributable payload",
                        len(tickers))
    except Exception as e:                      # a shape we have never seen is not fatal
        log.warning("market_data_batch: split failed (%s)", type(e).__name__)
        return {}
    return out


def fetch_batch(symbols, period: str = "1y", interval: str = "1d", *, auto_adjust: bool,
                required=("Close",), min_rows: int = 0, suffix: str | None = DEFAULT_SUFFIX,
                start=None, end=None, **extra) -> dict:
    """One batch download -> {bare symbol: clean DataFrame}. Returns {} on failure; never raises.

    `symbols` are bare NSE symbols ("COALINDIA"); `suffix` is appended (pass `suffix=None`
    for tickers that need none). A `start` window takes precedence over `period`, matching
    yfinance's own semantics. `**extra` is passed through to yfinance (e.g. `actions=True`);
    `group_by` is forced to "ticker" because the column shape belongs to this module.

    `auto_adjust` is REQUIRED — see the module docstring. Omitting it is a TypeError at the
    call site (a programming error), not a data failure.

    Symbols with no trustworthy data are absent from the returned dict.
    """
    syms = list(dict.fromkeys(symbols))          # dedupe, keep caller order
    if not syms:
        return {}
    tickers = {}
    for s in syms:
        tickers[f"{s}{suffix}" if suffix else s] = s

    kwargs = {"interval": interval, "auto_adjust": auto_adjust,
              "progress": False, "threads": True}
    if start is not None:
        kwargs["start"] = start
        if end is not None:
            kwargs["end"] = end
    else:
        kwargs["period"] = period
    kwargs.update(extra)
    kwargs["group_by"] = "ticker"                # shape normalisation is ours, not the caller's

    try:
        import yfinance as yf                    # lazy: keeps this module cheap to import
        raw = yf.download(list(tickers), **kwargs)
    except Exception as e:                       # network/vendor/parse — all non-fatal
        log.warning("market_data_batch: batch fetch failed for %d symbol(s): %s",
                    len(syms), type(e).__name__)
        return {}

    frames = split_batch_frame(raw, list(tickers), required=required, min_rows=min_rows)
    return {tickers[t]: df for t, df in frames.items() if t in tickers}
