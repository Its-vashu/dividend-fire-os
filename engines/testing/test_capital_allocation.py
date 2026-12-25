"""Network-free tests for engines/allocation/capital_allocation.py (pure router)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation.capital_allocation import allocate

EM_SHORT = {"shortfall": 10000.0, "ok": False}
EM_OK = {"shortfall": 0.0, "ok": True}
OPP = {"balance": 0.0, "target": 25000.0}


def _amt(plan, bucket):
    return sum(p["amount"] for p in plan if p["bucket"] == bucket)


def test_sip_funded_first():
    r = allocate(3400, EM_SHORT, 3400, OPP)
    assert _amt(r["plan"], "SIP") == 3400.0
    assert r["leftover"] == 0.0  # all went to SIP


def test_surplus_goes_to_emergency_before_opportunity():
    # available 15000, sip 3400 -> 3400 SIP, 10000 emergency (floored), rest 1600 -> opportunity
    r = allocate(15000, EM_SHORT, 3400, OPP)
    assert _amt(r["plan"], "SIP") == 3400.0
    assert _amt(r["plan"], "EMERGENCY") == 10000.0
    assert r["emergency_still_short"] == 0.0
    assert _amt(r["plan"], "OPPORTUNITY") == 1600.0


def test_opportunity_blocked_while_emergency_short():
    # only enough to partially fund emergency -> no opportunity at all
    r = allocate(8000, EM_SHORT, 3400, OPP)
    assert _amt(r["plan"], "OPPORTUNITY") == 0.0
    assert r["emergency_still_short"] > 0


def test_emergency_ok_routes_surplus_to_opportunity():
    r = allocate(10000, EM_OK, 3400, OPP)
    assert _amt(r["plan"], "EMERGENCY") == 0.0
    assert _amt(r["plan"], "OPPORTUNITY") == 6600.0  # 10000 - 3400 sip


def test_opportunity_capped_at_target_then_reinvest():
    opp_near_full = {"balance": 24000.0, "target": 25000.0}  # gap 1000
    r = allocate(10000, EM_OK, 3400, opp_near_full)
    assert _amt(r["plan"], "OPPORTUNITY") == 1000.0
    assert _amt(r["plan"], "REINVEST") == 5600.0  # 10000 - 3400 - 1000


def test_zero_available_no_plan():
    r = allocate(0, EM_SHORT, 3400, OPP)
    assert r["plan"] == [] and r["allocated"] == 0.0


def test_priorities_lists_emergency_first_when_short():
    r = allocate(3400, EM_SHORT, 3400, OPP)
    assert "Emergency floor" in r["priorities"][0]


if __name__ == "__main__":
    import traceback
    n = p = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); p += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{p}/{n} passed")
    sys.exit(0 if p == n else 1)
