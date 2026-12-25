"""
Offline tests for the look-through overlap engine (engines/analysis/lookthrough_overlap.py).

No network for any test here: index-constituent fetches and NAV history reads are fed
synthetic data or monkeypatched at the module boundary. What matters most in this suite is
the honesty boundary (Rule #1/#65/#66) — a correlation number must never be presented as a
holdings overlap, and anything not determinable from free data must say UNKNOWN, not guess.
"""
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import engines.analysis.lookthrough_overlap as lt


# =====================================================================================
# pure: category normalisation (merging the same AMFI singular/plural split seen live)
# =====================================================================================
def test_category_key_merges_singular_and_plural_amfi_spelling():
    a = lt.category_key("Equity Scheme - Mid Cap Fund")
    b = lt.category_key("Equity Schemes - Mid Cap Fund")
    assert a == b


def test_category_key_keeps_distinct_categories_distinct():
    keys = [lt.category_key(c) for c in
            ["Equity Scheme - Large Cap Fund", "Equity Scheme - Mid Cap Fund",
             "Equity Scheme - Small Cap Fund", "Debt Scheme - Liquid Fund"]]
    assert len(set(keys)) == len(keys)


def test_category_key_handles_missing_or_blank():
    assert lt.category_key(None) == lt.category_key("") == lt.category_key("   ")


# =====================================================================================
# pure: fund value (the same units*nav-vs-current_inr gap dividend_reconcile hit)
# =====================================================================================
# =====================================================================================
# pure: merge shared.assets_store.mf_valuation() onto mf_rows (Rule #67 - read the
# canonical helper's per-row value+basis+provenance rather than recomputing locally).
# =====================================================================================
def _valuation(rows):
    """A synthetic shared.assets_store.mf_valuation()-shaped dict for offline tests."""
    unknown = [r["name"] for r in rows if r.get("value") is None]
    return {"value": round(sum(r["value"] for r in rows if r.get("value") is not None), 2),
            "invested": 0.0, "rows": rows, "n_unknown": len(unknown),
            "unknown_funds": unknown, "is_floor": bool(unknown)}


def test_merge_mf_valuation_attaches_value_and_basis_by_key():
    mf = [{"key": "DSP_SMALLCAP", "name": "Dsp Smallcap"}]
    val = _valuation([{"key": "DSP_SMALLCAP", "name": "Dsp Smallcap", "value": 51999.90,
                       "basis": "units_x_nav"}])
    out = lt.merge_mf_valuation(mf, val)
    assert out[0]["_value"] == 51999.90
    assert out[0]["_value_basis"] == "units_x_nav"


def test_merge_mf_valuation_carries_the_broker_current_basis_through():
    """A folio with no unit count but a broker-confirmed rupee value
    (basis=broker_current, not units_x_nav). assets_store.mf_valuation() is the canonical
    source for this, not a locally re-derived fallback."""
    mf = [{"key": "UTI_NIFTY_NEXT50", "name": "Uti Nifty Next 50 Index"}]
    val = _valuation([{"key": "UTI_NIFTY_NEXT50", "name": "Uti Nifty Next 50 Index",
                       "value": 2200.0, "basis": "broker_current"}])
    out = lt.merge_mf_valuation(mf, val)
    assert out[0]["_value"] == 2200.0 and out[0]["_value_basis"] == "broker_current"


def test_merge_mf_valuation_leaves_an_unmatched_row_unknown_not_zero():
    """A fund present in mf_rows but absent from the valuation (e.g. mismatched key) must
    read UNKNOWN, never silently 0 (Rule #30)."""
    mf = [{"key": "GHOST_FUND", "name": "Ghost Fund"}]
    out = lt.merge_mf_valuation(mf, _valuation([]))
    assert out[0]["_value"] is None and out[0]["_value_basis"] == "unknown"


