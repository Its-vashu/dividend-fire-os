"""
Guard: no user-facing string anywhere in the repo may call a strategy "validated" while
outputs/reports/forward_test_verdict.json — the file that decides whether real money may
ever be deployed — currently calls it FALSIFIED.

WHY THIS EXISTS
---------------
This bug class is easy to repeat: an artifact can assert one thing in one field and its
denial in another. Nothing stops a new instance appearing — a new doc, a new comment, a new f-string
that quietly says "the validated dip-hold edge" without checking the canonical verdict. This
is that guard, widened past the single-file scope of forward_test_verdict's own self-check
(test_forward_test_verdict.py::test_no_field_calls_a_falsified_strategy_validated_*).

THE VERDICT IS READ LIVE, NEVER HARDCODED
------------------------------------------
`_falsified_strategies()` reads outputs/reports/forward_test_verdict.json fresh, every run.
If dip-hold — or any strategy — is ever genuinely re-validated by a new passing OOS artifact,
this guard's target set becomes empty and it stops checking that strategy automatically. It
follows the artifact; it does not assert "dip-hold is falsified" as a fact of its own.

THE HARD PART: DISTINGUISHING ASSERTION FROM NEGATION, HISTORY AND HOMONYMS
------------------------------------------------------------------------------
A naive "does 'validated' appear near 'dip-hold'?" scan is far too noisy: "validated" is used
constantly in this codebase for things that are NOT an edge-validity claim —
"validated 20-name whitelist" (whitelist MEMBERSHIP), "validated setup" (a per-stock boolean
matching predefined screening criteria), `"validated": validated_setup` (a dict key), "validated
OOS recent-half rate" (a variable/prior name). None of those assert the STRATEGY is proven.

The actual recurring dangerous idiom is the two-word PHRASE
"validated edge" (or "edge ... validated" / "validated ... edge" within a few words either
order) — not bare "validated". That keeps the hits to label/headline-shaped claims, not
per-stock/whitelist/dict-key noise. See `_CLAIM_RE`.

Within that narrower target, four more distinctions are load-bearing (each proven below by
replaying REAL text, not invented examples):
  1. STRIKETHROUGH (`~~...~~`) is this repo's own correction convention — exempt.
  2. NEGATION within the same ~90-char backward window ("not", "never", "zero", "FALSIFIED",
     "used to", "no longer", ...) — exempt. Backward-only (not bidirectional): a forward
     window would let an unrelated LATER negation in the same sentence clear a real violation
     (deep_value_alert.py's OLD bug: "...validated edge. It is NOT a price prediction" — the
     NOT negates "a price prediction", not "validated edge", and must NOT clear it).
  3. QUOTED text (`"..."`) followed *or* preceded, within the same local window, by an arrow
     (`->`/`→`) or a negation word — exempt. This is this repo's own "wrong belief -> correction"
     editorial idiom (docs/OPERATING_PRINCIPLES.md: `"We have a validated edge" -> we have zero
     validated timing edge`) and its heading variant ("the 'only validated edge' claim
     ... is contradicted by ...").
  4. A `"label": "..."` JSON/dict VALUE is naming an artifact/check, not asserting a strategy's
     current status (shared/engine_registry.py: `"label": "validated edge (weekly OOS)"` names
     the weekly re-prove job; it is not a claim that the job currently passes) — exempt.

Whitespace is normalised (newlines -> spaces) before matching, because docstrings/markdown
wrap at ~80-100 chars and a same-sentence negation must not be missed just because the source
happens to wrap where it wraps (deep_value_alert.py's real, now-fixed text wraps exactly this
way: "...NOT a\\nvalidated edge.").

SCOPE DECISIONS, EACH JUSTIFIED
--------------------------------
  * SCANNED: .py and .md source under the repo, EXCLUDING engines/testing/ (test fixtures
    legitimately embed the old buggy strings verbatim to prove guards catch them - this file
    and test_forward_test_verdict.py both do exactly that), archive/ (dead code), and any
    generated-artifact directory (see below).
  * NOT SCANNED: outputs/**/*.json and mobile/assets|build/**/*.json. These are GENERATED
    artifacts that self-correct the next time their producing script runs; a source-code fix
    already landing in shared/strategy_lab.py or engines/advisor/answer_pack.py does not
    retroactively rewrite a JSON file already committed to disk. Failing CI on a file nobody
    edits, that fixes itself on the next cron run, is exactly the flapping guard this repo's
    own test_ci_suite_coverage.py warns against for a different bug class ("never a place to
    park a failing suite") - the same discipline applies here in reverse: never a place to
    fail a passing pipeline.

KNOWN LIMITATION, STATED PLAINLY (not swept under the rug)
-------------------------------------------------------------
The target is the PHRASE "validated edge" (or "edge"/"validated" a few words apart), not bare
"validated".
The cost: a claim that says a strategy is "validated" WITHOUT the word "edge" nearby is NOT
caught, for example a "★ = validated" star legend in a file with no phrase-shaped claim
elsewhere. Catching bare "validated" is nearly all noise (whitelist membership, dict keys,
per-stock setup flags), and a guard that fails on correct code gets disabled. This trade-off
is deliberate.

KNOWN OUTSTANDING VIOLATIONS ARE A GRANDFATHER LIST, NOT A PASS
------------------------------------------------------------------
KNOWN_VIOLATIONS below names, repo-relative path by path, every file allowed to carry a
remaining match, each with its reasoning. This file does NOT assert zero violations (that
would be false) and does NOT silently ignore them (that would defeat the point). It asserts:
no violation exists OUTSIDE this list - i.e. it fails loudly the moment a NEW instance appears
anywhere else in the repo, while the known ones stay visible here for whoever cleans up. When
a listed file is fixed, its scan stops finding anything there and the entry goes inert; remove
it whenever convenient.

CURRENT ENTRIES
  KNOWN_VIOLATIONS holds 2 entries. Each is a known false positive or correct history, not
  outstanding debt.
"""
from __future__ import annotations

