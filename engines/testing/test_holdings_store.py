"""
TEST HOLDINGS STORE — the clean editable lots store (keystone of the cockpit).
Built: 15 Jun 2026.

Protects (100% network-free, deterministic):
  1. CRUD core: add (fresh id + validation), update (id preserved), delete.
  2. Validation: rejects bad symbol/qty/buy_avg/buy_date — never stores junk.
  3. normalize_symbol: broker suffixes stripped, TMPV/TMCV fix, REC->RECLTD.
  4. as_holdings: same stock across lots/brokers aggregates share-weighted into
     the {symbol, shares, avg_price} shape the engines consume.
  5. Round-trip save/load is atomic + lossless (via tmp_path).

Run: python -m pytest engines/testing/test_holdings_store.py -q
"""
import os
import sys

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import pytest

from shared import holdings_store as hs


# ---------------------------------------------------------------- normalize
def test_normalize_symbol():
    assert hs.normalize_symbol("rec") == "RECLTD"
    assert hs.normalize_symbol("HINDALCO_GROWW") == "HINDALCO"
    assert hs.normalize_symbol("TATAMOTORS_PV") == "TMPV"
    assert hs.normalize_symbol("  coalindia ") == "COALINDIA"


# ---------------------------------------------------------------- add
def test_add_lot_assigns_fresh_id_and_validates():
    lots = []
    lots = hs.add_lot(lots, {"symbol": "rec", "qty": 20, "buy_avg": 350.5, "broker": "Paytm"})
    assert len(lots) == 1
    assert lots[0]["id"] == 1
    assert lots[0]["symbol"] == "RECLTD"   # normalized
    assert lots[0]["qty"] == 20 and lots[0]["buy_avg"] == 350.5
    assert lots[0]["buy_date"] is None
    assert lots[0]["gtt"] is None          # gtt optional, default None
    lots = hs.add_lot(lots, {"symbol": "ITC", "qty": 4, "buy_avg": 400.25})
    assert lots[1]["id"] == 2 and lots[1]["broker"] == "Unknown"


# ---------------------------------------------------------------- gtt
def test_parse_gtt():
    assert hs.parse_gtt("KEEP_GTT_100_NOTE") == 100.0
    assert hs.parse_gtt("HOLD_DIV_50_GTT_200") == 200.0
    assert hs.parse_gtt("KEEP_GTT_PENDING_3_4X") is None   # no number after GTT_
    assert hs.parse_gtt("KEEP") is None
    assert hs.parse_gtt(None) is None


def test_add_lot_with_gtt_and_rejects_junk_gtt():
    lots = hs.add_lot([], {"symbol": "TRENT", "qty": 1, "buy_avg": 3000, "gtt": "4500"})
    assert lots[0]["gtt"] == 4500.0
    # empty / zero gtt -> None (not an error); non-numeric -> error
    assert hs.add_lot([], {"symbol": "X", "qty": 1, "buy_avg": 1, "gtt": ""})[0]["gtt"] is None
    assert hs.add_lot([], {"symbol": "X", "qty": 1, "buy_avg": 1, "gtt": 0})[0]["gtt"] is None
    with pytest.raises(ValueError):
        hs.add_lot([], {"symbol": "X", "qty": 1, "buy_avg": 1, "gtt": "abc"})


def test_merge_gtt_from_config(tmp_path):
    cfg = tmp_path / "portfolio_config.json"
    cfg.write_text("""
    {"paytm_stocks_REAL": {
        "TRENT": {"qty": 1, "buy_avg": 3000, "category": "KEEP_GTT_4500"},
        "REC": {"qty": 20, "buy_avg": 350, "category": "HOLD_DIVIDEND"}
    }}
    """, encoding="utf-8")
    lots = [
        {"id": 1, "symbol": "TRENT", "qty": 1, "buy_avg": 3000, "broker": "Paytm",
         "buy_date": None, "gtt": None},
        {"id": 2, "symbol": "RECLTD", "qty": 20, "buy_avg": 350, "broker": "Paytm",
         "buy_date": "2026-05-21", "gtt": None},
    ]
    merged = hs.merge_gtt_from_config(lots, config_path=str(cfg))
    trent = [l for l in merged if l["symbol"] == "TRENT"][0]
    assert trent["gtt"] == 4500.0                 # backfilled
    rec = [l for l in merged if l["symbol"] == "RECLTD"][0]
    assert rec["gtt"] is None                     # no GTT in its note
    assert rec["buy_date"] == "2026-05-21"        # other fields untouched


