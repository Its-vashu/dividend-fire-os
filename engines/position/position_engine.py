"""
POSITION ENGINE — one rule-check result per holding.

Combines, WITHOUT recomputing (Rule #67 — reads each engine's artifact):
  holdings_store / holding_action_engine (weight, cmp, ex-date, HOLD/TRIM/REVIEW)
  drawdown_lens          (DIP vs VALUE_TRAP)
  dividend_safety + cut-radar (SAFE/MODERATE/DANGER, durability)
  earnings_quality       (RED_FLAG rot)
  deep_verify            (CLEAN_LEAD/WAIT/AVOID, when verified)
  opportunity_fund       (which held names match the price filter)
  capital_allocation / capital_store (is there cash to deploy)
  portfolio_risk         (concentration — via weight)
  news_exit              (EXIT_NOW catastrophic guard)

OUTPUT: ONE verdict per holding — ADD | HOLD | TRIM | REPLACE | EXIT | WATCH — with reasons
and evidence, so two pages can never show two different results for the same holding.
These codes are internal. The page, the daily message and the printed output show them in
plain words (shared/plain_words.py), and none of them is advice to trade.

PRIORITY (capital-preservation first): EXIT > REPLACE > TRIM > ADD > WATCH > HOLD.

RULES INTACT:
  #57 — ADD is the only verdict that touches the deploy path; it carries paper_only=True until
        the forward-test gate passes. NOTHING is ever auto-executed (advisory only).
  #65 — no rule predicts price/direction; every reason is honesty-guarded.
  #67 — headline facts read from canonical/owned artifacts, never recomputed.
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
from shared.honesty_guard import assert_no_direction_claims
from shared.plain_words import shown, shown_counts
from engines.position import exit_framework as xf

VERDICT_PRIORITY = ["EXIT", "REPLACE", "TRIM", "ADD", "WATCH", "HOLD"]


def _load(rel: str):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


# ----------------------------------------------------------------- PURE decision
def decide(ctx: dict, disabled: "set|None" = None) -> dict:
    """PURE. One holding's context -> one verdict (+reasons, evidence, triggered rules).
    `disabled` = exit-rule names A3 event-study DELETEd (dropped from the framework).

    ADD = a held name that matches the price filter, has a safe dividend and passed the
    single-stock check. It is only tracked on paper (Rule #57)."""
    rules = xf.evaluate(ctx, disabled=disabled)
    codes = {r["code"] for r in rules}

    label = ctx.get("dividend_label")
    add_eligible = (bool(ctx.get("deploy_eligible"))
                    and label in ("SAFE", "MODERATE")
                    and ctx.get("verify_verdict") != "AVOID")

    if "EXIT" in codes:
        verdict = "EXIT"
    elif "REPLACE" in codes:
        verdict = "REPLACE"
    elif "TRIM" in codes:
        verdict = "TRIM"
    elif add_eligible:
        verdict = "ADD"
    elif "WATCH" in codes:
        verdict = "WATCH"
    else:
        verdict = "HOLD"

    paper_only = bool(verdict == "ADD" and ctx.get("deploy_paper_only", True))
    signal_influenced = bool(verdict == "ADD")  # the only result that comes from the price filter

    reasons = [r["reason"] for r in rules if r["code"] == verdict] or [r["reason"] for r in rules]
    if verdict == "ADD":
        checked = ("no serious flag in the single-stock check" if ctx.get("verify_verdict")
                   else "single-stock check not run yet")
        reasons = [f"Matches the price filter; dividend score {label}; {checked}. "
                   "Entries on random days did better than this filter in our test."]
    elif verdict == "HOLD" and not reasons:
        ed = ctx.get("ex_date_days")
        if ed is not None and 0 <= ed <= 7:
            reasons = [f"No rule found anything. Ex-date in {ed} days: shares held before it get the dividend."]
        else:
            reasons = ["No rule found anything."]

    # ex-date reminder (does not change the result)
    ed = ctx.get("ex_date_days")
    ex_caveat = None
    if verdict in ("TRIM", "REPLACE", "EXIT") and ed is not None and 0 <= ed <= 7:
        ex_caveat = f"Ex-date in {ed} days: shares held before it get the dividend."

    evidence = {
        "weight_pct": ctx.get("weight"),
        "cmp": ctx.get("cmp"),
        "dividend_label": label,
        "on_cut_radar": ctx.get("on_cut_radar"),
        "drawdown_label": ctx.get("drawdown_label"),
        "earnings_label": ctx.get("earnings_label"),
        "yield_on_cost": ctx.get("yield_on_cost"),
        "current_yield": ctx.get("current_yield"),
        "deploy_eligible": ctx.get("deploy_eligible"),
        "verify_verdict": ctx.get("verify_verdict"),
    }

    out = {
        "symbol": ctx.get("symbol"),
        "verdict": verdict,
        "paper_only": paper_only,
        "signal_influenced": signal_influenced,
        "reasons": reasons,
        "ex_date_caveat": ex_caveat,
        "triggered_rules": [{"rule": r["rule"], "code": r["code"]} for r in rules],
        "evidence": evidence,
    }
    # Rule #65 firewall on everything user-facing.
    for t in reasons:
        assert_no_direction_claims(t)
    if ex_caveat:
        assert_no_direction_claims(ex_caveat)
    return out


# ----------------------------------------------------------------- gather context
def gather() -> list:
    """Join every per-holding artifact by symbol into a context list (graceful on missing)."""
    ha = _load("outputs/reports/holding_actions.json") or {}
    ha_rows = {r.get("symbol"): r for r in (ha.get("rows") or []) if r.get("symbol")}

    ds = _load("outputs/reports/dividend_safety.json") or {}
    ds_rows = {r.get("symbol"): r for r in (ds.get("rows") or []) if r.get("symbol")}
    ds_danger = set(ds.get("danger") or [])
    ds_radar = set(ds.get("cut_radar") or [])

    dd = _load("outputs/reports/drawdown_lens.json") or {}
    dd_rows = {r.get("symbol"): r for r in (dd.get("rows") or []) if r.get("symbol")}

    eq = _load("outputs/reports/earnings_quality.json") or {}
    eq_rows = {r.get("symbol"): r for r in (eq.get("rows") or []) if r.get("symbol")}

    rm = _load("outputs/reports/dividend_roadmap.json") or {}
    rm_rows = {r.get("symbol"): r for r in ((rm.get("current_state") or {}).get("per_stock") or [])
               if r.get("symbol")}

    news = _load("outputs/alerts/news_driven_exit_alerts.json") or {}
    news_actions = news.get("actions") or {}

    opp = _load("outputs/reports/opportunity_fund.json") or {}
    deploy_by_sym = {}
    for r in (opp.get("recs") or []):
        sym = r.get("symbol")
        if sym:
            deploy_by_sym[sym] = r
    gate_met = bool(opp.get("gate_met"))
    # deploy-zone candidates that aren't already big holdings = rotation targets
    zone_syms = [r.get("symbol") for r in (opp.get("recs") or []) if r.get("symbol")]
    replacement_available = len(zone_syms) > 0
    replacement_hint = (", ".join(zone_syms[:3]) + (" …" if len(zone_syms) > 3 else "")) if zone_syms else None

    dvt = _load("outputs/signals/deep_verify_top.json") or {}
    verify_by_sym = {}
    if isinstance(dvt, dict) and dvt.get("symbol"):
        verify_by_sym[dvt["symbol"]] = dvt.get("verdict") or (dvt.get("classification") or {}).get("verdict")

    # deployable cash?
    try:
        from shared import capital_store as cs
        cash_available = cs.opportunity_balance() > 0
    except Exception:
        cash_available = False

    # spine = every holding holding_action knows about (covers all real lots)
    symbols = list(ha_rows.keys()) or list(rm_rows.keys())
    ctxs = []
    for sym in symbols:
        ha_r = ha_rows.get(sym, {})
        ds_r = ds_rows.get(sym, {})
        dd_r = dd_rows.get(sym, {})
        eq_r = eq_rows.get(sym, {})
        rm_r = rm_rows.get(sym, {})
        cut = ds_r.get("cut_radar") or {}
        ha_reasons = ha_r.get("reasons") or []
        catastrophic = (news_actions.get(sym) == "EXIT_NOW"
                        or (ha_r.get("action") == "REVIEW"
                            and any("catastrophic" in str(x).lower() for x in ha_reasons)))
        dep = deploy_by_sym.get(sym)
        deploy_eligible = bool(dep and dep.get("action") in ("DEPLOY", "PAPER_DEPLOY"))
        deploy_paper_only = (dep.get("paper_only", True) if dep else True) or (not gate_met)
        ctxs.append({
            "symbol": sym,
            "weight": ha_r.get("weight_pct"),
            "cmp": ha_r.get("cmp"),
            "pct_vs_200ma": ha_r.get("pct_vs_200ma"),
            "ex_date_days": ha_r.get("ex_date_days"),
            "holding_action": ha_r.get("action"),
            "holding_reasons": ha_reasons,
            "dividend_label": ds_r.get("label"),
            "on_cut_radar": bool(cut.get("flag")) or (sym in ds_radar) or (sym in ds_danger),
            "cut_radar_reason": (cut.get("reasons") or [None])[0] if cut else None,
            "drawdown_label": dd_r.get("label"),
            "drawdown_pct": dd_r.get("drawdown_pct"),
            "earnings_label": eq_r.get("label"),
            "yield_on_cost": rm_r.get("yield_on_cost"),
            "current_yield": rm_r.get("current_yield"),
            "annual_dividend": rm_r.get("annual_dividend"),
            "catastrophic": catastrophic,
            "deploy_eligible": deploy_eligible,
            "deploy_paper_only": deploy_paper_only,
            "verify_verdict": verify_by_sym.get(sym),
            "replacement_available": replacement_available,
            "replacement_hint": replacement_hint,
            "cash_available": cash_available,
            "gate_met": gate_met,
        })
    return ctxs


def build(write: bool = True) -> dict:
    ctxs = gather()
    disabled = xf.validated_deletions()          # A3 event-study DELETE verdicts (empty if none)
    positions = [decide(c, disabled=disabled) for c in ctxs]
    # sort by action severity for display
    order = {v: i for i, v in enumerate(VERDICT_PRIORITY)}
    positions.sort(key=lambda p: (order.get(p["verdict"], 9), -(p["evidence"].get("weight_pct") or 0)))
    counts = {}
    for p in positions:
        counts[p["verdict"]] = counts.get(p["verdict"], 0) + 1

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/position/position_engine.py",
                          canonical_source="holdings.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/position/position_engine.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "no_auto_trade": True,
        "advisory_only": True,
        "counts": counts,
        "n": len(positions),
        "positions": positions,
        "note": ("One rule-check result per holding, from holdings, drawdown, dividend safety, "
                 "earnings quality, the single-stock check, cash and portfolio weight. The codes are "
                 "internal states, not advice to trade. No prediction, no orders."),
    }
    if write:
        write_json(output_path("position_engine.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"POSITION ENGINE ({out['generated']} IST) — {shown_counts(out['counts'])}")
    for p in out["positions"]:
        tag = " [paper]" if p["paper_only"] else ""
        print(f"  {p['symbol']:12} {shown(p['verdict'])}{tag}: {p['reasons'][0] if p['reasons'] else ''}")


if __name__ == "__main__":
    _print(build())
