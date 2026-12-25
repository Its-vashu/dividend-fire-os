"""Network-free tests for engines/allocation/opportunity_fund.py.

The Rule #57 invariant is the most important assertion here: when the forward-test gate
is NOT met, the engine may NEVER recommend a real-money DEPLOY.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation.opportunity_fund import deploy_plan

ENTRIES = {"NTPC": {"cmp": 364.6, "target_3pct": 375.5, "shares_for_budget": 13, "cost_for_budget": 4740}}
SAFETY = {"danger": ["TATAPOWER"], "cut_radar": ["POWERGRID"]}


def _by(recs, sym):
    return next((r for r in recs if r["symbol"] == sym), None)


def test_gate_closed_no_cash_routes_to_fund_bucket():
    p = deploy_plan(["NTPC"], ENTRIES, SAFETY, gate_met=False, opp_balance=0)
    assert p["paper_only"] is True
    assert _by(p["recs"], "NTPC")["action"] == "WAIT_FUND_BUCKET"
    assert p["deploy_allowed"] is False


def test_rule57_no_real_deploy_when_gate_closed():
    # cash available + verified + gate CLOSED -> PAPER_DEPLOY, never DEPLOY
    p = deploy_plan(["NTPC"], ENTRIES, SAFETY, gate_met=False, opp_balance=25000,
                    verify_by_sym={"NTPC": "CLEAN_LEAD"})
    r = _by(p["recs"], "NTPC")
    assert r["action"] == "PAPER_DEPLOY"
    assert r["paper_only"] is True
    assert all(x["action"] != "DEPLOY" for x in p["recs"])  # the hard Rule #57 invariant


def test_real_deploy_only_when_gate_met_and_verified_and_cash():
    p = deploy_plan(["NTPC"], ENTRIES, SAFETY, gate_met=True, opp_balance=25000,
                    verify_by_sym={"NTPC": "CLEAN_LEAD"})
    r = _by(p["recs"], "NTPC")
    assert r["action"] == "DEPLOY"
    assert r["paper_only"] is False
    assert p["deploy_allowed"] is True


def test_unverified_name_must_verify_first():
    p = deploy_plan(["NTPC"], ENTRIES, SAFETY, gate_met=True, opp_balance=25000,
                    verify_by_sym={})
    assert _by(p["recs"], "NTPC")["action"] == "VERIFY_FIRST"
    assert _by(p["recs"], "NTPC")["paper_only"] is True


def test_danger_name_is_skipped_entirely():
    p = deploy_plan(["TATAPOWER", "NTPC"], ENTRIES, SAFETY, gate_met=True, opp_balance=25000,
                    verify_by_sym={"NTPC": "CLEAN_LEAD", "TATAPOWER": "CLEAN_LEAD"})
    assert _by(p["recs"], "TATAPOWER") is None  # never add to a cut-DANGER name
    assert _by(p["recs"], "NTPC")["action"] == "DEPLOY"


def test_cut_radar_name_flagged_caution():
    p = deploy_plan(["POWERGRID"], {"POWERGRID": {}}, SAFETY, gate_met=True, opp_balance=25000,
                    verify_by_sym={"POWERGRID": "CLEAN_LEAD"})
    assert _by(p["recs"], "POWERGRID")["action"] == "CAUTION_CUT_RADAR"


def test_empty_zone_ok():
    p = deploy_plan([], {}, SAFETY, gate_met=False, opp_balance=0)
    assert p["recs"] == [] and p["deploy_allowed"] is False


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