def test_add_lot_rejects_junk():
    for bad in [{"symbol": "", "qty": 1, "buy_avg": 1},
                {"symbol": "X", "qty": 0, "buy_avg": 1},
                {"symbol": "X", "qty": 5, "buy_avg": -1},   # negative cost is junk
                {"symbol": "X", "qty": "ten", "buy_avg": 1},
                {"symbol": "X", "qty": 5, "buy_avg": 1, "buy_date": "not-a-date"}]:
        with pytest.raises(ValueError):
            hs.add_lot([], bad)


def test_free_bonus_shares_allowed_at_zero_cost():
    """Bonus/free shares (avg 0) are a real holding — accepted, and they DO count
    toward aggregated shares (value comes from the live price, not cost)."""
    lots = hs.add_lot([], {"symbol": "MARICO", "qty": 6, "buy_avg": 0, "broker": "Groww"})
    assert lots[0]["qty"] == 6 and lots[0]["buy_avg"] == 0
    agg = {h["symbol"]: h for h in hs.as_holdings(lots)}
    assert agg["MARICO"]["shares"] == 6 and agg["MARICO"]["avg_price"] == 0


def test_buy_date_accepted_and_trimmed():
    lots = hs.add_lot([], {"symbol": "ITC", "qty": 4, "buy_avg": 400.25,
                           "buy_date": "2026-05-21T00:00:00"})
    assert lots[0]["buy_date"] == "2026-05-21"


# ---------------------------------------------------------------- update / delete
def test_update_lot_preserves_id():
    lots = hs.add_lot([], {"symbol": "REC", "qty": 20, "buy_avg": 350.5})
    lots = hs.update_lot(lots, 1, {"qty": 17, "buy_date": "2026-05-22"})
    assert lots[0]["id"] == 1 and lots[0]["qty"] == 17
    assert lots[0]["buy_date"] == "2026-05-22"
    assert lots[0]["symbol"] == "RECLTD"   # unchanged fields stay valid


def test_update_missing_id_raises():
    with pytest.raises(ValueError):
        hs.update_lot([], 99, {"qty": 1})


def test_delete_lot():
    lots = hs.add_lot([], {"symbol": "REC", "qty": 20, "buy_avg": 350.5})
    lots = hs.add_lot(lots, {"symbol": "ITC", "qty": 4, "buy_avg": 200})
    lots = hs.delete_lot(lots, 1)
    assert [l["symbol"] for l in lots] == ["ITC"]
    with pytest.raises(ValueError):
        hs.delete_lot(lots, 1)   # already gone


# ---------------------------------------------------------------- aggregation
def test_as_holdings_aggregates_same_stock_across_lots():
    lots = [
        {"id": 1, "symbol": "HINDALCO", "qty": 30, "buy_avg": 110.0, "broker": "Paytm"},
        {"id": 2, "symbol": "HINDALCO_GROWW", "qty": 20, "buy_avg": 140.0, "broker": "Groww"},
        {"id": 3, "symbol": "REC", "qty": 20, "buy_avg": 350.5, "broker": "Paytm"},
    ]
    h = {x["symbol"]: x for x in hs.as_holdings(lots)}
    assert h["HINDALCO"]["shares"] == 50          # 30 + 20 aggregated
    # share-weighted avg: (30*110.0 + 20*140.0)/50
    assert abs(h["HINDALCO"]["avg_price"] - round((30*110.0 + 20*140.0)/50, 2)) < 0.01
    assert h["RECLTD"]["shares"] == 20             # normalized key
    assert set(h) == {"HINDALCO", "RECLTD"}


# ---------------------------------------------------------------- round-trip I/O
def test_save_load_roundtrip(tmp_path):
    p = str(tmp_path / "holdings.json")
    lots = hs.add_lot([], {"symbol": "REC", "qty": 20, "buy_avg": 350.5, "broker": "Paytm"})
    hs.save_lots(lots, path=p)
    back = hs.load_lots(path=p)
    assert back == lots
    assert hs.load(path=p)["updated_at"] is not None


def test_load_missing_file_is_empty(tmp_path):
    assert hs.load_lots(path=str(tmp_path / "nope.json")) == []


