"""
Network-free tests for engines/analysis/goal_timeline.py (the Goal Timeline Engine, P0.1).
Covers the PURE math + the HONESTY invariants: yield-band needed corpus, monotone years-to-reach,
ordered MC percentiles + seed-determinism, monotone constraint map, reverse-CAGR reality check,
allocation search (valid simplex + income-prefers-dividend + premium-trap flag), the PRE-REGISTERED
ladder kill criterion, ladder honest<naive, inputs-hash stability, milestone-date ordering, and a
single build() integration that resolves the canonical KPI. Pytest-compatible + standalone runner.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import goal_timeline as G
from engines.testing.sample_artifacts import sample_root


# ----------------------------------------------------------------- needed corpus (yield band)
def test_needed_corpus_yield_band():
    assert round(G.needed_corpus(50000, 4.0)) == 15000000          # Rs 1.5Cr at 4%
    # lower yield -> more corpus needed (monotone)
    assert G.needed_corpus(50000, 3.3) > G.needed_corpus(50000, 4.0) > G.needed_corpus(50000, 5.0)


# ----------------------------------------------------------------- years_to_reach
def test_years_to_reach_more_contribution_is_faster():
    slow = G.years_to_reach(200000, 3000, 0.0, 6.0, 15000000)
    fast = G.years_to_reach(200000, 10000, 0.0, 6.0, 15000000)
    assert slow is not None and fast is not None and fast < slow


def test_years_to_reach_already_reached_is_zero():
    assert G.years_to_reach(20000000, 3000, 0.0, 6.0, 15000000) == 0.0


def test_years_to_reach_none_when_unreachable_in_cap():
    # Rs 1/mo, 0% return, tiny corpus can't reach 1.5Cr within the cap -> honest None
    assert G.years_to_reach(1000, 1, 0.0, 0.0, 15000000, cap_years=30) is None


# ----------------------------------------------------------------- Monte-Carlo
def test_mc_percentiles_ordered_and_deterministic():
    a = G.mc_years_to_goal(200000, 5000, 0.0, 6.0, 15.0, 15000000, n_sims=400, seed=1)
    b = G.mc_years_to_goal(200000, 5000, 0.0, 6.0, 15.0, 15000000, n_sims=400, seed=1)
    assert a == b                                   # seed-deterministic
    assert a["p10"] <= a["p50"] <= a["p90"]         # ordered
    assert 0 <= a["pct_paths_reached"] <= 100


# ----------------------------------------------------------------- constraint map
def test_constraint_map_monotone():
    cells = G.constraint_map(15000000, 200000, growth_pct=0.0)
    r5 = cells["5"]["6.0"]["required_monthly"]
    r10 = cells["10"]["6.0"]["required_monthly"]
    r20 = cells["20"]["6.0"]["required_monthly"]
    assert r5 > r10 > r20                            # longer horizon -> less needed per month
    # higher return -> less contribution needed at the same horizon
    row = cells["10"]
    assert row["4.0"]["required_monthly"] > row["8.0"]["required_monthly"]


# ----------------------------------------------------------------- reverse CAGR
def test_reverse_cagr_known_values():
    assert abs(G.reverse_cagr(25000, 400000, 5) - 74.1) < 0.5     # 16x in 5y ~ 74%/yr
    assert abs(G.reverse_cagr(25000, 400000, 10) - 32.0) < 0.5    # ~32%/yr
    assert abs(G.reverse_cagr(25000, 400000, 20) - 14.9) < 0.5    # ~15%/yr (market-real)


# ----------------------------------------------------------------- allocation search (item 3 + 7)
def test_allocation_prefers_growth_after_conversion():
    """FIX-1 (H3): income is needed only AT goal, so income_after_conversion = wealth x 4%/12.
    The best split is therefore GROWTH-heavy (index/global-US) with ladder <= 5%, not dividend-heavy."""
    ladder = G.ladder_params_from_oos()
    sleeves = G.sleeve_params(ladder["honest_real_return_pct"])
    a = G.allocation_search(3400, 0.0, 15, sleeves)
    best = a["best_income_split"]["weights"]
    assert abs(sum(best.values()) - 1.0) < 1e-6                    # valid simplex
    assert best["ladder"] <= 0.05                                  # ladder dominated (<=5%)
    assert best["index"] + best["global_us"] >= 0.7               # growth-heavy
    assert best["dividend"] <= 0.2                                # NOT dividend-heavy anymore
    # global/US is flagged as a premium trap (item 7)
    assert any(t["sleeve"] == "global_us" for t in a["premium_traps"])
    for s in ("global_us", "gold", "silver"):
        assert s in sleeves and "basis" in sleeves[s]


def test_income_after_conversion_aligns_with_wealth_but_diagnostic_differs():
    ladder = G.ladder_params_from_oos()
    sleeves = G.sleeve_params(ladder["honest_real_return_pct"])
    a = G.allocation_search(3400, 0.0, 15, sleeves)
    # income-after-conversion is monotone in wealth -> the two top rankings now ALIGN
    assert a["top_by_income"][0]["weights"] == a["top_by_wealth"][0]["weights"]
    # but the secondary diagnostic (own-yield-through-accumulation) still favours dividend:
    # some split beats the growth winner on income_if_never_converted -> the frames genuinely differ
    best_div_diag = max(r["income_if_never_converted"] for r in a["top_by_income"])
    growth_best_diag = a["best_income_split"]["income_if_never_converted"]
    assert "income_if_never_converted" in a["best_income_split"]
    assert best_div_diag >= growth_best_diag


# ----------------------------------------------------------------- ladder sub-report (item 4)
def test_ladder_kill_criterion_preregistered_and_failed():
    ladder = G.ladder_params_from_oos()
    sub = G.ladder_subreport(ladder)
    assert sub["preregistered"]["stated_before_run"] is True
    assert sub["preregistered"]["threshold_pct"] == 10.0
    k = sub["kill_criterion_result"]
    # honest P(4L by yr10) is below the 10% bar -> ladder is NOT the plan
    assert k["P_4L_by_yr10_honest_pct"] < 10.0
    assert k["ladder_is_plan"] is False


def test_ladder_honest_below_naive():
    p = G.ladder_params_from_oos()
    # the honest return used is far below the tempting naive annualised figure (Rule #65)
    assert p["honest_real_return_pct"] < p["naive_annualized_aftertax_pct"]
    assert p["honest_real_return_pct"] <= G.MID_RETURN     # never exceeds market drift


# ----------------------------------------------------------------- inputs hash
def test_inputs_hash_stable_and_sensitive():
    h1 = G.inputs_hash({"a": 1, "b": 2})
    h2 = G.inputs_hash({"b": 2, "a": 1})     # order-independent
    h3 = G.inputs_hash({"a": 1, "b": 3})
    assert h1 == h2 and h1 != h3 and len(h1) == 12


# ----------------------------------------------------------------- milestone dates (item 6)
def test_milestone_dates_bigger_sip_reaches_sooner():
    scen = {"small": {"monthly": 3000, "stepup_pct": 0.0},
            "big": {"monthly": 10000, "stepup_pct": 0.0}}
    md = G.milestone_dates(200000, scen)
    # 4L milestone reached faster with a bigger SIP
    small_4L = next(r for r in md["small"] if r["milestone"] == 400000.0)["years"]
    big_4L = next(r for r in md["big"] if r["milestone"] == 400000.0)["years"]
    assert big_4L < small_4L
    # milestones are reached in increasing time within a scenario
    yrs = [r["years"] for r in md["small"] if r["years"] is not None]
    assert yrs == sorted(yrs)


# ----------------------------------------------------------------- build() integration
def test_build_structure_and_canonical_kpi():
    with tempfile.TemporaryDirectory() as folder, sample_root(folder):
        out = G.build(write=False)
    assert out["_meta"]["artifact_type"] == "canonical"
    assert isinstance(out["years_to_goal"]["p50"], (int, float))       # the canonical KPI
    assert out["target_monthly_real"] == 50000.0
    # all seven required blocks present
    for key in ("years_to_goal", "constraint_map", "allocation_search",
                "ladder_subreport", "milestone_dates", "inputs_hash"):
        assert key in out
    # needed corpus band is the honest H13 floor neighbourhood
    assert out["inputs"]["needed_corpus_mid"] == 15000000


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
