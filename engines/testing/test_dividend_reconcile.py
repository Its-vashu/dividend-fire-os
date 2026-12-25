"""
Offline tests for the ENTITLEMENT -> CASH reconciliation (the literal goal metric).

The goal is "Rs 25,000/month RECEIVED". Entitlements (declared dividends on shares
actually held on the ex-date) were tracked; the CASH landing was never checked. These
tests pin the one behaviour that matters for real money: the engine must never ASSUME.
Where the ledger is silent the answer is UNKNOWN - not "received", not "not received"
(Rule #1). Everything here is pure/offline: no network, no artifact writes.
"""
from datetime import date

import pytest

from engines.analysis import dividend_reconcile as dr
from shared import dividend_ledger as dl

TODAY = date(2026, 8, 27)


def _ev(symbol, ex_date, value, qty=1, amount=None, typ="ex_dividend"):
    return {"symbol": symbol, "qty": qty, "type": typ, "date": ex_date,
            "pay_date": None, "amount": amount if amount is not None else value / qty,
            "value": value, "status": "entitled", "source": "yfinance"}


def _entry(eid, symbol, pay_date, rs, ex_date=None):
    row = {"id": eid, "symbol": symbol, "pay_date": pay_date, "rs_received": rs, "note": ""}
    if ex_date:
        row["ex_date"] = ex_date
    return row


def _by_symbol(data):
    return {r["symbol"]: r for r in data["entitlements"]}


# ------------------------------------------------------------------ the 3 verdicts
def test_matched_ledger_entry_is_the_only_way_to_reach_received():
    """A receipt logged in the ledger inside the match window resolves the entitlement."""
    events = [_ev("RECLTD", "2026-06-14", 31.0, qty=20, amount=1.55)]
    entries = [_entry(1, "RECLTD", "2026-07-05", 31.0)]
    data = dr.assemble(events, entries, today=TODAY)
    row = _by_symbol(data)["RECLTD"]
    assert row["status"] == "RECEIVED"
    assert row["rs_received"] == 31.0
    assert row["matched_entry_id"] == 1
    assert data["summary"]["rs_received_confirmed"] == 31.0


def test_empty_ledger_past_pay_window_is_unknown_overdue_never_not_received():
    """Rule #1: silence in the ledger is UNKNOWN. It is a CHASE, not a verdict."""
    events = [_ev("BERGEPAINT", "2026-07-23", 46.0, qty=4, amount=11.5)]
    data = dr.assemble(events, [], today=TODAY)      # ledger empty
    row = _by_symbol(data)["BERGEPAINT"]
    assert row["status"] == "UNKNOWN_OVERDUE"
    assert row["rs_received"] is None                # NOT 0.0 - 0 would assert "nothing came"
    assert row["symbol"] in [c["symbol"] for c in data["chase_these"]]
    assert data["summary"]["rs_received_confirmed"] == 0.0
    assert data["summary"]["rs_unconfirmed"] == 46.0


def test_recent_ex_date_inside_pay_window_is_pending_not_chased():
    """Too early to chase: the cash legitimately has not landed yet."""
    events = [_ev("RECLTD", "2026-08-14", 31.0, qty=20, amount=1.55)]   # 13 days ago
    data = dr.assemble(events, [], today=TODAY)
    row = _by_symbol(data)["RECLTD"]
    assert row["status"] == "UNKNOWN_PENDING"
    assert data["chase_these"] == []


def test_future_ex_date_is_upcoming_and_not_counted_as_entitled():
    events = [_ev("NTPC", "2026-09-01", 21.0, qty=6, amount=3.5)]
    data = dr.assemble(events, [], today=TODAY)
    row = _by_symbol(data)["NTPC"]
    assert row["status"] == "UPCOMING"
    assert data["summary"]["rs_entitled"] == 0.0     # not yet received
    assert data["summary"]["upcoming_count"] == 1
    assert data["chase_these"] == []


# ------------------------------------------------------------------ matching rules
def test_one_receipt_cannot_satisfy_two_entitlements():
    """Greedy one-to-one: a single Rs 31.00 credit resolves ONE of two RECLTD dividends."""
    events = [_ev("RECLTD", "2026-02-14", 31.0, qty=20), _ev("RECLTD", "2026-08-14", 31.0, qty=20)]
    entries = [_entry(1, "RECLTD", "2026-03-10", 31.0)]
    data = dr.assemble(events, entries, today=TODAY)
    statuses = sorted(r["status"] for r in data["entitlements"])
    assert statuses == ["RECEIVED", "UNKNOWN_PENDING"]
    assert data["summary"]["rs_received_confirmed"] == 31.0


