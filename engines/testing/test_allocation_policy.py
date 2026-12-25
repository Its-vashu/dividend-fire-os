"""
Network-free tests for the A1 capital-allocation policy generator. Guards the mechanical logic:
blended-return math, the fractional-Kelly ladder cap (min(Rs25k, 5% of portfolio)), the pre-
registered >=2% adopt threshold, GTE-MC determinism, and that build() emits the cited clauses.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import allocation_policy as P

_SLEEVES = {"index": {"real_return": 6.0}, "dividend": {"real_return": 5.0},
            "global_us": {"real_return": 8.0}, "ladder": {"real_return": 4.8}}


def test_blended_return():
    w = {"index": 0.70, "global_us": 0.25, "ladder": 0.05}
    assert abs(P._blended_return(w, _SLEEVES) - 6.44) < 1e-9    # 0.7*6+0.25*8+0.05*4.8
    assert abs(P._blended_return({"dividend": 1.0}, _SLEEVES) - 5.0) < 1e-9


def test_mc_p50_monotone_and_deterministic():
    a = P._mc_p50(6.44, 3400, 10, 15)
    b = P._mc_p50(6.44, 3400, 10, 15)
    lo = P._mc_p50(5.0, 3400, 10, 15)
    assert a == b                       # seed-deterministic
    assert a > lo                       # higher blended return -> higher terminal median


def test_ladder_cap_is_min_of_25k_and_5pct():
    # small portfolio -> 5% binds; large portfolio -> the Rs25k hard cap binds
    assert round(min(P.LADDER_HARD_CAP, P.LADDER_PORTFOLIO_PCT / 100 * 240000)) == 12000
    assert round(min(P.LADDER_HARD_CAP, P.LADDER_PORTFOLIO_PCT / 100 * 1_000_000)) == 25000


def test_adopt_threshold_semantics():
    # +5.69% clears the 2% bar; +1% does not
    assert (5.69 >= P.ACCEPT_THRESHOLD_PCT) is True
    assert (1.0 >= P.ACCEPT_THRESHOLD_PCT) is False


def test_build_emits_cited_clauses_and_prereg_before_result():
    if not os.path.exists(P.GT_FILE):
        # build() reads the goal-timeline artifact, not part of this repository.
        pytest.skip("requires generated artifact outputs/reports/goal_timeline.json — "
                    "run engines/analysis/goal_timeline.py first")
    out = P.build(write=False)
    assert out["policy_id"] == "A1"
    assert out["pre_registered_acceptance"]["stated_before_run"] is True
    a = out["acceptance_result"]
    assert isinstance(a["improvement_pct"], (int, float))
    assert a["adopt"] == (a["improvement_pct"] >= P.ACCEPT_THRESHOLD_PCT)
    # all six clauses present and each carries a citation (Rule #65 — no uncited rule)
    for key in ("1_flow_policy", "2_ladder_fund_sizing", "3_existing_corpus_migration",
                "4_terminal_glide_rule", "5_gold_silver_and_global", "6_review_triggers"):
        assert out["policy"][key]["cite"], f"{key} missing citation"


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
