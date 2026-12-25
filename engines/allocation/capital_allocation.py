"""
CAPITAL ALLOCATION — the rupee router (target architecture 7.4).

WHY: without it nothing models WHERE each incoming rupee should go. This engine makes
the CFO's allocation logic explicit and auditable: given an amount available this month,
it routes it by priority across the buckets.

PRIORITY LADDER (deterministic, documented — not a prediction, Rule #65):
  1. SIP            — the discipline; small + it IS the wealth engine, so it runs first.
  2. EMERGENCY      — all surplus until the floor is reached (capital-preservation gate);
                      until emergency is floored, nothing flows to OPPORTUNITY.
  3. OPPORTUNITY    — build the deploy bucket toward target ONLY after emergency is safe.
  4. REINVEST       — any remainder is reinvested.

Reads: monthly SIP from income.json (Rule #67 — income_store owns SIP), emergency +
opportunity from capital_store.json. Pure core (`allocate`) is unit-testable offline.
No prices, no network, no prediction.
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


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


# ----------------------------------------------------------------- PURE allocator
def allocate(available, em_status: dict, sip_amount, opp_status: dict) -> dict:
    """PURE. Route `available` rupees across buckets by the priority ladder.

    Returns {available, plan:[{bucket, amount, reason}], allocated, leftover,
             emergency_still_short, priorities}.
    """
    available = max(0.0, _f(available))
    sip_amount = max(0.0, _f(sip_amount))
    rem = available
    plan = []

    # 1. SIP — the discipline (always first, capped at the committed amount)
    sip_alloc = min(sip_amount, rem)
    if sip_alloc > 0:
        plan.append({"bucket": "SIP", "amount": round(sip_alloc, 2),
                     "reason": "Your fixed monthly SIP comes first."})
        rem -= sip_alloc

    # 2. EMERGENCY — surplus until floor (hard gate before any opportunity deploy)
    shortfall = _f(em_status.get("shortfall"))
    emrg_alloc = min(shortfall, rem)
    if emrg_alloc > 0:
        plan.append({"bucket": "EMERGENCY", "amount": round(emrg_alloc, 2),
                     "reason": f"Emergency fund is Rs {shortfall:,.0f} below its floor."})
        rem -= emrg_alloc
    emergency_still_short = round(max(0.0, shortfall - emrg_alloc), 2)

    # 3. OPPORTUNITY — only AFTER emergency floored
    opp_gap = max(0.0, _f(opp_status.get("target")) - _f(opp_status.get("balance")))
    opp_alloc = 0.0
    if emergency_still_short <= 0 and rem > 0 and opp_gap > 0:
        opp_alloc = min(opp_gap, rem)
        plan.append({"bucket": "OPPORTUNITY", "amount": round(opp_alloc, 2),
                     "reason": f"Opportunity bucket, target Rs {_f(opp_status.get('target')):,.0f}."})
        rem -= opp_alloc

    # 4. REINVEST — remainder
    if rem > 0:
        plan.append({"bucket": "REINVEST", "amount": round(rem, 2),
                     "reason": "Remainder, to reinvest."})

    # Always-true routing ladder (independent of this month's amount)
    priorities = []
    if shortfall > 0:
        priorities.append(f"Emergency floor: Rs {shortfall:,.0f} short.")
    priorities.append(f"SIP: Rs {sip_amount:,.0f}/mo.")
    if opp_gap > 0:
        priorities.append(f"Opportunity bucket: Rs {opp_gap:,.0f} to target.")
    priorities.append("Reinvested dividends.")
    priorities = [f"{i}. {text}" for i, text in enumerate(priorities, 1)]

    return {
        "available": round(available, 2),
        "plan": plan,
        "allocated": round(available - rem, 2),
        "leftover": round(rem, 2),
        "emergency_still_short": emergency_still_short,
        "priorities": priorities,
    }


# ----------------------------------------------------------------- gather + build
def build(write: bool = True, available=None) -> dict:
    try:
        from shared import capital_store as cs
        s = cs.load()
        em = cs.emergency_status(s)
        opp = cs.opportunity_status(s)
    except Exception:
        em, opp = {}, {}
    try:
        from shared import income_store as inc
        sip = inc.get_sip().get("amount", 0)
    except Exception:
        sip = 0
    # Default available this month = the committed SIP capacity (conservative).
    avail = sip if available is None else available
    result = allocate(avail, em, sip, opp)

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/allocation/capital_allocation.py",
                          canonical_source="capital_store.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/allocation/capital_allocation.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "monthly_sip": sip,
        "emergency": em,
        "opportunity": opp,
        "this_month": result,
        "note": ("Deterministic rupee-routing by priority (SIP -> emergency floor -> opportunity "
                 "-> reinvest). Opportunity is funded ONLY after the emergency floor is met. "
                 "Your own rules as arithmetic: no advice and no prediction."),
    }
    if write:
        write_json(output_path("capital_allocation.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    r = out["this_month"]
    print(f"CAPITAL ALLOCATION ({out['generated']} IST) — available Rs {r['available']:,.0f}")
    for p in r["plan"]:
        print(f"  -> Rs {p['amount']:>8.0f}  {p['bucket']:11} {p['reason']}")
    print("  Priority ladder:")
    for pr in r["priorities"]:
        print(f"    {pr}")


if __name__ == "__main__":
    _print(build())
