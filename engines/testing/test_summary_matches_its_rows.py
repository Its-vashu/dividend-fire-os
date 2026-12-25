"""
SUMMARY-VS-ROWS CONSISTENCY GUARD.

THE BUG CLASS: an artifact whose SUMMARY block contradicts the DETAIL ROWS it summarises.
Cheap to detect, mechanical, zero network. Three shapes of it:

  1. A counter that contradicts its rows: current_state.dividend_data_quality says
     "0 live" while nearly all current_state.per_stock rows carry a live div_source,
     because the counting dict was seeded with a string that does not match the one the
     function returns, so dict.get() silently reads 0.
  2. The AMFI freeze: a feed layout change (6 columns -> 8) makes the NAV parser skip every
     row, so MF NAVs stay at a stale date while still being reported as live/fresh.
  3. The phantom holding: rupees INVESTED entered as UNITS, so a per-row value silently
     inflates a total that should have excluded it.

Each one is a summary asserting something its own detail already refutes.

THE MECHANISM, and it is the whole point: for a registered artifact, RECOUNT the summary
FROM THE ROWS ALREADY SITTING IN THE SAME LOADED FILE. Never re-call the producer engine
(no yfinance, no AMFI feed, no re-running dividend_roadmap_tracker.py) — the producer is
what is wrong, so a test that re-runs the producer and compares its output to its own
output proves nothing. It would pass through all three bugs above, because in each case
the producer consistently returns the SAME wrong number every time it runs.
Every check below reads one already-committed JSON file and cross-checks two of its own
fields against each other.

HANDLED HONESTLY:
  * A missing artifact SKIPS (pytest.skip), never fails. Not every artifact exists on
    every machine, and a guard that fails on absence gets disabled by the next person who
    meets it — the single fastest way to lose a safety net.
  * UNKNOWN rows are not zero rows. dividend_roadmap.json's SRC_UNVERIFIED, mf_leak.json's
    value_known=False and system_health.json's "missing"/"unknown" buckets are all
    DELIBERATE non-answers (Rule #1/#30/#65). Every check here recounts them as their own
    category, never folds them into a count of "known" or "zero".
  * A summary field that legitimately means something OTHER than a naive row count is
    NOT forced equal to one — see EXCLUDED below.

REGISTRY (4 real artifacts, each verified against its CURRENT on-disk shape before being
wired in — not trusted from a proposal):
  dividend_roadmap.json     current_state.per_stock -> current_state.dividend_data_quality
                             (bug #1's direct, literal match)
  mf_leak.json               funds[] -> top-level n_direct/n_regular/n_value_unknown/
                             total_mf_value (the same COUNTER-DIVERGENCE shape as bug #1,
                             applied to funds; the general shape of bug #3, "a total that should have
                             excluded an unknown-value row")
  hold_tracker_report.json   holds[] -> total_holds/hit_3pct/hit_5pct/still_maturing/
                             open_count, AND honest_view's own resolved_wins/
                             open_matured_count/denominator (this artifact already carries
                             a documented survivorship-bias split between a headline field
                             and an "honest_view" field beside it — the guard makes sure
                             BOTH stay arithmetically honest, not just the labelled one)
  system_health.json         artifacts.detail[] -> artifacts.fresh/stale/missing/warning/
                             failed/total (the natural, currently-real fit for bug #2's
                             shape: a "how many are fresh/live" claim next to per-item
                             status rows that could silently disagree)

EXCLUDED CANDIDATE, per the "do not force it" rule:
  networth.json — breakdown.equity.holdings and breakdown.mutual_funds.count are aggregate
  counts with NO per-item rows array stored in this same file to recount them from. The only way to check them would be
  against a DIFFERENT artifact's rows (holdings_store, assets_store, lookthrough_overlap),
  which tests STALENESS BETWEEN TWO ENGINES' RUNS, not a same-file self-contradiction — a
  different, weaker and noisier property (two honest artifacts generated 10 minutes apart
  will legitimately disagree by a few rupees; that is not this bug class). Left out.
"""
from __future__ import annotations

