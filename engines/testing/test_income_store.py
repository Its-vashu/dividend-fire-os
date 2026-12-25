"""Offline tests: income store + the marginal/milestone income-lever coaches."""
from shared import income_store as ins
from engines.strategy import income_lever_engine as il


def test_add_income_latest_and_trend():
    s = {"history": [], "sip": {"amount": 0, "stepup_pct": 0}}
    s = ins.add_income(s, {"month": "2026-05", "salary": 10000, "freelance": 0})
    s = ins.add_income(s, {"month": "2026-06", "salary": 12000, "freelance": 3000})
    assert ins.latest_income(s) == 15000          # latest month total
    s = ins.add_income(s, {"month": "2026-06", "salary": 12000, "freelance": 5000})  # replace
    assert ins.latest_income(s) == 17000          # one row per month, latest wins
    tr = ins.income_trend(s)
    assert tr[-1]["month"] == "2026-06" and tr[-1]["total"] == 17000


def test_set_sip_caps_and_negatives():
    s = ins.set_sip({"history": []}, 3000, 10)
    # field-wise, not whole-dict: the sip block legitimately grew a `stepup_kind` frame label
    # (28-Aug-2026) and may grow more provenance keys; this test is about caps and negatives.
    assert s["sip"]["amount"] == 3000.0 and s["sip"]["stepup_pct"] == 10.0
    s = ins.set_sip({"history": []}, 3000, 999)   # step-up capped at 50
    assert s["sip"]["stepup_pct"] == 50.0


def test_add_income_rejects_negative():
    try:
        ins.add_income({"history": []}, {"salary": -5})
        assert False
    except ValueError:
        pass


def test_marginal_sensitivity_more_income_shaves_years():
    m = il.marginal_sensitivity(10000, p0=200000)
    assert [d["extra"] for d in m] == [500, 1000, 2000, 5000]
    # bigger extra income -> at least as many months sooner (monotone non-decreasing)
    months = [d["months_sooner"] for d in m if d["months_sooner"] is not None]
    assert months == sorted(months)
    assert months[-1] >= months[0]


def test_milestone_ladder_only_rungs_above_current():
    ml = il.milestone_ladder(30000, p0=200000)
    assert all(r["income"] > 30000 for r in ml)
    # reaching a higher rung is never LATER than current (years_sooner >= 0 where defined)
    for r in ml:
        if r["years_sooner"] is not None:
            assert r["years_sooner"] >= 0
