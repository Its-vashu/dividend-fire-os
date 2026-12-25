"""Offline tests: multi-asset store (MF+US) + consolidated net worth."""
import pytest

from shared import assets_store as a
from shared import networth as nw


def test_mf_value_and_invested():
    store = {"mf": [
        {"id": 1, "units": 100, "nav": 200.0, "buy_nav": 150.0},
        {"id": 2, "units": 10, "nav": 50.0, "buy_nav": 40.0},
    ], "us": []}
    assert a.mf_value(store) == 100 * 200 + 10 * 50        # 20500
    assert a.mf_invested(store) == 100 * 150 + 10 * 40     # 15400


def test_us_value():
    store = {"mf": [], "us": [{"id": 1, "value_inr": 5000}]}
    assert a.us_value(store) == 5000


def test_add_update_delete_mf_with_validation():
    store = {"mf": [], "us": []}
    store = a.add_mf(store, {"key": "X", "name": "X Fund", "units": 5, "nav": 100, "plan": "regular"})
    assert len(store["mf"]) == 1 and store["mf"][0]["plan"] == "Regular"
    mid = store["mf"][0]["id"]
    store = a.update_mf(store, mid, {"nav": 120})
    assert store["mf"][0]["nav"] == 120
    store = a.delete_mf(store, mid)
    assert store["mf"] == []
    # bad inputs rejected
    for bad in ({"units": 0, "nav": 100}, {"units": 5, "nav": 0}):
        try:
            a.add_mf({"mf": [], "us": []}, bad)
            assert False, "should have raised"
        except ValueError:
            pass


def test_set_us_lump():
    store = a.set_us_lump({"mf": [], "us": []}, 5000)
    assert a.us_value(store) == 5000
    store = a.set_us_lump(store, 0)   # zero -> cleared
    assert store["us"] == []


def test_consolidated_networth_sums_all_sleeves(monkeypatch):
    monkeypatch.setattr(nw.hs, "load_lots", lambda path=None: [
        {"symbol": "ITC", "qty": 10, "buy_avg": 200.0},
        {"symbol": "REC", "qty": 5, "buy_avg": 300.0},
    ])
    # one priced, one missing -> missing falls back to cost (no understatement)
    monkeypatch.setattr(nw, "_equity_value", lambda: (10 * 250 + 5 * 300, 1, 2))
    monkeypatch.setattr(nw.a, "load", lambda path=None: {
        "mf": [{"units": 100, "nav": 200.0, "buy_nav": 150.0}], "us": [{"value_inr": 3000}]})
    res = nw.consolidated_networth()
    # equity 2500+1500=4000, mf 20000, us 3000 -> 27000
    assert res["total"] == 27000
    assert res["breakdown"]["mutual_funds"]["value"] == 20000
    assert res["breakdown"]["us_stocks"]["value"] == 3000
    assert abs(res["breakdown"]["equity"]["pct"] + res["breakdown"]["mutual_funds"]["pct"]
               + res["breakdown"]["us_stocks"]["pct"] - 100.0) < 0.5


# ------------------------------------------------------------- valuation provenance
# mf_value() must not rely on `units x nav` alone: a folio with an unknown unit count but a
# broker-reported rupee value still belongs in net worth. A folio with neither units nor a
# broker value must stay UNKNOWN and must never become 0, because a fabricated zero is an
# assertion nobody measured (Rule #30). Order of truth, identical to
# engines/strategy/mf_leak.py:
#     units x nav (computed)  ->  current_inr (broker-sourced)  ->  unknown

def test_broker_valued_folio_is_not_silently_valued_at_zero():
    """A folio with no unit count but a broker-reported value counts at that value."""
    store = {"mf": [{"key": "UTI", "name": "Uti Nifty Next 50",
                     "units": None, "nav": 14.25, "current_inr": 2200.0}], "us": []}
    assert a.mf_value(store) == 2200.0


def test_folio_with_neither_units_nor_broker_value_stays_unknown_never_zero():
    """THE Rule #30 guard: absence of evidence must not be published as a measured zero."""
    store = {"mf": [{"key": "INVESCO_LIQUID_REG", "name": "Invesco Liquid Fund",
                     "units": None, "nav": 2847.25, "current_inr": None}], "us": []}
    v = a.mf_valuation(store)
    row = v["rows"][0]
    assert row["value"] is None, "an unmeasured folio must be None, never 0.0"
    assert row["value_known"] is False
    assert row["basis"] == a.BASIS_UNKNOWN
    assert v["unknown_funds"] == ["Invesco Liquid Fund"]
    assert v["n_unknown"] == 1
    assert v["is_floor"] is True, "a total excluding a folio is a FLOOR, not the whole number"


