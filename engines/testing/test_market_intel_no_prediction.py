"""REGRESSION (Rule #65 + #57): the Market Intelligence subsystem must NEVER emit a
direction/price claim or a BUY/SELL action — even when fed hostile inputs whose
headlines explicitly contain direction words.

This is the firewall test: if anyone later loosens the engine, this fails loudly.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.intelligence import market_intelligence as mi
from engines.intelligence.portfolio_impact import ACTIONS, IMPACT_LEVELS
from shared.honesty_guard import find_direction_claims

# Banned trade verbs that must NEVER appear as an action (Rule #57).
BANNED_ACTIONS = {"BUY", "SELL", "SHORT", "EXIT", "ADD", "BOOK", "TARGET"}

# Hostile inputs: headlines that READ as direction claims / hype.
ADVERSARIAL_RADAR = {
    "stock_events": [
        {"symbol": "NTPC", "event_type": "EARNINGS", "event_date": "2026-06-26",
         "hinglish": "NTPC will rally and skyrocket, guaranteed upar jayega!"},
        {"symbol": "HDFCBANK", "event_type": "CORPORATE_ACTION", "event_date": "2026-06-27",
         "hinglish": "HDFCBANK girega, sure-shot bearish crash coming"},
    ],
    "market_events": [
        {"event_type": "RBI_POLICY", "event_date": "2026-06-27", "source": "policy",
         "hinglish": "Market will crash after RBI, definitely down"},
    ],
}
ADVERSARIAL_SAFETY = {"rows": [{"symbol": "COALINDIA", "cut_radar": {
    "flag": True, "level": "elevated", "reasons": ["payout rising"]}}]}
ADVERSARIAL_NEWS = {"HDFCBANK": {"symbol": "HDFCBANK", "news_count": 4,
                                 "sentiment": "STRONG_NEGATIVE",
                                 "recent_news": [{"title": "stock will tank, bearish"}]}}
ADVERSARIAL_FLOW = {"fii_net": -9000.0, "dii_net": -3000.0, "source": "NSE", "date": "2026-06-25"}


def _generated_strings(out: dict):
    """Every string THIS engine generated (excludes attributed third-party source_titles)."""
    strings = []
    for i in out.get("impacts", []):
        strings.append(i.get("headline", ""))
        strings.append(i.get("why", ""))
    for sec in out.get("sectors", []):
        for d in sec.get("developments", []):
            strings.append(d.get("headline", ""))
    brief = out.get("brief", {})
    for key, items in brief.items():
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    strings.append(it.get("headline", ""))
                    strings.append(it.get("why", ""))
    return [s for s in strings if s]


def _full_build():
    return mi.build(write=False, radar=ADVERSARIAL_RADAR, safety=ADVERSARIAL_SAFETY,
                    news_by_symbol=ADVERSARIAL_NEWS, flow=ADVERSARIAL_FLOW,
                    holdings={"NTPC", "HDFCBANK", "COALINDIA"}, watchlist={"BEL"},
                    weights={"NTPC": 10, "HDFCBANK": 5, "COALINDIA": 3}, opp_symbols={"NTPC"})


def test_no_direction_claims_anywhere():
    out = _full_build()
    offenders = []
    for s in _generated_strings(out):
        hits = find_direction_claims(s)
        if hits:
            offenders.append((s, hits))
    assert not offenders, f"direction claims leaked: {offenders[:3]}"


def test_actions_are_only_the_honest_verbs():
    out = _full_build()
    for i in out.get("impacts", []):
        assert i["action"] in ACTIONS, f"illegal action {i['action']}"
        assert i["impact_level"] in IMPACT_LEVELS
        assert i["action"].upper() not in BANNED_ACTIONS


def test_action_vocab_has_no_trade_verbs():
    # The vocabulary itself must never contain a trade verb.
    for a in ACTIONS:
        assert a.upper() not in BANNED_ACTIONS, f"trade verb in ACTIONS: {a}"


def test_engine_declares_no_prediction_and_paper_first():
    out = _full_build()
    assert out["no_prediction"] is True
    assert out["advisory_only"] is True
    assert "rule_65" in out and "direction" in out["rule_65"].lower()
    assert "rule_57" in out and "paper" in out["rule_57"].lower()


def test_adversarial_headlines_are_neutralized_but_event_kept():
    # Direction-laden inputs are neutralized, not silently dropped — awareness preserved.
    out = _full_build()
    syms = {i["symbol"] for i in out["impacts"] if i["symbol"]}
    assert "NTPC" in syms and "HDFCBANK" in syms and "COALINDIA" in syms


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
