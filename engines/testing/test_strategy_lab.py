"""Unit tests for shared/strategy_lab.py — the honest strategy scorecard."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import strategy_lab as sl


# ---- classify (the honest verdict core) ----------------------------------------
def test_classify_net_negative_overrides_high_hitrate():
    # even a 90% hit rate is NET-NEGATIVE if it loses money after cost
    assert sl.classify(90.0, -0.6, 854) == "NET-NEGATIVE"


def test_classify_validated():
    """VALIDATED now requires an EXPLICIT beats_random=True - a control that actually
    checked this strategy against a random baseline and found it wins."""
    assert sl.classify(89.4, 0.69, 322, beats_random=True) == "VALIDATED"


def test_classify_unproven_no_oos():
    assert sl.classify(None, None, None) == "UNPROVEN"


def test_classify_unproven_small_sample():
    assert sl.classify(80.0, 1.0, 10) == "UNPROVEN"      # too few trades to trust


def test_classify_failed_coinflip():
    assert sl.classify(51.0, None, 96) == "FAILED"       # directional ~coin flip


def test_classify_weak_between():
    assert sl.classify(57.0, 0.2, 100) == "WEAK"         # some edge, below deploy bar


# =====================================================================================
# THE CONTROL VETO: hit_rate>=min_oos AND net>0 alone must not give VALIDATED; classify()
# also needs a matched random-entry control. dip-hold's raw 93.3%/89.0% passes that bar -
# but dip_steelman.json (n=1382, p=0.0) + dip_clusterrobust.json (random beat dip in
# 45/47 stocks, p=0.0) both show a random entry beats it. Absence of a control is not
# evidence of an edge, and app/templates/strategy.html shows the verdict count as a
# live "N validated edge(s)" page.
# =====================================================================================
def test_classify_defaults_to_not_tested_never_validated_by_default():
    """The core of the fix: with NO control supplied, otherwise-VALIDATED-looking
    numbers must NOT default to VALIDATED."""
    assert sl.classify(89.4, 0.69, 322) == "NOT_TESTED"
    assert sl.classify(93.3, 1.285, 508) == "NOT_TESTED"


def test_classify_a_control_that_says_beaten_by_random_is_falsified_not_validated():
    """The VETO: a control result exists and says random wins -> FALSIFIED, never
    downgraded to the vaguer WEAK/UNPROVEN either - this is a SPECIFIC, stronger claim
    than 'not enough evidence', and must read as one."""
    assert sl.classify(93.3, 1.285, 508, beats_random=False) == "FALSIFIED"


def test_classify_a_control_that_says_beats_random_is_validated():
    """Proves this is genuinely dynamic, not permanently hardcoded to never validate -
    if a strategy is ever legitimately checked against a random control and wins, it
    must say so."""
    assert sl.classify(93.3, 1.285, 508, beats_random=True) == "VALIDATED"


def test_classify_net_negative_and_failed_short_circuit_before_the_control_check():
    """A strategy that already loses money, or is already below the sample/coin-flip
    bar, does not need a control check to be disqualified - beats_random must not
    override those existing, stronger disqualifiers."""
    assert sl.classify(90.0, -0.6, 854, beats_random=True) == "NET-NEGATIVE"
    assert sl.classify(51.0, None, 96, beats_random=True) == "FAILED"
    assert sl.classify(80.0, 1.0, 10, beats_random=True) == "UNPROVEN"


def test_classify_weak_is_unaffected_by_beats_random():
    """WEAK means 'does not even reach the deploy bar' - there is nothing here for a
    control to veto, so beats_random must not change the outcome."""
    assert sl.classify(57.0, 0.2, 100, beats_random=False) == "WEAK"
    assert sl.classify(57.0, 0.2, 100, beats_random=True) == "WEAK"


# ---- _control_result (reads the two real falsification artifacts) --------------
def test_control_result_reads_dip_steelman_first(monkeypatch):
    monkeypatch.setattr(sl, "_load", lambda rel: (
        {"rows": [{"target": 3.0, "dip_beats_random": False}]}
        if "dip_steelman" in rel else {}))
    beats, src = sl._control_result(3.0)
    assert beats is False and "dip_steelman" in src


def test_control_result_falls_back_to_clusterrobust_sign_test(monkeypatch):
    monkeypatch.setattr(sl, "_load", lambda rel: (
        {"targets": {"3.0": {"sign_test": {"dip_better": 2, "random_better": 45}}}}
        if "dip_clusterrobust" in rel else {}))
    beats, src = sl._control_result(3.0)
    assert beats is False and "dip_clusterrobust" in src


def test_control_result_none_when_no_control_artifact_covers_this_target(monkeypatch):
    monkeypatch.setattr(sl, "_load", lambda rel: {})
    beats, src = sl._control_result(3.0)
    assert beats is None and src is None


# ---- build_scorecard (reads real artifacts; degrades gracefully) ---------------
def test_build_scorecard_shape():
    sc = sl.build_scorecard()
    assert isinstance(sc["strategies"], list) and len(sc["strategies"]) == 5
    keys = {c["key"] for c in sc["strategies"]}
    assert {"dip_hold_3pct", "deep_value", "directional_tf", "quick_pop"} <= keys
    for c in sc["strategies"]:
        assert c["verdict"] in ("VALIDATED", "NOT_TESTED", "UNPROVEN", "WEAK",
                                "FAILED", "FALSIFIED", "NET-NEGATIVE")
        assert c["name"] and c["rules"] and c["deploy_note"]


def test_quickpop_is_net_negative_and_directional_not_validated():
    cards = {c["key"]: c for c in sl.build_scorecard()["strategies"]}
    # quick-pop must never read as deployable
    assert cards["quick_pop"]["verdict"] in ("NET-NEGATIVE", "UNPROVEN")
    # directional must never be VALIDATED (the whole honest point)
    assert cards["directional_tf"]["verdict"] != "VALIDATED"
    # deep-value is explicitly unproven (below-200MA, different setup)
    assert cards["deep_value"]["verdict"] == "UNPROVEN"


def test_validated_sorts_first():
    sc = sl.build_scorecard()
    # if any strategy is validated it should sort to the front
    if sc["n_validated"]:
        assert sc["strategies"][0]["verdict"] == "VALIDATED"


def test_the_real_repo_data_today_falsifies_dip_hold_not_validates_it():
    """Smoke test against REAL files on disk (Rule #1), not mocked. As of 28-Aug-2026 dip_steelman.json +
    dip_clusterrobust.json both say random beats dip-hold at every target this repo
    tracks (3/5/8%); the +3% and +5% cards must both read FALSIFIED, never VALIDATED,
    and n_validated (and hence the /strategy page's headline) must be 0."""
    sc = sl.build_scorecard()
    cards = {c["key"]: c for c in sc["strategies"]}
    assert cards["dip_hold_3pct"]["verdict"] == "FALSIFIED", (
        f"real dip_steelman/clusterrobust data says random beats dip-hold, but the "
        f"+3% card reads {cards['dip_hold_3pct']['verdict']!r}")
    assert cards["dip_hold_5pct"]["verdict"] == "FALSIFIED"
    assert sc["n_validated"] == 0
    assert "the ONE validated edge" not in cards["dip_hold_3pct"]["name"]
    assert "Best edge we have" not in cards["dip_hold_3pct"]["deploy_note"]


def test_directional_deploy_note_reads_live_walkforward_numbers_not_hardcoded(monkeypatch):
    """Line 153 used to hardcode '~48-63% OOS', which does not match
    walkforward_results.json's real 50.7/46.5/39.4/31.0 - the same hardcoded-vs-live
    drift already fixed in scripts/autonomous_brief.py's DIP-HOLD candidates header."""
    monkeypatch.setattr(sl, "_load", lambda rel: (
        {"metrics": {"15": {"hit_rate": 50.7, "total": 71},
                     "30": {"hit_rate": 46.5, "total": 71},
                     "60": {"hit_rate": 39.4, "total": 71},
                     "90": {"hit_rate": 31.0, "total": 71}}}
        if "walkforward_results" in rel else {}))
    card = sl._directional_card()
    assert "48-63" not in card["deploy_note"]
    assert "31" in card["deploy_note"] or "31.0" in card["deploy_note"]
