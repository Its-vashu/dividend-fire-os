"""
RESEARCH DB INGEST (P0.2) — populate outputs/data/research.db from the sources available NOW,
and record EVERY unavailable/partial source as an explicit data_gap (Rule #66, never silent).

HONEST SCOPE (the spec asks for 20y NSE bhavcopy incl delivery%, 2-source corp actions, TRI,
FII/DII, SAST 2015+, and point-in-time index constituents). What is genuinely obtainable offline
from a free source here:
  * bhavcopy OHLCV via yfinance (adjusted) — YES. delivery% — NO free feed -> recorded MISSING.
  * corp actions via yfinance (splits+dividends) — ONE source only -> agree=NULL, 2nd-source GAP.
  * index level via yfinance (^NSEI ...) — price index, NOT true TRI -> stored is_tri=0 (PROXY gap).
  * FII/DII — reuse the repo's cached fii_dii feed if present (short history) -> PARTIAL.
  * SAST/insider — no free structured feed -> schema only, MISSING.
  * point-in-time constituents — no free historical membership feed -> MISSING => the harness must
    run in survivorship-BOUNDS mode (it does). A current-membership snapshot + example delisted
    names are seeded so the mechanism is exercised.
All network calls live INSIDE functions (import stays offline-safe for CI). yfinance only —
price/index bars via shared.market_data.fetch_history (the validated read boundary, which
imports yfinance lazily), corp actions via a local yfinance import.
"""
from __future__ import annotations

import math
import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import research_db as rdb
from shared.market_data import fetch_history

# The research universe (reused by the acceptance runner). ORIG20 = the dip-hold quality set
# (matches dip_hold_oos.py / dip_generalization orig20); HELDOUT = a broader liquid set so the
# dip-vs-random control has out-of-set names, mirroring the reference experiment.
ORIG20 = [
    "COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
    "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
    "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET",
]
HELDOUT = [
    "SBILIFE", "HDFCBANK", "AXISBANK", "KOTAKBANK", "LT", "INFY", "TCS", "WIPRO",
    "HCLTECH", "SUNPHARMA", "CIPLA", "DRREDDY", "TATASTEEL", "JSWSTEEL", "HINDALCO",
    "TATAMOTORS", "M&M", "BAJFINANCE", "ASIANPAINT", "ULTRACEMCO", "GRASIM", "NMDC",
    "VEDL", "BHEL", "SAIL", "CONCOR", "BANKBARODA", "CANBK", "PNB", "IRCTC",
]
RESEARCH_UNIVERSE = ORIG20 + HELDOUT

# index level series to seed (yahoo ticker -> our index_name). Price indices (NOT TRI) -> PROXY gap.
INDEX_MAP = {"^NSEI": "NIFTY50", "^NSMIDCP": "NIFTY_MIDCAP", "^CNXIT": "NIFTY_IT", "^NSEBANK": "NIFTY_BANK"}

# a handful of REAL delisted/renamed NSE names, retained so survivorship logic is exercised
KNOWN_DELISTED = [
    ("YESBANK_OLD", "2020-03-13", "near-collapse/reconstruction", "example retained delisted symbol"),
    ("DHFL", "2020-06-01", "insolvency (NCLT)", "example retained delisted symbol"),
    ("RCOM", "2019-03-01", "insolvency", "example retained delisted symbol"),
]


def _yf():
    import yfinance as yf  # local import: network dep stays out of module import
    return yf


def _volume(v):
    """Volume as a float, or None when it is missing/non-finite.

    Deliberately NOT `float(v or 0)`: zero volume is a real, different fact (a session
    with no trades), so defaulting an unknown volume to 0 would fabricate one. A gap
    stays a gap — the column is nullable precisely for this.
    """
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f >= 0 else None


