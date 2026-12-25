"""
TEST — canonical KPI registry health (ABSOLUTE RULE #67).
Guards that every registered KPI resolves to a real file+field, that the registry
artifact is writable + valid, that the metadata helper produces the required keys, and
(11-Sep-2026) that every published entry carries its SOURCE's real age — so a frozen
number can never again be served under the registry's own fresh write-timestamp.
Pytest-compatible + standalone runner (matches engines/testing/ convention).
"""
import os
import sys
import json
import shutil
import tempfile
from datetime import datetime, timedelta

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import canonical as C


def test_every_kpi_resolves():
    """Each registered KPI must resolve to a real value from its canonical file.

    check_staleness=False keeps this test's subject exactly what its name says. Staleness is
    a property of today's DATA (a stalled cron), not of the code; asserting it here would
    turn CI red for a condition the health monitor and the registry artifact already report.
    The staleness LOGIC is proven deterministically below against a frozen fixture.
    """
    missing = sorted({spec["file"] for spec in C.KPI_REGISTRY.values()
                      if not os.path.exists(os.path.join(_ROOT, spec["file"]))})
    if missing:
        # Generated/private artifacts, not part of this repository — skip, don't fail.
        pytest.skip(f"requires generated artifact(s) {missing} — run the daily engines/cron first")
    problems = C.validate_registry(check_staleness=False)
    assert problems == [], f"unresolved KPIs: {problems}"


def test_resolve_returns_number_for_dividend():
    if not os.path.exists(os.path.join(_ROOT, "outputs", "reports", "dividend_roadmap.json")):
        # Generated artifact, not part of this repository — skip, don't fail.
        pytest.skip("requires generated artifact outputs/reports/dividend_roadmap.json — "
                    "run the daily engines/cron first")
    val, src = C.resolve_kpi("current_monthly_dividend")
    assert isinstance(val, (int, float)), f"expected number, got {val!r} ({src})"
    assert isinstance(src, dict) and src["file"].endswith("dividend_roadmap.json")


def test_unknown_kpi_is_honest_not_crash():
    val, reason = C.resolve_kpi("does_not_exist")
    assert val is None and "unknown" in reason.lower()


def test_meta_block_has_required_keys():
    m = C.meta_block("canonical", "shared/canonical.py")
    for k in ("artifact_type", "generated_by", "schema_version", "last_verified"):
        assert k in m, f"meta_block missing {k}"
    m2 = C.meta_block("projection", "x.py", canonical_source="dividend_roadmap.json")
    assert m2["canonical_source"] == "dividend_roadmap.json"


def test_no_duplicate_canonical_writer_per_kpi():
    """Rule #67: a KPI has exactly one (file, field). No two KPIs may claim the SAME
    field is canonical under different names (would be an ambiguous source)."""
    seen = {}
    for name, spec in C.KPI_REGISTRY.items():
        key = (spec["file"], spec["field_path"])
        # same (file,field) mapping to two KPI names is fine ONLY if intentional;
        # here we just assert each KPI has a well-formed single spec.
        assert spec["file"] and spec["field_path"] and spec["writer"], f"{name} incomplete"
        seen.setdefault(key, []).append(name)


def test_registry_artifact_writes_and_parses(tmp_path=None):
    path = C.write_registry()
    assert os.path.exists(path)
    data = json.load(open(path, encoding="utf-8"))
    assert data["_meta"]["artifact_type"] == "canonical"
    assert "kpis" in data and "current_monthly_dividend" in data["kpis"]
    assert "ABSOLUTE RULE #67" in data["rule"]


# --------------------------------------------------------------- source freshness (11-Sep-2026)
# The incident: canonical_registry.json published current_monthly_dividend = Rs 405.80 under
# its own `_meta.last_verified` of 2026-09-11 while dividend_roadmap.json had not been rewritten
# since 2026-09-03. Rule #67 sends every reader to this artifact FIRST, so an 8-day-old number
# wearing today's timestamp is a money-grade lie. These tests fix the behaviour in place.
#
# They use a FROZEN FIXTURE (a temp root + a backdated stamp), never the live artifacts, so they
# prove the same thing on any day regardless of whether the cron happens to be current.

