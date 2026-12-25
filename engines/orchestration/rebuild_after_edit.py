"""
REBUILD AFTER EDIT — re-run the holdings-dependent engines after holdings.json changes.

Built: 11 Sep 2026.

WHY THIS EXISTS
  The owner can edit the lots from the web UI (POST /portfolio/add | /portfolio/update
  | /portfolio/delete -> shared/holdings_store.py -> holdings.json). holdings.json is the
  SINGLE SOURCE OF TRUTH for direct equity (Rule #66 / Phase A4). But until now NOTHING
  recomputed after an edit: every downstream artifact under outputs/reports/ kept serving
  numbers derived from the OLD lots until the next cloud cron run (once a weekday, post
  close). So the dashboard and the phone app could show a net worth, a monthly-dividend
  figure and a per-holding verdict that CONTRADICT the just-edited holdings, with
  no marker saying so. A wrong number that reaches the phone and gets believed is exactly
  the failure Rule #1 / #30 exist to prevent — this module closes that window.

WHAT IT IS NOT
  It is not a second scheduler and not a second ordering. The authoritative run order for
  this repo lives in ONE place, `.github/workflows/autonomous_daily.yml`, as a sequence of
  `python scripts/run_engine.py <id> -- <command>` lines. This module PARSES that file and
  reuses its order verbatim. If the cron order changes, this changes with it — there is no
  second list to drift out of sync (and `engines/testing/test_rebuild_after_edit.py`
  fails loudly if the two ever disagree).

HOW MEMBERSHIP IS DERIVED (not hand-listed)
  Two independent signals, unioned, then closed over the dependency graph:
    1. SOURCE GREP — a registry engine whose module source mentions `holdings_store` or
       `holdings.json` reads the lots directly. This catches engines whose advisory
       `reads` field in shared/engine_registry.py is silent (drawdown_lens,
       earnings_quality, market_intelligence, allocation_policy, ... all were).
    2. REGISTRY `reads` — engines that declare they read "holdings".
    3. TRANSITIVE CLOSURE over `reads`: anything that reads an engine already in the set
       is in the set too (networth -> goal_timeline -> allocation_policy -> ...).
  Then two filters, both deliberate and both recorded in the artifact as `excluded`:
    * cadence weekly/monthly is DROPPED (passive_benchmark, lookthrough_overlap). Those
      are slow network validators whose own cadence already says a multi-day lag is fine;
      the daily cron refreshes them. Blocking a UI edit on a monthly NSE-CSV fetch would
      buy nothing.
    * an engine with no run_engine step in the workflow is DROPPED (dividend_roadmap_history
      is a SECOND artifact of dividend_roadmap_tracker, not a separate runnable step — its
      producer is already in the set).
  Two engines are force-included with a stated reason (`ALSO_INCLUDE`): their registry
  `reads` is empty, yet they demonstrably re-read artifacts this rebuild rewrites.

REPEATED STEPS ARE KEPT, ON PURPOSE
  The cron runs `goal_timeline` twice (once before the allocation policies, once after, so
  its adopted_allocation block reflects the freshly-written policy) and `system_health`
  twice. Collapsing those would silently change behaviour, so every workflow occurrence is
  kept in its original position.

HONESTY RULES BAKED IN (Rule #30 — never report a success that did not happen)
  * A step that fails is recorded `failed`, with its stderr tail. The run continues.
  * Every step that DEPENDS on a failed/skipped step is recorded `skipped` naming the
    dependency — it is NOT run on stale inputs and then called ok. (This repo has the
    scar: market_context reported `ok` for 71 days while one of its three sections was
    dead; see its cli_report docstring.)
  * The CLI exits NON-ZERO when anything failed, mirroring market_context's
    OK / DEGRADED / FAILED contract.

TWO STEPS ARE `optional` — they can fail without failing the rebuild:
  * `live_prices` — network. Every engine already falls back to its last-good cached
    price; that is the normal cron behaviour (`|| true`), not a new weakening.
  * `mobile_sync` — copies outputs/reports/answer_pack.json into the Flutter assets. The
    phone app is not set up on every machine, so its absence is not a rebuild failure.
    It NEVER builds an APK.

DELIBERATE: this does NOT write outputs/run_status.json. That file is the CRON's per-run
execution log; system_health consumes it as "what happened in today's cloud run". An
on-demand local rebuild appending to it would corrupt that meaning. This module keeps its
own log, outputs/reports/last_rebuild.json, which is what the UI shows.

LOCAL ONLY (Rule #10 / global Rule #5): subprocesses only, no network of its own beyond
what the engines already do, no git, no push.

CLI
    python engines/orchestration/rebuild_after_edit.py --dry-run
    python engines/orchestration/rebuild_after_edit.py --reason "lot added: RECLTD"
Exit: 0 = every step ok, 1 = DEGRADED (some ok, some failed/skipped), 2 = FAILED (none
ok), 75 = BUSY (another rebuild holds the lock).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import engine_registry as registry          # noqa: E402
from shared.paths import output_path, write_json        # noqa: E402

# ------------------------------------------------------------------ constants
WORKFLOW_REL = ".github/workflows/autonomous_daily.yml"
ARTIFACT_REL = "outputs/reports/last_rebuild.json"
LOCK_REL = "outputs/.rebuild.lock"

#: a lock older than this is treated as abandoned (crashed process) and reclaimed.
LOCK_STALE_MINUTES = 30
#: per-step wall-clock cap. dividend_growth (yfinance dividend history for every holding)
#: is the slowest member and runs in low single-digit minutes; 15 min is head-room, not a
#: target. A step that blows it is recorded `failed` with "timeout", never silently ok.
DEFAULT_STEP_TIMEOUT_S = 900

EXIT_OK = 0          # every step ok
EXIT_DEGRADED = 1    # at least one step ok AND at least one failed/skipped
EXIT_FAILED = 2      # nothing ran ok
EXIT_BUSY = 75       # another rebuild holds the lock (sysexits.h EX_TEMPFAIL)

#: cadences that participate in an edit-triggered rebuild. See module docstring.
REBUILD_CADENCES = ("daily",)

#: engine id -> why it is force-included although its registry `reads` is empty.
ALSO_INCLUDE: dict[str, str] = {
    "canonical": (
        "canonical_registry.json embeds each KPI's CURRENT VALUE and age, not just its "
        "location, so it goes stale the moment holdings change (Rule #67)."),
    "system_health": (
        "re-derives the FRESH/WARNING/STALE verdict over the artifacts this rebuild just "
        "rewrote; without it /selfcheck still shows the pre-edit freshness picture."),
}

#: source tokens that prove an engine reads the lots directly.
_HOLDINGS_TOKENS = ("holdings_store", "holdings.json")

_RUN_ENGINE_RE = re.compile(r"python\s+scripts/run_engine\.py\s+(\S+)\s+--\s+(.+?)\s*$")

# ------------------------------------------------------------------ extra steps
# The cron refreshes the live-price cache inside a heredoc (no run_engine id), so it is not
# parseable out of the workflow — it is restated here as the SAME two-store symbol union.
# It runs FIRST rather than mid-sequence (the cron's position) for one reason: after an
# EDIT a brand-new symbol has no cached price at all, and everything downstream would read
# a hole. This is the module's ONE deliberate deviation from workflow order, and it is
# additive (it runs a step earlier, it never reorders the engines themselves).
_LIVE_PRICES_CMD = (
    'python -c "'
    "from shared import holdings_store as hs, watchlist_store as ws, live_prices as lp; "
    "syms = sorted({l['symbol'] for l in hs.load_lots() if l.get('symbol')} | "
    "{i['symbol'] for i in ws.load_items() if i.get('symbol')}); "
    "lp.refresh_prices(syms) if syms else None; "
    "print('refreshed', len(syms), 'prices')"
    '"'
)
_MOBILE_SYNC_CMD = "python mobile/tool/sync_pack.py"


# ------------------------------------------------------------------ derivation
def _abs(rel: str) -> str:
    return os.path.join(_ROOT, rel.replace("/", os.sep))


def workflow_text(path: str | None = None) -> str:
    """Raw text of the authoritative cron workflow."""
    with open(path or _abs(WORKFLOW_REL), encoding="utf-8") as f:
        return f.read()


def workflow_steps(text: str | None = None) -> list[tuple[str, str]]:
    """[(engine_id, command)] for every `run_engine.py <id> -- <cmd>` line, IN ORDER.

    Comment lines are ignored so a commented-out step cannot register as scheduled. Order
    is document order, which IS the execution order of the job.
    """
    out: list[tuple[str, str]] = []
    for raw in (text if text is not None else workflow_text()).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _RUN_ENGINE_RE.search(line)
        if m:
            out.append((m.group(1), m.group(2).strip()))
    return out


def direct_holdings_readers(root: str | None = None) -> set[str]:
    """Registry engine ids whose MODULE SOURCE reads the lots directly.

    Static source read only — nothing is imported, so this is offline and side-effect free
    (importing ~60 engines to ask a question about them would run their module-level code).
    """
    root = root or _ROOT
    found: set[str] = set()
    for eng in registry.ENGINES:
        mod = eng.get("module") or ""
        path = os.path.join(root, *mod.split(".")) + ".py"
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                src = f.read()
        except OSError:
            continue  # a registry row with no file is test_engine_registry_sync's job
        if any(tok in src for tok in _HOLDINGS_TOKENS):
            found.add(eng["id"])
    return found


def _reads_map() -> dict[str, set[str]]:
    return {e["id"]: set(e.get("reads") or []) for e in registry.ENGINES}


def member_ids(root: str | None = None) -> set[str]:
    """Every engine id whose output depends on holdings.json, directly or transitively.

    Cadence/workflow filtering happens later in plan(); this is the raw dependency answer.
    """
    reads = _reads_map()
    members = {i for i, r in reads.items() if "holdings" in r}
    members |= direct_holdings_readers(root)
    members |= set(ALSO_INCLUDE)
    changed = True
    while changed:                      # transitive closure over the `reads` graph
        changed = False
        for eid, deps in reads.items():
            if eid not in members and (deps & members):
                members.add(eid)
                changed = True
    return members


def plan(text: str | None = None, root: str | None = None,
         *, with_live_prices: bool = True, with_mobile_sync: bool = True) -> dict:
    """Build the ordered rebuild plan. PURE — reads files, runs nothing.

    Returns {"steps": [...], "excluded": [...]}, where each step is
    {id, command, optional, deps} and `deps` lists the member ids it consumes.
    """
    steps_in_wf = workflow_steps(text)
    wf_ids = [i for i, _ in steps_in_wf]
    members = member_ids(root)
    cadence = {e["id"]: e.get("cadence") for e in registry.ENGINES}
    reads = _reads_map()

    excluded: list[dict] = []
    runnable: set[str] = set()
    for eid in sorted(members):
        cad = cadence.get(eid)
        if cad not in REBUILD_CADENCES:
            excluded.append({"id": eid, "reason": f"cadence={cad} -- refreshed by the daily "
                                                  f"cron, not by an edit"})
            continue
        if eid not in wf_ids:
            excluded.append({"id": eid, "reason": "no run_engine step in the workflow "
                                                  "(covered by its producer engine)"})
            continue
        runnable.add(eid)

    steps: list[dict] = []
    if with_live_prices:
        steps.append({"id": "live_prices", "command": _LIVE_PRICES_CMD,
                      "optional": True, "deps": []})
    for eid, cmd in steps_in_wf:
        if eid in runnable:
            steps.append({"id": eid, "command": cmd, "optional": False,
                          "deps": sorted(reads.get(eid, set()) & runnable)})
    if with_mobile_sync:
        steps.append({"id": "mobile_sync", "command": _MOBILE_SYNC_CMD,
                      "optional": True, "deps": []})
    return {"steps": steps, "excluded": excluded}


# ------------------------------------------------------------------ the lock
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _lock_path() -> str:
    return _abs(LOCK_REL)


def read_lock(path: str | None = None) -> dict | None:
    """Current lock payload, or None when free. An unparseable lock file is reported as
    `{"corrupt": True}` rather than ignored — a mystery file must not silently vanish."""
    path = path or _lock_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {"corrupt": True, "raw": str(data)[:200]}
    except FileNotFoundError:
        return None
    except Exception:
        return {"corrupt": True}


def lock_age_minutes(lock: dict, now: datetime | None = None) -> float | None:
    """Minutes since the lock was taken, or None when its stamp is unusable (which the
    caller must treat as UNKNOWN age — never as 0 and never as infinitely stale)."""
    try:
        started = datetime.fromisoformat(str(lock.get("started_at")))
    except Exception:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - started).total_seconds() / 60.0


def _acquire_lock(reason: str, path: str | None = None,
                  stale_minutes: float = LOCK_STALE_MINUTES) -> tuple[bool, dict]:
    """(acquired, info). O_EXCL create, so two concurrent rebuilds cannot both win.

    A lock older than `stale_minutes` (or one whose stamp is unreadable/corrupt) is
    reclaimed — a crashed run must never deadlock the UI forever. Reclaiming is reported
    in `info["reclaimed"]`, never hidden.
    """
    path = path or _lock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {"pid": os.getpid(), "started_at": _now_iso(), "reason": reason}
    blob = json.dumps(payload)
    for attempt in (1, 2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(blob)
            return True, dict(payload, reclaimed=(attempt == 2))
        except FileExistsError:
            if attempt == 2:
                break
            held = read_lock(path) or {}
            age = lock_age_minutes(held)
            reclaim = held.get("corrupt") is True or age is None or age > stale_minutes
            if not reclaim:
                return False, {"held_by": held, "age_minutes": round(age, 2)}
            try:
                os.remove(path)           # stale/corrupt -> reclaim, then retry O_EXCL
            except OSError:
                return False, {"held_by": held, "age_minutes": None,
                               "note": "stale lock could not be removed"}
    return False, {"held_by": read_lock(path) or {}, "note": "lock contended"}


def _release_lock(path: str | None = None) -> None:
    try:
        os.remove(path or _lock_path())
    except OSError:
        pass


# ------------------------------------------------------------------ execution
def _subprocess_runner(command: str, timeout_s: int) -> tuple[int, str]:
    """(returncode, stderr_tail). Never raises — a crash IS the result, not an exception."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    argv = shlex.split(command, posix=True)
    if argv and argv[0] == "python":
        argv[0] = sys.executable          # the venv interpreter, not whatever `python` is
    try:
        proc = subprocess.run(argv, cwd=_ROOT, env=env, timeout=timeout_s,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout_s}s"
    except Exception as exc:              # noqa: BLE001 — record, never raise
        return 1, repr(exc)[:800]
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        return proc.returncode, (tail[-800:] if tail else f"exit {proc.returncode}")
    return 0, ""


