"""Unit tests for engines/strategy/income_lever_engine.py (pure cashflow/compounding math)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.strategy import income_lever_engine as il


def test_sip_from_income():
    assert il.sip_from_income(20000) == round((20000 - 5000) * 0.55)   # 8250
    assert il.sip_from_income(3000) == 0                                # below living -> 0
    assert il.sip_from_income(50000) > il.sip_from_income(20000)


def test_years_to_monotonic_in_sip():
    # more SIP -> fewer years to the same goal
    y_low = il.years_to(3000)
    y_high = il.years_to(25000)
    assert y_low and y_high and y_high < y_low


def test_real_target_harder_than_nominal():
    sip = 15000
    yn = il.years_to(sip)
    yr = il.years_to(sip, infl=0.06)
    assert yn and yr and yr > yn        # inflation-adjusted goal takes longer


def test_scenarios_shape_and_order():
    sc = il.scenarios()
    incomes = [s["income"] for s in sc]
    assert incomes == sorted(incomes)
    # higher income -> SIP up, years down (where both resolved)
    assert sc[-1]["sip"] > sc[0]["sip"]
    if sc[0]["years_real"] and sc[-1]["years_real"]:
        assert sc[-1]["years_real"] < sc[0]["years_real"]


def test_edge_compare_income_dominates():
    ec = il.edge_compare()
    assert ec["income_vs_trade_x"] >= 100      # income jump >> trading edge (the honest point)


def test_build_shape():
    out = il.build(write=False)
    assert out["scenarios"] and out["headline"] and out["honest_note"]
    assert "income" in out["honest_note"].lower()
