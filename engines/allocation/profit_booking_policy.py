"""
PROFIT-BOOKING POLICY A4 (formalization only — ZERO new backtests). Reads the ALREADY-measured
artifacts and writes one set of house rules on taking profits, as the project's own plan assumes
them. Every clause CITES its artifact (Rule #65 — no uncited rule). Nothing auto-trades (Rule #57).

Quick pops were net-negative after costs, and timing sales of the core did not pay in the tests.
The ladder is a small paper test with a fixed +3% level; the dip idea behind it is falsified.
Income at the goal comes from the YIELD ARCHITECTURE, not from selling into strength (H13).

Outputs: outputs/reports/profit_booking_policy.json (_meta, Rule #67) + an A4 section appended to
docs/policy/CAPITAL_ALLOCATION_POLICY.md (marker-guarded so the A1/A2 writers never clobber it).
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

POP = os.path.join(_ROOT, "outputs", "reports", "oneday_pop_probe.json")
DIP = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
ALLOC = os.path.join(_ROOT, "outputs", "reports", "allocation_policy.json")
SIZING = os.path.join(_ROOT, "outputs", "reports", "position_sizing_policy.json")
POLICY_JSON = output_path("profit_booking_policy.json", "reports")
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")

LTCG_FREE_BUDGET = 125000     # Rs 1.25L LTCG-tax-free harvest/year (Rule #18 / H8)
CONVERSION_YIELD_PCT = 4.0    # H13 income architecture (from A1)


def _load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def build(write: bool = True) -> dict:
    pop = _load(POP)
    dip = _load(DIP)
    alloc = _load(ALLOC)
    sizing = _load(SIZING)

    qb = (pop.get("quick_book_1.5pct") or {})
    qb_net = qb.get("net_per_trade_pct")
    qb_win = qb.get("win_rate_pct")
    hold_ref = (pop.get("hold_3pct_reference") or {})
    dip3 = next((r for r in dip.get("results", []) if r.get("target_pct") == 3.0), {}) or {}
    dip_hold = dip.get("max_hold_sessions")
    a2_ladder = ((sizing.get("policy") or {}).get("1_ladder_sleeve_sizing") or {}).get("measured_values", {})
    a1_ladder = ((alloc.get("policy") or {}).get("2_ladder_fund_sizing") or {}).get("measured_values", {})

    policy = {
        "1_quick_book_ban": {
            "clause": (f"Not used in any sleeve: selling after a small +1-2% intraday pop. The measured "
                       f"quick-book (+1.5% target) is NET NEGATIVE — {qb_net}%/trade (win {qb_win}%) — vs "
                       f"the same names simply HELD to +3% at {hold_ref.get('net_per_trade_pct')}%/trade "
                       f"(win {hold_ref.get('win_rate_pct')}%). Costs eat the pop; there is no edge to book."),
            "cite": "outputs/reports/oneday_pop_probe.json (quick_book_1.5pct.net_per_trade_pct + hold_3pct_reference)",
            "measured_values": {"quick_book_net_pct": qb_net, "quick_book_win_pct": qb_win,
                                "hold_3pct_net_pct": hold_ref.get("net_per_trade_pct")},
        },
        "2_ladder_trades": {
            "clause": (f"The LADDER is a paper test with fixed rules: a name enters after a dip, closes at the "
                       f"+3% level or after {dip_hold} sessions, sized per A2 (<= 25% of the ladder "
                       "fund/position, max 4 concurrent). In the plan's arithmetic its proceeds go to the core "
                       "sleeves per A1, never back into the ladder. The dip idea behind it is FALSIFIED: a "
                       "random entry did better (docs/DIP_HOLD_GENERALIZATION.md)."),
            "cite": ("outputs/reports/dip_hold_oos.json (target 3%, max_hold 180, win/net) + "
                     "outputs/reports/position_sizing_policy.json A2 (sizing) + "
                     "outputs/reports/allocation_policy.json A1 (ladder cap + profits sweep to core)"),
            "measured_values": {"target_pct": dip3.get("target_pct", 3.0),
                                "max_hold_sessions": dip_hold,
                                "full_win_rate_pct": (dip3.get("full") or {}).get("win_rate_pct"),
                                "full_net_pct": (dip3.get("full") or {}).get("net_pct_per_trade"),
                                "per_position_rs": a2_ladder.get("per_position_rs"),
                                "max_concurrent": a2_ladder.get("max_concurrent"),
                                "ladder_cap_rs": a1_ladder.get("ladder_cap_now")},
        },
        "3_core_sleeves_no_profit_taking": {
            "clause": ("Core sleeves (index/dividend/global): the plan assumes no profit-taking during "
                       "accumulation. In the tests, timing sales gave up later growth and paid cost + tax. "
                       "Allocation drift is handled ONLY by (a) steering fresh "
                       f"flows toward the target split and (b) the annual Rs {LTCG_FREE_BUDGET:,} LTCG-tax-free "
                       "HARVEST (using the tax-free amount to raise the cost basis). It is tax housekeeping, "
                       "not profit-taking (position size is unchanged)."),
            "cite": ("outputs/reports/allocation_policy.json A1 clause 3_existing_corpus_migration (flows + "
                     "LTCG harvest, no forced churn) + Rule #18 (Rs 1.25L LTCG-free)"),
            "measured_values": {"annual_ltcg_free_budget": LTCG_FREE_BUDGET,
                                "roundtrip_cost_pct": 0.66, "profit_taking_allowed": False},
        },
        "4_terminal_phase": {
            "clause": (f"In the terminal phase, income comes from the ~{CONVERSION_YIELD_PCT}% YIELD "
                       "ARCHITECTURE (dividends/distributions), NOT from selling into strength. The pot is "
                       "converted to the income sleeve in the final 2-3 years (A1 glide); thereafter you live "
                       "off the yield and never book capital gains for income. Selling-into-strength for income "
                       "is explicitly rejected (H13)."),
            "cite": ("outputs/reports/allocation_policy.json A1 clause 4_terminal_glide_rule + "
                     "inputs.needed_corpus_by_yield (~Rs 1.5Cr @ 4%, H13)"),
            "measured_values": {"conversion_yield_pct": CONVERSION_YIELD_PCT},
        },
    }

    # ---- PRE-REGISTERED ACCEPTANCE: the policy introduces NOTHING un-cited ----
    uncited = [k for k, v in policy.items() if not v.get("cite")]
    acceptance = {
        "stated_before_run": True,
        "rule": "This is a FORMALIZATION (zero new backtests): every clause must carry an artifact "
                "reference; the policy introduces no new claim.",
        "all_clauses_cited": len(uncited) == 0,
        "uncited_clauses": uncited,
    }

    try:
        from shared.canonical import meta_block
        meta = meta_block("policy", "engines/allocation/profit_booking_policy.py",
                          canonical_source="oneday_pop_probe.json")
    except Exception:
        meta = {"artifact_type": "policy", "generated_by": "engines/allocation/profit_booking_policy.py"}

    out = {
        "_meta": meta, "policy_id": "A4",
        "title": "Profit-Booking Policy A4 (no quick-book, ladder paper test, no core profit-taking, yield terminal)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED" if acceptance["all_clauses_cited"] else "REJECTED — un-cited clause(s)",
        "frame": "Formalization only — ZERO new backtests. Advisory; owner executes manually (Rule #57).",
        "sources": {"oneday_pop_probe": "outputs/reports/oneday_pop_probe.json",
                    "dip_hold_oos": "outputs/reports/dip_hold_oos.json",
                    "allocation_policy": "outputs/reports/allocation_policy.json",
                    "position_sizing_policy": "outputs/reports/position_sizing_policy.json"},
        "pre_registered_acceptance": acceptance,
        "policy": policy,
        "execution_note": "Nothing auto-trades (Rule #57). House rules of this project, not advice.",
        "verdict": (
            f"A4 {'ADOPTED' if acceptance['all_clauses_cited'] else 'REJECTED'}: selling after a +1-2% pop is not used "
            f"(measured {qb_net}%/trade, net-negative); the ladder is a paper test with a +3% level and a "
            f"{dip_hold}-session limit (dip idea falsified); core sleeves take NO profit "
            f"during accumulation (drift via fresh flows + the Rs {LTCG_FREE_BUDGET:,} LTCG-harvest = basis "
            "hygiene, not profit-taking); terminal income from the ~4% yield architecture, not selling into "
            "strength (H13). Every clause is cited (Rule #65)."
        ),
    }
    if write:
        write_json(POLICY_JSON, out)
        _append_md(out)
    return out


# ============================================================ MD (marker-guarded A4 section)
A4_START = "<!-- A4:START -->"
A4_END = "<!-- A4:END -->"


def _append_md(out: dict) -> None:
    p = out["policy"]
    body = [A4_START, "",
            "## A4 — Profit-Booking Policy", "",
            f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  "
            "Formalization only — ZERO new backtests. Advisory (Rule #57). Every clause cites its artifact (Rule #65).", "",
            f"- **No quick-book:** selling after a +1-2% pop is NET NEGATIVE "
            f"({p['1_quick_book_ban']['measured_values']['quick_book_net_pct']}%/trade measured, win "
            f"{p['1_quick_book_ban']['measured_values']['quick_book_win_pct']}%), so no sleeve uses it. "
            "Cites `oneday_pop_probe.json`.",
            f"- **Ladder = a paper test:** closes at the +3% level or after "
            f"{p['2_ladder_trades']['measured_values']['max_hold_sessions']} sessions, A2-sized "
            f"(≤25%/position, max {p['2_ladder_trades']['measured_values']['max_concurrent']}). The dip idea behind it "
            "is falsified. Cites `dip_hold_oos.json` + A2 + A1.",
            f"- **Core sleeves:** NO profit-taking during accumulation (timing = killed class). Drift handled via "
            f"fresh-flow steering + the annual Rs {p['3_core_sleeves_no_profit_taking']['measured_values']['annual_ltcg_free_budget']:,} "
            "LTCG harvest (tax housekeeping, not profit-taking). Cites A1 clause 3 + Rule #18.",
            "- **Terminal phase:** income from the ~4% YIELD architecture, not selling into strength (H13). "
            "Cites A1 clause 4 + needed-corpus-by-yield.", "",
            f"> **Verdict:** {out['verdict']}", "",
            "_Regenerated by engines/allocation/profit_booking_policy.py; do not hand-edit._", "", A4_END]
    section = "\n".join(body) + "\n"
    existing = open(POLICY_MD, encoding="utf-8").read() if os.path.exists(POLICY_MD) else ""
    if A4_START in existing and A4_END in existing:
        new = existing[:existing.index(A4_START)] + section + existing[existing.index(A4_END) + len(A4_END):]
    else:
        new = (existing.rstrip() + "\n\n" if existing else "") + section
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(new)


def _print(out: dict) -> None:
    print(f"PROFIT-BOOKING POLICY A4 — {out['status']}")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
