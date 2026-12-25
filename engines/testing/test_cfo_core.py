"""Network-free tests for engines/advisor/cfo_core.py (pure synthesizer)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.advisor.cfo_core import build_cfo, deterministic_text
from shared.honesty_guard import find_direction_claims

COCKPIT = {
    "net_worth": 240000, "monthly_dividend": 340, "annual_dividend": 4080,
    "goal_progress_pct": 1.36, "monthly_sip": 3400, "income_latest": 10000,
    "emergency": {"current": 40000, "floor": 50000, "ok": False, "shortfall": 10000},
    "opportunity": {"balance": 0, "target": 25000},
    "investable_cash": 0, "cut_radar_danger": 0, "cut_radar_count": 12, "review_trim": 6,
    "flags": [
        {"priority": "HIGH", "category": "emergency", "text": "Emergency short — bhar."},
        {"priority": "HIGH", "category": "income", "text": "Income badha — #1 lever."},
        {"priority": "INFO", "category": "goal", "text": "Dividend 1.36% of goal."},
    ],
}
ALLOC = {"this_month": {"plan": [{"bucket": "SIP", "amount": 3400, "reason": "x"}]}}
OPP = {"gate_met": False, "deploy_allowed": False, "counts": {"WAIT_FUND_BUCKET": 7}}


def test_cfo_state_assembled_from_canonical_cockpit():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    st = cfo["cfo_state"]
    assert st["net_worth"] == 240000
    assert st["monthly_dividend"] == 340
    assert st["emergency"]["ok"] is False
    assert st["gate_met"] is False and st["deploy_allowed"] is False


def test_top_focus_is_high_priority():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    # first advice item must be HIGH and top_focus must match a HIGH text
    assert cfo["advice"][0]["priority"] == "HIGH"
    assert any(s["priority"] == "HIGH" and s["text"] == cfo["top_focus"] for s in cfo["advice"])


def test_allocation_line_added():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    assert any(s["category"] == "allocation" for s in cfo["advice"])


def test_deploy_line_is_paper_when_gate_closed():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    dep = [s for s in cfo["advice"] if s["category"] == "deploy"]
    assert dep and "on paper only" in dep[0]["text"]
    assert dep[0]["priority"] == "INFO"  # not actionable real money


def test_deploy_line_actionable_when_gate_open():
    opp_open = {"gate_met": True, "deploy_allowed": True, "counts": {"DEPLOY": 2}}
    cfo = build_cfo(COCKPIT, ALLOC, opp_open, {})
    dep = [s for s in cfo["advice"] if s["category"] == "deploy"]
    assert dep and dep[0]["priority"] == "MED"


def test_headline_has_networth_and_goal():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    assert "240,000" in cfo["headline"] and "goal" in cfo["headline"].lower()


def test_no_direction_claims_anywhere():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    assert find_direction_claims(cfo["headline"]) == []
    for s in cfo["advice"]:
        assert find_direction_claims(s["text"]) == []


def test_deterministic_text_nonempty():
    cfo = build_cfo(COCKPIT, ALLOC, OPP, {})
    t = deterministic_text(cfo)
    assert t and cfo["headline"] in t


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
