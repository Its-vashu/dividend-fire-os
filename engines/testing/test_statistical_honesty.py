"""
TEST STATISTICAL HONESTY - small-sample shrinkage + survivorship-free reporting
Built: 12 Jun 2026

ISSUE 1 (phased_conviction): edge_winrate phase scored a raw 100.0 from tiny
samples (TITAN 8/8 trades -> score 100), outranking a far stronger 80/88 = 90.9%
sample. Fix: score = Wilson 95% lower bound (_wilson_lb_pct). Note: Bayesian
shrinkage toward the 89.4% dip-hold prior was rejected — with a prior that high,
8/8 (94.1) would STILL beat 80/88 (90.8).

ISSUE 2 (hold_tracker): headline win_rate_resolved_pct = 100.0 on n=4 resolved
while 31 stayed OPEN. Winners resolve early by construction -> survivorship bias.
Fix: honest_view counts OPEN holds matured >= MATURITY_SESSIONS in the denominator.

ISSUE 3 (phased_conviction) — ~~the conviction ANCHOR branch (edge trades
>= 10) still trusted the RAW per-stock win rate — a 12/12 stock anchored AT the 90% cap on
12 trades of evidence. Fix: anchor = Wilson 95% LB pulled toward the validated setup base
rate (_edge_anchor_pct), cap unchanged.~~ SUPERSEDED 28-Aug-2026: the whole ANCHOR mechanism
(_edge_anchor_pct, _setup_base_rate, HONEST_CEILING, and the "conviction anchored to a
dip-hold base rate" concept it fixed) was REMOVED, not further patched — the base rate it
pulled toward was itself FALSIFIED 26-Jun-2026 (dip_steelman.json p=0.0,
dip_clusterrobust.json p=0.0), so blending toward it, however carefully small-sample-shrunk,
was still blending toward a discredited number. The 6 tests below that exercised
_edge_anchor_pct/_setup_base_rate/HONEST_CEILING are removed WITH this note (not silently —
the fix they proved is superseded, not wrong for its time). Their Wilson-LB-shrinkage
PRINCIPLE lives on in engines/prediction/phased_conviction_engine._learned_display(), which
now reads hold_outcome_learner's wilson_lb_95 field instead of a raw/blended rate — see
engines/testing/test_phased_conviction_engine.py::test_a_seven_trade_perfect_record_reads_meaningfully_below_90,
the direct successor to test_anchor_12_of_12_below_90_cap below.

Run: python engines/testing/test_statistical_honesty.py (from repo root)
Also pytest-compatible.
"""

import os
import sys

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engines.prediction.phased_conviction_engine import _wilson_lb_pct
from engines.validation.hold_tracker import _honest_view, MATURITY_SESSIONS


# ----------------------------------------------------------- Wilson shrinkage
def test_8_of_8_scores_meaningfully_below_100():
    """The TITAN case: 8/8 raw=100 must shrink hard (Wilson LB = 67.6)."""
    s = _wilson_lb_pct(8, 8)
    assert s < 75.0, s
    assert s > 50.0, s  # but not absurdly punished — still a positive signal


def test_8_of_8_no_longer_beats_80_of_88():
    """Core requirement: tiny perfect sample < big honest sample."""
    tiny = _wilson_lb_pct(8, 8)        # raw 100.0%
    big = _wilson_lb_pct(80, 88)       # raw  90.9%
    assert tiny < big, (tiny, big)


def test_more_evidence_at_same_rate_scores_higher():
    """Same observed rate, more trades => tighter bound => higher score."""
    assert _wilson_lb_pct(9, 10) < _wilson_lb_pct(45, 50) < _wilson_lb_pct(90, 100)


def test_zero_trades_scores_zero():
    assert _wilson_lb_pct(0, 0) == 0.0


def test_score_stays_within_0_100():
    for wins, trades in [(0, 5), (5, 5), (1, 100), (100, 100), (50, 100), (3, 8)]:
        s = _wilson_lb_pct(wins, trades)
        assert 0.0 <= s <= 100.0, (wins, trades, s)


def test_lower_bound_never_exceeds_raw_rate():
    for wins, trades in [(8, 8), (80, 88), (6, 6), (18, 18), (10, 12)]:
        assert _wilson_lb_pct(wins, trades) <= wins / trades * 100, (wins, trades)


# ----------------------------------------------------------- conviction anchor — REMOVED
# The 5 tests that lived here (test_anchor_12_of_12_below_90_cap,
# test_anchor_large_genuine_sample_near_wilson_lb, test_anchor_preserves_tiny_vs_big_ordering,
# test_anchor_huge_perfect_sample_still_capped_by_branch_math,
# test_anchor_zero_trades_falls_to_base_pull_only) exercised _edge_anchor_pct/
# _setup_base_rate/HONEST_CEILING — all deleted 28-Aug-2026 along with the mechanism they
# tested. See the ISSUE 3 note in this file's module docstring for why (not further patched
# — removed, because the base rate they blended toward was itself falsified) and
# engines/testing/test_phased_conviction_engine.py for what replaced them.


# ------------------------------------------------------- survivorship honesty
def _mk(status, days):
    return {"symbol": "X", "status": status, "days_held": days}


def test_honest_view_counts_matured_open_as_denominator():
    """4 resolved wins + 10 matured-open (no target hit) => 4/14, NOT 100%."""
    rows = ([_mk("WIN3", 2)] * 4
            + [_mk("OPEN", MATURITY_SESSIONS + 6)] * 10   # matured, still no +3%
            + [_mk("OPEN", 2)] * 21)                      # too young to judge
    hv = _honest_view(rows)
    assert hv["resolved_wins"] == 4, hv
    assert hv["open_matured_count"] == 10, hv
    assert hv["denominator"] == 14, hv
    assert hv["honest_win_rate_pct"] == 28.6, hv


def test_honest_view_young_open_excluded():
    """Day-2 OPEN picks are NORMAL (85% of wins land by 14 sessions) — they must
    not drag the rate down; resolved-only rate stands until positions mature."""
    rows = [_mk("WIN3", 1)] * 3 + [_mk("OPEN", 2)] * 31
    hv = _honest_view(rows)
    assert hv["open_matured_count"] == 0, hv
    assert hv["denominator"] == 3, hv
    assert hv["honest_win_rate_pct"] == 100.0, hv


def test_honest_view_timeouts_are_losses():
    rows = [_mk("WIN3", 5)] * 3 + [_mk("TIMEOUT", 180)] * 1
    hv = _honest_view(rows)
    assert hv["resolved_total"] == 4, hv
    assert hv["honest_win_rate_pct"] == 75.0, hv


def test_honest_view_empty_ledger_safe():
    hv = _honest_view([])
    assert hv["honest_win_rate_pct"] is None, hv
    assert hv["denominator"] == 0, hv


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith('test_') and callable(fn)]
    failed = 0
    print("=" * 60)
    print("STATISTICAL HONESTY TESTS (shrinkage + survivorship)")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
    print("-" * 60)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
