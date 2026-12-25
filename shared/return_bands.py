"""
RETURN BANDS — pure math core for probability bands + volatility flags.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system.

One place for the statistics so the live engine (probability_bands.py) and the
walk-forward validator (band_walkforward.py) can NEVER drift apart — the OOS
artifact tests exactly the math the daily output uses (Rule #65: the artifact
legitimizes the claim only if it measured the same formula).

Design choices (locked):
  * Bands are EMPIRICAL percentiles of realized next-day returns — no normality
    assumption, no fitted model, nothing to overfit.
    68% band = [16th, 84th] percentile; 95% band = [2.5th, 97.5th].
  * Every band carries its sample size n; below MIN_SAMPLE the band is None.
  * ATR uses Wilder's true range with a simple rolling mean (deterministic).

Numpy-only, no network, no I/O — fully unit-testable offline.
"""
from __future__ import annotations

import numpy as np

MIN_SAMPLE = 30          # below this, refuse to print a band (honesty floor)
MIN_EVENT_SAMPLE = 8     # event-day distributions allowed a lower (flagged) floor
NORMAL_EST_WINDOW = 250  # live normal-band window — MUST equal the walkforward's
                         # estimation window (Rule #65: artifact validates the
                         # exact formula that ships, single source of truth here)
BAND_PERCENTILES = {68: (16.0, 84.0), 95: (2.5, 97.5)}

# Big-move flag: volatility regime expanding when fast ATR >> slow ATR.
ATR_FAST, ATR_SLOW = 14, 50
ATR_EXPANSION_THRESHOLD = 1.25


def daily_returns(closes) -> np.ndarray:
    """Close-to-close % returns. closes: 1-D array-like of floats."""
    c = np.asarray(closes, dtype=float)
    if c.size < 2:
        return np.empty(0)
    return (c[1:] / c[:-1] - 1.0) * 100.0


def empirical_band(returns, coverage: int):
    """(lo, hi) percentile band for the given coverage (68 or 95), or None."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if coverage not in BAND_PERCENTILES or r.size == 0:
        return None
    lo_p, hi_p = BAND_PERCENTILES[coverage]
    return (float(np.percentile(r, lo_p)), float(np.percentile(r, hi_p)))


def band_summary(returns, min_n: int = MIN_SAMPLE):
    """{'n', 'band68', 'band95', 'median'} or None if sample below min_n."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if r.size < min_n:
        return None
    return {
        "n": int(r.size),
        "band68": [round(v, 2) for v in empirical_band(r, 68)],
        "band95": [round(v, 2) for v in empirical_band(r, 95)],
        "median": round(float(np.median(r)), 2),
    }


def split_event_normal(return_dates, returns, event_dates):
    """Split returns into (event_day_returns, normal_day_returns).

    return_dates: sequence of datetime.date aligned with returns (the date the
    return REALIZED on). event_dates: set of datetime.date expected to react.
    """
    r = np.asarray(returns, dtype=float)
    ev = set(event_dates)
    mask = np.array([d in ev for d in return_dates], dtype=bool)
    return r[mask], r[~mask]


def true_range(high, low, close) -> np.ndarray:
    """Wilder true range; element i uses close[i-1] (first element = high-low)."""
    h = np.asarray(high, dtype=float)
    l = np.asarray(low, dtype=float)
    c = np.asarray(close, dtype=float)
    prev_c = np.concatenate(([c[0]], c[:-1]))
    return np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))


def atr(high, low, close, n: int) -> np.ndarray:
    """Rolling-mean ATR. Entries before n-1 are NaN."""
    tr = true_range(high, low, close)
    out = np.full(tr.shape, np.nan)
    if tr.size >= n:
        kernel = np.ones(n) / n
        out[n - 1:] = np.convolve(tr, kernel, mode="valid")
    return out


def atr_expansion_ratio(high, low, close, fast: int = ATR_FAST, slow: int = ATR_SLOW):
    """Latest ATR(fast)/ATR(slow) ratio, or None if history too short."""
    if len(close) < slow + 1:
        return None
    fast_atr = atr(high, low, close, fast)[-1]
    slow_atr = atr(high, low, close, slow)[-1]
    if not np.isfinite(fast_atr) or not np.isfinite(slow_atr) or slow_atr <= 0:
        return None
    return float(fast_atr / slow_atr)


