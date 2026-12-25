"""
PASSIVE BENCHMARK — is active stock-selection still justified vs just buying the index?

A decision-quality MEASUREMENT, not a prediction. It compares the portfolio's trailing-window
TOTAL return (price + dividends, via auto-adjusted closes, weighted by current market value)
against a passive index fund (NIFTYBEES — the actual thing you'd buy instead) over the SAME
window. If the portfolio keeps trailing the index, the honest decision is to stop stock-picking
and index — reclaiming the time (the highest-value decision in the system).

HONEST (Rule #65/#66/#30): this is a recorded HISTORICAL comparison — no forecast, no BUY/SELL.
It is a TRAILING-WINDOW comparison on CURRENT holdings (buy_dates are mostly unknown, so a true
since-inception time-weighted figure can't be computed honestly — that limitation is disclosed,
never faked). The pure math is unit-tested offline; build() is the thin yfinance shell.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import output_path, write_json

OUTPUT_FILE = str(output_path("benchmark.json", "reports"))
BENCHMARK_SYMBOL = "NIFTYBEES.NS"   # the passive Nifty-50 index FUND you would actually buy
DEFAULT_WINDOW_DAYS = 365
# A window return needs a first AND a last close. Two clean bars is the real floor here;
# anything less is not a window, and the row reports None instead of a made-up return.
MIN_WINDOW_BARS = 2
# Optional assumed inception date (YYYY-MM-DD) used ONLY if no lot has a buy_date. None = honest
# "inception unknown" -> fall back to the trailing window, clearly labelled. Never faked.
ASSUMED_INCEPTION = None
# Since-inception benchmarking is only FAIR when most lots are dated. If coverage is below this,
# the earliest known buy_date is NOT a true inception (older lots are undated), so pairing the
# portfolio's full blended return against the index from that recent date would mislead — we then
# fall back to the trailing window (apples-to-apples) for the headline. Honesty over a nice number.
BUY_DATE_COVERAGE_MIN = 0.8


# ----------------------------------------------------------------- PURE math
def window_return_pct(first_close, last_close):
    """PURE: total return % over the window (auto-adjusted closes include dividends)."""
    try:
        if first_close and float(first_close) > 0:
            return round((float(last_close) / float(first_close) - 1) * 100, 2)
    except (TypeError, ValueError):
        pass
    return None


def weighted_portfolio_return(per_symbol: dict, weights: dict):
    """PURE: market-value-weighted average of per-holding window returns (priced names only)."""
    num = den = 0.0
    for sym, r in (per_symbol or {}).items():
        if r is None:
            continue
        w = float((weights or {}).get(sym, 0) or 0)
        if w <= 0:
            continue
        num += w * r
        den += w
    return round(num / den, 2) if den > 0 else None


def summarize(port_ret, bench_ret, basis: str = "this window") -> dict:
    """PURE: alpha + an honest decision verdict (NOT a price claim)."""
    if port_ret is None or bench_ret is None:
        return {"alpha_pct": None, "verdict": "insufficient data to compare"}
    alpha = round(port_ret - bench_ret, 2)
    if alpha >= 0:
        verdict = f"active selection kept pace or ahead of the index over {basis} (after dividends)"
    else:
        verdict = (f"a passive index matched or beat the portfolio over {basis} — "
                   "active stock-selection was not justified by this measure alone")
    return {"alpha_pct": alpha, "verdict": verdict}


def return_on_cost(cost_basis, current_value):
    """PURE: blended since-purchase return % (current market value vs cost). This is the honest
    'since inception' portfolio figure — cost basis encodes when money went in (no buy_date needed)."""
    try:
        if cost_basis and float(cost_basis) > 0:
            return round((float(current_value) / float(cost_basis) - 1) * 100, 2)
    except (TypeError, ValueError):
        pass
    return None


def earliest_inception(lots, fallback=None):
    """PURE -> (inception_date 'YYYY-MM-DD'|None, source). Earliest real buy_date if any,
    else the configured fallback (labelled 'assumed'), else unknown. Never fabricated."""
    dates = sorted(str(l.get("buy_date"))[:10] for l in (lots or []) if l.get("buy_date"))
    if dates:
        return dates[0], "earliest_buy_date"
    return (fallback, "assumed_config") if fallback else (None, "unknown")


# ----------------------------------------------------------------- yfinance shell
def build(window_days: int = DEFAULT_WINDOW_DAYS, benchmark: str = BENCHMARK_SYMBOL,
          write: bool = True) -> dict:
    per_symbol, weights = {}, {}
    holdings, lots = [], []
    cost_basis = current_value = 0.0
    try:
        from shared import holdings_store as hs
        holdings = hs.as_holdings()
        lots = hs.load_lots()
        cost_basis = sum(int(l.get("qty", 0)) * float(l.get("buy_avg", 0) or 0) for l in lots)
    except Exception:
        pass

    inception, inception_src = earliest_inception(lots, ASSUMED_INCEPTION)
    dated = sum(1 for l in lots if l.get("buy_date"))
    coverage = round(dated / len(lots), 2) if lots else 0.0
    # only trust since-inception as the headline if buy-date coverage is high (else apples-to-oranges)
    inception_reliable = bool(inception and inception_src == "earliest_buy_date"
                              and coverage >= BUY_DATE_COVERAGE_MIN)
    trail_start = (datetime.now() - timedelta(days=window_days + 10)).strftime("%Y-%m-%d")
    try:
        import yfinance as yf
    except Exception:
        yf = None

    if yf is not None:
        for h in holdings:
            sym = h.get("symbol")
            if not sym:
                continue
            shares = int(h.get("shares", 0) or 0)
            # The market VALUE still comes from the live quote — deliberately unchanged
            # (B2 owns the quote helper), so the benchmark keeps anchoring on exactly the
            # price it always did. Only a finite, positive quote is allowed to add to an
            # aggregate: a NaN quote would make current_value NaN and fail the write gate.
            last = None
            try:
                q = float(yf.Ticker(sym + ".NS").fast_info.last_price)
                last = q if (q == q and q > 0 and q != float("inf")) else None
            except Exception:
                last = None
            if last is not None:
                current_value += shares * last
            # The trailing-window bars go through the validated boundary.
            # auto_adjust=True is EXPLICIT — this side is a TOTAL return (price+dividends)
            # and the module's whole claim depends on it. `start=` wins over `period=`.
            # `Close` is the only column consumed.
            closes = fetch_history(sym, start=trail_start, auto_adjust=True,
                                   required=("Close",), min_rows=MIN_WINDOW_BARS)
            if closes is None or last is None:
                per_symbol[sym] = None      # SKIP: no weight, no zero-return contribution
                continue
            per_symbol[sym] = window_return_pct(closes["Close"].iloc[0], closes["Close"].iloc[-1])
            weights[sym] = shares * last

    # --- PRIMARY: since inception (portfolio = blended return-on-cost; benchmark from inception) ---
    port_incep = return_on_cost(cost_basis, current_value) if current_value else None
    bench_incep = None
    if yf is not None and inception:
        # `benchmark` already carries its exchange suffix ("NIFTYBEES.NS") -> ticker=,
        # never suffix-append. auto_adjust=True stays EXPLICIT (same basis as the
        # portfolio side). None here = no benchmark number, never a 0% "flat index".
        bc = fetch_history(None, ticker=benchmark, start=inception, auto_adjust=True,
                           required=("Close",), min_rows=MIN_WINDOW_BARS)
        if bc is not None:
            bench_incep = window_return_pct(bc["Close"].iloc[0], bc["Close"].iloc[-1])
    s_incep = summarize(port_incep, bench_incep, basis=f"since inception ({inception or 'unknown'})")

    # --- SECONDARY: trailing window (current-MV weighted) for context ---
    port_trail = weighted_portfolio_return(per_symbol, weights)
    bench_trail = None
    if yf is not None:
        bc = fetch_history(None, ticker=benchmark, start=trail_start, auto_adjust=True,
                           required=("Close",), min_rows=MIN_WINDOW_BARS)
        if bc is not None:
            bench_trail = window_return_pct(bc["Close"].iloc[0], bc["Close"].iloc[-1])
    s_trail = summarize(port_trail, bench_trail, basis=f"the trailing {window_days}d")

    # Headline uses since-inception ONLY if buy-date coverage makes it a fair comparison;
    # otherwise the trailing window (apples-to-apples) is the honest headline.
    use_incep = bool(inception_reliable and port_incep is not None and bench_incep is not None)
    headline = s_incep if use_incep else s_trail
    n_priced = sum(1 for v in per_symbol.values() if v is not None)

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/analysis/passive_benchmark.py",
                          canonical_source="holdings.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/analysis/passive_benchmark.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "benchmark_symbol": benchmark,
        # --- headline (since inception ONLY if buy-date coverage makes it fair) ---
        "portfolio_return_pct": port_incep if use_incep else port_trail,
        "benchmark_return_pct": bench_incep if use_incep else bench_trail,
        "alpha_pct": headline["alpha_pct"],
        "verdict": headline["verdict"],
        "basis": "since_inception" if use_incep else "trailing_window",
        # --- since inception block (return-on-cost is always shown as standalone context) ---
        "since_inception": {
            "inception_date": inception, "inception_source": inception_src,
            "buy_date_coverage": coverage, "reliable_for_benchmark": inception_reliable,
            "cost_basis": round(cost_basis, 2), "current_value": round(current_value, 2),
            "portfolio_return_on_cost_pct": port_incep,
            "benchmark_return_pct": bench_incep if inception_reliable else None,
            "alpha_pct": s_incep["alpha_pct"] if inception_reliable else None,
            "note": ("benchmark pairing used" if inception_reliable else
                     f"buy-date coverage {coverage} < {BUY_DATE_COVERAGE_MIN} — earliest date is not a "
                     "true inception, so the trailing window is used for the headline (return-on-cost "
                     "shown standalone)"),
        },
        # --- trailing window block ---
        "trailing": {
            "window_days": window_days, "portfolio_return_pct": port_trail,
            "benchmark_return_pct": bench_trail, "alpha_pct": s_trail["alpha_pct"],
        },
        "n_holdings": len(holdings), "n_priced": n_priced,
        "caveat": ("Portfolio since-inception = blended return-ON-COST (money-weighted; cost basis "
                   "encodes timing). If no lot has a buy_date, inception is 'unknown' and the trailing "
                   "window is used instead (never faked, Rule #66/#30). Historical comparison only — "
                   "no forecast (Rule #65), no BUY/SELL (Rule #57)."),
    }
    if write:
        write_json(OUTPUT_FILE, out)
    return out


def _print(out: dict) -> None:
    print(f"PASSIVE BENCHMARK ({out['generated']} IST) — basis: {out['basis']}")
    print(f"  portfolio {out['portfolio_return_pct']}% vs {out['benchmark_symbol']} "
          f"{out['benchmark_return_pct']}% -> alpha {out['alpha_pct']}%")
    si = out.get("since_inception", {})
    print(f"  since inception ({si.get('inception_date')}/{si.get('inception_source')}): "
          f"on-cost {si.get('portfolio_return_on_cost_pct')}% vs {si.get('benchmark_return_pct')}% "
          f"= alpha {si.get('alpha_pct')}%")
    print(f"  {out['verdict']}  (priced {out['n_priced']}/{out['n_holdings']})")


if __name__ == "__main__":
    _print(build())
