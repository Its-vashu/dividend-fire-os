"""
NET WORTH — one number, one truth (ABSOLUTE RULE #67).

WHAT THIS GUARDS:
  outputs/reports/money_cockpit.json  ->  net_worth   Rs 512,345.50  (_meta "derived")
  outputs/reports/networth.json       ->  total       Rs 518,765.25  (_meta "canonical")
  A DERIVED artifact publishing a rupee figure that contradicts the CANONICAL one, under a
  DIFFERENT field name (`net_worth` vs `total`), with nothing in the system able to notice.
  (The figures are examples.)

  It happens without any rival computation: the cockpit calls resolve_kpi(), copies the
  value into its own artifact under its own field name, and that copy then goes stale while
  the canonical file moves on. scripts/autonomous_brief.py sends it to the phone.

  test_canonical_consistency.py compares cockpit-vs-canonical AT BUILD TIME, in-process,
  and so can never see a shipped artifact rot on disk. THESE tests read what is actually
  ON DISK, which is what the owner and the daily brief read.

WHAT IS ENFORCED:
  1. exactly one canonical (file, field, writer) owns the net-worth rupee total;
  2. no artifact anywhere publishes a second net-worth number under a different field name,
     unless it is a DECLARED, formula-checked different quantity (Rule #67 clause 4);
  3. the cockpit resolves through the registry instead of hard-coding networth.json;
  4. a canonical value computed from a holdings generation that no longer exists is
     published as UNKNOWN, not as fact (Rule #65/#66).
"""
import ast
import json
import os
from datetime import datetime

import pytest

from shared import canonical as c

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CANONICAL_FILE = "outputs/reports/networth.json"
REGISTRY_MIRROR = "outputs/reports/canonical_registry.json"
# Canonical rounds to 2dp; some consumers display whole rupees. A sub-rupee gap on a large
# total is a rendering convention, not a rival number.
EPS = 1.0


