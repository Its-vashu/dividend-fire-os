"""
Tests for the run-health observability layer (Backlog Item #1):
  - shared/engine_registry.py   (the single source of truth for engine metadata/criticality)
  - engines/analysis/system_health.classify_status  (5-state: FRESH/WARNING/STALE/FAILED/UNKNOWN)
  - engines/analysis/system_health._load_run_status  (execution-log ingest)
All pure-logic, network-free, deterministic.
"""
import json
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import engine_registry as reg
from engines.analysis import system_health as sh


def test_registry_wellformed():
    engines = reg.all_engines()
    ids = [e["id"] for e in engines]
    assert len(ids) == len(set(ids)), "engine ids must be unique"
    required = {"id", "module", "artifact", "label", "criticality", "cadence", "fresh_days", "warn_days"}
    for e in engines:
        assert required <= set(e), f"{e.get('id')} missing keys"
        assert e["criticality"] in ("core", "best_effort")
        # "monthly" added 28-Aug-2026 for lookthrough_overlap: its real inputs (NSE index
        # constituent lists, AMC category membership) reconstitute at most quarterly, so a
        # weekly re-run is honestly wasted work, not a stricter guard.
        assert e["cadence"] in ("daily", "weekly", "monthly")
        assert isinstance(e["artifact"], str) and e["artifact"]
        assert e["fresh_days"] <= e["warn_days"], f"{e['id']} fresh_days > warn_days"
    assert reg.core_ids(), "must have at least one core engine"
    assert reg.watched() == engines, "every registry entry currently has an artifact"


def test_by_id():
    assert reg.by_id("networth")["criticality"] == "core"
    assert reg.by_id("nse_universe")["criticality"] == "best_effort"
    assert reg.by_id("does_not_exist") is None


def test_classify_status_five_states():
    c = sh.classify_status
    assert c(0, 2, 4, None) == "FRESH"
    assert c(2, 2, 4, None) == "FRESH"        # inclusive boundary
    assert c(3, 2, 4, None) == "WARNING"
    assert c(4, 2, 4, None) == "WARNING"      # inclusive boundary
    assert c(5, 2, 4, None) == "STALE"
    assert c(None, 2, 4, None) == "UNKNOWN"   # no parseable date / no info


def test_classify_status_failed_precedence():
    c = sh.classify_status
    # a this-run crash is FAILED even if an older artifact is still fresh (silent-staleness warning)
    assert c(0, 2, 4, "failed") == "FAILED"
    assert c(99, 2, 4, "failed") == "FAILED"
    assert c(0, 2, 4, "ok") == "FRESH"


def test_classify_status_run_only_no_artifact():
    c = sh.classify_status
    assert c(None, 2, 4, "ok", has_artifact=False) == "FRESH"
    assert c(None, 2, 4, "failed", has_artifact=False) == "FAILED"
    assert c(None, 2, 4, None, has_artifact=False) == "UNKNOWN"


def test_load_run_status_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "RUN_STATUS_FILE", str(tmp_path / "missing.json"))
    assert sh._load_run_status() == {}


def test_load_run_status_latest_wins(tmp_path, monkeypatch):
    f = tmp_path / "rs.json"
    f.write_text(json.dumps({"engines": [
        {"id": "x", "status": "ok"},
        {"id": "x", "status": "failed"},   # later record for same id wins
        {"id": "y", "status": "ok"},
    ]}), encoding="utf-8")
    monkeypatch.setattr(sh, "RUN_STATUS_FILE", str(f))
    m = sh._load_run_status()
    assert m["x"]["status"] == "failed"
    assert m["y"]["status"] == "ok"