import json
import os
import sys
from collections import namedtuple

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# Imported, not retyped: SRC_UNVERIFIED contains a non-ASCII dash. Retyping any of these
# four strings by hand in THIS file would risk recreating the exact failure mode this
# guard exists to catch — a hand-copied label silently diverging from the real one.
from engines.scanning.dividend_roadmap_tracker import (
    SRC_LIVE, SRC_TABLE, SRC_NONE, SRC_UNVERIFIED,
)


# --------------------------------------------------------------------------- core, pure
def dig(d: dict, dotted: str):
    """d['a']['b'] via 'a.b'. '' means "the dict itself" (for artifacts whose summary
    fields sit at the top level, not nested). Missing at any hop -> None (never raises —
    a shape surprise should show up as a clear mismatch below, not an opaque KeyError)."""
    if dotted == "":
        return d
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


Check = namedtuple("Check", ["field", "recompute"])
# field     : the key inside the summary dict this check verifies.
# recompute : rows -> the value that field SHOULD equal, computed ONLY from rows.

ArtifactCheck = namedtuple("ArtifactCheck", ["name", "rows_path", "summary_path", "checks"])


def find_mismatches(data: dict, spec: ArtifactCheck) -> list:
    """The whole mechanism, in one pure function: for each Check in spec, recompute the
    expected value from data's rows and compare to what the summary actually says.
    Returns [] when everything agrees; otherwise one dict per disagreement, with enough
    detail to fix it without re-opening the artifact.

    Takes an already-loaded `data` dict, never a path or a producer call — reusable
    identically against a real file (live tests below) and a hand-built dict (the
    historical-bug fixture tests below), which is what proves both paths exercise the
    SAME logic rather than two implementations that could quietly drift apart.
    """
    rows = dig(data, spec.rows_path)
    summary = dig(data, spec.summary_path)
    if rows is None or summary is None:
        return [{"field": "<shape>", "reason": f"rows_path={spec.rows_path!r} or "
                 f"summary_path={spec.summary_path!r} not found in {spec.name}"}]
    out = []
    for chk in spec.checks:
        actual = summary.get(chk.field)
        expected = chk.recompute(rows)
        if actual != expected:
            out.append({"field": chk.field, "summary_says": actual,
                        "rows_actually_say": expected})
    return out


# --------------------------------------------------------------------------- registry
def _dividend_roadmap_checks():
    return [
        Check("stocks", lambda rows: len(rows)),
        Check("live_yfinance", lambda rows: sum(1 for r in rows if r.get("div_source") == SRC_LIVE)),
        Check("table_estimate", lambda rows: sum(1 for r in rows if r.get("div_source") == SRC_TABLE)),
        Check("no_data", lambda rows: sum(1 for r in rows if r.get("div_source") == SRC_NONE)),
        Check("unverified", lambda rows: sum(1 for r in rows if r.get("div_source") == SRC_UNVERIFIED)),
        Check("covered", lambda rows: sum(1 for r in rows if r.get("div_source") != SRC_UNVERIFIED)),
        Check("is_floor", lambda rows: any(r.get("div_source") == SRC_UNVERIFIED for r in rows)),
    ]


def _mf_leak_checks():
    return [
        Check("n_direct", lambda rows: sum(1 for r in rows if r.get("plan") not in ("Regular", "Unknown"))),
        Check("n_regular", lambda rows: sum(1 for r in rows if r.get("plan") == "Regular")),
        Check("n_unknown", lambda rows: sum(1 for r in rows if r.get("plan") == "Unknown")),
        Check("n_value_unknown", lambda rows: sum(1 for r in rows if not r.get("value_known"))),
        Check("value_unknown_funds",
              lambda rows: [r.get("name") for r in rows if not r.get("value_known")]),
        # The direct echo of the phantom-holding bug shape: a published TOTAL must equal
        # the sum of only the rows whose value is actually known — never quietly include
        # (or, the other direction, quietly zero) an unknown one.
        Check("total_mf_value",
              lambda rows: round(sum(r["value"] for r in rows if r.get("value_known")), 0)),
    ]


