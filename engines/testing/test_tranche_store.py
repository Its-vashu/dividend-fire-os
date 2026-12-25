"""Network-free unit tests for shared/tranche_store.py (CRUD + summary)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import tranche_store as ts


def test_add_and_id_increment():
    items = []
    items = ts.add_tranche(items, {"symbol": "nhpc", "qty": 20, "price": 85.0, "date": "2026-01-15", "note": "lead"})
    items = ts.add_tranche(items, {"symbol": "NHPC", "qty": 20, "price": 75.0})
    assert [t["id"] for t in items] == [1, 2]
    assert items[0]["symbol"] == "NHPC"        # normalized upper
    assert items[1]["date"] is None


def test_clean_rejects_bad():
    with pytest.raises(ValueError):
        ts.add_tranche([], {"symbol": "", "qty": 1, "price": 10})
    with pytest.raises(ValueError):
        ts.add_tranche([], {"symbol": "X", "qty": 0, "price": 10})
    with pytest.raises(ValueError):
        ts.add_tranche([], {"symbol": "X", "qty": 1, "price": 0})
    with pytest.raises(ValueError):
        ts.add_tranche([], {"symbol": "X", "qty": 1, "price": 10, "date": "15-01-2026"})


def test_delete():
    items = ts.add_tranche([], {"symbol": "NHPC", "qty": 1, "price": 85})
    items = ts.delete_tranche(items, 1)
    assert items == []
    with pytest.raises(ValueError):
        ts.delete_tranche(items, 99)


def test_summary_weighted_average_and_remaining():
    items = []
    items = ts.add_tranche(items, {"symbol": "NHPC", "qty": 20, "price": 85.0})    # 1700
    items = ts.add_tranche(items, {"symbol": "NHPC", "qty": 12, "price": 75.0})    # 900
    items = ts.add_tranche(items, {"symbol": "SJVN", "qty": 10, "price": 100.0})   # 1000
    s = ts.summary(items, fund=25000)
    assert s["total_deployed"] == pytest.approx(1700 + 900 + 1000)
    assert s["remaining"] == pytest.approx(25000 - (1700 + 900 + 1000))
    assert s["over_deployed"] is False
    nhpc = next(r for r in s["by_symbol"] if r["symbol"] == "NHPC")
    assert nhpc["qty"] == 32 and nhpc["legs"] == 2
    assert nhpc["avg_price"] == pytest.approx((1700 + 900) / 32, abs=0.01)   # 81.25


def test_summary_over_deploy_flag():
    items = ts.add_tranche([], {"symbol": "MARUTI", "qty": 3, "price": 13000})    # 39000 > 25000
    s = ts.summary(items, fund=25000)
    assert s["over_deployed"] is True and s["remaining"] < 0


def test_summary_empty():
    s = ts.summary([], fund=25000)
    assert s["total_deployed"] == 0 and s["remaining"] == 25000 and s["by_symbol"] == []


def test_roundtrip_save_load(tmp_path):
    p = str(tmp_path / "tr.json")
    items = ts.add_tranche([], {"symbol": "NHPC", "qty": 20, "price": 85.0})
    ts.save(items, fund=25000, path=p)
    assert ts.load_tranches(p)[0]["symbol"] == "NHPC"
    assert ts.get_fund(p) == 25000
