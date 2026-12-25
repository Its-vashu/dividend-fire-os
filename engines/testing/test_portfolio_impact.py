"""Unit tests for the Portfolio Impact engine (PURE relevance + action mapping)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.intelligence.portfolio_impact import (
    base_severity, classify_impact, impact_for_event, impacts_for_events,
    ACTIONS, IMPACT_LEVELS,
)
from shared.honesty_guard import find_direction_claims

HOLD = {"NTPC", "HDFCBANK", "COALINDIA"}
WATCH = {"BEL"}
SECTORS = {"NTPC": ["Power"], "HDFCBANK": ["Banking"], "COALINDIA": ["Power"], "BEL": ["Defence"]}


def test_base_severity_cut_risk_is_high():
    assert base_severity("DIVIDEND_CUT_RISK") == "HIGH"


def test_base_severity_news_rides_sentiment():
    assert base_severity("NEWS", "STRONG_NEGATIVE") == "HIGH"
    assert base_severity("NEWS", "NEGATIVE") == "MEDIUM"
    assert base_severity("NEWS", "POSITIVE") == "LOW"
    assert base_severity("NEWS", catastrophic=True) == "HIGH"


def test_base_severity_macro_is_low_awareness():
    assert base_severity("RBI_POLICY") == "LOW"
    assert base_severity("MACRO_FLOW") == "LOW"


def test_cut_risk_on_holding_is_needs_attention():
    lvl, act = classify_impact("DIVIDEND_CUT_RISK", "STOCK", on_holding=True, on_watchlist=False)
    assert lvl == "HIGH" and act == "Needs Attention"


def test_event_on_watchlist_is_demoted():
    # STRONG_NEGATIVE news on a watchlist name -> HIGH demoted to MEDIUM -> Review
    lvl, act = classify_impact("NEWS", "STOCK", on_holding=False, on_watchlist=True,
                               sentiment="STRONG_NEGATIVE")
    assert lvl == "MEDIUM" and act == "Review"


def test_corporate_action_on_holding_requires_verify():
    lvl, act = classify_impact("CORPORATE_ACTION", "STOCK", on_holding=True, on_watchlist=False)
    assert lvl == "MEDIUM" and act == "Verify"


def test_event_on_unowned_name_is_no_action():
    lvl, act = classify_impact("EARNINGS", "STOCK", on_holding=False, on_watchlist=False)
    assert lvl == "LOW" and act == "No Action"


def test_market_scope_is_monitor():
    lvl, act = classify_impact("RBI_POLICY", "MARKET", on_holding=False, on_watchlist=False)
    assert act == "Monitor"


def test_unknown_confidence_is_verify():
    lvl, act = classify_impact("EARNINGS", "STOCK", on_holding=True, on_watchlist=False,
                               confidence="UNKNOWN")
    assert lvl == "UNKNOWN" and act == "Verify"


def test_impact_for_event_maps_holding_and_sector():
    ev = {"category": "DIVIDEND_CUT_RISK", "scope": "STOCK", "symbol": "COALINDIA",
          "headline": "Dividend cut-radar: COALINDIA flagged (watch)", "confidence": "HIGH",
          "context": {}}
    imp = impact_for_event(ev, HOLD, WATCH, SECTORS)
    assert imp["affected_holdings"] == ["COALINDIA"]
    assert imp["affected_sector"] == "Power"
    assert imp["impact_level"] == "HIGH" and imp["action"] == "Needs Attention"
    assert imp["why"]


def test_action_and_level_vocab_is_constrained():
    ev = {"category": "NEWS", "scope": "STOCK", "symbol": "HDFCBANK",
          "headline": "Material news on HDFCBANK: sentiment NEGATIVE (3 articles)",
          "confidence": "MEDIUM", "context": {"sentiment": "NEGATIVE"}}
    imp = impact_for_event(ev, HOLD, WATCH, SECTORS)
    assert imp["action"] in ACTIONS
    assert imp["impact_level"] in IMPACT_LEVELS


def test_no_direction_claims_in_why():
    samples = [
        {"category": "DIVIDEND_CUT_RISK", "scope": "STOCK", "symbol": "COALINDIA",
         "headline": "x", "confidence": "HIGH", "context": {}},
        {"category": "NEWS", "scope": "STOCK", "symbol": "HDFCBANK", "headline": "x",
         "confidence": "MEDIUM", "context": {"sentiment": "STRONG_NEGATIVE"}},
        {"category": "RBI_POLICY", "scope": "MARKET", "symbol": None, "headline": "x",
         "confidence": "HIGH", "context": {}},
        {"category": "EARNINGS", "scope": "STOCK", "symbol": "XYZ", "headline": "x",
         "confidence": "MEDIUM", "context": {}},
    ]
    for ev in samples:
        imp = impact_for_event(ev, HOLD, WATCH, SECTORS)
        assert find_direction_claims(imp["why"]) == [], f"direction claim: {imp['why']}"


def test_small_position_demoted_by_weight():
    # DIVIDEND_CUT_RISK on a 0.3% holding -> demoted HIGH->MEDIUM (Review), not Needs Attention.
    lvl, act = classify_impact("DIVIDEND_CUT_RISK", "STOCK", on_holding=True, on_watchlist=False,
                               weight_pct=0.3)
    assert lvl == "MEDIUM" and act != "Needs Attention"


def test_large_position_not_demoted():
    lvl, act = classify_impact("DIVIDEND_CUT_RISK", "STOCK", on_holding=True, on_watchlist=False,
                               weight_pct=15.0)
    assert lvl == "HIGH" and act == "Needs Attention"


def test_no_weight_means_no_demotion():
    # weight_pct=None (unknown) must behave exactly as before -> HIGH (backward compatible).
    lvl, act = classify_impact("DIVIDEND_CUT_RISK", "STOCK", on_holding=True, on_watchlist=False)
    assert lvl == "HIGH" and act == "Needs Attention"


def test_catastrophic_small_position_not_demoted():
    # Fraud/probe on a tiny position stays HIGH — size never excuses catastrophic news.
    lvl, act = classify_impact("NEWS", "STOCK", on_holding=True, on_watchlist=False,
                               sentiment="STRONG_NEGATIVE", catastrophic=True, weight_pct=0.3)
    assert lvl == "HIGH" and act == "Needs Attention"


def test_weight_threaded_through_impact_for_event():
    ev = {"category": "DIVIDEND_CUT_RISK", "scope": "STOCK", "symbol": "COALINDIA",
          "headline": "Dividend cut-radar: COALINDIA flagged", "confidence": "HIGH", "context": {}}
    imp = impact_for_event(ev, HOLD, WATCH, SECTORS, weights={"COALINDIA": 0.3})
    assert imp["impact_level"] == "MEDIUM"            # demoted by tiny weight
    assert imp["weight_pct"] == 0.3
    imp_big = impact_for_event(ev, HOLD, WATCH, SECTORS, weights={"COALINDIA": 12.0})
    assert imp_big["impact_level"] == "HIGH"          # large weight kept


def test_summary_sorts_needs_attention_first():
    events = [
        {"category": "EX_DIVIDEND", "scope": "STOCK", "symbol": "NTPC", "headline": "a",
         "confidence": "HIGH", "context": {}},
        {"category": "DIVIDEND_CUT_RISK", "scope": "STOCK", "symbol": "COALINDIA",
         "headline": "b", "confidence": "HIGH", "context": {}},
    ]
    res = impacts_for_events(events, HOLD, WATCH, SECTORS)
    assert res["impacts"][0]["action"] == "Needs Attention"
    assert len(res["needs_attention"]) == 1
    assert res["counts"].get("HIGH") == 1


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
