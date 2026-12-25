"""
PROFIT-TO-DIVIDEND PIPELINE - Auto-Recycle Booked Profits into Dividend Stocks
=================================================================================
Built: 31 May 2026 | Rule #7 + Rule #20 (Hybrid Strategy Execution)

PURPOSE:
Every profit booked from short-term trades is AUTO-RECYCLED into permanent
dividend stocks (REC, COALINDIA, PFC, NTPC). This is the user's CORE strategy:
    Short-term profit booking -> Recycle to dividend stocks -> Permanent lock

WHAT THIS PIPELINE DOES:
========================
1. Scans all paper trade files (outputs/trades/mass_paper_trades.json, outputs/trades/paper_trades_today.json,
   outputs/trades/multi_tf_paper_trades.json) for HIT/WIN outcomes
2. Filters trades that haven't been recycled yet (recycle_status != 'DONE')
3. For each profit, calculates Rs profit = (target - entry) * shares
4. Selects best dividend stock to recycle into (priority by yield):
       REC (6.97%) > COALINDIA (4.8%) > PFC (3.4%) > NTPC (2.5%)
   Picks LOWEST PRICED of these (max shares for the money)
5. Logs recycle plan: shares to buy + yield locked PER YEAR forever
6. Marks original trade as recycle_status = 'PLANNED'
7. Generates Telegram alert message
8. Aggregates lifetime stats:
       - total_profit_recycled_lifetime (PAPER trades only, Rule #57)
       - paper_dividend_locked_per_year / paper_monthly_dividend
9. Computes the CANONICAL dividend goal KPI (added because two
   divergent unlabeled numbers existed):
       annual_dividend_locked = sum over REAL stock holdings in
       portfolio_config.json of (qty x last-known annual dividend per share)
       monthly_locked_realistic = annual_dividend_locked / 12
       monthly_projected        = monthly_locked_realistic + paper recycle divs
   Dividend-per-share source: yfinance trailing-365-day dividend sum
   (verified live, as-of date recorded). If yfinance fails, a hardcoded
   FY25 ESTIMATE is used and explicitly marked "static_estimate".

OUTPUT FILES:
- outputs/trades/profit_to_dividend_log.json    (every recycle event, append-only audit log)
- profit_to_dividend_status.json (daily snapshot: paper stats + canonical goal KPIs)

USES:
- market_calendar (Rule #83) for any date/time logic
- LIVE dividend-stock prices only: yfinance fast_info, then the validated read
  boundary shared.market_data.fetch_history. There is no hardcoded
  `fallback_price`: a price we cannot verify now yields NO plan at all,
  instead of a confident-looking plan priced off a months-old number.
- Safe error handling - NEVER crashes on missing data
"""

# --- sys.path bootstrap (auto-added 03 Jun 2026 after engines/ reorg) ---
import sys as _sys, os as _os
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), '..', '..'))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)
# --- end bootstrap ---


import json
import math
import os
import sys
import logging
import traceback
from datetime import datetime
from pathlib import Path
from shared.market_data import fetch_history
from shared.paths import write_json

# ----- Robust imports with fallbacks --------------------------------------
try:
    from shared import market_calendar as MC
except Exception as e:
    print(f"[WARN] market_calendar import failed: {e} - using datetime fallbacks")
    MC = None

try:
    import yfinance as yf
    YF_AVAILABLE = True
except Exception:
    YF_AVAILABLE = False
    print("[WARN] yfinance not available - using cached/fallback prices")

try:
    import requests
    REQUESTS_AVAILABLE = True
except Exception:
    REQUESTS_AVAILABLE = False

# ----- Constants ----------------------------------------------------------
# Repo root derived from this file's location (engines/execution/ -> root).
# Reuses the _ROOT computed by the sys.path bootstrap above, so the same
# code works on Windows and Linux CI checkouts alike.
INVESTMENT_DIR = Path(_ROOT)

# Source files (where booked-profit trades live)
SOURCE_FILES = [
    INVESTMENT_DIR / "outputs/trades/mass_paper_trades.json",
    INVESTMENT_DIR / "outputs/trades/paper_trades_today.json",
    INVESTMENT_DIR / "outputs/trades/multi_tf_paper_trades.json",
]

# Output files
LOG_FILE = INVESTMENT_DIR / "outputs/trades/profit_to_dividend_log.json"
STATUS_FILE = INVESTMENT_DIR / "profit_to_dividend_status.json"
RUNTIME_LOG = INVESTMENT_DIR / "profit_to_dividend_runtime.log"