import json
import os
import re

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_VERDICT_FILE = os.path.join(_ROOT, "outputs", "reports", "forward_test_verdict.json")

# Regex ALIASES (not literal substrings): "dip-hold", "dip_hold", "dip hold" AND the
# "dip-buy-and-hold" phrasing actually used in real prose (docs/PRODUCTION_ARCHITECTURE.md)
# all need to match one pattern, or a real violation is missed on wording alone.
STRATEGY_ALIAS_PATTERNS = {
    "dip_hold": re.compile(r"dip[-\s_]*(?:buy[-\s_]*and[-\s_]*)?hold", re.I),
    "short_tf": re.compile(r"short[-\s_]*tf", re.I),
}

_NEGATION_WORDS = (r"not|never|n't|isn't|cannot|can't|zero|no|false|falsified|"
                   r"contradict\w*|unvalidated|used to|no longer|previously|formerly")
_NEGATION_RE = re.compile(r"\b(" + _NEGATION_WORDS + r")\b", re.I)
_BACKWARD_WINDOW = 90

# THE narrowed target -- see module docstring for why bare "validated" is too noisy and
# this two-word-phrase target is the actual recurring dangerous idiom.
_CLAIM_RE = re.compile(
    r"\bvalidated\b(?:\s+\S+){0,3}\s+edge\b|\bedge\b(?:\s+\S+){0,3}\s+\bvalidated\b", re.I)
_LABEL_KEY_RE = re.compile(r'"label"\s*:\s*"\s*$')

_EXCLUDE_DIRS = {".git", "archive", "outputs", "node_modules", ".pytest_cache",
                 "__pycache__", ".venv", "venv"}
_EXCLUDE_PATH_SUBSTR = ("engines/testing", "mobile/build", "mobile/assets", "/tests/")
# A test FILE is excluded by its BASENAME, never by a path substring: "test_" as a substring
# also matches engines/validation/forward_test_verdict.py, the engine that WRITES the
# verdict artifact this guard reads, which must be scanned.
_EXCLUDE_BASENAME_PREFIX = "test_"

