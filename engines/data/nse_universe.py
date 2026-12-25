"""
NSE UNIVERSE MASTER — the FULL list of every NSE-listed equity.

WHY: one file with the whole market, so no quality or NEW stock is missed. NSE publishes the official equity
master publicly (EQUITY_L.csv, ~2400 symbols). This downloads it to one file + flags
RECENT LISTINGS so new names are never invisible.

HONEST SCOPE (Rule #5/#65): this is a COVERAGE / DISCOVERY universe (every listed name),
NOT the screened list. The screens work on the fixed 20-name list
(operator/penny names are deliberately excluded — Rule #5). Use this to: detect new
listings, confirm a symbol is even on NSE, and feed the broad mover/learning scan — never
as a list of candidates. Multi-source (NSE archives -> nsepython fallback). Pure parsers tested.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import data_path, write_json
from shared.http_fetch import get_text

NSE_EQUITY_CSV = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
RECENT_DAYS = 120
HTTP_TIMEOUT = 20
HTTP_RETRIES = 1        # KEEP LOW: hammering NSE reads as scraping and hardens the block
# The exact header pair NSE archives currently accepts — do not "improve" it blindly.
NSE_CSV_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*"}


# ----------------------------------------------------------------- pure parsers
def parse_equity_csv(text: str) -> list:
    """PURE. NSE EQUITY_L.csv text -> [{symbol, name, series, listing_date}]."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    hdr = [h.strip().upper() for h in rows[0]]

    def idx(name):
        return hdr.index(name) if name in hdr else None

    si, ni, sei, di = (idx("SYMBOL"), idx("NAME OF COMPANY"),
                       idx("SERIES"), idx("DATE OF LISTING"))
    if si is None:
        return []
    out = []
    for r in rows[1:]:
        if len(r) <= si or not r[si].strip():
            continue
        out.append({
            "symbol": r[si].strip().upper(),
            "name": (r[ni].strip() if ni is not None and len(r) > ni else ""),
            "series": (r[sei].strip() if sei is not None and len(r) > sei else ""),
            "listing_date": (r[di].strip() if di is not None and len(r) > di else ""),
        })
    return out


def recent_listings(records: list, today_iso: str, days: int = RECENT_DAYS) -> list:
    """PURE. Equities listed within the last `days` (the 'naya stock miss na ho' bit)."""
    try:
        td = datetime.strptime(str(today_iso)[:10], "%Y-%m-%d")
    except ValueError:
        return []
    out = []
    for r in records:
        ld = str(r.get("listing_date", "")).strip()
        for fmt in ("%d-%b-%Y", "%d-%B-%Y"):
            try:
                d = datetime.strptime(ld, fmt)
                break
            except ValueError:
                d = None
        if d is not None and 0 <= (td - d).days <= days:
            out.append(r)
    return sorted(out, key=lambda x: x.get("listing_date", ""), reverse=True)


# ----------------------------------------------------------------- network fetch
def fetch_nse_master() -> tuple[list, str]:
    """(records, source). NSE archives CSV primary; nsepython symbol-list fallback.

    HTTP goes through the D2 boundary (`shared.http_fetch`): bounded retries, explicit
    timeout, never raises, and None strictly means "no fresh CSV" — never a partial one.
    ([], "none") makes `build()` skip the write, so the previous master file survives.
    """
    text = get_text(NSE_EQUITY_CSV, timeout=HTTP_TIMEOUT, retries=HTTP_RETRIES,
                    headers=NSE_CSV_HEADERS)
    if text:
        recs = parse_equity_csv(text)
        if recs:
            return recs, "nse_archives_equity_l"
    try:
        import nsepython
        syms = nsepython.nse_eq_symbols()
        if syms:
            return [{"symbol": str(s).upper(), "name": "", "series": "EQ", "listing_date": ""}
                    for s in syms], "nsepython_fallback"
    except Exception:
        pass
    return [], "none"


def build(write: bool = True) -> dict:
    recs, source = fetch_nse_master()
    today = datetime.now().strftime("%Y-%m-%d")
    recents = recent_listings(recs, today) if recs else []
    eq_only = [r for r in recs if r.get("series", "EQ") in ("EQ", "BE", "")]
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": source,
        "count": len(recs),
        "eq_count": len(eq_only),
        "recent_listings_count": len(recents),
        "recent_listings": recents[:50],
        "note": ("Full list of NSE names. The screens do not run on it, they use the fixed "
                 "20-name list (Rule #5/#65). Use this for "
                 "new-listing detection + symbol coverage, never as a list of candidates."),
        "equities": recs,
    }
    if write and recs:
        write_json(data_path("nse_equity_master.json"), out)
    return out


def load_master() -> dict:
    """Read the saved master file (or empty)."""
    p = str(data_path("nse_equity_master.json"))
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pass
    return {"count": 0, "equities": [], "recent_listings": []}


if __name__ == "__main__":
    o = build()
    print(f"NSE master: {o['count']} equities ({o['eq_count']} EQ/BE) from {o['source']}")
    print(f"recent listings (<= {RECENT_DAYS}d): {o['recent_listings_count']}")
    for r in o["recent_listings"][:10]:
        print(f"  {r['symbol']:14} {r.get('listing_date',''):12} {r.get('name','')[:40]}")
