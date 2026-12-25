"""
Network-free test for the A4 profit-booking policy. The pre-registered acceptance is that the policy
is a FORMALIZATION that introduces NOTHING un-cited — so the central test asserts every clause carries
an artifact reference (Rule #65), plus the quick-book ban cites the measured net-negative figure.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import profit_booking_policy as A4


def test_every_clause_is_cited():
    out = A4.build(write=False)
    assert out["policy_id"] == "A4"
    assert out["pre_registered_acceptance"]["stated_before_run"] is True
    for key, clause in out["policy"].items():
        assert clause.get("cite"), f"{key} has NO artifact citation (Rule #65 violation)"
    assert out["pre_registered_acceptance"]["all_clauses_cited"] is True
    assert out["pre_registered_acceptance"]["uncited_clauses"] == []
    assert out["status"].startswith("ADOPTED")


def test_quick_book_ban_and_ladder_only():
    out = A4.build(write=False)
    qb = out["policy"]["1_quick_book_ban"]
    assert "oneday_pop_probe" in qb["cite"]
    # the ban must be backed by the MEASURED net-negative figure (not an opinion)
    assert qb["measured_values"]["quick_book_net_pct"] is not None
    assert qb["measured_values"]["quick_book_net_pct"] < 0
    # the ladder is the only sanctioned booking, citing the +3% dip edge + A2 + A1
    ladder = out["policy"]["2_ladder_trades"]
    for src in ("dip_hold_oos", "position_sizing_policy", "allocation_policy"):
        assert src in ladder["cite"]


def test_core_no_profit_taking_and_terminal_yield():
    out = A4.build(write=False)
    core = out["policy"]["3_core_sleeves_no_profit_taking"]
    assert core["measured_values"]["profit_taking_allowed"] is False
    assert "Rule #18" in core["cite"] and "allocation_policy" in core["cite"]
    term = out["policy"]["4_terminal_phase"]
    assert term["measured_values"]["conversion_yield_pct"] == 4.0
    assert "allocation_policy" in term["cite"]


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
