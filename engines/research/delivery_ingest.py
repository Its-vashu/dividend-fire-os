"""
NSE delivery-% ingest -> updates research.db bhavcopy.delivery_pct (P1.3 PHASE 1). The daily bhavcopy
CSV has NO delivery data; it lives in two sanctioned NSE files, auto-selected by date:
  * 2016-2019 : MTO   https://archives.nseindia.com/archives/equities/mto/MTO_{DDMMYYYY}.DAT
                (rows: "20,<srno>,<SYMBOL>,<SERIES>,<qtyTraded>,<delivQty>,<%deliv>")
  * 2020+     : sec_bhavdata_full https://archives.nseindia.com/products/content/sec_bhavdata_full_{DDMMYYYY}.csv
                (col DELIV_PER; values are space-padded)
Only EQ/BE. Idempotent UPDATE of existing (date,symbol) rows (never fabricates a price row). Rule #66:
delivery is the SANCTIONED NSE series, not a proxy. Network only inside functions.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import time
import datetime as dt

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_SEC_FROM = dt.date(2020, 1, 1)


def deliv_url(d: dt.date):
    if d >= _SEC_FROM:
        return ("sec", f"https://archives.nseindia.com/products/content/"
                       f"sec_bhavdata_full_{d.strftime('%d%m%Y')}.csv")
    return ("mto", f"https://archives.nseindia.com/archives/equities/mto/MTO_{d.strftime('%d%m%Y')}.DAT")


def _session():
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                    "(KHTML, like Gecko) Chrome/120 Safari/537.36",
                      "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
    try:
        s.get("https://www.nseindia.com/", timeout=15)
    except Exception:
        pass
    return s


def _num(x):
    try:
        v = float(str(x).strip())
        return v
    except Exception:
        return None


def parse_delivery(text, kind):
    """Return {symbol: deliv_pct} for EQ/BE. kind in {'mto','sec'}."""
    out = {}
    if kind == "mto":
        for ln in text.splitlines():
            if not ln.startswith("20,"):
                continue
            p = ln.split(",")
            if len(p) < 7:
                continue
            series = p[3].strip()
            if series not in ("EQ", "BE"):
                continue
            pct = _num(p[6])
            if pct is not None:
                out[p[2].strip()] = pct
    else:
        rows = list(csv.reader(io.StringIO(text)))
        if not rows:
            return out
        hdr = [c.strip() for c in rows[0]]
        try:
            si, sy, dp = hdr.index("SERIES"), hdr.index("SYMBOL"), hdr.index("DELIV_PER")
        except ValueError:
            return out
        for r in rows[1:]:
            if len(r) <= dp:
                continue
            if r[si].strip() not in ("EQ", "BE"):
                continue
            pct = _num(r[dp])
            if pct is not None:
                out[r[sy].strip()] = pct
    return out


def fetch_delivery(s, d: dt.date):
    """({symbol:pct}, status). status in {ok, holiday_or_404, http_x, error:...}."""
    kind, url = deliv_url(d)
    try:
        r = s.get(url, timeout=25)
        if r.status_code != 200:
            return {}, ("holiday_or_404" if r.status_code == 404 else f"http_{r.status_code}")
        m = parse_delivery(r.text, kind)
        return m, ("ok" if m else "empty")
    except Exception as e:
        return {}, f"error:{type(e).__name__}"


def ingest_window(start: dt.date, end: dt.date, con=None, sleep=0.05, log_every=120):
    from shared import research_db as rdb
    own = con is None
    con = con or rdb.connect()
    s = _session()
    d = start
    days_ok = days_skip = updated = 0
    per_year = {}
    fails = []
    while d <= end:
        if d.weekday() < 5:
            m, st = fetch_delivery(s, d)
            if st == "ok" and m:
                ds = d.strftime("%Y-%m-%d")
                params = [(pct, ds, sym) for sym, pct in m.items()]
                con.executemany("UPDATE bhavcopy SET delivery_pct=? WHERE date=? AND symbol=? "
                                "AND source='nse_bhavcopy'", params)
                con.commit()
                days_ok += 1; updated += con.total_changes and len(params) or len(params)
                per_year[d.year] = per_year.get(d.year, 0) + 1
            else:
                days_skip += 1
                if not st.startswith("holiday") and st != "empty":
                    fails.append((d.strftime("%Y-%m-%d"), st))
            if (days_ok + days_skip) % log_every == 0:
                print(f"  {d} ok={days_ok} skip={days_skip} updated~={updated} "
                      f"httpfails={sum(1 for _,x in fails if x.startswith('http'))}", flush=True)
            time.sleep(sleep)
        d += dt.timedelta(days=1)
    if own:
        con.close()
    return {"days_ok": days_ok, "days_skipped": days_skip, "rows_updated_approx": updated,
            "per_year": per_year, "http_fails": fails[:40], "n_http_fails": len(fails)}


if __name__ == "__main__":
    import json
    a = sys.argv
    start = dt.date.fromisoformat(a[1]); end = dt.date.fromisoformat(a[2])
    print(f"delivery ingest {start} -> {end}", flush=True)
    out = ingest_window(start, end)
    print("DONE", json.dumps(out["per_year"]), "days_ok", out["days_ok"],
          "updated~", out["rows_updated_approx"], "httpfails", out["n_http_fails"], flush=True)
