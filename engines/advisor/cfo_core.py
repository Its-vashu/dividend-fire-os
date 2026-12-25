"""
CFO CORE — the DETERMINISTIC Chief Financial Officer brain (target architecture 7.3).

This is the part of the CFO that runs with ZERO AI and survives even if every LLM goes
away (the whole point). It synthesizes
the Money Cockpit + Capital Allocation + Opportunity Fund + System Advisor into ONE
coherent, prioritized "what should I do with my money" brief + a structured cfo_state that
the optional model-agnostic adapter (cfo_adapter.py) can reason over.

HONEST (Rule #65): pure rule-based synthesis of live state — no prediction. Every advice
string is run through honesty_guard. HONEST (Rule #67): headline numbers come from the
cockpit, which reads them from canonical sources. Network-free; degrades gracefully.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, read_json, write_json
from shared.honesty_guard import assert_no_direction_claims

# artifacts under outputs/signals/ (everything else the CFO sheet reads is under outputs/reports/)
_SIGNALS_STEMS = {"deep_value_alert"}


def _load_reports() -> dict:
    """Load the already-written canonical artifacts the CFO answer-sheet cites (Rule #67 — read,
    never recompute). Missing/unreadable -> {} so the CFO degrades gracefully."""
    from engines.advisor import cfo_questions as cq
    out = {}
    for stem in cq.REPORT_SOURCES:
        sub = "signals" if stem in _SIGNALS_STEMS else "reports"
        out[stem] = read_json(output_path(f"{stem}.json", sub)) or {}
    return out

_PRIO = {"HIGH": 0, "MED": 1, "LOW": 2, "INFO": 3}


# ----------------------------------------------------------------- PURE synthesizer
def build_cfo(cockpit: dict, allocation: dict, opportunity: dict, advisor: dict) -> dict:
    """PURE. Combine the four sub-engine outputs into {cfo_state, advice, top_focus, headline}.

    advice starts from the cockpit's prioritized flags (already honesty-guarded) and adds
    ONE allocation line + ONE opportunity/deploy line, then re-sorts. top_focus = first HIGH.
    """
    cockpit = cockpit or {}
    allocation = allocation or {}
    opportunity = opportunity or {}
    advisor = advisor or {}

    em = cockpit.get("emergency") or {}
    opp = cockpit.get("opportunity") or {}

    cfo_state = {
        "net_worth": cockpit.get("net_worth"),
        "monthly_dividend": cockpit.get("monthly_dividend"),
        "annual_dividend": cockpit.get("annual_dividend"),
        "goal_progress_pct": cockpit.get("goal_progress_pct"),
        "monthly_sip": cockpit.get("monthly_sip"),
        "income_latest": cockpit.get("income_latest"),
        "emergency": {"current": em.get("current"), "floor": em.get("floor"),
                      "ok": em.get("ok"), "shortfall": em.get("shortfall")},
        "opportunity": {"balance": opp.get("balance"), "target": opp.get("target")},
        "investable_cash": cockpit.get("investable_cash"),
        "cut_radar_danger": cockpit.get("cut_radar_danger", 0),
        "cut_radar": cockpit.get("cut_radar_count", 0),
        "review_trim": cockpit.get("review_trim", 0),
        "gate_met": opportunity.get("gate_met", False),
        "deploy_allowed": opportunity.get("deploy_allowed", False),
    }

    advice = list(cockpit.get("flags") or [])

    # ONE allocation line — where this month's rupee goes
    tm = allocation.get("this_month") or {}
    plan = tm.get("plan") or []
    if plan:
        route = ", ".join(f"Rs {p['amount']:,.0f}->{p['bucket']}" for p in plan)
        advice.append({"priority": "MED", "category": "allocation",
                       "text": f"This month by your rules: {route}. (Emergency fund first, then the opportunity bucket.)"})

    # ONE opportunity/deploy line — gated (Rule #57)
    opp_counts = opportunity.get("counts") or {}
    n_zone = sum(opp_counts.values())
    if n_zone:
        if cfo_state["deploy_allowed"]:
            advice.append({"priority": "MED", "category": "deploy",
                           "text": f"{n_zone} stock(s) match all filters. The list is on /opportunities."})
        else:
            advice.append({"priority": "INFO", "category": "deploy",
                           "text": f"{n_zone} stock(s) match the price filter. They are tracked on paper only."})

    advice = sorted(advice, key=lambda s: _PRIO.get(s.get("priority"), 9))
    top_focus = next((s["text"] for s in advice if s.get("priority") == "HIGH"),
                     advice[0]["text"] if advice else "Nothing needs a look today.")

    nw = cfo_state["net_worth"]
    md = cfo_state["monthly_dividend"]
    pct = cfo_state["goal_progress_pct"]
    nw_s = f"Rs {nw:,.0f}" if isinstance(nw, (int, float)) else "unknown"
    md_s = f"Rs {md:,.0f}/mo" if isinstance(md, (int, float)) else "unknown"
    headline = (f"Net worth {nw_s}, dividend {md_s} ({pct}% of Rs 25k goal). "
                f"First item today: {top_focus}")

    # Rule #65 firewall across everything user-facing
    for s in advice:
        assert_no_direction_claims(s["text"])
    assert_no_direction_claims(headline)

    return {"cfo_state": cfo_state, "advice": advice, "top_focus": top_focus, "headline": headline}


# ----------------------------------------------------------------- gather + build
def build(write: bool = True) -> dict:
    """Run the sub-engines (network-free, write=False) and synthesize the CFO brief."""
    def _safe(fn):
        try:
            return fn()
        except Exception:
            return {}

    from engines.cockpit import money_cockpit as mc
    from engines.allocation import capital_allocation as ca
    from engines.allocation import opportunity_fund as of
    cockpit = _safe(lambda: mc.build(write=False))
    allocation = _safe(lambda: ca.build(write=False))
    opportunity = _safe(lambda: of.build(write=False))
    advisor = {}
    try:
        from engines.analysis import system_advisor as sa
        advisor = sa.build(write=False)
    except Exception:
        pass

    cfo = build_cfo(cockpit, allocation, opportunity, advisor)

    # Answer the 10 standing questions, each one naming its source file.
    from engines.advisor import cfo_questions as cq
    questions = cq.answer_questions(_load_reports(), {**cfo["cfo_state"], "top_focus": cfo["top_focus"]})

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/advisor/cfo_core.py",
                          canonical_source="money_cockpit.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/advisor/cfo_core.py"}
    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        **cfo,
        "questions": questions,
        "note": ("A summary built with fixed rules, plus answers to ten questions; every answer names "
                 "its source file. It works without any AI. Facts from your own data, not advice and "
                 "not predictions."),
    }
    if write:
        write_json(output_path("cfo_advice.json", "reports"), out)
    return out


def deterministic_text(cfo: dict) -> str:
    """Plain-text CFO brief (the fallback the adapter returns when no AI is available)."""
    lines = [cfo.get("headline", "")]
    for s in cfo.get("advice", []):
        lines.append(f"[{s.get('priority')}] {s.get('text')}")
    return "\n".join(l for l in lines if l)


def _print(out: dict) -> None:
    print(f"CFO CORE ({out['generated']} IST)")
    print("HEADLINE:", out["headline"])
    for s in out["advice"]:
        print(f"  [{s['priority']:4}] {s['category']:11} {s['text']}")


if __name__ == "__main__":
    _print(build())
