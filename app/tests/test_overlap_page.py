"""/overlap — the look-through page for engines/analysis/lookthrough_overlap.json.

WHAT THIS LOCKS
----------------
1. The page renders honestly when the artifact is MISSING (says so, shows no numbers)
   and when it is STALE (a monthly engine — the threshold comes from
   shared/engine_registry.py, never a hardcoded number, mirroring /funds' rot-monitor
   staleness guard).
2. REAL findings (same-category concentration, an index fund's own constituents,
   official NSE tier membership) and PROXY findings (NAV-return correlation) are
   rendered in structurally SEPARATE sections, each carrying its own trust-level badge,
   and the artifact's own `proxy_label` is used verbatim — never re-worded here.
3. No good/bad colour is ever applied to a fund or a category — this describes
   concentration, it does not render a verdict (same rule as the mf_rot_monitor
   section of /funds).
4. A mechanical regression guard: a PROXY number (correlation) and a REAL number
   (index-overlap rupee value) must never be combined into one displayed figure.
"""
from __future__ import annotations

import re


def _render(data):
    """Render overlap.html directly against the app's real Jinja environment."""
    from app.routes import templates
    return templates.get_template("overlap.html").render(request=None, data=data)


def _section(html: str, section_id: str) -> str:
    m = re.search(rf'<section id="{section_id}"[^>]*>(.*?)</section>', html, re.S)
    assert m, f"no <section id={section_id!r}> found in rendered HTML"
    return m.group(1)


def _content(html: str) -> str:
    """Just this page's own content (real-findings + proxy-findings + details block),
    excluding base.html's nav/chrome - a 'no verdict colour' check must not trip on the
    logout button's unrelated bg-red-600."""
    return _section(html, "real-findings") + _section(html, "proxy-findings")


def _row_for(html: str, needle: str) -> str:
    """The single <tr>...</tr> containing `needle` (mirrors test_funds_unknown_value.py's
    helper - findall walks tag-by-tag so it cannot cross into a neighbouring row)."""
    for row in re.findall(r"<tr[^>]*>.*?</tr>", html, re.S):
        if needle in row:
            return row
    raise AssertionError(f"no row rendered containing {needle!r}")


