"""Network-free tests for engines/cockpit/money_cockpit.py (pure flag + cash logic)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.cockpit.money_cockpit import build_flags, investable_cash
from shared.honesty_guard import find_direction_claims


def test_investable_cash_counts_surplus_over_floor():
    # opportunity 5000 + emergency surplus (55000-50000=5000) = 10000
    assert investable_cash({"current": 55000, "floor": 50000}, {"balance": 5000}) == 10000.0


def test_investable_cash_never_dips_into_floor():
    # emergency below floor -> 0 surplus; only opportunity counts
    assert investable_cash({"current": 40000, "floor": 50000}, {"balance": 0}) == 0.0
    assert investable_cash({"current": 40000, "floor": 50000}, {"balance": 8000}) == 8000.0


def test_emergency_below_floor_flagged_high():
    flags = build_flags({"emergency": {"ok": False, "current": 40000, "floor": 50000, "shortfall": 10000},
                         "monthly_sip": 3400})
    assert any(f["category"] == "emergency" and f["priority"] == "HIGH" for f in flags)


def test_no_sip_flagged_high():
    flags = build_flags({"emergency": {"ok": True}, "monthly_sip": 0})
    assert any(f["category"] == "sip" and f["priority"] == "HIGH" for f in flags)


def test_sip_set_not_flagged():
    flags = build_flags({"emergency": {"ok": True}, "monthly_sip": 3400})
    assert not any(f["category"] == "sip" for f in flags)


def test_income_lever_always_present():
    flags = build_flags({})
    assert any(f["category"] == "income" and f["priority"] == "HIGH" for f in flags)


def test_danger_radar_priority():
    flags = build_flags({"emergency": {"ok": True}, "monthly_sip": 3400, "cut_radar_danger": 2})
    assert any(f["category"] == "risk" and f["priority"] == "HIGH" for f in flags)
    # radar (lower) only when no danger
    flags2 = build_flags({"emergency": {"ok": True}, "monthly_sip": 3400, "cut_radar_count": 3})
    assert any(f["category"] == "risk" and f["priority"] == "MED" for f in flags2)


def test_investable_surfaced_only_when_emergency_ok():
    yes = build_flags({"emergency": {"ok": True}, "monthly_sip": 3400, "investable_cash": 8000})
    assert any(f["category"] == "opportunity" for f in yes)
    no = build_flags({"emergency": {"ok": False, "current": 1, "floor": 2, "shortfall": 1},
                      "monthly_sip": 3400, "investable_cash": 8000})
    assert not any(f["category"] == "opportunity" for f in no)


def test_no_direction_claims_in_any_flag():
    """Rule #65 — cockpit flags must never contain a banned direction claim."""
    flags = build_flags({"emergency": {"ok": False, "current": 40000, "floor": 50000, "shortfall": 10000},
                         "monthly_sip": 0, "cut_radar_danger": 1, "review_trim": 2,
                         "investable_cash": 5000, "monthly_dividend": 340, "goal_progress_pct": 1.36})
    for f in flags:
        assert find_direction_claims(f["text"]) == [], f"direction claim in: {f['text']}"


def test_flags_sorted_high_first():
    flags = build_flags({"emergency": {"ok": False, "current": 1, "floor": 2, "shortfall": 1},
                         "monthly_sip": 3400, "review_trim": 1})
    assert flags[0]["priority"] == "HIGH"


if __name__ == "__main__":
    import traceback
    n = p = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn()
                p += 1
                print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}")
                traceback.print_exc()
    print(f"\n{p}/{n} passed")
    sys.exit(0 if p == n else 1)
