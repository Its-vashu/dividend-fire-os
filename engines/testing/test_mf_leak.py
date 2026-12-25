"""Offline tests for the MF Direct-vs-Regular expense-leak detector."""
from engines.strategy import mf_leak


def test_direct_funds_have_zero_leak(monkeypatch):
    monkeypatch.setattr(mf_leak.a, "load", lambda path=None: {"mf": [
        {"id": 1, "key": "DSP", "name": "DSP Small Cap", "units": 100, "nav": 200.0, "plan": "Direct"},
    ], "us": []})
    o = mf_leak.analyze()
    assert o["n_direct"] == 1 and o["n_regular"] == 0
    assert o["annual_leak_now"] == 0
    assert o["funds"][0]["annual_leak"] == 0


def test_regular_fund_leaks_and_compounds(monkeypatch):
    monkeypatch.setattr(mf_leak.a, "load", lambda path=None: {"mf": [
        {"id": 1, "key": "X", "name": "X Regular", "units": 1000, "nav": 100.0, "plan": "Regular"},
    ], "us": []})
    o = mf_leak.analyze()
    assert o["n_regular"] == 1
    # value 100,000 x 1% = 1,000/yr leak
    assert o["funds"][0]["annual_leak"] == 1000
    # 20yr compounded loss must be far larger than the annual (lakhs)
    assert o["lifetime_leak_20yr"] > 100000


def test_unknown_plan_is_flagged_to_confirm(monkeypatch):
    monkeypatch.setattr(mf_leak.a, "load", lambda path=None: {"mf": [
        {"id": 1, "key": "Y", "name": "Y Fund", "units": 10, "nav": 100.0, "plan": "Unknown"},
    ], "us": []})
    o = mf_leak.analyze()
    assert o["n_unknown"] == 1
    assert "CONFIRM" in o["funds"][0]["status"]
