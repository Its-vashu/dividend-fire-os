"""
DAILY MULTI-CAP MOVERS + ATTRIBUTION + DATA STORE.

WHAT THIS DOES:
  For a given trading day, across LARGE / MID / SMALL cap universes, find the
  top movers + top losers, and ATTRIBUTE each move across factors
  (MARKET / VOLUME / OVERSOLD_BOUNCE / GAP / BREAKOUT / SECTOR). Append every
  row to a date-stamped store so a training dataset accumulates over time.

STORAGE:
  outputs/data/move_history.jsonl   -- append-only, one JSON line per stock-day
                                       (date, cap, type, symbol, move%, factors).
                                       Load for training with pd.read_json(lines=True).
  outputs/data/daily_moves_<date>.json -- per-day snapshot.

DATE RANGE:
  - Daily: append today's session.
  - Backfill: backfill(start, end) walks historical sessions (slow). 2-3 years of
    daily movers is plenty to learn factor patterns without ancient regimes.

HONEST: attribution EXPLAINS moves (reliable). It does NOT make next-day
prediction better than ~50% — more factors = more overfitting risk, not more
edge. This store is for UNDERSTANDING + filtering, not a real-money green light.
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

from engines.data.comprehensive_universe import UNIVERSE
from shared.market_data import DEFAULT_SUFFIX, fetch_history
from shared.paths import write_json

STORE_JSONL = "outputs/data/move_history.jsonl"
SNAPSHOT_DIR = "outputs/data"

# Columns _light_attribution actually reads off a stock bar.
BAR_COLS = ("Open", "High", "Close", "Volume")
# The Nifty series is only used for its close-to-close returns.
CLOSE_ONLY = ("Close",)
# Previous gate was `len(h) > 25`; _light_attribution needs 21 bars of lookback
# before the move day. Now measured on CLEAN rows, not raw vendor rows.
MIN_BARS = 26


def get_caps() -> dict:
    """{LARGE/MID/SMALL: [unique symbols]} from comprehensive_universe."""
    def uniq(*keys):
        out = []
        for k in keys:
            for s in UNIVERSE.get(k, []):
                if s not in out:
                    out.append(s)
        return out
    return {
        "LARGE": uniq("LARGE_CAP_PREMIUM", "LARGE_CAP_VALUE"),
        "MID":   uniq("MID_CAP_PREMIUM", "MID_CAP_GROWTH"),
        "SMALL": uniq("SMALL_CAP_QUALITY", "SMALL_CAP_SPECULATIVE"),
    }


def _hist(sym, period="3mo", *, required=BAR_COLS, min_rows=MIN_BARS):
    """Validated daily bars, or None. Never raises (same contract as before).

    A2/M2: goes through the shared read boundary instead of a raw vendor pull.
    Every row this engine emits is appended PERMANENTLY to move_history.jsonl as
    training data — a NaN bar would make move_pct / vol_vs_20d / the whole
    contributions dict NaN and bake that into the store forever.
    Indices ("^NSEI") take no .NS suffix, so the ticker is passed explicitly.
    """
    ticker = sym if sym.startswith("^") else f"{sym}{DEFAULT_SUFFIX}"
    return fetch_history(sym, ticker=ticker, period=period,
                         required=required, min_rows=min_rows)


def _move_index(h, date):
    """Return integer position of `date` (nearest) in h, or last row if None."""
    if not date:
        return len(h) - 1
    try:
        return int(h.index.get_indexer([np.datetime64(date)], method="nearest")[0])
    except Exception:
        return len(h) - 1


def _light_attribution(h, ti, nifty_move, beta) -> dict:
    """
    Fast attribution from already-fetched data (no extra network).
    Factors: MARKET / VOLUME / OVERSOLD_BOUNCE / GAP / BREAKOUT.
    """
    if ti < 21:
        return {}
    row = h.iloc[ti]
    move = (row["Close"] / h["Close"].iloc[ti - 1] - 1) * 100
    direction = 1 if move >= 0 else -1
    vol20 = h["Volume"].iloc[ti - 20:ti].mean()
    vol_ratio = float(row["Volume"] / vol20) if vol20 else 1.0
    prior5 = float((h["Close"].iloc[ti - 1] / h["Close"].iloc[ti - 6] - 1) * 100) if ti >= 6 else 0.0
    gap = float((row["Open"] / h["Close"].iloc[ti - 1] - 1) * 100)
    prior20_high = float(h["High"].iloc[ti - 20:ti].max())
    broke = bool(row["Close"] > prior20_high)
    market_comp = beta * nifty_move

    f = {
        "MARKET": abs(market_comp) / (abs(move) + 1e-9) * 100 if direction == np.sign(market_comp or 1) else 0,
        "VOLUME": max(0.0, vol_ratio - 1.0) * 40,
        "OVERSOLD_BOUNCE": max(0.0, -prior5 * direction) * 6,
        "GAP": max(0.0, gap * direction) * 12,
        "BREAKOUT": 60.0 if (broke and direction > 0) else 0.0,
    }
    total = sum(f.values()) or 1.0
    contrib = {k: round(v / total * 100, 1) for k, v in f.items()}
    dominant = max(contrib, key=contrib.get) if any(contrib.values()) else "UNCLEAR"
    return {
        "move_pct": round(float(move), 2),
        "vol_vs_20d": round(vol_ratio, 2),
        "prior5d_pct": round(prior5, 2),
        "gap_pct": round(gap, 2),
        "broke_20d_high": broke,
        "contributions": contrib,
        "dominant": dominant,
        "low_conviction": bool(vol_ratio < 0.9 and abs(move) >= 3),
    }


def analyze_day(date: str | None = None, top_n: int = 5) -> dict:
    """Top movers+losers per cap with attribution; append to the store."""
    caps = get_caps()

    # Nifty once (for the MARKET factor).
    nif = _hist("^NSEI", "6mo", required=CLOSE_ONLY)
    nif_ret = (nif["Close"].pct_change() * 100) if nif is not None else None

    rows = []
    per_cap = {}
    for cap, syms in caps.items():
        scored = []
        for sym in syms:
            h = _hist(sym)
            if h is None or len(h) < 30:
                continue
            ti = _move_index(h, date)
            if ti < 21:
                continue
            move = float((h["Close"].iloc[ti] / h["Close"].iloc[ti - 1] - 1) * 100)
            day = h.index[ti]
            # beta + that day's nifty move
            beta, nmove = 1.0, 0.0
            if nif_ret is not None:
                common = h["Close"].pct_change().dropna().index.intersection(nif_ret.dropna().index)
                if len(common) > 30:
                    s = (h["Close"].pct_change() * 100).loc[common]
                    n = nif_ret.loc[common]
                    var = np.var(n)
                    beta = float(np.cov(s, n)[0, 1] / var) if var > 0 else 1.0
                if day in nif_ret.index:
                    nmove = float(nif_ret.loc[day])
            attr = _light_attribution(h, ti, nmove, beta)
            scored.append({"symbol": sym, "move": move, "date": str(day.date()),
                           "attr": attr, "beta": round(beta, 2), "nifty_move": round(nmove, 2)})
        if not scored:
            continue
        scored.sort(key=lambda x: -x["move"])
        movers = scored[:top_n]
        losers = scored[-top_n:][::-1]
        per_cap[cap] = {"movers": movers, "losers": losers}
        for typ, lst in (("MOVER", movers), ("LOSER", losers)):
            for r in lst:
                rows.append({
                    "date": r["date"], "cap": cap, "type": typ, "symbol": r["symbol"],
                    "move_pct": round(r["move"], 2), "beta": r["beta"],
                    "nifty_move": r["nifty_move"],
                    "dominant": r["attr"].get("dominant"),
                    "contributions": r["attr"].get("contributions"),
                    "vol_vs_20d": r["attr"].get("vol_vs_20d"),
                    "low_conviction": r["attr"].get("low_conviction"),
                })

    _append_store(rows)
    snap_date = rows[0]["date"] if rows else (date or "latest")
    snapshot = {"date": snap_date, "generated_at": datetime.now().isoformat(),
                "rows": len(rows), "per_cap": per_cap}
    try:
        os.makedirs(SNAPSHOT_DIR, exist_ok=True)
        write_json(f"{SNAPSHOT_DIR}/daily_moves_{snap_date}.json", snapshot)
    except Exception:
        pass
    return {"date": snap_date, "rows_stored": len(rows), "caps": list(per_cap.keys()),
            "store": STORE_JSONL}


def _append_store(rows):
    """Append rows to JSONL, de-duped by (date, symbol)."""
    if not rows:
        return
    seen = set()
    if os.path.exists(STORE_JSONL):
        try:
            with open(STORE_JSONL, encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                        seen.add((d.get("date"), d.get("symbol")))
                    except Exception:
                        pass
        except Exception:
            pass
    os.makedirs(os.path.dirname(STORE_JSONL), exist_ok=True)
    with open(STORE_JSONL, "a", encoding="utf-8") as f:
        for r in rows:
            if (r["date"], r["symbol"]) not in seen:
                f.write(json.dumps(r, default=str) + "\n")
                seen.add((r["date"], r["symbol"]))


def run(date: str | None = None, top_n: int = 5) -> dict:
    return analyze_day(date, top_n)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args()
    out = analyze_day(args.date, args.top)
    print(json.dumps(out, indent=2, default=str))
    # pretty per-cap print of last snapshot
    snap = f"{SNAPSHOT_DIR}/daily_moves_{out['date']}.json"
    if os.path.exists(snap):
        data = json.load(open(snap, encoding="utf-8"))
        for cap, d in data["per_cap"].items():
            print(f"\n=== {cap} CAP — {out['date']} ===")
            for typ in ("movers", "losers"):
                print(f"  {typ.upper()}:")
                for r in d[typ]:
                    a = r["attr"]
                    lc = " [LOW-CONV]" if a.get("low_conviction") else ""
                    print(f"    {r['symbol']:<12} {r['move']:+6.2f}%  dom={a.get('dominant'):<16} vol={a.get('vol_vs_20d')}x{lc}")


if __name__ == "__main__":
    main()
