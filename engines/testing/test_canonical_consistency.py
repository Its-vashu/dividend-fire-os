"""
A3 — canonical KPI reconciliation guards (Rule #67).

The original sin this rule exists for: two artifacts published a DIFFERENT
"monthly dividend" (one measured, one hypothetical) under the same shape, and a
reader could not tell which was true. `goal_progress.json` was that artifact. Its value
was later repaired, but it stayed dangerous for a subtler reason: its only writer lived
in archive/ and never ran, so the file FROZE while the canonical KPI moved on (weeks
later it still showed the old value).

These tests lock the three properties that keep that from recurring:
  1. every canonical KPI resolves to exactly one live writer;
  2. no declared artifact points at an archived/missing writer (the zombie condition);
  3. an engine that republishes a canonical KPI agrees with canonical AT BUILD TIME.
"""
import os

import pytest

from engines.testing.sample_artifacts import sample_root, write_kpi_files
from shared import canonical as c

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


# ------------------------------------------------------------------ 1. one live writer per KPI
def test_every_kpi_declares_a_writer_that_exists_and_is_not_archived():
    problems = []
    for kpi, spec in c.KPI_REGISTRY.items():
        w = spec.get("writer")
        if not w:
            problems.append(f"{kpi}: no writer declared")
            continue
        if w.replace("\\", "/").startswith("archive/"):
            problems.append(f"{kpi}: writer is ARCHIVED ({w}) -> artifact can never refresh")
        if not os.path.exists(os.path.join(_ROOT, w)):
            problems.append(f"{kpi}: writer missing on disk ({w})")
    assert not problems, "canonical KPI writer problems:\n" + "\n".join(problems)


def test_each_kpi_file_has_exactly_one_writer():
    """Two writers for one file is how divergent values are born."""
    by_file = {}
    for kpi, spec in c.KPI_REGISTRY.items():
        by_file.setdefault(spec["file"], set()).add(spec.get("writer"))
    multi = {f: w for f, w in by_file.items() if len(w) > 1}
    assert not multi, f"file(s) with more than one declared writer: {multi}"


# ------------------------------------------------------------------ 2. no zombie artifacts
def test_no_declared_artifact_points_at_an_archived_or_missing_writer():
    """THE zombie guard. A declared artifact whose writer is archived/absent can never be
    regenerated: it freezes at whatever it last held while the rest of the system moves on.
    Retired artifacts must say so explicitly (artifact_type 'retired', writer None)."""
    problems = []
    for path, spec in c.DERIVED_ARTIFACTS.items():
        w = spec.get("writer")
        atype = spec.get("artifact_type")
        if atype == "retired":
            assert w is None, f"{path}: retired artifacts must declare writer=None"
            assert not os.path.exists(os.path.join(_ROOT, path)), \
                f"{path}: declared RETIRED but the file is back on disk"
            continue
        if not w:
            problems.append(f"{path}: no writer and not marked retired")
            continue
        if w.replace("\\", "/").startswith("archive/"):
            problems.append(f"{path}: writer is ARCHIVED ({w}) -> zombie artifact, "
                            f"mark it artifact_type='retired' and delete the file")
        elif not os.path.exists(os.path.join(_ROOT, w)):
            problems.append(f"{path}: writer missing on disk ({w})")
    assert not problems, "zombie/undeclared artifacts:\n" + "\n".join(problems)


def test_goal_progress_stays_retired():
    """Regression: the original Rule #67 offender must not silently come back."""
    spec = c.DERIVED_ARTIFACTS.get("outputs/reports/goal_progress.json")
    assert spec is not None, "the retirement record must stay, so the history is not lost"
    assert spec["artifact_type"] == "retired"
    assert not os.path.exists(os.path.join(_ROOT, "outputs", "reports", "goal_progress.json"))


# ------------------------------------------------------------------ 3. republishers agree
def test_money_cockpit_republishes_canonical_values_verbatim():
    """The cockpit surfaces headline KPIs; it must READ them (resolve_kpi), never recompute.
    Building live and comparing against resolve_kpi at the same moment makes this a real
    consistency check rather than a staleness check."""
    try:
        canonical_md, _ = c.resolve_kpi("current_monthly_dividend")
        canonical_nw, _ = c.resolve_kpi("net_worth_total")
    except Exception:
        pytest.skip("canonical KPI artifacts not generated in this checkout")

    from engines.cockpit import money_cockpit as mc
    out = mc.build(write=False)

    assert out.get("monthly_dividend") == canonical_md, (
        f"cockpit monthly_dividend {out.get('monthly_dividend')} != canonical {canonical_md} "
        "-- the cockpit must resolve_kpi, never recompute (Rule #67)")
    nw = (out.get("net_worth") if "net_worth" in out else out.get("net_worth_total"))
    if nw is not None:
        assert nw == canonical_nw, f"cockpit net worth {nw} != canonical {canonical_nw}"


def test_resolve_kpi_returns_a_number_for_every_registered_kpi(tmp_path):
    """Each registered writer really writes its KPI at the registered field. The writers run
    here on made-up inputs, so this also holds in a fresh clone with no outputs/ folder."""
    missing = []
    with sample_root(tmp_path):
        write_kpi_files()
        for kpi in c.KPI_REGISTRY:
            try:
                val, _src = c.resolve_kpi(kpi)
            except Exception as e:
                missing.append(f"{kpi}: {type(e).__name__}")
                continue
            if val is None:
                missing.append(f"{kpi}: resolved to None")
    assert not missing, "KPIs that do not resolve:\n" + "\n".join(missing)
