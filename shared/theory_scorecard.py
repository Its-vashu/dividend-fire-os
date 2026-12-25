"""
THEORY SCORECARD — do the famous timing theories ACTUALLY work? Measured, not claimed.

Built: 17 Jun 2026.

Instead of mixing cycle theories into a predictor (the overfit trap — Rule #65),
this CHECKS each one against real history: how many calls hit, how many missed,
how LATE the "hits" were, and India vs Global. Pure math — no I/O.

Three honest tools:
  1. momentum_backtest  — time-series (12-month trend) momentum vs buy-and-hold:
     real edge is DRAWDOWN reduction, not magic return; reports the modest hit rate.
  2. cycle_position_returns — group annual returns by position in an N-year cycle
     (e.g. US presidential 4-year): shows the weak pattern + its sample size.
  3. named_year_audit — for fixed-calendar prophecies (Benner): match predicted
     years to REAL crashes, count hits within a stated tolerance, average lateness,
     and false alarms. Transparent about the tolerance window so it can't cheat.
"""
from __future__ import annotations

import numpy as np


# ---------- helpers ----------

def _equity_cagr(equity, months):
    if len(equity) < 2 or equity[0] <= 0 or months <= 0:
        return None
    years = months / 12.0
    return round((float(equity[-1] / equity[0]) ** (1.0 / years) - 1.0) * 100.0, 1)


def max_drawdown(equity):
    """Worst peak-to-trough % decline of an equity curve. PURE. Returns a negative %."""
    if len(equity) < 2:
        return None
    arr = np.array(equity, dtype=float)
    peak = np.maximum.accumulate(arr)
    dd = (arr - peak) / peak
    return round(float(dd.min()) * 100.0, 1)


def annual_returns(dates, prices):
    """Year -> calendar-year % return, from a monthly series. PURE.
    Uses the last close of each year vs the prior year's last close."""
    last = {}
    for d, p in zip(dates, prices):
        try:
            p = float(p)
        except (TypeError, ValueError):
            continue
        if p > 0:
            last[d.year] = p
    yrs = sorted(last)
    out = {}
    for i in range(1, len(yrs)):
        y0, y1 = yrs[i - 1], yrs[i]
        if last[y0] > 0:
            out[y1] = round((last[y1] / last[y0] - 1.0) * 100.0, 2)
    return out


# ---------- 1. momentum ----------

def momentum_backtest(dates, prices, lookback=12):
    """Time-series momentum: hold the index next month only if its trailing
    `lookback`-month return is positive, else sit in cash (0%). PURE.

    Returns {n_months, hit_rate, strat_cagr, bh_cagr, strat_mdd, bh_mdd,
    pct_in_market}. The honest point: momentum usually trims DRAWDOWN more than it
    adds return, and its month-direction hit rate is modest (~mid-50s%), not magic.
    """
    px = [float(p) for p in prices if p is not None]
    if len(px) < lookback + 3 or len(px) != len(prices):
        return {"n_months": 0, "hit_rate": None, "strat_cagr": None, "bh_cagr": None,
                "strat_mdd": None, "bh_mdd": None, "pct_in_market": None}
    px = np.array([float(p) for p in prices], dtype=float)
    n = len(px)
    hits = 0
    decisions = 0
    in_market = 0
    strat_eq = [1.0]
    bh_eq = [1.0]
    for t in range(lookback, n - 1):
        trailing = px[t] / px[t - lookback] - 1.0
        nxt = px[t + 1] / px[t] - 1.0
        signal_long = trailing > 0
        # directional hit: did "in vs out" match next month's up/down?
        if (signal_long and nxt > 0) or ((not signal_long) and nxt <= 0):
            hits += 1
        decisions += 1
        if signal_long:
            in_market += 1
            strat_eq.append(strat_eq[-1] * (1.0 + nxt))
        else:
            strat_eq.append(strat_eq[-1])  # cash
        bh_eq.append(bh_eq[-1] * (1.0 + nxt))
    if decisions == 0:
        return {"n_months": 0, "hit_rate": None, "strat_cagr": None, "bh_cagr": None,
                "strat_mdd": None, "bh_mdd": None, "pct_in_market": None}
    return {
        "n_months": decisions,
        "hit_rate": round(hits / decisions * 100.0, 1),
        "strat_cagr": _equity_cagr(strat_eq, decisions),
        "bh_cagr": _equity_cagr(bh_eq, decisions),
        "strat_mdd": max_drawdown(strat_eq),
        "bh_mdd": max_drawdown(bh_eq),
        "pct_in_market": round(in_market / decisions * 100.0, 1),
    }


