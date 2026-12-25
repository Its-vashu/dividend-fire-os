"""
Guard — the post-edit rebuild pipeline (engines/orchestration/rebuild_after_edit.py).

What this suite protects, in priority order:

  1. THE ORDER IS DERIVED, NOT A SECOND LIST. The authoritative run order lives in
     .github/workflows/autonomous_daily.yml. If this module ever grows its own hardcoded
     ordering that disagrees with the cron, the artifacts get rebuilt in the wrong
     sequence (answer_pack reading a pre-edit money_cockpit, say) and nothing says so.
     Tests here feed a SCRAMBLED synthetic workflow in and assert the plan followed it.

  2. A FAILURE IS NEVER DRESSED UP AS A SUCCESS (Rule #30). One engine dying must not
     abort the rest, and every engine downstream of it must be marked `skipped` — not run
     on pre-edit inputs and reported `ok`. This repo has the scar (market_context reported
     `ok` for 71 days with a dead section), so it is tested, not assumed.

  3. THE LOCK IS REAL BUT NOT A DEADLOCK. Two rebuilds cannot interleave; a lock left
     behind by a crashed run is reclaimable.

  4. DRY RUN RUNS NOTHING. Not "runs something harmless" — nothing.

Offline and hermetic: every test injects a stub runner, so no engine subprocess is ever
started, no network is touched and no real artifact under outputs/ is written (artifact
and lock paths are redirected into tmp_path).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.orchestration import rebuild_after_edit as reb  # noqa: E402
from shared import engine_registry as registry               # noqa: E402


# --------------------------------------------------------------------- helpers
def _paths(tmp_path):
    """(lock_path, artifact_path) inside tmp — never the real outputs/."""
    return str(tmp_path / ".rebuild.lock"), str(tmp_path / "last_rebuild.json")


def _ok_runner(calls):
    def run(cmd, timeout_s):
        calls.append(cmd)
        return 0, ""
    return run


def _failing_runner(calls, fail_ids):
    """Fails any command whose text contains one of `fail_ids`."""
    def run(cmd, timeout_s):
        calls.append(cmd)
        for token in fail_ids:
            if token in cmd:
                return 1, f"boom in {token}"
        return 0, ""
    return run


def _explode_runner(cmd, timeout_s):  # pragma: no cover - must never be called
    raise AssertionError(f"runner was called for {cmd!r} but should not have been")


def _engine_ids(result_or_plan):
    steps = result_or_plan["steps"]
    return [s["id"] for s in steps if s["id"] not in ("live_prices", "mobile_sync")]


# ------------------------------------------------------- 1. order is DERIVED
def test_workflow_steps_parse_in_document_order_and_ignore_comments():
    text = "\n".join([
        "          python scripts/run_engine.py networth -- python shared/networth.py",
        "          # python scripts/run_engine.py ghost -- python ghost.py",
        "          python scripts/run_engine.py canonical -- python shared/canonical.py",
    ])
    assert reb.workflow_steps(text) == [
        ("networth", "python shared/networth.py"),
        ("canonical", "python shared/canonical.py"),
    ]


def test_real_workflow_is_parseable_and_non_trivial():
    steps = reb.workflow_steps()
    assert len(steps) > 30, "the authoritative workflow stopped parsing — order would be lost"
    assert all(cmd.startswith("python ") for _i, cmd in steps)


def test_plan_order_follows_the_workflow_even_when_scrambled():
    """The plan is a FILTER over the workflow's order, never its own ordering."""
    members = [i for i in ("networth", "money_cockpit", "dividend_roadmap_tracker",
                           "position_engine", "answer_pack")]
    scrambled = list(reversed(members))
    text = "\n".join(
        f"          python scripts/run_engine.py {m} -- python fake/{m}.py" for m in scrambled)
    got = _engine_ids(reb.plan(text=text))
    assert got == scrambled, (
        "plan() did not follow the workflow order — it is using a second, divergent list")


def test_plan_against_the_real_workflow_is_a_subsequence_of_it():
    wf_ids = [i for i, _ in reb.workflow_steps()]
    planned = _engine_ids(reb.plan())
    # every planned step exists in the workflow, and their relative order is preserved
    it = iter(wf_ids)
    assert all(any(w == p for w in it) for p in planned), (
        "planned steps are not a subsequence of the workflow order")


def test_answer_pack_runs_after_everything_that_feeds_it():
    """answer_pack only copies numbers others computed — running it early bakes in
    pre-edit values under a fresh timestamp, which is the exact Rule #67 lie."""
    planned = _engine_ids(reb.plan())
    assert "answer_pack" in planned
    ap = planned.index("answer_pack")
    feeders = set(registry.by_id("answer_pack")["reads"]) & set(planned)
    assert feeders, "answer_pack lost its declared inputs — the guard would be inert"
    for f in feeders:
        assert planned.index(f) < ap, f"{f} runs after answer_pack"