# Dividend recycle universe (priority order by yield)
# Yield = current annual dividend / current price (approx as of May 2026)
# NOTE: annual_div figures below are May-2026 ESTIMATES used only for paper
# recycle planning. The canonical goal KPI does NOT use them - it uses live
# yfinance trailing-12M dividends (see compute_canonical_dividend_kpi).
# The per-stock `fallback_price` (hardcoded May-2026 quotes) was
# REMOVED. It silently priced recycle plans - shares, cash used, "dividend locked
# forever" - off a months-old number whenever the vendor was down, with nothing in
# the artifact saying so. An unverifiable price now yields no plan at all.
DIVIDEND_UNIVERSE = [
    {"symbol": "RECLTD",    "ticker": "RECLTD.NS",    "yield_pct": 6.97, "annual_div": 23.45},
    {"symbol": "COALINDIA", "ticker": "COALINDIA.NS", "yield_pct": 4.80, "annual_div": 22.48},
    {"symbol": "PFC",       "ticker": "PFC.NS",       "yield_pct": 3.40, "annual_div": 15.64},
    {"symbol": "NTPC",      "ticker": "NTPC.NS",      "yield_pct": 2.50, "annual_div":  9.13},
]

# Goal: Rs 25,000 / month passive dividend
DIVIDEND_GOAL_PER_MONTH = 25000
DIVIDEND_GOAL_PER_YEAR = DIVIDEND_GOAL_PER_MONTH * 12

# ----- Canonical dividend KPI config ----------------------------------------
# Replaces TWO divergent unlabeled goal KPIs:
#   - outputs/reports/goal_velocity.json
#       = hardcoded CURRENT_ANNUAL_DIVIDEND ("Rough estimate") / 12
#       in engines/monitoring/goal_velocity_tracker.py - NOT from holdings
#   - outputs/reports/goal_progress.json
#       = corpus x 6% TARGET yield / 12
#       in a retired tracker - a projection that assumes the
#       ENTIRE corpus (incl. non-dividend growth MFs) yields 6% - NOT realized
# This module now owns the CANONICAL holdings-based calculation.
PORTFOLIO_CONFIG_FILE = INVESTMENT_DIR / "portfolio_config.json"

# ---------------------------------------------------------------------------
# A4 (15-Jul-2026): holdings now come from the canonical store, which already yields
# NSE symbols, so a ticker is simply "<SYMBOL>.NS". An older
# hand-kept ticker map was removed: a newly bought stock missing from it was SILENTLY
# EXCLUDED from the dividend KPI until somebody remembered to edit the map.
#
# Symbols that genuinely cannot be priced (delisted / demerged entity whose ticker is
# unverified) contribute Rs 0 and are reported under excluded.unknown_dps_symbols, so the
# number stays honest rather than fabricated (Rule #30).
UNPRICEABLE_SYMBOLS = {
    "DELISTED_DEMO",       # example of a delisted share — no live quote
    "TMPV",                # Tata Motors PV, post-demerger ticker unverified
    "TMCV",                # Tata Motors CV, post-demerger ticker unverified
}


def ticker_for(symbol: str):
    """Canonical-store symbol -> yfinance ticker, or None when it cannot be priced."""
    if not symbol or symbol in UNPRICEABLE_SYMBOLS:
        return None
    return f"{symbol}.NS"



# Fallback dividend-per-share (Rs/year) used ONLY when yfinance fails.
# Source: approximate FY25 declared totals, hardcoded May/Jun-2026,
# NOT live-verified -> every use is marked basis="static_estimate".
STATIC_DPS_ESTIMATES = {
    "RECLTD.NS": 17.50,
    "COALINDIA.NS": 25.50,
    "POWERGRID.NS": 15.00,
    "ITC.NS": 14.35,
    "ONGC.NS": 12.25,
}
STATIC_DPS_AS_OF = "FY25 approx (hardcoded May-2026, NOT live-verified)"

# Outcome strings that mean "PROFIT BOOKED"
HIT_OUTCOMES = {"HIT", "WIN", "TARGET", "TARGET_HIT", "PROFIT", "SUCCESS"}

# ----- Logging setup ------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(RUNTIME_LOG, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("profit_to_dividend")

# ----- Date helpers (Rule #83 compliant) ----------------------------------
def today_str():
    if MC is not None:
        try:
            return MC._to_str(datetime.now().date())
        except Exception:
            pass
    return datetime.now().strftime("%Y-%m-%d")


def now_ts():
    return datetime.now().isoformat(timespec="seconds")


# ----- JSON helpers -------------------------------------------------------
def safe_load_json(path, default):
    try:
        if Path(path).exists():
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        log.warning(f"Could not load {path}: {e}")
    return default


def safe_save_json(path, data):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        write_json(path, data)
        return True
    except Exception as e:
        log.error(f"Could not save {path}: {e}")
        return False


