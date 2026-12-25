"""
CFO QUESTIONS — the ten-question answer sheet (V2.0).

The CFO must always be able to answer the owner's 10 standing questions. This module maps each
question to a DETERMINISTIC answer built from ALREADY-PRODUCED canonical artifacts, and — this is
the whole point of V2.0 — every answer carries a `source` citing the validated artifact/policy it
came from. No prediction (Rule #65), no market timing, paper-only (Rule #57). It never fetches or
recomputes: it reads the reports the engines already wrote (Rule #67).

`answer_questions(reports, cfo_state)` is PURE (takes pre-loaded report dicts) so it is unit-testable
offline; cfo_core loads the reports and calls it.
"""
from __future__ import annotations

from shared.plain_words import shown


def _num(x):
    return x if isinstance(x, (int, float)) else None


def _rs(x, per=""):
    v = _num(x)
    return f"Rs {v:,.0f}{per}" if v is not None else "unknown"


def _not_built(script):
    return f"Not built yet. Run {script} to build it."


# --------------------------------------------------------------- per-question builders
# Each returns (answer_text, source_citation). All defensive: a missing artifact -> an honest
# "pending — run X" answer that still cites where the number WOULD come from.

def _q1_today(r, s):
    adv = r.get("system_advisor") or {}
    if adv.get("top_focus"):
        return adv["top_focus"], "system_advisor.json"
    if s.get("top_focus"):
        return s["top_focus"], "cfo_core.py"
    if not adv:
        return _not_built("engines/analysis/system_advisor.py"), "system_advisor.json"
    return "Nothing needs a look today.", "system_advisor.json"


def _q2_money(r, s):
    sip = r.get("sip_allocation") or {}
    picks = sip.get("picks") or []
    if picks:
        buy = ", ".join(f"{p.get('symbol')} x{p.get('qty')} ({_rs(p.get('cost_rs'))})" for p in picks[:3])
        return (f"Example split of {_rs(sip.get('investable_rs'))} by your yield and safety rules "
                f"(arithmetic, not advice): {buy}. Left over: {_rs(sip.get('leftover_cash'))}.",
                "sip_allocation.json + docs/FACTOR_ABLATION.md")
    ca = r.get("capital_allocation") or {}
    plan = (ca.get("this_month") or {}).get("plan") or []
    if plan:
        return ("By bucket: " + ", ".join(f"{_rs(p.get('amount'))}->{p.get('bucket')}" for p in plan),
                "capital_allocation.json")
    return _not_built("engines/allocation/sip_allocator.py"), "sip_allocation.json"


def _q3_progress(r, s):
    md = s.get("monthly_dividend")
    gt = r.get("goal_timeline") or {}
    ytg = gt.get("years_to_goal") or {}
    p50 = ytg.get("p50")
    tgt50 = gt.get("target_monthly_real") or 50000
    line = f"Now {_rs(md, '/mo')} dividend"
    if _num(md) is not None:
        line += f" (~{md/tgt50*100:.1f}% of {_rs(tgt50,'/mo')} goal)"
    if p50 is not None:
        line += f"; about {p50} years to the goal (middle estimate, SIP grows with income)"
    return line + ".", "dividend_roadmap.json + goal_timeline.json"


def _q4_slowing(r, s):
    gt = r.get("goal_timeline") or {}
    cm = gt.get("constraint_map") or {}
    binding = cm.get("binding") or cm.get("bottleneck")
    if binding:
        return (f"The limit is: {binding}. What you invest each month matters most; no trading "
                "rule tested here added anything.", "goal_timeline.json constraint_map + OPERATING_PRINCIPLES")
    return ("The size of the monthly SIP: a small one needs decades, and income growth shortens that "
            "the most. No timing rule tested here added anything.", "OPERATING_PRINCIPLES + EVIDENCE_LEDGER")


def _q5_highest_improvement(r, s):
    adv = r.get("system_advisor") or {}
    highs = [x.get("text") for x in (adv.get("suggestions") or []) if x.get("priority") == "HIGH"]
    lead = "A higher income and a higher SIP."
    if highs:
        return f"{lead} High-priority items today: " + " | ".join(highs[:3]), "system_advisor.json + OPERATING_PRINCIPLES (income lever)"
    return lead, "OPERATING_PRINCIPLES (income = #1 lever) + system_advisor.json"


def _q6_risks(r, s):
    bits = []
    pr = r.get("portfolio_risk") or {}
    flags = pr.get("red_flags") or []
    highs = [f for f in flags if (f.get("severity") == "HIGH")]
    if highs:
        bits.append(f"{len(highs)} portfolio HIGH flag(s)")
    ds = r.get("dividend_safety") or {}
    danger = ds.get("danger") or []
    radar = ds.get("cut_radar") or []
    if danger:
        bits.append(f"dividend DANGER: {', '.join(danger[:5])}")
    if radar:
        bits.append(f"cut-radar: {', '.join(radar[:6])}")
    ir = r.get("income_risk") or {}
    iar = ir.get("income_at_risk") or {}
    if _num(iar.get("pct")) and iar["pct"] > 0:
        bits.append(f"income-at-risk {iar['pct']:.0f}% ({_rs(iar.get('rs_monthly'), '/mo')})")
    if _num(ir.get("top_concentration_pct")) and ir["top_concentration_pct"] > 25:
        bits.append(f"income concentration {ir['top_concentration_pct']:.0f}% in one stock")
    if not bits:
        return "No urgent risk flag.", "portfolio_risk.json + dividend_safety.json + income_risk.json"
    return "; ".join(bits) + ".", "portfolio_risk.json + dividend_safety.json + income_risk.json"


