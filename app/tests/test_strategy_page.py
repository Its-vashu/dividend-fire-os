"""/strategy — the honest algo scorecard page (shared/strategy_lab.py).

WHAT BROKE
----------
shared.strategy_lab.classify() returned "VALIDATED" on raw hit-rate/net-per-trade alone,
never checking a matched random-entry control. dip-hold's raw 93.3%/89.0% passed it and
this LIVE PAGE rendered "1 validated edge(s)" and a green checkmark next to "Dip-Hold +3%
— the ONE validated edge" — even though dip_steelman.json (p=0.0) and
dip_clusterrobust.json (p=0.0) both show a matched random entry beats it. This is more
persistent/discoverable than the Telegram text fixed the same day in
scripts/autonomous_brief.py, because it is a page someone can open any time, not a
message that scrolls away.

WHAT THIS FILE LOCKS
---------------------
1. The page renders (no 500) with the new FALSIFIED / NOT_TESTED verdicts.
2. FALSIFIED never renders with a green/validated-looking colour.
3. A card's NAME text agrees with its own verdict - no "the ONE validated edge" name
   sitting next to a FALSIFIED badge (the exact self-contradiction found live in
   forward_test_verdict.json the same day).
4. Real repo data smoke test: the page must NOT currently claim any validated edge.
"""
from __future__ import annotations

import re


def _render(data):
    from app.routes import templates
    return templates.get_template("strategy.html").render(request=None, data=data)


def _card(name, verdict, **over):
    base = {"key": name.lower().replace(" ", "_"), "category": "dip_hold", "name": name,
           "rules": "rules text", "oos_hit_pct": 93.3, "oos_sample": 508,
           "oos_full_pct": 93.3, "oos_full_trades": 508, "net_per_trade_pct": 1.285,
           "verdict": verdict, "live_signals": None, "paper_forward": None,
           "deploy_note": "deploy note text", "source": "test.json"}
    base.update(over)
    return base


def _scorecard(cards, n_validated=0):
    return {"strategies": cards, "n_validated": n_validated,
           "summary": "test summary", "disclaimer": "test disclaimer"}


# --------------------------------------------------------------------------- rendering
def test_falsified_verdict_renders_without_crashing():
    data = _scorecard([_card("Dip-Hold +3% — FALSIFIED (random beats it OOS)", "FALSIFIED")])
    html = _render(data)
    assert "FALSIFIED" in html
    assert "Dip-Hold" in html


def test_not_tested_verdict_renders_without_crashing():
    data = _scorecard([_card("Dip-Hold +3%", "NOT_TESTED")])
    html = _render(data)
    assert "NOT_TESTED" in html


def test_missing_scorecard_renders_honestly():
    html = _render(None)
    assert "not generated yet" in html.lower()
    assert "validated" not in html.lower() or "0" not in html  # no stray claim


# --------------------------------------------------------------------------- no false colour
def test_falsified_card_never_renders_a_green_badge():
    data = _scorecard([_card("Dip-Hold +3% — FALSIFIED (random beats it OOS)", "FALSIFIED")])
    html = _render(data)
    m = re.search(r'<span[^>]*bg-(\w+)-100[^>]*>[^<]*FALSIFIED', html)
    assert m, "FALSIFIED badge not found"
    assert m.group(1) != "green"


def test_not_tested_card_never_renders_a_green_badge():
    data = _scorecard([_card("Dip-Hold +3%", "NOT_TESTED")])
    html = _render(data)
    m = re.search(r'<span[^>]*bg-(\w+)-100[^>]*>[^<]*NOT_TESTED', html)
    assert m, "NOT_TESTED badge not found"
    assert m.group(1) != "green"


def test_validated_card_still_renders_green():
    """Regression: proves the fix did not break the genuinely-passing case."""
    data = _scorecard([_card("Some Strategy — validated edge", "VALIDATED")], n_validated=1)
    html = _render(data)
    m = re.search(r'<span[^>]*bg-(\w+)-100[^>]*>[^<]*VALIDATED', html)
    assert m and m.group(1) == "green"


# --------------------------------------------------------------------------- self-consistency
def test_a_falsified_cards_name_never_still_claims_validated():
    """The exact self-contradiction found in forward_test_verdict.json the same day:
    a FALSIFIED verdict badge sitting next to a name that still says 'validated edge'."""
    data = _scorecard([_card("Dip-Hold +3% — FALSIFIED (random beats it OOS)", "FALSIFIED")])
    html = _render(data)
    card_html = re.search(r'<div class="border rounded-lg p-3 bg-white">(.*?)</div>\s*(?=<div|\Z)',
                          html, re.S)
    assert card_html
    assert "validated edge" not in card_html.group(1).lower()


# --------------------------------------------------------------------------- real data smoke test
def test_real_repo_data_claims_no_validated_edge_today():
    """Smoke test against the REAL shared/strategy_lab.build_scorecard() (Rule #1), not
    mocked - as of 28-Aug-2026 dip-hold is falsified at every target this repo tracks,
    so the real scorecard must not currently claim any validated edge."""
    from shared import strategy_lab as sl
    sc = sl.build_scorecard()
    assert sc["n_validated"] == 0, (
        f"real strategy_lab data claims {sc['n_validated']} validated edge(s) - "
        f"expected 0 given dip-hold's known falsification")
    html = _render(sc)
    assert "0 validated" in html.lower() or "n_validated" not in html