def atomic_save_json(path, data):
    """Atomic, INTEGRITY-CHECKED write for files OTHER processes also read/write (source
    paper-trade files). shared.paths.write_json validates the payload first (A1: no NaN /
    Infinity / empty-or-scalar top level), then dumps to a sibling .tmp and os.replace()s
    it — so readers never see a torn/partial file, and a corrupt payload can never
    overwrite the last known-good one (the write simply fails and returns False)."""
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        write_json(path, data)
        return True
    except Exception as e:
        log.error(f"Atomic save failed for {path}: {e}")
        return False


# ----- Live price fetch (verified, or nothing) -----------------------------
_price_cache = {}


def _valid_price(x):
    """Float price if it is finite and strictly positive, else None.

    `if price and price > 0` is NOT enough: NaN is truthy and inf passes `> 0`, so an
    inf close would have flowed straight into the share-count math (and then into
    write_json, which fail-closes on non-finite values).
    """
    try:
        p = float(x)
    except (TypeError, ValueError):
        return None
    return p if math.isfinite(p) and p > 0 else None


def get_live_price(ticker):
    """Live price for a ticker, or None when it cannot be VERIFIED.

    Two deliberate choices:
      1. The 2-day price lookup goes through shared.market_data.fetch_history — THE
         validated read boundary — instead of a raw yfinance history call. A NaN /
         inf / non-positive close is dropped there, so it can never become a share
         count or a "dividend locked forever" figure.
      2. There is NO hardcoded fallback any more. This used to return a May-2026
         hardcoded quote on any vendor failure, which produced a fully-formed,
         authoritative-looking recycle plan built on a stale price. Returning None
         instead means the caller emits no plan (Rule #1 / #30: a gap stays a gap).

    The None is cached for the run so one outage is not re-probed per trade.
    """
    if ticker in _price_cache:
        return _price_cache[ticker]

    price = None
    if YF_AVAILABLE:
        try:
            price = _valid_price(yf.Ticker(ticker).fast_info.last_price)
        except Exception as e:
            log.warning(f"yfinance fast_info failed for {ticker}: {type(e).__name__}: {e}")
        if price is None:
            hist = fetch_history(ticker, period="2d", suffix=None,
                                 required=("Close",), min_rows=1)
            if hist is not None:
                price = _valid_price(hist["Close"].iloc[-1])

    _price_cache[ticker] = price
    if price is None:
        log.warning(f"NO verified price for {ticker} - it cannot back a recycle plan "
                    "(no stale fallback is substituted)")
    else:
        log.info(f"Live price {ticker} = Rs {price:.2f}")
    return price


# ----- Canonical dividend KPI (added 12 Jun 2026) ---------------------------
_dps_cache = {}


def fetch_ttm_dividend_per_share(ticker):
    """
    Trailing-365-day dividend per share via yfinance (the 'last known annual
    dividend per share').
    Returns (dps, basis):
      (float, "yfinance_ttm_365d")          - live-verified payout sum
      (0.0,   "yfinance_no_dividend_history") - ticker exists, pays nothing
      (None,  "unavailable")                - yfinance failed / not installed
    """
    if ticker in _dps_cache:
        return _dps_cache[ticker]

    result = (None, "unavailable")
    if YF_AVAILABLE:
        try:
            import pandas as pd  # yfinance dependency, safe here
            divs = yf.Ticker(ticker).dividends
            if divs is None or len(divs) == 0:
                result = (0.0, "yfinance_no_dividend_history")
            else:
                cutoff = pd.Timestamp.now(tz=divs.index.tz) - pd.Timedelta(days=365)
                ttm = float(divs[divs.index >= cutoff].sum())
                result = (round(ttm, 2), "yfinance_ttm_365d")
        except Exception as e:
            log.warning(f"yfinance dividends failed for {ticker}: {e}")

    _dps_cache[ticker] = result
    return result


def load_real_stock_holdings():
    """
    Read REAL stock holdings from the SINGLE source of truth: holdings.json
    (shared.holdings_store). Returns (holdings, holdings_as_of), holdings = {symbol: qty}.

    A4 (15-Jul-2026): this used to parse the LEGACY portfolio_config.json directly and was
    the last engine still doing so — a genuine second source of "what do I own" feeding a
    dividend KPI. The two files disagreed,
    so this engine's canonical_dividend_kpi could contradict dividend_roadmap.json purely
    because of which file it read. Rule #66: the broker-backed lot store is the authority.

    Returns ({}, reason) when the store is empty/unreadable — the caller then reports a
    zero/no-data KPI rather than a number derived from a stale parallel file.
    """
    try:
        from shared import holdings_store as _hs
        lots = _hs.load_lots()
    except Exception as e:
        log.error(f"holdings store unreadable: {type(e).__name__}: {e}")
        return {}, f"holdings.json UNREADABLE ({type(e).__name__})"
    if not lots:
        return {}, "holdings.json EMPTY"

    holdings = {}
    for h in _hs.as_holdings(lots):
        sym = h.get("symbol")
        qty = h.get("shares") or 0
        if sym and qty > 0:
            holdings[sym] = holdings.get(sym, 0) + int(qty)
    return holdings, f"holdings.json ({len(lots)} lots)"