# ---------- 2. calendar cycle (e.g. presidential) ----------

def cycle_position_returns(year_return_map, period=4, anchor=1984):
    """Group annual returns by position in an N-year cycle. PURE.

    position = (year - anchor) % period. For the US presidential cycle, period=4,
    anchor=an election year (e.g. 1984); position 3 = the pre-election year that
    studies flag as historically strongest. Returns {pos: {n, avg, median}} plus
    a 'best' pointer — with its sample size, so the weakness is visible.
    """
    by_pos = {p: [] for p in range(period)}
    for y, r in year_return_map.items():
        by_pos[(y - anchor) % period].append(float(r))
    out = {}
    for p, rs in by_pos.items():
        if rs:
            arr = np.array(rs, dtype=float)
            out[p] = {"n": int(arr.size), "avg": round(float(arr.mean()), 1),
                      "median": round(float(np.median(arr)), 1)}
        else:
            out[p] = {"n": 0, "avg": None, "median": None}
    ranked = [(p, s["avg"]) for p, s in out.items() if s["avg"] is not None]
    best = max(ranked, key=lambda x: x[1])[0] if ranked else None
    return {"by_pos": out, "best_pos": best, "period": period, "anchor": anchor}


# ---------- 3. fixed-year prophecy check (Benner etc.) ----------

def named_year_audit(predicted_years, events, tolerance=2, data_from=None, data_to=None):
    """Check fixed-calendar 'prophecy' years against REAL events. PURE.

    predicted_years: list[int] the theory named (e.g. Benner panic years).
    events: list of {"year": int, "name": str, "region": str} — real crashes.
    tolerance: a predicted year 'catches' an event if within +/- this many years.
    A positive gap means the theory was EARLY, negative means LATE vs the event.

    Returns per-event nearest prediction + gap + hit flag, plus a summary with
    hit_rate, average |gap| of hits, and false_alarms (predicted years inside the
    data window with no real event nearby). Honest by construction — the tolerance
    is explicit and reported.
    """
    preds = sorted(set(int(p) for p in predicted_years))
    event_rows = []
    hit_gaps = []
    for ev in sorted(events, key=lambda e: e["year"]):
        ey = int(ev["year"])
        if not preds:
            continue
        nearest = min(preds, key=lambda p: abs(p - ey))
        gap = nearest - ey  # +ve = theory predicted EARLIER than the crash
        hit = abs(gap) <= tolerance
        if hit:
            hit_gaps.append(abs(gap))
        event_rows.append({
            "year": ey, "name": ev.get("name", ""), "region": ev.get("region", ""),
            "nearest_pred": nearest, "gap": gap, "hit": hit,
        })
    n_events = len(event_rows)
    n_hits = sum(1 for r in event_rows if r["hit"])

    # false alarms: predicted years inside the data window with no event within tol
    false_alarms = []
    if data_from is not None and data_to is not None:
        ev_years = [int(e["year"]) for e in events]
        for p in preds:
            if data_from <= p <= data_to:
                if not any(abs(p - ey) <= tolerance for ey in ev_years):
                    false_alarms.append(p)

    return {
        "events": event_rows,
        "n_events": n_events,
        "n_hits": n_hits,
        "hit_rate": round(n_hits / n_events * 100.0, 0) if n_events else None,
        "avg_hit_lateness": round(float(np.mean(hit_gaps)), 1) if hit_gaps else None,
        "exact_hits": sum(1 for r in event_rows if r["gap"] == 0),
        "false_alarms": false_alarms,
        "tolerance": tolerance,
    }