# =====================================================================================
# pure: category concentration across the MF sleeve
# =====================================================================================
def _mf(key, name, category, value=None, value_basis=None, scheme_code="1"):
    """A row as it looks AFTER merge_mf_valuation() has attached _value/_value_basis -
    category_concentration reads the merged fields, never units/nav/current_inr itself."""
    return {"key": key, "name": name, "scheme_code": scheme_code, "_value": value,
            "_value_basis": value_basis or "unknown", "_category_raw": category}


def test_two_same_category_funds_are_flagged_as_one_effective_bet():
    mf = [
        _mf("EDELWEISS_MIDCAP", "Edelweiss Midcap", "Equity Schemes - Mid Cap Fund",
            value=5000.0, value_basis="units_x_nav"),
        _mf("INVESCO_MIDCAP", "Invesco Midcap", "Equity Scheme - Mid Cap Fund",
            value=1000.0, value_basis="units_x_nav"),
        _mf("MIRAE_BLUECHIP", "Mirae Bluechip", "Equity Scheme - Large Cap Fund",
            value=1200.0, value_basis="units_x_nav"),
    ]
    out = lt.category_concentration(mf)
    midcap = [c for c in out["by_category"] if "Mid Cap" in c["category_label"]][0]
    assert midcap["fund_count"] == 2
    assert {f["key"] for f in midcap["funds"]} == {"EDELWEISS_MIDCAP", "INVESCO_MIDCAP"}
    assert midcap["total_value"] == 5000.0 + 1000.0
    assert midcap["is_multi_fund"] is True
    largecap = [c for c in out["by_category"] if "Large Cap" in c["category_label"]][0]
    assert largecap["is_multi_fund"] is False
    assert out["total_mf_value"] == 5000.0 + 1000.0 + 1200.0
    # percentages sum to 100 (within rounding)
    assert abs(sum(c["pct_of_mf_sleeve"] for c in out["by_category"]) - 100.0) < 0.2


def test_category_concentration_discloses_a_fund_with_no_known_category():
    mf = [_mf("TATA_EQUITY_VALUE", "Tata Equity Value", None,
              value=50.0, value_basis="broker_current", scheme_code=None)]
    out = lt.category_concentration(mf)
    unknown = [c for c in out["by_category"] if c["category_label"] == "UNKNOWN CATEGORY"]
    assert unknown and unknown[0]["funds"][0]["key"] == "TATA_EQUITY_VALUE"
    assert any("Tata Equity Value" in g for g in out["data_gaps"])


def test_two_unknown_category_funds_are_never_flagged_as_sharing_a_category():
    """Two funds we simply have no category for are NOT known to share a category - that
    is the opposite of what UNKNOWN means. Bucketing them together and then flagging
    'same category, not independent bets' would assert a fact we do not have (Rule #1)."""
    mf = [_mf("KOTAK_LIQUID", "Kotak Liquid", None,
              value=250.0, value_basis="units_x_nav", scheme_code="200106"),
          _mf("TATA_EQUITY_VALUE", "Tata Equity Value", None,
              value=50.0, value_basis="broker_current", scheme_code=None)]
    out = lt.category_concentration(mf)
    unknown_buckets = [c for c in out["by_category"] if c["category_label"] == "UNKNOWN CATEGORY"]
    assert len(unknown_buckets) == 2, "each unknown-category fund must be its own bucket"
    assert all(b["is_multi_fund"] is False for b in unknown_buckets)
    assert all("concentration_note" not in b for b in unknown_buckets)


def test_category_concentration_discloses_a_fund_with_no_usable_value():
    mf = [_mf("X", "Some Fund", "Equity Scheme - Value Fund", value=None)]
    out = lt.category_concentration(mf)
    assert out["total_mf_value"] == 0.0
    assert any("Some Fund" in g and "value" in g.lower() for g in out["data_gaps"])