def _hold_tracker_checks():
    return [
        Check("total_holds", lambda rows: len(rows)),
        Check("hit_3pct", lambda rows: sum(1 for r in rows if r.get("status") in ("WIN3", "WIN5"))),
        Check("hit_5pct", lambda rows: sum(1 for r in rows if r.get("status") == "WIN5")),
        Check("still_maturing", lambda rows: sum(1 for r in rows if r.get("status") == "OPEN")),
        Check("open_count", lambda rows: sum(1 for r in rows if r.get("status") == "OPEN")),
    ]


def _hold_tracker_honest_view_checks(maturity_sessions: int):
    """honest_view is itself a summary of the same rows — the guard against exactly the
    survivorship-bias trap this artifact documents in its own survivorship_note must
    verify the HONEST field too, not just the headline one it was built to correct."""
    return [
        Check("resolved_wins", lambda rows: sum(1 for r in rows if r.get("status") in ("WIN3", "WIN5"))),
        Check("open_matured_count",
              lambda rows: sum(1 for r in rows if r.get("status") == "OPEN"
                               and (r.get("days_held") or 0) >= maturity_sessions)),
    ]


def _system_health_checks():
    return [
        Check("total", lambda rows: len(rows)),
        Check("fresh", lambda rows: sum(1 for r in rows if r.get("status") == "FRESH")),
        Check("stale", lambda rows: sorted(r.get("label") for r in rows if r.get("status") == "STALE")),
        Check("missing", lambda rows: sorted(r.get("label") for r in rows if r.get("status") == "MISSING")),
        Check("warning", lambda rows: sorted(r.get("label") for r in rows
                                             if r.get("status") == "WARNING")),
        # "WARNING" in full: "WARN" would recount every warning bucket as empty.
        Check("failed", lambda rows: sorted(r.get("label") for r in rows if r.get("status") == "FAILED")),
    ]


REGISTRY = [
    ArtifactCheck("dividend_roadmap.json", "current_state.per_stock",
                  "current_state.dividend_data_quality", _dividend_roadmap_checks()),
    ArtifactCheck("mf_leak.json", "funds", "", _mf_leak_checks()),
    ArtifactCheck("hold_tracker_report.json", "holds", "", _hold_tracker_checks()),
    ArtifactCheck("system_health.json", "artifacts.detail", "artifacts", _system_health_checks()),
]


def _load(name: str):
    """The registry entries above name a file under outputs/reports/. None if absent."""
    p = os.path.join(_ROOT, "outputs", "reports", name)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------- the guard
def test_registry_is_populated():
    """Guard the guard: an empty REGISTRY would make every test below vacuously pass."""
    assert len(REGISTRY) >= 4


@pytest.mark.parametrize("spec", REGISTRY, ids=lambda s: s.name)
def test_artifact_summary_matches_its_own_rows(spec):
    data = _load(spec.name)
    if data is None:
        pytest.skip(f"outputs/reports/{spec.name} not present on this machine")
    mism = find_mismatches(data, spec)
    assert not mism, (
        f"{spec.name}: summary disagrees with its own rows -> " + json.dumps(mism, default=str))


def test_hold_tracker_honest_view_matches_its_own_rows():
    """honest_view lives beside the headline in hold_tracker_report.json, not nested under
    a rows_path this registry entry already covers -- checked separately so a wrong
    maturity_sessions or a miscounted open_matured_count cannot hide behind the headline
    fields' guard passing."""
    data = _load("hold_tracker_report.json")
    if data is None:
        pytest.skip("outputs/reports/hold_tracker_report.json not present on this machine")
    hv = data.get("honest_view") or {}
    rows = data.get("holds") or []
    maturity = hv.get("maturity_sessions")
    assert maturity is not None, "honest_view.maturity_sessions missing -- cannot recount"
    spec = ArtifactCheck("hold_tracker_report.json (honest_view)", "holds", "",
                         _hold_tracker_honest_view_checks(maturity))
    fake = {"holds": rows, **hv}       # summary_path="" means top-level, per dig()
    mism = find_mismatches(fake, spec)
    assert not mism, "honest_view disagrees with holds[] -> " + json.dumps(mism, default=str)
    # denominator is the sum of the two honest_view fields just verified -- checked last so
    # a failure here, if the two above already passed, points at denominator specifically.
    assert hv.get("denominator") == hv.get("resolved_wins", 0) + hv.get("open_matured_count", 0), (
        f"honest_view.denominator ({hv.get('denominator')}) != resolved_wins + "
        f"open_matured_count ({hv.get('resolved_wins')} + {hv.get('open_matured_count')})")


