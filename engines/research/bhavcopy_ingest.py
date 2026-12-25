"""
NSE daily bhavcopy full-universe ingest into research.db (P1.2 PHASE 1A / completes the P0.2
foundation — the panel was only 49 names). PRICES ONLY from the sanctioned NSE archive; yfinance is
a cross-check elsewhere, never the universe source here (Rule #66).

Two archive formats, auto-selected by date:
  * <= 2023: OLD  https://archives.nseindia.com/content/historical/EQUITIES/{Y}/{MON}/cm{DD}{MON}{Y}bhav.csv.zip
  * >= 2024: UDiFF https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip
Only EQ + BE series are kept (cash equities). delivery_pct is left NULL (needs the separate MTO
file — a recorded gap, not fabricated). Idempotent (INSERT OR REPLACE), so re-runs/resume are safe.

Network only inside functions (CI import-smoke safe).
"""
from __future__ import annotations

import io
import os
import sys
import time
import zipfile
import datetime as dt

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_UDIFF_FROM = dt.date(2024, 1, 1)


def bhav_url(d: dt.date) -> str:
    if d >= _UDIFF_FROM:
        return (f"https://nsearchives.nseindia.com/content/cm/"
                f"BhavCopy_NSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.csv.zip")
    mon = _MON[d.month - 1]
    return (f"https://archives.nseindia.com/content/historical/EQUITIES/"
            f"{d.year}/{mon}/cm{d.strftime('%d')}{mon}{d.year}bhav.csv.zip")


def _session():
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                    "(KHTML, like Gecko) Chrome/120 Safari/537.36",
                      "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
    try:
        s.get("https://www.nseindia.com/", timeout=15)   # prime cookies (archives need them)
    except Exception:
        pass
    return s


def _parse(df, d: dt.date):
    """Return [(date,symbol,o,h,l,c,vol,None,'nse_bhavcopy')] for EQ/BE rows, both formats."""
    ds = d.strftime("%Y-%m-%d")
    cols = set(df.columns)
    rows = []
    if "TckrSymb" in cols:      # UDiFF
        df = df[df["SctySrs"].isin(["EQ", "BE"])]
        for r in df.itertuples(index=False):
            try:
                rows.append((ds, str(r.TckrSymb), float(r.OpnPric), float(r.HghPric),
                             float(r.LwPric), float(r.ClsPric), float(r.TtlTradgVol), None, "nse_bhavcopy"))
            except Exception:
                continue
    else:                        # OLD
        sym = "SYMBOL"; ser = "SERIES"
        df = df[df[ser].astype(str).str.strip().isin(["EQ", "BE"])]
        for r in df.itertuples(index=False):
            m = r._asdict() if hasattr(r, "_asdict") else None
            try:
                d0 = dict(zip(df.columns, r))
                rows.append((ds, str(d0[sym]).strip(), float(d0["OPEN"]), float(d0["HIGH"]),
                             float(d0["LOW"]), float(d0["CLOSE"]), float(d0.get("TOTTRDQTY", 0) or 0),
                             None, "nse_bhavcopy"))
            except Exception:
                continue
    return rows


def fetch_day(s, d: dt.date):
    """(rows, status) — status in {ok, holiday/404, blocked, error}. rows=[] unless ok."""
    import pandas as pd
    try:
        r = s.get(bhav_url(d), timeout=25)
        if r.status_code != 200 or r.content[:2] != b"PK":
            return [], ("holiday_or_404" if r.status_code == 404 else f"http_{r.status_code}")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        df = pd.read_csv(z.open(z.namelist()[0]))
        return _parse(df, d), "ok"
    except Exception as e:
        return [], f"error:{type(e).__name__}"


def ingest_window(start: dt.date, end: dt.date, sleep=0.05, log_every=100, con=None):
    """Ingest all trading days in [start,end] into research.db bhavcopy. Returns a coverage summary."""
    from shared import research_db as rdb
    own = con is None
    con = con or rdb.connect()
    s = _session()
    d = start
    days_ok = days_skip = total_rows = 0
    per_year = {}
    fails = []
    while d <= end:
        if d.weekday() < 5:      # Mon-Fri (NSE holidays just 404 -> skipped)
            rows, st = fetch_day(s, d)
            if st == "ok" and rows:
                rdb.upsert_bhavcopy(con, rows)
                days_ok += 1; total_rows += len(rows)
                per_year[d.year] = per_year.get(d.year, 0) + 1
            else:
                days_skip += 1
                if not st.startswith("holiday"):
                    fails.append((d.strftime("%Y-%m-%d"), st))
            if (days_ok + days_skip) % log_every == 0:
                print(f"  {d} ok={days_ok} skip={days_skip} rows={total_rows} "
                      f"blocked={sum(1 for _,x in fails if x.startswith('http'))}", flush=True)
            time.sleep(sleep)
        d += dt.timedelta(days=1)
    if own:
        con.close()
    return {"days_ok": days_ok, "days_skipped": days_skip, "total_rows": total_rows,
            "per_year": per_year, "http_fails": fails[:50], "n_http_fails": len(fails)}


if __name__ == "__main__":
    import json
    a = sys.argv
    start = dt.date.fromisoformat(a[1]) if len(a) > 1 else dt.date(2019, 1, 1)
    end = dt.date.fromisoformat(a[2]) if len(a) > 2 else dt.date.today()
    print(f"bhavcopy ingest {start} -> {end}", flush=True)
    out = ingest_window(start, end)
    print("DONE", json.dumps(out.get("per_year", {})), "rows", out["total_rows"],
          "ok", out["days_ok"], "blocked", out["n_http_fails"], flush=True)