def rebuild(reason: str = "manual", dry_run: bool = False, *,
            runner=None, timeout_s: int = DEFAULT_STEP_TIMEOUT_S,
            with_mobile_sync: bool = True, with_live_prices: bool = True,
            write: bool = True, lock_path: str | None = None,
            artifact_path: str | None = None) -> dict:
    """Re-run every holdings-dependent engine, in the cron's own order.

    reason   : free text recorded in the artifact (e.g. "lot added: RECLTD 5 @ 300").
    dry_run  : plan only — runs NOTHING, writes NOTHING, takes no lock.
    runner   : injected (command, timeout_s) -> (returncode, stderr) for tests.

    Returns the same dict that is written to outputs/reports/last_rebuild.json, plus
    `status`: ok | degraded | failed | dry_run | busy.
    """
    the_plan = plan(with_live_prices=with_live_prices, with_mobile_sync=with_mobile_sync)
    steps, excluded = the_plan["steps"], the_plan["excluded"]

    if dry_run:
        return {
            "status": "dry_run", "ok": True, "reason": reason, "dry_run": True,
            "started_at": _now_iso(), "ended_at": _now_iso(), "duration_s": 0.0,
            "counts": {"ok": 0, "failed": 0, "skipped": 0, "planned": len(steps)},
            "steps": [dict(s, status="planned", duration_s=0.0, error=None,
                           returncode=None) for s in steps],
            "excluded": excluded,
        }

    acquired, lock_info = _acquire_lock(reason, lock_path)
    if not acquired:
        # BUSY is NOT a failure and must not overwrite the last good artifact — the
        # previous rebuild's record stays the truth until this one gets to run.
        return {"status": "busy", "ok": False, "reason": reason, "dry_run": False,
                "started_at": _now_iso(), "ended_at": _now_iso(), "duration_s": 0.0,
                "counts": {"ok": 0, "failed": 0, "skipped": len(steps), "planned": len(steps)},
                "steps": [], "excluded": excluded, "lock": lock_info}

    run = runner or _subprocess_runner
    started_at, t0 = _now_iso(), time.monotonic()
    results: list[dict] = []
    outcome: dict[str, str] = {}          # engine id -> latest status
    try:
        for step in steps:
            sid, cmd = step["id"], step["command"]
            bad = [d for d in step["deps"] if outcome.get(d) in ("failed", "skipped")]
            if bad:
                # Running on stale inputs and reporting ok is the exact lie this module
                # was written to prevent (Rule #30).
                rec = {"id": sid, "command": cmd, "status": "skipped", "duration_s": 0.0,
                       "returncode": None, "optional": step["optional"],
                       "error": "dependency not rebuilt: " + ", ".join(bad)}
                outcome[sid] = "skipped"
                results.append(rec)
                continue
            s0 = time.monotonic()
            rc, err = run(cmd, timeout_s)
            rec = {"id": sid, "command": cmd,
                   "status": "ok" if rc == 0 else "failed",
                   "duration_s": round(time.monotonic() - s0, 2),
                   "returncode": rc, "optional": step["optional"],
                   "error": err or None}
            # An optional step's failure is recorded truthfully but never cascades: nothing
            # in `deps` may name it (plan() only links registry members).
            outcome[sid] = rec["status"]
            results.append(rec)
    finally:
        _release_lock(lock_path)

    n_ok = sum(1 for r in results if r["status"] == "ok")
    n_failed = sum(1 for r in results if r["status"] == "failed" and not r["optional"])
    n_failed_opt = sum(1 for r in results if r["status"] == "failed" and r["optional"])
    n_skipped = sum(1 for r in results if r["status"] == "skipped")
    bad = n_failed + n_skipped
    status = "ok" if bad == 0 else ("failed" if n_ok == 0 else "degraded")

    out = {
        "status": status,
        "ok": bad == 0,
        "reason": reason,
        "dry_run": False,
        "started_at": started_at,
        "ended_at": _now_iso(),
        "duration_s": round(time.monotonic() - t0, 2),
        "counts": {"ok": n_ok, "failed": n_failed, "failed_optional": n_failed_opt,
                   "skipped": n_skipped, "planned": len(steps)},
        "steps": results,
        "excluded": excluded,
    }
    if lock_info.get("reclaimed"):
        out["reclaimed_stale_lock"] = True
    if write:
        _write_artifact(out, artifact_path)
    return out


