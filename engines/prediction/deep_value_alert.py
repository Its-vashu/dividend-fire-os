"""
DEEP-VALUE SCREEN: lists the stocks that match a fixed price filter. The share count is
worked out for a separate fund (default Rs 25,000, configurable).

WHAT IT DOES:
  Scans a broad list of stocks and marks one as a match ONLY when it is BOTH
    (a) deeply OFF its 52-week high  (<= -20%, i.e. genuinely beaten down, NOT at peak), AND
    (b) at/below its 200-day MA       (pct_vs_200ma <= +8%, i.e. not extended above trend),
  then attaches the dip-hold BASE RATE measured in this repo for sorting. That rate is NOT
  an edge: buying a dip and holding to +3% was FALSIFIED on 26-Jun-2026 — a matched
  random entry beats it (`dip_steelman.json`, trade-level n=1382, p=0.0;
  `dip_clusterrobust.json`, stock-level clustering-robust, random beat dip in 45 of 47
  stocks, p=0.0; see docs/DIP_HOLD_GENERALIZATION.md). The raw numbers still stand as a
  MEASURED base rate (dip_hold_oos.json: 89.4% recent-half win, net +0.69%/trade after
  0.66% cost, ~11-14 sessions) — they just are not evidence of a timing edge, since a
  random entry does as well or better. The base rate was measured ONLY on a 20-name
  whitelist, so:
    - name on that list -> internal tier "BUY"   (shown as "matches the filter")
    - any other name    -> internal tier "WATCH" (shown as "matches, not on the list")
  The percentage kept per row is only used for sorting and is never shown to the user.

  This is a price filter. It is NOT advice, NOT a price prediction and NOT a guarantee. Every
  price is live yfinance (Rule #1). Holdings/share-counts = broker authority, not
  yfinance (Rule #66). PAPER-ONLY until 60%+ on 30+ resolved LIVE signals (Rule #57).
  This engine NEVER places an order.

REUSES (one source of truth):
  - comprehensive_universe.get_quality_subset()  -> the broad scan list
  - dip_hold_scanner.UNIVERSE                     -> the 20-name measured-base-rate BUY whitelist
  - outputs/reports/dip_hold_oos.json             -> the base-rate artifact (never hardcoded)
  - shared.watchlist_store.suggested_qty          -> round-down fund -> qty (Rule #23)
  - calibration math (Wilson LB / anchor / honesty guard) mirrors
    phased_conviction_engine.py (replicated here as small pure fns for testability).
"""
from __future__ import annotations

import os
import sys
import json
import copy
import re
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.market_data import fetch_history

# --- reuse the 20-name list the dip test was run on ------------------------------
try:
    from engines.prediction.dip_hold_scanner import UNIVERSE as _WL
    QUALITY_WHITELIST = set(_WL)
except Exception:  # pragma: no cover - defensive fallback keeps the engine runnable
    QUALITY_WHITELIST = {
        "COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
        "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
        "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET",
    }

# --- reuse the round-down fund->qty helper (Rule #23) ---------------------------
try:
    from shared.watchlist_store import suggested_qty
