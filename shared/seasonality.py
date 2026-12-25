"""
SEASONALITY — honest historical month-by-month return pattern.

Built: 15 Jun 2026.

Answers "which months have historically been strong/weak?" from REAL history — a
factual pattern, NOT a prediction. Two honest truths the page is built to teach:
  1. The effect is WEAK and noisy: the month-to-month spread dwarfs the average,
     so this is mild context, never a buy/skip signal. For a SIP investor, time-in-
     market beats timing — NEVER skip a SIP because a month "looks weak".
  2. For an ACCUMULATOR (someone still buying), a historically WEAK month means
     cheaper prices = a better time to BUY, not to avoid. The naive "buy in strong
     months" is backwards for a long-term buyer.

Pure numpy/date math — no network, no I/O. The fetch wrapper is separate.
Every stat carries its sample size n (number of that-calendar-month observations).
"""
from __future__ import annotations

import numpy as np

MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def monthly_returns(dates, closes):
    """Month-end close-to-close % returns -> list of (year, month, ret_pct). PURE.

    dates: datetime.date aligned with closes (daily or monthly). We take the LAST
    close of each calendar month and compute month-over-month returns.
    """
    if len(closes) < 2:
        return []
    # last close per (year, month)
    month_last = {}
    for d, c in zip(dates, closes):
        try:
            c = float(c)
        except (TypeError, ValueError):
            continue
        if c <= 0 or c != c:   # skip non-positive / NaN
            continue
        month_last[(d.year, d.month)] = c
    keys = sorted(month_last)
    out = []
    for i in range(1, len(keys)):
        prev, cur = month_last[keys[i - 1]], month_last[keys[i]]
        if prev > 0:
            y, m = keys[i]
            out.append((y, m, round((cur / prev - 1) * 100.0, 4)))
    return out


def seasonality(month_rets):
    """{1..12: {n, avg, median, win_rate, best, worst}} from monthly_returns(). PURE."""
    by_month = {m: [] for m in range(1, 13)}
    for _y, m, r in month_rets:
        if 1 <= m <= 12 and np.isfinite(r):
            by_month[m].append(r)
    result = {}
    for m, rs in by_month.items():
        if not rs:
            result[m] = {"n": 0, "avg": None, "median": None, "win_rate": None,
                         "best": None, "worst": None}
            continue
        arr = np.array(rs, dtype=float)
        result[m] = {
            "n": int(arr.size),
            "avg": round(float(arr.mean()), 2),
            "median": round(float(np.median(arr)), 2),
            "win_rate": round(float((arr > 0).mean() * 100), 1),
            "best": round(float(arr.max()), 2),
            "worst": round(float(arr.min()), 2),
        }
    return result


def rank_months(season, key="avg"):
    """Months sorted by a stat (desc), skipping months with no data. PURE.
    Returns list of (month_num, stats) — best first."""
    rows = [(m, s) for m, s in season.items() if s.get(key) is not None]
    rows.sort(key=lambda x: x[1][key], reverse=True)
    return rows


def summary(season):
    """Honest headline: best/worst month + the all-month average + total n. PURE."""
    ranked = rank_months(season, "avg")
    if not ranked:
        return {"n_total": 0, "overall_avg": None, "best": None, "worst": None}
    n_total = sum(s["n"] for _m, s in ranked)
    overall = round(float(np.mean([s["avg"] for _m, s in ranked])), 2)
    return {
        "n_total": n_total,
        "overall_avg": overall,
        "best": {"month": MONTH_NAMES[ranked[0][0]], **ranked[0][1]},
        "worst": {"month": MONTH_NAMES[ranked[-1][0]], **ranked[-1][1]},
    }
