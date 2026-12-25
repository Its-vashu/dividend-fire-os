"""D1 — Rule #67 PROVENANCE on the five core evidence artifacts, + a repo-wide
artifact_type vocabulary guard.

WHY THIS EXISTS
---------------
Every Rule #65 accuracy claim in this repo cites one of five files:

    outputs/reports/dip_hold_oos.json          dip-hold base rates (a random entry beats them)
    outputs/reports/walkforward_results.json   walk-forward hit rates of the direction signals
    outputs/reports/edge_finder.json           per-(strategy, stock, TF) win rates
    outputs/reports/edge_health.json           the decay watchdog verdict
    outputs/reports/forward_test_verdict.json  the Rule #56/#57 real-money gate

Until D1 none of them carried a `_meta` block, so a reader (person or program) could not
tell canonical from derived, who wrote the file, or when the numbers were last
verified. These are precisely the money-grade files where that matters most — the
23-Jun-2026 Rule #67 incident was exactly this failure mode on a different KPI.

WHAT IS GUARDED
---------------
1. Each of the five artifacts on disk carries a `_meta` with a VALID artifact_type,
   a `generated_by` pointing at its real writer, `schema_version` and `last_verified`.
2. Repo-wide: ANY artifact under outputs/ that carries a `_meta` uses only a value
   from the KNOWN vocabulary — so a typo ("cannonical", "projektion") fails loudly
   instead of silently creating a new, meaningless provenance class.
3. The five producer engines actually EMIT the block (not just the on-disk copies):
   each run()/build_verdict() is exercised offline with its loaders stubbed.

ON THE VOCABULARY
-----------------
Rule #67 names five types: canonical | projection | historical | deprecated |
canonical-adjacent. Three MORE are already in production use across ~80 artifacts,
written by other engines (`research` x17, `derived` x10,
`policy` x5 call sites as of 20-Jul-2026). This guard therefore enforces the union
— a CLOSED set, which is what makes a typo fail — and keeps the two groups separate
so the five core evidence artifacts can be held to the Rule #67 five specifically.

Fully offline: no network, no yfinance, and nothing outside tmp_path is written.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.testing.sample_artifacts import sample_root, write_kpi_files  # noqa: E402
from shared.canonical import meta_block  # noqa: E402

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_OUTPUTS = os.path.join(_ROOT, "outputs")

# --- the vocabulary (see module docstring) -----------------------------------
RULE67_TYPES = frozenset({
    "canonical",            # THE single source of truth for its KPI
    "canonical-adjacent",   # own verdict, but reads canonical values rather than recomputing
    "projection",           # forward-looking / what-if; never a real value under a real name
    "historical",           # a frozen past snapshot
    "deprecated",           # kept for history, not to be read
})
# Already in production use by other engines; included so the set stays
# CLOSED (a closed set is what makes a typo'd type fail) without weakening anything.
EXTENSION_TYPES = frozenset({"research", "derived", "policy"})
VALID_TYPES = RULE67_TYPES | EXTENSION_TYPES

REQUIRED_META_FIELDS = ("artifact_type", "generated_by", "schema_version", "last_verified")

# artifact -> (expected artifact_type, expected generated_by)
CORE_EVIDENCE_ARTIFACTS = {
    "dip_hold_oos.json": ("canonical", "engines/validation/dip_hold_oos.py"),
    "walkforward_results.json": ("canonical", "engines/validation/walkforward_validator.py"),
    "edge_finder.json": ("canonical-adjacent", "engines/validation/edge_finder.py"),
    "edge_health.json": ("canonical-adjacent", "engines/validation/edge_health_monitor.py"),
    "forward_test_verdict.json": ("canonical", "engines/validation/forward_test_verdict.py"),
}
# Derived artifacts must name the file that IS canonical for the numbers they echo.
EXPECTED_CANONICAL_SOURCE = {
    "edge_finder.json": "outputs/reports/dip_hold_oos.json",
    "edge_health.json": "outputs/reports/dip_hold_oos.json",
}


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ============================================================================
# 1. the five core evidence artifacts on disk
# ============================================================================
@pytest.mark.parametrize("name", sorted(CORE_EVIDENCE_ARTIFACTS))
def test_core_evidence_artifact_carries_valid_meta(name):
    path = os.path.join(_OUTPUTS, "reports", name)
    if not os.path.exists(path):
        # All five are git-tracked today, so this branch should not fire on a normal
        # checkout. It exists because ABSENCE is a freshness/liveness problem owned by
        # system_health + the cron fail-loud gate, NOT a provenance problem. What this
        # guard asserts is narrower and absolute: a file that EXISTS must be stamped.
        pytest.skip(f"{name} not present in this working tree")

    data = _load(path)
    assert isinstance(data, dict), f"{name}: top level must be a JSON object"

    meta = data.get("_meta")
    assert isinstance(meta, dict), (
        f"{name} has NO _meta block — a Rule #65 evidence artifact must declare its "
        f"provenance (artifact_type / generated_by / last_verified)")

    for field in REQUIRED_META_FIELDS:
        assert meta.get(field), f"{name}: _meta.{field} missing or empty"

    expected_type, expected_writer = CORE_EVIDENCE_ARTIFACTS[name]
    assert meta["artifact_type"] in RULE67_TYPES, (
        f"{name}: artifact_type {meta['artifact_type']!r} is not one of the Rule #67 "
        f"five {sorted(RULE67_TYPES)}")
    assert meta["artifact_type"] == expected_type, (
        f"{name}: expected artifact_type {expected_type!r}, got {meta['artifact_type']!r}")
    assert meta["generated_by"] == expected_writer, (
        f"{name}: expected generated_by {expected_writer!r}, got {meta['generated_by']!r}")

    # the declared writer must actually exist in the repo (no phantom provenance)
    assert os.path.exists(os.path.join(_ROOT, meta["generated_by"])), (
        f"{name}: _meta.generated_by points at a non-existent file {meta['generated_by']!r}")


@pytest.mark.parametrize("name", sorted(EXPECTED_CANONICAL_SOURCE))
def test_derived_evidence_artifact_cites_its_canonical_source(name):
    """Rule #67: a non-canonical artifact must CITE the canonical file for the values
    it echoes, so nobody mistakes a copy for the source of truth."""
    path = os.path.join(_OUTPUTS, "reports", name)
    if not os.path.exists(path):
        pytest.skip(f"{name} not present in this working tree (gitignored artifact)")
    meta = _load(path).get("_meta") or {}
    assert meta.get("canonical_source") == EXPECTED_CANONICAL_SOURCE[name], (
        f"{name}: _meta.canonical_source must be "
        f"{EXPECTED_CANONICAL_SOURCE[name]!r}, got {meta.get('canonical_source')!r}")
    assert os.path.exists(os.path.join(_ROOT, EXPECTED_CANONICAL_SOURCE[name])), (
        f"{name} cites a canonical source that does not exist on disk")


def test_no_core_evidence_artifact_is_silently_dropped_from_this_guard():
    """If a sixth evidence artifact appears next to these, it should be added here
    deliberately — this pins the current five so the list can't rot unnoticed."""
    assert set(CORE_EVIDENCE_ARTIFACTS) == {
        "dip_hold_oos.json", "walkforward_results.json", "edge_finder.json",
        "edge_health.json", "forward_test_verdict.json",
    }


