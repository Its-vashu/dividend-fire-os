"""Network-free tests for engines/scanning/dividend_growth.py (pure CAGR / YoC-progression math)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.scanning.dividend_growth import (
    complete_year_divs, dividend_cagr, yoc_progression, classify_grower,
)

# COALINDIA-like: rising dividends, 2026 partial
DIVS = {2021: 17.5, 2022: 23.0, 2023: 24.5, 2024: 26.0, 2025: 26.5, 2026: 5.5}


def test_partial_current_year_excluded():
    cy = complete_year_divs(DIVS, 2026)
    assert 2026 not in cy and cy[2025] == 26.5


def test_cagr_uses_complete_years():
    cagr, fy, ly, span = dividend_cagr(DIVS, 2026)
    # (26.5/17.5)^(1/4)-1 ~ +10.9%
    assert fy == 2021 and ly == 2025 and span == 4
    assert 10.0 <= cagr <= 11.5


def test_cagr_none_when_insufficient():
    assert dividend_cagr({2025: 10.0, 2026: 3.0}, 2026)[0] is None   # only 1 complete year
    assert dividend_cagr({}, 2026)[0] is None


def test_cagr_negative_for_shrinking():
    cagr, *_ = dividend_cagr({2021: 30.0, 2022: 25.0, 2023: 20.0, 2024: 15.0, 2025: 12.0}, 2026)
    assert cagr < 0


def test_yoc_progression():
    prog = yoc_progression(DIVS, buy_avg=250.0, current_year=2026, n=3)
    assert [p["year"] for p in prog] == [2023, 2024, 2025]
    # 2025: 26.5/250*100 = 10.6%
    assert abs(prog[-1]["yoc_pct"] - 10.6) < 0.05


def test_yoc_progression_no_buy_avg():
    prog = yoc_progression(DIVS, buy_avg=0, current_year=2026, n=2)
    assert prog[-1]["yoc_pct"] is None


def test_classify():
    assert classify_grower(10.0) == "GROWING"
    assert classify_grower(0.0) == "FLAT"
    assert classify_grower(-20.7) == "SHRINKING"
    assert classify_grower(None) == "UNKNOWN"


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
