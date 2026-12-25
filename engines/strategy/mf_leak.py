"""
MF DIRECT-vs-REGULAR EXPENSE-LEAK DETECTOR.

A REGULAR mutual-fund plan charges roughly 0.75-1.2% a year more than the DIRECT plan of
the same fund; the difference is the distributor's commission. Over 20 years that adds up.
Changing the plan counts as a redemption and a new purchase, so exit load and capital-gains
tax can apply.

This reads assets_store MF rows (which carry a `plan` field) and, for any REGULAR or
UNKNOWN-plan fund, estimates the annual leak + the 20-year compounded loss, so the user
can switch. If every fund is Direct, this only confirms there is no leak and flags funds
whose plan is not confirmed. Pure math, data-local.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.canonical import meta_block
from shared import assets_store as a

LEAK_PCT = 1.0       # typical Direct-vs-Regular expense gap (conservative; range 0.75-1.2)
HORIZON_YRS = 20
GROWTH = 0.12        # assumed equity CAGR for the 20yr lost-value projection (not a prediction)


def _compounded_loss(value: float, leak_pct: float = LEAK_PCT,
                     years: int = HORIZON_YRS, g: float = GROWTH) -> float:
    """Lost FINAL value over `years` if `value` compounds at g vs (g - leak)."""
    full = value * (1 + g) ** years
    leaked = value * (1 + g - leak_pct / 100) ** years
    return round(full - leaked, 0)


def analyze(store: dict = None) -> dict:
    store = store if store is not None else a.load()
    rows, total_value, annual_leak, lifetime_leak = [], 0.0, 0.0, 0.0
    n_regular = n_unknown = n_direct = 0
    n_value_unknown = 0
    for m in store.get("mf", []):
        # A fund whose size we do not know has an UNKNOWN leak, not a zero one (Rule #1).
        # Before 27-Aug-2026 `units or 0` silently turned "we don't know" into Rs 0, so a
        # Regular-plan folio with no unit count was published as "leaking ~Rs0/yr" — an
        # assertion of no-leak on a fund nobody had measured. Order of truth: units*nav
        # (computed) -> current_inr (broker-sourced) -> unknown.
        units, nav = m.get("units"), m.get("nav")
        if units is not None and nav is not None:
            value, value_known = round(float(units) * float(nav), 0), True
        elif m.get("current_inr") is not None:
            value, value_known = round(float(m["current_inr"]), 0), True
        else:
            value, value_known = None, False
            n_value_unknown += 1
        plan = (m.get("plan") or "Unknown").title()
        if value_known:
            total_value += value
        leaking = plan in ("Regular", "Unknown")  # Unknown = treat as 'must confirm'
        if not value_known:
            ann = life = None          # unquantifiable, and it must stay that way downstream
        else:
            ann = round(value * LEAK_PCT / 100, 0) if leaking else 0.0
            life = _compounded_loss(value) if leaking else 0.0
        if plan == "Regular":
            n_regular += 1
        elif plan == "Unknown":
            n_unknown += 1
        else:
            n_direct += 1
        rows.append({
            "id": m.get("id"), "key": m.get("key"), "name": m.get("name"),
            "value": value, "plan": plan,
            "annual_leak": ann, "lifetime_leak": life,
            "value_known": value_known,
            "status": ("VALUE UNKNOWN — leak not quantifiable" if not value_known
                       else "LEAKING — switch to Direct" if plan == "Regular"
                       else "CONFIRM plan (Direct?)" if plan == "Unknown"
                       else "Direct ✓ no leak"),
        })
        annual_leak += ann or 0.0
        lifetime_leak += life or 0.0
    rows.sort(key=lambda r: (r["lifetime_leak"] is None, r["lifetime_leak"] or 0.0), reverse=True)
    return {
        # Rule #67: this artifact had no provenance stamp at all until 27-Aug-2026.
        "_meta": meta_block("derived", "engines/strategy/mf_leak.py"),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "leak_pct_assumed": LEAK_PCT, "horizon_years": HORIZON_YRS,
        "funds": rows, "total_mf_value": round(total_value, 0),
        "n_direct": n_direct, "n_regular": n_regular, "n_unknown": n_unknown,
        # Folios whose SIZE is unknown. Their leak is excluded from the totals below, so a
        # non-zero count means the published leak is a FLOOR, not the whole number.
        "n_value_unknown": n_value_unknown,
        "value_unknown_funds": [r["name"] for r in rows if not r.get("value_known")],
        "annual_leak_now": round(annual_leak, 0),
        "lifetime_leak_20yr": round(lifetime_leak, 0),
        "headline": (
            (f"{n_regular} Regular fund(s) leaking >=Rs{annual_leak:,.0f}/yr "
             f"(>=Rs{lifetime_leak:,.0f} over 20yr) in commission"
             + (f"; {n_value_unknown} folio(s) of UNKNOWN value excluded, so this is a FLOOR"
                if n_value_unknown else "")) if n_regular else
            f"All confirmed funds are Direct ✓ ({n_unknown} to confirm)" if n_unknown else
            "All funds are Direct ✓ — no expense leak"),
        "note": ("Same fund, but the Regular plan charges about 1% a year extra commission. "
                 "Changing the plan counts as selling and buying again, so exit load and "
                 "capital-gains tax can apply. The 20-year figure assumes "
                 f"{GROWTH*100:.0f}% CAGR — illustration, not a guarantee."),
    }


def build(write: bool = True) -> dict:
    out = analyze()
    if write:
        write_json(output_path("mf_leak.json", "reports"), out)
    return out


if __name__ == "__main__":
    try:  # Windows console is cp1252; the headline has a ✓ — print UTF-8 safely
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    o = build()
    print(o["headline"])
    for r in o["funds"]:
        val = f"Rs{r['value']:>9,.0f}" if r.get("value") is not None else "Rs        ?"
        print(f"  {r['name']:<26} {val}  {r['plan']:<8} {r['status']}")
