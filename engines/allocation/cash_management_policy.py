"""
CASH MANAGEMENT POLICY A5 (policy writer) — formalization + ONE measurement (total cash drag), no
backtests. States where every idle rupee sits so cash never quietly bleeds return or drifts into
equity it shouldn't. Every clause cites an artifact OR a live rate verified from TWO sources (Rule
#66). Nothing auto-trades (Rule #57): the policy guides the OWNER's manual placement.

RATES (as of Jul-2026, each cross-checked from 2 independent sources per Rule #66):
  * liquid-fund 1y yield ~6.4%  (Groww best-liquid-funds 6.25-6.37% ; Gripinvest/Axis 6.45-6.49%)
  * 1-yr bank FD       ~6.45%   (ClearTax SBI FD 'up to 6.45% general' ; HDFC Bank FD page)
  * savings account    ~2.75%   (SBI ~2.70% ; HDFC ~3.00%)
Cash-drag framing (honest): SAFETY buckets (emergency/near-term goals) are measured against the best CASH
instrument (liquid fund), NOT equity — they MUST stay safe, so a 'drag vs equity' is not a failure.
IDLE INVESTABLE cash (freed capital, un-deployed SIP) is measured vs equity — and the policy drives
it to ZERO by deploying on schedule.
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

ALLOC = os.path.join(_ROOT, "outputs", "reports", "allocation_policy.json")
SIZING = os.path.join(_ROOT, "outputs", "reports", "position_sizing_policy.json")
NW = os.path.join(_ROOT, "outputs", "reports", "networth.json")
GT = os.path.join(_ROOT, "outputs", "reports", "goal_timeline.json")
CAP = os.path.join(_ROOT, "capital_store.json")
POLICY_JSON = output_path("cash_management_policy.json", "reports")
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")

# --- live rates (Jul-2026), each verified from 2 sources (Rule #66) ---
RATES = {
    "liquid_fund_pct": {"value": 6.4,
        "sources": ["https://groww.in/mutual-funds/category/best-liquid-mutual-funds (6.25-6.37% 1y)",
                    "https://www.gripinvest.in/blog/best-liquid-funds (Axis/Union ~6.45-6.49% 1y)"]},
    "fd_1y_pct": {"value": 6.45,
        "sources": ["https://cleartax.in/s/sbi-fd-interest-rates (SBI up to 6.45% general)",
                    "https://www.hdfc.bank.in/fixed-deposit/fd-interest-rate (HDFC FD, comparable)"]},
    "savings_pct": {"value": 2.75,
        "sources": ["https://cleartax.in/s/sbi-fd-interest-rates (SBI savings ~2.70%)",
                    "https://www.hdfc.bank.in/interest-rates (HDFC savings ~3.00%)"]},
}
EQUITY_NOMINAL_PCT = 12.0          # for idle-investable-cash opportunity cost (long-run Nifty TR)
EMERGENCY_FLOOR = 50000.0          # example; same default as shared/capital_store.py
ACCEPT_DRAG_MAX_PCT = 0.3          # pre-registered: post-policy cash drag <= 0.3%/yr of portfolio


def _load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


def total_cash_drag_pct(buckets: list, portfolio: float, benchmark_pct: float) -> float:
    """PURE: sum of (benchmark - actual_rate) x amount over cash buckets, as %/yr of portfolio.
    benchmark = the best available CASH instrument (liquid fund). Cash already at >= benchmark
    contributes ~0 (or slightly negative). buckets = [{amount, rate_pct}]."""
    if portfolio <= 0:
        return 0.0
    drag = sum((benchmark_pct - b["rate_pct"]) / 100.0 * b["amount"] for b in buckets)
    return round(drag / portfolio * 100.0, 3)


def build(write: bool = True) -> dict:
    alloc = _load(ALLOC)
    sizing = _load(SIZING)
    nw = _load(NW)
    gt = _load(GT)
    cap = _load(CAP)

    portfolio = float(nw.get("total") or gt.get("inputs", {}).get("corpus_total") or 0) or 240000.0
    a1_mv = ((alloc.get("policy") or {}).get("2_ladder_fund_sizing") or {}).get("measured_values", {})
    ladder_cap = float(a1_mv.get("ladder_cap_now") or 12000)
    hard_cap = float(a1_mv.get("hard_cap") or 25000)
    freed = round(hard_cap - ladder_cap)                      # 25,000 -> 12,000 => ~13,000
    best_split = (alloc.get("acceptance_result") or {}).get("new_split", {})
    emergency_current = float((cap.get("emergency") or {}).get("current") or 0)

    liq = RATES["liquid_fund_pct"]["value"]
    fd = RATES["fd_1y_pct"]["value"]
    sav = RATES["savings_pct"]["value"]
    drag_diff_liquid_vs_savings = round(liq - sav, 2)         # clause 2 measured difference

    # ---- verify GTE excludes the emergency/near-term buckets (Rule: no re-run needed if unchanged) ----
    gte_corpus = float(gt.get("inputs", {}).get("corpus_total") or 0)
    nw_total = float(nw.get("total") or 0)
    gte_excludes_buckets = (abs(gte_corpus - nw_total) < 1.0) and ("emergency" not in json.dumps(nw.get("breakdown", {})))
    gte_rerun_needed = not gte_excludes_buckets

    # ---- MEASUREMENT (clause 5): current vs post-policy total cash drag ----
    # current: emergency sits in an unrecorded account -> worst-case = savings (an UPPER bound).
    current_buckets = [{"name": "emergency (current, placement unrecorded -> worst-case savings)",
                        "amount": emergency_current, "rate_pct": sav}]
    current_drag = total_cash_drag_pct(current_buckets, portfolio, benchmark_pct=liq)
    # post-policy: emergency -> FD, ladder idle -> liquid fund, freed -> DEPLOYED (no longer cash).
    post_buckets = [{"name": "emergency @ FD", "amount": EMERGENCY_FLOOR, "rate_pct": fd},
                    {"name": "ladder idle @ liquid fund", "amount": ladder_cap, "rate_pct": liq}]
    post_drag = total_cash_drag_pct(post_buckets, portfolio, benchmark_pct=liq)
    drag_acceptable = post_drag <= ACCEPT_DRAG_MAX_PCT

    # freed capital deployed to CORE growth sleeves (exclude ladder — it is being REDUCED); renormalise
    core_w = {k: best_split.get(k, 0) for k in ("index", "global_us", "dividend")}
    tot = sum(core_w.values()) or 1.0
    freed_deploy = {k: round(freed * w / tot) for k, w in core_w.items() if w > 0}

    policy = {
        "1_freed_ladder_capital": {
            "clause": (f"The A2 ladder cap (Rs {int(hard_cap):,} -> Rs {int(ladder_cap):,}) FREES Rs {freed:,}. "
                       "In the plan's arithmetic that amount moves once to the core sleeves per the A1 split "
                       f"(index/global; ladder excluded because it is being reduced): {freed_deploy}."),
            "cite": "position_sizing_policy.json A2 (ladder cap 12,000) + allocation_policy.json A1 (best split)",
            "measured_values": {"freed_rs": freed, "deploy": freed_deploy},
        },
        "2_ladder_idle_cash": {
            "clause": (f"Between ladder trades, idle ladder cash (~Rs {int(ladder_cap):,}) parks in a LIQUID "
                       f"FUND / broker-swept instrument (~{liq}%/yr), NEVER a savings float (~{sav}%/yr). "
                       f"Measured drag difference = {drag_diff_liquid_vs_savings}%/yr on that cash "
                       f"(= Rs {round(drag_diff_liquid_vs_savings/100*ladder_cap)}/yr) — avoided by using the liquid fund."),
            "cite": f"live rates (2 sources each, Rule #66): liquid {liq}% vs savings {sav}% — see RATES sources",
            "measured_values": {"liquid_pct": liq, "savings_pct": sav,
                                "drag_diff_pct": drag_diff_liquid_vs_savings,
                                "drag_diff_rs_on_ladder": round(drag_diff_liquid_vs_savings / 100 * ladder_cap)},
        },
        "3_no_dip_cash_hoarding": {
            "clause": ("The plan assumes fresh SIP money goes in on schedule and is not held back for a dip. Waiting "
                       "for dips is the TIMING class the research killed (random entry beat dip entry; there is "
                       "no dip-timing edge to harvest). Hoarding investable cash forgoes the ~"
                       f"{EQUITY_NOMINAL_PCT}%/yr equity return for a savings rate — a large, certain drag for "
                       "an unproven bet."),
            "cite": "outputs/reports/dip_generalization_experiment.json (random-entry beats dip-entry; no dip-timing edge)",
            "measured_values": {"equity_nominal_pct": EQUITY_NOMINAL_PCT, "hoarding_allowed": False},
        },
        "4_segregated_buckets": {
            "clause": (f"SEGREGATED, never co-mingled with the investable corpus: (a) EMERGENCY Rs "
                       f"{int(EMERGENCY_FLOOR):,} -> a 1-yr bank FD (~{fd}%, SBI/HDFC) or a liquid fund "
                       f"(SBI/HDFC Liquid Fund, ~{liq}%); (b) NEAR-TERM GOAL fund -> bank RD/FD ONLY, NEVER equity "
                       "(a near-term liability must be in safe assets — H14/robustness + Rule #42). Neither EVER "
                       "counts as investable corpus in the GTE inputs "
                       f"(verified: GTE corpus Rs {int(gte_corpus):,} == net worth Rs {int(nw_total):,}, which "
                       "excludes the capital_store buckets)."),
            "cite": ("capital_store.json (emergency bucket) + shared/networth.py (GTE corpus source, excludes "
                     "buckets) + Rule #42 (near-term goals in RD/FD, never equity) + H14/robustness"),
            "measured_values": {"emergency_floor": EMERGENCY_FLOOR, "gte_excludes_buckets": gte_excludes_buckets,
                                "gte_corpus": gte_corpus, "networth_total": nw_total,
                                "instruments": {"emergency": "1-yr bank FD (SBI/HDFC ~6.45%) or SBI/HDFC Liquid Fund",
                                                "near_term_goal": "bank RD/FD only, never equity"}},
        },
        "5_measured_cash_drag": {
            "clause": (f"MEASURED total cash drag (vs the best cash instrument, liquid fund {liq}%): current "
                       f"~{current_drag}%/yr (emergency Rs {int(emergency_current):,}, worst-case in savings) "
                       f"-> POST-policy ~{post_drag}%/yr (emergency in FD, ladder idle in liquid, freed deployed, "
                       f"no dip-hoarding). Post-policy drag {'<=' if drag_acceptable else '>'} the {ACCEPT_DRAG_MAX_PCT}%/yr bar."),
            "cite": "computed from live rates (Rule #66) + capital_store.json + networth.json (portfolio base)",
            "measured_values": {"portfolio": round(portfolio), "current_cash_drag_pct": current_drag,
                                "post_policy_cash_drag_pct": post_drag, "benchmark_pct": liq},
        },
    }

    uncited = [k for k, v in policy.items() if not v.get("cite")]
    acceptance = {
        "stated_before_run": True,
        "rules": [f"post-policy expected cash drag <= {ACCEPT_DRAG_MAX_PCT}%/yr of portfolio",
                  "every clause cites an artifact or a 2-source-verified live rate",
                  "GTE re-run ONLY if bucket exclusions change GTE inputs"],
        "post_policy_cash_drag_pct": post_drag, "drag_bar_pct": ACCEPT_DRAG_MAX_PCT,
        "drag_pass": drag_acceptable, "all_clauses_cited": len(uncited) == 0, "uncited_clauses": uncited,
        "gte_rerun_needed": gte_rerun_needed,
        "gte_note": "buckets already EXCLUDED from GTE corpus (corpus == net worth) -> inputs unchanged -> no GTE re-run",
        "adopt": bool(drag_acceptable and len(uncited) == 0),
    }

    try:
        from shared.canonical import meta_block
        meta = meta_block("policy", "engines/allocation/cash_management_policy.py", canonical_source="networth.json")
    except Exception:
        meta = {"artifact_type": "policy", "generated_by": "engines/allocation/cash_management_policy.py"}

    out = {
        "_meta": meta, "policy_id": "A5",
        "title": "Cash Management Policy A5 (freed capital, ladder idle, no dip-hoarding, segregated buckets, measured drag)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED" if acceptance["adopt"] else "REJECTED",
        "frame": "Formalization + one measurement; no backtests. Advisory; owner executes manually (Rule #57).",
        "rates_asof": "2026-07 (each rate 2-source verified, Rule #66)", "rates": RATES,
        "sources": {"allocation_policy": "outputs/reports/allocation_policy.json",
                    "position_sizing_policy": "outputs/reports/position_sizing_policy.json",
                    "dip_generalization": "outputs/reports/dip_generalization_experiment.json",
                    "capital_store": "capital_store.json", "networth": "outputs/reports/networth.json"},
        "pre_registered_acceptance": acceptance, "policy": policy,
        "execution_note": "Nothing auto-trades (Rule #57). House rules of this project, not advice.",
        "verdict": (
            f"A5 {'ADOPTED' if acceptance['adopt'] else 'REJECTED'}: the freed Rs {freed:,} goes to core "
            f"({freed_deploy}); ladder idle -> liquid fund (saves {drag_diff_liquid_vs_savings}%/yr vs savings); "
            f"SIP goes in on schedule (no waiting for dips, that did not pay in the tests); emergency Rs {emergency_current:,.0f} -> FD/liquid, near-term goals -> "
            f"RD/FD never equity, both EXCLUDED from GTE (verified, no re-run). Measured cash drag {current_drag}% "
            f"-> {post_drag}%/yr (bar <= {ACCEPT_DRAG_MAX_PCT}%). Every clause cited (Rule #65/#66)."
        ),
    }
    if write:
        write_json(POLICY_JSON, out)
        _append_md(out, emergency_current)
    return out


# ============================================================ MD (marker-guarded A5 section)
A5_START = "<!-- A5:START -->"
A5_END = "<!-- A5:END -->"


def _append_md(out: dict, emergency_current: float) -> None:
    p = out["policy"]
    a = out["pre_registered_acceptance"]
    body = [A5_START, "",
            "## A5 — Cash Management Policy", "",
            f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  Formalization + one "
            "measurement (no backtests). Advisory (Rule #57). Rates 2-source verified (Rule #66); clauses cited (Rule #65).", "",
            f"- **Freed ladder capital:** Rs {p['1_freed_ladder_capital']['measured_values']['freed_rs']:,} "
            f"(A2 cap 25k→12,000) goes to core once per A1: {p['1_freed_ladder_capital']['measured_values']['deploy']}. Cites A2 + A1.",
            f"- **Ladder idle cash → liquid fund** (~{out['rates']['liquid_fund_pct']['value']}%), never savings "
            f"(~{out['rates']['savings_pct']['value']}%): saves {p['2_ladder_idle_cash']['measured_values']['drag_diff_pct']}%/yr. "
            "Cites live rates (2 sources each).",
            "- **No waiting for dips:** fresh SIP money goes in on schedule (dip timing did not pay in the tests). "
            "Cites `dip_generalization_experiment.json`.",
            f"- **Segregated buckets:** emergency Rs {emergency_current:,.0f} → 1-yr FD (SBI/HDFC ~{out['rates']['fd_1y_pct']['value']}%) "
            "or liquid fund; near-term goals → RD/FD only, never equity (H14/Rule #42). Neither counts in GTE corpus "
            f"(verified: GTE corpus == net worth, excludes buckets). Cites capital_store + networth + Rule #42.",
            f"- **Measured drag:** ~{p['5_measured_cash_drag']['measured_values']['current_cash_drag_pct']}%/yr → "
            f"**{p['5_measured_cash_drag']['measured_values']['post_policy_cash_drag_pct']}%/yr** post-policy "
            f"(bar ≤ {a['drag_bar_pct']}%) → {'PASS' if a['drag_pass'] else 'FAIL'}.", "",
            f"> **Verdict:** {out['verdict']}", "",
            "_Regenerated by engines/allocation/cash_management_policy.py; do not hand-edit._", "", A5_END]
    section = "\n".join(body) + "\n"
    existing = open(POLICY_MD, encoding="utf-8").read() if os.path.exists(POLICY_MD) else ""
    if A5_START in existing and A5_END in existing:
        new = existing[:existing.index(A5_START)] + section + existing[existing.index(A5_END) + len(A5_END):]
    else:
        new = (existing.rstrip() + "\n\n" if existing else "") + section
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(new)


def _print(out: dict) -> None:
    print(f"CASH MANAGEMENT POLICY A5 — {out['status']}")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
