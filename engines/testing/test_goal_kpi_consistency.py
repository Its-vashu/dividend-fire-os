"""
TEST CANONICAL GOAL KPI - Regression test for 12 Jun 2026 KPI divergence fix
Built: 12 Jun 2026

THE BUG THIS GUARDS AGAINST:
Two artifacts reported DIFFERENT unlabeled numbers for the same KPI
(monthly dividend progress toward Rs 25,000/month goal):
  - outputs/reports/goal_velocity.json  : Rs 416.67/mo
      = hardcoded CURRENT_ANNUAL_DIVIDEND Rs 5,000 "Rough estimate" / 12
  - outputs/reports/goal_progress.json  : Rs 900.00/mo
      = Rs 1,80,000 corpus x 6% TARGET yield / 12 (projection, not realized)
Neither was computed from actual holdings.

FIX: engines/execution/profit_to_dividend_pipeline.py now owns ONE canonical
calculation (compute_canonical_dividend_kpi) with explicit labeled keys:
  monthly_locked_realistic (real holdings x last-known annual DPS)
  monthly_projected        (+ paper recycle plans, Rule #57 paper-only)

Run: python engines/testing/test_goal_kpi_consistency.py (from repo root)
Also pytest-compatible. Works offline (yfinance failures fall back to
static estimates / unknown - tests assert structure + arithmetic only).
"""

import json
import os
import sys

import pytest

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Public-clone guard: these tests exercise the pipeline against the real (private)
# portfolio_config.json holdings store. This repository holds only the demo template
# (copied over the real filename, marked with an "EXAMPLE DATA" data_source), so skip
# (don't fail) when the real store is absent or only the demo data is present.
def _real_portfolio_config_present():
    path = os.path.join(BASE_DIR, "portfolio_config.json")
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return False
    return not str(cfg.get("data_source", "")).startswith("EXAMPLE DATA")


if not _real_portfolio_config_present():
    pytest.skip(
        "requires the real (private) portfolio_config.json holdings store — "
        "this repository holds demo data only",
        allow_module_level=True,
    )

# (12 Jun 2026: a CI-safety skip guard lived here while the pipeline still
# hardcoded its Windows INVESTMENT_DIR. The pipeline now derives the repo
# root from __file__, so it imports cleanly everywhere — guard removed.)
from engines.execution import profit_to_dividend_pipeline as P


def _store_holdings():
    holdings, _src = P.load_real_stock_holdings()
    if not holdings:
        pytest.skip("no holdings in this checkout")
    return holdings


def test_known_arithmetic_with_stubbed_dps():
    """qty x dps must sum exactly; monthly must equal annual/12.

    A4 (15-Jul-2026): quantities now come from the canonical holdings store, so the
    expected values are DERIVED from it rather than hardcoded from the retired
    portfolio_config.json: the two files had drifted apart, which is precisely the dual-source hazard
    A4 removed. This test asserts the ARITHMETIC, which must hold for any real portfolio.
    """
    holdings = _store_holdings()
    stub_dps = {"RECLTD": 17.50, "COALINDIA": 26.40, "POWERGRID": 9.00,
                "ITC": 14.50, "ONGC": 13.50}
    stub_dps = {s: d for s, d in stub_dps.items() if s in holdings}

    P._dps_cache.clear()
    for sym in holdings:
        tkr = P.ticker_for(sym)
        if tkr is None:
            continue
        P._dps_cache[tkr] = ((stub_dps[sym], "yfinance_ttm_365d") if sym in stub_dps
                             else (None, "unavailable"))
    try:
        kpi = P.compute_canonical_dividend_kpi(paper_div_locked_per_year=120.0)
    finally:
        P._dps_cache.clear()

    per = {h["ticker"]: h for h in kpi["per_holding"]}
    for sym, dps in stub_dps.items():
        row = per[P.ticker_for(sym)]
        assert row["qty"] == holdings[sym], row
        assert row["annual_dividend"] == round(holdings[sym] * dps, 2), row

    expected_annual = round(sum(h["annual_dividend"] for h in kpi["per_holding"]), 2)
    assert kpi["annual_dividend_locked"] == expected_annual, kpi["annual_dividend_locked"]
    assert kpi["monthly_locked_realistic"] == round(expected_annual / 12, 2)
    # Projected = realistic + paper 120/yr
    assert kpi["annual_projected"] == round(expected_annual + 120.0, 2)
    assert kpi["monthly_projected"] == round((expected_annual + 120.0) / 12, 2)


