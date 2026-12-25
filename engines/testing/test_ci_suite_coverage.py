"""
Guard: CI must actually RUN every engine test suite, and the list must not drift.

The `Engine tests` step in .github/workflows/ci.yml passes every suite by explicit path.
That list is hand-maintained, so it can silently rot. A suite that is missing from it,
such as test_artifact_integrity.py (write gate), test_market_data.py (read boundary),
test_holdings_single_source.py (single holdings source) or test_script_bootstrap.py
(cron-script imports), is green locally and unenforced on push. That is the worst of both
worlds: the guard exists, nobody runs it, and everyone believes it is on.

This test closes the loop. Adding a new engines/testing/test_*.py without wiring it into
the workflow now fails here, with the missing filename in the message.

"Wired" is deliberately narrow: a suite counts only if it is on a runnable (non-comment)
line INSIDE the `Engine tests` step. A filename mentioned in prose, or in another step
such as the import smoke-test, does not count — vouching for a suite nobody runs is the
failure mode this file exists to prevent.

Offline, read-only, stdlib only (PyYAML is not a pinned CI dependency, so the workflow is
parsed line-wise rather than with a YAML loader).
"""
from __future__ import annotations

import glob
import os
import re

# ---------------------------------------------------------------------------
# EXPLICIT EXCLUSION LIST — basename -> one-line reason.
#
# A suite belongs here ONLY if it genuinely cannot run in headless offline CI:
#   * needs live network (a real vendor/API call, not a monkeypatched one)
#   * needs an interactive/authenticated dependency CI has no access to
#   * needs a platform or binary the ubuntu-latest runner does not have
#
# It is NEVER a place to park a failing suite. A red suite means the code is wrong or
# the test encodes a stale fact — fix one of those. Silencing it here converts a real
# defect into a permanent blind spot, which is exactly the hole this file was written
# to close.
#
# The list is empty on purpose: every suite passes with the network blocked (dead
# HTTP(S)/ALL_PROXY pointing at a closed port). They monkeypatch yfinance, or skip
# cleanly when a generated artifact is absent.
# ---------------------------------------------------------------------------
EXCLUSIONS: dict[str, str] = {}

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_CI_REL = ".github/workflows/ci.yml"
_TESTS_REL = "engines/testing"

# The four data-integrity guards. Named explicitly so that dropping
# one from the workflow fails with a message that says WHICH protection was lost, rather
# than a generic "a suite is missing".
PHASE_A_GUARDS = {
    "test_artifact_integrity.py": "A1 — the write gate (shared/paths.write_json)",
    "test_market_data.py": "A2 — the validated read boundary (shared/market_data.py)",
    "test_holdings_single_source.py": "A4 — holdings.json is the only holdings source",
    "test_script_bootstrap.py": "A5 — cron-invoked engines import when run as scripts",
}

_SUITE_RE = re.compile(r"engines/testing/(test_[A-Za-z0-9_]+\.py)")

# The workflow step that actually runs the engine suites. Matching is scoped to this
# step so that a filename appearing in some OTHER step (the import smoke-test, a future
# lint step) can never register as "wired" — that would be the same false confidence
# this guard exists to remove, just relocated.
ENGINE_STEP_NAME = "Engine tests"
_STEP_RE = re.compile(r"^(\s*)-\s+name:\s*(.*)$")


def engine_step_block(text: str) -> str:
    """Return only the lines of the `Engine tests` step (its `- name:` line through the
    line before the next step at the same indentation).

    Returns "" when no such step exists — the caller turns that into a loud failure
    rather than a silent "nothing is wired".
    """
    lines = text.splitlines()
    start = None
    indent = ""
    for i, raw in enumerate(lines):
        m = _STEP_RE.match(raw)
        if not m:
            continue
        if start is None:
            if m.group(2).startswith(ENGINE_STEP_NAME):
                start, indent = i, m.group(1)
            continue
        # inside the step: the next sibling step (same indentation) ends it
        if m.group(1) == indent:
            return "\n".join(lines[start:i])
    if start is None:
        return ""
    return "\n".join(lines[start:])


