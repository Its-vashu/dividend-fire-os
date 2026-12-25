"""
M2 REGISTRY-SYNC GUARD (V1.0) — shared/engine_registry.py is the single source of truth for
engine metadata; health + the cron fail-loud gate DERIVE from it. This test enforces that the
registry can never silently drift from reality:

  1. every registry `module` still imports (an archived/renamed engine left in the registry would
     make health check a ghost — this catches it, e.g. the V8 lineage archived on 11-Jul-2026);
  2. no registry module resolves to a file under archive/ (belt-and-braces on #1);
  3. every CORE engine is actually produced by the production cron (its module path OR its
     committed artifact appears in autonomous_daily.yml) — so its freshness/gate is meaningful;
  4. system_health's watched set derives from the registry and covers every CORE engine
     (no divergent hardcoded list silently shadowing it).
  5. every FROZEN EVIDENCE artifact (reg.EVIDENCE_ARTIFACTS -- committed one-off research files
     that nothing regenerates, but that a decision engine depends on) is still on disk, still
     parses, still carries the shape its consumers read, and is still actually read by them.
     These are existence/shape-monitored rather than age-monitored, so they stay OUT of
     watched(); the assertions below are the only thing standing between a deleted evidence
     file and a veto that silently stops being evaluated.

If any of these fail, the registry and the runner have drifted — fix the registry (or the cron),
never the test's data.
"""
import datetime
import importlib
import json
import os

from shared import engine_registry as reg

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_YML_PATH = os.path.join(ROOT, ".github", "workflows", "autonomous_daily.yml")
with open(_YML_PATH, encoding="utf-8") as _f:
    YML = _f.read()

# ---------------------------------------------------------------- B1 helpers
# B1 (20-Jul-2026): the cron used to invoke most engines as a bare `python engines/x.py || true`,
# so a crash produced NO record anywhere — run_status.json only ever saw the 13 wrapped engines and
# system_health's FAILED state was effectively blind. These helpers let the assertions below read
# the workflow the way bash does: one command per line, wrapper first.
_RUNNER = "scripts/run_engine.py"


def _command_lines():
    """[(lineno, command)] for every shell command in the workflow that starts a python process.

    Handles both `run: python ...` one-liners and the `run: |` block form, which is exactly how
    the workflow invokes engines today.
    """
    out = []
    for lineno, raw in enumerate(YML.split("\n"), 1):
        s = raw.strip()
        if s.startswith("run: "):
            s = s[len("run: "):].strip()
        if s.startswith("python"):
            out.append((lineno, s))
    return out


def _modules_to_ids():
    """dotted module -> [registry ids] (market_context legitimately maps to three)."""
    m = {}
    for e in reg.all_engines():
        m.setdefault(e["module"], []).append(e["id"])
    return m


def _referenced_engine_modules(cmd, mod_map):
    """Registry modules this command invokes — by slashed script path OR dotted import."""
    return [mod for mod in mod_map
            if (mod.replace(".", "/") + ".py") in cmd or mod in cmd]


def _wrapper_id(cmd):
    """The engine id a command is wrapped with, or None if it is not wrapped at all."""
    parts = cmd.split()
    if len(parts) >= 4 and parts[1] == _RUNNER and parts[3] == "--":
        return parts[2]
    return None


def test_all_registry_modules_import():
    """Every engine in the registry must still import — archiving a module without removing its
    registry row would make system_health track a phantom (always MISSING/UNKNOWN)."""
    broken = []
    for e in reg.all_engines():
        try:
            importlib.import_module(e["module"])
        except Exception as exc:  # noqa: BLE001
            broken.append(f"{e['id']} ({e['module']}): {type(exc).__name__}: {exc}")
    assert not broken, "registry points at non-importable module(s):\n" + "\n".join(broken)


def test_no_registry_module_under_archive():
    for e in reg.all_engines():
        mod = importlib.import_module(e["module"])
        path = (getattr(mod, "__file__", "") or "").replace("\\", "/")
        assert "/archive/" not in path, f"{e['id']} resolves into archive/: {path}"


