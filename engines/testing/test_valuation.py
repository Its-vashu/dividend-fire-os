"""Unit tests for shared.valuation — pure math, no network."""
from datetime import date, timedelta

import numpy as np

from shared import valuation as val


def test_percentile_of_basic():
    hist = list(range(0, 101))  # 0..100
    assert val.percentile_of(50, hist) == 50.5  # 51 of 101 values <= 50
    assert val.percentile_of(0, hist) is not None
    assert val.percentile_of(100, hist) == 100.0  # richer-or-equal to all
    assert val.percentile_of(None, hist) is None
    assert val.percentile_of(50, []) is None


def test_zone_thresholds():
    assert val.zone(10) == "Cheap"
    assert val.zone(50) == "Fair"
    assert val.zone(90) == "Expensive"
    assert val.zone(25) == "Fair"   # boundary: not < 25
    assert val.zone(75) == "Fair"   # boundary: not > 75
    assert val.zone(None) == "Unknown"


def test_band_stats():
    s = val.band_stats([10, 20, 30, 40, 50])
    assert s["n"] == 5
    assert s["min"] == 10 and s["max"] == 50
    assert s["median"] == 30
    assert s["mean"] == 30
    empty = val.band_stats([])
    assert empty["n"] == 0 and empty["median"] is None


def test_reading_shape():
    hist = [15, 18, 20, 22, 25, 28]
    r = val.reading(28, hist)
    assert r["value"] == 28
    assert r["zone"] in ("Cheap", "Fair", "Expensive")
    assert r["percentile"] == 100.0  # 28 is the max -> richer-or-equal to all
    assert r["stats"]["n"] == 6


def test_forward_analysis_detects_weak_negative_link():
    """Construct data where HIGH starting P/E -> LOWER forward return, with noise.
    The analysis must surface a negative correlation and cheap>rich forward returns,
    WITHOUT pretending the link is perfect."""
    rng = np.random.default_rng(42)
    start = date(2010, 1, 1)
    dates, pes, prices = [], [], []
    price = 100.0
    for i in range(180):  # 15 years of monthly points
        d = start + timedelta(days=30 * i)
        pe = 15.0 + 10.0 * rng.random()        # P/E in 15..25
        dates.append(d)
        pes.append(pe)
        prices.append(price)
        # next month's growth is HIGHER when current P/E is LOW (mean-reversion) + noise
        monthly_growth = (22.0 - pe) * 0.004 + rng.normal(0, 0.02)
        price *= (1 + monthly_growth)

    res = val.pe_forward_analysis(dates, pes, prices, horizon_days=365 * 3)
    assert res["n"] >= 12
    assert res["corr"] is not None and res["corr"] < 0      # negative link
    assert len(res["buckets"]) == 3
    # cheap bucket should out-earn the expensive bucket over the forward window
    assert res["cheap_minus_rich"] is not None and res["cheap_minus_rich"] > 0
    assert res["horizon_years"] == 3.0


def test_forward_analysis_graceful_on_short_data():
    res = val.pe_forward_analysis([date(2020, 1, 1)], [20], [100], horizon_days=365)
    assert res["n"] == 0 and res["corr"] is None and res["buckets"] == []
