"""Network-free tests for engines/position/exit_framework.py (the 7 deterministic exit rules)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.position import exit_framework as xf


def _codes(ctx):
    return {r["code"] for r in xf.evaluate(ctx)}


def _rules(ctx):
    return {r["rule"] for r in xf.evaluate(ctx)}


def test_dividend_danger_is_exit():
    assert "EXIT" in _codes({"dividend_label": "DANGER"})
    assert "dividend_cut_risk" in _rules({"dividend_label": "DANGER"})


def test_cut_radar_is_watch_not_exit():
    c = _codes({"dividend_label": "MODERATE", "on_cut_radar": True})
    assert "WATCH" in c and "EXIT" not in c


def test_catastrophic_news_is_exit():
    assert "EXIT" in _codes({"catastrophic": True})


def test_value_trap_replaces_when_replacement_exists_else_exit():
    assert "REPLACE" in _codes({"drawdown_label": "VALUE_TRAP", "replacement_available": True})
    assert "EXIT" in _codes({"drawdown_label": "VALUE_TRAP", "replacement_available": False})


def test_concentration_is_trim():
    assert "TRIM" in _codes({"weight": 16.0})
    assert "TRIM" not in _codes({"weight": 10.0})


def test_valuation_excess_trim_only_on_real_payer():
    # current yield << yield-on-cost (price ran up) on a real payer -> TRIM
    assert "TRIM" in _codes({"yield_on_cost": 6.0, "current_yield": 3.0})
    # down stock (current yield > yoc) -> no valuation-excess
    assert "valuation_excess" not in _rules({"yield_on_cost": 0.6, "current_yield": 2.5})
    # near-zero yoc growth name -> not judged
    assert "valuation_excess" not in _rules({"yield_on_cost": 1.0, "current_yield": 0.3})


def test_tiny_position_reallocates():
    assert "REPLACE" in _codes({"weight": 0.3, "annual_dividend": 10})
    assert "capital_reallocation" in _rules({"weight": 0.3, "annual_dividend": 10})
    # a meaningful position is not reallocated
    assert "capital_reallocation" not in _rules({"weight": 5.0, "annual_dividend": 300})


def test_better_replacement_only_when_strongly_flagged():
    # STRONG flag (earnings rot) + replacement -> REPLACE via better_replacement
    assert "better_replacement" in _rules({"earnings_label": "RED_FLAG", "replacement_available": True})
    # mere cut-radar (watch-level) is NOT enough to force rotation
    assert "better_replacement" not in _rules({"on_cut_radar": True, "replacement_available": True})
    # clean holding + replacement available -> no rotation pressure
    assert "better_replacement" not in _rules({"dividend_label": "SAFE", "replacement_available": True})


def test_opportunity_cost_watch_lowest():
    # needs a STRONG flag (not just cut-radar) + cash + candidates
    r = _rules({"earnings_label": "RED_FLAG", "replacement_available": True, "cash_available": True})
    assert "opportunity_cost" in r
    assert "opportunity_cost" not in _rules({"on_cut_radar": True, "replacement_available": True, "cash_available": True})


def test_clean_holding_triggers_nothing():
    assert xf.evaluate({"dividend_label": "SAFE", "weight": 5.0, "yield_on_cost": 5.0,
                        "current_yield": 5.2, "annual_dividend": 300}) == []


def test_strongest_code_priority():
    assert xf.strongest_code([{"code": "WATCH"}, {"code": "EXIT"}, {"code": "TRIM"}]) == "EXIT"
    assert xf.strongest_code([{"code": "WATCH"}, {"code": "TRIM"}]) == "TRIM"
    assert xf.strongest_code([]) is None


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