# Repo-relative paths allowed to carry a "validated edge" phrase about dip_hold, each with its
# reason. A false positive stays listed, or it would fail the guard on the next scan.
KNOWN_VIOLATIONS = {
    "docs/DIP_HOLD_GENERALIZATION.md":
        "CONFIRMED FALSE POSITIVE, not debt -- read the full doc: it is "
        "dated 2026-06-26, THE definitive falsification research report itself. Its opening "
        "line ('the project's only \"validated edge\"') states the prior hypothesis; the "
        "body's own conclusion is 'the system has zero validated timing edge.' Standard "
        "scientific-report structure (state the hypothesis, then refute it) -- rewriting the "
        "opening to satisfy a regex would make honest research prose read worse. Left as-is.",
    "shared/strategy_lab.py":
        "CONFIRMED FALSE POSITIVE, not debt. The "
        "ONE match is inside a live-gated conditional: `if n_val: edge_txt = "
        "f'{n_val} validated edge(s) ...'` only fires when n_val (a COUNT of strategies whose "
        "LIVE-COMPUTED verdict is actually 'VALIDATED') is nonzero; the sibling elif branch "
        "says '0 validated edges -- {name} FALSIFIED' otherwise. Called _dip_hold_card() live "
        "just now: verdict='FALSIFIED', name='Dip-Hold +3% -- FALSIFIED (random beats it OOS)' "
        "-- confirmed the dip-hold branch that says 'validated edge' is dead code for dip_hold "
        "specifically today, reachable only for a genuinely different, currently-nonexistent "
        "validated strategy. Left as-is.",
}


def _falsified_strategies() -> set:
    """Strategy keys forward_test_verdict.json's OWN verdict currently calls FALSIFIED, read
    fresh from the canonical artifact -- never hardcoded (Rule #67/#65)."""
    try:
        with open(_VERDICT_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return set()
    return {name for name, blk in (d.get("strategies") or {}).items()
            if any("FALSIFIED" in str(m).upper() for m in blk.get("what_is_missing", []))}


def _strikethrough_spans(text):
    return [(m.start(), m.end()) for m in re.finditer(r"~~.*?~~", text, re.S)]


def _quoted_spans(text):
    return [(m.start(), m.end()) for m in re.finditer(r'"([^"\n]*)"', text)]


def _in_span(pos, spans):
    return any(s <= pos < e for s, e in spans)


def find_violations(raw_text: str, falsified: set) -> list:
    """PURE. Every un-negated 'validated edge'-shaped claim in *raw_text* about a strategy in
    *falsified*. Returns a list of (strategy_name, context_snippet)."""
    text = re.sub(r"\s+", " ", raw_text)      # join wrapped lines before matching
    strike_spans = _strikethrough_spans(text)
    quote_spans = _quoted_spans(text)
    problems = []
    for m in _CLAIM_RE.finditer(text):
        pos = m.start()
        if _in_span(pos, strike_spans):
            continue
        if _LABEL_KEY_RE.search(text[max(0, pos - 20):pos]):
            continue
        if _NEGATION_RE.search(text[max(0, pos - _BACKWARD_WINDOW):pos]):
            continue
        if _in_span(pos, quote_spans):
            local = text[max(0, pos - 60):pos + 120]
            if re.search(r"->|→", local) or _NEGATION_RE.search(local):
                continue
        window = text[max(0, pos - 200):pos + 200]
        for name, alias_re in STRATEGY_ALIAS_PATTERNS.items():
            if name in falsified and alias_re.search(window):
                problems.append((name, text[max(0, pos - 60):pos + 60]))
                break
    return problems


def _iter_source_files():
    for dirpath, dirnames, filenames in os.walk(_ROOT):
        dirnames[:] = [d for d in dirnames if d not in _EXCLUDE_DIRS]
        for fn in filenames:
            if not (fn.endswith(".py") or fn.endswith(".md")):
                continue
            if fn.startswith(_EXCLUDE_BASENAME_PREFIX):   # a test FILE, not any path with "test_"
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, _ROOT).replace("\\", "/")
            if any(x in rel for x in _EXCLUDE_PATH_SUBSTR):
                continue
            try:
                with open(full, encoding="utf-8", errors="ignore") as f:
                    yield rel, f.read()
            except OSError:
                continue


