"""
DIP-BUY + HOLD — OUT-OF-SAMPLE TEST (the real-money path's honest verdict).

Everything short-term failed OOS (1-2D cost-wall, 20D ATR regime-dependent). Before
we put REAL money on the ONE remaining candidate — buy a quality stock on a dip and
HOLD it — we must subject it to the SAME rigor that killed the others: does it hold
up in the RECENT half of the data, not just the older (bull) half?

STRATEGY (per stock, non-overlapping):
  ENTRY  : close <= 0.95 * (20-day high)   [a >=5% dip]  AND  close > MA200  [uptrend intact]
  EXIT   : first day High >= entry*(1+TARGET)  -> WIN
           else after MAX_HOLD sessions        -> exit at close (outcome = realized %)
  COST   : 0.66% round-trip on every trade.

REPORTED per target: win-rate, avg days-to-win, NET%/trade — split into FIRST-HALF
vs SECOND-HALF of the 5y window. Robust ONLY if it stays good in BOTH halves.

This is ownership-of-quality, not a trading "edge" — so high win-rate via patience is
expected. The real question this answers: is patience-on-dips still working NOW?
Paper/analysis only.

GENERALIZATION VERDICT (26-Jun-2026, docs/DIP_HOLD_GENERALIZATION.md — implements that finding):
On 47 held-out dividend names, RANDOM entry BEATS dip entry (random ~97% vs dip ~93% win;
dip better in only 2-4 of 47 stocks; p~0, clustering-robust). The dip-TIMING is net-negative
vs random and its disadvantage GROWS with target size. This high win-rate is DRIFT + survivorship,
NOT a mean-reversion edge. DO NOT present the dip as an "edge" anywhere downstream — it is a
neutral pullback filter on quality names, nothing more.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.canonical import meta_block
from shared.market_data import fetch_many

OUTPUT = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
COST = 0.66
PERIOD = "5y"
MAX_HOLD = 180          # trading sessions (~8.5 months)
TARGETS = [3.0, 5.0, 8.0]   # % profit-take levels to test

# Quality dividend whitelist (the proven, affordable, macro-aligned names)
UNIVERSE = [
    "COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
    "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
    "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET",
]


def _load():
    # A2: every bar comes through the validated market-data boundary — NaN/inf/non-positive
    # rows are dropped before any aggregation, and a symbol with <400 trustworthy bars is
    # skipped entirely. This is the read-side guard for the 11-Jul-2026 incident, where a
    # single NaN close turned np.mean() into nan and corrupted the result file.
    frames = fetch_many(UNIVERSE, period=PERIOD, required=("Close", "High"), min_rows=400)
    return {s: {"c": h["Close"].values.astype(float), "hi": h["High"].values.astype(float)}
            for s, h in frames.items()}


def _ma(c, i, n):
    lo = max(0, i - n)
    return float(np.mean(c[lo:i])) if i > lo else float(c[i])


def backtest(data, target, lo_frac, hi_frac):
    wins = 0
    total = 0
    days = []
    rets = []
    for d in data.items():
        sym, d = d
        c, hi = d["c"], d["hi"]
        n = len(c)
        start = max(200, int(n * lo_frac))
        end = int(n * hi_frac)
        t = start
        while t < end - 1:
            high20 = np.max(hi[max(0, t - 20):t]) if t >= 1 else hi[t]
            ma200 = _ma(c, t, 200)
            is_dip = c[t] <= 0.95 * high20
            uptrend = c[t] > ma200
            if not (is_dip and uptrend):
                t += 1
                continue
            entry = c[t]
            tgt = entry * (1 + target / 100)
            exit_t = min(t + MAX_HOLD, n - 1)
            won = False
            for j in range(t + 1, exit_t + 1):
                if hi[j] >= tgt:
                    won = True
                    days.append(j - t)
                    rets.append(target - COST)
                    t = j + 1   # non-overlapping
                    break
            if not won:
                rets.append((c[exit_t] / entry - 1) * 100 - COST)
                t = exit_t + 1
            total += 1
            if won:
                wins += 1
    if not total:
        return None
    arr = np.array(rets)
    return {"trades": total, "win_rate_pct": round(wins / total * 100, 1),
            "avg_days_to_resolve": round(float(np.mean(days)), 0) if days else None,
            "net_pct_per_trade": round(float(arr.mean()), 3)}


# Minimum stocks that MUST load before we trust (and overwrite) the artifact.
# On cloud runners yfinance/NSE is often IP-blocked -> _load() returns few/none.
# Writing a None-filled file would silently destroy the measured numbers (Rule #65),
# so we FAIL LOUD instead of overwriting good data with junk.
MIN_STOCKS = 15


def run():
    print(f"Loading {len(UNIVERSE)} quality stocks ({PERIOD})...")
    data = _load()
    if len(data) < MIN_STOCKS:
        raise RuntimeError(
            f"dip_hold_oos: only loaded {len(data)}/{len(UNIVERSE)} stocks "
            f"(need >={MIN_STOCKS}) — likely a network/IP block. REFUSING to overwrite "
            f"{os.path.basename(OUTPUT)} with junk, so the measured numbers stay honest."
        )
    print(f"Loaded {len(data)}. Dip-buy+HOLD OOS (split first vs second half):\n")
    results = []
    for tgt in TARGETS:
        full = backtest(data, tgt, 0.0, 1.0)
        first = backtest(data, tgt, 0.0, 0.5)
        second = backtest(data, tgt, 0.5, 1.0)
        robust = bool(first and second and first["net_pct_per_trade"] > 0
                      and second["net_pct_per_trade"] > 0
                      and first["win_rate_pct"] >= 60 and second["win_rate_pct"] >= 60)
        results.append({"target_pct": tgt, "full": full, "first_half": first,
                        "second_half": second, "robust": robust})

    # Rule #67 provenance: THIS file is the canonical source for the dip-hold OOS
    # numbers every Rule #65 accuracy claim cites. Nothing else may recompute them —
    # downstream artifacts (edge_health.json, forward_test_verdict.json) READ this one.
    out = {"_meta": meta_block("canonical", "engines/validation/dip_hold_oos.py"),
           "generated": datetime.now().isoformat(timespec="seconds"),
           "stocks": len(data), "max_hold_sessions": MAX_HOLD, "cost_pct": COST,
           "results": results}
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    write_json(OUTPUT, out)

    print("=" * 94)
    print("DIP-BUY + HOLD (<=5% dip, above 200MA, hold to +target or 180d) — OOS split")
    print("=" * 94)
    print(f"{'TARGET':>7}{'  ':2}{'FULL win/net':>22}{'1st-HALF win/net':>22}{'2nd-HALF win/net':>22}{'ROBUST':>8}")
    print("-" * 94)
    for r in results:
        def g(x):
            return f"{x['win_rate_pct']}% / {x['net_pct_per_trade']}%" if x else "n/a"
        print(f"{r['target_pct']:>6}%{'  ':2}{g(r['full']):>22}{g(r['first_half']):>22}"
              f"{g(r['second_half']):>22}{'YES' if r['robust'] else 'NO':>8}")
    print("\nwin% = trades that hit +target before 180d. net%/trade incl 0.66% cost.")
    print("ROBUST = win>=60% AND net>0 in BOTH halves (survives recent regime, not just old bull).")
    # avg days color
    for r in results:
        if r["full"] and r["full"]["avg_days_to_resolve"]:
            print(f"  target {r['target_pct']}%: avg {r['full']['avg_days_to_resolve']:.0f} sessions to hit, "
                  f"{r['full']['trades']} trades")
    return out


if __name__ == "__main__":
    run()