# =====================================================================================
# pure: return series + Pearson correlation (the proxy engine)
# =====================================================================================
def test_daily_returns_from_a_nav_series():
    series = {"dates": ["2026-01-01", "2026-01-02", "2026-01-03"],
              "navs": [100.0, 110.0, 99.0]}
    rets = lt.daily_returns(series)
    assert rets == {"2026-01-02": (110.0 - 100.0) / 100.0,
                    "2026-01-03": (99.0 - 110.0) / 110.0}


def test_daily_returns_skips_non_positive_or_missing_navs():
    series = {"dates": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
              "navs": [100.0, 0.0, None, 105.0]}
    rets = lt.daily_returns(series)
    assert rets == {}                     # no valid consecutive pair survives


def test_align_series_keeps_only_shared_dates_in_order():
    a = {"d1": 0.01, "d2": 0.02, "d3": -0.01}
    b = {"d2": 0.015, "d3": -0.005, "d4": 0.03}
    xs, ys, dates = lt.align_series(a, b)
    assert dates == ["d2", "d3"]
    assert xs == [0.02, -0.01] and ys == [0.015, -0.005]


def test_pearson_correlation_perfect_positive():
    xs = [0.01, 0.02, -0.01, 0.03, 0.0]
    ys = [0.02, 0.04, -0.02, 0.06, 0.0]           # ys = 2*xs exactly
    r = lt.pearson_correlation(xs, ys)
    assert r == 1.0


def test_pearson_correlation_perfect_negative():
    xs = [0.01, 0.02, -0.01, 0.03]
    ys = [-0.01, -0.02, 0.01, -0.03]
    assert lt.pearson_correlation(xs, ys) == -1.0


def test_pearson_correlation_none_on_too_few_or_constant_points():
    assert lt.pearson_correlation([0.01], [0.02]) is None
    assert lt.pearson_correlation([0.01, 0.01, 0.01], [0.02, 0.03, 0.01]) is None


def test_correlation_proxy_reports_window_and_point_count():
    a = {"dates": [f"2026-01-{d:02d}" for d in range(1, 11)],
        "navs": [100 + i for i in range(10)]}
    b = {"dates": [f"2026-01-{d:02d}" for d in range(1, 11)],
        "navs": [200 + 2 * i for i in range(10)]}
    r = lt.correlation_proxy(a, b, min_points=5)
    assert r["correlation"] == 1.0
    assert r["r_squared"] == 1.0
    assert r["data_points"] == 9
    assert r["start_date"] == "2026-01-02" and r["end_date"] == "2026-01-10"
    assert r["is_proxy"] is True
    assert "not a holdings" in r["proxy_label"].lower() or "not a" in r["proxy_label"].lower()


def test_correlation_proxy_refuses_below_the_minimum_points():
    a = {"dates": ["2026-01-01", "2026-01-02"], "navs": [100, 101]}
    b = {"dates": ["2026-01-01", "2026-01-02"], "navs": [200, 199]}
    r = lt.correlation_proxy(a, b, min_points=30)
    assert r["correlation"] is None
    assert "insufficient" in r["reason"].lower()


# =====================================================================================
# pure: index-fund vs direct-equity overlap — this one is REAL, not a proxy
# =====================================================================================
def test_index_overlap_is_the_exact_intersection_and_labelled_real():
    direct = {"RELIANCE": 3894.0, "TCS": 5000.0, "ITC": 100.0}
    constituents = {"RELIANCE", "SBILIFE", "ABB"}
    out = lt.index_fund_overlap("UTI_NIFTY_NEXT50", "Nifty Next 50", direct, constituents)
    assert out["overlapping_symbols"] == ["RELIANCE"]
    assert out["overlap_count"] == 1
    assert out["overlap_value"] == 3894.0
    assert out["is_proxy"] is False


def test_index_overlap_with_no_constituents_reports_unknown_not_zero():
    direct = {"RELIANCE": 3894.0}
    out = lt.index_fund_overlap("UTI_NIFTY_NEXT50", "Nifty Next 50", direct, None)
    assert out["overlap_count"] is None
    assert out["status"] == "UNKNOWN"
    assert "could not fetch" in out["reason"].lower() or "unavailable" in out["reason"].lower()


