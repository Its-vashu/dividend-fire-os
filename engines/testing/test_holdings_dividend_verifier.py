"""Guard for the holdings dividend + corporate-action verifier (Rule #66 mistake-prevention).
The split classifier is safety-critical (it prevents the face-value-split class of error
that almost caused a real-money wrong trade) -> its behaviour must never silently regress."""
import os, json
import pytest

from engines.analysis.holdings_dividend_verifier import classify_split_move

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ART = os.path.join(ROOT, "outputs", "reports", "holdings_dividend_verification.json")


def test_real_split_confirmed():
    # HDFCBANK 1:2 (factor 2) -> raw price ~halves -> confirmed
    assert classify_split_move(0.50, 2.0) == "confirmed"
    assert classify_split_move(0.495, 2.0) == "confirmed"
    # ITC 1:1.5 (factor 1.5) -> ~0.667 -> confirmed
    assert classify_split_move(0.685, 1.5) == "confirmed"
    # RELIANCE 1:2 -> 0.502 -> confirmed
    assert classify_split_move(0.502, 2.0) == "confirmed"


def test_facevalue_split_misflagged():
    # yfinance says 5:1 (factor 5, expected 0.2) but raw price did NOT move (~1.0)
    # -> the face-value-split trap -> MISFLAGGED (do NOT trust adjusted history)
    assert classify_split_move(1.0, 5.0) == "MISFLAGGED"
    assert classify_split_move(0.98, 2.0) == "MISFLAGGED"


def test_mismatch_when_move_neither_factor_nor_flat():
    # a real price move that matches neither the factor nor ~1.0 -> verify the corporate action
    assert classify_split_move(0.80, 2.0) == "MISMATCH"


def test_unverifiable_inputs():
    assert classify_split_move(None, 2.0) == "UNVERIFIABLE"
    assert classify_split_move(0.5, 0) == "UNVERIFIABLE"


@pytest.mark.skipif(not os.path.exists(ART), reason="verifier artifact not generated yet")
def test_artifact_schema_and_consistency():
    d = json.load(open(ART, encoding="utf-8"))
    assert d["_meta"]["artifact_type"] == "canonical-adjacent"
    assert d["n_holdings"] >= 1
    p = d["portfolio"]
    for k in ("verified_annual_dividend", "verified_monthly_dividend", "forward_monthly_dividend_1y"):
        assert k in p and isinstance(p[k], (int, float))
    # monthly = annual / 12 (internal consistency)
    assert abs(p["verified_monthly_dividend"] - p["verified_annual_dividend"] / 12) < 0.05
    # every holding carries a verification_status
    assert all("verification_status" in h or "error" in h for h in d["holdings"])
    # alerts block present with the safety keys
    for key in ("MISFLAGGED_SPLITS (Rule#66 face-value trap)", "NEEDS_ATTENTION"):
        assert key in d["alerts"]


@pytest.mark.skipif(not os.path.exists(ART), reason="verifier artifact not generated yet")
def test_roadmap_not_stale():
    """REGRESSION: the exact bug that under-counted the goal metric was a STALE roadmap (held sold
    stocks, missing current holdings). The verifier's staleness guard must confirm the canonical
    roadmap's holdings match holdings.json."""
    d = json.load(open(ART, encoding="utf-8"))
    stale_key = "STALE_ROADMAP (canonical holdings != holdings.json -> regenerate dividend_roadmap)"
    assert stale_key in d["alerts"]
    stale = d["alerts"][stale_key]
    assert stale["is_stale"] is False, (
        f"canonical dividend_roadmap is STALE: missing {stale['roadmap_missing_current_holdings']}, "
        f"stale non-holdings {stale['roadmap_has_stale_non_holdings']} -> regenerate it")


@pytest.mark.skipif(not os.path.exists(ART), reason="verifier artifact not generated yet")
def test_verified_matches_canonical_roadmap():
    """The independent verifier total must equal the canonical roadmap (both use the shared
    split-adjusted dividend logic) -> a divergence means the two sources drifted apart."""
    d = json.load(open(ART, encoding="utf-8"))
    p = d["portfolio"]
    if p.get("roadmap_current_monthly_for_comparison") is not None:
        assert abs(p["verified_monthly_dividend"] - p["roadmap_current_monthly_for_comparison"]) < 1.0