# ============================================================================
# 2. repo-wide vocabulary guard
# ============================================================================
def _json_files(folder):
    for dirpath, _dirnames, filenames in os.walk(folder):
        for fn in filenames:
            if fn.endswith(".json"):
                yield os.path.join(dirpath, fn)


def test_every_meta_in_outputs_uses_a_known_artifact_type(tmp_path):
    """A typo'd artifact_type anywhere under outputs/ fails LOUDLY here.

    A fresh clone has no outputs/, so the main writers also run once on made-up inputs and
    their files are checked together with whatever outputs/ holds.

    Only top-level `_meta` blocks are inspected — nested `artifact_type` keys (e.g.
    canonical_registry.json's `derived_artifacts` map) describe OTHER files and are
    a different, documented structure.
    """
    with sample_root(tmp_path):
        write_kpi_files()
    offenders = []
    checked = 0
    for path in [*_json_files(_OUTPUTS), *_json_files(tmp_path / "outputs")]:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue                       # unreadable/partial file: not this guard's job
        if not isinstance(data, dict):
            continue
        meta = data.get("_meta")
        if not isinstance(meta, dict):
            continue                       # _meta is recommended, not yet universal
        checked += 1
        atype = meta.get("artifact_type")
        if atype not in VALID_TYPES:
            offenders.append(f"{os.path.relpath(path, _ROOT)} -> {atype!r}")

    assert checked > 0, "found no _meta-bearing artifacts under outputs/ — guard is inert"
    assert not offenders, (
        "artifact_type outside the known vocabulary "
        f"{sorted(VALID_TYPES)}:\n  " + "\n  ".join(offenders))


