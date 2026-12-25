"""Offline tests for the READ-ONLY Paytm sync reconcile logic (no network)."""
import engines.data.sync_paytm as sp
from shared import holdings_store as hs


def test_reconcile_classifies_new_mismatch_and_ignores_other_brokers(monkeypatch):
    monkeypatch.setattr(hs, "load_lots", lambda path=None: [
        {"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 290.0, "broker": "Paytm"},
        {"id": 2, "symbol": "RECLTD", "qty": 20, "buy_avg": 350.0, "broker": "Paytm"},
        {"id": 3, "symbol": "TATASTEEL", "qty": 30, "buy_avg": 110.0, "broker": "Groww"},
    ])
    broker = [
        {"symbol": "ITC", "qty": 5, "avg": 290.0},      # exact match
        {"symbol": "RECLTD", "qty": 25, "avg": 350.0},  # qty mismatch
        {"symbol": "ONGC", "qty": 5, "avg": 250.0},     # new at broker
    ]
    d = sp.reconcile(broker)
    assert [h["symbol"] for h in d["new"]] == ["ONGC"]
    assert [m["symbol"] for m in d["mismatches"]] == ["RECLTD"]
    # TATASTEEL is a Groww lot -> NOT compared against Paytm (so not "missing at broker")
    assert d["missing_at_broker"] == []
    assert d["local_count"] == 2  # only the 2 Paytm lots counted


def test_reconcile_flags_missing_at_broker(monkeypatch):
    monkeypatch.setattr(hs, "load_lots", lambda path=None: [
        {"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 290.0, "broker": "Paytm"},
    ])
    d = sp.reconcile([])  # broker returned nothing
    assert [h["symbol"] for h in d["missing_at_broker"]] == ["ITC"]
    assert d["new"] == []


def test_module_is_read_only():
    """Guard: no order/trade verbs in any endpoint (Rule #57)."""
    sp._assert_read_only()


def test_reconcile_aggregates_duplicate_normalized_symbols(monkeypatch):
    """Same stock on NSE + BSE arrives as two broker rows that normalize to one symbol.
    Last-wins would silently drop a lot's qty; they must be SUMMED."""
    monkeypatch.setattr(hs, "load_lots", lambda path=None: [])
    broker = [
        {"symbol": "RECLTD", "qty": 10, "avg": 300.0},
        {"symbol": "RECLTD", "qty": 7,  "avg": 320.0},   # second venue, same normalized symbol
    ]
    d = sp.reconcile(broker)
    recs = [h for h in d["new"] if h["symbol"] == "RECLTD"]
    assert len(recs) == 1, "must collapse to one aggregated row, not drop or duplicate"
    assert recs[0]["qty"] == 17, "quantities must be summed, never last-wins"
    # aggregated avg is the qty-weighted cost, not the last row's
    assert abs(recs[0]["avg"] - (10*300 + 7*320) / 17) < 0.01


def test_fetch_holdings_skips_non_finite_price(monkeypatch):
    """A NaN/Inf price in the Paytm feed must be dropped, never written (Rule #1/#30)."""
    class FakeResp:
        status_code = 200
        def json(self):
            return {"data": [
                {"nse_symbol": "REC", "quantity": 5, "cost_price": float("nan")},
                {"nse_symbol": "ITC", "quantity": 3, "cost_price": float("inf")},
                {"nse_symbol": "ONGC", "quantity": 2, "cost_price": 250.0},
            ]}
    import types
    fake_requests = types.SimpleNamespace(get=lambda *a, **k: FakeResp())
    monkeypatch.setitem(__import__("sys").modules, "requests", fake_requests)
    out = sp.fetch_holdings("tok")
    syms = {h["symbol"] for h in out}
    assert syms == {"ONGC"}, f"non-finite-priced rows must be skipped, got {syms}"