def test_repeated_workflow_steps_are_kept_not_collapsed():
    """goal_timeline deliberately runs twice in the cron (before and after the allocation
    policies). Collapsing it would silently change what adopted_allocation reflects."""
    planned = _engine_ids(reb.plan())
    assert planned.count("goal_timeline") == 2


# ------------------------------------------------- 2. membership is DERIVED
def test_direct_holdings_readers_are_found_by_source_not_by_hand():
    direct = reb.direct_holdings_readers()
    for eid in ("drawdown_lens", "earnings_quality", "networth", "position_engine"):
        assert eid in direct, f"{eid} reads holdings but was not detected"
    # drawdown_lens and earnings_quality read holdings.json while their registry `reads`
    # field says nothing at all — the source grep is the ONLY thing that catches them, and
    # a hand-written membership list is exactly what would have missed them.
    for eid in ("drawdown_lens", "earnings_quality"):
        assert not (registry.by_id(eid).get("reads") or []), (
            f"{eid} now declares its inputs — update this guard's example, the grep still "
            f"has to cover whatever is left undeclared")


def test_membership_closes_transitively_over_the_registry_graph():
    members = reb.member_ids()
    # money_cockpit never touches holdings.json directly in its `reads`; it is in because
    # it reads networth + dividend_roadmap_tracker, which do.
    for eid in ("money_cockpit", "goal_timeline", "allocation_drift", "cfo_report",
                "answer_pack", "dividend_salary_calendar", "dividend_reconcile"):
        assert eid in members, f"{eid} should be holdings-dependent via the reads graph"


def test_forced_includes_carry_a_stated_reason_and_are_planned():
    planned = set(_engine_ids(reb.plan()))
    for eid, why in reb.ALSO_INCLUDE.items():
        assert why.strip(), f"{eid} is force-included with no reason"
        assert eid in planned, f"{eid} is declared force-included but never planned"


def test_exclusions_are_recorded_with_a_reason_never_silent():
    excluded = reb.plan()["excluded"]
    assert excluded, "nothing excluded — the honesty field would be inert"
    ids = {e["id"] for e in excluded}
    assert {"passive_benchmark", "lookthrough_overlap"} <= ids
    assert all(e["reason"].strip() for e in excluded)


def test_no_planned_step_depends_on_something_outside_the_plan():
    p = reb.plan()
    planned = {s["id"] for s in p["steps"]}
    for step in p["steps"]:
        assert set(step["deps"]) <= planned, f"{step['id']} depends on an unplanned engine"


# --------------------------------------- 3. failures: honest, non-aborting
def test_one_failure_does_not_abort_the_run(tmp_path):
    lock, _art = _paths(tmp_path)
    calls = []
    res = reb.rebuild("t", runner=_failing_runner(calls, ["dividend_roadmap_tracker"]),
                      write=False, with_live_prices=False, with_mobile_sync=False,
                      lock_path=lock)
    ids_after = [s["id"] for s in res["steps"]]
    assert "answer_pack" in ids_after, "the run aborted at the first failure"
    assert any(s["status"] == "ok" for s in res["steps"])


def test_dependents_of_a_failure_are_skipped_never_reported_ok(tmp_path):
    lock, art = _paths(tmp_path)
    calls = []
    res = reb.rebuild("t", runner=_failing_runner(calls, ["shared/networth.py"]),
                      write=True, artifact_path=art, lock_path=lock,
                      with_live_prices=False, with_mobile_sync=False)
    by_id = {}
    for s in res["steps"]:
        by_id.setdefault(s["id"], []).append(s)
    assert by_id["networth"][0]["status"] == "failed"
    # goal_timeline reads networth -> must be skipped, and must NOT have been executed
    gt = by_id["goal_timeline"][0]
    assert gt["status"] == "skipped"
    assert "networth" in gt["error"]
    assert not any("goal_timeline" in c for c in calls), \
        "a dependent of a failed engine was executed on pre-edit inputs"
    # and the cascade continues (allocation_policy reads goal_timeline)
    assert by_id["allocation_policy"][0]["status"] == "skipped"
    assert res["status"] == "degraded" and res["ok"] is False


