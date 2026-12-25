"""
OPPORTUNITY FUND — which stocks pass every filter for the opportunity bucket.

NOTE (26-Jun-2026, implements docs/DIP_HOLD_GENERALIZATION.md): the dip is NOT an edge.
Random entry beats dip entry out-of-sample (clustering-robust) — the dip-hold "win-rate" is
DRIFT + survivorship, not mean-reversion alpha. The <=-5%/above-200DMA filter is only a way to
pick names to track.

A name passes every filter ONLY when ALL hold:
  (a) the name is in the DEPLOY ZONE — a quality name in a pullback
      (dip <= -5% & above 200DMA, a neutral filter) OR a deep-value buy_now pick;
  (b) it is NOT on the dividend-cut DANGER list (never add to a cut-risk name);
  (c) it passes multi-source deep-verify (CLEAN_LEAD) — else VERIFY_FIRST;
  (d) the opportunity bucket actually has cash (emergency floor funded first).

RULE #57 (non-negotiable, enforced in code): real money only after the forward-test gate
is met (60%+ on 30+ resolved live signals). Until then EVERY row is PAPER_DEPLOY with
paper_only=True. This engine NEVER emits an order. RULE #65: no direction/price prediction
and NO edge claim. The action codes are internal; people see them in plain words
(shared/plain_words.py), and none of them is advice to trade.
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
from shared.plain_words import shown, shown_counts


def _load(rel: str):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


# ----------------------------------------------------------------- PURE deploy logic
def deploy_plan(zone_syms, entries: dict, safety: dict, gate_met: bool,
                opp_balance: float, verify_by_sym: dict = None) -> dict:
    """PURE. Decide, per pullback candidate, whether/how to deploy the opportunity
    bucket. Returns {gate_met, paper_only, deploy_allowed, recs:[...], counts}.

    Rule #57: if gate_met is False, NO rec may carry action 'DEPLOY' (real money) — the
    strongest the engine will say is 'PAPER_DEPLOY' with paper_only=True.
    """
    verify_by_sym = verify_by_sym or {}
    danger = set(safety.get("danger", []) or [])
    radar = set(safety.get("cut_radar", []) or [])
    opp_balance = max(0.0, float(opp_balance or 0))
    recs = []

    for sym in zone_syms:
        if sym in danger:
            continue  # (b) never add to a dividend-cut DANGER name
        entry = entries.get(sym, {}) or {}
        verified = verify_by_sym.get(sym) == "CLEAN_LEAD"

        if opp_balance <= 0:
            action, paper, reason = ("WAIT_FUND_BUCKET", True,
                "The opportunity bucket is empty. Your rules fill the emergency fund first.")
        elif sym in radar:
            action, paper, reason = ("CAUTION_CUT_RADAR", not gate_met,
                "On the dividend cut radar. The reasons are on /risk.")
        elif not verified:
            action, paper, reason = ("VERIFY_FIRST", True,
                f"The single-stock check has not run yet: /verify/{sym}.")
        elif gate_met:
            action, paper, reason = ("DEPLOY", False,
                "Passed the price filter, the single-stock check and the paper test.")
        else:
            action, paper, reason = ("PAPER_DEPLOY", True,
                "Passed the price filter and the single-stock check. Tracked on paper only.")

        recs.append({
            "symbol": sym,
            "action": action,
            "paper_only": paper,
            "cmp": entry.get("cmp"),
            "target_3pct": entry.get("target_3pct"),
            "shares_for_budget": entry.get("shares_for_budget"),
            "cost_for_budget": entry.get("cost_for_budget"),
            "reason": reason,
        })

    # Rule #57 invariant — assert no real DEPLOY ever escapes when the gate is closed.
    if not gate_met:
        assert all(r["action"] != "DEPLOY" for r in recs), "Rule #57 violated: real DEPLOY with gate closed"

    counts = {}
    for r in recs:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    return {
        "gate_met": bool(gate_met),
        "paper_only": not gate_met,
        "deploy_allowed": bool(gate_met) and opp_balance > 0,
        "opportunity_balance": round(opp_balance, 2),
        "recs": recs,
        "counts": counts,
    }


# ----------------------------------------------------------------- gather + build
def _gate_met_from_verdict() -> bool:
    """Read the dip-hold forward-test gate. SAFE DEFAULT = False (paper) if unknown (Rule #57)."""
    fv = _load("outputs/reports/forward_test_verdict.json")
    if not fv:
        return False
    dh = (fv.get("strategies") or {}).get("dip_hold") or {}
    gate = dh.get("gate")
    if isinstance(gate, dict):
        return bool(gate.get("gate_met"))
    return bool(gate) if isinstance(gate, bool) else False


def gather() -> dict:
    # opportunity cash
    try:
        from shared import capital_store as cs
        opp_balance = cs.opportunity_balance()
    except Exception:
        opp_balance = 0.0

    gate_met = _gate_met_from_verdict()

    # deploy zone = dip-hold entry-zone candidates UNION deep-value buy_now picks
    zone, entries = [], {}
    dh = _load("outputs/signals/dip_hold_candidates.json")
    for c in (dh.get("candidates") if isinstance(dh, dict) else []) or []:
        if c.get("in_entry_zone") and c.get("symbol"):
            sym = c["symbol"]
            zone.append(sym)
            entries[sym] = {"cmp": c.get("cmp"), "target_3pct": c.get("target_3pct"),
                            "shares_for_budget": c.get("shares_for_budget"),
                            "cost_for_budget": c.get("cost_for_budget")}
    dv = _load("outputs/signals/deep_value_alert.json")
    for c in (dv.get("buy_now") if isinstance(dv, dict) else []) or []:
        sym = c.get("symbol")
        if sym and sym not in entries:
            zone.append(sym)
            entries[sym] = {"cmp": c.get("cmp"), "target_3pct": None,
                            "shares_for_budget": None, "cost_for_budget": None}

    safety = _load("outputs/reports/dividend_safety.json") or {}

    # verify verdicts (only the daily top pick is auto-verified; rest -> VERIFY_FIRST)
    verify_by_sym = {}
    dvt = _load("outputs/signals/deep_verify_top.json")
    if isinstance(dvt, dict):
        sym = dvt.get("symbol")
        verdict = dvt.get("verdict") or (dvt.get("classification") or {}).get("verdict")
        if sym and verdict:
            verify_by_sym[sym] = verdict

    return {"zone": zone, "entries": entries, "safety": safety,
            "gate_met": gate_met, "opp_balance": opp_balance, "verify_by_sym": verify_by_sym}


def build(write: bool = True) -> dict:
    g = gather()
    plan = deploy_plan(g["zone"], g["entries"], g["safety"], g["gate_met"],
                       g["opp_balance"], g["verify_by_sym"])
    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/allocation/opportunity_fund.py",
                          canonical_source="capital_store.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/allocation/opportunity_fund.py"}
    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        **plan,
        "buckets": {"emergency_floor_first": True, "deploy_source": "opportunity bucket only"},
        "note": ("Shows which stocks pass every filter: price, dividend safety, single-stock check and "
                 "cash in the bucket. The dip filter is not an edge "
                 "(docs/DIP_HOLD_GENERALIZATION.md). Not advice, no prediction, no orders."),
    }
    if write:
        write_json(output_path("opportunity_fund.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"OPPORTUNITY FUND ({out['generated']} IST)")
    print(f"  gate_met={out['gate_met']} paper_only={out['paper_only']} "
          f"deploy_allowed={out['deploy_allowed']} bucket=Rs {out['opportunity_balance']:.0f}")
    print(f"  {shown_counts(out['counts'])}")
    for r in out["recs"]:
        print(f"    {r['symbol']:11} {shown(r['action'])}: {r['reason']}")


if __name__ == "__main__":
    _print(build())
