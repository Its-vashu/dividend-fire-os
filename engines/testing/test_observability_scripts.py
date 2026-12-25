"""
Regression tests for the observability BACKBONE scripts (Reliability).

These two scripts are the silent-failure safety net for the daily cron, but had NO
committed coverage. Their behaviour was verified once by hand; this locks it in:

  scripts/run_engine.py       — CAPTURE layer: runs a child, records ok/failed to
                                $RUN_STATUS (atomic), and ALWAYS exits 0 (best-effort).
  scripts/cron_health_alert.py— FAIL-LOUD gate: exits 1 iff a CORE artifact is
                                FAILED/STALE or the health artifact is missing; else 0.

Network-free + hermetic: children are tiny inline python; the health artifact is a temp
file; DATABASE_URL is redirected to a temp SQLite so the alert-log write can never touch
the real investment_ai.db (and notifications stay muted by default -> no HTTP).
"""
import json
import os
import subprocess
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PY = sys.executable


def _run(script, args, env_extra):
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run(
        [PY, os.path.join(_ROOT, script), *args],
        cwd=_ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


# --------------------------------------------------------------- run_engine.py
def test_run_engine_captures_child_failure(tmp_path):
    rs = tmp_path / "rs.json"
    p = _run("scripts/run_engine.py",
             ["demofail", "--", PY, "-c", "import sys; sys.exit(3)"],
             {"RUN_STATUS": str(rs)})
    assert p.returncode == 0, "wrapper must exit 0 even when the child crashes"
    rec = json.loads(rs.read_text(encoding="utf-8"))["engines"][-1]
    assert rec["status"] == "failed" and rec["returncode"] == 3
    assert not (tmp_path / "rs.json.tmp").exists(), "atomic write left a .tmp behind"


def test_run_engine_records_success_and_appends(tmp_path):
    rs = tmp_path / "rs.json"
    _run("scripts/run_engine.py", ["a", "--", PY, "-c", "print(1)"], {"RUN_STATUS": str(rs)})
    _run("scripts/run_engine.py", ["b", "--", PY, "-c", "print(1)"], {"RUN_STATUS": str(rs)})
    recs = json.loads(rs.read_text(encoding="utf-8"))["engines"]
    assert len(recs) == 2 and all(r["status"] == "ok" for r in recs)


def test_run_engine_bad_invocation_never_breaks_cron(tmp_path):
    # no '--' separator -> usage error, but must still exit 0 (best-effort cron contract)
    p = _run("scripts/run_engine.py", ["noseparator"], {"RUN_STATUS": str(tmp_path / "rs.json")})
    assert p.returncode == 0


# --------------------------------------------------------- cron_health_alert.py
def _write_health(tmp_path, detail, verdict="X", score=0):
    f = tmp_path / "health.json"
    f.write_text(json.dumps(
        {"verdict": verdict, "health_score": score, "artifacts": {"detail": detail}}),
        encoding="utf-8")
    return f


def _cron(tmp_path, health_path):
    return _run("scripts/cron_health_alert.py", [], {
        "SYSTEM_HEALTH_FILE": str(health_path),
        # redirect any alert-log write to a throwaway DB (never the real one)
        "DATABASE_URL": "sqlite:///" + str(tmp_path / "t.db").replace("\\", "/"),
    })


def test_cron_missing_artifact_fails_loud(tmp_path):
    assert _cron(tmp_path, tmp_path / "nope.json").returncode == 1


def test_cron_core_failed_fails(tmp_path):
    f = _write_health(tmp_path, [
        {"id": "networth", "criticality": "core", "status": "FAILED", "run": {"exception": "boom"}}])
    assert _cron(tmp_path, f).returncode == 1


def test_cron_core_stale_fails(tmp_path):
    f = _write_health(tmp_path, [
        {"id": "x", "criticality": "core", "status": "STALE", "age_days": 9, "warn_days": 3}])
    assert _cron(tmp_path, f).returncode == 1


def test_cron_healthy_passes_and_ignores_best_effort_stale(tmp_path):
    f = _write_health(tmp_path, [
        {"id": "networth", "criticality": "core", "status": "FRESH"},
        {"id": "y", "criticality": "best_effort", "status": "STALE"}], verdict="HEALTHY", score=100)
    assert _cron(tmp_path, f).returncode == 0