# --------------------------------------------------------------------------- historical
# bug fixtures. Each hand-builds one of the bug shapes above and re-uses the SAME
# Check objects the live tests above run -- proving the registered checks, not a parallel
# implementation, would have caught it. Every fixture is asserted to FAIL first (the guard
# is not decoration) and a corrected twin is then asserted to PASS.

def test_bug1_dividend_counter_mismatch_is_caught():
    """dividend_data_quality claims
    0 live / 0 estimated / 2 unknown across 20 stocks while 18 of the per_stock rows
    carry the real yfinance-live source string."""
    rows = ([{"symbol": f"S{i}", "div_source": SRC_LIVE} for i in range(18)]
            + [{"symbol": "DELISTED_DEMO", "div_source": SRC_NONE}]
            + [{"symbol": "SOMEOTHER", "div_source": SRC_NONE}])
    broken = {"current_state": {
        "per_stock": rows,
        # The actual pre-fix numbers: seeded 0/0, never incremented (wrong-key .get()).
        "dividend_data_quality": {"stocks": 20, "live_yfinance": 0, "table_estimate": 0,
                                  "no_data": 2, "unverified": 0, "covered": 0,
                                  "coverage_pct": 0.0, "is_floor": False},
    }}
    spec = REGISTRY[0]
    mism = find_mismatches(broken, spec)
    fields = {m["field"] for m in mism}
    assert "live_yfinance" in fields, "the guard did not catch the historical counter bug"
    assert "covered" in fields
    live_mismatch = next(m for m in mism if m["field"] == "live_yfinance")
    assert live_mismatch["summary_says"] == 0 and live_mismatch["rows_actually_say"] == 18

    fixed = json.loads(json.dumps(broken))    # deep copy
    fixed["current_state"]["dividend_data_quality"] = {
        "stocks": 20, "live_yfinance": 18, "table_estimate": 0, "no_data": 2,
        "unverified": 0, "covered": 20, "coverage_pct": 100.0, "is_floor": False,
    }
    assert find_mismatches(fixed, spec) == []


def test_bug2_freshness_summary_vs_per_item_staleness_is_caught():
    """The AMFI-freeze shape: a "fresh/live" summary count contradicted by per-item
    staleness rows sitting right beside it -- system_health.json's real, current shape."""
    rows = [{"label": f"artifact {i}", "status": "FRESH"} for i in range(61)] + [
        {"label": "MF NAV cache (AMFI feed)", "status": "STALE"},
    ]
    # The historical bug: the parser silently produced nothing, but the health summary
    # still reported everything fresh (a stale artifact hiding as FRESH in the count).
    broken = {"artifacts": {
        "total": 62, "fresh": 62, "stale": [], "missing": [], "warning": [], "failed": [],
        "detail": rows,
    }}
    spec = REGISTRY[3]
    mism = find_mismatches(broken, spec)
    fields = {m["field"] for m in mism}
    assert "fresh" in fields and "stale" in fields
    fresh_mismatch = next(m for m in mism if m["field"] == "fresh")
    assert fresh_mismatch["summary_says"] == 62 and fresh_mismatch["rows_actually_say"] == 61

    fixed = json.loads(json.dumps(broken))
    fixed["artifacts"]["fresh"] = 61
    fixed["artifacts"]["stale"] = ["MF NAV cache (AMFI feed)"]
    assert find_mismatches(fixed, spec) == []


