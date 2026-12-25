"""Pure-logic guard for the 10-question answer sheet (V2.0). Every question must produce an
answer AND a non-empty source citation (the whole point of V2.0), degrade gracefully on missing
artifacts, and pull the right number from the right report."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.advisor import cfo_questions as cq


FULL = {
    "system_advisor": {"top_focus": "Income badhao — Lever-2",
                       "suggestions": [{"priority": "HIGH", "text": "REVIEW 2 holdings"}]},
    "sip_allocation": {"investable_rs": 3400, "leftover_cash": 120,
                       "picks": [{"symbol": "REC", "qty": 5, "cost_rs": 1800},
                                 {"symbol": "COALINDIA", "qty": 3, "cost_rs": 1380}]},
    "goal_timeline": {"target_monthly_real": 50000, "years_to_goal": {"p50": 31.9},
                      "constraint_map": {"binding": "contribution"}},
    "dividend_roadmap": {"target_monthly": 25000},
    "portfolio_risk": {"red_flags": [{"severity": "HIGH", "msg": "sector 40%"}]},
    "dividend_safety": {"danger": ["XYZ"], "cut_radar": ["TATAPOWER"]},
    "income_risk": {"income_at_risk": {"pct": 22.0, "rs_monthly": 41.0}, "top_concentration_pct": 30.0},
    "allocation_drift": {"needs_rebalance": True,
                         "classes": [{"class": "equity", "drift_pp": 8.0, "direction": "TRIM", "flagged": True}]},
    "deep_value_alert": {"counts": {"buy_eligible": 4}},
    "opportunity_fund": {"deploy_allowed": False},
    "tax_checklist": {"in_window": ["Submit Form 15G"]},
    "holdings_calendar": {"events": [{"type": "ex_date", "symbol": "ITC"}]},
}


def test_all_ten_questions_answered_with_source():
    qs = cq.answer_questions(FULL, {"monthly_dividend": 188})
    assert len(qs) == 10
    for q in qs:
        assert q["question"] and q["answer"], f"empty Q/A: {q['id']}"
        assert q["source"] and q["source"] != "n/a", f"missing citation for {q['id']}"


def test_answers_pull_the_right_number():
    qs = {q["id"]: q for q in cq.answer_questions(FULL, {"monthly_dividend": 188})}
    # Q2 uses the SIP allocator picks + cites it
    assert "REC" in qs["allocate_month"]["answer"] and "sip_allocation" in qs["allocate_month"]["source"]
    # Q3 frames the Rs50k goal + the P50 years
    assert "50,000" in qs["goal_progress"]["answer"] and "31.9" in qs["goal_progress"]["answer"]
    # Q6 surfaces income-at-risk + concentration + cites income_risk
    assert "income-at-risk" in qs["risks"]["answer"] and "income_risk" in qs["risks"]["source"]
    # Q9 reports the drift
    assert "equity" in qs["allocation_drift"]["answer"] and "allocation_drift" in qs["allocation_drift"]["source"]
    # Q10 is gated (deploy not allowed) -> paper only
    assert "on paper only" in qs["opportunities"]["answer"]


def test_degrades_gracefully_on_empty_reports():
    qs = cq.answer_questions({}, {})
    assert len(qs) == 10
    for q in qs:
        assert q["answer"]            # never blank
        assert q["source"]            # always cites where it WOULD come from
    # timeline bottleneck falls back to the evidence-backed "income is the lever"
    bott = next(q for q in qs if q["id"] == "timeline_bottleneck")
    assert "income" in bott["answer"].lower() and "OPERATING_PRINCIPLES" in bott["source"]


def test_report_sources_list_covers_the_builders():
    # every artifact a builder reads should be declared so cfo_core loads it
    assert "income_risk" in cq.REPORT_SOURCES
    assert "allocation_drift" in cq.REPORT_SOURCES
    assert "sip_allocation" in cq.REPORT_SOURCES
    assert len(cq.REPORT_SOURCES) >= 12


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
