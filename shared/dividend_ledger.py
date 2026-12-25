"""
DIVIDEND-RECEIVED LEDGER — the LITERAL goal metric, finally measured.

The whole project exists for "Rs25,000/MONTH RECEIVED". Until now the system only
ESTIMATED annual dividend from yfinance TTM — it never recorded what actually landed in
the bank. This ledger logs each real credit, computes cumulative Rs this FY, the
trailing-12-month realised run-rate, and progress vs the Rs25k/mo goal. Pure atomic JSON
(like holdings_store). No prediction (Rule #65) — it measures cash already received.

SCHEMA (dividend_ledger.json):
  { "updated_at": "...",
    "entries": [ {"id":1, "symbol":"RECLTD", "pay_date":"2026-06-20",
                  "rs_received":108.0, "note":""} ] }
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime

from shared.paths import data_path, write_json

LEDGER_FILE = str(data_path("dividend_ledger.json"))
GOAL_MONTHLY = 25000.0


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _fy_of(d: date) -> str:
    return f"{d.year if d.month >= 4 else d.year - 1}-{str((d.year if d.month >= 4 else d.year - 1) + 1)[-2:]}"


def load(path: str = None) -> dict:
    p = path or LEDGER_FILE
    if not os.path.exists(p):
        return {"updated_at": None, "entries": []}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("entries"), list):
            return d
    except Exception:
        pass
    return {"updated_at": None, "entries": []}


def save(store: dict, path: str = None) -> None:
    p = path or LEDGER_FILE
    store = {"updated_at": _now(), "entries": store.get("entries", [])}
    write_json(p, store)


def _next_id(rows: list) -> int:
    return max([int(r.get("id") or 0) for r in rows], default=0) + 1


def add_entry(store: dict, row: dict) -> dict:
    sym = str(row.get("symbol") or "").upper().strip()
    rs = round(_f(row.get("rs_received")), 2)
    if not sym:
        raise ValueError("symbol required")
    if rs <= 0:
        raise ValueError("rs_received must be > 0")
    pay = str(row.get("pay_date") or date.today().isoformat())[:10]
    try:
        datetime.strptime(pay, "%Y-%m-%d")
    except ValueError:
        raise ValueError("pay_date must be YYYY-MM-DD")
    # Optional link back to the ENTITLEMENT this credit settles (the ex-date). When set,
    # dividend_reconcile matches exactly instead of guessing by amount+window.
    ex = row.get("ex_date")
    ex = str(ex)[:10] if ex else None
    if ex:
        try:
            datetime.strptime(ex, "%Y-%m-%d")
        except ValueError:
            raise ValueError("ex_date must be YYYY-MM-DD")
    entries = list(store.get("entries", []))
    new = {"id": _next_id(entries), "symbol": sym, "pay_date": pay,
           "rs_received": rs, "note": str(row.get("note") or "").strip()}
    if ex:
        new["ex_date"] = ex
    entries.append(new)
    entries.sort(key=lambda e: e.get("pay_date", ""), reverse=True)
    return {**store, "entries": entries}


def find_duplicate(store: dict, row: dict):
    """Return an existing entry that looks like the SAME credit, else None.

    Same symbol + same pay_date + same rupees. This is the one number the whole goal is
    measured on, so logging a credit twice (UI + CLI, or a re-run) would silently inflate
    it. Callers decide what to do — this only reports (no side effects)."""
    sym = str(row.get("symbol") or "").upper().strip()
    pay = str(row.get("pay_date") or date.today().isoformat())[:10]
    rs = round(_f(row.get("rs_received")), 2)
    for e in store.get("entries", []):
        if (str(e.get("symbol") or "").upper() == sym
                and str(e.get("pay_date") or "")[:10] == pay
                and round(_f(e.get("rs_received")), 2) == rs):
            return e
    return None


def delete_entry(store: dict, eid) -> dict:
    out = [e for e in store.get("entries", []) if str(e.get("id")) != str(eid)]
    if len(out) == len(store.get("entries", [])):
        raise ValueError(f"entry id {eid} not found")
    return {**store, "entries": out}


def summary(store: dict = None, today: date = None) -> dict:
    """FY total + trailing-12m realised run-rate + progress vs Rs25k/mo (REAL cash)."""
    store = store if store is not None else load()
    today = today or date.today()
    entries = store.get("entries", [])
    fy = _fy_of(today)
    fy_total = 0.0
    t12_total = 0.0
    from datetime import timedelta
    cutoff = today - timedelta(days=365)
    for e in entries:
        try:
            pd = datetime.strptime(str(e.get("pay_date"))[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        rs = _f(e.get("rs_received"))
        if _fy_of(pd) == fy:
            fy_total += rs
        if pd >= cutoff:
            t12_total += rs
    run_rate_mo = round(t12_total / 12, 2)
    return {
        "fy": fy,
        "entries_count": len(entries),
        "fy_total": round(fy_total, 2),
        "trailing_12m": round(t12_total, 2),
        "run_rate_monthly": run_rate_mo,
        "goal_monthly": GOAL_MONTHLY,
        "pct_of_goal": round(run_rate_mo / GOAL_MONTHLY * 100, 2),
    }