def test_vocabulary_is_closed_so_a_typo_cannot_pass():
    """Sanity: the guard's own predicate rejects near-miss typos."""
    for typo in ("cannonical", "canonical ", "Canonical", "projektion", "", None):
        assert typo not in VALID_TYPES


def test_meta_block_helper_emits_the_required_shape():
    m = meta_block("canonical", "engines/validation/dip_hold_oos.py")
    assert m["artifact_type"] in RULE67_TYPES
    for field in REQUIRED_META_FIELDS:
        assert m.get(field)
    assert "canonical_source" not in m                     # omitted unless asked for

    d = meta_block("canonical-adjacent", "engines/validation/edge_health_monitor.py",
                   canonical_source="outputs/reports/dip_hold_oos.json")
    assert d["canonical_source"] == "outputs/reports/dip_hold_oos.json"


# ============================================================================
# 3. the producers actually emit the block (offline, loaders stubbed)
# ============================================================================
def _assert_meta(payload, artifact_type, writer, canonical_source=None):
    meta = payload.get("_meta")
    assert isinstance(meta, dict), f"{writer} did not emit a _meta block"
    assert meta["artifact_type"] == artifact_type
    assert meta["generated_by"] == writer
    for field in REQUIRED_META_FIELDS:
        assert meta.get(field)
    assert meta.get("canonical_source") == canonical_source


def test_dip_hold_oos_run_emits_meta(tmp_path, monkeypatch):
    import numpy as np
    from engines.validation import dip_hold_oos as dho

    # synthetic loader: MIN_STOCKS flat series, no dips -> zero trades, no network.
    flat = {"c": np.full(300, 100.0), "hi": np.full(300, 100.0)}
    monkeypatch.setattr(dho, "_load",
                        lambda: {f"S{i}": dict(flat) for i in range(dho.MIN_STOCKS)})
    out_path = tmp_path / "dip_hold_oos.json"
    monkeypatch.setattr(dho, "OUTPUT", str(out_path))

    out = dho.run()
    _assert_meta(out, "canonical", "engines/validation/dip_hold_oos.py")
    _assert_meta(_load(out_path), "canonical", "engines/validation/dip_hold_oos.py")
    # additive only: the KPI-bearing keys are untouched
    assert out["results"] and out["stocks"] == dho.MIN_STOCKS