def test_explicit_ex_date_link_wins_over_a_closer_amount_match():
    """A receipt tagged with its ex_date is exact truth - it must not be stolen by
    another entitlement that merely looks like a better amount match."""
    events = [_ev("ITC", "2026-05-20", 100.0, qty=10), _ev("ITC", "2026-06-20", 60.0, qty=10)]
    entries = [_entry(1, "ITC", "2026-07-01", 60.0, ex_date="2026-05-20")]
    data = dr.assemble(events, entries, today=TODAY)
    rows = {r["ex_date"]: r for r in data["entitlements"]}
    assert rows["2026-05-20"]["status"] == "RECEIVED"
    assert rows["2026-05-20"]["matched_entry_id"] == 1
    assert rows["2026-06-20"]["status"] == "UNKNOWN_OVERDUE"


def test_short_credit_is_flagged_not_silently_accepted():
    """Rs 50.00 declared, Rs 45.00 credited (TDS-shaped) -> RECEIVED but flagged short."""
    events = [_ev("COLPAL", "2026-06-11", 50.0, qty=8, amount=6.25)]
    entries = [_entry(1, "COLPAL", "2026-07-01", 45.0)]
    data = dr.assemble(events, entries, today=TODAY)
    row = _by_symbol(data)["COLPAL"]
    assert row["status"] == "RECEIVED"
    assert row["amount_flag"] == "short"
    assert row["rs_delta"] == -5.0
    assert any("COLPAL" in g for g in data["data_gaps"])


def test_receipt_with_no_known_entitlement_is_surfaced_not_dropped():
    """Logged cash that we cannot explain must stay visible (it is still real money)."""
    entries = [_entry(1, "HDFCBANK", "2026-07-01", 42.0)]
    data = dr.assemble([], entries, today=TODAY)
    assert [u["symbol"] for u in data["unmatched_receipts"]] == ["HDFCBANK"]
    assert data["summary"]["unmatched_receipt_count"] == 1


# ------------------------------------------------------------------ carry-forward
def test_entitlement_survives_falling_out_of_the_35_day_calendar_window():
    """holdings_calendar.json is a rolling +/-35d window. Without carry-forward an
    entitlement drops out BEFORE its cash is due, so it could never be chased."""
    previous = dr.assemble([_ev("BERGEPAINT", "2026-06-23", 46.0, qty=4)], [],
                           today=date(2026, 6, 25))
    data = dr.assemble([], [], previous=previous, today=TODAY)   # calendar no longer lists it
    row = _by_symbol(data)["BERGEPAINT"]
    assert row["status"] == "UNKNOWN_OVERDUE"
    assert row["carried_forward"] is True
    assert row["first_seen"] == previous["entitlements"][0]["first_seen"]


def test_fresh_calendar_data_overrides_a_carried_forward_copy():
    previous = dr.assemble([_ev("RECLTD", "2026-08-14", 15.5, qty=10)], [], today=TODAY)
    data = dr.assemble([_ev("RECLTD", "2026-08-14", 31.0, qty=20)], [],
                       previous=previous, today=TODAY)
    row = _by_symbol(data)["RECLTD"]
    assert row["rs_expected"] == 31.0 and row["qty"] == 20
    assert row["carried_forward"] is False


# ------------------------------------------------------------------ robustness / honesty
def test_malformed_rows_are_disclosed_not_crashed_on():
    events = [_ev("GOOD", "2026-06-01", 10.0), _ev("BAD", "not-a-date", 5.0),
              {"symbol": "X", "type": "earnings", "date": "2026-06-01"}]
    entries = [_entry(1, "GOOD", "2026-06-20", 10.0), _entry(2, "JUNK", "31-12-2026", 5.0)]
    data = dr.assemble(events, entries, today=TODAY)
    assert _by_symbol(data)["GOOD"]["status"] == "RECEIVED"
    assert len(data["entitlements"]) == 1                  # earnings + bad date excluded
    assert any("BAD" in g for g in data["data_gaps"])
    assert any("JUNK" in g for g in data["data_gaps"])


