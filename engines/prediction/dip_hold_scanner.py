"""
DIP-HOLD SCANNER: lists the names of a fixed 20-stock list that are in a dip while still
above their 200-day average.

Zone: >=5% below the 20-day high AND above the 200-day MA. The paper test then watches
whether +3% / +5% is reached within 180 sessions.

This idea was tested and FALSIFIED: a matched random entry does better (see
docs/DIP_HOLD_GENERALIZATION.md). The scanner stays because the paper test needs its
candidates. It gives no advice.

Names are sorted by dip depth. Prices are fetched from yfinance on each run (Rule #1).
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
from shared.market_data import fetch_history

OUTPUT = os.path.join(_ROOT, "outputs", "signals", "dip_hold_candidates.json")
BUDGET = 5000           # per-position budget (demo default)
TARGETS = (3.0, 5.0)

UNIVERSE = [
    "COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
    "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
    "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET",
]


def scan():
    rows = []
    for s in UNIVERSE:
        try:
            h = fetch_history(s, period="1y", required=("Close", "High"), min_rows=210)
            if h is None:          # A2: untrustworthy/short data never enters the scan
                continue
            c = h["Close"].values.astype(float)
            hi = h["High"].values.astype(float)
            cmp_ = float(c[-1])
            high20 = float(np.max(hi[-21:-1]))
            ma200 = float(np.mean(c[-200:]))
            ma50 = float(np.mean(c[-50:]))
            dip = (cmp_ / high20 - 1) * 100         # negative = below 20d high
            above200 = cmp_ > ma200
            # zone of the paper test: at least 5% dip AND above the 200-day average
            in_zone = dip <= -5.0 and above200
            rows.append({
                "symbol": s, "cmp": round(cmp_, 2),
                "dip_from_20d_high_pct": round(dip, 2),
                "above_200ma": above200,
                "pct_above_200ma": round((cmp_ / ma200 - 1) * 100, 1),
                "trend_ok": cmp_ > ma50 or above200,
                "in_entry_zone": in_zone,
                "target_3pct": round(cmp_ * 1.03, 2),
                "target_5pct": round(cmp_ * 1.05, 2),
                "shares_for_budget": int(BUDGET // cmp_),
                "cost_for_budget": round(int(BUDGET // cmp_) * cmp_, 2),
            })
        except Exception:
            pass
    # candidates first (deepest dip first)
    cands = [r for r in rows if r["in_entry_zone"]]
    cands.sort(key=lambda x: x["dip_from_20d_high_pct"])   # most negative dip first
    watch = [r for r in rows if not r["in_entry_zone"] and r["above_200ma"]]
    watch.sort(key=lambda x: x["dip_from_20d_high_pct"])
    return cands, watch, rows


def run():
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    cands, watch, allrows = scan()
    out = {"generated": ts, "strategy": "paper test: 5% dip above the 200-day average, watch for +3%/+5% (falsified: random entries did better)",
           "budget": BUDGET, "candidates": cands, "watchlist_near": watch[:8]}
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    write_json(OUTPUT, out)

    print("=" * 90)
    print(f"DIP-HOLD CANDIDATES (live {ts} IST via yfinance) — paper test only, falsified idea")
    print("=" * 90)
    if cands:
        print("In the zone (5% or more below the 20-day high, above the 200-day average):")
        print(f"{'STOCK':12}{'CMP':>10}{'DIP%':>8}{'>200MA':>9}{'+3%':>10}{'+5%':>10}{'SHARES':>8}{'COST':>10}")
        for r in cands:
            print(f"{r['symbol']:12}{r['cmp']:>10}{r['dip_from_20d_high_pct']:>8}"
                  f"{r['pct_above_200ma']:>8}%{r['target_3pct']:>10}{r['target_5pct']:>10}"
                  f"{r['shares_for_budget']:>8}{r['cost_for_budget']:>10}")
    else:
        print("No stock is in the zone today. This is normal.")
    print("\nAbove the 200-day average, smaller dip:")
    for r in watch[:8]:
        print(f"  {r['symbol']:12} CMP {r['cmp']:>9}  dip {r['dip_from_20d_high_pct']:>6}%  (+{r['pct_above_200ma']}% vs 200MA)")
    print(f"\nShares and cost are Rs {BUDGET:,} ÷ price. Not advice: entries on random days did better in our test.")
    return out


if __name__ == "__main__":
    run()