except Exception:  # pragma: no cover
    def suggested_qty(buy_amount, cmp):
        try:
            if buy_amount and cmp and float(cmp) > 0:
                return int(float(buy_amount) // float(cmp))
        except (TypeError, ValueError):
            pass
        return 0

OOS_REPORT = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")

# ----------------------------------------------------------------- constants
EMERGENCY_FUND = 25000          # default size of the deep-dip fund (configurable)
DEEP_DIP_THRESHOLD = -20.0      # <= -20% off the 52-week high = deeply beaten down
NEAR_200MA_BAND = 8.0           # cmp must be <= +8% vs 200MA (NOT extended above = not at peak)
PRIMARY_TARGET_PCT = 3.0        # most-robust dip-hold BASE-RATE target (drift, NOT an edge — random
                               # beats dip OOS, docs/DIP_HOLD_GENERALIZATION.md)
SECONDARY_TARGET_PCT = 5.0
COST_PCT = 0.66                 # round-trip transaction cost (so we show NET, not gross)
HONEST_CEILING = 0.90           # best MEASURED recent-half base rate (drift) — hard cap, never 100%
ANCHOR_PSEUDO_TRADES = 10       # K: setup-base pseudo-trades blended into per-stock anchor
UNPROVEN_ANCHOR = 0.62          # non-whitelist generic dip-hold tendency (NOT the proven rate)
PENNY_FLOOR = 50.0              # no BUY below this (penny/operator risk, Rule #5)
MIN_BARS = 230                  # need a real 200-DMA + 52w high + a few backtest trades
FALLING_KNIFE_FLOOR = -25.0     # > this far below the 200-DMA = falling knife (flag, high risk)
SETUP_BASE_RATE = {3.0: 0.894, 5.0: 0.845, 8.0: 0.775}   # recent-half fallbacks

FORBIDDEN_TOKENS = ["100%", "guaranteed", "sure shot", "sure-shot",
                    "no loss", "never loss", "certain"]


# ----------------------------------------------------------------- base rate
def _setup_base_rate(target_pct: float = PRIMARY_TARGET_PCT, oos_path: str = OOS_REPORT) -> float:
    """Recent-half (second_half) win rate per target from the OOS artifact
    (3.0 -> 0.894). The artifact is the source of truth — never hardcode (Rule #65).
    Clamped to [0.50, HONEST_CEILING]."""
    try:
        d = json.load(open(oos_path, encoding="utf-8"))
        for r in d.get("results", []):
            if abs(float(r.get("target_pct", 0)) - target_pct) < 0.01:
                sh = (r.get("second_half") or {}).get("win_rate_pct")
                if sh:
                    return max(0.50, min(HONEST_CEILING, float(sh) / 100.0))
    except Exception:
        pass
    return SETUP_BASE_RATE.get(target_pct, 0.85)


# ----------------------------------------------------------------- pure math
def _wilson_lb_pct(wins: int, trades: int, z: float = 1.96) -> float:
    """Wilson 95% lower bound of the true win-rate (0-100). 8/8 ranks BELOW 80/88,
    so a tiny perfect sample can't outrank a big honest one. (Replicates
    phased_conviction_engine._wilson_lb_pct.)"""
    if trades <= 0:
        return 0.0
    p = wins / trades
    centre = p + z * z / (2 * trades)
    margin = z * ((p * (1 - p) + z * z / (4 * trades)) / trades) ** 0.5
    lb = (centre - margin) / (1 + z * z / trades)
    return round(max(0.0, min(100.0, lb * 100)), 1)


def _edge_anchor_pct(wins: int, trades: int, setup_base_pct: float) -> float:
    """Per-stock conviction anchor: blend the Wilson LB toward the validated
    setup base rate with K pseudo-trades. anchor = (n*WilsonLB + K*base)/(n+K)."""
    n = max(0, int(trades))
    if n + ANCHOR_PSEUDO_TRADES <= 0:
        return 0.0
    wlb = _wilson_lb_pct(wins, n)
    return round((n * wlb + ANCHOR_PSEUDO_TRADES * setup_base_pct)
                 / (n + ANCHOR_PSEUDO_TRADES), 1)


def net_after_cost_pct(target_pct: float, cost_pct: float = COST_PCT) -> float:
    """Gross target minus round-trip cost — so the thin recent edge is never shown
    gross (+3% gross -> +2.34% net)."""
    return round(target_pct - cost_pct, 3)


def qty_for_fund(fund: float, cmp: float) -> tuple[int, float]:
    """Round-DOWN shares for a rupee fund at price cmp (Rule #23). (0, 0.0) if a
    single share costs more than the fund."""
    shares = suggested_qty(fund, cmp)
    return shares, (round(shares * float(cmp), 2) if shares else 0.0)


# ----------------------------------------------------------------- metrics + filters
def compute_metrics(close, high) -> dict:
    """PURE, network-free. Price metrics from close/high arrays."""
    close = np.asarray(close, dtype=float)
    high = np.asarray(high, dtype=float)
    cmp_ = float(close[-1])
    high20 = float(np.max(high[-21:-1])) if len(high) >= 21 else float(np.max(high))
    ma200 = float(np.mean(close[-200:])) if len(close) >= 200 else float(np.mean(close))
    ma50 = float(np.mean(close[-50:])) if len(close) >= 50 else float(np.mean(close))
    hwin = high[-252:] if len(high) >= 252 else high
    high_52w = float(np.max(hwin))
    prev_close = float(close[-2]) if len(close) >= 2 else cmp_
    return {
        "cmp": round(cmp_, 2),
        "high20": round(high20, 2),
        "ma200": round(ma200, 2),
        "ma50": round(ma50, 2),
        "high_52w": round(high_52w, 2),
        "pct_below_52w_high": round((cmp_ / high_52w - 1) * 100, 2) if high_52w else 0.0,
        "dip_from_20d_high_pct": round((cmp_ / high20 - 1) * 100, 2) if high20 else 0.0,
        "above_200ma": bool(cmp_ > ma200),
        "pct_vs_200ma": round((cmp_ / ma200 - 1) * 100, 2) if ma200 else 0.0,
        "day_change_pct": round((cmp_ / prev_close - 1) * 100, 2) if prev_close else 0.0,
    }


def is_deep_value(m: dict, deep_dip: float = DEEP_DIP_THRESHOLD,
                  near_band: float = NEAR_200MA_BAND) -> bool:
    """PURE. Deeply off the 52w high AND not extended above the 200-DMA (= not at
    peak). The 'best-buy-now' core filter."""
    return m["pct_below_52w_high"] <= deep_dip and m["pct_vs_200ma"] <= near_band


def quality_gate(symbol: str, div_payer: bool,
                 whitelist: set = QUALITY_WHITELIST) -> tuple[bool, bool, str]:
    """PURE. (passes_gate, validated, reason). validated = name is on the 20-name list
    the dip test was run on. Other dividend payers go to the second table. Raw yfinance
    ROE and debt figures are not trusted (Rule #66)."""
    if symbol in whitelist:
        return True, True, "on the 20-name list"
    if div_payer:
        return True, False, "pays a dividend, not on the 20-name list"
    return False, False, "not whitelist, not a dividend payer"


def yield_trap_veto(div_yield, ret_1y_pct) -> tuple[bool, str]:
    """PURE. Classic yield trap = very high yield while the price has collapsed
    (Rule #5). (vetoed, reason)."""
    if (div_yield is not None and ret_1y_pct is not None
            and div_yield > 10 and ret_1y_pct < -30):
        return True, "yield trap (yield>10% + 1y<-30%)"
    return False, "ok"


def conviction_for(symbol: str, edge: dict, setup_base_pct: float,
                   whitelist: set = QUALITY_WHITELIST, above_200ma: bool = True) -> dict:
    """PURE. The dip-hold +3% BASE RATE (a measured win-rate that is DRIFT + survivorship,
    NOT a proven mean-reversion edge — random entry beats dip OOS, docs/DIP_HOLD_GENERALIZATION.md)
    was measured ONLY on quality whitelist names ENTERED ABOVE their 200-DMA. So the (drift)
    base-rate anchor is lent ONLY to a whitelist name CURRENTLY above its 200-DMA ("validated"
    setup = the measured-base-rate setup, NOT an alpha claim): per-stock Wilson-LB blended toward
    the base rate, floored 50, capped at 90%. A whitelist name BELOW its 200-DMA is a deep-VALUE /
    mean-reversion bet — a different, unmeasured setup — so it gets the conservative UNPROVEN_ANCHOR
    (62), same as any non-whitelist name (Rule #65: never lend the measured base rate to an
    unmeasured setup). Never 100%. The higher anchor reflects DRIFT, not a timing edge."""
    edge = edge or {}
    wins = int(edge.get("wins", 0) or 0)
    trades = int(edge.get("trades", 0) or 0)
    if symbol in whitelist and above_200ma:
        anchor = (_edge_anchor_pct(wins, trades, setup_base_pct * 100)
                  if trades > 0 else setup_base_pct * 100)
        conv = max(50.0, min(HONEST_CEILING * 100, anchor))
        return {"conviction_pct": round(conv, 1), "validated": True,
                "wilson_lb": (_wilson_lb_pct(wins, trades) if trades > 0 else None),
                "win_rate": edge.get("win_rate", 0.0), "trades": trades}
    return {"conviction_pct": round(UNPROVEN_ANCHOR * 100, 1), "validated": False,
            "wilson_lb": None, "win_rate": edge.get("win_rate", 0.0), "trades": trades}


def rank_opportunities(rows: list) -> list:
    """PURE. Validated(whitelist) first, then deepest discount (most negative
    pct_below_52w_high), tie-break higher conviction then higher yield."""
    return sorted(rows, key=lambda r: (
        not r.get("validated", False),
        r.get("pct_below_52w_high", 0.0),
        -r.get("conviction_pct", 0.0),
        -(r.get("div_yield") or 0.0),
    ))


# ----------------------------------------------------------------- backtest (local, faithful to edge_finder)
def backtest_dip_hold(close, high, vol=None, target_pct: float = PRIMARY_TARGET_PCT,
                      max_hold_bars: int = 125, dip_min: float = -15.0,
                      dip_max: float = -3.0) -> dict:
    """PURE, array-based, non-overlapping dip+hold backtest. Mirrors
    engines/validation/edge_finder.backtest_dip_hold (close-based 30-high, >200MA,
    optional volume confirm), but in trading-day units (~125 bars ~= 180 calendar)
    so it needs no DatetimeIndex and is unit-testable. WIN = high reaches
    entry*(1+target%) within the window, else LOSS at window end."""
    close = np.asarray(close, dtype=float)
    high = np.asarray(high, dtype=float)
    n = len(close)
    if n < MIN_BARS:
        return {"trades": 0, "wins": 0, "win_rate": 0.0, "avg_bars_to_win": 0}
    trades = wins = 0
    win_bars = []
    i = 200
    while i < n - 1:
        ma200 = float(np.mean(close[i - 200:i]))
        high30 = float(np.max(close[i - 29:i + 1])) if i >= 29 else np.nan
        price = float(close[i])
        if np.isnan(ma200) or np.isnan(high30):
            i += 1
            continue
        dip = (price / high30 - 1) * 100
        vol_ok = True
        if vol is not None:
            v = np.asarray(vol, dtype=float)
            vol20 = float(np.mean(v[i - 20:i])) if i >= 20 else np.nan
            vol_ok = (not np.isnan(vol20)) and v[i] > vol20
        if not (price > ma200 and dip_min <= dip <= dip_max and vol_ok):
            i += 1
            continue
        target = price * (1 + target_pct / 100.0)
        exit_i, outcome = None, None
        for j in range(i + 1, min(n, i + 1 + max_hold_bars)):
            if high[j] >= target:
                exit_i, outcome = j, "WIN"
                break
        if exit_i is None:
            if i + 1 + max_hold_bars <= n:
                exit_i, outcome = i + max_hold_bars, "LOSS"   # timed out
            else:
                break  # ran out of future data
        trades += 1
        if outcome == "WIN":
            wins += 1
            win_bars.append(exit_i - i)
        i = exit_i + 1
    return {"trades": trades, "wins": wins,
            "win_rate": round(wins / trades * 100, 1) if trades else 0.0,
            "avg_bars_to_win": int(round(float(np.mean(win_bars)))) if win_bars else 0}


# ----------------------------------------------------------------- per-stock build
def build_row(symbol: str, close, high, vol, div_last_year: float, fund: float,
              setup_base_pct: float, whitelist: set = QUALITY_WHITELIST):
    """PURE given arrays. Returns an enriched row, the sentinel {'_vetoed':...}, or
    None if it fails the deep-value / quality / penny filter (Rule #30: no row on
    non-qualifying data)."""
    if len(close) < MIN_BARS:
        return None
    m = compute_metrics(close, high)
    if m["cmp"] < PENNY_FLOOR:
        return None
    if not is_deep_value(m):
        return None
    div_yield = round(div_last_year / m["cmp"] * 100, 2) if (div_last_year and m["cmp"]) else 0.0
    div_payer = div_last_year > 0
    passes, quality_name, reason = quality_gate(symbol, div_payer, whitelist)
    if not passes:
        return None
    ret_1y = round((m["cmp"] / float(close[-252]) - 1) * 100, 1) if len(close) >= 252 else None
    vetoed, vreason = yield_trap_veto(div_yield, ret_1y)
    if vetoed:
        return {"_vetoed": True, "symbol": symbol, "reason": vreason}
    above200 = m["above_200ma"]
    falling_knife = m["pct_vs_200ma"] < FALLING_KNIFE_FLOOR
    edge = backtest_dip_hold(close, high, vol)
    conv = conviction_for(symbol, edge, setup_base_pct, whitelist, above_200ma=above200)
    validated_setup = conv["validated"]          # on the list AND above the 200-DMA
    shares, cost = qty_for_fund(fund, m["cmp"])
    affordable = shares >= 1
    min_cost = round(m["cmp"], 2)                 # cost of a single share
    # transparency trail (what was checked, and what was not)
    checks = [
        f"last price Rs {m['cmp']} (yfinance)",
        f"{abs(m['pct_below_52w_high'])}% below its 52-week high (filter: {abs(DEEP_DIP_THRESHOLD):g}% or more)",
        (f"{abs(m['pct_vs_200ma'])}% {'above' if above200 else 'below'} its 200-day average "
         f"(filter: at most {NEAR_200MA_BAND:g}% above)"),
        ("on the 20-name list" if quality_name else "not on the 20-name list"),
        (f"more than {abs(FALLING_KNIFE_FLOOR):g}% below its 200-day average: high risk" if falling_knife
         else "not a yield trap (yield above 10% after a 30% fall)"),
        (f"dividend yield {div_yield}%" if div_yield else "no dividend yield in the data"),
    ]
    return {
        "symbol": symbol,
        "cmp": m["cmp"],
        "high_52w": m["high_52w"],
        "pct_below_52w_high": m["pct_below_52w_high"],
        "dip_from_20d_high_pct": m["dip_from_20d_high_pct"],
        "above_200ma": above200,
        "below_200ma": not above200,
        "pct_vs_200ma": m["pct_vs_200ma"],
        "day_change_pct": m["day_change_pct"],
        "div_yield": div_yield,
        "ret_1y_pct": ret_1y,
        "conviction_pct": conv["conviction_pct"],
        "validated": validated_setup,            # on the list AND above the 200-DMA; not a proven edge
        "quality_name": quality_name,            # on the 20-name list, whatever the trend
        "setup": ("far below its 52-week high, above its 200-day average" if validated_setup
                  else ("far below its 52-week high, below its 200-day average" if not above200
                        else "far below its 52-week high, near its 200-day average")),
        "falling_knife": falling_knife,
        "edge": {"win_rate": conv["win_rate"], "trades": conv["trades"],
                 "wilson_lb": conv["wilson_lb"]},
        "target_3pct": round(m["cmp"] * 1.03, 2),
        "target_5pct": round(m["cmp"] * 1.05, 2),
        "net_after_cost_pct": net_after_cost_pct(PRIMARY_TARGET_PCT),
        "shares_for_fund": shares,
        "cost_for_fund": cost,
        "min_cost_one_share": min_cost,
        "affordable": affordable,                # can the fund buy at least 1 share?
        "leftover": round(fund - cost, 2) if shares else round(fund, 2),
        "fund_use_pct": round(cost / fund * 100, 1) if (fund and shares) else 0.0,
        # high_price = only 1-2 (or ZERO -> unaffordable) buyable with the fund
        "high_price": bool(shares <= 2),
        "exit_rule": "test setting: a close below the 200-day average ends the trade",
        "tier": "BUY" if quality_name else "WATCH",
        "gate_reason": reason,
        "checks": checks,
    }


# ----------------------------------------------------------------- fund readiness
def fund_readiness(buy_now: list, fund: float) -> dict:
    """PURE. Says whether the fund covers one share of every match and how many shares it
    pays for — no future-dip-date prediction (Rule #65). one_each = one share of every
    opportunity; if that exceeds the fund, the gap is returned as a top-up."""
    if not buy_now:
        return {"opportunities": 0, "fund": round(fund, 2), "one_each_total": 0.0,
                "covers_all": True, "topup_suggested": 0.0,
                "note": "No stock on the list matches the filter today."}
    one_each = round(sum(float(r.get("cmp", 0)) for r in buy_now), 2)
    top = buy_now[0]
    covers_all = one_each <= fund
    topup = round(max(0.0, one_each - fund), 2)
    if covers_all:
        note = (f"one share of each of the {len(buy_now)} matches costs Rs {one_each:,.0f}; "
                f"the fund covers that.")
    else:
        note = f"one share of each of the {len(buy_now)} matches costs Rs {one_each:,.0f}"
    return {"opportunities": len(buy_now), "fund": round(fund, 2),
            "top_pick": top["symbol"], "top_pick_full_shares": top["shares_for_fund"],
            "top_pick_cost": top["cost_for_fund"], "one_each_total": one_each,
            "covers_all": covers_all, "topup_suggested": topup, "note": note}


def regime_readiness() -> dict:
    """Honest fund-readiness guidance from the CURRENT market regime — NOT a future
    date (Rule #65). A weak/below-200MA market makes deep dips MORE likely (keep the
    fund ready); a strong market means fewer deep dips. Reads market_regime.json."""
    reg = {}
    for rel in ("outputs/cache/market_regime.json", "outputs/market_regime.json",
                "market_regime.json"):
        p = os.path.join(_ROOT, rel)
        if os.path.exists(p):
            try:
                reg = json.load(open(p, encoding="utf-8")) or {}
                break
            except Exception:
                continue
    regime = str(reg.get("regime") or "UNKNOWN").upper()
    above = reg.get("above_200ma")
    if regime == "BEAR" or above is False:
        return {"regime": regime, "keep_ready": True,
                "note": f"Nifty is below its 200-day average ({regime}). In such phases more "
                        "stocks match this filter."}
    if regime == "BULL" or above is True:
        return {"regime": regime, "keep_ready": False,
                "note": f"Nifty is above its 200-day average ({regime}). In such phases few "
                        "stocks match this filter."}
    return {"regime": regime, "keep_ready": None,
            "note": "No market data today."}


# ----------------------------------------------------------------- accumulation window + fund sizing
def accumulation_verdict(regime: dict, valuation: dict, seasonality: dict, fund: float) -> dict:
    """PURE. Where the market stands against its own history (trend + valuation) and the
    share of the fund a fixed table assigns to that state. NEVER a future date (Rule #65;
    cycle/calendar timing is measured junk — Benner 33%, India ~79% of years up). It
    reports where we ARE (regime + valuation zone), not when the next dip will come."""
    reg = str((regime or {}).get("regime") or "UNKNOWN").upper()
    above200 = (regime or {}).get("above_200ma")
    val = (valuation or {}).get("reading") or {}
    zone = val.get("zone")                      # Cheap / Fair / Rich
    pct = val.get("percentile")
    pe = (valuation or {}).get("pe")
    weak = reg in ("BEAR", "CORRECTION") or above200 is False
    cheap = (zone == "Cheap") or (pct is not None and pct <= 35)
    rich = (zone == "Rich") or (pct is not None and pct >= 75)
    zbit = f", valuation {zone} (~{pct}th pct)" if zone else ""
    if weak and not rich:
        verdict, keep_pct = "FAVORABLE", 100
        note = (f"The market is weak ({reg}{zbit}). More stocks than usual match the filter, and "
                "prices can still fall further.")
    elif rich and not weak:
        verdict, keep_pct = "CAUTIOUS", 60
        note = (f"The market is dearer than in most past years ({zone}, ~{pct}th percentile). Few "
                "stocks match the filter.")
    else:
        verdict, keep_pct = "NEUTRAL", 80
        note = f"Mixed picture ({reg}{zbit})."
    return {
        "verdict": verdict, "regime": reg, "above_200ma": above200,
        "valuation_zone": zone, "valuation_percentile": pct, "nifty_pe": pe,
        "keep_ready_pct": keep_pct, "fund_keep_ready": round(fund * keep_pct / 100),
        "note": note,
        "calendar_truth": ("This describes today only. Nobody can name the day or year of the next fall; "
                           "the calendar and cycle theories tested here did no better than chance."),
    }


def accumulation_window(fund: float = EMERGENCY_FUND) -> dict:
    """Load the daily-refreshed regime + valuation + seasonality caches and compose the
    honest accumulation-window / fund-sizing verdict. Each input is optional (degrades)."""
    def _load(*rels):
        for rel in rels:
            p = os.path.join(_ROOT, rel)
            if os.path.exists(p):
                try:
                    return json.load(open(p, encoding="utf-8")) or {}
                except Exception:
                    continue
        return {}
    regime = _load("outputs/cache/market_regime.json", "outputs/market_regime.json", "market_regime.json")
    valuation = _load("outputs/cache/valuation.json", "outputs/reports/valuation.json")
    seasonality = _load("outputs/cache/seasonality.json", "outputs/reports/seasonality.json")
    return accumulation_verdict(regime, valuation, seasonality, fund)


# ----------------------------------------------------------------- honesty guard
def _assert_honest(out: dict) -> None:
    """Raise if any forbidden accuracy token leaks into a CLAIM field, or any row's
    conviction exceeds the honest ceiling. Declaration fields (disclaimer/honesty)
    are stripped first — they deliberately NAME the things we never claim."""
    safe = copy.deepcopy(out)
    for k in ("disclaimer", "honesty", "strategy", "base_rate_source"):
        safe.pop(k, None)
    blob = json.dumps(safe, default=str).lower()
    for tok in FORBIDDEN_TOKENS:
        # word-boundary match so a plain word like 'certain' does NOT fire on
        # 'uncertain'/'certainty'; tokens ending in non-word chars ('100%') match raw.
        pat = r"\b" + re.escape(tok) + (r"\b" if tok[-1:].isalnum() else "")
        if re.search(pat, blob):
            raise AssertionError(f"forbidden token leaked into output: {tok!r}")
    for r in (out.get("buy_now", []) + out.get("watch", [])):
        if isinstance(r, dict):
            assert r.get("conviction_pct", 0) <= HONEST_CEILING * 100 + 0.01, \
                "conviction exceeded honest ceiling"


# ----------------------------------------------------------------- universe + scan
def _load_universe() -> list:
    """Broad quality scan list = comprehensive_universe.get_quality_subset() UNION
    the validated whitelist. The union matters: several BUY-eligible whitelist names
    (HAL, BEL, PFC, RECLTD, PETRONET) live in the DEFENSE/PSU buckets, NOT the cap
    buckets the quality subset draws from — so without the union the scan would miss
    its own validated names. Always falls back to at least the whitelist."""
    base = set()
    try:
        from engines.data.comprehensive_universe import get_quality_subset
        base = set(get_quality_subset())
    except Exception:
        base = set()
    u = base | set(QUALITY_WHITELIST)
    return sorted(u) if u else sorted(QUALITY_WHITELIST)


def scan(fund: float = EMERGENCY_FUND, universe: list | None = None) -> dict:
    """Network entrypoint: fetch 5y history per name, build rows, split into
    buy_now / watch / vetoed."""
    syms = universe if universe is not None else _load_universe()
    setup_base = _setup_base_rate(PRIMARY_TARGET_PCT)
    buy_now, watch, vetoed = [], [], []
    scanned = fetched = deep = 0
    for s in syms:
        scanned += 1
        try:
            # A2: validated boundary — NaN/inf/non-positive bars never enter the scan
            h = fetch_history(s, period="5y", actions=True,
                              required=("Close",), min_rows=MIN_BARS)
            if h is None:
                continue
            fetched += 1
            close = h["Close"].values.astype(float)
            high = h["High"].values.astype(float)
            vol = h["Volume"].values.astype(float) if "Volume" in h else None
            div_col = h["Dividends"].values.astype(float) if "Dividends" in h else np.zeros(len(close))
            div_last_year = float(np.sum(div_col[-252:])) if len(div_col) else 0.0
            row = build_row(s, close, high, vol, div_last_year, fund, setup_base)
            if row is None:
                continue
            deep += 1
            if row.get("_vetoed"):
                vetoed.append({"symbol": s, "reason": row["reason"]})
            elif row["tier"] == "BUY":
                buy_now.append(row)
            else:
                watch.append(row)
        except Exception:
            continue
    buy_now = rank_opportunities(buy_now)
    watch = rank_opportunities(watch)
    return {
        "setup_base_pct": round(setup_base * 100, 1),
        "counts": {"scanned": scanned, "fetched": fetched, "deep_value": deep,
                   "buy_eligible": len(buy_now), "watch": len(watch),
                   "vetoed": len(vetoed)},
        "buy_now": buy_now, "watch": watch, "vetoed": vetoed,
    }


def run(fund: float | None = None, write: bool = True) -> dict:
    """Resolve fund (arg -> env DEEP_VALUE_FUND -> default 25000), scan, attach
    honesty/provenance, guard, write outputs/signals/deep_value_alert.json, print."""
    if fund is None:
        try:
            fund = float(os.environ.get("DEEP_VALUE_FUND", EMERGENCY_FUND))
        except (TypeError, ValueError):
            fund = EMERGENCY_FUND
    if not fund or fund <= 0:        # reject negative/zero fund (env OR arg), Rule #23
        fund = EMERGENCY_FUND
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    res = scan(fund=fund)
    # HONESTY (Rule #65): in the deep-value zone
    # (<=-20% off 52WH + at/below 200DMA) the +3% dip-hold measured base rate — FALSIFIED as a
    # timing edge 26-Jun-2026 (random beats it), and it needs a SHALLOW dip ABOVE the 200DMA —
    # almost never applies here regardless. So when NO buy_now row is validated (the common
    # case), the file-level framing must NOT imply the 89% rate is in play.
    n_validated = sum(1 for r in res["buy_now"] if r.get("validated"))
    all_unproven = len(res["buy_now"]) > 0 and n_validated == 0
    strategy = ("price filter: 20% or more below the 52-week high and near or below the 200-day average"
                + ("; every match today is below its 200-day average" if all_unproven else ""))
    base_rate_source = (f"outputs/reports/dip_hold_oos.json second_half +3% = {res['setup_base_pct']}%"
                        + (" (not used today: every match is below its 200-day average)"
                           if all_unproven else ""))
    out = {
        "generated": ts,
        "strategy": strategy,
        "emergency_fund": fund,
        "base_rate_source": base_rate_source,
        "primary_target_pct": PRIMARY_TARGET_PCT,
        "secondary_target_pct": SECONDARY_TARGET_PCT,
        "cost_pct": COST_PCT,
        "counts": res["counts"],
        "fund_readiness": fund_readiness(res["buy_now"], fund),
        "regime": regime_readiness(),
        "accumulation_window": accumulation_window(fund),
        "buy_now": res["buy_now"],
        "watch": res["watch"],
        "vetoed": res["vetoed"],
        "honesty": {
            "paper_only_rule57": True,
            "edge_proven_on_whitelist_only": False,   # FALSIFIED: dip is DRIFT, not a validated edge
            "dip_is_drift_not_edge": "docs/DIP_HOLD_GENERALIZATION.md — random entry beats dip OOS",
            "no_direction_claim_rule65": True,
            "net_after_cost_shown": True,
        },
        "disclaimer": ("A price filter, not advice, not a prediction and not a guarantee. The dip idea "
                       "behind it was tested and falsified: entries on random days did better "
                       "(docs/DIP_HOLD_GENERALIZATION.md). Signals are only tracked on paper; the "
                       "engine never places an order. Your broker is the authority on what you own."),
    }
    _assert_honest(out)
    if write:
        write_json(output_path("deep_value_alert.json", "signals"), out)
    _print(out)
    return out


def _print(out: dict) -> None:
    c = out["counts"]
    print("=" * 96)
    print(f"DEEP-VALUE SCREEN  (prices {out['generated']} IST via yfinance)  fund Rs {out['emergency_fund']:,.0f}")
    print(f"base rate: {out['base_rate_source']}  |  a price filter, not advice and not a prediction")
    print("=" * 96)
    print(f"scanned {c['scanned']} -> fetched {c['fetched']} -> deep-value {c['deep_value']} "
          f"-> on the 20-name list {c['buy_eligible']} / other {c['watch']} / left out {c['vetoed']}")
    if out.get("regime"):
        print("Market  :", out["regime"]["note"])
    if out.get("fund_readiness"):
        print("Fund    :", out["fund_readiness"]["note"])
    hdr = f"{'STOCK':12}{'CMP':>9}{'%<52WH':>8}{'vs200':>7}{'DIV%':>6}{'SH':>5}{'COST':>9}"
    if out["buy_now"]:
        print("\nMatches the filter, on the 20-name list (* = above its 200-day average):")
        print(hdr)
        for r in out["buy_now"]:
            star = "*" if r.get("validated") else " "
            line = (f"{r['symbol']:12}{r['cmp']:>9}{r['pct_below_52w_high']:>7}%{r['pct_vs_200ma']:>6}%"
                    f"{r['div_yield']:>6}{r['shares_for_fund']:>5}{r['cost_for_fund']:>9} {star}")
            if not r.get("affordable", True):
                line += f"  (1sh Rs {r.get('min_cost_one_share', 0):,.0f} > fund)"
            if r.get("falling_knife"):
                line += "  [falling knife]"
            print(line)
    else:
        print("\nNo stock on the 20-name list matches the filter today. This is normal.")
    if out["watch"]:
        print("\nMatches the filter, not on the 20-name list:")
        for r in out["watch"][:12]:
            print(f"  {r['symbol']:12} CMP {r['cmp']:>9}  {r['pct_below_52w_high']:>6}% off 52WH  "
                  f"(vs200 {r['pct_vs_200ma']:>6}%, div {r['div_yield']}%)")
    if out["vetoed"]:
        print("\nLeft out (yield trap):", ", ".join(f"{v['symbol']}({v['reason']})" for v in out["vetoed"]))
    print("\n" + out["disclaimer"])


if __name__ == "__main__":
    run()
