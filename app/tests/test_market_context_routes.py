"""
Task #3 guard — the /valuation /seasonality /scorecard routes are now PURE READERS of the
cron-built cache artifacts (outputs/cache/*.json), with graceful fallback to None (the templates
render a "not available yet" state). No request-time yfinance/nsepython fetch.
"""
import pytest

from app.routes import ROOT_DIR, _read_market_cache


def test_read_market_cache_missing_returns_none():
    # graceful fallback: an absent artifact yields None (page degrades, never crashes/computes)
    assert _read_market_cache("definitely_absent_market_cache_zzz.json") is None


def test_read_market_cache_existing_is_parsed_dict():
    if not (ROOT_DIR / "outputs" / "cache" / "valuation.json").exists():
        # Cron-generated cache artifact, not part of this repository — skip, don't fail.
        pytest.skip("requires generated artifact outputs/cache/valuation.json — "
                    "run the daily engines/cron first")
    # valuation.json is a committed cache artifact -> read returns the parsed dict as-is
    d = _read_market_cache("valuation.json")
    assert isinstance(d, dict)
    assert "generated" in d


def test_read_market_cache_never_raises_on_bad_json(tmp_path, monkeypatch):
    # even an unparseable artifact degrades to None (never a 500)
    import app.routes as routes
    bad = routes.ROOT_DIR / "outputs" / "cache" / "_bad_market_cache_test.json"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("{ not json", encoding="utf-8")
    try:
        assert _read_market_cache("_bad_market_cache_test.json") is None
    finally:
        bad.unlink(missing_ok=True)
