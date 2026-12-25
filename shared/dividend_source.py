"""
shared/dividend_source.py — ONE Rule#66-correct dividend computation used by BOTH the canonical
dividend_roadmap_tracker and the holdings_dividend_verifier (DRY: no divergent per-share logic).

Fixes two real correctness bugs found 2026-07-11:
  (1) SPLIT-BASIS MIXING: yfinance `dividends` are RAW (not split-adjusted). Summing a pre-split
      dividend with a post-split one over-counts. -> split-adjust every dividend to the CURRENT
      share basis (divide by the product of split factors AFTER its ex-date).
  (2) RIGID 365d WINDOW edge-loss: a fixed today-anchored trailing-365d window can miss a dividend
      that fell just before the window (an interim payment) -> under-count. -> also compute a
      LAST-FULL-CYCLE figure (window ending at the most recent ex-date) as a robust recurring
      baseline, and flag divergence for the owner (Rule#66: surface, don't silently trust).

No network here (pure functions on yfinance-provided Series) so it is unit-testable offline.
"""
from datetime import datetime, timedelta


def _to_naive(ts):
    try:
        return ts.tz_localize(None) if getattr(ts, "tzinfo", None) else ts
    except Exception:
        return ts


def cumulative_split_after(ex_date, split_items):
    """product of split factors for splits strictly AFTER ex_date (to restate to current basis)."""
    f = 1.0
    for sd, factor in split_items:
        try:
            if factor and factor > 0 and _to_naive(sd) > _to_naive(ex_date):
                f *= float(factor)
        except Exception:
            continue
    return f


def split_adjusted_events(div_items, split_items):
    """return [(ex_date_naive, current_basis_amount_per_share), ...] sorted by date."""
    out = []
    for d, amt in div_items:
        dd = _to_naive(d)
        adj = float(amt) / cumulative_split_after(dd, split_items)
        out.append((dd, adj))
    out.sort(key=lambda x: x[0])
    return out


def compute_dividend(div_items, split_items, asof=None):
    """Return a dict with the Rule#66-correct per-share dividend figures.
      ttm_per_share            : split-adjusted trailing-365d from `asof` (actual recent income)
      recurring_per_share      : split-adjusted last full ~annual cycle ending at the last ex-date
                                 (robust to window-edge loss; the goal-projection figure)
      last_amount, last_ex     : most recent event (current basis)
      n_events_ttm             : events in the ttm window
      divergence_pct           : |recurring - ttm| / max(recurring, ttm) (flag if large)
      special_flag             : True if the largest single event >> the median (possible special)
    """
    asof = asof or datetime.now()
    asof = _to_naive(asof) if hasattr(asof, "tzinfo") else asof
    ev = split_adjusted_events(div_items, split_items)
    if not ev:
        return {"ttm_per_share": 0.0, "recurring_per_share": 0.0, "last_amount": 0.0,
                "last_ex": None, "n_events_ttm": 0, "divergence_pct": 0.0, "special_flag": False}
    # TTM (today-anchored)
    cutoff = asof - timedelta(days=365)
    ttm_ev = [(d, a) for d, a in ev if cutoff < _asdt(d) <= asof]
    ttm = round(sum(a for _, a in ttm_ev), 4)
    # recurring: window of 366 days ending at the LAST ex-date (captures a full cycle w/o edge loss)
    last_d, last_a = ev[-1]
    last_dt = _asdt(last_d)
    rec_cut = last_dt - timedelta(days=366)
    rec_ev = [(d, a) for d, a in ev if rec_cut < _asdt(d) <= last_dt]
    recurring = round(sum(a for _, a in rec_ev), 4)
    amounts = [a for _, a in ev[-8:] if a > 0]
    med = sorted(amounts)[len(amounts) // 2] if amounts else 0.0
    biggest = max((a for _, a in rec_ev), default=0.0)
    special = bool(med > 0 and biggest > 3.0 * med)
    base = max(recurring, ttm, 1e-9)
    div_pct = round(100 * abs(recurring - ttm) / base, 1)
    return {"ttm_per_share": ttm, "recurring_per_share": recurring,
            "last_amount": round(float(last_a), 4), "last_ex": str(last_d)[:10],
            "n_events_ttm": len(ttm_ev), "divergence_pct": div_pct, "special_flag": special}


def _asdt(d):
    """coerce a pandas Timestamp / datetime to a naive datetime for comparison."""
    try:
        return d.to_pydatetime().replace(tzinfo=None) if hasattr(d, "to_pydatetime") else (
            datetime(d.year, d.month, d.day) if hasattr(d, "year") else d)
    except Exception:
        return d