def compute_canonical_dividend_kpi(paper_div_locked_per_year=0.0):
    """
    THE canonical goal-KPI calculation (single source of truth).

    annual_dividend_locked   = sum(qty x last-known annual dividend per share)
                               over REAL stock holdings in portfolio_config.json
    monthly_locked_realistic = annual_dividend_locked / 12
    monthly_projected        = monthly_locked_realistic
                               + paper_div_locked_per_year / 12
                               (paper recycle plans, Rule #57 - NOT real money)

    DPS source per holding: yfinance trailing-365d dividends (live-verified,
    as-of today) -> else STATIC_DPS_ESTIMATES marked "static_estimate"
    -> else Rs 0 with symbol listed in excluded.unknown_dps_symbols.
    """
    holdings, holdings_as_of = load_real_stock_holdings()

    # Aggregate qty per ticker (the same stock may be held at two brokers)
    qty_by_ticker = {}
    symbols_by_ticker = {}
    unknown_symbols = []
    for sym, qty in sorted(holdings.items()):
        ticker = ticker_for(sym)
        if ticker is None:
            unknown_symbols.append(sym)
            continue
        qty_by_ticker[ticker] = qty_by_ticker.get(ticker, 0) + qty
        symbols_by_ticker.setdefault(ticker, []).append(sym)

    per_holding = []
    annual_locked = 0.0
    for ticker in sorted(qty_by_ticker):
        qty = qty_by_ticker[ticker]
        dps, basis = fetch_ttm_dividend_per_share(ticker)
        if dps is None:
            if ticker in STATIC_DPS_ESTIMATES:
                dps = STATIC_DPS_ESTIMATES[ticker]
                basis = "static_estimate"
                dps_as_of = STATIC_DPS_AS_OF
            else:
                dps = 0.0
                basis = "unknown_dps_counted_as_zero"
                dps_as_of = "n/a"
                unknown_symbols.extend(symbols_by_ticker[ticker])
        else:
            dps_as_of = today_str()
        annual_div = round(qty * dps, 2)
        annual_locked += annual_div
        per_holding.append({
            "symbols": symbols_by_ticker[ticker],
            "ticker": ticker,
            "qty": qty,
            "annual_div_per_share": dps,
            "dps_basis": basis,
            "dps_as_of": dps_as_of,
            "annual_dividend": annual_div,
        })

    annual_locked = round(annual_locked, 2)
    monthly_locked = round(annual_locked / 12, 2)
    annual_projected = round(annual_locked + paper_div_locked_per_year, 2)
    monthly_projected = round(annual_projected / 12, 2)

    return {
        "definition": (
            "annual_dividend_locked = sum(qty x last-known annual dividend "
            "per share) over REAL stock holdings in portfolio_config.json. "
            "monthly_locked_realistic = annual_dividend_locked / 12. "
            "monthly_projected adds dividends from PAPER recycle plans "
            "(Rule #57: paper-only, no real money deployed)."
        ),
        "as_of": today_str(),
        "holdings_as_of": holdings_as_of,
        "annual_dividend_locked": annual_locked,
        "monthly_locked_realistic": monthly_locked,
        "paper_div_locked_per_year": round(paper_div_locked_per_year, 2),
        "annual_projected": annual_projected,
        "monthly_projected": monthly_projected,
        "dps_sources_note": (
            "Per-share dividend = yfinance trailing-365-day payout sum "
            "(basis=yfinance_ttm_365d, live-verified, as-of date shown). "
            "If yfinance failed: hardcoded FY25 figure marked "
            "basis=static_estimate. Unverifiable holdings count as Rs 0."
        ),
        "per_holding": per_holding,
        "excluded": {
            "mutual_funds": "growth plans - no cash dividend payout",
            "us_stocks": "no per-holding detail in portfolio_config.json",
            "unknown_dps_symbols": sorted(set(unknown_symbols)),
        },
        "reconciliation_12jun2026_audit": {
            "issue": "two artifacts reported different unlabeled monthly-dividend KPIs",
            "goal_velocity_json_416_67": (
                "hardcoded CURRENT_ANNUAL_DIVIDEND "
                "('Rough estimate') / 12 in engines/monitoring/"
                "goal_velocity_tracker.py - not computed from holdings"
            ),
            "goal_progress_json_850": (
                "corpus x 6% TARGET yield / 12 in "
                "archive/goal_progress_tracker.py - projection assuming the "
                "whole corpus (incl. non-dividend MFs) yields 6%, NOT "
                "realized dividends"
            ),
            "canonical": (
                "Use monthly_locked_realistic (holdings-based, realized "
                "rates) and monthly_projected (labeled) from this section."
            ),
        },
    }