def test_valuation_records_how_each_row_was_valued():
    """units-x-nav and a stored broker figure are NOT equal evidence -- keep them told apart."""
    store = {"mf": [
        {"key": "DSP", "name": "DSP Small Cap", "units": 10.0, "nav": 200.0},
        {"key": "UTI", "name": "Uti", "units": None, "nav": 14.25, "current_inr": 2200.0},
        {"key": "INVESCO", "name": "Invesco Liquid", "units": None, "nav": 2847.25},
    ], "us": []}
    v = a.mf_valuation(store)
    assert [r["basis"] for r in v["rows"]] == [
        a.BASIS_COMPUTED, a.BASIS_BROKER, a.BASIS_UNKNOWN]
    assert v["value"] == 2000.0 + 2200.0          # the unknown adds nothing...
    assert v["n_unknown"] == 1 and v["is_floor"]  # ...and says so


def test_unknown_folio_does_not_move_the_total_but_does_flag_it_as_a_floor():
    known = {"mf": [{"key": "DSP", "name": "DSP", "units": 10.0, "nav": 200.0}], "us": []}
    plus_unknown = {"mf": known["mf"] + [
        {"key": "INVESCO", "name": "Invesco Liquid", "units": None, "nav": 2847.25}], "us": []}
    assert a.mf_value(known) == a.mf_value(plus_unknown) == 2000.0
    assert a.mf_valuation(known)["is_floor"] is False
    assert a.mf_valuation(plus_unknown)["is_floor"] is True


def test_invested_uses_the_same_ladder_so_gains_are_not_inflated():
    """If value counts a broker folio but cost basis does not, the gain% is fiction."""
    store = {"mf": [{"key": "UTI", "name": "Uti", "units": None, "nav": 14.25,
                     "invested_inr": 2000.0, "current_inr": 2200.0}], "us": []}
    assert a.mf_value(store) == 2200.0
    assert a.mf_invested(store) == 2000.0


def test_no_folio_with_a_known_value_is_dropped_from_the_real_store():
    """Data-independent regression against the real assets.json: any folio carrying a
    broker value must reach the total, whatever the store happens to hold today."""
    store = a.load()
    if not store.get("mf"):
        pytest.skip("no assets.json in this checkout")
    rows = a.mf_valuation(store)["rows"]
    assert len(rows) == len(store["mf"])
    for row, src in zip(rows, store["mf"]):
        if src.get("units") is None and src.get("current_inr") is not None:
            assert row["value"] == float(src["current_inr"]), (
                f"{src.get('key')} has a broker value but was valued {row['value']}")


def test_assets_store_and_mf_leak_agree_on_which_folios_are_unknown():
    """Two modules deciding 'do we know this folio's size?' differently is how one number
    becomes two (Rule #67). mf_leak.py already refuses to size Invesco Liquid -- match it."""
    leak = pytest.importorskip("engines.strategy.mf_leak")
    store = {"mf": [
        {"key": "A", "name": "Computed", "units": 10.0, "nav": 200.0, "plan": "Direct"},
        {"key": "B", "name": "Broker", "units": None, "nav": 1.0, "current_inr": 2200.0,
         "plan": "Direct"},
        {"key": "C", "name": "Unknown", "units": None, "nav": 2847.25, "plan": "Regular"},
    ], "us": []}
    mine = [r["value_known"] for r in a.mf_valuation(store)["rows"]]
    theirs = [r["value_known"] for r in leak.analyze(store)["funds"]]
    assert sorted(mine) == sorted(theirs) == [False, True, True]


# ------------------------------------------------------------- net worth disclosure
def test_networth_publishes_the_excluded_folio_so_the_total_reads_as_a_floor(monkeypatch):
    """Rule #30/#67: a total that silently omits a folio is a lie by omission. The
    canonical artifact must SAY it is a floor and name what it left out."""
    monkeypatch.setattr(nw, "_equity_value", lambda: (4000.0, 1, 2))
    monkeypatch.setattr(nw.a, "load", lambda path=None: {"mf": [
        {"key": "DSP", "name": "DSP", "units": 10.0, "nav": 200.0},
        {"key": "UTI", "name": "Uti", "units": None, "nav": 1.0, "current_inr": 2200.0},
        {"key": "INVESCO", "name": "Invesco Liquid", "units": None, "nav": 2847.25},
    ], "us": [{"value_inr": 3000}]})
    res = nw.consolidated_networth()
    mfb = res["breakdown"]["mutual_funds"]
    assert mfb["value"] == 4200.0                     # 2000 computed + 2200 broker
    assert res["total"] == 4000.0 + 4200.0 + 3000.0
    assert res["is_floor"] is True
    assert mfb["value_unknown_count"] == 1
    assert mfb["value_unknown_funds"] == ["Invesco Liquid"]
    assert "Invesco Liquid" in res["excludes_note"]


def test_networth_is_not_flagged_as_a_floor_when_every_folio_is_valued(monkeypatch):
    """The disclosure must be earned by real missing data, not stamped on unconditionally."""
    monkeypatch.setattr(nw, "_equity_value", lambda: (4000.0, 2, 2))
    monkeypatch.setattr(nw.a, "load", lambda path=None: {
        "mf": [{"key": "DSP", "name": "DSP", "units": 10.0, "nav": 200.0}],
        "us": [{"value_inr": 3000}]})
    res = nw.consolidated_networth()
    assert res["is_floor"] is False
    assert res["breakdown"]["mutual_funds"]["value_unknown_funds"] == []
    assert res["excludes_note"] == ""
