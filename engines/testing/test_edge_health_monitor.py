"""Pure-logic unit tests for engines/validation/edge_health_monitor.py.

Two PURE helpers (no network, no file IO) are tested against hand-built inputs:
  * _classify(recent)      (~line 164) — HEALTHY / WATCH / DEGRADED from recent-half stats.
  * _live_metrics(rows)    (~line 130) — live paper ledger tally + Rule #57 gate.

Thresholds under test: HEALTHY (win>=85% AND net>=+0.50%), WATCH (win>=75% AND
net>=+0.30%, not HEALTHY), else DEGRADED. Rule #57 gate: >=60% win on >=30 resolved.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.validation import edge_health_monitor as ehm


def _status(recent):
    return ehm._classify(recent)[0]


# ------------------------------------------------------------------- _classify
def test_classify_healthy():
    assert _status({"win_rate_pct": 90.0, "net_pct_per_trade": 0.7}) == "HEALTHY"


def test_classify_watch_band():
    # win + net both in the WATCH band, neither clears HEALTHY.
    assert _status({"win_rate_pct": 80.0, "net_pct_per_trade": 0.4}) == "WATCH"


def test_classify_degraded_low_winrate():
    assert _status({"win_rate_pct": 70.0, "net_pct_per_trade": 0.4}) == "DEGRADED"


def test_classify_needs_both_dimensions():
    # high win-rate but net below the WATCH floor -> DEGRADED (both must clear).
    assert _status({"win_rate_pct": 90.0, "net_pct_per_trade": 0.2}) == "DEGRADED"


def test_classify_boundaries_are_inclusive():
    assert _status({"win_rate_pct": 85.0, "net_pct_per_trade": 0.50}) == "HEALTHY"
    assert _status({"win_rate_pct": 75.0, "net_pct_per_trade": 0.30}) == "WATCH"


def test_classify_missing_or_incomplete_is_degraded():
    assert _status(None) == "DEGRADED"
    assert _status({"win_rate_pct": None, "net_pct_per_trade": 0.5}) == "DEGRADED"
    assert _status({"win_rate_pct": 90.0, "net_pct_per_trade": None}) == "DEGRADED"


# ----------------------------------------------------------------- _live_metrics
def test_live_metrics_empty_is_inconclusive():
    m = ehm._live_metrics([])
    assert m["resolved"] == 0
    assert m["win_rate_resolved_pct"] is None          # nothing resolved -> inconclusive
    assert m["honest_win_rate_pct"] is None
    assert m["rule57_gate"]["met"] is False


def test_live_metrics_counts_and_survivorship_denominator():
    rows = [
        {"status": "WIN3", "days_held": 5},
        {"status": "WIN5", "days_held": 10},
        {"status": "TIMEOUT", "days_held": 20},
        {"status": "OPEN", "days_held": 16},   # matured (>=14 sessions) -> honest denom
        {"status": "OPEN", "days_held": 3},    # too fresh -> excluded from honest denom
    ]
    m = ehm._live_metrics(rows)
    assert m["wins"] == 2
    assert m["timeouts"] == 1
    assert m["open"] == 2
    assert m["open_matured_ge_14_sessions"] == 1
    assert m["resolved"] == 3
    assert m["win_rate_resolved_pct"] == 66.7          # 2 / 3
    assert m["honest_denominator"] == 4                # 3 resolved + 1 matured-open
    assert m["honest_win_rate_pct"] == 50.0            # 2 / 4
    assert m["rule57_gate"]["met"] is False            # only 3 resolved (< 30)


def test_live_metrics_rule57_gate_met_when_threshold_cleared():
    rows = [{"status": "WIN3", "days_held": 5}] * 20 + [{"status": "TIMEOUT"}] * 10
    m = ehm._live_metrics(rows)                        # 30 resolved, 66.7% win
    assert m["resolved"] == 30
    assert m["win_rate_resolved_pct"] == 66.7
    assert m["rule57_gate"]["met"] is True


def test_live_metrics_rule57_gate_blocked_by_low_winrate():
    rows = [{"status": "WIN3"}] * 20 + [{"status": "TIMEOUT"}] * 20
    m = ehm._live_metrics(rows)                        # 40 resolved but only 50% win
    assert m["resolved"] == 40
    assert m["win_rate_resolved_pct"] == 50.0
    assert m["rule57_gate"]["met"] is False            # win-rate < 60% blocks the gate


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
