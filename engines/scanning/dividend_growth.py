"""
DIVIDEND GROWTH TRACKER — the dividend TRAJECTORY (not the snapshot).

WHY: a dividend-FIRE portfolio compounds on
dividend GROWTH, not current yield. The system tracked the snapshot (current ₹/mo) but not
the trajectory — so a falling-dividend trap (e.g. COALINDIA's −20.7% 5y CAGR) only showed up
in the safety radar, never as a positive "is my income compounding?" view. This engine adds:
  * Yield-on-Cost PROGRESSION — how YoC has grown since you bought (the real compounding story)
  * Dividend CAGR per holding — over COMPLETE calendar years (partial current year excluded)
  * Grower / Flat / Shrinker classification — capital-preservation: shrinkers = trap watch
  * Portfolio-level dividend CAGR + grower mix

HONEST (Rule #65): pure history math — NO forecast. CAGR is computed from actually-paid
dividends (yfinance), complete years only. Portfolio YoC reads the canonical roadmap value
(Rule #67 — not recomputed). Per-stock dividend CAGR here is the authoritative dividend-growth
view; dividend_safety uses a rougher internal signal for its cut-radar (different purpose).
Pure core is unit-testable offline; gather() does the yfinance fetch.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

GROW_PCT = 3.0       # CAGR >= +3%/yr = GROWING; <= -3% = SHRINKING; between = FLAT


# ----------------------------------------------------------------- PURE math
def complete_year_divs(div_by_year: dict, current_year: int) -> dict:
    """Drop the current (partial) calendar year so CAGR/progression use full years only."""
    return {int(y): float(v) for y, v in (div_by_year or {}).items() if int(y) < int(current_year)}


def dividend_cagr(div_by_year: dict, current_year: int):
    """CAGR of dividend/share over complete years -> (cagr_pct|None, first_year, last_year, span).
    None when <2 complete years or first year is zero (can't annualize)."""
    cy = complete_year_divs(div_by_year, current_year)
    years = sorted(cy)
    if len(years) < 2:
        return None, None, None, 0
    first_y, last_y = years[0], years[-1]
    first_v, last_v = cy[first_y], cy[last_y]
    span = last_y - first_y
    if span <= 0 or first_v <= 0 or last_v <= 0:
        return None, first_y, last_y, span
    cagr = ((last_v / first_v) ** (1.0 / span) - 1.0) * 100.0
    return round(cagr, 1), first_y, last_y, span


def yoc_progression(div_by_year: dict, buy_avg, current_year: int, n: int = 5) -> list:
    """Yield-on-cost per complete year for the last n years = annual_div_ps(year) / buy_avg."""
    cy = complete_year_divs(div_by_year, current_year)
    ba = float(buy_avg or 0)
    out = []
    for y in sorted(cy)[-n:]:
        yoc = round(cy[y] / ba * 100, 2) if ba > 0 else None
        out.append({"year": y, "annual_div_ps": round(cy[y], 2), "yoc_pct": yoc})
    return out


def classify_grower(cagr):
    if cagr is None:
        return "UNKNOWN"
    if cagr >= GROW_PCT:
        return "GROWING"
    if cagr <= -GROW_PCT:
        return "SHRINKING"
    return "FLAT"


# ----------------------------------------------------------------- gather + build
def _div_by_year(symbol: str) -> dict:
    """Actually-paid dividends grouped by calendar year (yfinance). {} on any failure."""
    try:
        import yfinance as yf
        dv = yf.Ticker(f"{symbol}.NS").dividends
        if dv is None or len(dv) == 0:
            return {}
        if dv.index.tz is not None:
            dv.index = dv.index.tz_localize(None)
        by = {}
        for ts, v in dv.items():
            by[ts.year] = by.get(ts.year, 0.0) + float(v)
        return by
    except Exception:
        return {}


def gather() -> dict:
    rm = {}
    p = os.path.join(_ROOT, "outputs", "reports", "dividend_roadmap.json")
    if os.path.exists(p):
        try:
            rm = json.load(open(p, encoding="utf-8"))
        except Exception:
            rm = {}
    per = (rm.get("current_state") or {}).get("per_stock") or []
    cur_year = datetime.now().year

    rows, growing, flat, shrinking, unknown = [], 0, 0, 0, 0
    weighted_cagr_num = weighted_cagr_den = 0.0
    for s in per:
        sym = s.get("symbol")
        shares = float(s.get("shares") or 0)
        invested = float(s.get("invested") or 0)
        buy_avg = round(invested / shares, 2) if shares > 0 else 0.0
        by = _div_by_year(sym)
        cagr, fy, ly, span = dividend_cagr(by, cur_year)
        prog = yoc_progression(by, buy_avg, cur_year)
        cls = classify_grower(cagr)
        if cls == "GROWING":
            growing += 1
        elif cls == "FLAT":
            flat += 1
        elif cls == "SHRINKING":
            shrinking += 1
        else:
            unknown += 1
        ann = float(s.get("annual_dividend") or 0)
        if cagr is not None and ann > 0:
            weighted_cagr_num += cagr * ann
            weighted_cagr_den += ann
        rows.append({
            "symbol": sym,
            "buy_avg": buy_avg,
            "current_yoc_pct": s.get("yield_on_cost"),
            "current_yield_pct": s.get("current_yield"),
            "dividend_cagr_pct": cagr,
            "cagr_span": (f"{fy}-{ly}" if fy else None),
            "class": cls,
            "annual_dividend": ann,
            "yoc_progression": prog,
        })

    rows.sort(key=lambda r: (r["dividend_cagr_pct"] is None, -(r["dividend_cagr_pct"] or -999)))
    portfolio_yoc = (rm.get("current_state") or {}).get("yield_on_cost")
    port_cagr = round(weighted_cagr_num / weighted_cagr_den, 1) if weighted_cagr_den > 0 else None
    shrinkers = [r["symbol"] for r in rows if r["class"] == "SHRINKING"]
    return {
        "rows": rows,
        "count": len(rows),
        "portfolio_yield_on_cost": portfolio_yoc,
        "portfolio_dividend_cagr_pct": port_cagr,
        "mix": {"growing": growing, "flat": flat, "shrinking": shrinking, "unknown": unknown},
        "shrinkers": shrinkers,
    }


def build(write: bool = True) -> dict:
    g = gather()
    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/scanning/dividend_growth.py",
                          canonical_source="dividend_roadmap.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/scanning/dividend_growth.py"}
    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        **g,
        "note": ("Dividend GROWTH trajectory: yield-on-cost progression + dividend CAGR (complete "
                 "years only) + grower/shrinker mix. History math, NOT a forecast (Rule #65). "
                 "Shrinkers = dividend-trap watch (capital preservation). Portfolio YoC read from "
                 "canonical roadmap (Rule #67)."),
    }
    if write:
        write_json(output_path("dividend_growth.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"DIVIDEND GROWTH ({out['generated']} IST) — portfolio CAGR {out['portfolio_dividend_cagr_pct']}% / "
          f"YoC {out['portfolio_yield_on_cost']}% · mix {out['mix']}")
    for r in out["rows"][:12]:
        print(f"  {r['symbol']:12} CAGR {str(r['dividend_cagr_pct']):>6}% [{r['class']:9}] "
              f"YoC {r['current_yoc_pct']}% ({r['cagr_span']})")
    if out["shrinkers"]:
        print("  SHRINKERS (trap watch):", out["shrinkers"])


if __name__ == "__main__":
    _print(build())
