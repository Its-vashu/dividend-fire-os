"""
VALUATION CONTEXT — is the market expensive or cheap vs its OWN history?

Built: 17 Jun 2026.

The ONE timing-ish idea with real (if weak) academic support is valuation
mean-reversion: when a market's P/E is historically HIGH, its long-run (multi-
year) forward return tends to be LOWER, and vice-versa (Shiller's CAPE work).

Two honest limits baked into this module's design:
  1. It is CONTEXT, never a forecast. A percentile tells you where today sits in
     history — it says NOTHING about tomorrow or next month (Rule #65: no
     direction prediction). The relationship is weak and SLOW (years, not days).
  2. We show the relationship's REAL strength on Nifty's own data
     (`pe_forward_analysis`) so the user SEES it's weak, not magic.

Pure numpy/date math — no network, no I/O. The fetch wrapper lives in the route.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np


def percentile_of(value, history):
    """Where `value` sits within `history`, as a 0-100 percentile. PURE.

    100 = richer than all of history, 0 = cheaper than all of it.
    """
    hist = [float(h) for h in history if h is not None and np.isfinite(h)]
    if not hist or value is None or not np.isfinite(value):
        return None
    arr = np.array(hist, dtype=float)
    return round(float((arr <= float(value)).mean() * 100.0), 1)


def zone(percentile, cheap_below=25.0, rich_above=75.0):
    """Label a percentile: Cheap / Fair / Expensive. PURE. No prediction implied."""
    if percentile is None:
        return "Unknown"
    if percentile < cheap_below:
        return "Cheap"
    if percentile > rich_above:
        return "Expensive"
    return "Fair"


def band_stats(history):
    """min / p25 / median / p75 / max / mean / n of a history series. PURE."""
    hist = [float(h) for h in history if h is not None and np.isfinite(h)]
    if not hist:
        return {"n": 0, "min": None, "p25": None, "median": None,
                "p75": None, "max": None, "mean": None}
    arr = np.array(hist, dtype=float)
    return {
        "n": int(arr.size),
        "min": round(float(arr.min()), 2),
        "p25": round(float(np.percentile(arr, 25)), 2),
        "median": round(float(np.median(arr)), 2),
        "p75": round(float(np.percentile(arr, 75)), 2),
        "max": round(float(arr.max()), 2),
        "mean": round(float(arr.mean()), 2),
    }


def reading(value, history, cheap_below=25.0, rich_above=75.0):
    """Today's full read: value, percentile, zone, and the history band. PURE."""
    pct = percentile_of(value, history)
    return {
        "value": round(float(value), 2) if value is not None else None,
        "percentile": pct,
        "zone": zone(pct, cheap_below, rich_above),
        "stats": band_stats(history),
    }


def pe_forward_analysis(dates, pes, prices, horizon_days=1095, n_buckets=3):
    """How well does TODAY's P/E explain the NEXT few years' return — on real data.

    dates: ascending list of datetime.date; pes, prices aligned to dates.
    For each point we find the price at the first date >= date + horizon_days and
    compute the forward % return. Then we measure the (weak) link between starting
    P/E and that forward return. PURE — no I/O.

    Returns {n, horizon_years, corr, buckets:[{label, pe_lo, pe_hi, avg_return, n}],
             cheap_minus_rich}. `corr` is Pearson r (expected mildly NEGATIVE).
    Honest by construction: if the link were strong, |corr| would be near 1; it
    won't be — that's the point.
    """
    if not (len(dates) == len(pes) == len(prices)) or len(dates) < 12:
        return {"n": 0, "horizon_years": round(horizon_days / 365.0, 1),
                "corr": None, "buckets": [], "cheap_minus_rich": None}

    horizon = timedelta(days=horizon_days)
    start_pe, fwd_ret = [], []
    n = len(dates)
    for i in range(n):
        target = dates[i] + horizon
        j = None
        for k in range(i + 1, n):
            if dates[k] >= target:
                j = k
                break
        if j is None:
            break  # no point past here has a full forward window
        p0, p1 = prices[i], prices[j]
        if p0 and p0 > 0 and p1 and p1 > 0 and pes[i] and np.isfinite(pes[i]):
            start_pe.append(float(pes[i]))
            fwd_ret.append((p1 / p0 - 1.0) * 100.0)

    if len(start_pe) < 12:
        return {"n": len(start_pe), "horizon_years": round(horizon_days / 365.0, 1),
                "corr": None, "buckets": [], "cheap_minus_rich": None}

    pe_arr = np.array(start_pe, dtype=float)
    ret_arr = np.array(fwd_ret, dtype=float)
    corr = float(np.corrcoef(pe_arr, ret_arr)[0, 1]) if pe_arr.std() > 0 else None

    # bucket by P/E terciles (cheap -> rich)
    edges = [np.percentile(pe_arr, q) for q in np.linspace(0, 100, n_buckets + 1)]
    buckets = []
    labels = (["Cheap", "Fair", "Expensive"] if n_buckets == 3
              else [f"Q{i+1}" for i in range(n_buckets)])
    for b in range(n_buckets):
        lo, hi = edges[b], edges[b + 1]
        if b < n_buckets - 1:
            mask = (pe_arr >= lo) & (pe_arr < hi)
        else:
            mask = (pe_arr >= lo) & (pe_arr <= hi)
        if mask.sum() == 0:
            continue
        buckets.append({
            "label": labels[b] if b < len(labels) else f"B{b+1}",
            "pe_lo": round(float(lo), 1),
            "pe_hi": round(float(hi), 1),
            "avg_return": round(float(ret_arr[mask].mean()), 1),
            "n": int(mask.sum()),
        })

    cheap_minus_rich = None
    if len(buckets) >= 2 and buckets[0]["avg_return"] is not None:
        cheap_minus_rich = round(buckets[0]["avg_return"] - buckets[-1]["avg_return"], 1)

    return {
        "n": int(pe_arr.size),
        "horizon_years": round(horizon_days / 365.0, 1),
        "corr": round(corr, 2) if corr is not None else None,
        "buckets": buckets,
        "cheap_minus_rich": cheap_minus_rich,
    }