def test_optional_step_failure_never_fails_the_rebuild(tmp_path):
    lock, art = _paths(tmp_path)
    res = reb.rebuild("t", runner=_failing_runner([], ["live_prices", "sync_pack"]),
                      write=True, artifact_path=art, lock_path=lock,
                      with_live_prices=True, with_mobile_sync=True)
    opt = [s for s in res["steps"] if s.get("optional")]
    assert opt and all(s["status"] == "failed" for s in opt)
    assert res["status"] == "ok" and res["ok"] is True
    assert res["counts"]["failed_optional"] == len(opt)


def test_everything_failing_reports_FAILED_not_degraded(tmp_path):
    lock, art = _paths(tmp_path)
    res = reb.rebuild("t", runner=lambda c, t: (1, "dead"), write=True,
                      artifact_path=art, lock_path=lock,
                      with_live_prices=False, with_mobile_sync=False)
    assert res["status"] == "failed" and res["counts"]["ok"] == 0
    assert reb.cli_report(res)[0] == reb.EXIT_FAILED


def test_artifact_records_failures_honestly(tmp_path):
    lock, art = _paths(tmp_path)
    reb.rebuild("lot added: TESTCO", runner=_failing_runner([], ["shared/networth.py"]),
                write=True, artifact_path=art, lock_path=lock,
                with_live_prices=False, with_mobile_sync=False)
    data = json.loads(open(art, encoding="utf-8").read())
    assert data["reason"] == "lot added: TESTCO"
    assert data["status"] == "degraded" and data["ok"] is False
    failed = [s for s in data["steps"] if s["status"] == "failed"]
    assert failed and failed[0]["id"] == "networth"
    assert "boom" in failed[0]["error"]
    assert data["counts"]["skipped"] > 0
    assert data["_meta"]["artifact_type"] == "historical"
    assert data["_meta"]["generated_by"].endswith("rebuild_after_edit.py")


def test_success_artifact_says_ok_and_lists_every_step(tmp_path):
    lock, art = _paths(tmp_path)
    calls = []
    res = reb.rebuild("edit", runner=_ok_runner(calls), write=True, artifact_path=art,
                      lock_path=lock, with_live_prices=False, with_mobile_sync=False)
    data = json.loads(open(art, encoding="utf-8").read())
    assert data["ok"] is True and data["status"] == "ok"
    assert data["counts"]["ok"] == len(res["steps"]) == len(calls)
    assert reb.cli_report(res)[0] == reb.EXIT_OK


# ------------------------------------------------------------- 4. the lock
def test_a_held_fresh_lock_blocks_a_second_rebuild(tmp_path):
    lock, art = _paths(tmp_path)
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    with open(lock, "w", encoding="utf-8") as f:
        json.dump({"pid": 4242, "started_at": reb._now_iso(), "reason": "first"}, f)
    res = reb.rebuild("second", runner=_explode_runner, write=True,
                      artifact_path=art, lock_path=lock)
    assert res["status"] == "busy" and res["ok"] is False
    assert res["lock"]["held_by"]["pid"] == 4242
    assert not os.path.exists(art), "a BUSY rebuild overwrote the last good record"
    assert reb.cli_report(res)[0] == reb.EXIT_BUSY
    assert os.path.exists(lock), "the busy caller deleted someone else's lock"


def test_a_stale_lock_is_reclaimed_not_a_permanent_deadlock(tmp_path):
    from datetime import datetime, timedelta, timezone
    lock, art = _paths(tmp_path)
    old = (datetime.now(timezone.utc)
           - timedelta(minutes=reb.LOCK_STALE_MINUTES + 5)).isoformat(timespec="seconds")
    with open(lock, "w", encoding="utf-8") as f:
        json.dump({"pid": 1, "started_at": old, "reason": "crashed run"}, f)
    res = reb.rebuild("after crash", runner=_ok_runner([]), write=True,
                      artifact_path=art, lock_path=lock,
                      with_live_prices=False, with_mobile_sync=False)
    assert res["status"] == "ok"
    assert res.get("reclaimed_stale_lock") is True, "a stale lock must be reported, not hidden"


def test_a_corrupt_lock_is_reclaimed(tmp_path):
    lock, art = _paths(tmp_path)
    with open(lock, "w", encoding="utf-8") as f:
        f.write("{not json")
    res = reb.rebuild("after corruption", runner=_ok_runner([]), write=True,
                      artifact_path=art, lock_path=lock,
                      with_live_prices=False, with_mobile_sync=False)
    assert res["status"] == "ok"


def test_lock_is_released_after_a_normal_run(tmp_path):
    lock, art = _paths(tmp_path)
    reb.rebuild("t", runner=_ok_runner([]), write=True, artifact_path=art, lock_path=lock,
                with_live_prices=False, with_mobile_sync=False)
    assert not os.path.exists(lock), "the lock outlived its run — next rebuild would block"


