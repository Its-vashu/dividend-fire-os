"""
Network-free test for A6 tax checklist. Pre-registered acceptance: every item cited, the direct-plan
leak quantified in Rs/yr, and the March-LTCG / April-15G / July-ITR reminders WIRED into the existing
brief. Plus Rule #10: NO PII (PAN/Aadhaar/folio-number patterns) in the artifact.
"""
import os
import re
import sys
import json
from datetime import date

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import tax_checklist as A6

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def test_reminders_fire_in_the_right_windows():
    assert [r["id"] for r in A6.tax_reminders(date(2027, 3, 5))] == ["ltcg_harvest"]     # 1-15 March
    assert [r["id"] for r in A6.tax_reminders(date(2027, 4, 10))] == ["form_15g"]        # April
    assert [r["id"] for r in A6.tax_reminders(date(2027, 7, 20))] == ["itr_regime_87a"]  # by 31 Jul
    assert A6.tax_reminders(date(2027, 9, 1)) == []                                       # silent off-season


def test_reminders_are_wired_into_the_brief():
    brief = open(os.path.join(_ROOT, "scripts", "autonomous_brief.py"), encoding="utf-8").read()
    assert "_tax_reminder_lines" in brief                      # function defined
    assert "lines.extend(_tax_reminder_lines(ist))" in brief   # and actually called in build()


def test_acceptance_all_cited_leak_quantified_and_wired():
    """The pre-registered acceptance FORMULA is deliberately untouched.

    The leak is not always measurable: a Regular-plan folio can have an unknown value, which
    makes the upper bound UNKNOWN, so the artifact reports NOT-adopted until the value is
    obtained. Asserting `adopt is True` would force the code to fake a number. So the
    invariant asserted is the RELATIONSHIP, not the verdict.
    """
    out = A6.build(write=False)
    a = out["pre_registered_acceptance"]
    mv = out["checklist"][0]["measured_values"]
    assert a["stated_before_run"] is True
    assert a["all_items_cited"] is True
    assert a["reminders_wired"] is True
    # quantified iff nothing is unmeasurable — and adopt follows the unchanged formula
    assert a["direct_leak_quantified"] is (not mv["unquantifiable_folios"])
    assert a["adopt"] is (a["all_items_cited"] and a["direct_leak_quantified"]
                          and a["reminders_wired"])
    assert (out["status"] == "ADOPTED") is a["adopt"]
    # every checklist item carries a citation (Rule #65)
    for item in out["checklist"]:
        assert item.get("citation"), f"item {item['id']} un-cited"


def test_direct_leak_quantified_in_rupees():
    if not os.path.exists(A6.MF_LEAK):
        # Without the generated mf_leak.json the leak band honestly degrades to 0 —
        # the rupee-quantification check is only meaningful with the real artifact.
        pytest.skip("requires generated artifact outputs/reports/mf_leak.json — "
                    "run the daily engines/cron first")
    out = A6.build(write=False)
    mv = out["checklist"][0]["measured_values"]
    band = mv["annual_leak_rs_band"]
    unquantifiable = mv["unquantifiable_folios"]
    # The contract is HONESTY, not a non-zero number: an all-Direct book has a band of 0,
    # while a Regular folio with no known value must not be summed as Rs 0. Both states are
    # allowed, but a SILENT zero is not.
    if unquantifiable:
        assert band[1] is None, "a folio of unknown value must force an UNKNOWN upper bound, not a 0"
    else:
        assert band[1] is not None and band[1] >= 0            # quantified (0 is valid: an all-Direct book)
        assert band[0] <= band[1]                              # honest low-high band from the TER gap
    assert len(A6.TER_GAP["sources"]) >= 2                     # Rule #66: 2 sources for the live TER gap


def test_no_pii_in_artifact():
    out = A6.build(write=False)
    blob = json.dumps(out)
    assert not re.search(r"[A-Z]{5}[0-9]{4}[A-Z]", blob)       # no PAN
    assert not re.search(r"\b\d{12}\b", blob)                  # no 12-digit Aadhaar
    assert "aadhaar" not in blob.lower() and "pan number" not in blob.lower()
    # no long numeric folio-account strings (>=9 consecutive digits)
    assert not re.search(r"\d{9,}", blob)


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