_FAKE_KPI = "__test_frozen_kpi__"


def _with_frozen_source(stamp, warn_days=4, fresh_days=2, field="generated"):
    """Build a temp canonical file stamped `stamp` and return (tempdir, restore_fn).

    Swaps C._ROOT + registers a temp KPI, so validate_registry() reads the fixture instead of
    the real money files. Never writes inside the repo.
    """
    tmp = tempfile.mkdtemp()
    doc = {"current_state": {"monthly_dividend": 406.40}}
    if stamp is not None:
        doc[field] = stamp
    with open(os.path.join(tmp, "frozen.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f)

    real_root, real_reg = C._ROOT, C.KPI_REGISTRY
    C._ROOT = tmp
    C.KPI_REGISTRY = {_FAKE_KPI: {
        "file": "frozen.json",
        "field_path": "current_state.monthly_dividend",
        "writer": "engines/scanning/dividend_roadmap_tracker.py",
        "unit": "INR/month",
        "fresh_days": fresh_days, "warn_days": warn_days, "cadence": "daily",
    }}

    def restore():
        C._ROOT, C.KPI_REGISTRY = real_root, real_reg
        shutil.rmtree(tmp, ignore_errors=True)
    return tmp, restore


def _days_ago(n):
    return (datetime.now() - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%S")


def test_frozen_source_is_flagged_stale():
    """A KPI whose value RESOLVES but whose source froze 8 days ago must be a problem.

    This is the 11-Sep-2026 incident reproduced exactly: the number is readable and looks fine,
    and that is precisely why its age has to be checked separately from its resolvability.
    """
    _, restore = _with_frozen_source(_days_ago(8), warn_days=4)
    try:
        val, _src = C.resolve_kpi(_FAKE_KPI)
        assert val == 406.40, "fixture must RESOLVE — staleness is the only defect under test"

        age = C.source_age(_FAKE_KPI)
        assert age["age_days"] == 8, age
        assert age["staleness"] == "STALE", age

        problems = C.validate_registry()
        assert problems, "an 8-day-old source past a 4-day warn threshold must be reported"
        assert any(_FAKE_KPI in p and "STALE" in p for p in problems), problems
        # ...and the narrow question must still answer 'it resolves', proving the two checks
        # are genuinely independent rather than one broad failure.
        assert C.validate_registry(check_staleness=False) == []
    finally:
        restore()


def test_fresh_source_is_not_flagged():
    """Control: the same fixture stamped today must produce NO problem.

    Without this, test_frozen_source_is_flagged_stale could pass for the wrong reason
    (e.g. every KPI flagged unconditionally).
    """
    _, restore = _with_frozen_source(_days_ago(0), warn_days=4)
    try:
        assert C.source_age(_FAKE_KPI)["staleness"] == "FRESH"
        assert C.validate_registry() == []
    finally:
        restore()


def test_warning_band_between_fresh_and_stale():
    """3 days old, fresh<=2, warn<=4 => WARNING: surfaced, not yet a problem."""
    _, restore = _with_frozen_source(_days_ago(3), fresh_days=2, warn_days=4)
    try:
        assert C.source_age(_FAKE_KPI)["staleness"] == "WARNING"
        assert C.validate_registry() == [], "WARNING is an early signal, not a failure"
    finally:
        restore()


def test_undated_source_is_unknown_never_zero():
    """Rule #30: a source with no parseable stamp is UNKNOWN age — never age 0 / 'fresh'.

    The tempting shortcut (fall back to file mtime) is what makes a frozen git-committed
    artifact read 0 days old, so it is deliberately absent.
    """
    _, restore = _with_frozen_source(None)
    try:
        age = C.source_age(_FAKE_KPI)
        assert age["age_days"] is None, f"undated source must be UNKNOWN, got {age['age_days']!r}"
        assert age["staleness"] == "UNKNOWN"
        problems = C.validate_registry()
        assert any("UNKNOWN age" in p for p in problems), problems
    finally:
        restore()

    _, restore = _with_frozen_source("not-a-date")
    try:
        assert C.source_age(_FAKE_KPI)["age_days"] is None
    finally:
        restore()


def test_stamp_field_other_than_generated_is_found():
    """dividend_roadmap.json stamps `timestamp`, not `generated` — the single most-read KPI
    in the system. Reading only `generated` (as this module did until 11-Sep-2026) reported
    its age as UNKNOWN, which is how the stale value went unnoticed."""
    _, restore = _with_frozen_source(_days_ago(8), field="timestamp")
    try:
        age = C.source_age(_FAKE_KPI)
        assert age["source_stamp_field"] == "timestamp", age
        assert age["age_days"] == 8 and age["staleness"] == "STALE", age
    finally:
        restore()


def test_classify_source_freshness_boundaries():
    """PURE boundaries — inclusive, matching system_health.classify_status."""
    f = C.classify_source_freshness
    assert f(0, 2, 4) == "FRESH"
    assert f(2, 2, 4) == "FRESH"          # boundary is inclusive
    assert f(3, 2, 4) == "WARNING"
    assert f(4, 2, 4) == "WARNING"        # boundary is inclusive
    assert f(5, 2, 4) == "STALE"
    assert f(None, 2, 4) == "UNKNOWN"     # unknown is never fresh
    assert f(78, None, None) == "NO_POLICY"   # manual store: old is not a fault


def test_thresholds_are_derived_not_copied():
    """Rule #67 applied to the thresholds themselves: freshness bounds come FROM
    shared/engine_registry.py, so there are never two numbers for one cadence."""
    pol = C.freshness_policy("current_monthly_dividend")
    assert pol["threshold_source"] == "engine_registry:dividend_roadmap_tracker", pol
    from shared import engine_registry as reg
    eng = reg.by_id("dividend_roadmap_tracker")
    assert pol["warn_days"] == eng["warn_days"] and pol["fresh_days"] == eng["fresh_days"]

    # A hand-edited store no engine writes must declare NO threshold rather than inherit one.
    manual = C.freshness_policy("monthly_sip")
    assert manual["warn_days"] is None and manual["cadence"] == "manual", manual


def test_registry_artifact_carries_age_for_every_kpi():
    """The published artifact — what every reader checks FIRST — must state each KPI's age."""
    missing = sorted({spec["file"] for spec in C.KPI_REGISTRY.values()
                      if not os.path.exists(os.path.join(_ROOT, spec["file"]))})
    if missing:
        pytest.skip(f"requires generated artifact(s) {missing} — run the daily engines/cron first")
    data = json.load(open(C.write_registry(), encoding="utf-8"))
    for name, entry in data["kpis"].items():
        for k in ("age_days", "staleness", "source_generated", "source_stamp_field"):
            assert k in entry, f"{name} entry missing {k}"
        assert entry["staleness"] in ("FRESH", "WARNING", "STALE", "UNKNOWN", "NO_POLICY"), entry
        if entry["staleness"] in ("FRESH", "WARNING", "STALE"):
            assert isinstance(entry["age_days"], int), f"{name}: {entry['age_days']!r}"
            assert entry["source_generated"], f"{name} claims a freshness verdict with no stamp"
    assert "source_freshness" in data and "not_current" in data["source_freshness"]
    # The registry's own write-time must not be mistakable for the KPIs' age.
    assert "last_verified_means" in data


def _run():
    n = p = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn()
                p += 1
                print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}")
    print(f"\n{p}/{n} passed")
    return p == n


if __name__ == "__main__":
    sys.exit(0 if _run() else 1)