def ingest_prices(con, symbols=RESEARCH_UNIVERSE, period="10y") -> dict:
    """yfinance daily OHLCV -> bhavcopy. delivery% is NOT available free -> recorded MISSING.

    auto_adjust=False is DELIBERATE and load-bearing: this is the POINT-IN-TIME research
    panel. Corp actions live separately in `corp_actions` and are applied at USE time;
    baking yfinance's dividend back-adjustment into the stored bars would silently
    rewrite every historical price and make the panel non-PIT.

    Bars come through shared.market_data.fetch_history — THE validated read
    boundary — so a NaN / inf / non-positive OHLC row is DROPPED instead of being written
    into the research panel that every edge experiment is later measured against.
    """
    loaded, failed, rows_total = [], [], 0
    for s in symbols:
        # min_rows=200 preserves the previous `len(h) < 200 -> failed` short-history rule.
        h = fetch_history(s, period=period, required=("Open", "High", "Low", "Close"),
                          min_rows=200, auto_adjust=False)
        if h is None:
            failed.append(s)
            continue
        try:
            rows = []
            for dt, r in h.iterrows():
                rows.append((dt.strftime("%Y-%m-%d"), s, float(r["Open"]), float(r["High"]),
                             float(r["Low"]), float(r["Close"]), _volume(r.get("Volume")),
                             None, "yfinance"))
            rdb.upsert_bhavcopy(con, rows)
            rows_total += len(rows); loaded.append(s)
        except Exception:
            failed.append(s)
    rdb.record_gap(con, "yfinance", "bhavcopy",
                   "PARTIAL" if loaded else "MISSING",
                   f"OHLCV loaded for {len(loaded)}/{len(symbols)} names ({period}); "
                   f"delivery% UNAVAILABLE from free source (column NULL); full 20y NSE archive not scraped.")
    rdb.record_gap(con, "none_free", "bhavcopy_delivery_pct", "MISSING",
                   "delivery% needs NSE archive scrape (blocked on cloud IP) — column intentionally NULL.")
    return {"loaded": loaded, "failed": failed, "rows": rows_total}


def ingest_corp_actions(con, symbols=RESEARCH_UNIVERSE) -> dict:
    """yfinance splits + dividends -> corp_actions (ONE source; agree=NULL). Rule #66 second-source
    cross-check is a recorded GAP — the harness uses adjusted prices, but raw corp actions stay 1-source."""
    yf = _yf()
    n = 0
    for s in symbols:
        try:
            tk = yf.Ticker(f"{s}.NS")
            for dt, ratio in (tk.splits or {}).items():
                if ratio and ratio != 1.0:
                    rdb.upsert_corp_action(con, dt.strftime("%Y-%m-%d"), s, "split", float(ratio),
                                           "yfinance", None, "single-source; 2nd-source cross-check pending")
                    n += 1
            for dt, amt in (tk.dividends or {}).items():
                if amt:
                    rdb.upsert_corp_action(con, dt.strftime("%Y-%m-%d"), s, "dividend", float(amt),
                                           "yfinance", None, "single-source; 2nd-source cross-check pending")
                    n += 1
        except Exception:
            pass
    rdb.record_gap(con, "yfinance", "corp_actions", "PARTIAL",
                   "splits+dividends from ONE source (yfinance); Rule #66 2nd-source (NSE/BSE) "
                   "reconciliation + `agree` flag NOT yet populated.")
    return {"actions": n}


def ingest_indices(con, index_map=INDEX_MAP, period="max") -> dict:
    """yfinance index LEVELS -> index_tri (is_tri=0 = price return, NOT total return -> PROXY gap).

    auto_adjust=False stays explicit for the same PIT reason as ingest_prices (and it is a
    no-op for a price index — keeping it makes the intent auditable rather than accidental).
    M5: fetched through the validated read boundary; `suffix=None` because these are raw
    Yahoo index tickers ("^NSEI"), not NSE equity symbols.
    """
    loaded = []
    for tkr, name in index_map.items():
        # min_rows=100 preserves the previous `len(h) < 100 -> skip` short-history rule.
        h = fetch_history(tkr, period=period, suffix=None, required=("Close",),
                          min_rows=100, auto_adjust=False)
        if h is None:
            continue
        try:
            rows = [(dt.strftime("%Y-%m-%d"), name, float(r["Close"]), 0, f"yfinance:{tkr}")
                    for dt, r in h.iterrows()]
            rdb.upsert_index_tri(con, rows)
            loaded.append(name)
        except Exception:
            pass
    rdb.record_gap(con, "yfinance", "index_tri",
                   "PROXY" if loaded else "MISSING",
                   f"index PRICE-return levels loaded for {loaded}; true TRI (total-return, "
                   "dividends reinvested) needs NSE TRI files — stored is_tri=0.")
    return {"loaded": loaded}


