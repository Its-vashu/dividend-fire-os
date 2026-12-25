"""
CAPITAL ALLOCATION POLICY A1 — turns the MEASURED FIX-1 allocation
result into ONE locked policy. NO new backtests: it reads the already-computed goal_timeline.json
(allocation_search + ladder_subreport), networth.json and holdings.json, and uses the GTE's OWN
Monte-Carlo (fire_projection helpers) only to run the pre-registered adopt/reject check.

Every clause CITES the artifact field it comes from (Rule #65 — no uncited rule). Nothing
auto-trades (Rule #57): the policy tells the OWNER where each fresh rupee goes; execution is manual.

Outputs:
  outputs/reports/allocation_policy.json   (_meta per Rule #67)
  docs/policy/CAPITAL_ALLOCATION_POLICY.md (short human doc)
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
from engines.analysis.fire_projection import monte_carlo_terminals, _pctile

GT_FILE = os.path.join(_ROOT, "outputs", "reports", "goal_timeline.json")
NW_FILE = os.path.join(_ROOT, "outputs", "reports", "networth.json")
POLICY_JSON = output_path("allocation_policy.json", "reports")
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")

HORIZON_Y = 15                 # the GTE allocation horizon
N_SIMS = 10000
SEED = 42
ACCEPT_THRESHOLD_PCT = 2.0     # adopt only if new terminal median beats current by >= 2%
CONVERSION_YIELD_PCT = 4.0     # H13 blended conversion yield (needed corpus ~Rs 1.5Cr)
LADDER_HARD_CAP = 25000.0      # absolute ladder ceiling (the "25k ladder fund")
LADDER_PORTFOLIO_PCT = 5.0     # ... capped further at 5% of portfolio (fractional-Kelly on ~0 edge)


def _blended_return(weights: dict, sleeves: dict) -> float:
    return round(sum(float(w) * sleeves[k]["real_return"] for k, w in weights.items() if k in sleeves), 3)


def _mc_p50(blended_return_pct: float, sip: float, step_pct: float, vol_pct: float,
            years: int = HORIZON_Y) -> float:
    """GTE Monte-Carlo terminal-wealth P50 for a FLOW at a blended real return (p0=0 isolates the
    allocation decision, matching FIX-1's flow-only allocation_search)."""
    terms = monte_carlo_terminals(0.0, sip, step_pct, blended_return_pct, vol_pct, years, N_SIMS, SEED)
    return round(_pctile(terms, 50))


def build(write: bool = True) -> dict:
    gt = json.load(open(GT_FILE, encoding="utf-8"))
    al = gt["allocation_search"]
    sleeves = al["sleeves"]
    new_split = al["best_income_split"]["weights"]
    inputs = gt["inputs"]
    corpus_total = float(inputs["corpus_total"])
    corpus = inputs["corpus_by_sleeve"]            # {equity, mutual_funds, us_stocks}
    sip = float(inputs["contribution"]["configured_sip_monthly"])
    step = float(inputs["contribution"]["configured_sip_stepup_pct"])
    vol = float(gt["years_to_goal"]["real_vol_pct"])
    inputs_hash = gt.get("inputs_hash")
    ladder_kill = gt["ladder_subreport"]["kill_criterion_result"]
    ladder_detail = al["ladder_detail"]
    premium_traps = al["premium_traps"]

    # CURRENT actual allocation, mapped to the GTE sleeves (honest, conservative mapping):
    #   direct equity (dividend/quality holdings) -> dividend sleeve
    #   mutual funds -> index sleeve (do NOT credit small-cap with unproven excess return)
    #   US stocks -> global_us sleeve
    total = sum(float(v) for v in corpus.values()) or corpus_total
    current_split = {
        "dividend": round(float(corpus.get("equity", 0)) / total, 4),
        "index": round(float(corpus.get("mutual_funds", 0)) / total, 4),
        "global_us": round(float(corpus.get("us_stocks", 0)) / total, 4),
    }

    # ---- PRE-REGISTERED ACCEPTANCE (written BEFORE the numbers are computed) ----
    prereg = {
        "stated_before_run": True,
        "rule": (f"Adopt the FIX-1 best split ONLY if its GTE-MC terminal median beats the CURRENT "
                 f"allocation's by >= {ACCEPT_THRESHOLD_PCT}%. Else the current allocation STANDS."),
        "threshold_pct": ACCEPT_THRESHOLD_PCT,
        "metric": "flow-only terminal-wealth P50 over 15y (GTE Monte-Carlo, real terms, same SIP/vol/seed)",
        "note": "terminal income-after-conversion is proportional to terminal wealth (same 4% conversion), "
                "so a wealth-P50 comparison IS the income comparison (H3).",
    }

    # ---- compute (after the rule is fixed) ----
    new_br = _blended_return(new_split, sleeves)
    cur_br = _blended_return(current_split, sleeves)
    new_p50 = _mc_p50(new_br, sip, step, vol)
    cur_p50 = _mc_p50(cur_br, sip, step, vol)
    improvement_pct = round((new_p50 / cur_p50 - 1) * 100, 2) if cur_p50 else None
    adopt = bool(improvement_pct is not None and improvement_pct >= ACCEPT_THRESHOLD_PCT)

    acceptance = {
        "new_split": new_split, "new_blended_real_return_pct": new_br, "new_terminal_p50": new_p50,
        "current_split": current_split, "current_blended_real_return_pct": cur_br,
        "current_terminal_p50": cur_p50, "improvement_pct": improvement_pct,
        "threshold_pct": ACCEPT_THRESHOLD_PCT, "adopt": adopt,
        "sensitivity_note": ("the improvement is driven by the global_us sleeve's CAPPED 8% real "
                             "assumption (recency/currency risk, premium trap). If global_us real ~= "
                             "index (6%), the edge narrows toward the threshold — see clause 5."),
    }

    ladder_cap = round(min(LADDER_HARD_CAP, LADDER_PORTFOLIO_PCT / 100.0 * corpus_total))

    # ---- the six locked clauses, each CITING its artifact field (Rule #65) ----
    adopted_split = new_split if adopt else current_split
    policy = {
        "1_flow_policy": {
            "clause": (f"Every fresh SIP rupee (Rs {sip:,.0f}/mo, +{step:.0f}%/yr step-up) follows the "
                       f"{'ADOPTED new' if adopt else 'CURRENT (new split rejected)'} split: "
                       + ", ".join(f"{k} {v*100:.0f}%" for k, v in adopted_split.items() if v > 0)
                       + ". Objective = terminal income AFTER conversion (accumulate total-return, "
                       "convert at goal — H3), NOT trailing yield during accumulation."),
            "cite": "goal_timeline.json > allocation_search.best_income_split.weights + .objective_primary",
            "measured_values": {"new_split": new_split, "terminal_monthly_income_after_conversion":
                                al["best_income_split"]["terminal_monthly_income"]},
        },
        "2_ladder_fund_sizing": {
            "clause": (f"The dip/ladder edge is measured-weak (per-trade net {ladder_detail['per_trade_net_pct']}% "
                       f"= drift; honest real return {ladder_detail['honest_real_return_pct']}%; "
                       f"ladder_is_plan=FALSE, P(25k->4L by yr10)={ladder_kill['P_4L_by_yr10_honest_pct']}% < 10%). "
                       f"Fractional-Kelly on a ~0 edge => ~0 optimal size. Cap the ladder fund at "
                       f"min(Rs {LADDER_HARD_CAP:,.0f}, {LADDER_PORTFOLIO_PCT:.0f}% of portfolio) = Rs {ladder_cap:,.0f} "
                       f"now. Ladder PROFITS flow to the CORE sleeves — never back into ladder growth "
                       "(satellite stays satellite)."),
            "cite": ("dip_hold_oos.json (per_trade_net, cost 0.66%) + goal_timeline.json > "
                     "ladder_subreport.kill_criterion_result.ladder_is_plan + allocation_search.ladder_detail"),
            "measured_values": {"ladder_cap_now": ladder_cap, "hard_cap": LADDER_HARD_CAP,
                                "portfolio_pct_cap": LADDER_PORTFOLIO_PCT,
                                "honest_real_return_pct": ladder_detail["honest_real_return_pct"],
                                "ladder_is_plan": ladder_kill["ladder_is_plan"]},
        },
        "3_existing_corpus_migration": {
            "clause": (f"Current holdings (equity Rs {corpus.get('equity',0):,.0f} / MF Rs "
                       f"{corpus.get('mutual_funds',0):,.0f} / US Rs {corpus.get('us_stocks',0):,.0f}) migrate "
                       "toward the target split GRADUALLY — ONLY via (a) fresh flows and (b) the annual "
                       "Rs 1,25,000 LTCG-tax-free harvesting budget. ZERO forced churn beyond that "
                       "(round-trip cost 0.66% is a measured, certain drag; the migration benefit is not)."),
            "cite": ("networth.json > breakdown + holdings.json; Rule #18 (Rs 1.25L LTCG-free); "
                     "dip_hold_oos.json cost_pct=0.66"),
            "measured_values": {"corpus_by_sleeve": corpus, "annual_ltcg_free_budget": 125000,
                                "roundtrip_cost_pct": 0.66},
        },
        "4_terminal_glide_rule": {
            "clause": ("Do NOT hold a high-dividend/income architecture during accumulation. Conversion "
                       f"to the ~{CONVERSION_YIELD_PCT}% income architecture BEGINS only in the final ~2-3 "
                       "years before the goal corpus — triggered by a GTE MILESTONE (portfolio nearing the "
                       "needed corpus), NOT by a calendar date."),
            "cite": ("goal_timeline.json > allocation_search.objective_primary (H3) + milestone_dates "
                     "(the trigger) + inputs.needed_corpus_by_yield (H13, ~Rs 1.5Cr @ 4%)"),
            "measured_values": {"conversion_yield_pct": CONVERSION_YIELD_PCT,
                                "needed_corpus_by_yield": inputs.get("needed_corpus_by_yield")},
        },
        "5_gold_silver_and_global": {
            "clause": ("GOLD/SILVER: strategic cap <= 10% combined (existing 75/25 gold/silver plan), "
                       "buy-and-hold, NO tactical timing (both are hedges with ZERO yield — they do not "
                       "advance the income goal). GLOBAL/US: only via an index FUND / FoF bought at NAV — "
                       "NEVER a premium ETF (NAV-premium trap flagged on global_us). The 8% real is a "
                       "CAPPED assumption (recency + currency risk), not a promise."),
            "cite": ("goal_timeline.json > allocation_search.premium_traps (global_us) + sleeves.global_us.note; "
                     "GOLD_SILVER_PLAN.md (75/25)"),
            "measured_values": {"gold_silver_cap_pct": 10, "premium_trap_sleeves": [t["sleeve"] for t in premium_traps],
                                "global_us_real_return_capped_pct": sleeves["global_us"]["real_return"]},
        },
        "6_review_triggers": {
            "clause": (f"This policy is FROZEN. It re-opens ONLY when (a) the GTE inputs change materially "
                       f"(inputs_hash != {inputs_hash}) — corpus, SIP, target or the return/yield bands — OR "
                       "(b) a Track B/C candidate survives its LIVE-PAPER gate (60%+ on 30+ resolved live "
                       "signals, Rule #57). No opinion, news or backtest re-opens it."),
            "cite": ("goal_timeline.json > inputs_hash; Rule #57 + forward_test_verdict.json (the gate)"),
            "measured_values": {"frozen_at_inputs_hash": inputs_hash},
        },
    }

    try:
        from shared.canonical import meta_block
        meta = meta_block("policy", "engines/allocation/allocation_policy.py",
                          canonical_source="goal_timeline.json")
    except Exception:
        meta = {"artifact_type": "policy", "generated_by": "engines/allocation/allocation_policy.py"}

    out = {
        "_meta": meta,
        "policy_id": "A1",
        "title": "Capital Allocation Policy A1 (flow split, ladder sizing, migration, glide, hedges, review)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED (new split)" if adopt else "REJECTED — current allocation stands",
        "frame": "REAL (net-of-inflation) returns, today's rupees. Advisory only; owner executes manually (Rule #57).",
        "sources": {
            "goal_timeline": "outputs/reports/goal_timeline.json",
            "dip_hold_oos": "outputs/reports/dip_hold_oos.json",
            "networth": "outputs/reports/networth.json",
            "holdings": "holdings.json",
        },
        "pre_registered_acceptance": prereg,
        "acceptance_result": acceptance,
        "policy": policy,
        "execution_note": "Nothing auto-trades (Rule #57). The policy routes each FRESH rupee; the owner places the order.",
        "verdict": (
            f"A1 {'ADOPTED' if adopt else 'REJECTED (current stands)'}: new split terminal median "
            f"Rs {new_p50:,} vs current Rs {cur_p50:,} = {improvement_pct:+.2f}% "
            f"(threshold >= {ACCEPT_THRESHOLD_PCT}%). "
            f"Flow -> {', '.join(f'{k} {v*100:.0f}%' for k, v in adopted_split.items() if v > 0)}; "
            f"ladder capped Rs {ladder_cap:,} (satellite, profits out); migrate via flows + LTCG harvest only; "
            f"convert to ~4% income only in the final 2-3y (H3); gold/silver <=10% hedge; global via FoF at NAV. "
            "Frozen until inputs_hash changes or a Track B/C survivor passes the live gate."
        ),
    }

    if write:
        write_json(POLICY_JSON, out)
        _write_md(out)
    return out


def _write_md(out: dict) -> None:
    a = out["acceptance_result"]
    p = out["policy"]
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    lines = [
        "# Capital Allocation Policy — A1", "",
        f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  "
        "Advisory only — nothing auto-trades (Rule #57). Every clause cites the measured artifact it comes from (Rule #65).",
        "",
        "> Frame: REAL (net-of-inflation) returns, today's rupees. Income is needed only AT the goal, so we "
        "ACCUMULATE for total return and CONVERT to the income architecture at the end (H3).",
        "",
        "## Pre-registered acceptance (written before the numbers)",
        f"- Rule: {out['pre_registered_acceptance']['rule']}",
        f"- Metric: {out['pre_registered_acceptance']['metric']}",
        f"- **Result:** new split blended {a['new_blended_real_return_pct']}% real → terminal median "
        f"Rs {a['new_terminal_p50']:,} vs current {a['current_blended_real_return_pct']}% → Rs {a['current_terminal_p50']:,} "
        f"= **{a['improvement_pct']:+.2f}%** (threshold ≥ {a['threshold_pct']}%) → "
        f"**{'ADOPT' if a['adopt'] else 'REJECT — current stands'}**.",
        f"- Sensitivity: {a['sensitivity_note']}",
        "",
        "## The six clauses",
    ]
    for key in ("1_flow_policy", "2_ladder_fund_sizing", "3_existing_corpus_migration",
                "4_terminal_glide_rule", "5_gold_silver_and_global", "6_review_triggers"):
        c = p[key]
        title = key.split("_", 1)[1].replace("_", " ").title()
        lines += [f"### {key.split('_')[0]}. {title}", c["clause"], f"> **Cites:** {c['cite']}", ""]
    lines += ["---", f"**Verdict:** {out['verdict']}", "",
              "_Owner executes manually. This file is regenerated by engines/allocation/allocation_policy.py; "
              "do not hand-edit._"]
    a1_text = "\n".join(lines) + "\n"
    # PRESERVE all DOWNSTREAM policy sections (A2 = position_sizing, A4 = profit_booking, ...), each
    # marker-guarded, so an A1 re-run (e.g. the daily cron) never clobbers them.
    if os.path.exists(POLICY_MD):
        existing = open(POLICY_MD, encoding="utf-8").read()
        positions = [existing.find(m) for m in
                     ("<!-- A2:START -->", "<!-- A4:START -->", "<!-- A5:START -->", "<!-- A6:START -->",
                      "<!-- B2:START -->")]
        positions = [p for p in positions if p >= 0]
        if positions:
            a1_text = a1_text.rstrip() + "\n\n" + existing[min(positions):].lstrip("\n")
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(a1_text)


def _print(out: dict) -> None:
    a = out["acceptance_result"]
    print(f"ALLOCATION POLICY A1 — {out['status']}")
    print(f"  new blended {a['new_blended_real_return_pct']}% -> P50 Rs {a['new_terminal_p50']:,} | "
          f"current {a['current_blended_real_return_pct']}% -> Rs {a['current_terminal_p50']:,} | "
          f"improvement {a['improvement_pct']:+.2f}% (bar {a['threshold_pct']}%)")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
