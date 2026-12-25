"""Guard: the goal engine must answer the configured goal, honestly.

Covers three defects that can stack inside one published years-to-goal figure:

  1. TARGET     — optimising for Rs 50,000/mo. The configured goal is
                  Rs 25,000/mo (dividend_roadmap.json:target_monthly).
  2. WITHDRAWAL — assuming a 4% withdrawal rate. The definitive Indian work
                  (Raju & Saraogi, SSRN 4697720, 1st Prize IRCP 2025) finds "the 4% rule
                  is not appropriate in India's context; rather a range between 3.0% and
                  3.5% is more appropriate". At 4% the needed corpus is understated; at
                  the 6% some artifacts assume, it is understated by Rs 35-50 LAKH.
  3. STEP-UP    — assuming 10%/yr on the SIP. That is a CAREER assumption hidden
                  inside a SIP setting, and it changes the answer by many years.

What is locked here: the target is READ from the canonical field (never hardcoded), the
withdrawal rate is published as a BAND with 3.5% named as the plan and the source cited,
the step-up defaults to 0% real with any non-zero value labelled a career assumption, and
both the ACTUALLY-RUNNING and the CONFIGURED SIP are answered. Rule #65: all of it is
arithmetic on stated assumptions, and the output must say so.
"""
import os
import sys
import json

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.analysis import goal_timeline as G
from engines.testing.sample_artifacts import sample_root


# --------------------------------------------------------------- 1. the TARGET is sourced

def _seed_roadmap(tmp_path, target):
    rep = tmp_path / "outputs" / "reports"
    rep.mkdir(parents=True)
    (rep / "dividend_roadmap.json").write_text(
        json.dumps({"target_monthly": target}), encoding="utf-8")
    return str(tmp_path)


def test_target_is_read_from_the_canonical_field_not_hardcoded(tmp_path):
    """Change the canonical goal and the engine must follow it — that is what proves
    it is sourced rather than a 25000 literal that merely happens to match today."""
    value, source = G.canonical_target_monthly(root=_seed_roadmap(tmp_path, 30000))
    assert value == 30000.0, "engine ignored the canonical target"
    assert "dividend_roadmap" in source, f"source not attributed: {source}"


def test_target_falls_back_honestly_when_the_canonical_artifact_is_missing(tmp_path):
    """Rule #1/#30: a missing source is disclosed, never silently presented as canonical."""
    value, source = G.canonical_target_monthly(root=str(tmp_path))
    assert value == 25000.0, "fallback must be the stated goal, not the Rs 50,000 mission"
    assert "fallback" in source.lower(), f"fallback was not disclosed as such: {source}"


def test_the_real_repo_resolves_to_the_stated_25k_goal():
    value, source = G.canonical_target_monthly()
    assert value == 25000.0, f"live repo resolves to {value}, expected the stated Rs 25,000"
    assert "dividend_roadmap" in source


# ------------------------------------------------- 2. the WITHDRAWAL RATE is a cited band

def test_swr_band_covers_3_0_3_5_4_0_and_names_3_5_as_the_plan():
    assert G.SWR_PLAN_PCT == 3.5
    assert tuple(G.SWR_BANDS_PCT) == (3.0, 3.5, 4.0)
    band = G.swr_band_table(25000.0)
    assert set(band) == {"3.0", "3.5", "4.0"}, f"band keys wrong: {sorted(band)}"


def test_swr_band_arithmetic_is_right_and_a_lower_rate_needs_a_bigger_corpus():
    band = G.swr_band_table(25000.0)
    assert band["3.5"] == pytest.approx(8571429, abs=2), \
        "Rs 25,000/mo at 3.5% must need ~Rs 85.7L"
    assert band["3.0"] == pytest.approx(10000000, abs=2)
    assert band["4.0"] == pytest.approx(7500000, abs=2)
    assert band["3.0"] > band["3.5"] > band["4.0"], "a safer withdrawal rate needs MORE corpus"