def _executable_matches(text: str):
    """Yield every suite basename that appears on a line the shell would actually run.

    Comment lines are skipped on purpose: a filename mentioned in prose is not a wired
    test, and counting it would recreate the exact false-confidence this guard exists
    to remove.
    """
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            continue
        line = line.split(" #", 1)[0]          # drop a trailing inline comment
        yield from _SUITE_RE.findall(line)


def referenced_suites(text: str) -> set[str]:
    """Suite basenames the workflow actually RUNS."""
    return set(_executable_matches(text))


def duplicate_references(text: str) -> list[str]:
    """Suite basenames the workflow runs more than once (a merge/copy-paste artefact —
    pytest would collect the file twice and the list stops being readable)."""
    seen: dict[str, int] = {}
    for name in _executable_matches(text):
        seen[name] = seen.get(name, 0) + 1
    return sorted(n for n, c in seen.items() if c > 1)


def _workflow_text() -> str:
    with open(os.path.join(_ROOT, _CI_REL), encoding="utf-8") as f:
        return f.read()


def wired_suites() -> set[str]:
    """Suite basenames the real workflow runs in its `Engine tests` step."""
    return referenced_suites(engine_step_block(_workflow_text()))


def discovered_suites() -> set[str]:
    """Every test suite that exists on disk under engines/testing/."""
    return {
        os.path.basename(p)
        for p in glob.glob(os.path.join(_ROOT, _TESTS_REL, "test_*.py"))
    }


def unwired(discovered, wired, exclusions) -> list[str]:
    """Suites that exist but are neither run by CI nor documented as excluded."""
    return sorted(set(discovered) - set(wired) - set(exclusions))


# --------------------------------------------------------------------------- the guard


def test_engine_test_step_exists():
    """Everything below reads the `Engine tests` step. If it is renamed or deleted, say so
    directly instead of reporting all 100+ suites as unwired."""
    assert engine_step_block(_workflow_text()).strip(), (
        "%s has no step named %r — the engine suites are not being run at all "
        "(or the step was renamed; update ENGINE_STEP_NAME in this file to match)."
        % (_CI_REL, ENGINE_STEP_NAME)
    )


def test_every_suite_is_wired_into_ci_or_explicitly_excluded():
    """The drift guard itself: no suite may exist without being run or documented."""
    missing = unwired(discovered_suites(), wired_suites(), EXCLUSIONS)
    assert not missing, (
        "these engine test suites exist but CI never runs them — add each path to the\n"
        "'Engine tests' step in %s, or (only if it truly cannot run offline in CI) add it\n"
        "to EXCLUSIONS in this file with a one-line reason:\n  %s"
        % (_CI_REL, "\n  ".join(missing))
    )


def test_phase_a_guards_are_wired():
    """A1/A2/A4/A5 protect money-grade invariants — they must never fall out of CI."""
    wired = wired_suites()
    lost = sorted(f"{name} ({why})" for name, why in PHASE_A_GUARDS.items() if name not in wired)
    assert not lost, (
        "Phase A guard(s) dropped from %s — the protection is no longer enforced on push:\n  %s"
        % (_CI_REL, "\n  ".join(lost))
    )


def test_ci_only_lists_suites_that_exist():
    """A renamed/deleted suite left behind in the workflow makes CI fail on a path error;
    catch it here with a message that names the stale entry."""
    stale = sorted(wired_suites() - discovered_suites())
    assert not stale, (
        "%s runs suites that no longer exist on disk: %s" % (_CI_REL, ", ".join(stale))
    )


def test_ci_lists_each_suite_exactly_once():
    dupes = duplicate_references(engine_step_block(_workflow_text()))
    assert not dupes, (
        "%s runs these suites more than once — delete the duplicate path(s): %s"
        % (_CI_REL, ", ".join(dupes))
    )


def test_exclusions_are_real_files_with_real_reasons():
    """No stale or hand-wavy exclusions: each must name a file that exists and say why."""
    on_disk = discovered_suites()
    problems = []
    for name, reason in EXCLUSIONS.items():
        if name not in on_disk:
            problems.append(f"{name}: excluded but no such file — delete the entry")
        if not reason or len(reason.strip()) < 10:
            problems.append(f"{name}: exclusion needs a real one-line reason")
    assert not problems, "\n".join(problems)


