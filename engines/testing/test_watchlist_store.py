"""
TEST WATCHLIST STORE — persisted dip-targets + at-target check + funnel seed.
Built: 15 Jun 2026.

Protects (100% network-free, deterministic):
  1. CRUD: add (fresh id, validation, de-dupe-by-symbol updates target),
     update, delete.
  2. at_or_below_target: fires ONLY when cmp <= target; missing price never
     fires (Rule #30); sorted deepest-below-target first.
  3. with_status: cmp + distance-to-target + at_target flag, at-target sorted first.
  4. seed_from_conviction: adds WAIT_FOR_DIP names not already watched, using the
     engine entry as target; leaves the user's existing targets untouched.

Run: python -m pytest engines/testing/test_watchlist_store.py -q
"""
import os
import sys

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import pytest

from shared import watchlist_store as ws


# ----------------------------------------------------------------- CRUD
def test_add_item_validates_and_ids():
    items = ws.add_item([], {"symbol": "rec", "target_price": 330, "note": "dip"})
    assert items[0]["id"] == 1 and items[0]["symbol"] == "RECLTD"
    assert items[0]["target_price"] == 330.0 and items[0]["note"] == "dip"
    items = ws.add_item(items, {"symbol": "COALINDIA", "target_price": 440})
    assert items[1]["id"] == 2


def test_add_item_rejects_junk():
    for bad in [{"symbol": "", "target_price": 10},
                {"symbol": "X", "target_price": 0},
                {"symbol": "X", "target_price": "abc"}]:
        with pytest.raises(ValueError):
            ws.add_item([], bad)


def test_add_same_symbol_updates_target_not_duplicate():
    items = ws.add_item([], {"symbol": "RECLTD", "target_price": 330})
    items = ws.add_item(items, {"symbol": "rec", "target_price": 325, "note": "lower"})
    assert len(items) == 1                      # de-duped
    assert items[0]["target_price"] == 325.0 and items[0]["note"] == "lower"


def test_update_and_delete():
    items = ws.add_item([], {"symbol": "REC", "target_price": 330})
    items = ws.update_item(items, 1, {"target_price": 320})
    assert items[0]["target_price"] == 320.0 and items[0]["id"] == 1
    items = ws.delete_item(items, 1)
    assert items == []
    with pytest.raises(ValueError):
        ws.update_item([], 9, {"target_price": 1})
    with pytest.raises(ValueError):
        ws.delete_item([], 9)


# ----------------------------------------------------------------- at-target
def test_at_or_below_target_fires_only_when_reached():
    items = [
        {"id": 1, "symbol": "RECLTD", "target_price": 330},
        {"id": 2, "symbol": "COALINDIA", "target_price": 440},
        {"id": 3, "symbol": "NOPRICE", "target_price": 100},
    ]
    prices = {"RECLTD": 325.0, "COALINDIA": 455.0}   # REC below, COAL above, NOPRICE missing
    hits = ws.at_or_below_target(items, prices)
    assert [h["symbol"] for h in hits] == ["RECLTD"]   # only REC fired
    assert hits[0]["cmp"] == 325.0
    assert hits[0]["pct_from_target"] < 0               # below target


def test_at_target_exact_boundary_fires():
    hits = ws.at_or_below_target([{"id": 1, "symbol": "REC", "target_price": 330}],
                                 {"RECLTD": 330.0})
    assert len(hits) == 1 and hits[0]["pct_from_target"] == 0.0


def test_missing_price_never_fires():
    assert ws.at_or_below_target([{"id": 1, "symbol": "X", "target_price": 100}], {}) == []


def test_with_status_flags_and_sorts():
    items = [
        {"id": 1, "symbol": "RECLTD", "target_price": 330},      # at target
        {"id": 2, "symbol": "COALINDIA", "target_price": 440},   # above target
        {"id": 3, "symbol": "GAIL", "target_price": 150},        # no price
    ]
    prices = {"RECLTD": 325.0, "COALINDIA": 460.0}
    rows = ws.with_status(items, prices)
    assert rows[0]["symbol"] == "RECLTD" and rows[0]["at_target"] is True   # at-target first
    coal = next(r for r in rows if r["symbol"] == "COALINDIA")
    assert coal["at_target"] is False and coal["dist_pct"] > 0
    gail = next(r for r in rows if r["symbol"] == "GAIL")
    assert gail["cmp"] is None and gail["at_target"] is False