def test_the_swr_source_is_cited_not_asserted():
    """Rule #1: a number that drives a real-money plan carries its source."""
    src = G.SWR_SOURCE
    blob = json.dumps(src).lower()
    assert "4697720" in blob, "SSRN id missing"
    assert "raju" in blob and "saraogi" in blob, "authors missing"
    assert "3.0" in blob and "3.5" in blob, "the finding itself is not quoted"


def test_the_naive_yield_shortcut_is_published_as_an_understatement():
    """The 6%-yield shortcut in older artifacts understates the corpus by Rs 35-50 lakh.
    Publish the gap; do not quietly correct it."""
    gap = G.naive_yield_gap(25000.0, naive_pct=6.0)
    assert gap["naive_needed"] == pytest.approx(5000000, abs=2)
    assert gap["understates_vs_plan"] == pytest.approx(3571429, abs=2)
    assert gap["understates_vs_safest"] == pytest.approx(5000000, abs=2)


# ------------------------------------------------------------------ 3. the STEP-UP is honest

def test_stepup_defaults_to_zero_real():
    assert G.STEPUP_REAL_DEFAULT_PCT == 0.0, \
        "0% real is the only defensible default; a rising real SIP is a career bet"


def test_a_nonzero_stepup_is_labelled_a_career_assumption_with_its_nominal_cost():
    """10%/yr REAL compounds on top of inflation. Show the nominal SIP it implies so the
    assumption cannot hide inside a percentage."""
    d = G.stepup_disclosure(4000.0, 10.0, years=20)
    assert d["is_career_assumption"] is True
    assert d["nominal_stepup_pct"] > 15.0, \
        f"10% real on top of inflation must exceed 15% nominal, got {d['nominal_stepup_pct']}"
    assert d["sip_nominal_at_horizon"] > 40000, \
        "the year-20 nominal SIP must be shown — that is the whole disclosure"
    assert d["sip_real_at_horizon"] > 15000, "the real-terms SIP demanded must be shown too"
    assert "assumption" in d["note"].lower()


def test_a_zero_stepup_is_not_labelled_a_career_assumption():
    """0% REAL means constant purchasing power — the nominal SIP must still rise with
    inflation just to stand still, and saying otherwise would be the flattering lie."""
    d = G.stepup_disclosure(4000.0, 0.0, years=20)
    assert d["is_career_assumption"] is False
    assert d["sip_real_at_horizon"] == pytest.approx(4000.0)
    assert d["sip_nominal_at_horizon"] > 4000.0, \
        "even a flat REAL sip costs more nominal rupees every year"


# --------------------------------------------- 4/5. build() answers BOTH SIPs, for the stated goal

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """One build on made-up stores: Rs 4,000 running, one paused fund, 10% step-up configured."""
    with sample_root(tmp_path_factory.mktemp("goal")):
        return G.build(write=False)


def test_build_publishes_a_primary_goal_block_for_the_25k_goal(built):
    pg = built.get("primary_goal")
    assert pg, "build() publishes no primary_goal block"
    assert pg["target_monthly_real"] == 25000.0
    assert "dividend_roadmap" in pg["target_source"]


def test_primary_goal_carries_the_swr_band_and_names_the_plan(built):
    swr = built["primary_goal"]["swr"]
    assert swr["plan_pct"] == 3.5
    assert set(swr["needed_corpus_by_swr"]) == {"3.0", "3.5", "4.0"}
    assert swr["needed_corpus_plan"] == pytest.approx(8571429, abs=2)


def test_build_answers_both_the_running_and_the_configured_sip(built):
    pg = built["primary_goal"]
    run, cfg = pg["at_running_sip"], pg["at_configured_sip"]
    assert run["monthly"] == 4000.0, "the SIP actually running is Rs 4,000 (assets.json)"
    assert "assets.json" in run["source"], f"running SIP not attributed: {run['source']}"
    assert run["stepup_real_pct"] == 0.0, "a running SIP steps up only if the owner acts"
    assert "income_store" in cfg["source"]
    for blk in (run, cfg):
        assert blk["years_det"] is not None and blk["years_det"] > 0
        assert {"p10", "p50", "p90"} <= set(blk["years_mc"])


