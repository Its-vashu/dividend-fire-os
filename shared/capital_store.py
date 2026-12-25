"""
CAPITAL STORE — the 3-bucket capital-allocation state behind the Money Cockpit,
Capital Allocation framework and Opportunity Fund (target architecture, 24-Jun-2026).

WHY: tracking the PORTFOLIO alone leaves no model of the
CASH that feeds it — the self-funded emergency fund, the planned "opportunity" bucket (deploy-on-dip capital), and how each
incoming rupee should be routed. This store is that missing cash layer.

SCHEMA (capital_store.json, at repo root like holdings/income/assets.json):
  {
    "updated_at": "...",
    "emergency":   {"current": 12000, "floor": 30000},   # self-funded; floor = untouchable
    "opportunity": {"balance": 3000,  "target": 15000}    # deploy-on-dip bucket
  }

DELIBERATELY NOT HERE (Rule #67 — one canonical writer per KPI):
  - SIP amount lives in income.json (shared/income_store.py owns it). Read it from there.
  - Live prices / holdings live in their own stores. This file is ONLY the cash buckets.

Pure-stdlib atomic-JSON, same pattern as assets_store / income_store. No prices, no
network, no prediction (Rule #65) — pure cashflow state. Unit-testable offline.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import data_path, write_json

CAPITAL_FILE = str(data_path("capital_store.json"))

# Starting values for a fresh install: nothing saved yet, with a round example target per bucket.
# All of it is editable from the cockpit; these are seeds, not assertions.
_DEFAULT = {
    "updated_at": None,
    "emergency": {"current": 0.0, "floor": 50000.0},
    "opportunity": {"balance": 0.0, "target": 25000.0},
}


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


# ----------------------------------------------------------------- I/O
def load(path: str = None) -> dict:
    p = path or CAPITAL_FILE
    if not os.path.exists(p):
        return {k: (dict(v) if isinstance(v, dict) else v) for k, v in _DEFAULT.items()}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            em = d.get("emergency") or {}
            op = d.get("opportunity") or {}
            return {
                "updated_at": d.get("updated_at"),
                "emergency": {"current": _f(em.get("current")), "floor": _f(em.get("floor"), 50000.0)},
                "opportunity": {"balance": _f(op.get("balance")), "target": _f(op.get("target"), 25000.0)},
            }
    except Exception:
        pass
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in _DEFAULT.items()}


def save(store: dict, path: str = None) -> None:
    p = path or CAPITAL_FILE
    em = store.get("emergency") or {}
    op = store.get("opportunity") or {}
    out = {
        "updated_at": _now(),
        "emergency": {"current": round(_f(em.get("current")), 2), "floor": round(_f(em.get("floor"), 50000.0), 2)},
        "opportunity": {"balance": round(_f(op.get("balance")), 2), "target": round(_f(op.get("target"), 25000.0), 2)},
    }
    write_json(p, out)


# ----------------------------------------------------------------- CRUD
def set_emergency(store: dict, current=None, floor=None) -> dict:
    em = dict(store.get("emergency") or {})
    if current is not None:
        c = _f(current)
        if c < 0:
            raise ValueError("emergency current cannot be negative")
        em["current"] = round(c, 2)
    if floor is not None:
        fl = _f(floor)
        if fl < 0:
            raise ValueError("emergency floor cannot be negative")
        em["floor"] = round(fl, 2)
    return {**store, "emergency": em}


def set_opportunity(store: dict, balance=None, target=None) -> dict:
    op = dict(store.get("opportunity") or {})
    if balance is not None:
        b = _f(balance)
        if b < 0:
            raise ValueError("opportunity balance cannot be negative")
        op["balance"] = round(b, 2)
    if target is not None:
        t = _f(target)
        if t < 0:
            raise ValueError("opportunity target cannot be negative")
        op["target"] = round(t, 2)
    return {**store, "opportunity": op}


# ----------------------------------------------------------------- pure helpers
def emergency_status(store: dict = None) -> dict:
    """Funded %, shortfall to floor, and an ok flag (current >= floor)."""
    store = store if store is not None else load()
    em = store.get("emergency") or {}
    cur, floor = _f(em.get("current")), _f(em.get("floor"), 50000.0)
    funded = round(cur / floor * 100, 1) if floor > 0 else 100.0
    shortfall = round(max(0.0, floor - cur), 2)
    return {"current": round(cur, 2), "floor": round(floor, 2),
            "funded_pct": funded, "shortfall": shortfall, "ok": cur >= floor}


def opportunity_balance(store: dict = None) -> float:
    store = store if store is not None else load()
    return round(_f((store.get("opportunity") or {}).get("balance")), 2)


def opportunity_status(store: dict = None) -> dict:
    store = store if store is not None else load()
    op = store.get("opportunity") or {}
    bal, tgt = _f(op.get("balance")), _f(op.get("target"), 25000.0)
    return {"balance": round(bal, 2), "target": round(tgt, 2),
            "funded_pct": round(bal / tgt * 100, 1) if tgt > 0 else 0.0}


if __name__ == "__main__":
    s = load()
    es = emergency_status(s)
    os_ = opportunity_status(s)
    print(f"Emergency: Rs {es['current']:.0f}/{es['floor']:.0f} ({es['funded_pct']}%, "
          f"shortfall Rs {es['shortfall']:.0f})")
    print(f"Opportunity: Rs {os_['balance']:.0f}/{os_['target']:.0f} ({os_['funded_pct']}%)")