def test_artifact_declares_itself_and_carries_a_log_command():
    data = dr.assemble([_ev("MARICO", "2026-06-30", 3.0, qty=6)], [], today=TODAY)
    assert data["_meta"]["artifact_type"] == "derived"
    assert data["_meta"]["canonical_source"] == "dividend_ledger.json"
    assert "dividend_reconcile" in data["_meta"]["generated_by"]
    assert "--log MARICO" in data["entitlements"][0]["log_command"]


def test_summary_never_claims_coverage_it_cannot_prove():
    """Empty ledger => 0% confirmed, and the honesty block says so out loud."""
    events = [_ev("A", "2026-06-01", 100.0), _ev("B", "2026-06-02", 100.0)]
    data = dr.assemble(events, [], today=TODAY)
    assert data["summary"]["confirmed_pct"] == 0.0
    assert data["summary"]["ledger_is_empty"] is True
    assert "UNKNOWN" in data["honesty"]["label"].upper()


# ------------------------------------------------------------------ ledger helpers
def test_ledger_add_entry_keeps_the_ex_date_link():
    s = dl.add_entry({"entries": []}, {"symbol": "recltd", "rs_received": 31.0,
                                       "pay_date": "2026-09-14", "ex_date": "2026-08-14"})
    assert s["entries"][0]["ex_date"] == "2026-08-14"
    assert s["entries"][0]["symbol"] == "RECLTD"


def test_ledger_rejects_a_malformed_ex_date():
    with pytest.raises(ValueError):
        dl.add_entry({"entries": []}, {"symbol": "X", "rs_received": 5, "ex_date": "14-08-2026"})


def test_ledger_find_duplicate_stops_double_counting_the_goal_metric():
    """Logging the same credit twice would inflate the ONE number the goal is measured on."""
    row = {"symbol": "RECLTD", "rs_received": 31.0, "pay_date": "2026-09-14"}
    s = dl.add_entry({"entries": []}, row)
    assert dl.find_duplicate(s, row)["id"] == s["entries"][0]["id"]
    assert dl.find_duplicate(s, {**row, "pay_date": "2026-09-20"}) is None
    assert dl.find_duplicate({"entries": []}, row) is None


# --------------------------------------------- ex-date wobble (the phantom-rupee bug)
# yfinance moved GAIL/NTPC from 1 -> 2 Sep and COALINDIA from 3 -> 4 Sep between the
# 2 Sep and 10 Sep cron runs. Keyed on the exact date, each moved copy landed as a BRAND
# NEW entitlement beside the carried-forward original, so the same rupees were counted twice,
# and the total grew on every further wobble. The rows below are a made-up version of that case.
SEP = date(2026, 9, 11)

_WOBBLE_OLD = [_ev("GAIL", "2026-09-01", 1.0, qty=2, amount=0.5),
               _ev("NTPC", "2026-09-01", 21.0, qty=6, amount=3.5),
               _ev("COALINDIA", "2026-09-03", 42.0, qty=8, amount=5.25)]
_WOBBLE_NEW = [_ev("GAIL", "2026-09-02", 1.0, qty=2, amount=0.5),
               _ev("NTPC", "2026-09-02", 21.0, qty=6, amount=3.5),
               _ev("COALINDIA", "2026-09-04", 42.0, qty=8, amount=5.25)]


def test_shifted_ex_date_does_not_invent_a_second_entitlement():
    """THE REGRESSION: 3 dividends listed on 2 ex-dates each must stay 3 rows, not 6."""
    previous = dr.assemble(_WOBBLE_OLD, [], today=date(2026, 9, 2))
    data = dr.assemble(_WOBBLE_NEW, [], previous=previous, today=SEP)

    assert len(data["entitlements"]) == 3                  # was 6 before the fix
    assert data["summary"]["entitlements_tracked"] == 3
    assert sorted(r["symbol"] for r in data["entitlements"]) == ["COALINDIA", "GAIL", "NTPC"]
    # the rupees are the whole point: 64.00 once, never 128.00
    assert data["summary"]["rs_entitled"] == 64.0


def test_each_collapse_is_disclosed_never_silent():
    """A row vanishing quietly is its own bug class - say which dates collapsed (Rule #30)."""
    previous = dr.assemble(_WOBBLE_OLD, [], today=date(2026, 9, 2))
    data = dr.assemble(_WOBBLE_NEW, [], previous=previous, today=SEP)
    for sym in ("GAIL", "NTPC", "COALINDIA"):
        assert any(g.startswith(f"{sym}:") and "TWO ex-dates" in g for g in data["data_gaps"])