def test_unverified_dps_marked_not_fabricated():
    """yfinance down + no static estimate => Rs 0 + explicit unknown flag (never invented)."""
    holdings = _store_holdings()
    P._dps_cache.clear()
    for sym in holdings:
        tkr = P.ticker_for(sym)
        if tkr is not None:
            P._dps_cache[tkr] = (None, "unavailable")
    try:
        kpi = P.compute_canonical_dividend_kpi()
    finally:
        P._dps_cache.clear()

    for h in kpi["per_holding"]:
        if h["ticker"] in P.STATIC_DPS_ESTIMATES:
            assert h["dps_basis"] == "static_estimate", h
            assert h["dps_as_of"] == P.STATIC_DPS_AS_OF, h
        else:
            assert h["dps_basis"] == "unknown_dps_counted_as_zero", h
            assert h["annual_div_per_share"] == 0.0, h

    # Symbols that cannot be priced at all (delisted/demerged) are EXCLUDED and named,
    # never silently valued (Rule #30).
    excluded = set(kpi["excluded"]["unknown_dps_symbols"])
    unpriceable_held = P.UNPRICEABLE_SYMBOLS & set(holdings)
    assert unpriceable_held <= excluded, f"unpriceable not reported: {unpriceable_held - excluded}"


def test_real_portfolio_holdings_loaded():
    """A4: holdings come from the canonical store (holdings.json), aggregated per symbol."""
    holdings, as_of = P.load_real_stock_holdings()
    if not holdings:
        pytest.skip("no holdings in this checkout")

    from shared import holdings_store as hs
    expected = {}
    for h in hs.as_holdings(hs.load_lots()):
        qty = int(h.get("shares") or 0)
        if qty > 0:
            expected[h["symbol"]] = expected.get(h["symbol"], 0) + qty

    assert holdings == expected, "pipeline must mirror the canonical store exactly"
    assert "holdings.json" in as_of, as_of
    # Mutual funds (unit-based) must NOT leak in as equity qty holdings
    assert not any(s.startswith(("DSP_", "KOTAK_", "INVESCO_", "EDELWEISS_", "MIRAE_"))
                   for s in holdings), holdings


def test_status_file_has_labeled_kpis_only():
    """Written artifact must carry labeled KPIs, no ambiguous legacy keys."""
    status_path = os.path.join(BASE_DIR, "profit_to_dividend_status.json")
    if not os.path.exists(status_path):
        # Generated artifact, not part of this repository — skip, don't fail.
        pytest.skip("requires generated artifact profit_to_dividend_status.json — "
                    "run profit_to_dividend_pipeline.py first")
    assert os.path.exists(status_path), "run profit_to_dividend_pipeline.py first"
    with open(status_path, "r", encoding="utf-8") as f:
        status = json.load(f)

    gk = status["goal_kpis"]
    for key in ("monthly_locked_realistic", "monthly_projected",
                "progress_pct_realistic", "progress_pct_projected", "note"):
        assert key in gk, f"goal_kpis missing {key}"
    # Old unlabeled keys must be gone (an unlabelled KPI is ambiguous)
    assert "current_per_month" not in gk
    assert "goal_progress" not in status
    assert "projected_monthly_dividend" not in status.get("totals", {})

    # Internal consistency: status == canonical section, monthly == annual/12
    kpi = status["canonical_dividend_kpi"]
    assert gk["monthly_locked_realistic"] == kpi["monthly_locked_realistic"]
    assert gk["monthly_projected"] == kpi["monthly_projected"]
    assert kpi["monthly_locked_realistic"] == round(kpi["annual_dividend_locked"] / 12, 2)
    assert kpi["annual_dividend_locked"] == round(
        sum(h["annual_dividend"] for h in kpi["per_holding"]), 2)
    assert gk["monthly_projected"] >= gk["monthly_locked_realistic"]
    # Every per-holding DPS must declare its source basis (Rule #29/#30)
    for h in kpi["per_holding"]:
        assert h["dps_basis"] in (
            "yfinance_ttm_365d", "yfinance_no_dividend_history",
            "static_estimate", "unknown_dps_counted_as_zero"), h
    # Reconciliation of the two old divergent figures must be documented
    rec = kpi["reconciliation_12jun2026_audit"]
    assert "416" in rec["goal_velocity_json_416_67"]
    assert "850" in rec["goal_progress_json_850"]


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith('test_') and callable(fn)]
    failed = 0
    print("=" * 60)
    print("CANONICAL GOAL KPI CONSISTENCY TESTS")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
    print("-" * 60)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
