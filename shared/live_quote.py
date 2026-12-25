"""
LIVE QUOTE BOUNDARY — the single validated entry point for a live last-traded price (B2).

WHY (correctness)
-----------------
`shared/market_data.py` (A2) validates fetched *bars*. It does not cover the *quote* path:
`yf.Ticker(...).fast_info.last_price`. That path was hand-rolled as

    px = yf.Ticker(f"{sym}.NS").fast_info.last_price
    return float(px) if px else None

in `app/news_exit.py` (the EOD stop / catastrophic-news guard) and in
`engines/allocation/position_sizing_policy.py` (min-ticket sizing feasibility).

`float("nan")` is TRUTHY, so `if px` does NOT reject it: a NaN quote was returned as if it
were a real price. It then flowed into a stop-loss comparison and into position sizing —
exactly the A1/A2 corruption class, on the one price path the bars boundary never saw.

CONTRACT
--------
* `coerce_price` is PURE (takes a value) so it is fully unit-testable offline.
* `last_price` NEVER raises. It returns None for a missing, NaN, infinite, zero or
  negative quote, and for any vendor/network/parse failure.
* There is NO fallback to a cached, stored or previously-seen price. A gap stays a gap:
  serving a stale number under a "live" label would be a worse lie than returning None
  (Rule #1 / #30). Callers already treat None as "skip this symbol".
"""
from __future__ import annotations

import logging
import math

log = logging.getLogger(__name__)

DEFAULT_SUFFIX = ".NS"          # NSE, the universe this system trades


def coerce_price(value) -> float | None:
    """PURE. Return `value` as a trustworthy price, or None.

    A trustworthy price is finite and strictly positive. NaN, +-inf, 0, negatives,
    None, booleans and anything unparseable are all rejected — they are vendor noise,
    never a real quote. Nothing is substituted for a rejected value.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        px = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(px) or px <= 0:
        return None
    return px


def last_price(symbol: str, *, suffix: str | None = DEFAULT_SUFFIX,
               ticker: str | None = None) -> float | None:
    """Live last-traded price for one symbol. Returns a positive float, or None — never raises.

    `symbol` is a bare NSE symbol ("COALINDIA"); `suffix` is appended. Pass `ticker` to
    override completely (indices like "^NSEI", foreign tickers), or `suffix=None`.
    yfinance is imported lazily so this module stays cheap to import (CI import-smoke).
    """
    tkr = ticker if ticker is not None else (f"{symbol}{suffix}" if suffix else symbol)
    try:
        import yfinance as yf
        raw = yf.Ticker(tkr).fast_info.last_price
    except Exception as e:                      # network/vendor/parse — all non-fatal
        log.warning("live_quote: quote failed for %s: %s", tkr, type(e).__name__)
        return None
    px = coerce_price(raw)
    if px is None:
        log.warning("live_quote: %s returned an untrustworthy quote (%r) — no price", tkr, raw)
    return px
