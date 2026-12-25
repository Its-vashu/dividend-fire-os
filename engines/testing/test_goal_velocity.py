"""Network-free tests for engines/scanning/goal_velocity.py (pure velocity + projection)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.scanning.goal_velocity import compute_velocity


def test_insufficient_history():
    r = compute_velocity([{"date": "2026-06-01", "monthly_dividend": 100}])
    assert r["status"] == "insufficient_history" and r["velocity_per_month"] is None


def test_velocity_and_projection():
    # +60/mo over 60 days = +30/mo per month; gap (25000-160)/30 months
    snaps = [{"date": "2026-04-01", "monthly_dividend": 100},
             {"date": "2026-05-31", "monthly_dividend": 160}]
    r = compute_velocity(snaps)
    assert r["status"] == "ok"
    assert abs(r["velocity_per_month"] - 30.0) < 0.5
    assert r["current_monthly"] == 160
    assert r["months_to_goal"] and r["months_to_goal"] > 0
    assert r["years_to_goal"] == round(r["months_to_goal"] / 12.0, 1)


def test_stalled_or_negative():
    snaps = [{"date": "2026-04-01", "monthly_dividend": 200},
             {"date": "2026-05-01", "monthly_dividend": 150}]   # went down
    r = compute_velocity(snaps)
    assert r["status"] == "stalled_or_negative"
    assert r["months_to_goal"] is None and r["on_track_20y"] is False


def test_needed_velocity_and_on_track():
    # huge velocity -> on track for 20y
    snaps = [{"date": "2026-01-01", "monthly_dividend": 0},
             {"date": "2026-02-01", "monthly_dividend": 200}]   # ~200/mo per month
    r = compute_velocity(snaps)
    assert r["needed_velocity_20y"] == round((25000 - 200) / 240, 2)
    assert r["on_track_20y"] is True


def test_real_pace_is_honestly_slow():
    # a slow blended pace reaches the goal in many decades, not years
    snaps = [{"date": "2026-05-26", "monthly_dividend": 200.50},
             {"date": "2026-06-23", "monthly_dividend": 260.25}]
    r = compute_velocity(snaps)
    assert r["status"] == "ok"
    assert r["years_to_goal"] > 10   # honest: blended pace is still slow vs goal


def test_inflate_matches_known_values():
    from engines.scanning.goal_velocity import inflate
    assert 49000 <= inflate(25000, 10, 7) <= 49500       # ₹25k today @7% over 10y ≈ ₹49.2k
    assert 88000 <= inflate(25000, 20, 6.5) <= 88200     # ~₹88k in 20y @6.5%


def test_real_years_flat_pace_cannot_catch_inflation():
    from engines.scanning.goal_velocity import real_years_to_goal
    yrs, status = real_years_to_goal(340, 90, 25000, 6.5)
    assert yrs is None and status == "target_outpaces_pace"   # honest: flat pace never catches
    assert real_years_to_goal(340, 0, 25000)[1] == "no_positive_velocity"


def test_compute_velocity_exposes_real_terms_fields():
    snaps = [{"date": "2025-06-25", "monthly_dividend": 100},
             {"date": "2026-06-25", "monthly_dividend": 340}]
    r = compute_velocity(snaps)
    assert r["status"] == "ok" and r["inflation_pct"] == 6.5
    assert r["target_20y_nominal"] > 25000                       # the goal inflates
    assert r["needed_velocity_20y_real"] > r["needed_velocity_20y"]   # real pace is harder
    assert "real_years_to_goal" in r and "real_status" in r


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