# ---------------------------------------------------------------- migration
def test_migrate_from_config(tmp_path):
    cfg = tmp_path / "portfolio_config.json"
    cfg.write_text("""
    {
      "paytm_stocks_REAL": {
        "_total": 1, "REC": {"qty": 20, "buy_avg": 350.5},
        "ITC": {"qty": 4, "buy_avg": 400.25}
      },
      "groww_stocks_REAL": {
        "HINDALCO_GROWW": {"qty": 20, "buy_avg": 140.0}
      },
      "mutual_funds_REAL": {"DSP_SMALLCAP": {"units": 100.0}},
      "TOTAL_PORTFOLIO_SUMMARY": {"total_invested": 100}
    }
    """, encoding="utf-8")
    lots = hs.migrate_from_config(config_path=str(cfg))
    syms = sorted(l["symbol"] for l in lots)
    assert syms == ["HINDALCO", "ITC", "RECLTD"]    # MFs + summary skipped
    rec = [l for l in lots if l["symbol"] == "RECLTD"][0]
    assert rec["qty"] == 20 and rec["broker"] == "Paytm" and rec["buy_date"] is None
    ts = [l for l in lots if l["symbol"] == "HINDALCO"][0]
    assert ts["broker"] == "Groww"
    # ids are unique + sequential
    assert sorted(l["id"] for l in lots) == [1, 2, 3]


# ---------------------------------------------------------------- staleness guard (Rule #66)
def test_staleness_fresh_after_save(tmp_path):
    p = str(tmp_path / "holdings.json")
    hs.save_lots(hs.add_lot([], {"symbol": "REC", "qty": 1, "buy_avg": 300}), path=p)
    s = hs.staleness(path=p)
    assert s["unknown"] is False and s["is_stale"] is False and s["age_days"] == 0


def test_staleness_unknown_when_missing(tmp_path):
    s = hs.staleness(path=str(tmp_path / "nope.json"))
    assert s["unknown"] is True and s["is_stale"] is False


def test_staleness_flags_old_timestamp(tmp_path):
    import json
    p = tmp_path / "holdings.json"
    p.write_text(json.dumps({"updated_at": "2020-01-01T00:00:00", "lots": []}), encoding="utf-8")
    s = hs.staleness(max_age_days=45, path=str(p))
    assert s["is_stale"] is True and s["age_days"] > 45


# ------------------------------------------------------------------ fail-closed writes
# A corrupt-but-PRESENT holdings.json must never be silently treated as empty and then
# overwritten -- that path destroyed every non-Paytm lot when
# `sync_paytm --apply` ran against a git-merge-conflicted file. The authority file (Rule #66)
# must fail CLOSED: refuse the overwrite, keep the bytes on disk for recovery.

def test_save_refuses_to_overwrite_a_corrupt_present_file(tmp_path):
    p = str(tmp_path / "holdings.json")
    open(p, "w", encoding="utf-8").write('{"lots": [ {"symbol": "REC"  <<<<< MERGE CONFLICT')
    before = open(p, encoding="utf-8").read()
    good = hs.add_lot([], {"symbol": "REC", "qty": 1, "buy_avg": 300})
    try:
        hs.save_lots(good, path=p)
        assert False, "save_lots must raise on a corrupt-but-present authority file"
    except hs.HoldingsCorruptError:
        pass
    assert open(p, encoding="utf-8").read() == before, "corrupt file must be left untouched"


def test_save_proceeds_when_file_absent(tmp_path):
    p = str(tmp_path / "holdings.json")           # does not exist yet -> first write is fine
    hs.save_lots(hs.add_lot([], {"symbol": "REC", "qty": 1, "buy_avg": 300}), path=p)
    assert len(hs.load_lots(path=p)) == 1


def test_save_proceeds_when_existing_file_is_valid_even_if_empty(tmp_path):
    p = str(tmp_path / "holdings.json")
    hs.save_lots([], path=p)                        # valid empty store
    hs.save_lots(hs.add_lot([], {"symbol": "REC", "qty": 1, "buy_avg": 300}), path=p)
    assert len(hs.load_lots(path=p)) == 1


def test_load_strict_raises_on_corrupt_but_returns_empty_on_absent(tmp_path):
    absent = str(tmp_path / "nope.json")
    assert hs.load_strict(path=absent)["lots"] == []          # absent is legitimately empty
    bad = str(tmp_path / "bad.json")
    open(bad, "w", encoding="utf-8").write("{not json")
    try:
        hs.load_strict(path=bad)
        assert False, "load_strict must raise on a corrupt present file"
    except hs.HoldingsCorruptError:
        pass
