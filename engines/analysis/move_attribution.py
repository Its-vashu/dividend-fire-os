"""
MOVE ATTRIBUTION ENGINE — "kis ka kitna yogdan?" (why did a stock move?)

HONEST SCOPE:
  This EXPLAINS a move that ALREADY happened (forensic attribution) — that is
  reliable. It is NOT next-day prediction (we proved that is ~50%: walk-forward
  49%, LSTM 53.7%). Attribution can FEED a candidate scanner, but the move
  itself stays low-accuracy to forecast. We never dress up explanation as a
  guarantee.

FACTORS DECOMPOSED (per move day t):
  1. MARKET      — how much is just Nifty moving (move ~= nifty_ret * beta)
  2. SECTOR      — peers moved together (sector rotation), beyond the market
  3. VOLUME      — vol[t] vs its 20-day average
  4. OVERSOLD_BOUNCE — fell hard the prior days then snapped back
  5. GAP         — opened with a gap (overnight news/sentiment)
  6. BREAKOUT    — closed above the prior 20-day high (fresh demand)
  7. NEWS        — news-sentiment catalyst (approximate; uses current news)

OUTPUT: ranked contribution %, the dominant driver, and short notes
(e.g. "low-volume bounce — moves like this often fade").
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

from shared.market_data import DEFAULT_SUFFIX, fetch_history
from shared.paths import write_json

OUTPUT_FILE = "outputs/reports/move_attribution.json"
BIG_MOVE_PCT = 3.0   # what counts as a "big" day to auto-detect

# Columns the attribution / scan math actually reads off a stock bar.
BAR_COLS = ("Open", "High", "Close", "Volume")
# Index and peer series: only the close is read (returns / beta).
CLOSE_ONLY = ("Close",)
# Previous gate was `len(h) > 25`; the 20-day windows plus the prior-5d lookback
# need ~21 bars before the move day, so 26 stays the floor — now measured on
# CLEAN rows rather than on whatever the vendor happened to return.
MIN_BARS = 26

# Small sector peer map (extend as needed). Used to measure sector co-movement.
SECTOR_PEERS = {
    "PRINCEPIPE": ["SUPREMEIND", "ASTRAL", "FINPIPE", "APOLLOPIPE"],
    "SUPREMEIND": ["PRINCEPIPE", "ASTRAL", "FINPIPE"],
    "COALINDIA": ["NMDC", "GMDCLTD"],
    "NTPC": ["POWERGRID", "NHPC", "SJVN"],
    "BPCL": ["IOC", "HINDPETRO", "ONGC"],
    "HAL": ["BEL", "BDL", "MAZDOCK"],
    "BEL": ["HAL", "BDL", "MAZDOCK"],
    "TATASTEEL": ["JSWSTEEL", "SAIL", "JINDALSTEL"],
    "ICICIBANK": ["HDFCBANK", "AXISBANK", "KOTAKBANK"],
}


def _hist(sym, period="3mo", *, required=BAR_COLS, min_rows=MIN_BARS):
    """Validated daily bars, or None. Never raises (same contract as before).

    A2/M2: goes through the shared read boundary instead of a raw vendor pull.
    Every factor strength here is a ratio of bar values (vol/vol20, Open/prev
    Close, Close vs 20d High) — one NaN bar turns vol_ratio, the strengths and
    every contribution_pct into NaN, and those get written to
    move_attribution.json / mover_scan.json as if they were measurements.
    Indices ("^NSEI") take no .NS suffix, so the ticker is passed explicitly.
    """
    ticker = sym if sym.startswith("^") else f"{sym}{DEFAULT_SUFFIX}"
    return fetch_history(sym, ticker=ticker, period=period,
                         required=required, min_rows=min_rows)


def _beta(stock_ret, nifty_ret):
    common = stock_ret.index.intersection(nifty_ret.index)
    if len(common) < 30:
        return 1.0
    s, n = stock_ret.loc[common], nifty_ret.loc[common]
    var = np.var(n)
    return float(np.cov(s, n)[0, 1] / var) if var > 0 else 1.0


def attribute_move(symbol: str, date: str | None = None) -> dict:
    """
    Decompose one big move. If date is None, auto-pick the largest-magnitude day
    in the last ~10 sessions. Returns ranked factor contributions.
    """
    symbol = symbol.upper()
    h = _hist(symbol)
    if h is None:
        return {"error": "no_data", "symbol": symbol}

    h = h.copy()
    h["ret"] = h["Close"].pct_change() * 100
    h["vol20"] = h["Volume"].rolling(20).mean()

    # Pick the move day.
    if date:
        try:
            ti = h.index.get_indexer([np.datetime64(date)], method="nearest")[0]
        except Exception:
            ti = len(h) - 1
    else:
        recent = h["ret"].tail(10)
        ti = h.index.get_loc(recent.abs().idxmax())
    if ti < 21:
        return {"error": "not_enough_history_before_move", "symbol": symbol}

    row = h.iloc[ti]
    move = float(row["ret"])
    day = h.index[ti]
    direction = 1 if move >= 0 else -1

    # --- Market component (beta * nifty move that day) ---
    nif = _hist("^NSEI", "3mo", required=CLOSE_ONLY)
    market_comp = 0.0
    nifty_move = 0.0
    beta = 1.0
    if nif is not None:
        nif = nif.copy()
        nif["ret"] = nif["Close"].pct_change() * 100
        beta = _beta(h["ret"].dropna(), nif["ret"].dropna())
        if day in nif.index:
            nifty_move = float(nif.loc[day, "ret"])
            market_comp = beta * nifty_move

    # --- Sector co-movement (peers' avg move that day, beyond market) ---
    sector_move = 0.0
    peers = SECTOR_PEERS.get(symbol, [])
    peer_moves = []
    for p in peers:
        ph = _hist(p, "3mo", required=CLOSE_ONLY)   # only peer closes are read
        if ph is None:
            continue
        ph = ph.copy()
        ph["ret"] = ph["Close"].pct_change() * 100
        if day in ph.index:
            peer_moves.append(float(ph.loc[day, "ret"]))
    if peer_moves:
        sector_move = float(np.mean(peer_moves)) - nifty_move  # excess over market

    # --- Volume conviction ---
    vol_ratio = float(row["Volume"] / row["vol20"]) if row["vol20"] else 1.0

    # --- Oversold bounce (prior 5-day return) ---
    prior5 = float(h["ret"].iloc[ti - 5:ti].sum())

    # --- Gap at open ---
    prev_close = float(h["Close"].iloc[ti - 1])
    gap = (float(row["Open"]) / prev_close - 1) * 100 if prev_close else 0.0

    # --- Breakout above prior 20-day high ---
    prior20_high = float(h["High"].iloc[ti - 20:ti].max())
    broke_out = float(row["Close"]) > prior20_high

    # --- News sentiment (approximate; current news) ---
    news_score = 0.0
    news_titles = []
    try:
        from engines.data.news_catalyst_module import calculate_news_score
        ns = calculate_news_score(symbol, None)
        news_score = float(ns.get("score", 0))
        news_titles = [n.get("title", "") for n in ns.get("recent_news", [])[:2]]
    except Exception:
        pass

    # --- Score each factor's STRENGTH toward explaining the move ---
    # Strengths are non-negative "explanatory weight"; normalized to % below.
    f = {}
    f["MARKET"] = abs(market_comp) / (abs(move) + 1e-9) * 100 if direction == np.sign(market_comp or 1) else 0
    f["SECTOR"] = max(0.0, sector_move * direction) * 12
    f["VOLUME"] = max(0.0, (vol_ratio - 1.0)) * 40            # only HIGH volume adds conviction
    f["OVERSOLD_BOUNCE"] = max(0.0, -prior5 * direction) * 6  # fell then bounced (or rose then dropped)
    f["GAP"] = max(0.0, gap * direction) * 12
    f["BREAKOUT"] = 60.0 if (broke_out and direction > 0) else 0.0
    f["NEWS"] = max(0.0, news_score * direction) * 1.5

    total = sum(f.values()) or 1.0
    factors = sorted(
        [{"factor": k, "contribution_pct": round(v / total * 100, 1),
          "raw_strength": round(v, 1)} for k, v in f.items()],
        key=lambda x: -x["contribution_pct"],
    )
    dominant = factors[0]["factor"] if factors and factors[0]["contribution_pct"] > 0 else "UNCLEAR"

    # --- Notes on volume and news ---
    notes = []
    if vol_ratio < 0.9 and abs(move) >= 3:
        notes.append("low volume for a big move")
    elif vol_ratio >= 1.8:
        notes.append("high volume: 1.8 times the 20-day average or more")
    if f["OVERSOLD_BOUNCE"] / total > 0.3:
        notes.append("mostly a rebound after a fall")
    if broke_out and vol_ratio >= 1.5:
        notes.append("above its 20-day high on high volume")
    if abs(news_score) < 5:
        notes.append("no strong news catalyst found")

    result = {
        "symbol": symbol,
        "move_date": str(day.date()),
        "move_pct": round(move, 2),
        "context": {
            "nifty_move_pct": round(nifty_move, 2), "beta": round(beta, 2),
            "sector_excess_move_pct": round(sector_move, 2),
            "volume_vs_20d": round(vol_ratio, 2),
            "prior_5d_return_pct": round(prior5, 2),
            "gap_pct": round(gap, 2),
            "broke_20d_high": broke_out,
            "news_score": news_score, "news_titles": news_titles,
        },
        "attribution": factors,
        "dominant_driver": dominant,
        "conviction_notes": notes,
    }
    return result


SCAN_UNIVERSE = [
    "COALINDIA", "NTPC", "BPCL", "IOC", "GAIL", "ONGC", "POWERGRID", "PFC", "RECLTD",
    "HAL", "BEL", "BDL", "TATASTEEL", "JSWSTEEL", "SAIL", "NMDC", "HINDZINC",
    "RELIANCE", "ICICIBANK", "HDFCBANK", "AXISBANK", "BHARTIARTL", "MARUTI",
    "TATAMOTORS", "TITAN", "SUPREMEIND", "ASTRAL", "PRINCEPIPE",
]


def _rsi14(close):
    d = close.diff()
    g = d.clip(lower=0).rolling(14).mean()
    l = (-d.clip(upper=0)).rolling(14).mean()
    rs = g / l.replace(0, np.nan)
    return float((100 - 100 / (1 + rs)).iloc[-1])


def scan_setups(universe=None) -> dict:
    """
    Ranks stocks by how unusual today's move is. This says nothing about
    tomorrow: next-day direction was a coin flip in our tests.

    The score adds: volume building, breakout proximity (near 20d high),
    above 200MA (uptrend), positive news, NOT-already-overextended RSI.
    Adds a flag when a recent rise came on low volume.
    """
    universe = universe or SCAN_UNIVERSE
    rows = []
    for sym in universe:
        h = _hist(sym, "6mo")
        if h is None or len(h) < 60:
            continue
        h = h.copy()
        close = h["Close"]
        vol_ratio = float(h["Volume"].iloc[-1] / h["Volume"].rolling(20).mean().iloc[-1])
        ma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else float(close.mean())
        price = float(close.iloc[-1])
        high20 = float(h["High"].iloc[-21:-1].max())
        near_breakout = price >= high20 * 0.98
        rsi = _rsi14(close)
        last3 = float(close.pct_change().iloc[-3:].sum() * 100)

        try:
            from engines.data.news_catalyst_module import calculate_news_score
            news = float(calculate_news_score(sym, None).get("score", 0))
        except Exception:
            news = 0.0

        score = 0.0
        score += min(40, max(0, (vol_ratio - 1) * 40))      # volume building
        score += 20 if near_breakout else 0                 # breakout proximity
        score += 15 if price > ma200 else 0                 # uptrend
        score += min(15, max(0, news))                      # news catalyst
        score += 10 if 45 <= rsi <= 65 else 0               # room to run (not overbought)

        conviction = "HIGH" if score >= 60 else ("MEDIUM" if score >= 40 else "LOW")
        flag = ""
        if last3 > 3 and vol_ratio < 1.0:
            flag = "recent rise on low volume"
        rows.append({
            "symbol": sym, "price": round(price, 2), "score": round(score, 1),
            "conviction": conviction, "vol_vs_20d": round(vol_ratio, 2),
            "near_20d_high": near_breakout, "above_200ma": price > ma200,
            "rsi": round(rsi, 0), "news": news, "last3d_pct": round(last3, 1),
            "flag": flag,
        })
    rows.sort(key=lambda r: -r["score"])
    out = {"date": datetime.now().isoformat(), "universe": len(rows), "candidates": rows}
    try:
        os.makedirs("outputs/reports", exist_ok=True)
        write_json("outputs/reports/mover_scan.json", out)
    except Exception:
        pass
    return out


def run(symbol: str = "SUPREMEIND", date: str | None = None) -> dict:
    out = attribute_move(symbol, date)
    try:
        os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
        write_json(OUTPUT_FILE, out)
    except Exception:
        pass
    return out


def _bar(pct):
    return "#" * int(pct / 4)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="SUPREMEIND")
    ap.add_argument("--date", default=None)
    args = ap.parse_args()

    r = run(args.symbol, args.date)
    if "error" in r:
        print(r)
        return
    print("=" * 70)
    print(f"WHY did {r['symbol']} move {r['move_pct']:+.2f}% on {r['move_date']}?")
    print("=" * 70)
    c = r["context"]
    print(f"  Nifty {c['nifty_move_pct']:+.2f}% (beta {c['beta']}) | "
          f"sector excess {c['sector_excess_move_pct']:+.2f}% | vol {c['volume_vs_20d']}x")
    print(f"  prior 5d {c['prior_5d_return_pct']:+.2f}% | gap {c['gap_pct']:+.2f}% | "
          f"20d-high breakout {c['broke_20d_high']} | news {c['news_score']}")
    print("\n  CONTRIBUTION CHART:")
    for a in r["attribution"]:
        if a["contribution_pct"] > 0:
            print(f"    {a['factor']:<16} {a['contribution_pct']:>5.1f}%  {_bar(a['contribution_pct'])}")
    print(f"\n  DOMINANT DRIVER: {r['dominant_driver']}")
    for n in r["conviction_notes"]:
        print(f"  ! {n}")


if __name__ == "__main__":
    main()
