"""
ASSETS STORE — non-equity holdings (Mutual Funds + US stocks) so the system can see
the WHOLE net worth, not just the ~half that lives in holdings_store (equity lots).

WHY: holdings.json holds only equity. Mutual funds and US stocks are often the other half
of a portfolio, and without them /goal, /income and /risk run on half the truth. This store
is the second half. Same pure-stdlib atomic-JSON pattern as holdings_store/tranche_store.

SCHEMA (assets.json):
  {
    "updated_at": "...",
    "mf": [ {"id":1, "key":"PARAG_FLEXICAP", "name":"Parag Parikh Flexi Cap (Direct)",
             "units":100.0, "buy_nav":60.0, "nav":90.0, "plan":"Direct",
             "sip_amount":1000, "scheme_code":"122639"} ],   # value = units * nav
    "us": [ {"id":1, "label":"US stocks", "value_inr":5000} ]  # lump until detailed
  }

plan ∈ {"Direct","Regular","Unknown"} — feeds the Direct-vs-Regular expense-leak check.
nav is the latest known NAV (refreshable from AMFI via engines/data/amfi_nav.py when
scheme_code is set); buy_nav = invested/units (cost basis). US is a lump sum until an
a broker export gives per-stock detail. Pure CRUD core is unit-testable offline.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from shared.paths import data_path, write_json

ASSETS_FILE = str(data_path("assets.json"))
LEGACY_CONFIG = str(data_path("portfolio_config.json"))

# scheme_code + plan for a few common funds, matched by name and NAV against the live AMFI
# feed. Codes go stale when funds are renamed or merged, so only checked codes are kept.
# A fund without a code uses its stored NAV (editable via /portfolio). All Direct Growth.
#   key (portfolio_config) -> (scheme_code, plan)
_KNOWN_MF = {
    "PARAG_FLEXICAP": ("122639", "Direct"),
    "HDFC_FLEXICAP": ("118955", "Direct"),
    "MIRAE_LARGECAP": ("118825", "Direct"),
    "UTI_NIFTY50": ("120716", "Direct"),
}


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ----------------------------------------------------------------- I/O
def load(path: str = None) -> dict:
    p = path or ASSETS_FILE
    if not os.path.exists(p):
        return {"updated_at": None, "mf": [], "us": []}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("mf", [])
            d.setdefault("us", [])
            return d
    except Exception:
        pass
    return {"updated_at": None, "mf": [], "us": []}


def save(store: dict, path: str = None) -> None:
    p = path or ASSETS_FILE
    store = {"updated_at": _now(), "mf": store.get("mf", []), "us": store.get("us", [])}
    write_json(p, store)


# ----------------------------------------------------------------- pure helpers
def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------- valuation basis (provenance)
# HOW a folio's rupee figure was established. `units × nav` is COMPUTED from a unit count
# we actually hold; `current_inr` is a figure the BROKER reported that we cannot recompute
# or check. Those are not equal evidence, so every total records which one it used.
#
# mf_value() used to sum `units × nav` only. A folio without a unit count was then valued at
# Rs 0, silently, inside a number that read as complete, so net worth was too low. If such a
# folio carries a broker value, that value is used. If it has NEITHER, it stays UNKNOWN and
# must never become 0: a made-up zero claims a measurement nobody made (Rule #30).
#
# This ladder is deliberately IDENTICAL to engines/strategy/mf_leak.py, which already
# refuses to size that same folio. Two modules answering "do we know this folio?"
# differently is exactly how one number becomes two (Rule #67).
BASIS_COMPUTED = "units_x_nav"      # units × latest NAV — computed here
BASIS_BROKER = "broker_current"     # broker-reported rupees, no unit count to verify it
BASIS_UNKNOWN = "unknown"           # neither — NOT zero


def _row_amount(row: dict, computed_field: str, stored_field: str):
    """(amount, basis) for one MF row. Order of truth: computed → broker-stored → unknown.

    A None amount means UNKNOWN and MUST NOT be coerced to 0 by any caller.
    Returned unrounded so a total matches summing the raw products.
    """
    units, factor = row.get("units"), row.get(computed_field)
    if units is not None and factor is not None:
        return _f(units) * _f(factor), BASIS_COMPUTED
    stored = row.get(stored_field)
    if stored is not None:
        return _f(stored), BASIS_BROKER
    return None, BASIS_UNKNOWN


def mf_valuation(store: dict = None) -> dict:
    """Per-folio value + cost basis WITH provenance, plus what was left out.

    `value`/`invested` sum only the folios we can actually value. When `is_floor` is True
    at least one folio of UNKNOWN size is excluded, so both totals are lower bounds — any
    caller publishing them must say so rather than presenting them as complete.
    """
    store = store if store is not None else load()
    rows, value, invested = [], 0.0, 0.0
    for m in store.get("mf", []):
        val, basis = _row_amount(m, "nav", "current_inr")
        inv, inv_basis = _row_amount(m, "buy_nav", "invested_inr")
        if val is not None:
            value += val
        if inv is not None:
            invested += inv
        rows.append({
            "id": m.get("id"),
            "key": m.get("key"),
            "name": m.get("name") or m.get("key"),
            "value": round(val, 2) if val is not None else None,
            "basis": basis,
            "value_known": val is not None,
            "invested": round(inv, 2) if inv is not None else None,
            "invested_basis": inv_basis,
        })
    unknown = [r["name"] for r in rows if not r["value_known"]]
    return {
        "value": round(value, 2),
        "invested": round(invested, 2),
        "rows": rows,
        "n_unknown": len(unknown),
        "unknown_funds": unknown,
        # A total that omits a folio is a FLOOR. Callers must disclose it (Rule #30).
        "is_floor": bool(unknown),
    }


def mf_value(store: dict = None) -> float:
    """Total value of the MF folios we can value (units × nav, else broker current value).

    FLOOR, not a complete figure, whenever mf_valuation()["is_floor"] is True.
    """
    return mf_valuation(store)["value"]


def us_value(store: dict = None) -> float:
    """Total US value (lump value_inr per row until per-stock detail exists)."""
    store = store if store is not None else load()
    return round(sum(_f(u.get("value_inr")) for u in store.get("us", [])), 2)


def mf_invested(store: dict = None) -> float:
    """Total MF cost basis, on the SAME ladder as mf_value.

    It has to be the same ladder: valuing a broker-sourced folio while dropping its cost
    to Rs 0 would report that folio as pure profit and inflate the whole gain figure.
    """
    return mf_valuation(store)["invested"]


def _next_id(rows: list) -> int:
    return max([int(r.get("id") or 0) for r in rows], default=0) + 1


# ----------------------------------------------------------------- CRUD (MF)
def add_mf(store: dict, row: dict) -> dict:
    units = _f(row.get("units"))
    nav = _f(row.get("nav"))
    if units <= 0:
        raise ValueError("units must be > 0")
    if nav <= 0:
        raise ValueError("nav must be > 0")
    plan = str(row.get("plan") or "Unknown").strip().title()
    if plan not in ("Direct", "Regular", "Unknown"):
        plan = "Unknown"
    mf = list(store.get("mf", []))
    mf.append({
        "id": _next_id(mf),
        "key": str(row.get("key") or row.get("name") or "FUND").strip().upper().replace(" ", "_"),
        "name": str(row.get("name") or row.get("key") or "Fund").strip(),
        "units": round(units, 4),
        "buy_nav": round(_f(row.get("buy_nav")), 4),
        "nav": round(nav, 4),
        "plan": plan,
        "sip_amount": round(_f(row.get("sip_amount")), 2),
        "scheme_code": str(row.get("scheme_code") or "").strip() or None,
    })
    return {**store, "mf": mf}


def update_mf(store: dict, mf_id, fields: dict) -> dict:
    out, found = [], False
    for m in store.get("mf", []):
        if str(m.get("id")) == str(mf_id):
            m = {**m, **fields, "id": m.get("id")}
            for k in ("units", "buy_nav", "nav", "sip_amount"):
                if k in fields:
                    m[k] = round(_f(m.get(k)), 4)
            if "plan" in fields:
                m["plan"] = str(m["plan"]).title() if str(m["plan"]).title() in ("Direct", "Regular", "Unknown") else "Unknown"
            found = True
        out.append(m)
    if not found:
        raise ValueError(f"mf id {mf_id} not found")
    return {**store, "mf": out}


def delete_mf(store: dict, mf_id) -> dict:
    out = [m for m in store.get("mf", []) if str(m.get("id")) != str(mf_id)]
    if len(out) == len(store.get("mf", [])):
        raise ValueError(f"mf id {mf_id} not found")
    return {**store, "mf": out}


# ----------------------------------------------------------------- CRUD (US lump)
def set_us_lump(store: dict, value_inr, label: str = "US stocks") -> dict:
    """Set a single US lump-sum row (until a per-stock export exists)."""
    v = _f(value_inr)
    us = [{"id": 1, "label": label, "value_inr": round(v, 2)}] if v > 0 else []
    return {**store, "us": us}


# ----------------------------------------------------------------- migration / seed
def seed_from_config(config_path: str = None) -> dict:
    """Build the MF + US store from the legacy portfolio_config.json (one-time seed).

    PURE-ish: returns the store dict (caller saves). MF value uses the config's stored
    units × nav; scheme_code + plan come from _KNOWN_MF where available.
    """
    p = config_path or LEGACY_CONFIG
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    mf, nid = [], 1
    for key, sec in (data.items() if isinstance(data, dict) else []):
        if "mutual" not in key.lower() or not isinstance(sec, dict):
            continue
        for fkey, info in sec.items():
            if fkey.startswith("_") or not isinstance(info, dict):
                continue
            units = _f(info.get("units"))
            nav = _f(info.get("nav"))
            if units <= 0 or nav <= 0:
                continue
            invested = _f(info.get("invested"))
            code, plan = _KNOWN_MF.get(fkey, (None, "Unknown"))
            mf.append({
                "id": nid,
                "key": fkey,
                "name": fkey.replace("_", " ").title(),
                "units": round(units, 4),
                "buy_nav": round(invested / units, 4) if units else 0.0,
                "nav": round(nav, 4),
                "plan": plan,
                "sip_amount": round(_f(info.get("sip_amount")), 2),
                "scheme_code": code,
            })
            nid += 1
    us_total = 0.0
    us_sec = data.get("us_stocks_indmoney") if isinstance(data, dict) else None
    if isinstance(us_sec, dict):
        us_total = _f(us_sec.get("_total_estimated") or us_sec.get("_total_value"))
    us = [{"id": 1, "label": "US stocks", "value_inr": round(us_total, 2)}] if us_total > 0 else []
    return {"updated_at": _now(), "mf": mf, "us": us}
