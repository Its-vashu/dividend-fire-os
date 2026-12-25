"""
ALLOCATION DRIFT — the CFO answer to "Which allocations drifted?"

WHAT: compares the CURRENT asset-class allocation (net-worth breakdown + cash) against the
ADOPTED TARGET weights and flags every class that has drifted more than ±5pp, with a plain
state: above, below or on your target. It is a pure diff over
percentages — nothing here forecasts a return or places a trade.

HONEST (the three load-bearing rules):
  - Rule #65 — NO prediction. This is arithmetic on the latest measured artifacts, not a view.
  - Rule #57 — NO trading. It says where you stand against your own target, not what to do.
  - Rule #67 — reuse canonical artifacts (READ, don't recompute). Current allocation is read from
    the canonical networth.json (net-worth) + capital_store.json (cash); the target is read from
    goal_timeline.json's adopted_allocation. This file is `canonical-adjacent`: it exposes NO new
    headline KPI, only a derived drift view over those canonical numbers.

TAXONOMY NOTE (important, and surfaced in the artifact): the CURRENT breakdown is by asset class
(equity / mutual_funds / us_stocks / cash) while the ADOPTED target is by *sleeve*
(index / dividend / ladder / global_us / gold / silver). Those are two different vocabularies, so
the target sleeves are folded onto the current asset-class taxonomy through an EXPLICIT, documented
crosswalk (SLEEVE_TO_CLASS). The drift is therefore coarse-grained (it cannot split index-vs-
dividend inside 'equity'); the crosswalk is emitted in the artifact so the mapping is auditable.

Pure core (compute_drift / classify_direction) is fully unit-testable offline with no artifacts.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json, read_json
from shared.plain_words import shown

try:
    from shared.canonical import meta_block
except Exception:  # pragma: no cover - defensive
    def meta_block(artifact_type, generated_by, canonical_source=None):
        return {"artifact_type": artifact_type, "generated_by": generated_by,
                "canonical_source": canonical_source, "schema_version": "1.0"}

# A class is "drifted" only when it is more than this many percentage-POINTS off its target.
DRIFT_TOL_PP = 5.0

# Crosswalk: target *sleeves* (goal_timeline adopted_split) -> current *asset classes*
# (networth breakdown + cash). Documented + emitted in the artifact so the fold is auditable.
SLEEVE_TO_CLASS = {
    "index": "mutual_funds",   # broad-index exposure is held via mutual funds
    "dividend": "equity",      # dividend stocks = direct Indian equity
    "ladder": "equity",        # the dip-hold ladder = direct Indian equity trades
    "global_us": "us_stocks",  # the global/US sleeve = US stocks
    "gold": "gold",            # commodity hedges — no current holding class yet
    "silver": "silver",
}

DISCLAIMER = ("arithmetic on your own numbers against your own target; not advice, not a prediction, "
              "no orders.")


# --------------------------------------------------------------------- PURE math
def classify_direction(drift_pp: float, tol: float = DRIFT_TOL_PP) -> str:
    """PURE. Internal code for a drift in percentage-points (shown in plain words, see plain_words.py).
    drift_pp > +tol  -> holding is OVER target  -> "TRIM/redirect-away"
    drift_pp < -tol  -> holding is UNDER target -> "ADD/redirect-here"
    else             -> "on-target" (inside the tolerance band)."""
    if drift_pp > tol:
        return "TRIM/redirect-away"
    if drift_pp < -tol:
        return "ADD/redirect-here"
    return "on-target"


def compute_drift(current_amounts: dict, target_pct: dict, tol: float = DRIFT_TOL_PP) -> tuple:
    """PURE. The whole engine in one testable function.

    current_amounts : {class -> ₹ amount}           (current holdings; non-negative)
    target_pct      : {class -> target PERCENT}      (0-100, already normalised to points)
    Returns (rows, needs_rebalance):
      rows = [{class, current_pct, target_pct, drift_pp, direction, flagged}, ...]
             one row per class in the UNION of both dicts (a class present in only one side
             takes 0 on the other — an all-in holding vs a 0% target IS a real drift).
      needs_rebalance = True iff any class is flagged (abs(drift_pp) > tol).
    """
    current_amounts = current_amounts or {}
    target_pct = target_pct or {}
    total = sum(float(v) for v in current_amounts.values() if v)
    classes = sorted(set(current_amounts) | set(target_pct))

    rows = []
    needs = False
    for c in classes:
        amt = float(current_amounts.get(c, 0.0) or 0.0)
        cur_pct = round((amt / total * 100.0), 2) if total > 0 else 0.0
        tgt = round(float(target_pct.get(c, 0.0) or 0.0), 2)
        drift = round(cur_pct - tgt, 2)
        flagged = abs(drift) > tol
        if flagged:
            needs = True
        rows.append({
            "class": c,
            "current_pct": cur_pct,
            "target_pct": tgt,
            "drift_pp": drift,
            "direction": classify_direction(drift, tol),
            "flagged": flagged,
        })
    return rows, needs


def summarize(rows: list, needs_rebalance: bool, tol: float = DRIFT_TOL_PP) -> str:
    """PURE. One human-readable line a CFO can read aloud."""
    n = len(rows)
    flagged = [r for r in rows if r.get("flagged")]
    if not flagged:
        return f"All {n} asset class(es) within ±{tol:.1f} points of target."
    flagged_sorted = sorted(flagged, key=lambda r: abs(r["drift_pp"]), reverse=True)
    bits = ", ".join(f"{r['class']} {r['drift_pp']:+.1f}pp ({shown(r['direction'])})"
                     for r in flagged_sorted[:3])
    return f"{len(flagged)} of {n} class(es) are more than {tol:.1f} points off target: {bits}."


# ------------------------------------------------------- artifact assembly helpers (impure IO)
def _amount_of(entry) -> float:
    """A networth breakdown value is either a bare ₹ number or a dict carrying it — pull the ₹."""
    if isinstance(entry, dict):
        for k in ("value", "amount", "balance", "total", "inr"):
            v = entry.get(k)
            if isinstance(v, (int, float)):
                return float(v)
        return 0.0
    if isinstance(entry, (int, float)):
        return float(entry)
    return 0.0


def current_amounts_from(networth: dict, cash_amount: float) -> dict:
    """Build {class -> ₹} from the canonical networth breakdown + the cash bucket."""
    amounts: dict = {}
    breakdown = (networth or {}).get("breakdown", {}) or {}
    for cls, entry in breakdown.items():
        amounts[cls] = _amount_of(entry)
    if cash_amount:
        amounts["cash"] = float(cash_amount)
    return amounts


def target_pct_from(adopted_allocation, current_amounts: dict) -> tuple:
    """Build {class -> target PERCENT} from goal_timeline's adopted_allocation via the crosswalk.
    Returns (target_pct, target_source). Degrades gracefully to a clearly-labelled fallback."""
    split = None
    if isinstance(adopted_allocation, dict):
        split = (adopted_allocation.get("adopted_split")
                 or adopted_allocation.get("adopted")
                 or adopted_allocation.get("split"))
        # tolerate the shape where adopted_allocation IS the weight map itself
        if split is None and adopted_allocation and all(
                isinstance(v, (int, float)) for v in adopted_allocation.values()):
            split = adopted_allocation

    if split:
        vals = [float(v or 0.0) for v in split.values()]
        # weights may be fractions (0-1) or already percent — normalise to POINTS
        scale = 100.0 if sum(vals) <= 1.5 else 1.0
        by_class: dict = {}
        for sleeve, w in split.items():
            cls = SLEEVE_TO_CLASS.get(sleeve, sleeve)
            by_class[cls] = round(by_class.get(cls, 0.0) + float(w or 0.0) * scale, 4)
        return by_class, ("adopted_allocation.adopted_split (goal_timeline.json) folded "
                          "sleeve→class via SLEEVE_TO_CLASS crosswalk")

    # FALLBACK: no target on file -> use the current allocation as its own target (zero-drift
    # baseline). Clearly labelled so nobody mistakes a placeholder for an adopted policy.
    total = sum(float(v) for v in (current_amounts or {}).values() if v) or 0.0
    fb = {c: (round(a / total * 100.0, 4) if total > 0 else 0.0)
          for c, a in (current_amounts or {}).items()}
    return fb, ("FALLBACK: no adopted_allocation on file — current allocation used as its "
                "own target (no-drift baseline, NOT an adopted policy)")


# --------------------------------------------------------------------- build
def build(write: bool = True) -> dict:
    networth = read_json(os.path.join(_ROOT, "outputs", "reports", "networth.json"), default={}) or {}
    capital = read_json(os.path.join(_ROOT, "capital_store.json"), default={}) or {}
    goal = read_json(os.path.join(_ROOT, "outputs", "reports", "goal_timeline.json"), default={}) or {}

    emergency = float((capital.get("emergency") or {}).get("current", 0.0) or 0.0)
    opportunity = float((capital.get("opportunity") or {}).get("balance", 0.0) or 0.0)
    cash = round(emergency + opportunity, 2)

    current_amounts = current_amounts_from(networth, cash)
    total_nw = round(sum(float(v) for v in current_amounts.values() if v), 2)
    target_pct, target_source = target_pct_from(goal.get("adopted_allocation"), current_amounts)

    rows, needs = compute_drift(current_amounts, target_pct)
    summary = summarize(rows, needs)

    out = {
        "_meta": meta_block("canonical-adjacent", "engines/allocation/allocation_drift.py",
                            canonical_source="outputs/reports/networth.json"),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "rule": "Rule #57 advisory-only (no auto-trade); Rule #65 no prediction; Rule #67 reads canonical artifacts.",
        "drift_tol_pp": DRIFT_TOL_PP,
        "total_net_worth": total_nw,
        "cash_included": cash,
        "target_source": target_source,
        "sleeve_to_class_crosswalk": SLEEVE_TO_CLASS,
        "taxonomy_note": ("current is by asset class (equity/mutual_funds/us_stocks/cash); target is "
                          "by sleeve (index/dividend/ladder/global_us/gold/silver) folded onto the "
                          "current taxonomy via the crosswalk — drift is coarse-grained."),
        "sources": [
            {"file": "outputs/reports/networth.json", "role": "current allocation (net worth by class)",
             "fields": ["total", "breakdown.*.value"]},
            {"file": "capital_store.json", "role": "cash class",
             "fields": ["emergency.current", "opportunity.balance"]},
            {"file": "outputs/reports/goal_timeline.json", "role": "target weights",
             "fields": ["adopted_allocation.adopted_split"]},
        ],
        "classes": rows,
        "needs_rebalance": needs,
        "summary": summary,
        "disclaimer": DISCLAIMER,
    }
    if write:
        write_json(output_path("allocation_drift.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"ALLOCATION DRIFT ({out['generated']}) — net worth Rs {out['total_net_worth']:,.0f} "
          f"(cash Rs {out['cash_included']:,.0f})")
    print(f"  target source: {out['target_source']}")
    for r in out["classes"]:
        mark = "  !" if r["flagged"] else "   "
        print(f"{mark} {r['class']:14} cur {r['current_pct']:6.2f}%  tgt {r['target_pct']:6.2f}%  "
              f"drift {r['drift_pp']:+7.2f}pp  {shown(r['direction'])}")
    print(f"  needs_rebalance = {out['needs_rebalance']}")
    print(f"  {out['summary']}")
    print(f"  ({out['disclaimer']})")


if __name__ == "__main__":
    _print(build())