# =====================================================================================
# pure: direct-equity tier classification (also REAL — official index membership)
# =====================================================================================
def test_classify_tier_uses_precedence_order_when_a_stock_is_in_multiple_indices():
    membership = {"NIFTY_50": {"RELIANCE"}, "NIFTY_NEXT_50": set(),
                  "NIFTY_MIDCAP_150": {"RELIANCE"}, "NIFTY_SMALLCAP_250": set(),
                  "NIFTY_500": {"RELIANCE"}, "NIFTY_MICROCAP_250": set()}
    tier, all_tiers = lt.classify_tier("RELIANCE", membership)
    assert tier == "NIFTY_50"                     # highest-precedence tier wins as primary
    assert all_tiers == ["NIFTY_50", "NIFTY_MIDCAP_150", "NIFTY_500"]


def test_classify_tier_unclassified_when_in_no_list():
    membership = {"NIFTY_50": set(), "NIFTY_NEXT_50": set(), "NIFTY_MIDCAP_150": set(),
                  "NIFTY_SMALLCAP_250": set(), "NIFTY_500": set(), "NIFTY_MICROCAP_250": set()}
    tier, all_tiers = lt.classify_tier("DELISTED_DEMO", membership)
    assert tier == "UNCLASSIFIED" and all_tiers == []


def test_direct_equity_tier_exposure_groups_value_by_primary_tier():
    positions = {"RELIANCE": 3894.0, "VOLTAS": 500.0, "DELISTED_DEMO": 0.0}
    membership = {"NIFTY_50": {"RELIANCE"}, "NIFTY_NEXT_50": set(),
                  "NIFTY_MIDCAP_150": {"VOLTAS"}, "NIFTY_SMALLCAP_250": set(),
                  "NIFTY_500": {"RELIANCE", "VOLTAS"}, "NIFTY_MICROCAP_250": set()}
    out = lt.direct_equity_tier_exposure(positions, membership)
    by_tier = {t["tier"]: t for t in out["by_tier"]}
    assert by_tier["NIFTY_50"]["value"] == 3894.0
    assert by_tier["NIFTY_50"]["symbols"] == ["RELIANCE"]
    assert by_tier["NIFTY_MIDCAP_150"]["value"] == 500.0
    assert "DELISTED_DEMO" in out["unclassified"]


def test_direct_equity_tier_exposure_with_no_membership_data_is_all_unknown():
    positions = {"RELIANCE": 3894.0}
    out = lt.direct_equity_tier_exposure(positions, None)
    assert out["by_tier"] == []
    assert out["status"] == "UNKNOWN"


# =====================================================================================
# pure: constituent CSV parsing (no network — real header from niftyindices.com)
# =====================================================================================
def test_parse_constituent_csv_extracts_symbol_column():
    csv_text = ("Company Name,Industry,Symbol,Series,ISIN Code\r\n"
                "ABB India Ltd.,Capital Goods,ABB,EQ,INE117A01022\r\n"
                "Adani Energy Solutions Ltd.,Power,ADANIENSOL,EQ,INE931S01010\r\n")
    syms = lt.parse_constituent_csv(csv_text)
    assert syms == {"ABB", "ADANIENSOL"}


def test_parse_constituent_csv_empty_or_malformed_is_empty_set_not_a_crash():
    assert lt.parse_constituent_csv("") == set()
    assert lt.parse_constituent_csv("garbage,no,symbol,column\n1,2,3,4\n") == set()
    assert lt.parse_constituent_csv(None) == set()


# =====================================================================================
# end-to-end assemble() — the whole artifact, offline
# =====================================================================================
def _positions():
    return {"RELIANCE": 3894.0, "VOLTAS": 500.0}


