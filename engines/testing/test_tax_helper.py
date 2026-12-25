"""
TEST TAX HELPER — LTCG/STCG timing math for Indian listed equity (Rule #18).
Built: 15 Jun 2026.

Protects (100% network-free, deterministic):
  1. fy_of / fy_bounds — Indian April-March financial year.
  2. add_one_year — leap-year 29-Feb -> 28-Feb safety.
  3. ltcg_first_date / is_long_term / days_to_ltcg — the "> 12 months" boundary
     (the exact day a lot flips short->long), incl. the off-by-one at the boundary.
  4. classify_lot — term + gain + tax-if-sold + tax-saved-by-waiting; missing
     buy_date is reported, never guessed (Rule #30).
  5. summarize — Rs 1.25L/FY exemption applied at the AGGREGATE level, headroom,
     and the soonest-to-qualify ordering.

Run: python -m pytest engines/testing/test_tax_helper.py -q
"""
import os
import sys
from datetime import date

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from shared import tax_helper as tx


# ----------------------------------------------------------------- financial year
def test_fy_of():
    assert tx.fy_of("2026-06-15") == "2026-27"
    assert tx.fy_of("2026-03-31") == "2025-26"   # March -> previous FY
    assert tx.fy_of("2026-04-01") == "2026-27"   # April -> new FY
    assert tx.fy_of(date(2027, 1, 10)) == "2026-27"


def test_fy_bounds():
    s, e = tx.fy_bounds("2026-27")
    assert s == date(2026, 4, 1) and e == date(2027, 3, 31)


# ----------------------------------------------------------------- year math
def test_add_one_year_normal_and_leap():
    assert tx.add_one_year(date(2025, 6, 15)) == date(2026, 6, 15)
    # 29-Feb-2024 (leap) + 1yr -> 28-Feb-2025 (2025 not leap)
    assert tx.add_one_year(date(2024, 2, 29)) == date(2025, 2, 28)


# ----------------------------------------------------------------- LTCG boundary
def test_ltcg_first_date_is_day_after_12_months():
    # bought 15-Jun-2025: 12 months complete 15-Jun-2026; LONG from 16-Jun-2026
    assert tx.ltcg_first_date(date(2025, 6, 15)) == date(2026, 6, 16)


def test_is_long_term_boundary():
    buy = date(2025, 6, 15)
    assert tx.is_long_term(buy, date(2026, 6, 15)) is False   # exactly 12 mo = still short
    assert tx.is_long_term(buy, date(2026, 6, 16)) is True    # +1 day = long
    assert tx.is_long_term(buy, date(2026, 6, 14)) is False


def test_days_to_ltcg():
    buy = date(2025, 6, 15)
    assert tx.days_to_ltcg(buy, date(2026, 6, 1)) == 15        # 16-Jun minus 1-Jun
    assert tx.days_to_ltcg(buy, date(2026, 6, 16)) == 0        # already long
    assert tx.days_to_ltcg(buy, date(2027, 1, 1)) == 0


def test_holding_days():
    assert tx.holding_days(date(2026, 6, 1), date(2026, 6, 16)) == 15


# ----------------------------------------------------------------- tax estimates
def test_stcg_and_ltcg_tax():
    assert tx.stcg_tax(10000) == 2000.0          # 20%
    assert tx.stcg_tax(-500) == 0.0              # losses: no tax
    assert tx.ltcg_tax(10000) == 1250.0          # 12.5% on amount over exemption
    assert tx.ltcg_tax(-5) == 0.0


def test_classify_lot_short_with_gain_and_saving():
    lot = {"symbol": "SJVN", "qty": 10, "buy_avg": 300.0, "buy_date": "2025-12-15"}
    c = tx.classify_lot(lot, cmp=350.0, today=date(2026, 6, 15))
    assert c["term"] == "SHORT"
    assert c["gain"] == 500.0                    # (350-300)*10
    assert c["tax_if_sold_today"] == 100.0       # 20% STCG
    # saved by holding to LT = (20% - 12.5%) * 500 = 37.5
    assert c["tax_saved_if_held_to_lt"] == 37.5
    assert c["days_to_ltcg"] == tx.days_to_ltcg(date(2025, 12, 15), date(2026, 6, 15))


