"""Network-free tests for engines/position/position_engine.py (the unified verdict + island link)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.position.position_engine import decide
from shared.honesty_guard import find_direction_claims

SAFE = {"symbol": "X", "dividend_label": "SAFE", "weight": 5.0, "yield_on_cost": 5.0,
        "current_yield": 5.1, "annual_dividend": 300}


def test_clean_holding_is_hold():
    p = decide(dict(SAFE))
    assert p["verdict"] == "HOLD" and p["paper_only"] is False
    assert p["reasons"]


def test_dividend_danger_is_exit():
    p = decide({**SAFE, "dividend_label": "DANGER"})
    assert p["verdict"] == "EXIT"


def test_concentration_is_trim():
    p = decide({**SAFE, "weight": 16.0})
    assert p["verdict"] == "TRIM"


def test_value_trap_replace():
    p = decide({**SAFE, "drawdown_label": "VALUE_TRAP", "replacement_available": True,
                "replacement_hint": "NTPC, COALINDIA"})
    assert p["verdict"] == "REPLACE"


def test_island_link_add_paper_when_gate_closed():
    """The SIGNAL ISLAND -> position: a held safe name that matches the price filter becomes
    ADD, paper-gated (Rule #57) when the forward-test gate is closed."""
    p = decide({**SAFE, "deploy_eligible": True, "deploy_paper_only": True, "verify_verdict": "CLEAN_LEAD"})
    assert p["verdict"] == "ADD"
    assert p["paper_only"] is True
    assert p["signal_influenced"] is True
    assert "Matches the price filter" in p["reasons"][0]


def test_add_real_when_gate_open():
    p = decide({**SAFE, "deploy_eligible": True, "deploy_paper_only": False, "verify_verdict": "CLEAN_LEAD"})
    assert p["verdict"] == "ADD" and p["paper_only"] is False


def test_reduce_signal_beats_add_signal():
    """Capital preservation first: if a name is BOTH deploy-eligible AND dividend-DANGER, EXIT wins."""
    p = decide({**SAFE, "dividend_label": "DANGER", "deploy_eligible": True,
                "deploy_paper_only": True, "verify_verdict": "CLEAN_LEAD"})
    assert p["verdict"] == "EXIT"


def test_avoid_verify_blocks_add():
    p = decide({**SAFE, "deploy_eligible": True, "verify_verdict": "AVOID"})
    assert p["verdict"] != "ADD"


def test_exdate_caveat_on_reduce():
    p = decide({**SAFE, "weight": 16.0, "ex_date_days": 3})
    assert p["ex_date_caveat"] and "get the dividend" in p["ex_date_caveat"]


def test_verdict_is_one_of_six():
    p = decide(dict(SAFE))
    assert p["verdict"] in ("ADD", "HOLD", "TRIM", "REPLACE", "EXIT", "WATCH")


def test_no_direction_claims_in_reasons():
    for ctx in [SAFE, {**SAFE, "dividend_label": "DANGER"}, {**SAFE, "weight": 16.0},
                {**SAFE, "deploy_eligible": True, "deploy_paper_only": True, "verify_verdict": "CLEAN_LEAD"}]:
        p = decide(dict(ctx))
        for r in p["reasons"]:
            assert find_direction_claims(r) == [], f"direction claim: {r}"


def test_evidence_carried():
    p = decide({**SAFE, "cmp": 444.35})
    assert p["evidence"]["cmp"] == 444.35 and p["evidence"]["dividend_label"] == "SAFE"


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
