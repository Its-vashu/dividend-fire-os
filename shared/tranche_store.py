"""
TRANCHE STORE — log the deep-value fund's tranche buys so the ~Rs 25k war-chest is
deployed in DISCIPLINED legs (average DOWN, not all-at-once) and the user always knows
how much is already deployed vs still in reserve.

WHY: the deep-value plan is "deploy NOW small, keep reserve, add on
deeper dips in tranches." Without a tracker the user can't see the running average or how
much buffer is left. This store records each leg and computes per-symbol average +
remaining fund — pure stdlib, atomic writes, unit-testable offline. Mirrors holdings_store.

SCHEMA (data/tranches.json):
  {"updated_at": "...", "fund": 25000,
   "tranches": [{"id":1,"symbol":"NHPC","qty":20,"price":85.0,"date":"2026-01-15",
                 "note":"tranche 1 — lead"}]}

NOT a trade executor (Rule #57) — it only RECORDS legs the user actually bought (broker =
authority, Rule #66). Holdings live in holdings_store; this is a deployment LEDGER for the
separate deep-dip fund so the tranche discipline is visible.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from shared.paths import data_path, write_json

TRANCHES_FILE = str(data_path("tranches.json"))
DEFAULT_FUND = 25000


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ----------------------------------------------------------------- I/O
def load(path: str = None) -> dict:
    """Whole store {updated_at, fund, tranches}. Empty (default fund) if absent/corrupt."""
    p = path or TRANCHES_FILE
    if not os.path.exists(p):
        return {"updated_at": None, "fund": DEFAULT_FUND, "tranches": []}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("tranches"), list):
            d.setdefault("fund", DEFAULT_FUND)
            return d
    except Exception:
        pass
    return {"updated_at": None, "fund": DEFAULT_FUND, "tranches": []}


def load_tranches(path: str = None) -> list:
    return load(path).get("tranches", [])


def get_fund(path: str = None) -> float:
    try:
        return float(load(path).get("fund") or DEFAULT_FUND)
    except (TypeError, ValueError):
        return DEFAULT_FUND


def save(tranches: list, fund: float = None, path: str = None) -> None:
    """Atomic write (tmp + os.replace, Windows-safe)."""
    p = path or TRANCHES_FILE
    payload = {"updated_at": _now(),
               "fund": float(fund) if fund else DEFAULT_FUND,
               "tranches": [_clean(t) for t in tranches]}
    write_json(p, payload)


# ----------------------------------------------------------------- pure CRUD core
def _clean(t: dict) -> dict:
    """Validate/normalize one tranche -> canonical dict, or raise ValueError."""
    sym = str(t.get("symbol", "")).upper().strip().replace(".NS", "")
    if not sym:
        raise ValueError("symbol required")
    try:
        qty = int(t.get("qty"))
        price = float(t.get("price"))
    except (TypeError, ValueError):
        raise ValueError("qty must be an integer and price a number")
    if qty <= 0:
        raise ValueError("qty must be a positive integer")
    if price <= 0:
        raise ValueError("price must be > 0")
    date = t.get("date") or None
    if date:
        try:
            datetime.strptime(str(date)[:10], "%Y-%m-%d")
            date = str(date)[:10]
        except ValueError:
            raise ValueError("date must be YYYY-MM-DD")
    return {
        "id": int(t["id"]) if str(t.get("id", "")).strip() not in ("", "None") else None,
        "symbol": sym, "qty": qty, "price": round(price, 2),
        "date": date, "note": str(t.get("note") or "").strip(),
    }


def _next_id(tranches: list) -> int:
    return max([int(t.get("id") or 0) for t in tranches], default=0) + 1


def add_tranche(tranches: list, t: dict) -> list:
    """PURE: return a NEW list with the validated tranche appended (fresh id)."""
    clean = _clean({**t, "id": _next_id(tranches)})
    return list(tranches) + [clean]


def delete_tranche(tranches: list, tid) -> list:
    out = [t for t in tranches if str(t.get("id")) != str(tid)]
    if len(out) == len(tranches):
        raise ValueError(f"tranche id {tid} not found")
    return out


# ----------------------------------------------------------------- summary
def summary(tranches: list, fund: float = DEFAULT_FUND) -> dict:
    """PURE. Per-symbol weighted-average price + invested, total deployed, remaining
    reserve of the fund. Honest: remaining can go negative if the user deployed more
    than the recorded fund (then it flags an over-deploy)."""
    by = {}
    total = 0.0
    for t in tranches:
        try:
            sym = str(t["symbol"]).upper()
            qty = int(t["qty"]); price = float(t["price"])
        except (KeyError, TypeError, ValueError):
            continue
        if qty <= 0 or price <= 0:
            continue
        cost = qty * price
        total += cost
        a = by.setdefault(sym, {"symbol": sym, "qty": 0, "_cost": 0.0, "legs": 0})
        a["qty"] += qty
        a["_cost"] += cost
        a["legs"] += 1
    rows = [{"symbol": a["symbol"], "qty": a["qty"], "legs": a["legs"],
             "avg_price": round(a["_cost"] / a["qty"], 2) if a["qty"] else 0.0,
             "invested": round(a["_cost"], 2)}
            for a in by.values()]
    rows.sort(key=lambda r: -r["invested"])
    fund = float(fund) if fund else DEFAULT_FUND
    remaining = round(fund - total, 2)
    return {
        "fund": round(fund, 2),
        "total_deployed": round(total, 2),
        "deployed_pct": round(total / fund * 100, 1) if fund else 0.0,
        "remaining": remaining,
        "over_deployed": remaining < 0,
        "n_tranches": len([t for t in tranches if t.get("qty")]),
        "by_symbol": rows,
    }
