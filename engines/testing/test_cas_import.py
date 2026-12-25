"""Offline tests for engines/data/cas_import.py — CAS vs assets.json vs holdings.json.

Two things this suite exists to prove:
  1. With NO statement present the engine says so and emits NOTHING else. It must never
     manufacture a reconciliation, and must never invent the unknown Invesco Liquid unit
     count to make the gap close (Rule #1).
  2. With a statement present the arithmetic is right and every proposed change to
     assets.json is traceable to a line in the statement.

All fixtures are SYNTHETIC and fake (folio 12345678 / 90, PAN ABCDE1234F). No network.
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.data.cas_import import (
    find_cas_files, no_cas_artifact, iter_schemes, match_schemes, scheme_deltas,
    invested_gap, buy_date_candidates, equity_backfill_note, plan_assets_patch, build,
)


# --------------------------------------------------------------- synthetic fixtures
def _txn(d, desc, amount, units, nav, bal):
    from shared.cas_parser import classify_txn
    k = classify_txn(desc)
    return {"date": d, "description": desc, "amount": amount, "units": units,
            "nav": nav, "balance": bal, **k}


DSP_SCHEME = {
    "amc": "DSP Mutual Fund", "folio": "12345678 / 90",
    "scheme_name": "DSP Small Cap Fund - Direct Plan - Growth",
    "amfi_code": "200101", "isin": "INF000A01AA1", "plan": "Direct",
    "closing_units": 150.25, "nav": 184.2051, "nav_date": date(2026, 8, 27),
    "cost_value": 15100.13, "market_value": 27676.8, "registrar": "CAMS",
    "transactions": [
        _txn(date(2021, 4, 12), "*** Stamp Duty ***", 0.03, None, None, None),
        _txn(date(2021, 4, 12), "Purchase - SIP", 500.0, 6.25, 80.0, 6.25),
        _txn(date(2021, 5, 12), "Purchase - SIP", 500.0, 6.01, 83.2, 12.26),
    ],
}

# A fund that is present in the RTA statement, absent from the broker view, Regular plan.
INVESCO_LIQUID_SCHEME = {
    "amc": "Invesco Mutual Fund", "folio": "99887766 / 11",
    "scheme_name": "Invesco Liquid Fund - Regular Plan - Growth",
    "amfi_code": "200105", "isin": "INF000B01BB2", "plan": "Regular",
    "closing_units": 5.0, "nav": 2846.1175, "nav_date": date(2026, 8, 27),
    "cost_value": 14200.0, "market_value": 14230.59, "registrar": "KFINTECH",
    "transactions": [
        _txn(date(2023, 7, 3), "Purchase", 14200.0, 5.0, 2840.00, 5.0),
    ],
}

CAS = {
    "source": "CAMS",
    "period": {"from": date(2021, 1, 1), "to": date(2026, 8, 27)},
    "folios": [
        {"folio": "12345678 / 90", "amc": "DSP Mutual Fund", "schemes": [DSP_SCHEME]},
        {"folio": "99887766 / 11", "amc": "Invesco Mutual Fund", "schemes": [INVESCO_LIQUID_SCHEME]},
    ],
    "warnings": [],
}

# assets.json shape: no ISIN column today, so scheme_code / name must carry the match.
ASSETS = {"mf": [
    {"id": 1, "key": "DSP_SMALLCAP", "name": "Dsp Smallcap", "units": 150.25,
     "buy_nav": 100.5, "nav": 184.2051, "plan": "Direct", "sip_amount": 500.0,
     "scheme_code": "200101"},
    {"id": 4, "key": "INVESCO_MIDCAP", "name": "Invesco Midcap", "units": 80.5,
     "buy_nav": 40.0, "nav": 96.4, "plan": "Direct", "sip_amount": 0.0,
     "scheme_code": "200104"},
    {"id": 10, "key": "INVESCO_LIQUID_REG", "name": "Invesco Liquid Fund", "units": None,
     "buy_nav": None, "nav": 2846.1175, "plan": "Regular", "sip_amount": 0.0,
     "scheme_code": "200105"},
]}

HOLDINGS = {"lots": [
    {"id": 1, "symbol": "RELIANCE", "qty": 4, "buy_avg": 1000.0, "buy_date": None},
    {"id": 2, "symbol": "ITC", "qty": 12, "buy_avg": 400.0, "buy_date": "2026-02-10"},
]}


# --------------------------------------------------------------- no statement present
def test_find_cas_files_returns_empty_for_a_missing_directory(tmp_path=None):
    assert find_cas_files(str(os.path.join("does", "not", "exist"))) == []


def test_no_cas_artifact_says_so_plainly():
    art = no_cas_artifact("no file found")
    assert art["status"] == "NO_CAS_SUPPLIED"
    assert "cannot reconcile" in art["message"].lower()


def test_no_cas_artifact_emits_nothing_else():
    # The whole point: no half-answer. If there is no statement there is no reconciliation,
    # no gap attribution, no unit count, no backfill.
    art = no_cas_artifact("no file found")
    forbidden = {"reconciliation", "invested_gap", "matched", "only_in_cas",
                 "only_in_assets", "buy_date_candidates", "assets_patch", "folios",
                 "schemes", "units"}
    assert not (forbidden & set(art)), f"leaked keys: {forbidden & set(art)}"


def test_build_without_a_statement_degrades_honestly_and_writes_no_patch():
    out = build(write=False, cas_dir=str(os.path.join("does", "not", "exist")))
    assert out["status"] == "NO_CAS_SUPPLIED"
    assert "assets_patch" not in out
    # and it must NOT have invented a number for the unknown fund
    assert "14230" not in str(out) and "14,230" not in str(out)


# --------------------------------------------------------------- matching
def test_iter_schemes_flattens_every_folio():
    assert len(list(iter_schemes(CAS))) == 2


def test_scheme_matches_the_asset_row_by_scheme_code():
    m = match_schemes(CAS, ASSETS)
    keys = {row["asset"]["key"] for row in m["matched"]}
    assert "DSP_SMALLCAP" in keys and "INVESCO_LIQUID_REG" in keys


def test_matching_records_which_key_was_used():
    m = match_schemes(CAS, ASSETS)
    by = {r["asset"]["key"]: r["matched_on"] for r in m["matched"]}
    assert by["DSP_SMALLCAP"] == "scheme_code"


def test_matching_falls_back_to_a_normalised_name_when_no_code():
    assets = {"mf": [{"id": 1, "key": "DSP_SMALLCAP", "name": "DSP Small Cap Fund Direct Growth",
                      "units": 1.0, "buy_nav": 1.0, "nav": 1.0, "plan": "Direct",
                      "scheme_code": None}]}
    m = match_schemes({"folios": [{"schemes": [DSP_SCHEME]}]}, assets)
    assert len(m["matched"]) == 1 and m["matched"][0]["matched_on"] == "name"


def test_a_fund_only_in_the_statement_is_reported_not_silently_dropped():
    assets = {"mf": [ASSETS["mf"][0]]}          # DSP only; no Invesco Liquid row at all
    m = match_schemes(CAS, assets)
    assert [s["scheme_name"] for s in m["only_in_cas"]] == [INVESCO_LIQUID_SCHEME["scheme_name"]]


def test_a_fund_only_in_the_local_store_is_reported():
    m = match_schemes(CAS, ASSETS)
    assert [a["key"] for a in m["only_in_assets"]] == ["INVESCO_MIDCAP"]


# --------------------------------------------------------------- multi-folio aggregation
# Holding one fund in TWO folios is ordinary (a second folio appears whenever a purchase is
# made through a different platform). If each folio were compared against the single store
# row on its own, BOTH would look wrong and the "gap" would be double-counted.
DSP_SECOND_FOLIO = {
    "amc": "DSP Mutual Fund", "folio": "55554444 / 22",
    "scheme_name": "DSP Small Cap Fund - Direct Plan - Growth",
    "amfi_code": "200101", "isin": "INF000A01AA1", "plan": "Direct",
    "closing_units": 50.0, "nav": 184.2051, "nav_date": date(2026, 8, 27),
    "cost_value": 5000.0, "market_value": 9210.3, "registrar": "CAMS",
    "transactions": [
        _txn(date(2020, 1, 6), "Purchase", 5000.0, 50.0, 100.0, 50.0),
    ],
}
CAS_TWO_FOLIOS = {
    "source": "CAMS", "period": {"from": date(2020, 1, 1), "to": date(2026, 8, 27)},
    "folios": [
        {"folio": "12345678 / 90", "amc": "DSP Mutual Fund", "schemes": [DSP_SCHEME]},
        {"folio": "55554444 / 22", "amc": "DSP Mutual Fund", "schemes": [DSP_SECOND_FOLIO]},
    ],
    "warnings": [],
}


def test_the_same_scheme_in_two_folios_is_aggregated_into_one_position():
    from engines.data.cas_import import aggregate_schemes
    agg = aggregate_schemes(CAS_TWO_FOLIOS)
    assert len(agg) == 1
    assert abs(agg[0]["closing_units"] - (150.25 + 50.0)) < 1e-9
    assert abs(agg[0]["cost_value"] - (15100.13 + 5000.0)) < 0.01


def test_aggregation_keeps_every_contributing_folio_visible():
    from engines.data.cas_import import aggregate_schemes
    agg = aggregate_schemes(CAS_TWO_FOLIOS)
    assert sorted(agg[0]["folios"]) == ["12345678 / 90", "55554444 / 22"]


def test_matching_compares_the_aggregate_not_one_folio_at_a_time():
    # store has 150.25; the statement really holds 200.25 across two folios
    m = match_schemes(CAS_TWO_FOLIOS, {"mf": [ASSETS["mf"][0]]})
    assert len(m["matched"]) == 1
    d = m["matched"][0]["deltas"]
    assert d["units_agree"] is False and abs(d["units_delta"] - 50.0) < 1e-9


def test_buy_date_uses_the_earliest_purchase_across_all_folios():
    rows = buy_date_candidates(CAS_TWO_FOLIOS)
    assert len(rows) == 1, "one scheme in two folios must yield ONE candidate, not two"
    assert rows[0]["first_purchase_date"] == "2020-01-06"           # not 2021-04-12


def test_a_fully_redeemed_scheme_is_flagged_rather_than_proposed_as_a_new_holding():
    closed = {**DSP_SCHEME, "closing_units": 0.0, "cost_value": 0.0, "market_value": 0.0}
    m = match_schemes({"folios": [{"schemes": [closed]}]}, {"mf": []})
    assert m["only_in_cas"][0]["closed"] is True


# --------------------------------------------------------------- deltas
def test_scheme_deltas_are_zero_when_units_agree():
    d = scheme_deltas(DSP_SCHEME, ASSETS["mf"][0])
    assert d["units_delta"] == 0.0 and d["units_agree"] is True


def test_scheme_deltas_flag_a_real_unit_difference():
    stale = {**ASSETS["mf"][0], "units": 100.0}
    d = scheme_deltas(DSP_SCHEME, stale)
    assert d["units_agree"] is False
    assert abs(d["units_delta"] - 50.25) < 1e-6      # statement minus store


def test_scheme_deltas_report_unknown_when_the_store_has_no_units():
    d = scheme_deltas(INVESCO_LIQUID_SCHEME, ASSETS["mf"][2])
    assert d["units_delta"] is None
    assert d["units_agree"] is None                    # unknown, NOT False and NOT True
    assert d["store_units_missing"] is True


def test_scheme_deltas_compare_cost_not_just_units():
    d = scheme_deltas(DSP_SCHEME, ASSETS["mf"][0])
    # store cost = units x buy_nav = 150.25 x 100.5
    assert abs(d["store_cost"] - 150.25 * 100.5) < 0.01
    assert d["cas_cost"] == 15100.13


# --------------------------------------------------------------- the invested gap
def test_invested_gap_is_the_difference_between_statement_and_store():
    g = invested_gap(CAS, ASSETS)
    assert abs(g["cas_invested"] - (15100.13 + 14200.0)) < 0.01
    # store cost counts only rows whose units are KNOWN
    assert abs(g["store_invested"] - (150.25 * 100.5 + 80.5 * 40.0)) < 0.01
    assert g["gap"] == round(g["cas_invested"] - g["store_invested"], 2)


def test_invested_gap_attributes_the_gap_to_named_funds_rather_than_hand_waving():
    g = invested_gap(CAS, ASSETS)
    named = {a["scheme_name"]: a["cas_cost"] for a in g["attribution"]}
    assert INVESCO_LIQUID_SCHEME["scheme_name"] in named
    assert named[INVESCO_LIQUID_SCHEME["scheme_name"]] == 14200.0


def test_invested_gap_counts_a_units_unknown_row_as_unquantified_not_zero():
    g = invested_gap(CAS, ASSETS)
    assert "INVESCO_LIQUID_REG" in g["store_rows_without_units"]


# --------------------------------------------------------------- buy-date backfill
def test_buy_date_candidate_is_the_first_unit_adding_transaction():
    c = {x["key"]: x for x in buy_date_candidates(CAS)}
    # 12-Apr-2021 has a Stamp Duty row BEFORE the SIP purchase; it must not win
    assert c["200101"]["first_purchase_date"] == "2021-04-12"
    assert c["200101"]["first_purchase_txn"] == "Purchase - SIP"


def test_buy_date_candidate_ignores_non_unit_rows_entirely():
    only_duty = {**DSP_SCHEME, "transactions": [
        _txn(date(2021, 4, 12), "*** Stamp Duty ***", 0.03, None, None, None)]}
    c = buy_date_candidates({"folios": [{"schemes": [only_duty]}]})
    assert c[0]["first_purchase_date"] is None


def test_equity_lots_cannot_be_backfilled_from_a_mutual_fund_cas():
    note = equity_backfill_note(CAS, HOLDINGS)
    assert note["equity_lots_backfillable"] == 0
    assert note["lots_missing_buy_date"] == 1          # RELIANCE; ITC already has one
    assert "demat" in note["why"].lower()


# --------------------------------------------------------------- the assets patch
def test_patch_proposes_units_only_where_the_statement_proves_them():
    patch = plan_assets_patch(match_schemes(CAS, ASSETS))
    fields = {(p["key"], p["field"]) for p in patch}
    assert ("INVESCO_LIQUID_REG", "units") in fields      # statement supplies the unknown
    for p in patch:
        assert p["evidence"], "every proposed change must cite the statement"


def test_patch_does_not_propose_a_change_that_is_already_correct():
    patch = plan_assets_patch(match_schemes(CAS, ASSETS))
    assert not [p for p in patch if p["key"] == "DSP_SMALLCAP" and p["field"] == "units"]


def test_patch_never_touches_a_fund_the_statement_does_not_mention():
    patch = plan_assets_patch(match_schemes(CAS, ASSETS))
    assert "INVESCO_MIDCAP" not in {p["key"] for p in patch}


def test_patch_is_a_proposal_only_and_carries_before_and_after():
    patch = plan_assets_patch(match_schemes(CAS, ASSETS))
    p = [x for x in patch if x["key"] == "INVESCO_LIQUID_REG" and x["field"] == "units"][0]
    assert p["from"] is None and abs(p["to"] - 5.0) < 1e-9


# --------------------------------------------------------------- applying the patch
# This is the ONLY code path in the feature that mutates a store the owner depends on, so
# it is tested harder than anything else here. Every test writes to a tmp file; the real
# assets.json is never touched by this suite.
import json                                                             # noqa: E402
import tempfile                                                         # noqa: E402
from engines.data.cas_import import apply_patch                         # noqa: E402

PATCH = [{"key": "INVESCO_LIQUID_REG", "id": 10, "field": "units", "from": None,
          "to": 5.0, "evidence": "CAS KFINTECH | folio 99887766 / 11 -> units = 5.0"}]


def _tmp_store():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "assets.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"updated_at": "x", "mf": [dict(r) for r in ASSETS["mf"]], "us": []}, fh)
    return p


def test_apply_patch_dry_run_leaves_the_store_byte_identical():
    p = _tmp_store()
    before = open(p, encoding="utf-8").read()
    res = apply_patch(PATCH, dry_run=True, store_path=p)
    assert res["dry_run"] is True and len(res["applied"]) == 1
    assert open(p, encoding="utf-8").read() == before


def test_apply_patch_writes_the_proven_value():
    p = _tmp_store()
    apply_patch(PATCH, dry_run=False, store_path=p)
    store = json.load(open(p, encoding="utf-8"))
    row = [m for m in store["mf"] if m["key"] == "INVESCO_LIQUID_REG"][0]
    assert abs(row["units"] - 5.0) < 1e-9


def test_apply_patch_backs_the_store_up_before_touching_it():
    p = _tmp_store()
    apply_patch(PATCH, dry_run=False, store_path=p)
    baks = [f for f in os.listdir(os.path.dirname(p)) if ".bak-" in f]
    assert baks, "no backup written before mutating assets.json"
    old = json.load(open(os.path.join(os.path.dirname(p), baks[0]), encoding="utf-8"))
    assert [m for m in old["mf"] if m["key"] == "INVESCO_LIQUID_REG"][0]["units"] is None


def test_apply_patch_refuses_a_line_with_no_statement_evidence():
    p = _tmp_store()
    bad = [{**PATCH[0], "evidence": ""}]
    res = apply_patch(bad, dry_run=False, store_path=p)
    assert res["applied"] == [] and res["skipped"][0]["why"]
    assert json.load(open(p, encoding="utf-8"))["mf"][2]["units"] is None


def test_apply_patch_skips_a_key_the_store_does_not_have():
    p = _tmp_store()
    res = apply_patch([{**PATCH[0], "key": "NOT_A_FUND"}], dry_run=False, store_path=p)
    assert res["applied"] == [] and "not in assets.json" in res["skipped"][0]["why"]


def test_apply_patch_refuses_a_field_outside_the_provable_whitelist():
    # A patch line is data. It must never be able to set an arbitrary field (e.g. sip_amount,
    # which a CAS does not prove) just because it appeared in the list.
    p = _tmp_store()
    res = apply_patch([{**PATCH[0], "field": "sip_amount", "to": 99999}],
                      dry_run=False, store_path=p)
    assert res["applied"] == []
    assert json.load(open(p, encoding="utf-8"))["mf"][2]["sip_amount"] == 0.0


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