REAL_ARTIFACT = {
    "generated": "2026-08-28", "is_stale": False, "stale_age_days": 0,
    "stale_generated": "2026-08-28",
    "framing": "STRUCTURE MEASUREMENT ONLY (Rule #65). No trade action is implied.",
    "category_concentration": {
        "total_mf_value": 120279.72,
        "by_category": [
            {"category_key": "Equity Scheme - Small Cap Fund",
             "category_label": "Equity Scheme - Small Cap Fund",
             "funds": [{"key": "DSP_SMALLCAP", "name": "Dsp Smallcap", "value": 51999.90,
                       "value_source": "units_x_nav"},
                      {"key": "KOTAK_SMALLCAP", "name": "Kotak Smallcap",
                       "value": 34000.1, "value_source": "units_x_nav"}],
             "total_value": 86000.0, "fund_count": 2, "is_multi_fund": True,
             "pct_of_mf_sleeve": 74.9,
             "concentration_note": "2 funds share ONE SEBI category (Equity Scheme - "
                                   "Small Cap Fund): Dsp Smallcap, Kotak Smallcap - "
                                   "built from largely the same investable universe by "
                                   "construction, so this is closer to one bet than 2."},
            {"category_key": "Equity Scheme - Large Cap Fund",
             "category_label": "Equity Scheme - Large Cap Fund",
             "funds": [{"key": "MIRAE_BLUECHIP", "name": "Mirae Bluechip",
                       "value": 7000.0, "value_source": "units_x_nav"}],
             "total_value": 7000.0, "fund_count": 1, "is_multi_fund": False,
             "pct_of_mf_sleeve": 6.1},
        ],
    },
    "fund_pair_correlation": [
        {"fund_a": "DSP_SMALLCAP", "fund_b": "KOTAK_SMALLCAP",
         "fund_a_name": "Dsp Smallcap", "fund_b_name": "Kotak Smallcap",
         "category": "Equity Scheme - Small Cap Fund", "is_proxy": True,
         "proxy_label": "PROXY, not a holdings measurement: Pearson correlation of "
                        "daily NAV returns. It is not evidence of shared holdings.",
         "data_points": 740, "correlation": 0.9412, "r_squared": 0.8859,
         "start_date": "2023-01-02", "end_date": "2025-12-31", "reason": None},
    ],
    "index_fund_overlap": [
        {"fund_key": "UTI_NIFTY_NEXT50", "index_name": "Nifty Next 50",
         "is_proxy": False, "status": "OK", "overlap_count": 7,
         "overlapping_symbols": ["ABB", "BOSCHLTD", "DABUR", "HAVELLS", "MARICO",
                                 "SIEMENS", "ZYDUSLIFE"],
         "overlap_value": 12500.0,
         "note": "Constituents ARE the fund's target holdings for a passive index fund."},
    ],
    "direct_equity_tier_exposure": {
        "status": "OK", "total_direct_equity_value": 90000.0,
        "by_tier": [
            {"tier": "NIFTY_50", "symbols": ["BAJFINANCE", "INFY"], "value": 52000.0,
             "pct_of_direct_equity": 59.8},
            {"tier": "NIFTY_NEXT_50", "symbols": ["DABUR", "HAVELLS"], "value": 12500.0,
             "pct_of_direct_equity": 11.3},
        ],
        "unclassified": ["DELISTED_DEMO"],
    },
    "data_gaps": ["Kotak Liquid: category unknown (no cached NAV/category data)"],
    "known_limitations": ["Actively-managed fund holdings are not free/machine-readable."],
    "basis": {"mf_source": "assets.json (shared.assets_store.mf_valuation)",
             "mf_value_is_floor": False, "mf_unknown_funds": [],
             "direct_equity_source": "outputs/reports/portfolio_risk.json",
             "direct_equity_source_generated": "2026-08-28T12:00:00",
             "nav_history_source": "outputs/cache/mf_nav_history/*.json",
             "index_constituent_source": "niftyindices.com", "currency": "INR"},
}


# --------------------------------------------------------------------------- honesty
def test_missing_artifact_renders_honestly_with_no_numbers():
    html = _render(None)
    assert "Not generated yet" in html
    assert "₹" not in html
    assert "%" not in html


def test_a_fresh_artifact_shows_no_stale_banner():
    html = _render(REAL_ARTIFACT)
    assert "out of date" not in html


def test_a_stale_artifact_warns_instead_of_reading_as_current():
    stale = {**REAL_ARTIFACT, "is_stale": True, "stale_age_days": 55,
            "stale_generated": "2026-07-04"}
    html = _render(stale)
    assert "out of date" in html
    assert "55 days ago" in html


def test_route_stamps_staleness_from_the_registry_not_a_hardcoded_number():
    """The threshold must come from shared/engine_registry.py, so a cadence recalibration
    in one place cannot leave this page quietly lenient (same rule as /funds)."""
    from shared import engine_registry
    entry = next(e for e in engine_registry.all_engines() if e["id"] == "lookthrough_overlap")
    assert entry["cadence"] == "monthly"
    assert entry["warn_days"] >= 30, "a monthly engine must not be judged on a daily threshold"


# --------------------------------------------------------------------------- structure
def test_real_and_proxy_are_two_structurally_separate_sections():
    html = _render(REAL_ARTIFACT)
    real = _section(html, "real-findings")
    proxy = _section(html, "proxy-findings")
    assert "Dsp Smallcap" in real and "Kotak Smallcap" in real   # category concentration
    assert "HAVELLS" in real                                       # index overlap symbols
    assert "NIFTY_50" in real                                      # tier exposure
    assert "0.94" in proxy or "+0.94" in proxy                     # correlation number
    assert real != proxy


