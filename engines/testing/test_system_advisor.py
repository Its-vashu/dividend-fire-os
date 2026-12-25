"""Network-free tests for engines/analysis/system_advisor.py (pure suggestion logic)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis.system_advisor import suggestions, top_focus


def test_income_always_suggested():
    sugs = suggestions({})
    assert any(s["category"] == "income" and s["priority"] == "HIGH" for s in sugs)


def test_stale_edge_flagged():
    sugs = suggestions({"edge_age_days": 20})
    assert any(s["category"] == "edge" and s["priority"] == "HIGH" for s in sugs)


def test_fresh_edge_not_flagged():
    sugs = suggestions({"edge_age_days": 5})
    assert not any(s["category"] == "edge" for s in sugs)


def test_review_trim_and_dividend():
    sugs = suggestions({"review_trim": 2, "dividend_hold": 3})
    cats = {s["category"] for s in sugs}
    assert "portfolio" in cats and "dividend" in cats


def test_sorted_high_first():
    sugs = suggestions({"edge_age_days": 20, "buy_now": 2, "new_listings": 5})
    assert sugs[0]["priority"] == "HIGH"


def test_top_focus_is_high():
    sugs = suggestions({"review_trim": 1})
    assert top_focus(sugs)        # non-empty
    assert any(s["priority"] == "HIGH" for s in sugs)
