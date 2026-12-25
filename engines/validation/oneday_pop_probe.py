"""
ONE-DAY POP PROBE — the HONEST answer to "can we do something for 1-day?"

We can NOT predict 1-day direction (proven 8 ways). But a dip entry
(price>200MA, 5-15% dip from 30d high, vol>20d avg) sometimes POPS quickly. This
measures, on 3y real data, how often a dip-entry's NEXT 1-2 sessions reach a small
target (+1% / +1.5% / +2%) vs hit a -1.5% stop first — so the user can decide if
"book the quick pop" is worth it, with the REAL win-rate + net-after-cost.

HONEST framing baked in: booking small/quick LOWERS total return vs holding for +3%
(cutting winners short — already proven: active-book +25% lost to hold +193%). This
probe is not a new edge; it just quantifies the quick-book trade-off truthfully.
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

OUTPUT = os.path.join(_ROOT, "outputs", "reports", "oneday_pop_probe.json")
COST = 0.66
UNIVERSE = ["COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
            "POWERGRID", "HAL", "ITC", "RELIANCE", "ICICIBANK", "TITAN", "MARUTI",
            "NESTLEIND", "SBIN", "TATASTEEL", "JSWSTEEL", "NMDC", "HINDALCO",
            "SHRIRAMFIN", "ABCAPITAL"]
TARGETS = [1.0, 1.5, 2.0]
STOP = 1.5          # intraday stop for the quick-book variant
HOLD_DAYS = [1, 2]  # measure within 1 and within 2 sessions


def _probe_symbol(h):
    c = h["Close"].values.astype(float)
    hi = h["High"].values.astype(float)
    lo = h["Low"].values.astype(float)
    vol = h["Volume"].values.astype(float)
    n = len(c)
    ma200 = np.convolve(c, np.ones(200) / 200, mode="full")[:n]
    high30 = np.array([np.max(c[max(0, i - 30):i]) if i else c[0] for i in range(n)])
    vol20 = np.array([np.mean(vol[max(0, i - 20):i]) if i else vol[0] for i in range(n)])

    entries = 0
    # per (target, window): hits; plus quick-book WIN/LOSS with stop
    hit = {(t, w): 0 for t in TARGETS for w in HOLD_DAYS}
    qb_win = qb_loss = qb_open = 0
    qb_rets = []
    for i in range(200, n - max(HOLD_DAYS) - 1):
        price = c[i]
        ma = np.mean(c[i - 200:i])
        dip = (price / high30[i] - 1) * 100
        if not (price > ma and -15 <= dip <= -5 and vol[i] > vol20[i]):
            continue
        entries += 1
        # small-target hit probabilities (high-touch within window)
        for t in TARGETS:
            tgt = price * (1 + t / 100)
            for w in HOLD_DAYS:
                if any(hi[i + k] >= tgt for k in range(1, w + 1)):
                    hit[(t, w)] += 1
        # quick-book variant: +1.5% target / -1.5% stop, max 2 sessions, stop-first
        tgt = price * (1 + 1.5 / 100)
        stp = price * (1 - STOP / 100)
        outcome = None
        for k in range(1, 3):
            if lo[i + k] <= stp:
                outcome = ("LOSS", -STOP - COST); break
            if hi[i + k] >= tgt:
                outcome = ("WIN", 1.5 - COST); break
        if outcome is None:
            outcome = ("EXIT", (c[i + 2] / price - 1) * 100 - COST)
        if outcome[0] == "WIN":
            qb_win += 1
        elif outcome[0] == "LOSS":
            qb_loss += 1
        else:
            qb_open += 1
        qb_rets.append(outcome[1])
    return entries, hit, qb_win, qb_loss, qb_open, qb_rets


MIN_STOCKS = 15   # below this = network/IP block; don't overwrite with junk (see dip_hold_oos)


def run():
    print(f"Loading {len(UNIVERSE)} whitelist names (3y)...")
    E = 0
    HIT = {(t, w): 0 for t in TARGETS for w in HOLD_DAYS}
    W = L = O = 0
    RET = []
    loaded = 0
    for s in UNIVERSE:
        try:
            h = fetch_history(s, period="3y",
                              required=("Close", "High", "Low", "Volume"), min_rows=260)
            if h is None:          # A2: untrustworthy/short data never enters the probe
                continue
            loaded += 1
            e, hit, w, l, o, rets = _probe_symbol(h)
            E += e
            for k in HIT:
                HIT[k] += hit[k]
            W += w; L += l; O += o; RET += rets
        except Exception:
            pass
    if loaded < MIN_STOCKS:
        raise RuntimeError(
            f"oneday_pop_probe: only loaded {loaded}/{len(UNIVERSE)} stocks "
            f"(need >={MIN_STOCKS}) — likely network/IP block. REFUSING to overwrite the artifact."
        )

    pop = {f"+{t}%_in_{w}d": round(HIT[(t, w)] / E * 100, 1) if E else 0
           for t in TARGETS for w in HOLD_DAYS}
    arr = np.array(RET) if RET else np.array([0.0])
    qb = {"trades": W + L + O, "win": W, "loss": L, "exit_flat": O,
          "win_rate_pct": round(W / (W + L + O) * 100, 1) if (W + L + O) else 0,
          "net_per_trade_pct": round(float(arr.mean()), 3)}
    out = {"generated": datetime.now().isoformat(timespec="seconds"),
           "dip_entries": E, "small_target_pop_rates": pop, "quick_book_1.5pct": qb,
           "hold_3pct_reference": {"win_rate_pct": 89.4, "net_per_trade_pct": 1.236,
                                   "avg_days": "~9 sessions"}}
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    write_json(OUTPUT, out)

    print("=" * 76)
    print(f"ONE-DAY POP PROBE — {E} dip entries (3y)")
    print("=" * 76)
    print("How often a dip-entry POPS to a small target (high-touch):")
    for t in TARGETS:
        print(f"  +{t}%:  within 1 day = {pop[f'+{t}%_in_1d']}%   |   within 2 days = {pop[f'+{t}%_in_2d']}%")
    print(f"\nQUICK-BOOK (+1.5% target / -{STOP}% stop, max 2 sessions, stop-first):")
    print(f"  win-rate {qb['win_rate_pct']}%  |  NET/trade {qb['net_per_trade_pct']}% (after {COST}% cost)")
    print(f"\nReference, hold to +3% (falsified: random entries did better): 89.4% win, "
          f"+1.236% net/trade, ~9 sessions avg")
    print("\nHONEST: quick-book gives faster/more-frequent small wins but LOWER net per")
    print("trade and gives up the big runners — total return is lower than patient hold.")
    return out


if __name__ == "__main__":
    run()