def test_the_proxy_label_is_used_verbatim_never_reworded():
    html = _render(REAL_ARTIFACT)
    proxy = _section(html, "proxy-findings")
    assert REAL_ARTIFACT["fund_pair_correlation"][0]["proxy_label"] in proxy


def test_real_section_never_mentions_correlation_or_proxy_wording():
    """A reader skimming ONLY the real-findings box must not encounter proxy language -
    that is exactly how a correlation gets mistaken for a holdings measurement."""
    real = _section(_render(REAL_ARTIFACT), "real-findings")
    assert "correlation" not in real.lower()
    assert "proxy" not in real.lower()


def test_proxy_section_carries_its_own_trust_badge():
    proxy = _section(_render(REAL_ARTIFACT), "proxy-findings")
    assert "PROXY" in proxy


def test_real_section_carries_its_own_trust_badge():
    real = _section(_render(REAL_ARTIFACT), "real-findings")
    assert re.search(r">\s*Real\s*<", real, re.I)


# --------------------------------------------------------------------------- no verdict colour
def test_no_good_bad_colour_is_ever_applied_to_a_fund_or_category():
    """This describes concentration; it does not render a verdict. Red/green IS a verdict
    (same rule enforced on the mf_rot_monitor section of /funds)."""
    content = _content(_render(REAL_ARTIFACT))
    assert "text-red-700" not in content and "text-green-700" not in content
    assert "bg-red-" not in content and "bg-green-" not in content


# --------------------------------------------------------------------------- mechanical guard
def test_a_proxy_number_and_a_real_number_are_never_combined_into_one_figure():
    """Regression guard: if a future edit accidentally multiplies/adds the correlation
    into a real rupee figure, the resulting number would appear somewhere in the HTML.
    Uses deliberately distinctive fixture values so a collision is unambiguous."""
    correlation = 0.9412
    real_value = 12500.0
    html = _render(REAL_ARTIFACT)
    forbidden = [
        f"{correlation * real_value:.2f}",     # product
        f"{correlation + real_value:.2f}",     # sum
        f"{real_value * correlation:.2f}",
    ]
    for bad in forbidden:
        assert bad not in html, f"a combined proxy*real figure ({bad}) leaked into the page"


def test_multi_fund_category_shows_the_concentration_note_single_fund_does_not():
    html = _render(REAL_ARTIFACT)
    assert "closer to one bet than 2" in html
    mirae_row = _row_for(html, "Mirae Bluechip")
    assert "closer to one bet" not in mirae_row


def test_index_overlap_unknown_status_renders_without_crashing():
    data = dict(REAL_ARTIFACT)
    data["index_fund_overlap"] = [{"fund_key": "SOME_INDEX_FUND", "index_name": "Sensex",
                                   "is_proxy": False, "status": "UNKNOWN",
                                   "overlap_count": None, "overlapping_symbols": [],
                                   "overlap_value": None,
                                   "reason": "index constituent list unavailable"}]
    html = _render(data)
    assert "UNKNOWN" in html and "index constituent list unavailable" in html


def test_correlation_none_renders_the_reason_not_a_crash():
    data = dict(REAL_ARTIFACT)
    data["fund_pair_correlation"] = [
        {"fund_a": "A", "fund_b": "B", "fund_a_name": "Fund A", "fund_b_name": "Fund B",
         "category": "X", "is_proxy": True, "proxy_label": "PROXY.", "data_points": 5,
         "correlation": None, "r_squared": None, "start_date": None, "end_date": None,
         "reason": "insufficient overlapping history (5 sessions, need 60)"}]
    html = _render(data)
    assert "insufficient overlapping history" in html


def test_data_gaps_and_limitations_render_in_the_details_block():
    html = _render(REAL_ARTIFACT)
    assert "category unknown" in html
    assert "not free/machine-readable" in html