def test_core_engines_are_run_by_the_cron():
    """Every CORE engine must be produced by autonomous_daily.yml (the single production runner),
    else its 'core FAILED/STALE pages' contract is a lie. Match by dotted module, slashed script
    path, or committed artifact path (any is proof the cron runs it)."""
    missing = []
    for e in reg.all_engines():
        if e.get("criticality") != "core":
            continue
        dotted = e["module"]
        slashed = dotted.replace(".", "/") + ".py"
        art = e.get("artifact")
        if not (dotted in YML or slashed in YML or (art and art in YML)):
            missing.append(f"{e['id']} ({dotted}, artifact={art})")
    assert not missing, "CORE engine(s) in registry not found in autonomous_daily.yml:\n" + "\n".join(missing)


def test_system_health_watched_set_derives_from_registry():
    from engines.analysis import system_health as sh
    watched_ids = {x["id"] for x in sh._entries()}
    registry_watched_ids = {e["id"] for e in reg.watched()}
    # health must be watching exactly the registry's artifact-bearing engines (registry is primary)
    assert watched_ids == registry_watched_ids, (
        f"system_health watched set drifted from registry: "
        f"only-in-health={watched_ids - registry_watched_ids}, "
        f"only-in-registry={registry_watched_ids - watched_ids}")
    # and every CORE engine is watched (so a core failure can actually page)
    assert reg.core_ids() <= watched_ids, f"CORE engines not watched: {reg.core_ids() - watched_ids}"


def test_registry_lookups_consistent():
    ids = [e["id"] for e in reg.all_engines()]
    assert len(ids) == len(set(ids)), "duplicate engine ids in registry"
    for cid in reg.core_ids():
        assert reg.by_id(cid) is not None
        assert reg.by_id(cid)["criticality"] == "core"


def test_core_report_artifacts_are_committed_by_cron():
    """Automation guard (V1.1): every CORE engine whose artifact lives in outputs/reports/ must be
    in the cron's git-add list, else a freshly-written number never gets committed and silently rots.
    Reduces the registry↔cron config-duplication risk (this is exactly how decision_journal could have
    been forgotten from the commit)."""
    missing = []
    for e in reg.all_engines():
        art = e.get("artifact") or ""
        if e.get("criticality") == "core" and art.startswith("outputs/reports/") and art not in YML:
            missing.append(f"{e['id']} ({art})")
    assert not missing, "CORE report artifact(s) not in the cron git-add list:\n" + "\n".join(missing)


def test_every_watched_artifact_has_a_cron_producer():
    """Task #2 guard (13-Jul-2026): EVERY registry artifact — core AND best_effort — must be produced
    by the single production cron, proven by its committed artifact path OR its module (dotted/slashed)
    appearing in autonomous_daily.yml. Extends the core-only commit guard so a newly-registered
    best_effort engine can never point at an artifact nothing writes (which would show a permanent
    false-STALE on /selfcheck and make the health blind-spot fix a lie)."""
    missing = []
    for e in reg.watched():
        art = e.get("artifact") or ""
        dotted = e["module"]
        slashed = dotted.replace(".", "/") + ".py"
        if not (art in YML or dotted in YML or slashed in YML):
            missing.append(f"{e['id']} (artifact={art}, module={dotted})")
    assert not missing, "registry artifact(s) with no producer in autonomous_daily.yml:\n" + "\n".join(missing)


def test_registry_engines_are_invoked_through_run_engine():
    """B1 GUARD — every registry engine the cron runs MUST go through scripts/run_engine.py.

    A bare `python engines/x.py || true` swallows the exit code, so a crash leaves no record in
    outputs/run_status.json, system_health can never classify it FAILED, and the fail-loud gate
    is blind to it — failure that looks like success. run_engine.py records the outcome and still
    always exits 0, so wrapping preserves the best-effort `|| true` semantics exactly while making
    the crash visible. This is the assertion that stops the bare form creeping back in.
    """
    mod_map = _modules_to_ids()
    valid_ids = {e["id"] for e in reg.all_engines()}
    offenders = []
    for lineno, cmd in _command_lines():
        mods = _referenced_engine_modules(cmd, mod_map)
        if not mods:
            continue                       # not a registry engine — out of scope
        wid = _wrapper_id(cmd)
        if wid is None:
            offenders.append(f"L{lineno}: NOT wrapped -> {cmd[:110]}")
            continue
        if wid not in valid_ids:
            offenders.append(f"L{lineno}: wrapped with unknown engine id {wid!r} -> {cmd[:110]}")
            continue
        # the id must belong to one of the modules actually being invoked, else the execution
        # log would join back to the wrong registry row (and page for the wrong engine).
        allowed = {i for m in mods for i in mod_map[m]}
        if wid not in allowed:
            offenders.append(f"L{lineno}: wrapped as {wid!r} but invokes {mods} "
                             f"(expected one of {sorted(allowed)})")
    assert not offenders, (
        "cron invocations of registry engines that bypass scripts/run_engine.py "
        "(their crashes would be invisible to run_status.json / system_health):\n"
        + "\n".join(offenders))


