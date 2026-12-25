"""Guard: the SIP step-up stored here is a CAREER assumption, and must be labelled as one.

income.json once carried `"sip": {"amount": ..., "stepup_pct": 10}` — a bare
number with no indication of whether 10% was real or nominal, and nothing marking it as an
assumption at all. goal_timeline consumed it as a neutral setting, and it turned out to be
worth ~15 YEARS of the answer. A field that powerful cannot be stored unlabelled.

Also locked: set_sip must not destroy sibling keys in the sip block. income.json's `note`
records any Rule #66 broker correction of the SIP amount — a UI save that
silently wiped that provenance would erase the audit trail for the single most important
contribution figure in the repo.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import income_store as ins


def test_stepup_default_is_zero_real():
    assert ins.STEPUP_DEFAULT_PCT == 0.0, \
        "0% real is the honest default; a rising real SIP is a bet on future income"


def test_get_sip_labels_the_stepup_as_real_terms():
    """'10%' is meaningless without a frame. The repo models in REAL terms, so say so."""
    s = ins.get_sip({"sip": {"amount": 4000, "stepup_pct": 10}})
    assert s["stepup_kind"] == "real", "the step-up frame must be explicit"
    assert s["amount"] == 4000 and s["stepup_pct"] == 10


def test_a_nonzero_stepup_is_flagged_as_a_career_assumption():
    s = ins.get_sip({"sip": {"amount": 4000, "stepup_pct": 10}})
    assert s["stepup_is_career_assumption"] is True
    assert "career" in s["stepup_note"].lower()


def test_a_zero_stepup_is_not_flagged():
    s = ins.get_sip({"sip": {"amount": 4000, "stepup_pct": 0}})
    assert s["stepup_is_career_assumption"] is False


def test_get_sip_on_an_empty_store_is_safe_and_still_labelled():
    s = ins.get_sip({})
    assert s["amount"] == 0 and s["stepup_pct"] == 0
    assert s["stepup_kind"] == "real"
    assert s["stepup_is_career_assumption"] is False


def test_set_sip_preserves_the_provenance_note():
    """The Rule #66 broker-correction note must survive a UI save."""
    store = {"sip": {"amount": 5000, "stepup_pct": 10, "note": "corrected from Paytm 27-Aug"}}
    out = ins.set_sip(store, 4000, 10)
    assert out["sip"]["amount"] == 4000
    assert out["sip"]["note"] == "corrected from Paytm 27-Aug", \
        "set_sip wiped the provenance note"


def test_set_sip_still_caps_and_floors():
    """Pre-existing behaviour must not regress."""
    assert ins.set_sip({"history": []}, 3000, 999)["sip"]["stepup_pct"] == 50
    assert ins.set_sip({"history": []}, -5, -5)["sip"]["amount"] == 0


def test_set_sip_records_the_frame_it_stored():
    out = ins.set_sip({}, 4000, 10)
    assert out["sip"]["stepup_kind"] == "real"


def test_a_store_on_disk_reads_the_running_sip_and_flags_its_stepup(tmp_path, monkeypatch):
    """End to end through the real loader, on a made-up income.json."""
    path = tmp_path / "income.json"
    path.write_text(json.dumps({"history": [], "sip": {"amount": 4000, "stepup_pct": 10}}),
                    encoding="utf-8")
    monkeypatch.setattr(ins, "INCOME_FILE", str(path))
    s = ins.get_sip()
    assert s["amount"] == 4000.0, f"income.json SIP is {s['amount']}, expected 4,000"
    assert s["stepup_is_career_assumption"] is True
