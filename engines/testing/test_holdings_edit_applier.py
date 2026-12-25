"""Guard for mobile/tool/apply_edit_queue.py, the phone holdings-edit queue.

THE THING THIS LOCKS: holdings.json stays the ONE source of truth (Rule #66/#67). This
applier is the ONLY code path that can turn a phone-side edit request into a real change,
and it must never partially apply a batch, never guess which of several matching lots an
update/delete meant, and never touch holdings.json at all if anything in the batch is
malformed or ambiguous — refuse the WHOLE file, change nothing, say exactly why.

Hermetic throughout: every test passes its own tmp_path holdings file via
--holdings-file / the `path=` kwargs holdings_store already exposes. The real
holdings.json is never opened by this suite.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from mobile.tool import apply_edit_queue as applier  # noqa: E402
from shared import holdings_store as hs  # noqa: E402


# --------------------------------------------------------------------------- fixtures

def _write_holdings(path, lots):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"updated_at": "2026-01-01T00:00:00", "lots": lots}, f)


def _read_holdings(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _entry(op, symbol, **kw):
    e = {"op": op, "symbol": symbol, "reason": kw.pop("reason", "test")}
    e.update(kw)
    e.setdefault("broker", None)
    if op in ("add", "update"):
        e.setdefault("qty", 10)
        e.setdefault("buy_avg", 100.0)
        e.setdefault("buy_date", None)
    return e


def _queue_file(tmp_path, entries, name="queue.json"):
    p = tmp_path / name
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"app": "wealth_os", "schema_version": 1, "entries": entries}, f)
    return str(p)


# --------------------------------------------------------------------- pure apply_queue

def test_add_appends_a_new_validated_lot():
    lots = [{"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
             "buy_date": None, "gtt": None}]
    out, log = applier.apply_queue(
        [_entry("add", "RECLTD", qty=9, buy_avg=350.5, broker="Paytm")], lots)
    assert len(out) == 2
    new = next(l for l in out if l["symbol"] == "RECLTD")
    assert new["qty"] == 9 and new["buy_avg"] == 350.5 and new["broker"] == "Paytm"
    assert any("ADD" in line and "RECLTD" in line for line in log)


def test_update_replaces_qty_and_buy_avg_on_the_matching_lot_only():
    lots = [
        {"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
         "buy_date": "2026-01-01", "gtt": None},
        {"id": 2, "symbol": "RECLTD", "qty": 9, "buy_avg": 350.5, "broker": "Paytm",
         "buy_date": None, "gtt": None},
    ]
    out, _ = applier.apply_queue(
        [_entry("update", "RECLTD", qty=15, buy_avg=340.0)], lots)
    itc = next(l for l in out if l["symbol"] == "ITC")
    rec = next(l for l in out if l["symbol"] == "RECLTD")
    assert itc == lots[0]  # untouched
    assert rec["qty"] == 15 and rec["buy_avg"] == 340.0
    assert rec["id"] == 2  # same lot, not a new one


def test_update_with_buy_date_omitted_KEEPS_the_existing_buy_date():
    """Regression: the phone's JSON always carries the buy_date KEY, null when the owner
    left it blank on an update — that must mean 'leave it', not 'wipe it'."""
    lots = [{"id": 1, "symbol": "RECLTD", "qty": 9, "buy_avg": 350.5, "broker": "Paytm",
             "buy_date": "2026-05-21", "gtt": None}]
    out, _ = applier.apply_queue(
        [_entry("update", "RECLTD", qty=20, buy_avg=340.0, buy_date=None)], lots)
    assert out[0]["buy_date"] == "2026-05-21"


def test_delete_removes_exactly_the_matching_lot():
    lots = [
        {"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
         "buy_date": None, "gtt": None},
        {"id": 2, "symbol": "RECLTD", "qty": 9, "buy_avg": 350.5, "broker": "Paytm",
         "buy_date": None, "gtt": None},
    ]
    out, log = applier.apply_queue([_entry("delete", "RECLTD")], lots)
    assert len(out) == 1 and out[0]["symbol"] == "ITC"
    assert any("DELETE" in line and "RECLTD" in line for line in log)


def test_update_or_delete_with_zero_matches_is_refused():
    lots = [{"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
             "buy_date": None, "gtt": None}]
    with pytest.raises(applier.QueueApplyError, match="no matching lot"):
        applier.apply_queue([_entry("update", "GHOSTSTOCK", qty=1, buy_avg=1)], lots)
    with pytest.raises(applier.QueueApplyError, match="no matching lot"):
        applier.apply_queue([_entry("delete", "GHOSTSTOCK")], lots)


def test_update_or_delete_with_multiple_matches_and_no_broker_is_refused_and_lists_candidates():
    lots = [
        {"id": 1, "symbol": "RECLTD", "qty": 5, "buy_avg": 300.0, "broker": "Paytm",
         "buy_date": None, "gtt": None},
        {"id": 2, "symbol": "RECLTD", "qty": 9, "buy_avg": 350.5, "broker": "Groww",
         "buy_date": None, "gtt": None},
    ]
    with pytest.raises(applier.QueueApplyError, match="2 lots match"):
        applier.apply_queue([_entry("delete", "RECLTD")], lots)


def test_multiple_matches_but_broker_disambiguates_applies_to_the_right_one():
    lots = [
        {"id": 1, "symbol": "RECLTD", "qty": 5, "buy_avg": 300.0, "broker": "Paytm",
         "buy_date": None, "gtt": None},
        {"id": 2, "symbol": "RECLTD", "qty": 9, "buy_avg": 350.5, "broker": "Groww",
         "buy_date": None, "gtt": None},
    ]
    out, _ = applier.apply_queue(
        [_entry("delete", "RECLTD", broker="groww")], lots)  # case-insensitive
    assert len(out) == 1 and out[0]["id"] == 1 and out[0]["broker"] == "Paytm"


def test_a_malformed_entry_refuses_the_WHOLE_batch_not_just_itself():
    lots = [{"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
             "buy_date": None, "gtt": None}]
    entries = [
        _entry("add", "RECLTD", qty=9, buy_avg=350.5),   # would succeed alone
        _entry("add", "GOODSTOCK", qty=-3, buy_avg=10),   # invalid: negative qty
    ]
    with pytest.raises(applier.QueueApplyError):
        applier.apply_queue(entries, lots)
    # apply_queue itself never mutates the caller's list in place, regardless
    assert lots == [{"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
                     "buy_date": None, "gtt": None}]


@pytest.mark.parametrize("bad_entry", [
    {"op": "add", "symbol": "X"},                                    # missing qty/buy_avg
    {"op": "add", "symbol": "", "qty": 1, "buy_avg": 1, "reason": "x"},  # empty symbol
    {"op": "delete", "symbol": "X", "reason": ""},                    # empty reason
    {"op": "sideways", "symbol": "X", "reason": "x"},                 # unknown op
    "not even a dict",
])
def test_structural_validation_rejects_malformed_shapes(bad_entry):
    with pytest.raises(applier.QueueApplyError):
        applier.apply_queue([bad_entry], [])


# --------------------------------------------------------------------- CLI / file-level

def test_cli_add_writes_holdings_json_once(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    _write_holdings(hpath, [])
    qpath = _queue_file(tmp_path, [_entry("add", "RECLTD", qty=9, buy_avg=350.5, broker="Paytm")])

    rc = applier.main([qpath, "--holdings-file", hpath])
    assert rc == 0
    saved = _read_holdings(hpath)
    assert len(saved["lots"]) == 1
    assert saved["lots"][0]["symbol"] == "RECLTD"


def test_cli_dry_run_prints_but_never_writes(tmp_path, capsys):
    hpath = str(tmp_path / "holdings.json")
    _write_holdings(hpath, [])
    qpath = _queue_file(tmp_path, [_entry("add", "RECLTD", qty=9, buy_avg=350.5)])
    before = open(hpath, encoding="utf-8").read()

    rc = applier.main([qpath, "--holdings-file", hpath, "--dry-run"])
    assert rc == 0
    after = open(hpath, encoding="utf-8").read()
    assert before == after, "holdings.json must be byte-identical after --dry-run"
    out = capsys.readouterr().out
    assert "ADD" in out and "RECLTD" in out and "NOT written" in out


def test_cli_refuses_and_leaves_the_file_untouched_on_a_malformed_entry(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    original_lots = [{"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0,
                      "broker": "Paytm", "buy_date": None, "gtt": None}]
    _write_holdings(hpath, original_lots)
    before = open(hpath, encoding="utf-8").read()
    qpath = _queue_file(tmp_path, [_entry("add", "BADSTOCK", qty=-1, buy_avg=10)])

    rc = applier.main([qpath, "--holdings-file", hpath])
    assert rc != 0
    after = open(hpath, encoding="utf-8").read()
    assert before == after


def test_cli_refuses_on_a_corrupt_holdings_file_rather_than_overwriting_it(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    with open(hpath, "w", encoding="utf-8") as f:
        f.write("{ this is not valid json at all")
    before = open(hpath, encoding="utf-8").read()
    qpath = _queue_file(tmp_path, [_entry("add", "RECLTD", qty=9, buy_avg=350.5)])

    rc = applier.main([qpath, "--holdings-file", hpath])
    assert rc != 0
    after = open(hpath, encoding="utf-8").read()
    assert before == after, "a corrupt holdings.json must never be silently overwritten"


def test_cli_empty_queue_is_a_no_op_and_succeeds(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    _write_holdings(hpath, [])
    before = open(hpath, encoding="utf-8").read()
    qpath = _queue_file(tmp_path, [])

    rc = applier.main([qpath, "--holdings-file", hpath])
    assert rc == 0
    assert open(hpath, encoding="utf-8").read() == before


def test_cli_applies_add_update_delete_together_atomically_in_one_shot(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    _write_holdings(hpath, [
        {"id": 1, "symbol": "ITC", "qty": 5, "buy_avg": 400.0, "broker": "Paytm",
         "buy_date": None, "gtt": None},
        {"id": 2, "symbol": "KOTAKBANK", "qty": 4, "buy_avg": 1500.0, "broker": "Groww",
         "buy_date": None, "gtt": None},
    ])
    entries = [
        _entry("add", "RECLTD", qty=9, buy_avg=350.5, broker="Paytm"),
        _entry("update", "ITC", qty=8, buy_avg=410.0),
        _entry("delete", "KOTAKBANK"),
    ]
    qpath = _queue_file(tmp_path, entries)

    rc = applier.main([qpath, "--holdings-file", hpath])
    assert rc == 0
    saved = _read_holdings(hpath)
    by_symbol = {l["symbol"]: l for l in saved["lots"]}
    assert set(by_symbol) == {"ITC", "RECLTD"}
    assert by_symbol["ITC"]["qty"] == 8 and by_symbol["ITC"]["buy_avg"] == 410.0
    assert by_symbol["RECLTD"]["qty"] == 9


def test_cli_missing_queue_file_is_refused_cleanly(tmp_path):
    hpath = str(tmp_path / "holdings.json")
    _write_holdings(hpath, [])
    rc = applier.main([str(tmp_path / "does_not_exist.json"), "--holdings-file", hpath])
    assert rc != 0
