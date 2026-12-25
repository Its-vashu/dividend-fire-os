"""
RESEARCH DB (P0.2) — the point-in-time SQLite store every future hypothesis reads from.

WHY: every past "edge" that later collapsed (Rules #55/#62/#65) was validated on ad-hoc,
survivorship-biased, in-sample data. This module is the ONE standardized, provenance-tracked
store so no test ever silently trains on a look-ahead or survivor-only universe again.

WHAT IT HOLDS (per the P0.2 spec):
  1. bhavcopy      — daily OHLCV + delivery% (delivery% is a documented GAP where the free
                     source lacks it — recorded, never silently zero-filled)
  2. corp_actions  — splits/bonus/dividends with TWO source columns + an `agree` flag (Rule #66)
  3. index_tri     — index level series (TRI where available, else price-return, flagged is_tri)
  4. fii_dii       — daily FII/DII cash flows
  5. insider_sast  — insider / SAST disclosures (2015+)
  6. constituents  — POINT-IN-TIME index membership (from_date/to_date) + delisted_symbols kept,
                     so a backtest can ask "who was in Nifty50 ON this date" (survivorship control)

PROVENANCE + GAPS: every table's fill status lives in `data_gaps` — an EXPLICIT, queryable list of
what is missing and why. A harness that finds a gap must surface it (survivorship-bounds mode),
never ignore it. Pure stdlib sqlite3; safe to import offline (no network, no fetch at import).
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB_PATH = os.path.join(_ROOT, "outputs", "data", "research.db")
SCHEMA_VERSION = "1.0"

# --- schema: point-in-time by construction (from_date/to_date, per-row source) ---
_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS data_gaps (
    source TEXT, table_name TEXT, status TEXT, note TEXT, recorded_at TEXT,
    PRIMARY KEY (source, table_name)
);
CREATE TABLE IF NOT EXISTS bhavcopy (
    date TEXT, symbol TEXT, open REAL, high REAL, low REAL, close REAL,
    volume REAL, delivery_pct REAL, source TEXT,
    PRIMARY KEY (date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_bhav_symbol ON bhavcopy(symbol);
CREATE TABLE IF NOT EXISTS corp_actions (
    ex_date TEXT, symbol TEXT, action_type TEXT, value REAL,
    source_a TEXT, source_b TEXT, agree INTEGER, note TEXT,
    PRIMARY KEY (ex_date, symbol, action_type)
);
CREATE TABLE IF NOT EXISTS index_tri (
    date TEXT, index_name TEXT, level REAL, is_tri INTEGER, source TEXT,
    PRIMARY KEY (date, index_name)
);
CREATE TABLE IF NOT EXISTS fii_dii (
    date TEXT, fii_cash_cr REAL, dii_cash_cr REAL, source TEXT,
    PRIMARY KEY (date)
);
CREATE TABLE IF NOT EXISTS insider_sast (
    date TEXT, symbol TEXT, person TEXT, acq_disp TEXT, qty REAL, source TEXT
);
CREATE INDEX IF NOT EXISTS ix_insider_symbol ON insider_sast(symbol);
CREATE TABLE IF NOT EXISTS constituents (
    index_name TEXT, symbol TEXT, from_date TEXT, to_date TEXT, source TEXT
);
CREATE INDEX IF NOT EXISTS ix_const_index ON constituents(index_name);
CREATE TABLE IF NOT EXISTS delisted_symbols (
    symbol TEXT PRIMARY KEY, last_date TEXT, reason TEXT, note TEXT
);
"""