def ingest_fii_dii(con) -> dict:
    """Reuse the repo's cached FII/DII feed if present (short history) -> PARTIAL."""
    p = os.path.join(_ROOT, "outputs", "cache", "fii_dii_cache.json")
    n = 0
    try:
        d = json.load(open(p, encoding="utf-8"))
        recs = d if isinstance(d, list) else (d.get("history") or d.get("data") or d.get("records") or [])
        rows = []
        for r in (recs or []):
            if not isinstance(r, dict):
                continue
            dt = r.get("date") or r.get("Date")
            if not dt:
                continue
            fii = r.get("fii") or r.get("fii_cash") or r.get("FII") or r.get("fii_net")
            dii = r.get("dii") or r.get("dii_cash") or r.get("DII") or r.get("dii_net")
            rows.append((str(dt)[:10], float(fii) if fii is not None else None,
                         float(dii) if dii is not None else None, "fii_dii_cache"))
        if rows:
            n = rdb.upsert_fii_dii(con, rows)
    except Exception:
        pass
    rdb.record_gap(con, "fii_dii_cache", "fii_dii", "PARTIAL" if n else "MISSING",
                   f"{n} rows from the repo FII/DII cache (recent only); 20y daily history not ingested.")
    return {"rows": n}


def seed_constituents(con) -> dict:
    """Seed a CURRENT Nifty-ish membership snapshot (to_date NULL) + example delisted names, and
    record that POINT-IN-TIME history is MISSING -> the harness must use survivorship-BOUNDS mode."""
    today = datetime.now().strftime("%Y-%m-%d")
    # current-only snapshot (from_date unknown -> a conservative early date; to_date NULL = current)
    for s in ORIG20:
        rdb.upsert_constituent(con, "NIFTY50_ISH", s, "2015-01-01", None, "current_snapshot")
    for sym, last, reason, note in KNOWN_DELISTED:
        rdb.add_delisted(con, sym, last, reason, note)
    rdb.record_gap(con, "none_free", "constituents", "MISSING",
                   "point-in-time index membership history NOT available free (NSE change PDFs). "
                   "Only a CURRENT snapshot is seeded -> backtests must use survivorship-BOUNDS mode.")
    rdb.record_gap(con, "manual", "insider_sast", "MISSING",
                   "SAST/insider disclosures 2015+ need a structured feed (not free) — schema only.")
    return {"current_snapshot": len(ORIG20), "delisted": len(KNOWN_DELISTED), "as_of": today}


def build(symbols=RESEARCH_UNIVERSE, price_period="10y") -> dict:
    """Full ingest run (network). Returns a provenance summary; also seeds gaps for anything skipped."""
    con = rdb.connect()
    rdb.seed_unknown_gaps(con)
    out = {"prices": ingest_prices(con, symbols, price_period),
           "corp_actions": ingest_corp_actions(con, symbols),
           "indices": ingest_indices(con),
           "fii_dii": ingest_fii_dii(con),
           "constituents": seed_constituents(con)}
    out["summary"] = rdb.summary(con)
    con.close()
    return out


if __name__ == "__main__":
    import json as _json
    res = build()
    print(_json.dumps({"prices_loaded": len(res["prices"]["loaded"]),
                       "rows": res["prices"]["rows"],
                       "indices": res["indices"]["loaded"],
                       "fii_dii_rows": res["fii_dii"]["rows"],
                       "counts": res["summary"]["counts"],
                       "gaps": [(g["table_name"], g["status"]) for g in res["summary"]["gaps"]]}, indent=2))