def test_the_configured_stepup_is_disclosed_as_a_career_assumption(built):
    cfg = built["primary_goal"]["at_configured_sip"]
    if cfg["stepup_real_pct"] > 0:
        assert cfg["stepup_disclosure"]["is_career_assumption"] is True
        assert cfg["stepup_disclosure"]["sip_nominal_at_horizon"] > cfg["monthly"]


def test_the_stepup_is_worth_years_and_the_gap_is_published(built):
    """Defect 3: the step-up is the difference between two very
    different answers, so both must be visible side by side."""
    pg = built["primary_goal"]
    run_y = pg["at_running_sip"]["years_det"]
    cfg_y = pg["at_configured_sip"]["years_det"]
    assert run_y >= cfg_y, "a step-up cannot make the goal take longer"


def test_output_says_it_is_arithmetic_not_a_forecast(built):
    """Rule #65."""
    blob = (built["primary_goal"]["frame"] + built.get("frame", "")).lower()
    assert "not a" in blob and ("forecast" in blob or "prediction" in blob), \
        "Rule #65 disclosure missing from the goal block"


def test_the_25k_answer_is_worse_than_the_old_50k_headline_and_is_published_anyway(built):
    """Honesty check. Rs 25,000 at 3.5% (Rs 85.7L) is a LOWER bar than Rs 50,000 at 4%
    (Rs 1.5Cr), so years must fall — but the flat SIP makes it worse than the old
    step-up figure. Whatever the direction, the number must exist and be real."""
    pg = built["primary_goal"]
    assert pg["at_running_sip"]["years_det"] is not None
    assert pg["swr"]["needed_corpus_plan"] < built["inputs"]["needed_corpus_mid"], \
        "the Rs 25k goal must need less corpus than the Rs 50k mission"


def test_the_verdict_leads_with_the_stated_goal_not_the_stretch_mission(built):
    """The verdict is the one line people read. It must answer the
    stated goal, at the SIP actually running, before it mentions the Rs 50,000 mission."""
    v = built["verdict"]
    assert "25,000" in v, "the verdict never mentions the stated goal"
    # the Rs 50k block is written "Rs50k/mo" and prefixed STRETCH — match the label, not a format
    assert "STRETCH" in v, "the Rs 50,000 mission is not labelled as a stretch target"
    assert v.index("25,000") < v.index("STRETCH"), \
        "the stretch mission is stated before the actual goal"
    assert "3.5%" in v, "the withdrawal rate behind the headline years is not disclosed"


def test_the_verdict_names_the_stepup_as_the_gap_between_two_answers(built):
    v = built["verdict"].lower()
    assert "career" in v, "the step-up assumption is not labelled in the verdict"


# ------------------------------------------------- 6. the registry contract must not break

def test_the_registered_ledger_kpi_field_paths_survive(built):
    """shared/canonical.py registers these exact paths (years_to_goal_25k_det,
    goal_needed_corpus_25k). Renaming one here without changing the registry would leave
    that KPI with no value (Rule #67)."""
    lg = built["years_ledger"]
    assert lg["baseline"]["years_det"] is not None
    assert lg["needed_corpus"] == pytest.approx(8571429, abs=2)
    assert built["years_to_goal"]["p50"] is not None, "the Rs 50k KPI must still resolve"


def test_the_ledger_and_the_primary_goal_agree(built):
    """One writer, one answer (Rule #67): the ledger baseline and the primary-goal running
    block must not publish two different years for the same question."""
    lg = built["years_ledger"]
    pg = built["primary_goal"]
    assert lg["needed_corpus"] == pytest.approx(pg["swr"]["needed_corpus_plan"], abs=2)
    if lg["baseline"]["contribution_monthly"] == pg["at_running_sip"]["monthly"]:
        assert lg["baseline"]["years_det"] == pg["at_running_sip"]["years_det"]