def status(lock_path: str | None = None, artifact_path: str | None = None) -> dict:
    """What the UI needs to render, without running anything.

    {"running": bool, "lock": <payload or None>, "age_minutes": float|None,
     "last": <last_rebuild.json or None>}

    `age_minutes` is None when the lock's stamp is unreadable — UNKNOWN, never 0
    (Rule #30). `last` is None when no rebuild has ever run here; the caller must render
    that as "never rebuilt", not as "up to date".
    """
    lock = read_lock(lock_path)
    last = None
    target = artifact_path or str(output_path("last_rebuild.json", "reports"))
    try:
        with open(target, encoding="utf-8") as f:
            loaded = json.load(f)
        last = loaded if isinstance(loaded, dict) else None
    except Exception:
        last = None
    return {"running": lock is not None,
            "lock": lock,
            "age_minutes": (round(lock_age_minutes(lock), 2)
                            if lock and lock_age_minutes(lock) is not None else None),
            "last": last}


def _write_artifact(result: dict, path: str | None = None) -> str:
    """Persist the run record. `artifact_type` is `historical`: this is a frozen record of
    one past run, not a KPI — it carries no canonical value of its own (Rule #67)."""
    payload = dict(result)
    try:
        from shared.canonical import meta_block
        payload["_meta"] = meta_block("historical",
                                      "engines/orchestration/rebuild_after_edit.py")
    except Exception:                     # never let the stamp block the record
        payload["_meta"] = {"artifact_type": "historical",
                            "generated_by": "engines/orchestration/rebuild_after_edit.py",
                            "schema_version": "1.0", "last_verified": _now_iso()}
    target = path or str(output_path("last_rebuild.json", "reports"))
    write_json(target, payload)
    return target