def test_data_coverage_runs_before_other_fetching_engines():
    """B1 ORDERING GUARD — the fetch-outage canary must be the FIRST engine in the job.

    Two reasons it cannot drift downwards: (a) an OUTAGE verdict found up front explains every
    downstream empty artifact in the SAME run, and (b) once another engine has fetched, a bar
    cache could let the canary pass on cached data and hide a live outage. The contract is
    otherwise only a convention in a YAML comment — this makes it enforced.
    """
    assert reg.by_id("data_coverage") is not None, "data_coverage missing from the registry"
    mod_map = _modules_to_ids()
    coverage_lines, other_lines = [], []
    for lineno, cmd in _command_lines():
        mods = _referenced_engine_modules(cmd, mod_map)
        if not mods:
            continue
        if "engines.validation.data_coverage_monitor" in mods:
            coverage_lines.append(lineno)
        else:
            other_lines.append((lineno, cmd[:100]))
    assert coverage_lines, "data_coverage_monitor is never invoked by autonomous_daily.yml"
    first_cov = min(coverage_lines)
    earlier = [x for x in other_lines if x[0] < first_cov]
    assert not earlier, (
        f"engine(s) run BEFORE the data-coverage canary (L{first_cov}) — an outage would then be "
        f"detected too late (and possibly masked by cached bars):\n"
        + "\n".join(f"L{ln}: {c}" for ln, c in earlier))


def test_system_health_fallback_subset_of_registry():
    """The inline WATCHED_ARTIFACTS fallback in system_health must stay a SUBSET of the registry's
    artifacts, so if it is ever used (registry import fails) it can't watch a stale/renamed path
    the registry no longer knows about (config-duplication drift guard)."""
    from engines.analysis import system_health as sh
    reg_artifacts = {e["artifact"] for e in reg.watched()}
    fallback = {rel for rel, _maxd, _label in sh.WATCHED_ARTIFACTS}
    drift = fallback - reg_artifacts
    assert not drift, f"system_health.WATCHED_ARTIFACTS drifted from registry: {drift}"


# ------------------------------------------------------------ frozen evidence artifacts
# These guard reg.EVIDENCE_ARTIFACTS: committed research artifacts with NO producer module and
# NO cadence, which a decision engine nonetheless depends on (dip_steelman.json is the sole
# evidence behind falsification veto 1 on the real-money gate). They cannot be watched by age
# -- a frozen file would sit at permanently "STALE" -- so EXISTENCE + SHAPE is the honest
# monitor, and it lives here where CI actually runs it.
#
# What these deliberately do NOT assert: the artifact's CONCLUSION. forward_test_verdict derives
# its veto from the file precisely so that new out-of-sample evidence can lift it with no code
# edit; pinning `dip_beats_random is False` into a test would freeze a scientific result and
# turn a legitimate re-run into a red build (Rule #65).