def _q7_dividends_expected(r, s):
    cal = r.get("dividend_salary_calendar") or {}
    months = cal.get("months") or cal.get("calendar") or []
    if isinstance(months, list) and months:
        nxt = next((m for m in months if _num((m or {}).get("expected_rs") or (m or {}).get("total"))), None)
        if nxt:
            amt = nxt.get("expected_rs") or nxt.get("total")
            return f"About {_rs(amt)} expected ({nxt.get('month') or nxt.get('label') or 'upcoming'}).", "dividend_salary_calendar.json"
    hc = r.get("holdings_calendar") or {}
    ev = hc.get("events") or []
    ex = [e for e in ev if (e or {}).get("type", "").lower().startswith("ex") or (e or {}).get("ex_date")]
    if ex:
        return f"{len(ex)} ex-date(s) coming up. Shares held before an ex-date get that dividend.", "holdings_calendar.json"
    return _not_built("engines/scanning/dividend_salary_calendar.py"), "dividend_salary_calendar.json"


def _q8_tax(r, s):
    tc = r.get("tax_checklist") or {}
    if not tc:
        return _not_built("engines/allocation/tax_checklist.py"), "tax_checklist.json"
    due = tc.get("in_window") or tc.get("due") or tc.get("reminders") or []
    if isinstance(due, list) and due:
        items = [d if isinstance(d, str) else (d.get("text") or d.get("action") or str(d)) for d in due]
        return "Tax due: " + " | ".join(items[:3]), "tax_checklist.json"
    return "No tax date in the current window.", "tax_checklist.json"


def _q9_drift(r, s):
    ad = r.get("allocation_drift") or {}
    if ad:
        if ad.get("needs_rebalance"):
            flagged = [c for c in (ad.get("classes") or []) if c.get("flagged")]
            desc = ", ".join(f"{c.get('class')} {c.get('drift_pp'):+.0f}pp ({shown(c.get('direction'))})" for c in flagged[:4])
            return f"Drift: {desc}.", "allocation_drift.json"
        return "Every class is close to your target.", "allocation_drift.json"
    return _not_built("engines/allocation/allocation_drift.py"), "allocation_drift.json"


def _q10_opportunities(r, s):
    dv = r.get("deep_value_alert") or {}
    if not dv:
        return _not_built("engines/prediction/deep_value_alert.py"), "deep_value_alert.json"
    n = (dv.get("counts") or {}).get("buy_eligible")
    of = r.get("opportunity_fund") or {}
    gate = of.get("deploy_allowed")
    if _num(n) and n > 0:
        if gate:
            return f"{n} stock(s) match all filters. The list is on /opportunities.", "deep_value_alert.json + opportunity_fund.json"
        return (f"{n} stock(s) match the price filter. They are tracked on paper only.", "deep_value_alert.json + opportunity_fund.json")
    return "No stock matches the filter today.", "deep_value_alert.json"


_QUESTIONS = [
    ("today", "What needs a look today?", _q1_today),
    ("allocate_month", "How do my rules split this month's money?", _q2_money),
    ("goal_progress", "How close am I to Rs50,000/month dividends?", _q3_progress),
    ("timeline_bottleneck", "What is slowing my timeline?", _q4_slowing),
    ("highest_improvement", "What moves my goal date the most?", _q5_highest_improvement),
    ("risks", "What risks require attention?", _q6_risks),
    ("dividends_expected", "What dividends are expected?", _q7_dividends_expected),
    ("tax_due", "What tax actions are due?", _q8_tax),
    ("allocation_drift", "Which allocations drifted?", _q9_drift),
    ("opportunities", "Which stocks match my filters today?", _q10_opportunities),
]


def answer_questions(reports: dict, cfo_state: dict) -> list:
    """PURE. reports = {artifact_stem: loaded_json}; cfo_state = cfo_core state. Returns a list of
    {id, question, answer, source} for all 10 CFO questions — every answer cites its source (V2.0)."""
    reports = reports or {}
    cfo_state = cfo_state or {}
    out = []
    for qid, text, fn in _QUESTIONS:
        try:
            ans, src = fn(reports, cfo_state)
        except Exception as e:  # a malformed artifact must never break the CFO sheet
            ans, src = f"(unavailable: {type(e).__name__})", "n/a"
        out.append({"id": qid, "question": text, "answer": ans, "source": src})
    return out


# artifact stems the CFO sheet reads (cfo_core loads these)
REPORT_SOURCES = [
    "system_advisor", "sip_allocation", "capital_allocation", "goal_timeline", "dividend_roadmap",
    "portfolio_risk", "dividend_safety", "income_risk", "dividend_salary_calendar", "holdings_calendar",
    "tax_checklist", "allocation_drift", "deep_value_alert", "opportunity_fund",
]
