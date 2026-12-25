"""
Tests for engines/analysis/fire_projection.py — the FIRE Monte-Carlo goal calculator.

Verifies the PURE planning math (closed-form corpus, inverse required-SIP, yield blend, corpus-
for-income) and the Monte-Carlo's key honesty properties: seed-determinism, vol=0 collapsing to
the deterministic path, and monotonic P(reach). No network, no randomness leakage.
"""
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.analysis import fire_projection as fp


# ----------------------------------------------------------------- pure math
def test_corpus_for_income():
    assert fp.corpus_for_income(50000, 4.0) == 50000 * 12 / 0.04       # 1.5 cr
    assert fp.corpus_for_income(50000, 0) == float("inf")


def test_blended_yield():
    assert fp.blended_yield(3.5, 7.0, 0.0) == 3.5                       # pure equity
    assert fp.blended_yield(3.5, 7.0, 1.0) == 7.0                       # pure sleeve
    assert fp.blended_yield(3.5, 7.0, 0.25) == 4.375                    # 25% sleeve
    assert fp.blended_yield(3.5, 7.0, 2.0) == 7.0                       # weight clamped to 1


def test_deterministic_corpus_no_return_is_just_contributions():
    # r=0, growth=0, p0=0 -> corpus == total contributed
    assert fp.deterministic_corpus(0, 1000, 0.0, 0.0, 10) == 1000 * 12 * 10


def test_deterministic_corpus_monotonic():
    base = fp.deterministic_corpus(200000, 5000, 0.0, 12.0, 10)
    assert fp.deterministic_corpus(200000, 6000, 0.0, 12.0, 10) > base   # more SIP
    assert fp.deterministic_corpus(200000, 5000, 0.0, 12.0, 11) > base   # more years
    assert fp.deterministic_corpus(200000, 5000, 0.0, 14.0, 10) > base   # more return
    assert fp.deterministic_corpus(200000, 5000, 10.0, 12.0, 10) > base  # SIP growth


def test_required_sip_inverts_deterministic():
    target = 10_000_000.0
    sip = fp.required_monthly_sip(target, 200000, 0.0, 12.0, 10)
    got = fp.deterministic_corpus(200000, sip, 0.0, 12.0, 10)
    assert abs(got - target) / target < 0.01                            # within 1%


def test_required_sip_zero_when_already_overshooting():
    # a huge starting corpus already exceeds a tiny target -> 0 SIP needed
    assert fp.required_monthly_sip(100000.0, 10_000_000.0, 0.0, 12.0, 10) == 0.0


# ----------------------------------------------------------------- monte carlo
def test_monte_carlo_seed_deterministic():
    a = fp.monte_carlo_terminals(200000, 5000, 0.0, 12.0, 16.0, 10, n_sims=500, seed=1)
    b = fp.monte_carlo_terminals(200000, 5000, 0.0, 12.0, 16.0, 10, n_sims=500, seed=1)
    c = fp.monte_carlo_terminals(200000, 5000, 0.0, 12.0, 16.0, 10, n_sims=500, seed=2)
    assert a == b and a != c and len(a) == 500


def test_monte_carlo_zero_vol_collapses_to_deterministic():
    det = fp.deterministic_corpus(200000, 5000, 0.0, 12.0, 10)
    terms = fp.monte_carlo_terminals(200000, 5000, 0.0, 12.0, 0.0, 10, n_sims=50, seed=7)
    assert all(abs(t - det) < 1.0 for t in terms)                       # no vol -> all == mean path


def test_prob_reach_monotonic_in_sip():
    lo = fp.project(200000, 5000, 0.0, 20)["prob_reach_target_pct"]
    hi = fp.project(200000, 500000, 0.0, 20)["prob_reach_target_pct"]
    assert 0.0 <= lo <= hi <= 100.0
    assert hi > lo                                                      # a huge SIP must help


def test_project_uses_inflated_target():
    s = fp.project(200000, 5000, 0.0, 10, target_monthly=50000, infl_pct=6.5)
    # nominal target in 10y > today's 50000; needed corpus reflects the inflated figure
    assert s["target_nominal_then"] > 50000
    expected = fp.corpus_for_income(s["target_nominal_then"], 3.5)
    assert abs(s["needed_corpus"] - expected) / expected < 0.001         # matches (modulo rounding)


# ------------------------------------------------------ no fabricated corpus
def test_current_corpus_is_none_not_fabricated_when_networth_missing(tmp_path):
    """The old code returned a hardcoded 200000.0 when networth.json was missing/zero,
    and goal_timeline feeds this into the canonical years_to_goal_p50. Must be None now."""
    assert fp._current_corpus(path=str(tmp_path / "absent.json")) is None
    zero = tmp_path / "zero.json"
    zero.write_text('{"total": 0}', encoding="utf-8")
    assert fp._current_corpus(path=str(zero)) is None
    nan = tmp_path / "nan.json"
    nan.write_text('{"total": NaN}', encoding="utf-8")
    assert fp._current_corpus(path=str(nan)) is None


def test_current_corpus_reads_a_real_total(tmp_path):
    good = tmp_path / "nw.json"
    good.write_text('{"total": 345678.9}', encoding="utf-8")
    assert fp._current_corpus(path=str(good)) == 345678.9


def test_build_fails_closed_when_corpus_unavailable(monkeypatch):
    """Fail closed rather than publish a projection built on a guessed corpus."""
    monkeypatch.setattr(fp, "_current_corpus", lambda *a, **k: None)
    try:
        fp.build(write=False)
        assert False, "build must refuse to publish without a real corpus"
    except fp.CorpusUnavailableError:
        pass
