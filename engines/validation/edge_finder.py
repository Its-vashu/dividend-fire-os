"""
EDGE FINDER — TRAIN WIDE, DEPLOY NARROW (honest, out-of-sample).

Validates BOTH strategies and ranks every slice by honest win rate, so only the
highest-edge corner is ever considered.

PART A — Trading signal (precision_engine_v8.signal_v8), walk-forward, broken
         down PER stock x PER timeframe. The aggregate was ~49% (STEP 4); this
         finds WHICH cells are genuinely >60%.

PART B — Profit-assured buy-and-hold: dip entry (price>200MA, -3%..-15% from
         30D high, volume confirm) + patient hold to a small target within 180
         days. Backtested with NON-OVERLAPPING trades (no look-ahead, no double
         counting) — an honest check of the Rule #62 "95%" claim.

PART C — Rank all (strategy, stock, TF) slices by win rate where sample is big
         enough (n >= MIN_TRADES). Output a deploy whitelist.

Honest by construction: forward-only outcomes, chronological, per-trade
independence. Better a real 60% on 3 stocks than a fake 95% on everything.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

import numpy as np
import yfinance as yf

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.validation.walkforward_validator import walkforward_test  # reuse signal WF
from shared.paths import write_json
from shared.canonical import meta_block
from shared.market_data import fetch_history

OUTPUT_FILE = "outputs/reports/edge_finder.json"

# Rule #67: this artifact publishes PER-(strategy, stock, TF) win-rate cells — a
# different, finer measurement than the headline dip-hold edge, and computed with a
# different gate (dip -3%..-15% off the 30D high + volume confirm, vs dip_hold_oos's
# <=-5% off the 20D high). It is therefore canonical-adjacent, NOT a second writer of
# the headline number: any claim about "the validated edge" must cite CANONICAL_EDGE_SOURCE.
CANONICAL_EDGE_SOURCE = "outputs/reports/dip_hold_oos.json"
MIN_TRADES = 10          # below this, a cell's win rate is statistical noise
DEPLOY_WINRATE = 60.0    # only trust slices at/above this (Rule #55 target)

# Quality buy-and-hold universe (profit_assured PROVEN_UNIVERSE).
HOLD_UNIVERSE = [
    "COALINDIA", "BPCL", "IOC", "HAL", "BEL", "ONGC", "GAIL",
    "NTPC", "POWERGRID", "PFC", "RECLTD",
    "RELIANCE", "ICICIBANK", "BHARTIARTL", "TITAN", "NESTLEIND", "MARUTI",
]
# Trading-signal universe (where signal_v8 has historically had any edge).
SIGNAL_UNIVERSE = [
    "COALINDIA", "JSWSTEEL", "NMDC", "TATASTEEL", "HINDZINC",
    "POWERGRID", "NTPC", "GAIL", "BPCL", "IOC",
    "HAL", "BEL", "PFC", "RECLTD", "ONGC",
]


def _load(sym, period="5y"):
    try:
        h = fetch_history(sym, period=period,
                          required=("Close", "High", "Low"), min_rows=1)   # A2 boundary
        if h is None:
            return None, None
        i = yf.Ticker(f"{sym}.NS").info
        return h, i
    except Exception:
        return None, None


# ---------------------------------------------------------------------------
# PART A — trading signal, per stock x TF
# ---------------------------------------------------------------------------
def segment_signal_engine(symbols=None) -> list:
    """Walk-forward signal_v8 per stock; return per-(stock,TF) win rates."""
    symbols = symbols or SIGNAL_UNIVERSE
    cells = []
    for sym in symbols:
        h, i = _load(sym)
        if h is None or len(h) < 528:
            continue
        per_tf = walkforward_test(sym, h, i)  # {tf: [{outcome,...}]}
        if not per_tf:
            continue
        for tf, results in per_tf.items():
            wins = sum(1 for r in results if r["outcome"] == "WIN")
            losses = sum(1 for r in results if r["outcome"] == "LOSS")
            decided = wins + losses  # FLAT = neither target nor stop hit
            if decided == 0:
                continue
            cells.append({
                "strategy": "signal_v8",
                "stock": sym,
                "tf": f"{tf}D",
                "win_rate": round(wins / decided * 100, 1),
                "trades": decided,
                "wins": wins,
                "losses": losses,
            })
    return cells


# ---------------------------------------------------------------------------
# PART B — profit-assured dip + patient hold, per stock
# ---------------------------------------------------------------------------
def backtest_dip_hold(hist, target_pct=3.0, max_hold_days=180,
                      dip_min=-15.0, dip_max=-3.0) -> dict:
    """
    Non-overlapping dip-entry + patient-hold backtest (honest, forward-only).
    WIN  = high reaches entry*(1+target%) within max_hold_days.
    LOSS = target not reached within the window (still underwater/timed out).
    After each trade we jump PAST its exit so trades are independent.
    """
    close = hist["Close"]
    high = hist["High"]
    vol = hist["Volume"]
    idx = close.index
    n = len(close)

    ma200 = close.rolling(200).mean().values
    vol20 = vol.rolling(20).mean().values
    high30 = close.rolling(30).max().values
    c = close.values
    hi = high.values

    trades = []
    i = 200
    while i < n - 1:
        price = c[i]
        if np.isnan(ma200[i]) or np.isnan(high30[i]) or np.isnan(vol20[i]):
            i += 1
            continue
        dip = (price / high30[i] - 1) * 100
        gate = (price > ma200[i]) and (dip_min <= dip <= dip_max) and (vol.values[i] > vol20[i])
        if not gate:
            i += 1
            continue

        entry = price
        target = entry * (1 + target_pct / 100.0)
        exit_i, outcome = None, None
        for j in range(i + 1, n):
            if (idx[j] - idx[i]).days > max_hold_days:
                exit_i, outcome = j, "LOSS"   # timed out without hitting target
                break
            if hi[j] >= target:
                exit_i, outcome = j, "WIN"
                break
        if exit_i is None:
            break  # not enough future data left
        trades.append({"outcome": outcome, "days": (idx[exit_i] - idx[i]).days})
        i = exit_i + 1  # non-overlapping

    wins = sum(1 for t in trades if t["outcome"] == "WIN")
    total = len(trades)
    avg_days = round(np.mean([t["days"] for t in trades]), 0) if trades else 0
    return {"trades": total, "wins": wins,
            "win_rate": round(wins / total * 100, 1) if total else 0.0,
            "avg_days_to_win": avg_days}


def segment_profit_assured(symbols=None, target_pct=3.0, max_hold_days=180) -> list:
    symbols = symbols or HOLD_UNIVERSE
    cells = []
    for sym in symbols:
        h, _ = _load(sym)
        if h is None or len(h) < 300:
            continue
        r = backtest_dip_hold(h, target_pct=target_pct, max_hold_days=max_hold_days)
        if r["trades"] == 0:
            continue
        cells.append({
            "strategy": f"dip_hold_{target_pct}pct_{max_hold_days}d",
            "stock": sym, "tf": f"{max_hold_days}d_hold",
            "win_rate": r["win_rate"], "trades": r["trades"], "wins": r["wins"],
            "losses": r["trades"] - r["wins"], "avg_days_to_win": r["avg_days_to_win"],
        })
    return cells


# ---------------------------------------------------------------------------
# PART C — rank + deploy whitelist
# ---------------------------------------------------------------------------
def run(target_pct=3.0, max_hold_days=180) -> dict:
    signal_cells = segment_signal_engine()
    hold_cells = segment_profit_assured(target_pct=target_pct, max_hold_days=max_hold_days)
    all_cells = signal_cells + hold_cells

    # Deploy whitelist: enough sample AND >= target win rate.
    whitelist = sorted(
        [c for c in all_cells if c["trades"] >= MIN_TRADES and c["win_rate"] >= DEPLOY_WINRATE],
        key=lambda c: (-c["win_rate"], -c["trades"]),
    )
    ranked = sorted(all_cells, key=lambda c: (-c["win_rate"], -c["trades"]))

    out = {
        "_meta": meta_block("canonical-adjacent", "engines/validation/edge_finder.py",
                            canonical_source=CANONICAL_EDGE_SOURCE),
        "date": datetime.now().isoformat(),
        "params": {"target_pct": target_pct, "max_hold_days": max_hold_days,
                   "min_trades": MIN_TRADES, "deploy_winrate": DEPLOY_WINRATE},
        "signal_engine_cells": len(signal_cells),
        "hold_cells": len(hold_cells),
        "deploy_whitelist": whitelist,
        "all_ranked": ranked,
    }
    try:
        os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
        write_json(OUTPUT_FILE, out)
    except Exception:
        pass
    return out


def tune(symbols=None, targets=(2.0, 3.0, 4.0, 5.0), holds=(90, 180, 365)) -> dict:
    """
    Find the dip-hold params that COMPOUND fastest, not just the highest win rate.

    Compounding favours fast small wins over slow big wins. Metric =
    capital_efficiency = (win_rate * target%) / avg_days_to_win * 252
    i.e. annualized % return per capital-day, assuming capital is redeployed
    into the next opportunity once a trade exits. We also report the WORST
    single-stock win rate per config (we want every deployed stock reliable).
    """
    symbols = symbols or HOLD_UNIVERSE
    hists = {}
    for s in symbols:
        h, _ = _load(s)
        if h is not None and len(h) >= 300:
            hists[s] = h

    grid = []
    for target in targets:
        for hold in holds:
            wins = trades = 0
            days, per_stock_wr = [], []
            for h in hists.values():
                r = backtest_dip_hold(h, target_pct=target, max_hold_days=hold)
                if r["trades"] > 0:
                    wins += r["wins"]
                    trades += r["trades"]
                    per_stock_wr.append(r["win_rate"])
                    if r["avg_days_to_win"]:
                        days.append(r["avg_days_to_win"])
            if trades == 0:
                continue
            wr = wins / trades * 100
            avg_days = float(np.mean(days)) if days else 0.0
            cap_eff = ((wr / 100) * target) / avg_days * 252 if avg_days else 0.0
            grid.append({
                "target_pct": target, "hold_days": hold,
                "win_rate": round(wr, 1),
                "worst_stock_wr": round(min(per_stock_wr), 1) if per_stock_wr else 0,
                "avg_days_to_win": round(avg_days, 0),
                "trades": trades,
                "annual_return_proxy_pct": round(cap_eff, 1),
            })
    grid.sort(key=lambda g: -g["annual_return_proxy_pct"])
    out = {"_meta": meta_block("canonical-adjacent", "engines/validation/edge_finder.py",
                               canonical_source=CANONICAL_EDGE_SOURCE),
           "date": datetime.now().isoformat(), "grid": grid}
    try:
        os.makedirs("outputs/reports", exist_ok=True)
        write_json("outputs/reports/edge_tuning.json", out)
    except Exception:
        pass
    return out


def main():
    print("=" * 78)
    print("EDGE FINDER — train wide, deploy narrow (honest OOS)")
    print("=" * 78)
    out = run()
    print(f"\nDEPLOY WHITELIST (>= {DEPLOY_WINRATE}% win, >= {MIN_TRADES} trades):")
    if out["deploy_whitelist"]:
        print(f"  {'STRATEGY':<22}{'STOCK':<12}{'TF':<12}{'WIN%':>7}{'N':>6}")
        for c in out["deploy_whitelist"]:
            print(f"  {c['strategy']:<22}{c['stock']:<12}{c['tf']:<12}{c['win_rate']:>6}%{c['trades']:>6}")
    else:
        print("  (none cleared the bar)")
    print(f"\nTOP 15 BY WIN RATE (all slices):")
    print(f"  {'STRATEGY':<22}{'STOCK':<12}{'TF':<12}{'WIN%':>7}{'N':>6}")
    for c in out["all_ranked"][:15]:
        print(f"  {c['strategy']:<22}{c['stock']:<12}{c['tf']:<12}{c['win_rate']:>6}%{c['trades']:>6}")


if __name__ == "__main__":
    main()