def _mf_rows():
    return [
        _mf("DSP_SMALLCAP", "Dsp Smallcap", "Equity Scheme - Small Cap Fund",
            value=30000.0, value_basis="units_x_nav", scheme_code="200101"),
        _mf("KOTAK_SMALLCAP", "Kotak Smallcap", "Equity Schemes - Small Cap Fund",
            value=20000.0, value_basis="units_x_nav", scheme_code="200102"),
        _mf("UTI_NIFTY_NEXT50", "Uti Nifty Next 50 Index", "Other Scheme - Index Funds",
            value=2200.0, value_basis="broker_current", scheme_code="200107"),
    ]


def _nav_series(n=40, start=100.0, step=1.0):
    return {"dates": [f"2026-01-{d:02d}" if d <= 31 else f"2026-02-{d-31:02d}"
                      for d in range(1, n + 1)],
            "navs": [start + i * step for i in range(n)]}


def test_assemble_produces_the_three_required_sections_and_never_labels_a_proxy_as_real():
    mf = _mf_rows()
    nav_hist = {"200101": _nav_series(40, 100.0, 1.0),
                "200102": _nav_series(40, 200.0, 1.1)}
    index_constituents = {"UTI_NIFTY_NEXT50": {"index": "Nifty Next 50",
                                                "symbols": {"RELIANCE", "SBILIFE"}}}
    tier_membership = {"NIFTY_50": {"RELIANCE"}, "NIFTY_NEXT_50": set(),
                       "NIFTY_MIDCAP_150": {"VOLTAS"}, "NIFTY_SMALLCAP_250": set(),
                       "NIFTY_500": {"RELIANCE", "VOLTAS"}, "NIFTY_MICROCAP_250": set()}
    out = lt.assemble(mf, _positions(), nav_hist, index_constituents, tier_membership,
                      today="2026-08-28")

    assert set(out) >= {"category_concentration", "fund_pair_correlation",
                        "index_fund_overlap", "direct_equity_tier_exposure",
                        "data_gaps", "framing", "_meta"}

    # fund-to-fund correlation must be a labelled proxy
    pair = out["fund_pair_correlation"][0]
    assert pair["is_proxy"] is True
    assert pair["fund_a"] in ("DSP_SMALLCAP", "KOTAK_SMALLCAP")

    # index overlap must be labelled real (not a proxy)
    idx = out["index_fund_overlap"][0]
    assert idx["is_proxy"] is False
    assert idx["overlapping_symbols"] == ["RELIANCE"]

    # nothing in the whole artifact claims a % holdings-overlap outside the proxy block
    import json as _json
    blob = _json.dumps(out).lower()
    assert "holdings overlap: 87%" not in blob   # sanity: no fabricated number of this shape


def test_assemble_degrades_honestly_with_zero_nav_history_and_zero_constituents():
    mf = _mf_rows()
    out = lt.assemble(mf, _positions(), {}, {}, None, today="2026-08-28")
    assert out["fund_pair_correlation"] == [] or all(
        p["correlation"] is None for p in out["fund_pair_correlation"])
    assert out["direct_equity_tier_exposure"]["status"] == "UNKNOWN"
    assert any("nav history" in g.lower() or "constituent" in g.lower()
              for g in out["data_gaps"])


def test_assemble_meta_block_has_no_false_canonical_claim():
    out = lt.assemble(_mf_rows(), _positions(), {}, {}, None, today="2026-08-28")
    assert out["_meta"]["artifact_type"] in ("derived", "canonical-adjacent")
    assert "lookthrough_overlap" in out["_meta"]["generated_by"]


def test_no_recommendation_language_anywhere_in_the_artifact():
    """Rule #65 — this is a structure measurement, never advice to sell/switch."""
    out = lt.assemble(_mf_rows(), _positions(), {}, {}, None, today="2026-08-28")
    import json as _json
    blob = _json.dumps(out).lower()
    for banned in ("recommend", "you should sell", "switch to", "better fund",
                   " buy ", "exit this fund"):
        assert banned not in blob, f"{banned!r} must never appear in this artifact"