def test_walkforward_run_emits_meta(tmp_path, monkeypatch):
    from engines.validation import walkforward_validator as wf

    canned = {15: [{"outcome": "WIN", "date": "a", "symbol": "X"}], 30: [], 60: [], 90: []}
    monkeypatch.setattr(wf, "_load_universe",
                        lambda stocks=None: {k: (None, None) for k in "ABC"})
    monkeypatch.setattr(wf, "aggregate_walkforward", lambda data: canned)
    log = tmp_path / "walkforward_results.json"
    monkeypatch.setattr(wf, "WALKFORWARD_LOG", str(log))

    out = wf.run(stocks=["ignored"])
    _assert_meta(out, "canonical", "engines/validation/walkforward_validator.py")
    _assert_meta(_load(log), "canonical", "engines/validation/walkforward_validator.py")
    assert out["avg_hit_rate"] == 100.0            # math unchanged by the stamp


def test_edge_finder_run_emits_meta_and_cites_canonical(tmp_path, monkeypatch):
    from engines.validation import edge_finder as ef

    cell = {"strategy": "dip_hold_3.0pct_180d", "stock": "COALINDIA", "tf": "180d_hold",
            "win_rate": 90.0, "trades": 20, "wins": 18, "losses": 2, "avg_days_to_win": 12}
    monkeypatch.setattr(ef, "segment_signal_engine", lambda symbols=None: [])
    monkeypatch.setattr(ef, "segment_profit_assured",
                        lambda symbols=None, target_pct=3.0, max_hold_days=180: [dict(cell)])
    out_file = tmp_path / "edge_finder.json"
    monkeypatch.setattr(ef, "OUTPUT_FILE", str(out_file))

    out = ef.run()
    _assert_meta(out, "canonical-adjacent", "engines/validation/edge_finder.py",
                 canonical_source=ef.CANONICAL_EDGE_SOURCE)
    _assert_meta(_load(out_file), "canonical-adjacent", "engines/validation/edge_finder.py",
                 canonical_source=ef.CANONICAL_EDGE_SOURCE)
    assert ef.CANONICAL_EDGE_SOURCE == "outputs/reports/dip_hold_oos.json"
    assert out["deploy_whitelist"][0]["stock"] == "COALINDIA"


def test_edge_health_run_emits_meta_and_cites_canonical(tmp_path, monkeypatch):
    from engines.validation import edge_health_monitor as ehm

    oos = tmp_path / "dip_hold_oos.json"
    oos.write_text(json.dumps({
        "generated": "2026-07-19T10:00:00",
        "results": [{"target_pct": 3.0,
                     "full": {"trades": 500, "win_rate_pct": 92.6,
                              "avg_days_to_resolve": 14.0, "net_pct_per_trade": 1.24},
                     "first_half": {"trades": 200, "win_rate_pct": 97.6,
                                    "avg_days_to_resolve": 12.0, "net_pct_per_trade": 2.10},
                     "second_half": {"trades": 300, "win_rate_pct": 89.4,
                                     "avg_days_to_resolve": 11.0, "net_pct_per_trade": 0.69}}],
    }), encoding="utf-8")
    out_path = tmp_path / "edge_health.json"
    monkeypatch.setattr(ehm, "OOS_ARTIFACT", str(oos))
    monkeypatch.setattr(ehm, "HOLD_LEDGER", str(tmp_path / "no_ledger.jsonl"))
    monkeypatch.setattr(ehm, "OUTPUT", str(out_path))

    out = ehm.run()
    _assert_meta(out, "canonical-adjacent", "engines/validation/edge_health_monitor.py",
                 canonical_source="outputs/reports/dip_hold_oos.json")
    _assert_meta(_load(out_path), "canonical-adjacent",
                 "engines/validation/edge_health_monitor.py",
                 canonical_source="outputs/reports/dip_hold_oos.json")
    assert out["status"] == "HEALTHY"               # classification unchanged by the stamp


def test_forward_test_verdict_emits_meta():
    from engines.validation import forward_test_verdict as ftv

    out = ftv.build_verdict()                       # pure: reads local ledgers only
    _assert_meta(out, "canonical", "engines/validation/forward_test_verdict.py")
    assert "gate_definition" in out and "generated" in out   # A1 required keys survive


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
