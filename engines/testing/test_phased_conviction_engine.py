"""
PHASED CONVICTION ENGINE — tests for the rank-only design.

WHY THIS EXISTS: a real-money verdict or sizing band must not be anchored to "dip-hold has a
validated ~89-90% win rate". That claim is FALSIFIED (a matched random entry beats it:
dip_steelman.json, dip_clusterrobust.json), and the per-stock backtest
(engines/validation/edge_finder.backtest_dip_hold — dip-entry only, NO random-entry control)
shares the same unvalidated shape.

THE DESIGN: we can RANK,
we cannot SIZE. The engine keeps its 12-phase trail (6 of 12 phases are genuine, independent
evidence — fundamentals/institutional/news/framework/technical/macro) but does NOT emit a real-money verdict or a sizing band. No replacement anchor is
invented anywhere (tested below).

WHAT IT EMITS:
  - research_score_pct = the SAME evidence_norm composite (technical/fundamental_div/macro/
    framework/institutional/news, unchanged weights) used ORDINALLY
    (rank candidates by it) with NO probability/edge claim attached and no blending with a
    base rate.
  - The system's own REAL paper-trading track record (hold_outcome_learner's per-stock
    "dip_hold" bucket) is surfaced via wilson_lb_95, not the raw realized_win_rate.
    wilson_lb_95 never blends toward the falsified 89.4% prior (unlike shrunk_win_rate, which
    does, so it is deliberately not used here).
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.prediction import phased_conviction_engine as E


def _bundle(cmp_, high20, ma200, info=None, vol20=1_000_000):
    return {"symbol": "TEST", "cap": "LARGE", "cmp": cmp_, "high20": high20,
            "ma200": ma200, "ma50": ma200, "ma20": ma200, "vol20": vol20,
            "close": np.array([cmp_] * 300, dtype=float), "info": info or {}}


# --------------------------------------------------------------- the removed mechanism is gone
def test_the_falsified_anchor_mechanism_no_longer_exists():
    """Not weakened, not bypassed — the functions/constants that anchored conviction to the
    falsified dip-hold rate must not exist at all, so nothing can quietly call them again."""
    for name in ("HONEST_CEILING", "EVIDENCE_PULL", "ANCHOR_PSEUDO_TRADES",
                 "SETUP_BASE_RATE", "UNPROVEN_ANCHOR", "QUALITY_WHITELIST",
                 "_calibrate", "_edge_anchor_pct", "_setup_base_rate"):
        assert not hasattr(E, name), f"{name} still exists — the anchor mechanism was not removed"


def test_no_real_money_verdict_or_sizing_survives():
    """BUY_NOW / WAIT_FOR_DIP / conviction-banded shares+capital must not be producible by
    anything in this module. Checks for the QUOTED string-literal form (how a real return
    value would appear, e.g. "decision": "BUY_NOW") rather than the bare word, since the
    module's own honest docstring legitimately explains what was removed and names it in
    prose -- that history must stay readable, not be scrubbed to pass this test."""
    src = open(E.__file__, encoding="utf-8").read()
    for banned in ('"BUY_NOW"', '"WAIT_FOR_DIP"', '"FULL"', '"PARTIAL_50"', '"STARTER_25"'):
        assert banned not in src, f"{banned!r} still appears as a literal in phased_conviction_engine.py"
    assert "deploy_shares" not in src


def test_no_new_anchor_was_invented():
    """By design there is no replacement anchor. research_score must be a pure pass-through
    of the evidence composite, not a new formula with new constants."""
    src = open(E.__file__, encoding="utf-8").read()
    # no cap/ceiling/prior-style constant for the score
    for banned in ("RESEARCH_CEILING", "RESEARCH_PRIOR", "SCORE_CAP"):
        assert banned not in src


# --------------------------------------------------------------- research score
def test_research_score_is_the_existing_evidence_composite_unweighted_by_anything_new():
    """research_score_pct must equal round(evidence_norm * 100, 1) exactly -- the SAME
    6-factor weighted composite (technical/fundamental_div/macro/framework/institutional/
    news) that already existed, with no new weighting, cap or floor applied."""
    scores = {"technical": 80.0, "fundamental_div": 60.0, "macro": 55.0,
             "framework": 70.0, "institutional": 50.0, "news": 65.0}
    evidence = sum(scores[k] * w for k, w in E.WEIGHTS.items())
    expected = round(evidence, 1)
    assert E._research_score(scores) == expected


def test_research_score_bounded_0_100_by_construction_not_by_a_new_clamp():
    """Every phase score is already 0-100 and weights sum to 1.0, so the composite is
    naturally bounded -- no artificial ceiling is needed or present."""
    assert abs(sum(E.WEIGHTS.values()) - 1.0) < 1e-9
    lo = E._research_score({k: 0.0 for k in E.WEIGHTS})
    hi = E._research_score({k: 100.0 for k in E.WEIGHTS})
    assert lo == 0.0 and hi == 100.0


# --------------------------------------------------------------- learned track record (Wilson)
def test_learned_display_uses_wilson_lb_never_the_raw_or_shrunk_rate():
    """hold_outcome_learner's per-stock bucket carries THREE numbers: realized_win_rate (raw,
    unshrunk), shrunk_win_rate (Bayesian-shrunk TOWARD THE FALSIFIED 89.4% PRIOR -- do not
    use), and wilson_lb_95 (genuinely independent of that prior, small-sample honest). Only
    wilson_lb_95 may be surfaced."""
    learned = {"realized_win_rate": 100.0, "shrunk_win_rate": 91.2,
              "wilson_lb_95": 67.6, "trades": 8, "avg_days_to_win": 12}
    disp = E._learned_display(learned)
    assert disp["win_rate_pct"] == 67.6
    assert disp["trades"] == 8
    assert "shrunk_win_rate" not in str(disp.values())
    assert disp["win_rate_pct"] != learned["realized_win_rate"]
    assert disp["win_rate_pct"] != learned["shrunk_win_rate"]


def test_learned_display_none_when_wilson_lb_missing():
    """The OLD flat/legacy format has realized_win_rate but no wilson_lb_95 --
    must return None (an honest 'we don't have this'), never fabricate a Wilson bound from a
    raw rate we were not given."""
    old_flat = {"realized_win_rate": 100.0, "trades": 8, "avg_days_to_win": 12}
    assert E._learned_display(old_flat) is None


def test_learned_display_none_for_no_data():
    assert E._learned_display(None) is None
    assert E._learned_display({}) is None


def test_a_seven_trade_perfect_record_reads_meaningfully_below_90():
    """The case that started this: 7 wins out of 7 must not read as 90%
    confidence once shrunk."""
    learned = {"realized_win_rate": 100.0, "wilson_lb_95": E._wilson_lb_pct(7, 7), "trades": 7}
    disp = E._learned_display(learned)
    assert disp["win_rate_pct"] < 90.0
    assert disp["win_rate_pct"] == E._wilson_lb_pct(7, 7)


# --------------------------------------------------------------- research note (was _action_plan)
def test_research_note_never_returns_shares_or_capital():
    b = _bundle(500.0, 520.0, 480.0)
    note = E._research_note(b, "DIP_READY", {"avg_days": 12})
    assert "shares" not in note and "capital" not in note
    assert "decision" not in note or note.get("decision") not in ("BUY_NOW", "WAIT_FOR_DIP")


def test_research_note_flags_penny_price_informationally_not_as_a_block():
    b = _bundle(30.0, 32.0, 28.0)   # below PENNY_FLOOR
    note = E._research_note(b, "DIP_READY", {"avg_days": 12})
    assert any("penny" in f.lower() or "manipulation" in f.lower() for f in note.get("flags", []))


def test_research_note_carries_setup_and_targets_as_plain_price_facts():
    """Target/stop levels are pure arithmetic off the live price (cmp*1.03 etc.) -- price
    facts, not a claim that this WILL happen. Keeping them is fine; they are not the removed
    claim."""
    b = _bundle(500.0, 520.0, 480.0)
    note = E._research_note(b, "DIP_READY", {"avg_days": 12})
    assert note["target_3pct"] == pytest.approx(515.0, abs=0.5)
    assert note["setup"] == "DIP_READY"


# --------------------------------------------------------------- _assert_honest still guards
def test_assert_honest_still_blocks_forbidden_tokens():
    bad = {"candidates": [], "x": "this is a guaranteed 100% sure shot"}
    with pytest.raises(AssertionError):
        E._assert_honest(bad)
    E._assert_honest({"candidates": [{"research_score_pct": 88.0}]})


def test_assert_honest_no_longer_references_honest_ceiling():
    """The old assertion checked conviction_pct <= HONEST_CEILING*100 -- HONEST_CEILING is
    gone, so _assert_honest must not reference it (would AttributeError on every run)."""
    import inspect
    src = inspect.getsource(E._assert_honest)
    assert "HONEST_CEILING" not in src


# --------------------------------------------------------------- full _analyse smoke (offline)
def test_analyse_produces_no_verdict_field_shaped_like_the_old_one(monkeypatch):
    """End-to-end (still offline -- every sub-scorer stubbed) smoke test: the per-stock
    result must carry research_score_pct, never conviction_pct/verdict='BUY'."""
    b = _bundle(500.0, 520.0, 480.0, info={"trailingPE": 15, "returnOnEquity": 0.18,
                                           "debtToEquity": 40, "dividendYield": 0.03,
                                           "payoutRatio": 0.5})
    monkeypatch.setattr(E, "_score_technical", lambda b: (70.0, {}))
    monkeypatch.setattr(E, "_score_edge", lambda b: {"win_rate": 80.0, "trades": 5, "wins": 4,
                                                      "score": 60.0, "avg_days": 12})
    monkeypatch.setattr(E, "_score_institutional", lambda b: 55.0)
    monkeypatch.setattr(E, "_score_news", lambda b: (60.0, False))
    monkeypatch.setattr(E, "_score_framework", lambda b: 65.0)
    ctx = {"regime": "SIDEWAYS", "learned": {}}
    r = E._analyse(b, ctx)
    assert "research_score_pct" in r
    assert "conviction_pct" not in r
    assert "verdict" not in r or r.get("verdict") != "BUY"
    assert "validated" not in r


def test_run_output_has_no_signals_alias_and_no_actionable_count():
    """signals[] used to alias BUY-only picks for DB persistence; with no BUY concept, it
    must not silently persist stale-shaped rows. universe_counts.actionable (a real-money
    concept) must be gone too -- replaced by a plain 'ranked' count. Checks the actual dict
    KEYS the function builds (out[...] / counts[...] assignment), not run()'s own comment
    prose explaining the removal, which legitimately still says the word."""
    import inspect
    src = inspect.getsource(E.run)
    assert '"signals":' not in src
    assert '"actionable":' not in src
    assert '"ranked":' in src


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
