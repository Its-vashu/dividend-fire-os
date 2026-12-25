"""Unit + integration tests for the Market Intelligence orchestrator (PURE, offline)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.intelligence import market_intelligence as mi
from shared.honesty_guard import find_direction_claims

RADAR = {
    "stock_events": [
        {"symbol": "NTPC", "event_type": "EX_DIVIDEND", "event_date": "2026-06-26",
         "hinglish": "KAL NTPC ka EX_DIVIDEND hai. Direction UNKNOWN."},
        {"symbol": "BEL", "event_type": "EARNINGS", "event_date": "2026-06-27",
         "hinglish": "KAL BEL ka EARNINGS hai. Direction UNKNOWN."},
    ],
    "market_events": [
        {"event_type": "RBI_POLICY", "event_date": "2026-06-27",
         "source": "policy_calendar", "hinglish": "RBI policy kal. Direction UNKNOWN."},
    ],
}
SAFETY = {"rows": [{"symbol": "COALINDIA", "score": 78, "label": "SAFE",
                    "cut_radar": {"flag": True, "level": "watch",
                                  "reasons": ["5y dividend CAGR -20.7%"]}}]}
NEWS = {"HDFCBANK": {"symbol": "HDFCBANK", "news_count": 3, "sentiment": "STRONG_NEGATIVE",
                     "recent_news": [{"title": "governance review at the bank"}]},
        "NTPC": {"symbol": "NTPC", "news_count": 0, "sentiment": "NEUTRAL", "recent_news": []}}
FLOW = {"fii_net": -4440.0, "dii_net": 5200.0, "source": "NSE_OFFICIAL", "date": "2026-06-25"}


def test_source_filter_drops_social_rumour():
    assert mi.source_ok("Moneycontrol") is True
    assert mi.source_ok("some telegram tip channel") is False
    assert mi.source_ok("twitter/x.com anonymous") is False
    assert mi.source_ok("stocktwits rumour") is False


def test_make_event_drops_bad_source():
    assert mi.make_event("NEWS", "STOCK", "x", source="whatsapp tip") is None


def test_make_event_neutralizes_direction_headline():
    # A third-party headline that reads as a direction claim must NOT be emitted as-is.
    ev = mi.make_event("NEWS", "STOCK", "Stock will rally and skyrocket tomorrow",
                       symbol="XYZ", source="Moneycontrol")
    assert ev is not None
    assert find_direction_claims(ev["headline"]) == []


def test_dedupe_drops_identical():
    e1 = mi.make_event("NEWS", "STOCK", "Material news on X", symbol="X", source="Moneycontrol")
    e2 = mi.make_event("NEWS", "STOCK", "Material news on X", symbol="X", source="Moneycontrol")
    out = mi.dedupe_events([e1, e2])
    assert len(out) == 1


def test_collectors_produce_expected_categories():
    events = mi.collect_events(radar=RADAR, safety=SAFETY, news_by_symbol=NEWS, flow=FLOW)
    cats = {e["category"] for e in events}
    assert "EX_DIVIDEND" in cats and "EARNINGS" in cats
    assert "DIVIDEND_CUT_RISK" in cats
    assert "NEWS" in cats
    assert "MACRO_FLOW" in cats and "RBI_POLICY" in cats


def test_neutral_news_is_skipped():
    events = mi.events_from_news(NEWS)
    syms = {e["symbol"] for e in events}
    assert "HDFCBANK" in syms       # material
    assert "NTPC" not in syms       # neutral, 0 articles -> skipped


def test_flow_event_has_no_direction_and_factual():
    events = mi.events_from_flow(FLOW)
    assert len(events) == 1
    assert events[0]["scope"] == "MARKET"
    assert find_direction_claims(events[0]["headline"]) == []


def test_build_end_to_end_offline():
    out = mi.build(write=False, radar=RADAR, safety=SAFETY, news_by_symbol=NEWS, flow=FLOW,
                   holdings={"NTPC", "HDFCBANK", "COALINDIA"}, watchlist={"BEL"},
                   weights={"NTPC": 10, "HDFCBANK": 5, "COALINDIA": 3}, opp_symbols={"NTPC"})
    assert out["no_prediction"] is True
    assert out["events_count"] >= 5
    alerts = out["brief"]["risk_alerts"]
    alert_syms = {a["symbol"] for a in alerts}
    assert "COALINDIA" in alert_syms and "HDFCBANK" in alert_syms   # both HIGH
    assert out["brief"]["opportunity_fund_watch"][0]["symbol"] == "NTPC"


def test_data_quality_flags_present_and_true_when_injected():
    out = mi.build(write=False, radar=RADAR, safety=SAFETY, news_by_symbol=NEWS, flow=FLOW,
                   holdings={"NTPC"}, watchlist=set(), weights={"NTPC": 10}, opp_symbols=set())
    assert "data_quality" in out
    assert out["data_quality"]["holdings_ok"] is True
    assert out["data_quality"]["news_ok"] is True


def test_unmapped_surfaced_in_build_output():
    out = mi.build(write=False, radar={}, safety={}, news_by_symbol={}, flow={},
                   holdings={"NTPC", "DEMOFIN"}, watchlist=set(),
                   weights={"NTPC": 10, "DEMOFIN": 0.5}, opp_symbols=set())
    assert "DEMOFIN" in out["unmapped_holdings"]
    assert out["unmapped_count"] == 1


def test_weight_demotion_end_to_end():
    # Cut-radar on a tiny holding must demote to Review (not Needs Attention) once weight is wired.
    safety = {"rows": [{"symbol": "DEMOFIN", "cut_radar": {"flag": True, "level": "watch",
                                                         "reasons": ["payout rising"]}}]}
    out = mi.build(write=False, radar={}, safety=safety, news_by_symbol={}, flow={},
                   holdings={"DEMOFIN"}, watchlist=set(), weights={"DEMOFIN": 0.3}, opp_symbols=set())
    demo = next(i for i in out["impacts"] if i["symbol"] == "DEMOFIN")
    assert demo["impact_level"] == "MEDIUM" and demo["action"] != "Needs Attention"


def test_build_meta_is_derived():
    out = mi.build(write=False, radar={}, safety={}, news_by_symbol={}, flow={},
                   holdings=set(), watchlist=set(), weights={}, opp_symbols=set())
    assert out["_meta"]["artifact_type"] == "derived"
    assert out["events_count"] == 0           # empty inputs -> no fabrication


def test_empty_inputs_do_not_crash():
    out = mi.build(write=False, radar={}, safety={}, news_by_symbol={}, flow={},
                   holdings=set(), watchlist=set(), weights={}, opp_symbols=set())
    assert out["brief"]["todays_events_count"] == 0
    assert out["brief"]["risk_alerts"] == []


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
