"""
Guard: Alpha Forge scoreboard headline counts MUST equal the mechanically-computed
exact-ID registry counts (no handwritten tally). Recompute from registry rows and assert.
"""
import json, os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REG = os.path.join(ROOT, "outputs", "reports", "alpha_forge_id_registry.json")
SCB = os.path.join(ROOT, "outputs", "reports", "alpha_forge_scoreboard.json")
PRIOR_LEDGER = 45

# Public-clone guard: every test here reads the generated registry/scoreboard artifacts,
# which are not part of this repository. Skip (don't fail) when they are absent.
for _p in (REG, SCB):
    if not os.path.exists(_p):
        pytest.skip(
            f"requires generated artifact {os.path.relpath(_p, ROOT)} — run the daily engines/cron first",
            allow_module_level=True,
        )


def _recompute(rows):
    def c(pred):
        return sum(1 for r in rows if pred(r))
    return {
        "TOTAL_EXACT_IDS": len(rows),
        "MULTIPLE_TESTING_FAMILY_COUNT": PRIOR_LEDGER + c(lambda r: r["mtf_member"]),
        "VALID_KILLED_DNR_COUNT": c(lambda r: r["current_status"] == "KILLED-DNR"),
        "INVALID_DATA_COUNT": c(lambda r: r["current_status"] == "INVALID-DATA"),
        "INVALID_METHOD_COUNT": c(lambda r: r["current_status"] == "INVALID-METHOD"),
        "CANDIDATE_COUNT": c(lambda r: r["current_status"] == "CANDIDATE"),
        "SCIENTIFICALLY_UNCONFIRMED_COUNT": c(lambda r: r["scientifically_unconfirmed"]),
        "WEAK_COUNT": c(lambda r: r["current_status"].startswith("WEAK")),
        "DATA_BLOCKED_OPEN_COUNT": c(lambda r: r["current_status"] in ("DATA-BLOCKED", "DATA-INCOMPLETE")),
        "PROOF_INVALID_COUNT": c(lambda r: r["current_status"].startswith("PROOF-INVALID")),
        "OOS_SURVIVOR_COUNT": c(lambda r: r["current_status"] == "OOS-SURVIVOR"),
        "GENUINELY_OPEN_COUNT": c(lambda r: r["genuinely_open"]),
    }


def test_registry_counts_match_stored():
    reg = json.load(open(REG))
    assert _recompute(reg["rows"]) == reg["derived_counts"], "registry stored counts != recomputed from rows"


def test_scoreboard_matches_registry():
    reg = json.load(open(REG))
    scb = json.load(open(SCB))
    assert scb.get("registry_derived_counts") == reg["derived_counts"], "scoreboard counts != registry counts"
    assert scb["multiple_testing_family_count"] == reg["derived_counts"]["MULTIPLE_TESTING_FAMILY_COUNT"]
    assert scb["alpha_forge_candidate_edges"] == reg["derived_counts"]["CANDIDATE_COUNT"]
    assert scb.get("frontier_exhausted") is False


def test_no_oos_survivors_and_zero_deployable():
    reg = json.load(open(REG))
    assert reg["derived_counts"]["OOS_SURVIVOR_COUNT"] == 0


def test_af8_oos_falsified_by_af8c():
    """AF8 original-prereg CANDIDATE was OOS-FALSIFIED by the disjoint-universe confirmation AF8c
    (KILLED-DNR). No live CANDIDATE remains. The kill is carried by AF8c (no double count)."""
    reg = json.load(open(REG))
    af8 = next(r for r in reg["rows"] if r["id"] == "AF8")
    af8c = next(r for r in reg["rows"] if r["id"] == "AF8c")
    assert af8["current_status"] == "OOS-FALSIFIED"
    assert af8["scientifically_unconfirmed"] is False
    assert af8["genuinely_open"] is False
    assert af8c["current_status"] == "KILLED-DNR"
    assert af8c["counted_as_killed"] is True
    assert reg["derived_counts"]["CANDIDATE_COUNT"] == 0
    assert reg["derived_counts"]["SCIENTIFICALLY_UNCONFIRMED_COUNT"] == 0


def test_af9_original_invalid_method_corrective_killed():
    reg = json.load(open(REG))
    af9 = next(r for r in reg["rows"] if r["id"] == "AF9")
    af9c = next(r for r in reg["rows"] if r["id"] == "AF9c")
    assert af9["current_status"] == "INVALID-METHOD"
    assert af9c["current_status"] == "KILLED-DNR"


def test_af3_invalid_data_and_open():
    reg = json.load(open(REG))
    af3v2 = next(r for r in reg["rows"] if r["id"] == "AF3v2")
    af3 = next(r for r in reg["rows"] if r["id"] == "AF3")
    assert af3v2["current_status"] == "INVALID-DATA"
    assert af3["current_status"] == "DATA-INCOMPLETE"
    assert af3["genuinely_open"] is True


def test_ensemble_feasibility_measured_negative():
    """The invalid scalar 'NOT-CONSTRUCTIBLE' proof was replaced by a MEASURED feasibility test on
    synchronized daily streams -> FEASIBILITY-NEGATIVE (not open, not the old proof-invalid label)."""
    reg = json.load(open(REG))
    ens = next(r for r in reg["rows"] if r["id"] == "ENS")
    assert ens["current_status"] == "FEASIBILITY-NEGATIVE"
    assert ens["genuinely_open"] is False
    assert reg["derived_counts"]["PROOF_INVALID_COUNT"] == 0