def test_lock_is_released_even_if_a_runner_raises(tmp_path):
    lock, art = _paths(tmp_path)

    def boom(cmd, timeout_s):
        raise RuntimeError("runner exploded")

    with pytest.raises(RuntimeError):
        reb.rebuild("t", runner=boom, write=True, artifact_path=art, lock_path=lock,
                    with_live_prices=False, with_mobile_sync=False)
    assert not os.path.exists(lock)


def test_lock_age_is_unknown_not_zero_when_the_stamp_is_unreadable():
    assert reb.lock_age_minutes({"started_at": "not-a-date"}) is None
    assert reb.lock_age_minutes({}) is None


# ---------------------------------------------------------- 5. the dry run
def test_dry_run_executes_nothing_and_writes_nothing(tmp_path):
    lock, art = _paths(tmp_path)
    res = reb.rebuild("t", dry_run=True, runner=_explode_runner,
                      artifact_path=art, lock_path=lock)
    assert res["status"] == "dry_run" and res["dry_run"] is True
    assert res["steps"] and all(s["status"] == "planned" for s in res["steps"])
    assert not os.path.exists(art)
    assert not os.path.exists(lock), "dry run took a lock"
    assert reb.cli_report(res)[0] == reb.EXIT_OK


def test_cli_dry_run_exits_zero_and_prints_the_plan(capsys):
    code = reb.main(["--dry-run", "--reason", "unit test"])
    out = capsys.readouterr().out
    assert code == reb.EXIT_OK
    assert "DRY-RUN" in out and "answer_pack" in out


# --------------------------------------------------- 6. the CLI contract
def test_cli_report_names_what_failed():
    res = {"status": "degraded", "duration_s": 1.0, "counts": {"ok": 2},
           "steps": [{"id": "a", "status": "ok", "optional": False},
                     {"id": "networth", "status": "failed", "optional": False},
                     {"id": "goal_timeline", "status": "skipped", "optional": False}]}
    code, line = reb.cli_report(res)
    assert code == reb.EXIT_DEGRADED
    assert "networth" in line and "goal_timeline" in line
    assert "stale" in line.lower(), "the marker must say the skipped artifacts are pre-edit"


def test_cli_report_is_ascii_only():
    """run_engine.py / the console capture stderr with the platform codec — a non-ASCII
    dash comes back as mojibake in the recorded `exception` field."""
    for res in (
        {"status": "dry_run", "steps": [1, 2]},
        {"status": "busy", "lock": {"held_by": {"pid": 1, "started_at": "x"}}},
        {"status": "ok", "duration_s": 1, "counts": {"ok": 1},
         "steps": [{"id": "a", "status": "ok", "optional": False}]},
        {"status": "degraded", "duration_s": 1, "counts": {"ok": 1},
         "steps": [{"id": "a", "status": "failed", "optional": False}]},
    ):
        _code, line = reb.cli_report(res)
        line.encode("ascii")  # raises if a smart dash sneaks in


def test_exclusion_reasons_are_ascii_only():
    for ex in reb.plan()["excluded"]:
        ex["reason"].encode("ascii")


# --------------------------------------------- 7. the UI's read-only view
def test_status_reports_never_run_as_none_not_as_up_to_date(tmp_path):
    lock, art = _paths(tmp_path)
    st = reb.status(lock_path=lock, artifact_path=art)
    assert st["running"] is False and st["lock"] is None
    assert st["last"] is None, "a never-run rebuild must read as unknown, not as fresh"


def test_status_shows_a_running_rebuild_and_then_the_last_result(tmp_path):
    lock, art = _paths(tmp_path)
    with open(lock, "w", encoding="utf-8") as f:
        json.dump({"pid": 7, "started_at": reb._now_iso(), "reason": "in flight"}, f)
    st = reb.status(lock_path=lock, artifact_path=art)
    assert st["running"] is True and st["lock"]["pid"] == 7
    assert st["age_minutes"] is not None and st["age_minutes"] >= 0

    os.remove(lock)
    reb.rebuild("done", runner=_ok_runner([]), write=True, artifact_path=art,
                lock_path=lock, with_live_prices=False, with_mobile_sync=False)
    st = reb.status(lock_path=lock, artifact_path=art)
    assert st["running"] is False and st["last"]["status"] == "ok"
    assert st["last"]["reason"] == "done"


def test_status_age_is_unknown_when_the_lock_stamp_is_broken(tmp_path):
    lock, art = _paths(tmp_path)
    with open(lock, "w", encoding="utf-8") as f:
        json.dump({"pid": 7, "started_at": "garbage"}, f)
    st = reb.status(lock_path=lock, artifact_path=art)
    assert st["running"] is True and st["age_minutes"] is None
