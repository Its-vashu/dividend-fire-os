"""
A1 — artifact integrity gate. Two things are proven here:

  1. the validator's rules (NaN / Infinity / numpy scalars / empty / scalar / required fields);
  2. THE REGRESSION: the exact 11-Jul-2026 corruption — a NaN in dip_hold_oos.json — can no
     longer be persisted, and a rejected write leaves the last known-good artifact byte-identical.

All offline, deterministic, no network, and nothing outside tmp_path is touched.
"""
import json
import math
import os

import pytest

from shared.artifact_integrity import (
    ArtifactIntegrityError,
    REQUIRED_KEYS,
    check_artifact,
    find_invalid_numbers,
    is_valid,
    validate_artifact,
)
from shared.paths import write_json


# ----------------------------------------------------------------- find_invalid_numbers
def test_finds_nan_and_infinities_with_paths():
    bad = find_invalid_numbers({"a": 1.0, "b": float("nan"), "c": [1, float("inf")],
                                "d": {"e": float("-inf")}})
    joined = " ".join(bad)
    assert "$.b = NaN" in joined
    assert "$.c[1] = Infinity" in joined
    assert "$.d.e = -Infinity" in joined


def test_clean_payload_has_no_findings():
    assert find_invalid_numbers({"a": 1, "b": [0.5, -3], "c": {"d": "text", "e": None},
                                 "f": True}) == []


def test_bool_is_not_treated_as_a_number():
    # bool subclasses int; it must never be reported as non-finite
    assert find_invalid_numbers({"flag": True, "other": False}) == []


def test_numpy_float_nan_is_caught():
    # the incident value arrived as a numpy float, not a plain Python float
    np = pytest.importorskip("numpy")
    assert find_invalid_numbers({"v": np.float64("nan")})
    assert find_invalid_numbers({"v": np.float32("nan")})


def test_deeply_nested_payload_does_not_recurse():
    # iterative walk: a 5000-deep structure must not raise RecursionError
    obj = cur = {}
    for _ in range(5000):
        cur["n"] = {}
        cur = cur["n"]
    cur["bad"] = float("nan")
    assert find_invalid_numbers(obj)


# ----------------------------------------------------------------- check/validate rules
def test_rejects_scalar_and_empty_top_level():
    assert check_artifact("just a string")
    assert check_artifact(123)
    assert check_artifact({})
    assert check_artifact([])


def test_allow_empty_opt_in():
    assert check_artifact({}, allow_empty=True) == []


def test_required_fields_enforced_by_filename():
    # dip_hold_oos.json declares ("generated", "results") in REQUIRED_KEYS
    assert "dip_hold_oos.json" in REQUIRED_KEYS
    problems = check_artifact({"generated": "2026-07-15"}, path="/x/dip_hold_oos.json")
    assert any("missing required field" in p for p in problems)
    assert check_artifact({"generated": "2026-07-15", "results": []},
                          path="/x/dip_hold_oos.json") == []


def test_required_fields_can_be_passed_explicitly():
    assert check_artifact({"a": 1}, required=("a",)) == []
    assert check_artifact({"a": 1}, required=("b",))


def test_validate_artifact_raises_with_a_clear_message():
    with pytest.raises(ArtifactIntegrityError) as exc:
        validate_artifact({"net": float("nan")}, path="/x/thing.json")
    msg = str(exc.value)
    assert "thing.json" in msg
    assert "NaN" in msg
    assert "refusing to write" in msg


def test_is_valid_is_the_non_raising_form():
    assert is_valid({"a": 1})
    assert not is_valid({"a": float("nan")})


# ----------------------------------------------------------------- write_json gate
def test_write_json_writes_clean_payload(tmp_path):
    p = tmp_path / "ok.json"
    write_json(p, {"generated": "2026-07-15", "v": 1.25})
    assert json.loads(p.read_text(encoding="utf-8"))["v"] == 1.25


def test_write_json_rejects_and_preserves_last_good(tmp_path):
    p = tmp_path / "artifact.json"
    write_json(p, {"generated": "good", "value": 1.0})
    before = p.read_bytes()
    for payload in ({"generated": "bad", "value": float("nan")},
                    {"generated": "bad", "value": float("inf")},
                    {}, [], "scalar"):
        with pytest.raises(ArtifactIntegrityError):
            write_json(p, payload)
    assert p.read_bytes() == before                      # last known good is untouched
    assert not (tmp_path / "artifact.json.tmp").exists()  # no half-written debris