# ----------------------------------------------------------------- funnel seed
def test_seed_from_conviction_adds_wait_for_dip_only():
    existing = [{"id": 1, "symbol": "RECLTD", "target_price": 300, "note": "mine"}]
    conviction = {"candidates": [
        {"symbol": "NTPC", "verdict": "WAIT_FOR_DIP", "action": {"entry": 350.0}},
        {"symbol": "COALINDIA", "verdict": "BUY", "action": {"entry": 440.0}},     # not WAIT
        {"symbol": "RECLTD", "verdict": "WAIT_FOR_DIP", "action": {"entry": 320.0}},  # already watched
    ]}
    out = ws.seed_from_conviction(existing, conviction)
    syms = {i["symbol"] for i in out}
    assert "NTPC" in syms                       # WAIT_FOR_DIP added
    assert "COALINDIA" not in syms              # BUY not added
    rec = [i for i in out if i["symbol"] == "RECLTD"][0]
    assert rec["target_price"] == 300 and rec["note"] == "mine"   # user's watch untouched
    ntpc = [i for i in out if i["symbol"] == "NTPC"][0]
    assert ntpc["target_price"] == 350.0 and "ranking page" in ntpc["note"]


def test_seed_handles_empty_or_missing():
    assert ws.seed_from_conviction([], {}) == []
    assert ws.seed_from_conviction([], {"candidates": []}) == []


# ----------------------------------------------------------------- buy_amount / qty
def test_buy_amount_optional_and_validated():
    assert ws.add_item([], {"symbol": "REC", "target_price": 330,
                            "buy_amount": "2000"})[0]["buy_amount"] == 2000.0
    assert ws.add_item([], {"symbol": "X", "target_price": 10})[0]["buy_amount"] is None
    # zero / blank -> None (not an error — "no budget set")
    assert ws.add_item([], {"symbol": "Y", "target_price": 10,
                            "buy_amount": 0})[0]["buy_amount"] is None
    assert ws.add_item([], {"symbol": "Z", "target_price": 10,
                            "buy_amount": ""})[0]["buy_amount"] is None
    with pytest.raises(ValueError):
        ws.add_item([], {"symbol": "W", "target_price": 10, "buy_amount": "abc"})


def test_suggested_qty_rounds_down():
    assert ws.suggested_qty(2000, 330) == 6        # 2000/330 = 6.06 -> 6 (never over budget)
    assert ws.suggested_qty(2000, 0) == 0          # no price
    assert ws.suggested_qty(None, 330) == 0        # no budget
    assert ws.suggested_qty(0, 330) == 0


def test_status_and_hit_carry_qty_and_value():
    items = [{"id": 1, "symbol": "RECLTD", "target_price": 330, "buy_amount": 2000}]
    r = ws.with_status(items, {"RECLTD": 325.0})[0]
    assert r["at_target"] is True
    assert r["suggested_qty"] == 6 and r["buy_value"] == round(6 * 325.0, 2)
    hit = ws.at_or_below_target(items, {"RECLTD": 320.0})[0]
    assert hit["suggested_qty"] == 6 and hit["buy_value"] == round(6 * 320.0, 2)


def test_add_same_symbol_updates_buy_amount_too():
    items = ws.add_item([], {"symbol": "RECLTD", "target_price": 330, "buy_amount": 1000})
    items = ws.add_item(items, {"symbol": "rec", "target_price": 325, "buy_amount": 3000})
    assert len(items) == 1 and items[0]["buy_amount"] == 3000.0


# ----------------------------------------------------------------- round-trip I/O
def test_save_load_roundtrip(tmp_path):
    p = str(tmp_path / "watchlist.json")
    items = ws.add_item([], {"symbol": "REC", "target_price": 330, "note": "dip-hold"})
    ws.save_items(items, path=p)
    assert ws.load_items(path=p) == items
    assert ws.load(path=p)["updated_at"] is not None