def walkforward_coverage(returns, est_window: int = 250):
    """Walk-forward OOS coverage test of the band formula.

    For each t >= est_window: estimate bands from returns[t-est_window:t]
    (strictly past data), then check whether returns[t] landed inside.
    Returns {'indices', 'inside68', 'inside95'} numpy arrays so callers can
    slice by event/flag classification, or None if history too short.
    """
    r = np.asarray(returns, dtype=float)
    n = r.size
    if n <= est_window:
        return None
    idx, in68, in95 = [], [], []
    for t in range(est_window, n):
        window = r[t - est_window:t]
        b68 = empirical_band(window, 68)
        b95 = empirical_band(window, 95)
        idx.append(t)
        in68.append(b68[0] <= r[t] <= b68[1])
        in95.append(b95[0] <= r[t] <= b95[1])
    return {
        "indices": np.array(idx),
        "inside68": np.array(in68, dtype=bool),
        "inside95": np.array(in95, dtype=bool),
    }


def coverage_pct(inside_mask) -> dict:
    """{'n', 'inside', 'coverage_pct'} from a boolean inside-band mask."""
    m = np.asarray(inside_mask, dtype=bool)
    n = int(m.size)
    inside = int(m.sum())
    return {
        "n": n,
        "inside": inside,
        "coverage_pct": round(inside / n * 100.0, 1) if n else None,
    }


def live_formula_walkforward(returns, is_event, normal_window: int = NORMAL_EST_WINDOW,
                             min_normal: int = MIN_SAMPLE,
                             min_event: int = MIN_EVENT_SAMPLE):
    """Day-by-day OOS replay of the EXACT live band formula (12 Jun 2026 fix).

    The live engine quotes, for each day:
      * normal days -> empirical band of the trailing `normal_window` NORMAL-day
        returns (min `min_normal` to quote at all);
      * event days  -> empirical band of ALL prior EVENT-day returns
        (min `min_event`, else no event band is quoted).
    This replays that estimator forward with strictly-prior data only, so the
    coverage it measures legitimizes exactly the bands the user sees (Rule #65 —
    a walkforward of a DIFFERENT formula validates nothing).

    returns/is_event: aligned arrays (is_event[k] = return k realized on an
    event reaction session). Returns dict of aligned per-tested-day arrays plus
    skipped_event_days (event days with too little prior event history), or
    None if nothing was testable.
    """
    r = np.asarray(returns, dtype=float)
    ev = np.asarray(is_event, dtype=bool)
    tested_idx, tested_ev, in68, in95 = [], [], [], []
    skipped_event = 0
    normal_hist, event_hist = [], []
    for k in range(r.size):
        if not np.isfinite(r[k]):
            continue
        if ev[k]:
            if len(event_hist) >= min_event:
                b68 = empirical_band(event_hist, 68)
                b95 = empirical_band(event_hist, 95)
                tested_idx.append(k)
                tested_ev.append(True)
                in68.append(b68[0] <= r[k] <= b68[1])
                in95.append(b95[0] <= r[k] <= b95[1])
            else:
                skipped_event += 1
            event_hist.append(float(r[k]))
        else:
            window = normal_hist[-normal_window:]
            if len(window) >= min_normal:
                b68 = empirical_band(window, 68)
                b95 = empirical_band(window, 95)
                tested_idx.append(k)
                tested_ev.append(False)
                in68.append(b68[0] <= r[k] <= b68[1])
                in95.append(b95[0] <= r[k] <= b95[1])
            normal_hist.append(float(r[k]))
    if not tested_idx:
        return None
    return {
        "indices": np.array(tested_idx, dtype=int),
        "is_event": np.array(tested_ev, dtype=bool),
        "inside68": np.array(in68, dtype=bool),
        "inside95": np.array(in95, dtype=bool),
        "skipped_event_days": int(skipped_event),
    }