def test_no_suite_is_both_excluded_and_wired():
    """Contradictory bookkeeping — the exclusion is stale and hides the true state."""
    both = sorted(set(EXCLUSIONS) & wired_suites())
    assert not both, (
        "these are BOTH listed in %s and in EXCLUSIONS — drop the exclusion: %s"
        % (_CI_REL, ", ".join(both))
    )


# ------------------------------------------------------- the parser's own unit tests
# EXCLUSIONS is empty today, so the mechanism above is exercised only on the happy path.
# These pin the parsing rules directly, on synthetic text, so a future edit cannot quietly
# turn a comment mention into a false "wired".


def test_parser_counts_run_lines_and_ignores_comments():
    text = (
        "      # engines/testing/test_only_mentioned.py is a runtime utility\n"
        "      - name: Engine tests\n"
        "        run: |\n"
        "          python -m pytest \\\n"
        "            engines/testing/test_real_one.py \\\n"
        "            engines/testing/test_second.py -q\n"
    )
    assert referenced_suites(text) == {"test_real_one.py", "test_second.py"}


def test_parser_ignores_a_trailing_inline_comment():
    text = "            engines/testing/test_kept.py \\  # engines/testing/test_dropped.py\n"
    assert referenced_suites(text) == {"test_kept.py"}


def test_parser_ignores_a_bare_glob():
    """'engines/testing/*.py' in prose must not be read as wiring anything."""
    assert referenced_suites("          # other engines/testing/*.py files\n") == set()


def test_unwired_flags_a_new_suite_and_honours_an_exclusion():
    """The whole point of the guard, on synthetic inputs: a brand-new suite is reported,
    and only an explicit exclusion silences it. EXCLUSIONS is empty in the real tree, so
    without this the exclusion branch would never be exercised."""
    on_disk = {"test_a.py", "test_b.py", "test_new.py"}
    wired = {"test_a.py", "test_b.py"}
    assert unwired(on_disk, wired, {}) == ["test_new.py"]
    assert unwired(on_disk, wired, {"test_new.py": "needs live network"}) == []


_SYNTHETIC_WORKFLOW = (
    "      - name: Tests (app/tests)\n"
    "        run: python -m pytest app/tests -q\n"
    "\n"
    "      - name: Engine tests (pure-logic suites)\n"
    "        run: |\n"
    "          python -m pytest \\\n"
    "            engines/testing/test_inside.py -q\n"
    "\n"
    "      - name: Import smoke\n"
    "        run: python -c \"print('engines/testing/test_outside.py')\"\n"
)


def test_block_scoping_excludes_other_steps():
    """A suite named in a DIFFERENT step must not count as wired — finding (8): matching
    anywhere in the file would let the import-smoke step vouch for an unrun suite."""
    block = engine_step_block(_SYNTHETIC_WORKFLOW)
    assert referenced_suites(block) == {"test_inside.py"}
    # ...even though a whole-file scan (what `grep` does) would happily find both.
    assert referenced_suites(_SYNTHETIC_WORKFLOW) == {"test_inside.py", "test_outside.py"}


def test_block_scoping_reads_to_end_of_file_for_a_trailing_step():
    text = (
        "      - name: Engine tests\n"
        "        run: |\n"
        "          python -m pytest engines/testing/test_last.py -q\n"
    )
    assert referenced_suites(engine_step_block(text)) == {"test_last.py"}


def test_block_scoping_returns_empty_when_the_step_is_missing():
    """Renaming the step must be detectable (test_engine_test_step_exists), not silently
    turn every suite into 'unwired'."""
    text = "      - name: Something else\n        run: python -m pytest engines/testing/test_x.py\n"
    assert engine_step_block(text) == ""


def test_parser_reports_duplicates():
    text = (
        "            engines/testing/test_a.py \\\n"
        "            engines/testing/test_b.py \\\n"
        "            engines/testing/test_a.py -q\n"
    )
    assert duplicate_references(text) == ["test_a.py"]
    assert duplicate_references("            engines/testing/test_a.py -q\n") == []