# ------------------------------------------------------------------ 1. claim shapes to catch
def test_replays_the_real_historical_bugs_and_fails_on_each():
    """Every string below is a claim shape this guard exists to catch. Each must be caught."""
    falsified = {"dip_hold"}
    real_bugs = [
        # An artifact label (test_forward_test_verdict.py checks the artifact itself; this
        # checks the same STRING SHAPE anywhere else in the repo).
        '"deployment_strategy": "dip_hold (only validated edge — Rule #65)"',
        # A hardcoded return string.
        'return "ONE validated edge (dip-hold +3%), paper-only (Rule #57)."',
        # A brief line. Bare "validated" with no "edge" is not caught; see KNOWN LIMITATION
        # in the module docstring.
        'dip-hold "the ONLY OOS-validated edge"',
        # The plain claim, not struck through.
        "the ONLY validated edge for dip-hold",
    ]
    for bug in real_bugs:
        hits = find_violations(bug, falsified)
        assert hits, f"guard did not catch a stale claim: {bug!r}"


# ------------------------------------------------------------------ 2. must pass clean
def test_passes_clean_on_correctly_negated_and_historical_usage():
    """Every string below is CURRENT, real repo text (or a faithful reconstruction of it) that
    correctly discusses the falsification. None of these may ever be flagged."""
    falsified = {"dip_hold"}
    safe_current_text = [
        # the same sentence after the correction.
        "~~the ONLY validated edge~~ FALSIFIED 26-Jun-2026 for dip-hold, see below",
        # docs/OPERATING_PRINCIPLES.md, as it reads today: quoted wrong-belief -> arrow ->
        # negated correction, the repo's own editorial idiom.
        '- "We have a validated edge (dip-hold 92%)" → **we have zero validated timing edge.**',
        # docs/research/EVIDENCE_LEDGER.md, as it reads today.
        'Dip-edge FALSIFIED — the old "only validated edge" (dip-hold +3%) is drift+survivorship',
        # docs/HISTORICAL_REPLAY.md, as it reads today (paraphrased spacing only).
        "Passing replay is a hypothesis to test live, never a validated edge for dip-hold.",
        # engines/prediction/deep_value_alert.py's module docstring, as it reads TODAY --
        # strikethrough + explicit NOT, wrapped across physical lines the
        # way the real file wraps it.
        "then anchors confidence to the dip-hold BASE RATE measured in this repo — NOT a\n"
        "validated edge. ~~The ONE out-of-sample-validated edge in this repo~~: dip-buy a\n"
        "quality name + HOLD to +3% was called that until FALSIFIED 26-Jun-2026",
        # a review heading -- quoting the claim to say it is CONTRADICTED, not asserting it.
        '#### G6 The "only validated edge" claim for dip-hold is contradicted by the repo\'s '
        "own measurement",
        # shared/engine_registry.py's registry label, as it reads today -- names the artifact,
        # is not a claim about current status.
        '"label": "validated edge (weekly OOS)"',
        # engines/analysis/system_health.py's own FIX comment, as it reads today -- quoting
        # the old bug to explain a correction, not asserting it.
        'this used to hardcode "ONE validated edge (dip-hold +3%)" unconditionally, even after',
    ]
    for text in safe_current_text:
        hits = find_violations(text, falsified)
        assert not hits, f"guard incorrectly flagged correct/historical text: {text!r} -> {hits}"