def test_classify_lot_long_term():
    lot = {"symbol": "ITC", "qty": 5, "buy_avg": 200.0, "buy_date": "2024-01-10"}
    c = tx.classify_lot(lot, cmp=300.0, today=date(2026, 6, 15))
    assert c["term"] == "LONG"
    assert c["gain"] == 500.0
    assert c["tax_saved_if_held_to_lt"] == 0.0   # already long
    assert c["days_to_ltcg"] == 0


def test_classify_lot_missing_date_is_reported_not_guessed():
    c = tx.classify_lot({"symbol": "X", "qty": 1, "buy_avg": 100}, cmp=120,
                        today=date(2026, 6, 15))
    assert c["has_date"] is False
    assert c["term"] is None and "missing" in c["note"]
    assert "gain" not in c                       # nothing computed without a date


def test_classify_lot_no_price_still_gives_timing():
    lot = {"symbol": "SJVN", "qty": 10, "buy_avg": 300.0, "buy_date": "2025-12-15"}
    c = tx.classify_lot(lot, cmp=None, today=date(2026, 6, 15))
    assert c["term"] == "SHORT" and c["days_to_ltcg"] > 0
    assert "gain" not in c                       # price-dependent fields absent


# ----------------------------------------------------------------- summarize
def test_summarize_applies_exemption_at_aggregate():
    today = date(2026, 6, 15)
    lots = [
        # LONG gains totalling 1.5L -> 25k over the 1.25L exemption -> taxable
        {"symbol": "A", "qty": 1, "buy_avg": 100, "buy_date": "2024-01-01"},
        {"symbol": "B", "qty": 1, "buy_avg": 100, "buy_date": "2024-01-01"},
        # SHORT gain
        {"symbol": "C", "qty": 1, "buy_avg": 100, "buy_date": "2026-03-01"},
        # missing date
        {"symbol": "D", "qty": 1, "buy_avg": 100},
    ]
    classified = [
        tx.classify_lot(lots[0], cmp=100100, today=today),   # +1,00,000 LONG
        tx.classify_lot(lots[1], cmp=50100, today=today),    # +50,000 LONG
        tx.classify_lot(lots[2], cmp=10100, today=today),    # +10,000 SHORT
        tx.classify_lot(lots[3], cmp=200, today=today),      # missing date
    ]
    s, waiting = tx.summarize(classified, today=today)
    assert s["long_term_gain"] == 150000.0
    assert s["ltcg_exemption_left"] == 0.0                   # 1.5L > 1.25L exemption
    assert s["ltcg_taxable_now"] == 25000.0                  # 1.5L - 1.25L
    assert s["ltcg_tax_now"] == 3125.0                       # 12.5% of 25k
    assert s["short_term_gain"] == 10000.0
    assert s["stcg_tax_if_all_sold"] == 2000.0
    assert s["n_missing_date"] == 1
    # the SHORT lot is the only one "waiting" to qualify
    assert [w["symbol"] for w in waiting] == ["C"]


def test_summarize_exemption_headroom_when_under():
    today = date(2026, 6, 15)
    classified = [tx.classify_lot(
        {"symbol": "A", "qty": 1, "buy_avg": 100, "buy_date": "2024-01-01"},
        cmp=40100, today=today)]                             # +40,000 LONG
    s, _ = tx.summarize(classified, today=today)
    assert s["long_term_gain"] == 40000.0
    assert s["ltcg_exemption_left"] == 85000.0               # 1.25L - 40k
    assert s["ltcg_taxable_now"] == 0.0 and s["ltcg_tax_now"] == 0.0
