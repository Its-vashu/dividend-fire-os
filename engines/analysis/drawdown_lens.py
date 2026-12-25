"""
PRICE FALL LENS — did the price fall alone, or did the profit fall with it?

A share that is 60% below its peak looks cheap. If its yearly profit fell 40% in the same
years, most of that fall has a reason. This lens looks at a stock two ways and labels
which case it is:

  1. PRICE: how far below its multi-year (5Y) peak is it? (drawdown)
  2. EARNINGS: are profits GROWING, FLAT, or DECLINING? (yfinance net income trend)

  -> within ~15% of peak        => NEAR_PEAK
  -> down a lot + earnings DOWN => VALUE_TRAP  (the profit fell too)
  -> down a lot + earnings OK   => QUALITY_DIP (the profit held up)

Rule #65-safe: this is a DIAGNOSTIC of price-vs-fundamentals, NOT a prediction of where the
price goes next.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import output_path, write_json

NEAR_PEAK_PCT = -15.0     # within 15% of 5Y peak = "near peak"
DEEP_DROP_PCT = -25.0     # >25% below peak = a real drawdown worth classifying
# Fewest daily bars we will call a "drawdown from peak" at all. Below this the peak is a
# few weeks of noise, not a multi-year high, so the row reports UNKNOWN instead.
MIN_BARS = 30


# ----------------------------------------------------------------- pure logic (tested)
def earnings_trend(net_incomes: list) -> str:
    """net_incomes = NEWEST-first list of yearly net income. Returns trend label.
    GROWING if latest clearly > oldest, DECLINING if latest clearly < oldest, else FLAT.
    UNKNOWN if <2 usable points."""
    vals = [float(x) for x in net_incomes if x is not None]
    if len(vals) < 2:
        return "UNKNOWN"
    latest, oldest = vals[0], vals[-1]
    if oldest == 0:
        return "UNKNOWN"
    chg = (latest - oldest) / abs(oldest)
    if chg <= -0.15:
        return "DECLINING"
    if chg >= 0.15:
        return "GROWING"
    return "FLAT"


def classify(drawdown_pct: float, trend: str) -> dict:
    """PURE. drawdown_pct is negative (e.g. -61.5). trend from earnings_trend()."""
    if drawdown_pct is None:
        return {"label": "UNKNOWN", "verdict": "data missing"}
    if drawdown_pct > NEAR_PEAK_PCT:
        return {"label": "NEAR_PEAK",
                "verdict": "Close to its 5-year high"}
    if drawdown_pct > DEEP_DROP_PCT:
        return {"label": "MILD_DIP",
                "verdict": "Somewhat below its 5-year high"}
    # deep drop (>25% below peak): earnings decide dip vs trap
    if trend == "DECLINING":
        return {"label": "VALUE_TRAP",
                "verdict": "Far below its 5-year high, and the yearly profit fell too"}
    if trend in ("GROWING", "FLAT"):
        return {"label": "QUALITY_DIP",
                "verdict": "Far below its 5-year high, while the yearly profit held up"}
    return {"label": "DEEP_DROP_UNKNOWN_EARNINGS",
            "verdict": "Far below its 5-year high, profit data missing"}


# ----------------------------------------------------------------- yfinance (network)
def analyze_symbol(symbol: str) -> dict:
    """5Y drawdown-from-peak + earnings trend + dip/trap label for one NSE symbol."""
    out = {"symbol": symbol}
    # Price bars come through the validated read boundary. `Close` is the
    # only column this maths touches (max / idxmax / last), so that is the whole `required`
    # contract; a NaN or non-positive close would otherwise become a fake peak or a fake
    # -100% drawdown. None = not enough trustworthy bars -> UNKNOWN, never a guessed peak.
    h = fetch_history(symbol, period="5y", required=("Close",), min_rows=MIN_BARS)
    if h is None:
        return {**out, "label": "UNKNOWN",
                "verdict": f"insufficient trustworthy price history (<{MIN_BARS} clean bars)"}
    peak = float(h["Close"].max())
    peak_date = h["Close"].idxmax().date().isoformat()
    cur = float(h["Close"].iloc[-1])
    dd = round((cur / peak - 1) * 100, 1)
    out.update({"peak": round(peak), "peak_date": peak_date, "price": round(cur),
                "drawdown_pct": dd, "bars": int(len(h))})
    # earnings trend (newest-first). Fundamentals are metadata, not bars — still yfinance.
    nis = []
    try:
        import yfinance as yf
        stmt = yf.Ticker(f"{symbol}.NS").income_stmt
        if stmt is not None and "Net Income" in stmt.index:
            nis = [float(v) for v in stmt.loc["Net Income"].values[:4]
                   if v is not None and v == v]  # drop NaN
    except Exception:
        nis = []
    trend = earnings_trend(nis)
    out["earnings_trend"] = trend
    if nis:
        out["net_income_cr"] = [round(v / 1e7) for v in nis]
    out.update(classify(out.get("drawdown_pct"), trend))
    return out


def round_trip(cost: float, peak: float, now: float) -> dict:
    """PURE. Round trip in numbers: gain you HAD at the peak vs gain you have NOW,
    and how much of it you gave back by holding through the decline."""
    if not cost or cost <= 0 or peak is None or now is None:
        return {}
    gain_at_peak = round((peak / cost - 1) * 100, 1)
    gain_now = round((now / cost - 1) * 100, 1)
    given_back = round(gain_at_peak - gain_now, 1)
    return {
        "gain_at_peak_pct": gain_at_peak,
        "gain_now_pct": gain_now,
        "given_back_pts": given_back,
        # a winner that round-tripped: was up big, now barely up / down
        "round_tripped": bool(gain_at_peak >= 50 and given_back >= 40),
    }


def build(symbols: list = None, write: bool = True) -> dict:
    """Run the lens over the user's holdings (or a given list)."""
    cost_by = {}
    if symbols is None:
        try:
            from shared import holdings_store as hs
            hold = hs.as_holdings()
            symbols = sorted({h["symbol"] for h in hold})
            cost_by = {h["symbol"]: h.get("avg_price") for h in hold}
        except Exception:
            symbols = []
    rows = [analyze_symbol(s) for s in symbols]
    # enrich with the cost-basis round-trip (gain-at-peak vs gain-now)
    for r in rows:
        c = cost_by.get(r.get("symbol"))
        if c and r.get("peak") and r.get("price"):
            r.update(round_trip(c, r["peak"], r["price"]))
    order = {"VALUE_TRAP": 0, "DEEP_DROP_UNKNOWN_EARNINGS": 1, "QUALITY_DIP": 2,
             "MILD_DIP": 3, "NEAR_PEAK": 4, "UNKNOWN": 5}
    rows.sort(key=lambda r: order.get(r.get("label"), 9))
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(rows),
        "traps": [r["symbol"] for r in rows if r.get("label") == "VALUE_TRAP"],
        "rows": rows,
        "lesson": ("A lower price is not the same as a cheaper share. Example: if the price falls "
                   "60% and the yearly profit falls 40%, most of the fall has a reason. This page "
                   "puts both numbers side by side. It does not say where the price goes next."),
    }
    if write:
        write_json(output_path("drawdown_lens.json", "reports"), out)
    return out


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    o = build()
    print(f"DIP vs VALUE-TRAP lens — {o['count']} holdings ({len(o['traps'])} traps)")
    for r in o["rows"]:
        print(f"  {r['symbol']:<12} {str(r.get('drawdown_pct','?')):>7}% from peak  "
              f"earnings={r.get('earnings_trend','?'):<9} -> {r.get('label')}")
