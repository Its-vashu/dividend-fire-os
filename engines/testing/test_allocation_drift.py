"""Pure-logic guard for the allocation-drift engine. The only thing that matters is the drift
arithmetic — current_pct, drift_pp, the ±5pp flag, the rebalance direction, and the overall
needs_rebalance bool. All pure, so tested offline with hand-built dicts (no artifacts, no IO)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import allocation_drift as ad


def _by_class(rows):
    return {r["class"]: r for r in rows}


def test_flags_drift_and_directions():
    # amounts chosen to sum to 100 so current_pct == amount, making drift exact + obvious.
    current = {"equity": 40.0, "us_stocks": 5.0, "mutual_funds": 55.0}   # -> 40% / 5% / 55%
    target = {"equity": 30.0, "us_stocks": 25.0, "mutual_funds": 45.0}   # already in PERCENT
    rows, needs = ad.compute_drift(current, target)
    by = _by_class(rows)

    # equity 40% vs 30% target -> +10pp -> flagged TRIM
    assert by["equity"]["drift_pp"] == 10.0
    assert by["equity"]["flagged"] is True
    assert by["equity"]["direction"] == "TRIM/redirect-away"

    # us_stocks 5% vs 25% target -> -20pp -> flagged ADD
    assert by["us_stocks"]["drift_pp"] == -20.0
    assert by["us_stocks"]["flagged"] is True
    assert by["us_stocks"]["direction"] == "ADD/redirect-here"

    # mutual_funds 55% vs 45% target -> +10pp -> flagged TRIM
    assert by["mutual_funds"]["drift_pp"] == 10.0
    assert by["mutual_funds"]["direction"] == "TRIM/redirect-away"

    assert needs is True


def test_balanced_set_no_flags():
    # every class inside the ±5pp band -> nothing flagged -> no rebalance.
    current = {"equity": 33.0, "mutual_funds": 34.0, "cash": 33.0}       # 33 / 34 / 33 %
    target = {"equity": 30.0, "mutual_funds": 35.0, "cash": 35.0}        # drifts +3 / -1 / -2
    rows, needs = ad.compute_drift(current, target)
    by = _by_class(rows)

    assert by["equity"]["drift_pp"] == 3.0
    assert by["mutual_funds"]["drift_pp"] == -1.0
    assert by["cash"]["drift_pp"] == -2.0
    assert all(r["flagged"] is False for r in rows)
    assert all(r["direction"] == "on-target" for r in rows)
    assert needs is False


def test_exactly_at_tolerance_is_not_flagged():
    # drift of EXACTLY +5.0pp is within tolerance (strict > tol); +5.01 flags.
    assert ad.classify_direction(5.0) == "on-target"
    assert ad.classify_direction(5.01) == "TRIM/redirect-away"
    assert ad.classify_direction(-5.0) == "on-target"
    assert ad.classify_direction(-5.01) == "ADD/redirect-here"

    current = {"a": 50.0, "b": 50.0}
    target = {"a": 45.0, "b": 55.0}                                       # drifts +5 / -5
    rows, needs = ad.compute_drift(current, target)
    assert all(not r["flagged"] for r in rows)
    assert needs is False


def test_missing_class_defaults_to_zero_on_other_side():
    # a class present in current but not target has target 0 (over-allocated to a 0% target),
    # and vice-versa — the union is covered.
    current = {"equity": 100.0}          # 100% equity
    target = {"mutual_funds": 100.0}     # target says 100% MF, 0% equity
    rows, needs = ad.compute_drift(current, target)
    by = _by_class(rows)
    assert by["equity"]["current_pct"] == 100.0
    assert by["equity"]["target_pct"] == 0.0
    assert by["equity"]["drift_pp"] == 100.0
    assert by["equity"]["direction"] == "TRIM/redirect-away"
    assert by["mutual_funds"]["current_pct"] == 0.0
    assert by["mutual_funds"]["target_pct"] == 100.0
    assert by["mutual_funds"]["drift_pp"] == -100.0
    assert by["mutual_funds"]["direction"] == "ADD/redirect-here"
    assert needs is True


def test_empty_input_is_safe():
    rows, needs = ad.compute_drift({}, {})
    assert rows == []
    assert needs is False


def test_summary_line_reflects_state():
    balanced, _ = ad.compute_drift({"equity": 50.0, "cash": 50.0},
                                   {"equity": 50.0, "cash": 50.0})
    assert "points of target" in ad.summarize(balanced, False)

    drifted, needs = ad.compute_drift({"equity": 80.0, "cash": 20.0},
                                      {"equity": 30.0, "cash": 70.0})
    line = ad.summarize(drifted, needs)
    assert "points off target" in line
    assert "equity" in line


def test_sleeve_to_class_target_fold():
    # the real crosswalk: adopted_split (sleeves, fractions) -> asset-class target percents.
    adopted = {"adopted_split": {"index": 0.7, "dividend": 0.0, "ladder": 0.05,
                                 "global_us": 0.25, "gold": 0.0, "silver": 0.0}}
    target, source = ad.target_pct_from(adopted, {"equity": 1.0, "mutual_funds": 1.0})
    # index(0.7)->mutual_funds 70%, dividend(0)+ladder(0.05)->equity 5%, global_us(0.25)->us_stocks 25%
    assert target["mutual_funds"] == 70.0
    assert target["equity"] == 5.0
    assert target["us_stocks"] == 25.0
    assert "adopted_split" in source


def test_target_fallback_when_absent():
    # no adopted_allocation -> current allocation becomes its own (labelled) zero-drift target.
    target, source = ad.target_pct_from(None, {"equity": 60.0, "cash": 40.0})
    assert target["equity"] == 60.0
    assert target["cash"] == 40.0
    assert "FALLBACK" in source
    rows, needs = ad.compute_drift({"equity": 60.0, "cash": 40.0}, target)
    assert needs is False   # a self-target never drifts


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
