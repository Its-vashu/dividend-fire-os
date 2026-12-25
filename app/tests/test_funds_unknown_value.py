"""Regression: /funds must render a fund whose value is genuinely UNKNOWN.

WHY
---
A fund can be known to exist while its unit count is unknown. `engines/strategy/mf_leak.py`
then publishes `value: null` / `annual_leak: null` and does not size the leak (Rule #30:
never fabricate; UNKNOWN is never 0). `funds.html` must handle that None instead of
passing it to `'{:,.0f}'.format()`, which raises and turns /funds into an HTTP 500.

WHAT THIS TEST LOCKS
--------------------
1. The page renders (no 500) when a fund carries a null value.
2. That fund reads UNKNOWN — never "₹0", which would silently claim we know the
   folio is empty, and never "—" in the leak column, which reads as "no leak" and
   would understate the true Direct-vs-Regular total.
"""
from __future__ import annotations

import re


def _render(funds: list[dict]) -> str:
    """Render funds.html directly against the app's real Jinja environment."""
    from app.routes import templates
    return templates.get_template("funds.html").render(
        request=None,
        data={
            "funds": funds,
            "headline": "test headline",
            "note": "test note",
            "n_regular": 1,
            "n_unknown": 0,
            "annual_leak_now": 0.0,
            "lifetime_leak_20yr": 0.0,
        },
        rot=None,
    )


UNKNOWN_FUND = {
    "id": 10, "key": "INVESCO_LIQUID_REG", "name": "Invesco Liquid Fund",
    "value": None, "plan": "Regular", "annual_leak": None,
    "lifetime_leak": None, "value_known": False,
    "status": "VALUE UNKNOWN - leak not quantifiable",
}
KNOWN_FUND = {
    "id": 1, "key": "DSP_SMALLCAP", "name": "Dsp Smallcap",
    "value": 52000.0, "plan": "Direct", "annual_leak": 0.0,
    "lifetime_leak": 0.0, "value_known": True, "status": "Direct no leak",
}


def _row_for(html: str, name: str) -> str:
    """Plain text of the table row carrying `name`."""
    for row in re.findall(r"<tr class=\"border-t\">(.*?)</tr>", html, re.S):
        text = " ".join(re.sub(r"<[^>]+>", " ", row).split())
        if name in text:
            return text
    raise AssertionError("no row rendered for %r" % name)


def test_null_value_fund_renders_without_error():
    """The exact crash: a null value must not blow up the page."""
    html = _render([UNKNOWN_FUND, KNOWN_FUND])
    assert "Invesco Liquid Fund" in html


def test_null_value_is_shown_as_unknown_not_zero():
    row = _row_for(_render([UNKNOWN_FUND]), "Invesco Liquid Fund")
    assert "UNKNOWN" in row, row
    # a fabricated zero is the failure mode this guards against
    assert "₹0" not in row.replace(" ", ""), row


def test_null_leak_is_not_rendered_as_a_dash():
    """'—' in the leak column means 'no leak'. An unsized leak is not no leak."""
    row = _row_for(_render([UNKNOWN_FUND]), "Invesco Liquid Fund")
    # UNKNOWN appears twice on this row (value + leak); the em-dash must not stand in
    assert row.count("UNKNOWN") >= 2, row


def test_known_fund_still_formats_normally():
    """The guard must not degrade the funds we DO have units for."""
    row = _row_for(_render([KNOWN_FUND]), "Dsp Smallcap")
    assert "52,000" in row, row
    assert "UNKNOWN" not in row, row


# ---------------------------------------------------------------------------
# Rot-monitor section of the same page: no verdict colours, and a staleness warning.
# ---------------------------------------------------------------------------

ROT_FUND = {
    "status": "monitored", "name": "Mirae Bluechip", "category": "Large Cap Fund",
    "peers_eligible": 30, "is_index": False, "attention_score": 13.3,
    "rank_level": {"percentile_1y": 13.3},
    "rank_decay": {"trend": "DETERIORATING", "slope_pp_per_year": -87.2},
    "relative_drawdown": {"max_dd_pct": 16.2, "peer_median_dd_pct": 14.0},
    "identity_change": {"changed": False, "baseline": False, "changes": []},
}


def _render_rot(rot: dict) -> str:
    from app.routes import templates
    return templates.get_template("funds.html").render(
        request=None, data={"funds": [KNOWN_FUND], "headline": "h", "note": "n",
                            "n_regular": 0, "n_unknown": 0,
                            "annual_leak_now": 0.0, "lifetime_leak_20yr": 0.0},
        rot=rot)


def _base_rot(**over) -> dict:
    rot = {"coverage": "9 funds", "framing": "monitoring only", "attention_note": "look, do not act",
           "generated": "2026-08-28 10:00", "feed_date": "2026-08-27",
           "funds": [dict(ROT_FUND)], "is_stale": False, "stale_age_days": 0,
           "stale_generated": "2026-08-28 10:00"}
    rot.update(over)
    return rot


def test_a_fund_trend_carries_no_good_bad_colour():
    """The engine's design position: it describes, it never renders a verdict on a fund.

    red DETERIORATING / green IMPROVING IS a verdict — 'sell this' / 'keep this' — i.e.
    exactly the fund-picking the persistence evidence says nobody can do. Direction may be
    shown; a moral colour may not.
    """
    html = _render_rot(_base_rot())
    assert "DETERIORATING" in html                     # the measurement is still shown
    assert "text-red-700 font-medium" not in html      # ...but not as a verdict
    assert "text-green-700 font-medium" not in html
    up = dict(ROT_FUND); up["rank_decay"] = {"trend": "IMPROVING", "slope_pp_per_year": 47.8}
    html_up = _render_rot(_base_rot(funds=[up]))
    assert "text-green-700 font-medium" not in html_up


def test_the_weight_zero_percentile_is_not_presented_as_a_headline():
    """rank LEVEL is weighted 0.0 by the engine. The column must say so."""
    html = _render_rot(_base_rot())
    assert "weight 0" in html


def test_a_stale_rot_report_warns_instead_of_reading_as_current():
    """It is a WEEKLY engine. Rendering a bare date with nothing checking it is the exact
    silent-staleness failure this monitor exists to detect, applied to itself."""
    fresh = _render_rot(_base_rot())
    assert "out of date" not in fresh

    stale = _render_rot(_base_rot(is_stale=True, stale_age_days=41,
                                  stale_generated="2026-07-18 10:00"))
    assert "out of date" in stale
    assert "41 days ago" in stale


def test_route_stamps_staleness_from_the_registry_not_a_hardcoded_number():
    """The threshold must come from shared/engine_registry.py, so a cadence change in one
    place cannot leave this page quietly lenient."""
    from shared import engine_registry
    entry = next(e for e in engine_registry.all_engines() if e["id"] == "mf_rot_monitor")
    assert entry["cadence"] == "weekly"
    assert entry["warn_days"] >= 8, "a weekly engine must not be judged on a daily threshold"