# ----- Source trade scanning ----------------------------------------------
def normalize_trade(raw, source_file):
    """
    Normalize a trade record from any of the 3 source file shapes into a
    canonical dict so the rest of the pipeline doesn't care about the schema.
    """
    try:
        symbol = raw.get("symbol") or raw.get("ticker") or raw.get("stock")
        if not symbol:
            return None

        entry = raw.get("entry_price") or raw.get("entry") or raw.get("buy_price")
        target = (
            raw.get("target_price")
            or raw.get("target")
            or raw.get("exit_price")
            or raw.get("sell_price")
        )
        shares = (
            raw.get("shares")
            or raw.get("qty")
            or raw.get("quantity")
            or raw.get("units")
            or 1
        )
        outcome = (raw.get("outcome") or raw.get("status") or "").upper()
        pnl = raw.get("pnl") or raw.get("profit") or raw.get("realized_pnl")

        # Build a stable trade ID for dedup
        date_field = (
            raw.get("date_placed")
            or raw.get("entry_time")
            or raw.get("entry_session")
            or raw.get("date")
            or "unknown"
        )
        tf = raw.get("tf") or raw.get("timeframe") or "NA"
        trade_id = f"{symbol}|{date_field}|{tf}|{source_file.name}"

        recycle_status = (raw.get("recycle_status") or "PENDING").upper()

        return {
            "trade_id": trade_id,
            "symbol": symbol,
            "entry_price": float(entry) if entry is not None else None,
            "target_price": float(target) if target is not None else None,
            "shares": int(shares) if shares else 1,
            "outcome": outcome,
            "pnl": float(pnl) if pnl is not None else None,
            "date_placed": str(date_field),
            "tf": str(tf),
            "source_file": source_file.name,
            "recycle_status": recycle_status,
            "_raw_ref": raw,  # mutate this in-place to mark DONE
        }
    except Exception as e:
        log.debug(f"normalize_trade failed: {e}")
        return None


def scan_source_files():
    """Walk all source files and return (normalized_trades, loaded_sources).

    loaded_sources maps each source Path -> the parsed JSON object the trades
    came from. The SAME objects back each trade's _raw_ref dict, so in-memory
    recycle_status mutations can actually be persisted in step 6.
    (Step 6 must not RE-load each file from disk after mutating these in-memory
    copies, or 'PLANNED' never reaches the files.)
    """
    all_trades = []
    loaded_sources = {}
    for src in SOURCE_FILES:
        if not src.exists():
            log.info(f"Source missing (ok): {src.name}")
            continue
        data = safe_load_json(src, None)
        if data is None:
            continue
        loaded_sources[src] = data
        raw_trades = []
        if isinstance(data, dict):
            # Accepted dict keys: 'trades' (mass/today files) and 'all_trades'
            # (multi_tf_paper_trades.json — was invisible before 12-Jun fix).
            raw_trades = data.get("trades") or data.get("all_trades") or []
        elif isinstance(data, list):
            raw_trades = data

        log.info(f"Scanned {src.name}: {len(raw_trades)} trades")
        for rt in raw_trades:
            if not isinstance(rt, dict):
                continue
            nt = normalize_trade(rt, src)
            if nt:
                all_trades.append(nt)
    return all_trades, loaded_sources


def filter_profit_trades(trades):
    """Keep only HIT trades that have not been recycled yet."""
    out = []
    for t in trades:
        outcome = t.get("outcome", "")
        # Match if outcome is a winning state OR pnl > 0
        is_hit = outcome in HIT_OUTCOMES
        if not is_hit and t.get("pnl") is not None and t["pnl"] > 0:
            is_hit = True

        if is_hit and t.get("recycle_status") != "DONE":
            # Need entry, target, shares to calculate profit
            if t.get("entry_price") and t.get("target_price") and t.get("shares"):
                out.append(t)
    return out


def calc_profit_rs(trade):
    """Calculate booked profit in Rs (clamp to >= 0)."""
    if trade.get("pnl") is not None and trade["pnl"] > 0:
        return round(float(trade["pnl"]), 2)
    profit = (trade["target_price"] - trade["entry_price"]) * trade["shares"]
    return round(max(profit, 0.0), 2)


