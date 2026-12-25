"""
LIVE PRICES — cached CMP layer for the portfolio cockpit.

Built: 15 Jun 2026.

Prices are NEVER stored in holdings.json (lots are immutable). The /portfolio
page reads cached prices (instant render); an explicit "refresh prices" action
fetches live CMP from yfinance and updates the cache. This keeps page loads fast
and prices honestly timestamped ("as of HH:MM"), and degrades gracefully when a
fetch fails (the lot just shows its buy_avg / last cached price).

Cache: outputs/cache/live_prices.json  {updated_at, prices: {SYMBOL: cmp}}
The cache read/parse logic is pure + unit-tested; only refresh hits the network,
through the validated batch boundary (shared/market_data_batch.fetch_batch).
"""
from __future__ import annotations

import json
import os
from datetime import datetime

import pandas as pd

from shared.market_data_batch import fetch_batch
from shared.paths import output_path, write_json

CACHE_FILE = str(output_path("live_prices.json", "cache"))


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def load_cache(path: str = None) -> dict:
    p = path or CACHE_FILE
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("prices"), dict):
            return d
    except Exception:
        pass
    return {"updated_at": None, "prices": {}}


def save_cache(prices: dict, path: str = None, as_of: dict = None) -> None:
    """Write the price cache with HONEST timestamps.

    `as_of` maps symbol -> ISO fetch time for symbols whose price is current as of that
    moment; a symbol missing from `as_of` falls back to now (a direct save with no map
    means "these are current"). The global `updated_at` is the NEWEST surviving per-symbol
    as_of -- so a cache that fetched nothing this cycle is not falsely stamped fresh, and
    per-symbol staleness stays recoverable (fixes the stale-served-as-live brief alert).
    """
    p = path or CACHE_FILE
    os.makedirs(os.path.dirname(p), exist_ok=True)
    now = _now()
    as_of = as_of or {}
    kept = {k: round(float(v), 2) for k, v in prices.items() if _is_pos(v)}
    kept_as_of = {k: as_of.get(k, now) for k in kept}
    payload = {"updated_at": (max(kept_as_of.values()) if kept_as_of else None),
               "prices": kept, "as_of": kept_as_of}
    write_json(p, payload)


def price_as_of(path: str = None) -> dict:
    """{symbol: ISO fetch time} for the cached prices. Empty for an absent cache."""
    a = load_cache(path).get("as_of")
    return a if isinstance(a, dict) else {}


def _is_pos(v) -> bool:
    try:
        return float(v) > 0 and float(v) == float(v)  # positive + not NaN
    except (TypeError, ValueError):
        return False


def get_cached_prices(symbols=None, path: str = None):
    """(prices_dict, as_of_iso). prices filtered to `symbols` if given."""
    c = load_cache(path)
    prices = c.get("prices", {})
    if symbols is not None:
        prices = {s: prices[s] for s in symbols if s in prices}
    return prices, c.get("updated_at")


def extract_last_close(download_result, symbols) -> dict:
    """PURE: parse a yfinance download 'Close' frame/series -> {symbol: price}.

    Handles single-symbol (Series) and multi-symbol (DataFrame keyed by
    'SYMBOL.NS') shapes. Skips NaN / non-positive. No network — testable.
    """
    out = {}
    if download_result is None:
        return out
    # multi-symbol: DataFrame with columns = "SYMBOL.NS"
    if hasattr(download_result, "columns"):
        if len(download_result) == 0:
            return out
        last = download_result.iloc[-1]
        for s in symbols:
            val = last.get(f"{s}.NS")
            if _is_pos(val):
                out[s] = round(float(val), 2)
        return out
    # single-symbol: Series
    try:
        if len(download_result):
            val = download_result.iloc[-1]
            if len(symbols) == 1 and _is_pos(val):
                out[symbols[0]] = round(float(val), 2)
    except Exception:
        pass
    return out


def close_frame(frames):
    """PURE: {symbol: clean OHLCV frame} -> the wide 'Close' frame keyed "SYMBOL.NS".

    Rebuilds exactly the shape `extract_last_close` consumes, so the batch payload is
    still read by one tested parser. Concatenating on the union index preserves the
    previous semantics precisely: a symbol that did not print on the newest bar of the
    batch shows NaN there and is skipped (its cached price is left alone).
    """
    if not frames:
        return None
    cols = {f"{s}.NS": df["Close"] for s, df in frames.items() if "Close" in df.columns}
    if not cols:
        return None
    return pd.concat(cols, axis=1)


def refresh_prices(symbols, path: str = None) -> dict:
    """Fetch live CMP for `symbols`, merge into cache, return the fetched prices.

    Network is here only. One batch download through the validated boundary
    (shared/market_data_batch.fetch_batch, auto_adjust=True — a live CMP is the
    adjusted last close, same as before); per-symbol failures just leave that
    symbol's previous cached price untouched.
    """
    symbols = [s for s in dict.fromkeys(symbols)]  # dedupe, keep order
    fetched = {}
    if symbols:
        frames = fetch_batch(symbols, period="2d", required=("Close",), min_rows=1,
                             auto_adjust=True)
        fetched = extract_last_close(close_frame(frames), symbols)
    prev = load_cache(path)
    merged = dict(prev.get("prices", {}))
    merged.update(fetched)
    # Per-symbol ages: only the symbols actually fetched THIS cycle get 'now'; everything
    # else keeps its prior age. A legacy cache with only a global updated_at is migrated by
    # seeding every existing symbol from it, so no real timestamp is lost.
    prev_as_of = prev.get("as_of")
    if not isinstance(prev_as_of, dict):
        prev_ts = prev.get("updated_at")
        prev_as_of = {s: prev_ts for s in prev.get("prices", {})} if prev_ts else {}
    as_of = dict(prev_as_of)
    now = _now()
    for s in fetched:
        as_of[s] = now
    save_cache(merged, path, as_of=as_of)
    return fetched
