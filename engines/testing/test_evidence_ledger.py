"""
P3.2 closure guard: the evidence-ledger taxonomy must stay consistent. Source of truth =
outputs/reports/research_program_closure.json -> evidence_ledger. Also cross-checks the machine-
readable ```taxonomy block in docs/research/EVIDENCE_LEDGER.md matches. Network-free.
"""
import os
import re
import json
from collections import Counter

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_CLOSURE = os.path.join(_ROOT, "outputs", "reports", "research_program_closure.json")
_LEDGER = os.path.join(_ROOT, "docs", "research", "EVIDENCE_LEDGER.md")

# Public-clone guard: every test here reads the closure artifact, which is not shipped
# in this repository. Skip (don't fail) when it is absent.
if not os.path.exists(_CLOSURE):
    pytest.skip(
        "requires generated artifact outputs/reports/research_program_closure.json — "
        "run the daily engines/cron first",
        allow_module_level=True,
    )

ALLOWED = {"ADOPTED", "ADOPTED-MINOR", "KILLED-DNR", "PARKED", "PARKED-ADVERSE",
           "DATA-INCOMPLETE", "INFRA", "CLOSURE"}


def _el():
    return json.load(open(_CLOSURE, encoding="utf-8"))["evidence_ledger"]


def test_row_count_is_45():
    # 40 (P3.2 closure) + B4v2 + P1.1v2 + P1.6 + P1.7 bulk/block + P1.8 pledge (all 09-Jul) = 45.
    el = _el()
    assert el["row_count"] == 45
    assert len(el["taxonomy"]) == 45                        # 45 distinct enumerated tests


def test_every_row_maps_to_exactly_one_allowed_category():
    tax = _el()["taxonomy"]
    for tid, cat in tax.items():
        assert cat in ALLOWED, f"{tid} -> {cat} not in allowed vocabulary"
    # dict keys are unique -> each row maps to exactly one category by construction
    assert len(set(tax.keys())) == 45


def test_category_counts_sum_to_45():
    computed = Counter(_el()["taxonomy"].values())
    assert sum(computed.values()) == 45


def test_published_headline_matches_computed():
    el = _el()
    computed = dict(Counter(el["taxonomy"].values()))
    assert computed == el["headline_tally"], f"published {el['headline_tally']} != computed {computed}"
    assert el["tally_sum"] == 45


def test_ledger_md_taxonomy_block_matches_closure():
    txt = open(_LEDGER, encoding="utf-8").read()
    m = re.search(r"```taxonomy\n(.*?)```", txt, re.S)
    assert m, "machine-readable ```taxonomy block missing from EVIDENCE_LEDGER.md"
    md_tax = {}
    for line in m.group(1).strip().splitlines():
        k, v = line.split("=")
        md_tax[k.strip()] = v.strip()
    assert md_tax == _el()["taxonomy"], "ledger MD taxonomy block diverges from closure JSON"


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
    raise SystemExit(0 if q == n else 1)
