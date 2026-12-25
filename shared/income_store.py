"""
INCOME STORE — log actual monthly income + the SIP plan it funds.

WHY: income is by far the biggest lever on the years-to-goal number, yet it was the only
major lever with no tracking (it was a hard-coded constant). This store turns it into a
logged, visible habit so the /income coach computes years-shaved from the REAL income, not a
guess. Pure-stdlib atomic JSON, like holdings_store/assets_store. No prediction (Rule #65) — pure cashflow.

SCHEMA (income.json):
  {
    "updated_at": "...",
    "history": [ {"month":"2026-06", "salary":50000, "freelance":0, "note":""} ],
    "sip": {"amount": 5000, "stepup_pct": 10},
    "owner": {"birth_year": 1990}          # OPTIONAL. Absent = unknown; see set_owner_birth_year.
  }

OWNER BLOCK (27-Aug-2026): `owner.birth_year` is the ONLY sourced way to say "you reach the
goal at age N". The age itself exists nowhere in this repo as data, and an age derived
from prose is exactly the un-sourced number Rule #1 forbids.
So the field is optional and stays ABSENT until the owner sets it; every consumer must render
years only (age null) while it is missing, and must never guess it from a written age.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from shared.paths import data_path, write_json

INCOME_FILE = str(data_path("income.json"))


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def load(path: str = None) -> dict:
    p = path or INCOME_FILE
    if not os.path.exists(p):
        return {"updated_at": None, "history": [], "sip": {"amount": 0, "stepup_pct": 0}}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("history", [])
            d.setdefault("sip", {"amount": 0, "stepup_pct": 0})
            return d
    except Exception:
        pass
    return {"updated_at": None, "history": [], "sip": {"amount": 0, "stepup_pct": 0}}


def save(store: dict, path: str = None) -> None:
    p = path or INCOME_FILE
    out = {"updated_at": _now(), "history": store.get("history", []),
           "sip": store.get("sip", {"amount": 0, "stepup_pct": 0})}
    # Preserve the optional owner block. save() used to rebuild the dict from three keys, so
    # ANY new top-level field was silently dropped on the next write -- a data-loss trap.
    if store.get("owner"):
        out["owner"] = store["owner"]
    write_json(p, out)


# ----------------------------------------------------------------- income log
def add_income(store: dict, row: dict) -> dict:
    """Add/replace a month's income entry (one row per YYYY-MM, latest wins)."""
    month = str(row.get("month") or datetime.now().strftime("%Y-%m"))[:7]
    salary = round(_f(row.get("salary")), 2)
    freelance = round(_f(row.get("freelance")), 2)
    if salary < 0 or freelance < 0:
        raise ValueError("income cannot be negative")
    hist = [h for h in store.get("history", []) if h.get("month") != month]
    hist.append({"month": month, "salary": salary, "freelance": freelance,
                 "note": str(row.get("note") or "").strip()})
    hist.sort(key=lambda h: h["month"])
    return {**store, "history": hist}


def latest_income(store: dict = None) -> float:
    """Most recent month's TOTAL income (salary + freelance), or 0 if none logged."""
    store = store if store is not None else load()
    hist = store.get("history", [])
    if not hist:
        return 0.0
    last = sorted(hist, key=lambda h: h.get("month", ""))[-1]
    return round(_f(last.get("salary")) + _f(last.get("freelance")), 2)


def income_trend(store: dict = None, n: int = 6) -> list:
    """Last n months as [{month, total}] for a sparkline/trend."""
    store = store if store is not None else load()
    # A row without a month is not a month of income and is skipped, not crashed on.
    # On 11-Sep-2026 a change-log entry {at, change, why} was appended to history[] by
    # mistake; this line did h["month"] unguarded and took the whole /income page down
    # with a KeyError. One malformed row must never cost the reader the other rows.
    rows = [h for h in store.get("history", []) if isinstance(h, dict) and h.get("month")]
    hist = sorted(rows, key=lambda h: h["month"])[-n:]
    return [{"month": h["month"], "total": round(_f(h.get("salary")) + _f(h.get("freelance")), 2)}
            for h in hist]


# ----------------------------------------------------------------- SIP plan
#
# THE STEP-UP IS A CAREER ASSUMPTION, NOT A SETTING (28-Aug-2026).
# `stepup_pct` is expressed in REAL (net-of-inflation) terms, because every engine that
# consumes it models in today's rupees. A 10% REAL step-up therefore means the SIP must
# out-run inflation by 10% EVERY YEAR for decades — nominally ~17%/yr — which is a claim
# about income, not about a savings app setting. Unlabelled, it can silently take ~15
# years off the published years-to-goal. So it is labelled at the source, here, and every
# reader gets the label whether or not it thinks to ask.
STEPUP_DEFAULT_PCT = 0.0     # the only defensible default: flat in REAL terms
STEPUP_KIND = "real"         # frame of stepup_pct — never nominal
STEPUP_CAREER_NOTE = (
    "ASSUMPTION, not a setting: stepup_pct is REAL (above inflation), so any non-zero value "
    "asserts that income keeps rising faster than inflation for the whole horizon. That "
    "is a CAREER plan and must be presented as one (Rule #65 — it is not a forecast the "
    "system can make for the owner). 0% is the honest default.")


def set_sip(store: dict, amount: "float | str" = 0, stepup_pct: "float | str" = 0) -> dict:
    """Set the SIP plan, PRESERVING any sibling keys already in the sip block.

    The preserve matters: the sip block may carry a `note` recording where the amount came
    from (Rule #66). Replacing the whole dict on a UI save would erase it.
    """
    a = max(0.0, _f(amount))
    s = max(0.0, min(50.0, _f(stepup_pct)))   # cap step-up 0-50% sanity
    prior = dict(store.get("sip") or {})
    prior.update({"amount": round(a, 2), "stepup_pct": round(s, 2), "stepup_kind": STEPUP_KIND})
    return {**store, "sip": prior}


def get_sip(store: dict = None) -> dict:
    """The stored SIP plan, with the step-up's FRAME and its career-assumption flag attached.

    Consumers must never have to know that `stepup_pct` means 'real' — the store says so.
    """
    store = store if store is not None else load()
    sip = dict(store.get("sip") or {})
    sip.setdefault("amount", 0)
    sip.setdefault("stepup_pct", STEPUP_DEFAULT_PCT)
    sip["stepup_kind"] = STEPUP_KIND
    sip["stepup_is_career_assumption"] = _f(sip.get("stepup_pct")) > 0.0
    sip["stepup_note"] = STEPUP_CAREER_NOTE
    return sip


# ----------------------------------------------------------------- owner (optional)
def set_owner_birth_year(store: dict, birth_year) -> dict:
    """Set owner.birth_year (a 4-digit year). This is the ONLY sanctioned source for the
    owner's age: consumers must render `age_at_goal: null` while it is unset rather than
    deriving an age from prose (Rule #1). Raises on an implausible year."""
    y = int(birth_year)
    if not (1900 <= y <= datetime.now().year):
        raise ValueError(f"implausible birth_year {y}")
    owner = dict(store.get("owner") or {})
    owner["birth_year"] = y
    return {**store, "owner": owner}


def owner_birth_year(store: dict = None):
    """The owner's birth year, or None when unset. NEVER guesses."""
    store = store if store is not None else load()
    y = (store.get("owner") or {}).get("birth_year")
    try:
        return int(y) if y is not None else None
    except (TypeError, ValueError):
        return None