def test_evidence_artifacts_wellformed_and_disjoint_from_engines():
    """Shape of the evidence registry itself + its separation from ENGINES.

    An evidence row must never leak into the engine registry: all_engines() entries are
    contractually age-monitored (system_health reads fresh_days/warn_days off them), so a frozen
    artifact appearing there would be reported STALE forever."""
    engine_ids = {e["id"] for e in reg.all_engines()}
    engine_artifacts = {e["artifact"] for e in reg.watched()}
    seen = set()
    for e in reg.evidence_artifacts():
        eid = e.get("id")
        required = {"id", "artifact", "label", "cadence", "frozen_on", "producer",
                    "consumed_by", "required_keys", "row_keys"}
        assert required <= set(e), f"{eid} missing evidence keys: {required - set(e)}"
        assert eid not in seen, f"duplicate evidence id {eid}"
        seen.add(eid)
        assert eid not in engine_ids, f"{eid} is in BOTH registries — ids must be unique"
        assert e["artifact"] not in engine_artifacts, (
            f"{eid} artifact {e['artifact']} is also an ENGINES artifact — a frozen file must "
            f"not be age-monitored")
        assert e["cadence"] == "frozen", f"{eid} cadence must be 'frozen', got {e['cadence']!r}"
        assert e["producer"] is None, (
            f"{eid} declares a producer {e['producer']!r} — if something really does regenerate "
            f"it, it belongs in ENGINES with a real cadence, not here")
        for k in ("fresh_days", "warn_days"):
            assert k not in e, (
                f"{eid} carries {k}: age is not a decay signal for a frozen artifact — it would "
                f"read as permanently STALE")
        assert e["consumed_by"], f"{eid} has no consumer — unread evidence is not evidence"
        assert e["required_keys"] and e["row_keys"], f"{eid} declares no shape to check"


def test_evidence_artifacts_exist_and_keep_their_shape():
    """The file is on disk, parses, and still has the fields its consumers read.

    This is the assertion that fires if dip_steelman.json is deleted, emptied or restructured.
    Without it, the gate would simply report its veto as UNCHECKED (honest per Rule #30, but
    silent) and nobody would learn that the evidence had gone."""
    problems = []
    for e in reg.evidence_artifacts():
        path = os.path.join(ROOT, e["artifact"])
        if not os.path.exists(path):
            problems.append(f"{e['id']}: {e['artifact']} is NOT on disk (consumed by "
                            f"{', '.join(e['consumed_by'])})")
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            problems.append(f"{e['id']}: {e['artifact']} unreadable — {type(exc).__name__}: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{e['id']}: top level is {type(data).__name__}, expected object")
            continue
        for k in e["required_keys"]:
            if k not in data:
                problems.append(f"{e['id']}: missing top-level key {k!r}")
        rows = data.get("rows")
        if not isinstance(rows, list) or not rows:
            n = len(rows) if isinstance(rows, list) else "n/a"
            problems.append(f"{e['id']}: 'rows' must be a non-empty list — got "
                            f"{type(rows).__name__} with {n} row(s)")
        else:
            for i, row in enumerate(rows):
                missing = [k for k in e["row_keys"] if k not in (row or {})]
                if missing:
                    problems.append(f"{e['id']}: rows[{i}] missing {missing}")
        stamp = str(data.get("generated") or "")[:10]
        try:
            gen = datetime.date.fromisoformat(stamp)
        except ValueError:
            problems.append(f"{e['id']}: 'generated' is not an ISO date ({data.get('generated')!r})")
            continue
        frozen_on = datetime.date.fromisoformat(e["frozen_on"])
        # A NEWER regeneration is legitimate (that is how the veto can ever lift). Going
        # BACKWARDS means the file was replaced by an older/other artifact — drift, not progress.
        if gen < frozen_on:
            problems.append(f"{e['id']}: generated {gen} predates the registered frozen_on "
                            f"{frozen_on} — the evidence file was replaced by an older one")
    assert not problems, ("frozen evidence artifact(s) missing or drifted:\n" + "\n".join(problems))


def test_evidence_artifacts_are_still_consumed():
    """Each declared consumer still references the artifact path.

    The other way this hole opens: the file survives, but the engine quietly stops reading it
    (a refactor drops FALSIFICATION_EVIDENCE) and the veto evaporates with the evidence intact."""
    problems = []
    for e in reg.evidence_artifacts():
        basename = os.path.basename(e["artifact"])
        for rel in e["consumed_by"]:
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                problems.append(f"{e['id']}: declared consumer {rel} does not exist")
                continue
            with open(path, encoding="utf-8") as f:
                if basename not in f.read():
                    problems.append(f"{e['id']}: {rel} no longer references {basename}")
    assert not problems, ("frozen evidence no longer consumed as declared:\n" + "\n".join(problems))