def test_write_json_validate_false_is_an_escape_hatch(tmp_path):
    p = tmp_path / "odd.json"
    write_json(p, {}, validate=False)
    assert p.read_text(encoding="utf-8").strip() == "{}"


def test_write_json_never_emits_the_non_spec_nan_token(tmp_path):
    """Defence in depth: even bypassing the validator, allow_nan=False stops the bad token."""
    p = tmp_path / "x.json"
    with pytest.raises(ValueError):
        write_json(p, {"v": float("nan")}, validate=False)
    assert not p.exists()
    assert not (tmp_path / "x.json.tmp").exists()


# ----------------------------------------------------------------- THE incident regression
def _dip_hold_payload(net):
    """The real dip_hold_oos.json shape (as committed by the 11-Jul-2026 cloud run)."""
    return {
        "generated": "2026-07-11T06:35:13",
        "stocks": 20, "max_hold_sessions": 180, "cost_pct": 0.66,
        "results": [{
            "target_pct": 3.0,
            "full": {"trades": 517, "win_rate_pct": 92.6,
                     "avg_days_to_resolve": 14.0, "net_pct_per_trade": net},
            "second_half": {"trades": 325, "win_rate_pct": 89.5,
                            "avg_days_to_resolve": 11.0, "net_pct_per_trade": net},
            "robust": True,
        }],
    }


def test_regression_11jul_nan_poisoned_dip_hold_oos_cannot_be_written(tmp_path):
    """REGRESSION (incident 11-Jul-2026).

    A single NaN close from yfinance flowed through np.mean() into net_pct_per_trade and was
    committed as the JSON token `NaN` — silently, because json.dump defaults to allow_nan=True
    and json.load reads it straight back. goal_timeline's ladder and position_sizing_policy
    then consumed nan and crashed. This proves that exact payload can never be persisted again,
    and that the previous good artifact survives the rejection.
    """
    p = tmp_path / "dip_hold_oos.json"
    write_json(p, _dip_hold_payload(0.72))               # the healthy artifact
    good = p.read_bytes()
    assert json.loads(good)["results"][0]["full"]["net_pct_per_trade"] == 0.72

    with pytest.raises(ArtifactIntegrityError) as exc:
        write_json(p, _dip_hold_payload(float("nan")))   # the 11-Jul poisoned payload

    assert "net_pct_per_trade = NaN" in str(exc.value)
    assert p.read_bytes() == good                        # last known good edge survives
    assert not (tmp_path / "dip_hold_oos.json.tmp").exists()
    # and the artifact on disk is still parseable + finite (what downstream engines rely on)
    reloaded = json.loads(p.read_text(encoding="utf-8"))
    assert not math.isnan(reloaded["results"][0]["second_half"]["net_pct_per_trade"])


def test_regression_root_cause_stdlib_would_have_allowed_it():
    """Documents WHY the incident was silent: stdlib json round-trips NaN without complaint.
    The gate — not the stdlib default — is what stops it."""
    silent = json.dumps({"net_pct_per_trade": float("nan")})
    assert "NaN" in silent                                # non-spec token, emitted happily
    assert math.isnan(json.loads(silent)["net_pct_per_trade"])   # and read straight back
    assert check_artifact(json.loads(silent))             # our gate rejects it


def test_regression_partial_artifact_missing_results_is_rejected(tmp_path):
    """A degraded run that drops `results` must not truncate the dip-hold result file."""
    p = tmp_path / "dip_hold_oos.json"
    write_json(p, _dip_hold_payload(0.72))
    good = p.read_bytes()
    with pytest.raises(ArtifactIntegrityError):
        write_json(p, {"generated": "2026-07-15", "stocks": 0})
    assert p.read_bytes() == good


def test_incident_engine_uses_the_guarded_writer():
    """dip_hold_oos.py wrote via bare open()+json.dump at the time of the incident; it must
    now go through the validated writer (this is the fix that closes the actual path)."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "validation", "dip_hold_oos.py"),
               encoding="utf-8").read()
    assert "write_json(OUTPUT, out)" in src
    assert "json.dump(" not in src