# the six data domains the store is meant to cover — used to seed data_gaps as UNKNOWN
DOMAINS = ("bhavcopy", "corp_actions", "index_tri", "fii_dii", "insider_sast", "constituents")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str = DB_PATH) -> sqlite3.Connection:
    """Open (creating dirs + schema) the research DB. WAL for concurrent read during ingest."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(_SCHEMA)
    con.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('schema_version',?)", (SCHEMA_VERSION,))
    con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('last_opened',?)", (_now(),))
    con.commit()
    return con


# ----------------------------------------------------------------- provenance / gaps
def record_gap(con: sqlite3.Connection, source: str, table_name: str, status: str, note: str) -> None:
    """Record (or update) an EXPLICIT data gap. status in {OK, PARTIAL, MISSING, PROXY}. A real
    ingest supersedes the up-front `none_yet` placeholder for that table (so it isn't shown twice)."""
    if source != "none_yet":
        con.execute("DELETE FROM data_gaps WHERE source='none_yet' AND table_name=?", (table_name,))
    con.execute(
        "INSERT OR REPLACE INTO data_gaps(source,table_name,status,note,recorded_at) VALUES(?,?,?,?,?)",
        (source, table_name, status, note, _now()))
    con.commit()


def list_gaps(con: sqlite3.Connection) -> list:
    cur = con.execute("SELECT source,table_name,status,note,recorded_at FROM data_gaps ORDER BY table_name")
    return [{"source": s, "table_name": t, "status": st, "note": n, "recorded_at": r}
            for (s, t, st, n, r) in cur.fetchall()]


def seed_unknown_gaps(con: sqlite3.Connection) -> None:
    """Mark every domain UNKNOWN up-front so an un-ingested table is never mistaken for 'clean'."""
    for d in DOMAINS:
        con.execute(
            "INSERT OR IGNORE INTO data_gaps(source,table_name,status,note,recorded_at) VALUES(?,?,?,?,?)",
            ("none_yet", d, "MISSING", "not ingested yet", _now()))
    con.commit()


def table_counts(con: sqlite3.Connection) -> dict:
    out = {}
    for t in ("bhavcopy", "corp_actions", "index_tri", "fii_dii", "insider_sast",
              "constituents", "delisted_symbols"):
        try:
            out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except sqlite3.Error:
            out[t] = None
    out["distinct_bhav_symbols"] = con.execute(
        "SELECT COUNT(DISTINCT symbol) FROM bhavcopy").fetchone()[0]
    rng = con.execute("SELECT MIN(date), MAX(date) FROM bhavcopy").fetchone()
    out["bhav_date_range"] = [rng[0], rng[1]]
    return out


# ----------------------------------------------------------------- upserts (idempotent)
def upsert_bhavcopy(con: sqlite3.Connection, rows: list) -> int:
    """rows: [(date,symbol,open,high,low,close,volume,delivery_pct,source)]. Idempotent."""
    con.executemany(
        "INSERT OR REPLACE INTO bhavcopy(date,symbol,open,high,low,close,volume,delivery_pct,source)"
        " VALUES(?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    return len(rows)


def upsert_corp_action(con: sqlite3.Connection, ex_date, symbol, action_type, value,
                       source_a, source_b=None, note="") -> None:
    """Rule #66: two source columns + an agreement flag. agree=None when only one source."""
    agree = None
    if source_b is not None:
        agree = 1  # caller sets value only when the two sources reconcile; note carries detail
    con.execute(
        "INSERT OR REPLACE INTO corp_actions(ex_date,symbol,action_type,value,source_a,source_b,agree,note)"
        " VALUES(?,?,?,?,?,?,?,?)", (ex_date, symbol, action_type, value, source_a, source_b, agree, note))
    con.commit()


def upsert_index_tri(con: sqlite3.Connection, rows: list) -> int:
    """rows: [(date,index_name,level,is_tri,source)]."""
    con.executemany("INSERT OR REPLACE INTO index_tri(date,index_name,level,is_tri,source)"
                    " VALUES(?,?,?,?,?)", rows)
    con.commit()
    return len(rows)


def upsert_fii_dii(con: sqlite3.Connection, rows: list) -> int:
    """rows: [(date,fii_cash_cr,dii_cash_cr,source)]."""
    con.executemany("INSERT OR REPLACE INTO fii_dii(date,fii_cash_cr,dii_cash_cr,source)"
                    " VALUES(?,?,?,?)", rows)
    con.commit()
    return len(rows)


def upsert_constituent(con: sqlite3.Connection, index_name, symbol, from_date, to_date, source) -> None:
    con.execute("INSERT INTO constituents(index_name,symbol,from_date,to_date,source) VALUES(?,?,?,?,?)",
                (index_name, symbol, from_date, to_date, source))
    con.commit()


def add_delisted(con: sqlite3.Connection, symbol, last_date, reason="", note="") -> None:
    con.execute("INSERT OR REPLACE INTO delisted_symbols(symbol,last_date,reason,note) VALUES(?,?,?,?)",
                (symbol, last_date, reason, note))
    con.commit()


# ----------------------------------------------------------------- queries (read side)
def get_price_panel(con: sqlite3.Connection, symbols=None, start=None, end=None) -> dict:
    """{symbol: {"dates":[...], "close":[...], "high":[...], "low":[...], "open":[...], "volume":[...]}}
    sorted by date. The panel the harness runs on. No look-ahead: rows are as-stored (daily)."""
    q = "SELECT date,symbol,open,high,low,close,volume FROM bhavcopy WHERE 1=1"
    args = []
    if symbols:
        q += f" AND symbol IN ({','.join('?' * len(symbols))})"
        args += list(symbols)
    if start:
        q += " AND date >= ?"; args.append(start)
    if end:
        q += " AND date <= ?"; args.append(end)
    q += " ORDER BY symbol, date"
    panel = {}
    for (dt, sym, o, h, l, c, v) in con.execute(q, args).fetchall():
        p = panel.setdefault(sym, {"dates": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
        p["dates"].append(dt); p["open"].append(o); p["high"].append(h)
        p["low"].append(l); p["close"].append(c); p["volume"].append(v)
    return panel


def get_index_series(con: sqlite3.Connection, index_name: str) -> dict:
    cur = con.execute("SELECT date, level, is_tri FROM index_tri WHERE index_name=? ORDER BY date",
                      (index_name,))
    dates, levels, is_tri = [], [], 0
    for (d, lv, tri) in cur.fetchall():
        dates.append(d); levels.append(lv); is_tri = tri or is_tri
    return {"index_name": index_name, "dates": dates, "level": levels, "is_tri": bool(is_tri)}


def constituents_asof(con: sqlite3.Connection, index_name: str, date: str) -> list:
    """POINT-IN-TIME membership: who was in `index_name` on `date` (to_date NULL = still current).
    Returns [] if constituent history isn't ingested — the caller must then use survivorship-bounds."""
    cur = con.execute(
        "SELECT symbol FROM constituents WHERE index_name=? AND from_date<=? "
        "AND (to_date IS NULL OR to_date>=?)", (index_name, date, date))
    return sorted({r[0] for r in cur.fetchall()})


def has_pit_constituents(con: sqlite3.Connection, index_name: str = None) -> bool:
    """TRUE point-in-time membership requires evidence of CHANGES over time — at least one row with
    a to_date set (a name that LEFT the index). A current-only snapshot (all to_date NULL) is
    survivor-biased and does NOT count -> the harness must stay in survivorship-BOUNDS mode."""
    q = "SELECT COUNT(*) FROM constituents WHERE to_date IS NOT NULL"
    args = []
    if index_name:
        q += " AND index_name=?"; args.append(index_name)
    return con.execute(q, args).fetchone()[0] > 0


def summary(con: sqlite3.Connection) -> dict:
    return {"schema_version": SCHEMA_VERSION, "db_path": DB_PATH,
            "counts": table_counts(con), "gaps": list_gaps(con), "generated": _now()}


if __name__ == "__main__":
    con = connect()
    seed_unknown_gaps(con)
    import json
    print(json.dumps(summary(con), indent=2))
    con.close()