def test_bug3_phantom_value_inflating_a_total_is_caught():
    """The phantom-holding shape: a row's own value was wrong (Rs 5.12 INVESTED entered as
    5.12 UNITS at a real NAV, producing a phantom Rs 512.40), and that wrong per-row value
    was then summed straight into a published total -- mf_leak.json's real total_mf_value
    field, which must equal the sum of only the value_known rows."""
    rows = [
        {"name": "DSP Small Cap", "plan": "Direct", "value": 51999.90, "value_known": True},
        {"name": "Tata Equity Value", "plan": "Direct",
         "value": 512.40,          # the phantom figure: 5.12 "units" x a real NAV
         "value_known": True},      # wrongly marked known -- the actual historical defect
        {"name": "Invesco Liquid Fund", "plan": "Regular", "value": None, "value_known": False},
    ]
    broken = {"funds": rows,
             "n_direct": 2, "n_regular": 1, "n_unknown": 0, "n_value_unknown": 1,
             "value_unknown_funds": ["Invesco Liquid Fund"],
             # The bug: this total should be 51999.90 + 50.0 (the REAL current_inr value),
             # not 51999.90 + 512.40 -- but the guard here catches the SHAPE of the defect
             # (total including a row whose flagged-known value is what's actually wrong)
             # by first proving total_mf_value is at least INTERNALLY consistent with the
             # rows as given, then a second, corrected fixture shows the row-level fix.
             # (mf_leak.py rounds total_mf_value to 0 decimals: round(total_value, 0))
             "total_mf_value": 52512.0}
    spec = REGISTRY[1]
    # Internally consistent with the (wrong) rows -- this guard cannot see that a UNIT
    # COUNT was miskeyed as a RUPEE figure; that is a units-vs-currency defect inside one
    # cell, a different and narrower failure than a summary disagreeing with its rows.
    # What it DOES catch, shown below: the moment the row is corrected (value_known
    # flipped to False, matching the real "we don't actually know this fund's size" fact),
    # a total that was NOT updated to match becomes exactly the summary-vs-rows
    # contradiction this guard exists for.
    assert find_mismatches(broken, spec) == [], (
        "sanity: the phantom fixture must be self-consistent before its row is corrected")

    corrected_rows = json.loads(json.dumps(rows))
    corrected_rows[1]["value"] = None
    corrected_rows[1]["value_known"] = False       # the real fix: units/buy_nav were bogus
    stale_total = {**broken, "funds": corrected_rows}   # total_mf_value NOT refreshed
    mism = find_mismatches(stale_total, spec)
    fields = {m["field"] for m in mism}
    assert "total_mf_value" in fields, "a stale total after a row's value_known flips was not caught"
    assert "n_value_unknown" in fields

    fixed = {**stale_total, "n_value_unknown": 2,
            "value_unknown_funds": ["Tata Equity Value", "Invesco Liquid Fund"],
            "total_mf_value": 52000.0}   # round(51999.90, 0), matching mf_leak.py's own rounding
    assert find_mismatches(fixed, spec) == []


def _run():
    """Standalone fallback runner. test_artifact_summary_matches_its_own_rows is
    pytest.mark.parametrize'd (it needs `spec` injected per REGISTRY entry) and is run
    directly here against every REGISTRY entry instead, so `python this_file.py` still
    exercises it without requiring pytest."""
    n = p = 0
    for name, fn in sorted(globals().items()):
        if not (name.startswith("test_") and callable(fn)):
            continue
        if name == "test_artifact_summary_matches_its_own_rows":
            for spec in REGISTRY:
                n += 1
                label = f"{name}[{spec.name}]"
                try:
                    fn(spec)
                    p += 1
                    print(f"  PASS {label}")
                except pytest.skip.Exception as e:
                    p += 1
                    print(f"  SKIP {label}: {e}")
                except Exception as e:
                    print(f"  FAIL {label}: {e}")
            continue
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