def test_passes_clean_on_known_false_positive_shapes_from_the_real_repo():
    """The usages that motivate the narrow target (see module docstring) -- bare
    'validated' describing whitelist membership, a dict key, a prior/rate label, or an entry
    zone, none of which claim the STRATEGY is proven. These are why the target had to be the
    'validated edge' phrase, not bare 'validated'."""
    falsified = {"dip_hold"}
    non_claims = [
        "reuse the validated 20-name whitelist (the ONLY BUY-eligible names) for dip-hold",
        '"validated": validated_setup,  # True ONLY for the proven (above-200MA) dip-hold setup',
        "dip_hold: validated OOS recent-half rate (outputs/reports/dip_hold_oos.json)",
        "a name is deploy-eligible only if it is in a validated dip-hold entry zone "
        "(or deep-value buy_now)",
    ]
    for text in non_claims:
        hits = find_violations(text, falsified)
        assert not hits, f"guard flagged a non-claim (homonym/whitelist/dict-key use): {text!r}"


def test_catches_the_cross_sentence_negation_trap():
    """A negation LATER in the same sentence, about something else entirely, must not clear a
    real violation earlier in that sentence -- the shape:
    'that one validated edge. It is NOT a price prediction.' The NOT
    negates 'a price prediction', not 'validated edge', and must not launder the claim."""
    falsified = {"dip_hold"}
    trap = ("This is a VALUE/QUALITY screen + that one validated edge for dip-hold. It is NOT "
            "a price\nprediction, NOT a guarantee.")
    hits = find_violations(trap, falsified)
    assert hits, "backward-only negation window regressed -- a later, unrelated negation is " \
                 "clearing a real violation"


# ------------------------------------------------------------------ 3. the guard is not decoration
def test_guard_is_not_a_tautology_it_actually_fails_on_bad_input():
    """If test_replays_the_real_historical_bugs_and_fails_on_each were somehow vacuous (e.g.
    find_violations always returned []), every other test in this file would also pass
    trivially. This proves find_violations can distinguish -- same call, different input,
    different verdict."""
    falsified = {"dip_hold"}
    assert find_violations("the ONLY validated edge for dip-hold", falsified)
    assert not find_violations(
        "~~the ONLY validated edge~~ FALSIFIED for dip-hold", falsified)


def test_no_falsified_strategies_means_no_violations_possible():
    """If forward_test_verdict.json ever shows NO falsified strategies (dip-hold genuinely
    re-validated, or the artifact unreadable), the guard must find nothing to flag -- it
    follows the artifact, it does not independently assert a strategy is bad."""
    assert find_violations("the ONLY validated edge for dip-hold", set()) == []


# ------------------------------------------------------------------ 4. the real repo, live
def test_repo_has_no_stale_edge_claim_outside_the_known_grandfather_list():
    """THE guard. Reads the verdict LIVE, walks real source, and fails the moment a violation
    appears in a file NOT already listed in KNOWN_VIOLATIONS. Files already in KNOWN_VIOLATIONS
    are tolerated, but every one of them is visible above with its reason for whoever picks
    this up next; nothing here is silently ignored."""
    falsified = _falsified_strategies()
    if not falsified:
        pytest.skip("no strategy is currently FALSIFIED per forward_test_verdict.json "
                    "(artifact unreadable, or the edge was genuinely re-validated) -- "
                    "nothing for this guard to check")

    new_violations = []
    for rel, text in _iter_source_files():
        hits = find_violations(text, falsified)
        if hits and rel not in KNOWN_VIOLATIONS:
            new_violations.append((rel, hits))

    assert not new_violations, (
        "NEW stale-edge-claim violation(s) found outside the known grandfather list -- a "
        "strategy this repo's own forward_test_verdict.json calls FALSIFIED is being called "
        "'validated' somewhere new. Add the file to KNOWN_VIOLATIONS with a reason if this is "
        "a deliberate/arguable case, or fix the claim if it is a real regression:\n" +
        "\n".join(f"  {rel}: {hits}" for rel, hits in new_violations))


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