# ------------------------------------------------------------------ CLI
def cli_report(result: dict) -> tuple[int, str]:
    """(exit_code, one-line marker). Names what failed — never a bare 'done'."""
    status = result.get("status")
    if status == "dry_run":
        n = len(result.get("steps") or [])
        return EXIT_OK, f"rebuild: DRY-RUN {n} steps planned, nothing executed"
    if status == "busy":
        held = (result.get("lock") or {}).get("held_by") or {}
        return EXIT_BUSY, (f"rebuild: BUSY another rebuild holds the lock "
                           f"(pid={held.get('pid')} since {held.get('started_at')}) "
                           f"| nothing run, last_rebuild.json untouched")
    steps = result.get("steps") or []
    failed = [s["id"] for s in steps if s["status"] == "failed" and not s.get("optional")]
    failed_opt = [s["id"] for s in steps if s["status"] == "failed" and s.get("optional")]
    skipped = [s["id"] for s in steps if s["status"] == "skipped"]
    okn = result.get("counts", {}).get("ok", 0)
    secs = result.get("duration_s")
    if not failed and not skipped:
        tail = f" (optional failed: {','.join(failed_opt)})" if failed_opt else ""
        return EXIT_OK, f"rebuild: ok {okn} steps in {secs}s{tail}"
    word, code = (("FAILED", EXIT_FAILED) if okn == 0 else ("DEGRADED", EXIT_DEGRADED))
    return code, (
        f"rebuild: {word} ok={okn} failed={','.join(failed) or 'none'} "
        f"skipped={','.join(skipped) or 'none'} in {secs}s"
        f" | skipped steps ran NOTHING - their artifacts are PRE-EDIT (stale), not fresh")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Re-run the holdings-dependent engines after a holdings.json edit.")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the plan; run nothing, write nothing, take no lock")
    ap.add_argument("--reason", default="cli",
                    help="why this rebuild ran (recorded in last_rebuild.json)")
    ap.add_argument("--no-mobile-sync", action="store_true",
                    help="skip the optional Flutter asset copy")
    ap.add_argument("--timeout", type=int, default=DEFAULT_STEP_TIMEOUT_S,
                    help=f"per-step seconds (default {DEFAULT_STEP_TIMEOUT_S})")
    args = ap.parse_args(argv)

    res = rebuild(args.reason, dry_run=args.dry_run, timeout_s=args.timeout,
                  with_mobile_sync=not args.no_mobile_sync)
    for i, s in enumerate(res.get("steps") or [], 1):
        mark = {"ok": "ok  ", "failed": "FAIL", "skipped": "SKIP",
                "planned": "plan"}.get(s["status"], s["status"])
        opt = " (optional)" if s.get("optional") else ""
        line = f"{i:3d}. {mark} {s['id']}{opt}"
        if s.get("duration_s"):
            line += f"  {s['duration_s']}s"
        if s.get("error"):
            line += f"\n       -> {str(s['error']).splitlines()[-1][:200]}"
        print(line)
    for ex in res.get("excluded") or []:
        print(f"   --  excluded {ex['id']}: {ex['reason']}")
    code, line = cli_report(res)
    print(line)
    if code != EXIT_OK:
        sys.stderr.write(line + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
