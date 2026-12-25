"""Tests for engines/analysis/system_health.py (pure freshness + ledger structure)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import system_health as sh


def test_classify_freshness():
    assert sh.classify_freshness(0, 2) == "FRESH"
    assert sh.classify_freshness(2, 2) == "FRESH"        # inclusive
    assert sh.classify_freshness(5, 2) == "STALE"
    assert sh.classify_freshness(None, 2) == "MISSING"


def test_scan_engines_finds_wired_and_total():
    eng = sh.scan_engines()
    assert eng["total"] > 0
    assert eng["wired"] + eng["orphaned"] == eng["total"]
    # deep_value_alert is definitely wired (in the cron) -> wired ratio non-trivial
    assert eng["wired"] >= 1


def test_build_shape():
    out = sh.build(write=False)
    assert out["verdict"] in ("HEALTHY", "WATCH", "DEGRADED")
    assert 0 <= out["health_score"] <= 100
    # validated_edges reflects forward_test_verdict.json's OWN dip_hold verdict, not a
    # hardcoded 1 - as of 28-Aug-2026 that artifact says FALSIFIED, so the
    # honest current answer is 0. See the FALSIFIED-edge tests below for both directions.
    assert out["validated_edges"] in (0, 1)
    assert "engines wired" in out["honest_statement"]
    assert "detail" in out["artifacts"] and len(out["artifacts"]["detail"]) >= 8


# =====================================================================================
# FALSIFIED EDGE — system_health.py's honest_statement/validated_edges must follow
# forward_test_verdict.json (loaded by the module as `fv`). A hardcoded "ONE validated edge
# (dip-hold +3%)" goes stale: that file has said "FALSIFIED — a matched RANDOM entry beats this
# edge" since 27-Aug-2026. It is the artifact that everything else quotes.
# =====================================================================================
def _fv(**strategies):
    return {"gate_definition": {"min_resolved": 30, "min_win_rate_pct": 60.0},
           "strategies": {"dip_hold": strategies}}


def test_honest_statement_says_falsified_when_the_verdict_says_falsified(monkeypatch):
    monkeypatch.setattr(sh, "_load", lambda rel: (
        _fv(resolved=163, win_rate_wilson_lb95_pct=97.7,
            gate={"gate_met": False},
            what_is_missing=["dip_hold: FALSIFIED - OOS-falsified: a matched RANDOM "
                             "entry beats this edge - dip net 0.865%/trade vs random "
                             "1.905%/trade (z -4.92, p 0.0, n 1382)."])
        if "forward_test_verdict" in rel else None))
    out = sh.build(write=False)
    assert "FALSIFIED" in out["honest_statement"]
    assert "ONE validated edge" not in out["honest_statement"]
    assert out["validated_edges"] == 0


def test_honest_statement_says_validated_only_if_the_gate_is_actually_met(monkeypatch):
    """Proves this is genuinely dynamic, not just permanently hardcoded to 'never
    validated' — if the strategy ever legitimately passes the gate, this must say so."""
    monkeypatch.setattr(sh, "_load", lambda rel: (
        _fv(resolved=45, win_rate_wilson_lb95_pct=71.2,
            gate={"gate_met": True}, what_is_missing=[])
        if "forward_test_verdict" in rel else None))
    out = sh.build(write=False)
    assert "forward-test gate is met" in out["honest_statement"].lower()
    assert "FALSIFIED" not in out["honest_statement"]
    assert out["validated_edges"] == 1


def test_honest_statement_degrades_honestly_when_gate_not_met_but_not_falsified(monkeypatch):
    """gate_met=False for an ordinary reason (not enough resolved trades yet) is NOT the
    same claim as FALSIFIED - must not say either 'validated' or 'FALSIFIED' wrongly."""
    monkeypatch.setattr(sh, "_load", lambda rel: (
        _fv(resolved=12, win_rate_wilson_lb95_pct=None,
            gate={"gate_met": False}, what_is_missing=["only 12 resolved, need 30"])
        if "forward_test_verdict" in rel else None))
    out = sh.build(write=False)
    low = out["honest_statement"].lower()
    assert "one validated edge" not in low       # the old bare (positive) claim
    assert "falsified" not in low
    assert out["validated_edges"] == 0


def test_honest_statement_degrades_honestly_when_verdict_artifact_is_missing(monkeypatch):
    monkeypatch.setattr(sh, "_load", lambda rel: None)
    out = sh.build(write=False)          # must not raise
    assert "one validated edge" not in out["honest_statement"].lower()
    assert out["validated_edges"] == 0


def test_watched_artifacts_label_no_longer_asserts_validated():
    """The freshness fallback table (line ~36) described dip_hold_oos.json as 'validated
    edge (weekly)' — a label, not a headline claim, but the same false assertion."""
    label = next(lbl for path, _n, lbl in sh.WATCHED_ARTIFACTS
                if "dip_hold_oos" in path)
    assert "validated" not in label.lower()


def test_the_real_repo_data_today_says_falsified_not_validated():
    """Smoke test against REAL files on disk (Rule #1) - not mocked. As of 28-Aug-2026,
    outputs/reports/forward_test_verdict.json genuinely says FALSIFIED; this module must
    reflect that, not a hardcoded claim."""
    out = sh.build(write=False)
    assert "FALSIFIED" in out["honest_statement"], (
        f"real forward_test_verdict.json says FALSIFIED but honest_statement does not "
        f"reflect it: {out['honest_statement']!r}")
    assert out["validated_edges"] == 0