def _read(rel):
    try:
        with open(os.path.join(_ROOT, rel), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _canonical_total():
    val, _src = c.resolve_kpi("net_worth_total")
    return val


def _iter_artifacts():
    """Every JSON the owner (or the daily brief) could read a number out of."""
    for sub in ("outputs/reports", ""):
        d = os.path.join(_ROOT, sub) if sub else _ROOT
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json"):
                continue
            rel = f"{sub}/{name}" if sub else name
            doc = _read(rel)
            if isinstance(doc, dict):
                yield rel, doc


def _stamp(doc):
    """UTC build time of an artifact, from _meta.last_verified. `generated` is deliberately NOT
    used as a fallback: it is written with datetime.now(), so it is IST on a local run and UTC
    in the cloud cron — comparing those across artifacts silently mis-orders them by 5.5h."""
    raw = ((doc or {}).get("_meta") or {}).get("last_verified")
    try:
        return datetime.strptime(str(raw), "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def _find_alias_numbers(doc, aliases):
    """Recursively yield (dotted_path, field, value) for numeric net-worth-named fields."""
    out = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                p = f"{path}.{k}" if path else k
                if k in aliases and isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.append((p, k, float(v)))
                walk(v, p)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(doc, "")
    return out


def rival_net_worth_numbers(artifacts, canon, canon_at):
    """PURE detection rule, so it can be replayed against the example below
    rather than only against whatever happens to be on disk today.

    `artifacts` is an iterable of (relative_path, parsed_json)."""
    aliases = set(c.NET_WORTH_FIELD_ALIASES)
    problems = []
    for rel, doc in artifacts:
        if rel in (CANONICAL_FILE, REGISTRY_MIRROR):
            continue                      # the source itself, and the registry's mirror of it
        if (doc.get("_meta") or {}).get("artifact_type") == "historical":
            continue                      # append-only logs: holding PAST values is their job
        alias_numbers = _find_alias_numbers(doc, aliases)
        if not alias_numbers:
            continue
        at = _stamp(doc)
        if at is None:
            problems.append(f"{rel}: publishes a net-worth figure with no _meta.last_verified — "
                            "without a build stamp nobody can tell a lagging copy from a lying "
                            "one (Rule #67 clause 5)")
            continue
        if at < canon_at:
            continue                      # rebuilt before canonical moved: lag, not divergence
        for path, field, value in alias_numbers:
            exc = c.NET_WORTH_ALIAS_EXCEPTIONS.get((rel, field))
            if exc:
                expected = c.evaluate_alias_exception(exc, doc, canon)
                if expected is None:
                    problems.append(
                        f"{rel}:{path} — declared exception could not be verified (its stated "
                        f"formula '{exc['formula']}' did not evaluate)")
                elif abs(value - expected) > EPS:
                    problems.append(
                        f"{rel}:{path} = {value} but its DECLARED formula '{exc['formula']}' "
                        f"says {expected} — the exception has rotted")
                continue
            if abs(value - canon) > EPS:
                problems.append(
                    f"{rel}:{path} = {value} contradicts canonical {CANONICAL_FILE}:total = "
                    f"{canon} (delta {value - canon:+.2f}). Rule #67: read the canonical value, "
                    "do not publish a rival copy. If it is a genuinely DIFFERENT quantity, give "
                    "it a different field name and declare it in "
                    "canonical.NET_WORTH_ALIAS_EXCEPTIONS.")
    return problems


# ------------------------------------------------------------------ 1. one owner
def test_net_worth_kpis_resolve_to_one_file_with_one_writer():
    """Both the total and its breakdown must be owned by ONE file and ONE writer."""
    have = {k: c.KPI_REGISTRY[k] for k in ("net_worth_total", "net_worth_breakdown")
            if k in c.KPI_REGISTRY}
    assert set(have) == {"net_worth_total", "net_worth_breakdown"}, (
        "net_worth_breakdown must be registered too — otherwise consumers hard-code "
        f"{CANONICAL_FILE} to get the breakdown, which is how the path drifts. Have: {list(have)}")
    assert {s["file"] for s in have.values()} == {CANONICAL_FILE}
    assert {s["writer"] for s in have.values()} == {"shared/networth.py"}


def test_registered_net_worth_fields_actually_exist_in_the_canonical_file():
    doc = _read(CANONICAL_FILE)
    if doc is None:
        pytest.skip("networth.json not generated in this checkout")
    assert isinstance(doc.get("total"), (int, float))
    assert isinstance(doc.get("breakdown"), dict)
    assert (doc.get("_meta") or {}).get("artifact_type") == "canonical"


# ------------------------------------------------------------------ 2. THE guard
def test_no_artifact_publishes_a_second_net_worth_number():
    """FAILS if any artifact on disk carries a net-worth rupee figure that is neither the
    canonical value nor a DECLARED, formula-checked different quantity.

    Example: money_cockpit.json's `net_worth` (512,345.50) against canonical `total`
    (518,765.25).

    WHAT COUNTS AS A VIOLATION (and what does not):
      A multi-engine pipeline always has some artifact that has not rebuilt since canonical
      moved. An artifact OLDER than canonical that disagrees is ordinary lag — it must still
      declare canonical_source so a reader can see it is a copy, which the sibling provenance
      test enforces. The pathological case is an artifact
      AT LEAST AS FRESH as canonical that STILL disagrees: it was rebuilt, had every chance to
      read the source it names, and published a different number anyway. That is a copy that
      is no longer reading its source.
    """
    canon = _canonical_total()
    canon_doc = _read(CANONICAL_FILE)
    canon_at = _stamp(canon_doc)
    if canon is None or canon_at is None:
        pytest.skip("canonical net worth not generated/stamped in this checkout")

    problems = rival_net_worth_numbers(_iter_artifacts(), canon, canon_at)
    assert not problems, "second net-worth number(s) published:\n  " + "\n  ".join(problems)


def test_the_27_aug_2026_incident_is_detected():
    """REGRESSION: a money_cockpit.json NEWER than the canonical file that still publishes a
    different number. A rebuilt copy that disagrees with the source it names is the
    violation, and the rule must catch it even though it tolerates ordinary lag."""
    canon, canon_at = 518765.25, datetime(2026, 8, 26, 10, 57, 6)
    incident = [(
        "outputs/reports/money_cockpit.json",
        {"_meta": {"artifact_type": "derived",
                   "generated_by": "engines/cockpit/money_cockpit.py",
                   "last_verified": "2026-08-27T15:16:01Z",
                   "canonical_source": "canonical_registry.json"},
         "generated": "2026-08-27 20:46",
         "net_worth": 512345.5},
    )]
    problems = rival_net_worth_numbers(incident, canon, canon_at)
    assert problems, "the guard must flag a fresher copy that disagrees with its source"
    assert "money_cockpit.json:net_worth = 512345.5" in problems[0]
    assert "518765.25" in problems[0]


def test_lag_is_tolerated_but_a_rebuilt_disagreement_is_not():
    """The two sides of the rule, stated as one test so neither can be loosened alone."""
    canon, canon_at = 515050.25, datetime(2026, 8, 27, 18, 14, 54)
    meta = {"artifact_type": "derived", "generated_by": "x.py",
            "canonical_source": "outputs/reports/networth.json"}

    lagging = [("outputs/reports/x.json",
                {"_meta": {**meta, "last_verified": "2026-08-26T10:00:00Z"},
                 "net_worth": 518765.25})]
    assert not rival_net_worth_numbers(lagging, canon, canon_at), \
        "an artifact built BEFORE canonical moved is lag, not a rival number"

    rebuilt = [("outputs/reports/x.json",
                {"_meta": {**meta, "last_verified": "2026-08-27T19:00:00Z"},
                 "net_worth": 518765.25})]
    assert rival_net_worth_numbers(rebuilt, canon, canon_at), \
        "an artifact rebuilt AFTER canonical moved must agree with it"

    unstamped = [("outputs/reports/x.json", {"_meta": meta, "net_worth": 515050.25})]
    assert rival_net_worth_numbers(unstamped, canon, canon_at), \
        "no build stamp = a copy whose freshness cannot be judged; that must fail too"


def test_every_republisher_declares_where_the_number_came_from():
    """A copy without provenance is how a frozen copy survives unnoticed."""
    canon = _canonical_total()
    if canon is None:
        pytest.skip("canonical net worth not generated in this checkout")
    aliases = set(c.NET_WORTH_FIELD_ALIASES)
    problems = []
    for rel, doc in _iter_artifacts():
        if rel in (CANONICAL_FILE, REGISTRY_MIRROR):
            continue
        if not _find_alias_numbers(doc, aliases):
            continue
        # An artifact may legitimately be canonical for its OWN KPI (goal_timeline.json owns
        # years_to_goal) while carrying net worth as an input — what it may never do is carry
        # the number with no statement of where it came from.
        if not (doc.get("_meta") or {}).get("canonical_source"):
            problems.append(f"{rel}: republishes net worth without _meta.canonical_source")
    assert not problems, "provenance problems:\n  " + "\n  ".join(problems)


# ------------------------------------------------------------------ 3. no hard-coded path
def test_cockpit_does_not_hardcode_the_canonical_networth_path():
    """The cockpit read the number via resolve_kpi but the BREAKDOWN via a hard-coded
    `_load("outputs/reports/networth.json")` — two reads of a moving file, and exactly the
    hard-coding Rule #67's contract forbids."""
    path = os.path.join(_ROOT, "engines", "cockpit", "money_cockpit.py")
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())

    # Docstrings may (and do) name the file while explaining the problem; only string
    # literals that reach RUNTIME are hard-coded paths.
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstrings.add(id(body[0].value))

    hits = [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and "networth.json" in n.value and id(n) not in docstrings]
    assert not hits, (f"money_cockpit.py hard-codes the canonical path {hits} — resolve it "
                      "through shared.canonical instead (Rule #67).")


# ------------------------------------------------------------------ 4. stale basis -> unknown
def test_cockpit_publishes_unknown_when_canonical_was_built_on_dead_holdings():
    """Rule #66: holdings.json is the authority. A net worth computed from a holdings
    generation that no longer exists is not a fact about the owner's money — the cockpit must say
    'unknown' rather than republish it confidently (which is what it did for 13 days)."""
    from engines.cockpit import money_cockpit as mc

    out = mc.build(write=False)
    src = out.get("net_worth_source")
    assert isinstance(src, dict), "cockpit must publish net_worth_source provenance"
    for key in ("file", "field_path", "writer", "canonical_generated", "stale"):
        assert key in src, f"net_worth_source missing '{key}'"
    assert src["file"] == CANONICAL_FILE

    if src["stale"]:
        assert out.get("net_worth") is None, (
            "canonical net worth was computed from a holdings generation that no longer "
            f"exists ({src.get('stale_reason')}) — the cockpit must publish None/unknown")
        assert out.get("networth_breakdown") is None, \
            "a stale breakdown must not be published either"
    else:
        assert out.get("net_worth") == _canonical_total()


def test_cockpit_build_matches_canonical_when_fresh():
    """Build-time equality — the copy is verbatim or it is nothing."""
    canon = _canonical_total()
    if canon is None:
        pytest.skip("canonical net worth not generated in this checkout")
    from engines.cockpit import money_cockpit as mc
    out = mc.build(write=False)
    nw = out.get("net_worth")
    assert nw is None or nw == canon, f"cockpit net_worth {nw} != canonical {canon}"