# ----- Recycle planning ---------------------------------------------------
def pick_recycle_target(profit_rs):
    """
    Pick best dividend stock to recycle Rs profit into.
    Returns (target, enriched) where target is None when NOTHING could be priced.
    Strategy:
      1. Get live price for all 4 (priority order: REC > COALINDIA > PFC > NTPC).
      2. Discard any candidate WITHOUT a verified live price (M5: unverifiable is
         not the same as expensive - it must not compete on price at all).
      3. From those affordable (price <= profit), pick LOWEST PRICED
         (gets max shares for the money).
      4. If nothing affordable (profit < cheapest), pick cheapest anyway
         and report shares = 0 (accumulate until next recycle).
      5. If NO candidate has a verified price, return (None, enriched) - the caller
         emits no plan rather than planning off a stale number.
    """
    enriched = []
    for div in DIVIDEND_UNIVERSE:
        price = get_live_price(div["ticker"])
        enriched.append({
            **div,
            "current_price": price,
            "price_source": "live_verified" if price is not None else "unavailable",
            "shares_buyable": int(profit_rs // price) if price else 0,
        })

    priced = [d for d in enriched if d["current_price"] is not None]
    if not priced:
        return None, enriched

    affordable = [d for d in priced if d["shares_buyable"] >= 1]
    if affordable:
        # Lowest price among affordable = most shares for money
        affordable.sort(key=lambda d: d["current_price"])
        return affordable[0], enriched

    # Nothing affordable - pick cheapest PRICED option (shares=0, accumulate)
    priced.sort(key=lambda d: d["current_price"])
    return priced[0], enriched


def build_recycle_plan(trade, profit_rs):
    """Build a recycle plan dict for one profitable trade, or None if unpriceable.

    None means: not one dividend stock had a verifiable live price this run. The
    trade is then left PENDING and retried next run - it is never planned against a
    hardcoded price, and never marked as handled.
    """
    target, all_options = pick_recycle_target(profit_rs)
    if target is None:
        log.warning(f"  NO PLAN for {trade['symbol']}: no verified price for any of "
                    f"{[d['symbol'] for d in DIVIDEND_UNIVERSE]} - trade stays PENDING")
        return None
    shares = int(profit_rs // target["current_price"]) if target["current_price"] > 0 else 0
    annual_div_locked = round(shares * target["annual_div"], 2)
    cash_used = round(shares * target["current_price"], 2)
    cash_leftover = round(profit_rs - cash_used, 2)

    plan = {
        "timestamp": now_ts(),
        "date": today_str(),
        "source_trade": {
            "symbol": trade["symbol"],
            "tf": trade["tf"],
            "date_placed": trade["date_placed"],
            "source_file": trade["source_file"],
            "entry": trade["entry_price"],
            "target": trade["target_price"],
            "shares": trade["shares"],
        },
        "profit_rs": profit_rs,
        "recycle_into": target["symbol"],
        "recycle_ticker": target["ticker"],
        "recycle_price": round(target["current_price"], 2),
        "recycle_shares": shares,
        "cash_used": cash_used,
        "cash_leftover": cash_leftover,
        "yield_pct": target["yield_pct"],
        "annual_div_per_share": target["annual_div"],
        "dividend_locked_per_year": annual_div_locked,
        "options_considered": [
            {
                "symbol": o["symbol"],
                # null (not a stale number) when the price could not be verified
                "price": round(o["current_price"], 2) if o["current_price"] is not None else None,
                "price_source": o["price_source"],
                "yield_pct": o["yield_pct"],
                "shares_buyable": o["shares_buyable"],
            }
            for o in all_options
        ],
    }
    return plan


# ----- Telegram message generator -----------------------------------------
def build_telegram_message(plan):
    src = plan["source_trade"]
    lines = [
        "PAPER PROFIT -> WHAT IT COULD EARN AS DIVIDEND",
        "=" * 38,
        f"Source: {src['symbol']} ({src['tf']}) closed with Rs {plan['profit_rs']:.2f}",
        f"Example: that amount equals {plan['recycle_shares']} {plan['recycle_into']} at Rs {plan['recycle_price']:.2f}",
        f"Amount: Rs {plan['cash_used']:.2f}  |  Left over: Rs {plan['cash_leftover']:.2f}",
        f"At last year's dividend that is Rs {plan['dividend_locked_per_year']:.2f} a year ({plan['yield_pct']:.2f}%)",
        "",
        "The example takes whichever of REC, COALINDIA, PFC and NTPC gives the most shares.",
        "Dividends can be cut. This is arithmetic, not a suggestion to invest.",
        f"Date: {plan['date']}",
    ]
    return "\n".join(lines)


# ----- Main pipeline ------------------------------------------------------
def run_pipeline():
    log.info("=" * 60)
    log.info("PROFIT-TO-DIVIDEND PIPELINE - START")
    log.info("=" * 60)

    # 1. Scan all source files (keep parsed objects for the step-6 write-back)
    all_trades, loaded_sources = scan_source_files()
    log.info(f"Total trades scanned: {len(all_trades)}")

    # 2. Filter to recyclable profit trades
    profit_trades = filter_profit_trades(all_trades)
    log.info(f"Recyclable profit trades (HIT, not yet recycled): {len(profit_trades)}")

    # 3. Load existing log
    log_data = safe_load_json(LOG_FILE, {"events": []})
    if "events" not in log_data:
        log_data["events"] = []
    existing_trade_ids = {e.get("source_trade_id") for e in log_data["events"]}

    # 4. Build recycle plans for new profit trades
    new_plans = []
    skipped_no_verified_price = 0  # M5: profits we refused to plan on a stale price
    changed_source_names = set()  # source files whose recycle_status we mutated
    for trade in profit_trades:
        # Skip if we've already planned this trade (dedup by source_trade_id)
        if trade["trade_id"] in existing_trade_ids:
            # Already in the log from an earlier run, but the historic step-6
            # no-op never persisted the marker — heal the source file now.
            # No new plan is created (dedup behavior unchanged).
            if trade.get("recycle_status") != "PLANNED":
                try:
                    trade["_raw_ref"]["recycle_status"] = "PLANNED"
                    changed_source_names.add(trade["source_file"])
                except Exception:
                    pass
            continue
        profit_rs = calc_profit_rs(trade)
        if profit_rs <= 0:
            log.info(f"  Skip {trade['symbol']}: profit Rs {profit_rs:.2f}")
            continue
        plan = build_recycle_plan(trade, profit_rs)
        if plan is None:
            # M5: no verified dividend-stock price this run. Leave the trade PENDING
            # (NOT marked PLANNED) so the next run retries it. Emitting a plan off a
            # hardcoded price would lock a wrong share count and a wrong
            # "dividend locked forever" figure into the append-only audit log.
            skipped_no_verified_price += 1
            continue
        plan["source_trade_id"] = trade["trade_id"]
        plan["telegram_message"] = build_telegram_message(plan)
        new_plans.append(plan)

        # Mark original trade in-memory as PLANNED (persisted in step 6)
        try:
            trade["_raw_ref"]["recycle_status"] = "PLANNED"
            changed_source_names.add(trade["source_file"])
        except Exception:
            pass

        log.info(
            f"  PLAN: {trade['symbol']} profit Rs {profit_rs:.2f} -> "
            f"{plan['recycle_shares']}x {plan['recycle_into']} "
            f"@ Rs {plan['recycle_price']:.2f} "
            f"locks Rs {plan['dividend_locked_per_year']:.2f}/yr"
        )

    # 5. Append new plans to log and persist
    log_data["events"].extend(new_plans)
    log_data["last_run"] = now_ts()
    log_data["total_events"] = len(log_data["events"])
    safe_save_json(LOG_FILE, log_data)
    log.info(f"Appended {len(new_plans)} new plans to {LOG_FILE.name}")

    # 6. Persist recycle_status back to the source files (atomic tmp + os.replace).
    #    FIXED 12 Jun 2026 (pre-existing no-op): this step used to RE-load each
    #    file from disk AFTER mutating only the in-memory copies, so the freshly
    #    loaded dicts never contained 'PLANNED' and nothing was ever saved.
    #    We now write back the SAME parsed objects (loaded_sources) that carry
    #    the _raw_ref mutations — and only for files actually changed this run.
    for src, data in loaded_sources.items():
        if src.name not in changed_source_names:
            continue
        if atomic_save_json(src, data):
            log.info(f"Persisted recycle_status to {src.name}")
        else:
            log.warning(f"Source-file write-back FAILED for {src.name}")

    # 7. Aggregate cumulative PAPER stats from ALL log events (Rule #57)
    total_profit_recycled = round(sum(e.get("profit_rs", 0) for e in log_data["events"]), 2)
    paper_div_locked_yr = round(sum(e.get("dividend_locked_per_year", 0) for e in log_data["events"]), 2)
    paper_div_locked_mo = round(paper_div_locked_yr / 12, 2)

    # Recycle breakdown by stock
    breakdown = {}
    for e in log_data["events"]:
        sym = e.get("recycle_into", "UNKNOWN")
        b = breakdown.setdefault(sym, {"shares": 0, "cash_used": 0.0, "div_locked_yr": 0.0})
        b["shares"] += e.get("recycle_shares", 0)
        b["cash_used"] = round(b["cash_used"] + e.get("cash_used", 0), 2)
        b["div_locked_yr"] = round(b["div_locked_yr"] + e.get("dividend_locked_per_year", 0), 2)

    # 8. CANONICAL goal KPI from real holdings (single source of truth)
    kpi = compute_canonical_dividend_kpi(paper_div_locked_per_year=paper_div_locked_yr)
    progress_pct_realistic = round((kpi["annual_dividend_locked"] / DIVIDEND_GOAL_PER_YEAR) * 100, 4) if DIVIDEND_GOAL_PER_YEAR else 0
    progress_pct_projected = round((kpi["annual_projected"] / DIVIDEND_GOAL_PER_YEAR) * 100, 4) if DIVIDEND_GOAL_PER_YEAR else 0

    status = {
        "snapshot_timestamp": now_ts(),
        "snapshot_date": today_str(),
        "pipeline_version": "1.2",  # 1.2 = step-6 write-back actually persists (atomic)
        "totals": {
            "total_events": len(log_data["events"]),
            "new_events_this_run": len(new_plans),
            "skipped_no_verified_price": skipped_no_verified_price,
            "total_profit_recycled_lifetime_paper": total_profit_recycled,
            "paper_dividend_locked_per_year": paper_div_locked_yr,
            "paper_monthly_dividend": paper_div_locked_mo,
            "_note": "PAPER trades only (Rule #57) - no real money deployed, not realized dividends",
            "_skipped_note": (
                "skipped_no_verified_price = profitable trades left PENDING because NO "
                "dividend stock had a verifiable live price this run (M5). They are "
                "retried next run - never planned against a stale hardcoded price."
            ),
        },
        "goal_kpis": {
            "goal_per_month": DIVIDEND_GOAL_PER_MONTH,
            "goal_per_year": DIVIDEND_GOAL_PER_YEAR,
            "annual_dividend_locked": kpi["annual_dividend_locked"],
            "monthly_locked_realistic": kpi["monthly_locked_realistic"],
            "annual_projected": kpi["annual_projected"],
            "monthly_projected": kpi["monthly_projected"],
            "progress_pct_realistic": progress_pct_realistic,
            "progress_pct_projected": progress_pct_projected,
            "shortfall_per_month_realistic": round(max(DIVIDEND_GOAL_PER_MONTH - kpi["monthly_locked_realistic"], 0), 2),
            "note": (
                "monthly_locked_realistic = real holdings only (see "
                "canonical_dividend_kpi for per-holding math + DPS sources). "
                "monthly_projected = + paper recycle plans (Rule #57). "
                "Old unlabeled 'current_per_month' key removed 12-Jun-2026."
            ),
        },
        "canonical_dividend_kpi": kpi,
        "breakdown_by_dividend_stock": breakdown,
        "latest_plans": new_plans[-5:] if new_plans else [],
    }
    safe_save_json(STATUS_FILE, status)
    log.info(f"Status snapshot saved to {STATUS_FILE.name}")

    # 9. Summary
    log.info("-" * 60)
    log.info("SUMMARY")
    log.info(f"  New recycle plans this run     : {len(new_plans)}")
    log.info(f"  Skipped (no verified price)    : {skipped_no_verified_price}")
    log.info(f"  Total lifetime events          : {len(log_data['events'])}")
    log.info(f"  Paper profit recycled          : Rs {total_profit_recycled:,.2f}")
    log.info(f"  Paper dividend locked/yr       : Rs {paper_div_locked_yr:,.2f}")
    log.info(f"  CANONICAL annual div locked    : Rs {kpi['annual_dividend_locked']:,.2f}")
    log.info(f"  Monthly locked (realistic)     : Rs {kpi['monthly_locked_realistic']:,.2f}")
    log.info(f"  Monthly projected (+paper)     : Rs {kpi['monthly_projected']:,.2f}")
    log.info(f"  Goal progress (realistic)      : {progress_pct_realistic:.4f}% of Rs 25,000/mo")
    log.info("=" * 60)

    return {
        "ok": True,
        "new_plans": len(new_plans),
        "skipped_no_verified_price": skipped_no_verified_price,
        "total_events": len(log_data["events"]),
        "total_profit_recycled_paper": total_profit_recycled,
        "paper_div_locked_yr": paper_div_locked_yr,
        "annual_dividend_locked": kpi["annual_dividend_locked"],
        "monthly_locked_realistic": kpi["monthly_locked_realistic"],
        "monthly_projected": kpi["monthly_projected"],
        "goal_progress_pct_realistic": progress_pct_realistic,
    }


def main():
    try:
        result = run_pipeline()
        return result
    except Exception as e:
        log.error(f"PIPELINE FAILED: {e}")
        log.error(traceback.format_exc())
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":
    out = main()
    print("\nFINAL RESULT:")
    print(json.dumps(out, indent=2, default=str))