def test_age_reads_detected_at_and_updated_at_not_just_mtime(monkeypatch, tmp_path):
    """market_regime.json stamps detected_at and the price cache stamps updated_at.
    If _age ignores them it falls to git-bumped mtime and reports weeks-stale data FRESH.
    Both field names must be honoured."""
    for field in ("detected_at", "updated_at"):
        monkeypatch.setattr(sh, "_load", lambda rel, f=field: {f: "2026-07-01T09:00:00"})
        age = sh._age("outputs/cache/whatever.json", "2026-07-20")
        assert age == 19, f"_age must read {field} (got {age}, expected 19)"


# =====================================================================================
# CORE-DOWN SCORE PENALTY (11-Sep-2026) — the score must move in the SAME direction as
# the verdict. Before this, a single CORE engine FAILED/STALE barely moved a 67-artifact
# freshness mean, so system_health could print "WATCH" next to 95/100 and the alarm read
# as reassurance (the cron drifted unattended 03->11 Sep 2026 with nobody noticing).
# These tests pin: (a) a dead core engine forces the score under HEALTHY_FLOOR, (b) a
# clean all-fresh run still scores >= 95, (c) best_effort engines do NOT trigger it.
# =====================================================================================
_LEDGER = {"total": 102, "wired": 95, "orphaned": 7, "orphaned_list": []}


def _stub_entries(n=10, criticality="core"):
    return [{"id": f"e{i}", "artifact": f"outputs/reports/e{i}.json", "label": f"engine {i}",
             "criticality": criticality, "fresh_days": 2, "warn_days": 4} for i in range(n)]


def _stub_run(monkeypatch, entries=None, ages=None, run_status=None):
    """All artifacts fresh (age 0) unless `ages` overrides a specific file, with a fixed
    engine ledger so the score is deterministic and the test is about the penalty only."""
    ages = ages or {}
    monkeypatch.setattr(sh, "_entries", lambda: entries if entries is not None else _stub_entries())
    monkeypatch.setattr(sh, "_age", lambda rel, today: ages.get(rel, 0))
    monkeypatch.setattr(sh, "scan_engines", lambda: dict(_LEDGER))
    monkeypatch.setattr(sh, "_load_run_status", lambda: run_status or {})


def test_all_fresh_run_still_scores_at_least_95(monkeypatch):
    """The penalty must not punish a healthy system: nothing down -> unchanged high score."""
    _stub_run(monkeypatch)
    out = sh.build(write=False)
    assert out["artifacts"]["core_down"] == []
    assert out["health_score"] >= 95, out["health_score"]
    assert out["verdict"] == "HEALTHY"


def test_one_core_engine_failed_drops_score_below_healthy_floor(monkeypatch):
    """A synthetic CORE engine FAILED this run (execution log) while its artifact is still
    fresh — exactly the silent-drift case. Score must fall below the HEALTHY floor and the
    verdict must not read healthy."""
    _stub_run(monkeypatch, run_status={"e3": {"status": "failed", "duration_s": 0.4,
                                              "exception": "RuntimeError: boom"}})
    out = sh.build(write=False)
    assert out["artifacts"]["failed"] == ["engine 3"]
    assert out["artifacts"]["core_down"] == ["engine 3"]
    assert out["health_score"] < sh.HEALTHY_FLOOR, out["health_score"]
    assert out["health_score"] < 80                      # the human-readable "looks fine" line
    assert out["verdict"] in ("WATCH", "DEGRADED"), out["verdict"]


def test_core_stale_artifact_also_drops_the_score(monkeypatch):
    """STALE counts as core_down too (not just FAILED) — a rotting artifact is the other
    half of silent drift."""
    _stub_run(monkeypatch, ages={"outputs/reports/e1.json": 30})
    out = sh.build(write=False)
    assert out["artifacts"]["core_down"] == ["engine 1"]
    assert out["health_score"] < sh.HEALTHY_FLOOR, out["health_score"]
    assert out["verdict"] in ("WATCH", "DEGRADED")


def test_more_core_engines_down_scores_strictly_worse(monkeypatch):
    """The penalty is per dead engine, so 3 down must read worse than 1 down — otherwise
    a worsening outage looks identical on the dashboard."""
    _stub_run(monkeypatch, run_status={"e3": {"status": "failed"}})
    one = sh.build(write=False)["health_score"]
    _stub_run(monkeypatch, run_status={"e3": {"status": "failed"}, "e4": {"status": "failed"},
                                       "e5": {"status": "failed"}})
    three = sh.build(write=False)["health_score"]
    assert three < one, (three, one)
    assert three >= 0


def test_best_effort_engine_down_does_not_trigger_the_core_penalty(monkeypatch):
    """best_effort engines are network-flaky by design and never page (engine_registry
    docstring) — they must not be punished with the core block, only by freshness."""
    entries = _stub_entries(criticality="best_effort")
    _stub_run(monkeypatch, entries=entries, run_status={"e3": {"status": "failed"}})
    out = sh.build(write=False)
    assert out["artifacts"]["failed"] == ["engine 3"]
    assert out["artifacts"]["core_down"] == []
    assert out["health_score"] >= sh.HEALTHY_FLOOR      # freshness dip only, no block
    assert out["verdict"] == "HEALTHY"


def test_score_and_verdict_never_disagree_in_direction(monkeypatch):
    """The invariant this fix exists for: a non-HEALTHY verdict can never sit next to a
    score that reads healthy (>= HEALTHY_FLOOR)."""
    for run_status in ({}, {"e0": {"status": "failed"}},
                       {"e0": {"status": "failed"}, "e1": {"status": "failed"}}):
        _stub_run(monkeypatch, run_status=run_status)
        out = sh.build(write=False)
        if out["verdict"] != "HEALTHY":
            assert out["health_score"] < sh.HEALTHY_FLOOR, (out["verdict"], out["health_score"])
        else:
            assert out["health_score"] >= sh.HEALTHY_FLOOR