def test_collapsed_row_keeps_the_earliest_first_seen_so_the_chase_clock_never_resets():
    """If the moved copy's first_seen won, an overdue dividend would look brand new and
    quietly drop off the chase list every time the feed wobbled."""
    previous = dr.assemble(_WOBBLE_OLD, [], today=date(2026, 9, 2))
    data = dr.assemble(_WOBBLE_NEW, [], previous=previous, today=SEP)
    row = _by_symbol(data)["NTPC"]
    assert row["first_seen"] == "2026-09-02"               # not 2026-09-11
    assert row["ex_date"] == "2026-09-02"                  # fresh calendar spelling wins
    assert row["ex_date_variants"] == ["2026-09-01", "2026-09-02"]
    assert row["qty"] == 6 and row["rs_expected"] == 21.0


def test_receipt_linked_to_either_ex_date_spelling_still_settles_the_row():
    """The user logs whichever ex-date the broker showed. After a collapse the row carries the
    OTHER spelling, and the exact-link path must still settle against it - otherwise the fix
    for phantom rupees would create phantom UNRECEIVED dividends instead."""
    previous = dr.assemble(_WOBBLE_OLD, [], today=date(2026, 9, 2))
    for spelling in ("2026-09-01", "2026-09-02"):
        entries = [_entry(1, "NTPC", "2026-09-25", 21.0, ex_date=spelling)]
        data = dr.assemble(_WOBBLE_NEW, entries, previous=previous, today=SEP)
        row = _by_symbol(data)["NTPC"]
        assert row["status"] == "RECEIVED", spelling
        assert row["matched_entry_id"] == 1
        assert row["rs_received"] == 21.0
        assert data["unmatched_receipts"] == []


def test_a_receipt_linked_to_a_collapsed_date_is_not_stolen_by_another_entitlement():
    """The pass-2 'hands off' guard must read the variant set too: a receipt tagged with a
    date that belongs to the collapsed row must never settle a DIFFERENT NTPC dividend."""
    previous = dr.assemble([_ev("NTPC", "2026-09-01", 21.0, qty=6)], [], today=date(2026, 9, 2))
    events = [_ev("NTPC", "2026-09-02", 21.0, qty=6),      # collapses with the 09-01 copy
              _ev("NTPC", "2026-06-10", 21.0, qty=6)]      # a genuinely separate dividend
    entries = [_entry(1, "NTPC", "2026-09-25", 21.0, ex_date="2026-09-01")]
    data = dr.assemble(events, entries, previous=previous, today=SEP)
    rows = {r["ex_date"]: r for r in data["entitlements"]}
    assert len(rows) == 2
    assert rows["2026-09-02"]["status"] == "RECEIVED" and rows["2026-09-02"]["matched_entry_id"] == 1
    assert rows["2026-06-10"]["status"] == "UNKNOWN_OVERDUE"


def test_an_interim_and_a_final_days_apart_are_NOT_collapsed():
    """The safety catch. Two real dividends close together declare DIFFERENT rupees, so
    requiring the amount to match stops the dedupe from ever eating one of them."""
    events = [_ev("ITC", "2026-09-01", 60.0, qty=10, amount=6.0),
              _ev("ITC", "2026-09-02", 100.0, qty=10, amount=10.0)]
    data = dr.assemble(events, [], today=SEP)
    assert len(data["entitlements"]) == 2
    assert data["summary"]["rs_entitled"] == 160.0
    assert not any("TWO ex-dates" in g for g in data["data_gaps"])


def test_the_collapse_is_bounded_and_cannot_chain_across_unrelated_dates():
    """Anchored on the first date seen, so 1 + 3 Sep are one dividend but 1 + 5 Sep are two.
    Without anchoring a run of shifts could walk arbitrarily far and swallow a real payout."""
    near = dr.assemble([_ev("GAIL", "2026-09-01", 1.0, qty=2),
                        _ev("GAIL", "2026-09-03", 1.0, qty=2)], [], today=SEP)
    far = dr.assemble([_ev("GAIL", "2026-09-01", 1.0, qty=2),
                       _ev("GAIL", "2026-09-05", 1.0, qty=2)], [], today=SEP)
    assert len(near["entitlements"]) == 1
    assert len(far["entitlements"]) == 2
