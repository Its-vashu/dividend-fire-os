"""
CANONICAL KPI REGISTRY — single source of truth for "which file holds which number".
Built: 23 Jun 2026 (ABSOLUTE RULE #67).

WHY THIS EXISTS:
  On 12-23 Jun 2026 the same KPI ("current monthly dividend") existed in TWO files
  with DIFFERENT values — dividend_roadmap.json (the real value) and goal_progress.json
  (a corpus x 6% hypothetical mislabelled as current). Anyone reading
  the wrong file was misled. This registry makes the canonical source for every
  headline KPI explicit and machine-readable, so nobody ever reads the
  wrong file again.

CONTRACT (Rule #67):
  - Every KPI has EXACTLY ONE canonical (file, field_path, writer).
  - Any other artifact exposing the value is a derived/projection/historical copy and
    MUST declare artifact_type in its own `_meta` block, and MUST NOT expose a
    projected/hypothetical value under the same field name as the real one.
  - Code that needs a current KPI should call resolve_kpi(name) (or read
    outputs/reports/canonical_registry.json) rather than hard-coding a filename.
  - Every published entry carries its SOURCE's age (see "source freshness" below), because
    naming the right file is only half of Rule #67 — the other half is knowing whether the
    number in it is still current.

artifact_type vocabulary: "canonical" | "projection" | "historical" | "deprecated".
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime, timezone
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:            # allow `python shared/canonical.py` (cron invokes it that way)
    sys.path.insert(0, _ROOT)

from shared.paths import write_json

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REGISTRY_FILE = os.path.join(_ROOT, "outputs", "reports", "canonical_registry.json")
SCHEMA_VERSION = "1.0"

# kpi_name -> where the ONE true value lives.
#   file       : repo-relative path
#   field_path : dotted path inside the JSON (e.g. "current_state.monthly_dividend")
#   writer     : the single canonical writer module
#   unit       : human unit, for display/audit
KPI_REGISTRY = {
    "current_monthly_dividend": {
        "file": "outputs/reports/dividend_roadmap.json",
        "field_path": "current_state.monthly_dividend",
        "writer": "engines/scanning/dividend_roadmap_tracker.py",
        "unit": "INR/month",
    },
    "current_annual_dividend": {
        "file": "outputs/reports/dividend_roadmap.json",
        "field_path": "current_state.annual_dividend",
        "writer": "engines/scanning/dividend_roadmap_tracker.py",
        "unit": "INR/year",
    },
    "dividend_goal_progress_pct": {
        "file": "outputs/reports/dividend_roadmap.json",
        "field_path": "progress_pct",
        "writer": "engines/scanning/dividend_roadmap_tracker.py",
        "unit": "percent (income vs Rs 25k/mo goal)",
    },
    "target_monthly_dividend": {
        "file": "outputs/reports/dividend_roadmap.json",
        "field_path": "target_monthly",
        "writer": "engines/scanning/dividend_roadmap_tracker.py",
        "unit": "INR/month (goal)",
    },
    "net_worth_total": {
        "file": "outputs/reports/networth.json",
        "field_path": "total",
        "writer": "shared/networth.py",
        "unit": "INR",
    },
    # The breakdown is registered SEPARATELY (27-Aug-2026) because leaving it unregistered is
    # what made money_cockpit.py hard-code `outputs/reports/networth.json` to fetch it — a
    # second read of a moving file, right next to a resolve_kpi() read of the same file. Two
    # reads = two chances to publish a total and a breakdown that describe different moments.
    "net_worth_breakdown": {
        "file": "outputs/reports/networth.json",
        "field_path": "breakdown",
        "writer": "shared/networth.py",
        "unit": "dict: per-sleeve {value, pct} for equity / mutual_funds / us_stocks "
                "(equity also carries `holdings` = the unique-symbol count it was computed from)",
    },
    # --- Capital buckets (Money Cockpit / Opportunity Fund, 24-Jun-2026) ---
    "emergency_fund_current": {
        "file": "capital_store.json",
        "field_path": "emergency.current",
        "writer": "shared/capital_store.py",
        "unit": "INR (self-funded emergency cash)",
    },
    "emergency_fund_floor": {
        "file": "capital_store.json",
        "field_path": "emergency.floor",
        "writer": "shared/capital_store.py",
        "unit": "INR (untouchable floor target)",
    },
    "opportunity_fund_balance": {
        "file": "capital_store.json",
        "field_path": "opportunity.balance",
        "writer": "shared/capital_store.py",
        "unit": "INR (cash set aside in the opportunity bucket)",
    },
    "monthly_sip": {
        "file": "income.json",
        "field_path": "sip.amount",
        "writer": "shared/income_store.py",
        "unit": "INR/month (the discipline lever)",
    },
    # --- Goal Timeline Engine (P0.1, 02-Jul-2026): THE years-to-goal source of truth ---
    "years_to_goal_p50": {
        "file": "outputs/reports/goal_timeline.json",
        "field_path": "years_to_goal.p50",
        "writer": "engines/analysis/goal_timeline.py",
        "unit": "years (Monte-Carlo P50 to Rs 50k/mo REAL; mid 6% real return + 4% yield band)",
    },
    # --- The Rs 25,000/mo "years ledger" (phone + Telegram, 27-Aug-2026). SAME writer as the
    # Rs 50,000 block above, DIFFERENT target -> two distinctly-named KPIs, never one name for
    # two targets (that renaming collision is the Rule #67 incident this registry exists for). ---
    "years_to_goal_25k_det": {
        "file": "outputs/reports/goal_timeline.json",
        "field_path": "years_ledger.baseline.years_det",
        "writer": "engines/analysis/goal_timeline.py",
        "unit": ("years, DETERMINISTIC (Rs 25k/mo REAL at a 3.5% SWR, flat real SIP, 6% real "
                 "return). MC band lives beside it at years_ledger.baseline.years_mc"),
    },
    "goal_needed_corpus_25k": {
        "file": "outputs/reports/goal_timeline.json",
        "field_path": "years_ledger.needed_corpus",
        "writer": "engines/analysis/goal_timeline.py",
        "unit": "INR (corpus for Rs 25k/mo at a 3.5% withdrawal rate, today's value)",
    },
    "goal_needed_corpus_real_mid": {
        "file": "outputs/reports/goal_timeline.json",
        "field_path": "inputs.needed_corpus_mid",
        "writer": "engines/analysis/goal_timeline.py",
        "unit": "INR (corpus for Rs 50k/mo at 4% yield, today's value ~Rs 1.5Cr; H13 floor 1.45-1.6Cr)",
    },
}

# Non-canonical artifacts that ALSO touch these KPIs — declared so nobody mistakes
# them for the source of truth. (Awareness list; not exhaustive.)
DERIVED_ARTIFACTS = {
    "outputs/reports/goal_progress.json": {
        "artifact_type": "retired",
        "retired_on": "2026-07-15",
        "note": "RETIRED (Phase A / A3). This artifact was the original Rule #67 offender: it "
                "published a SECOND monthly-dividend number (corpus x 6% "
                "hypothetical) under the same shape as the real one. The value was later repaired "
                "to read from dividend_roadmap.json, but the artifact was a ZOMBIE: its only "
                "writer (archive/goal_progress_tracker.py) is archived and never runs, so the "
                "file froze while the canonical KPI moved on -- by 15-Jul-2026 it still advertised "
                "current.monthly_dividend = 260.25 against a canonical 255.75. A frozen 'current' "
                "figure with no producer is a correctness hazard, so the file was deleted and "
                "dropped from the cron commit list. Canonical current income: "
                "dividend_roadmap.json -> current_state.monthly_dividend (see KPI_REGISTRY). "
                "Canonical years-to-goal: goal_timeline.json -> years_to_goal.p50.",
        "writer": None,
    },
    "outputs/reports/profit_to_dividend_status.json": {
        "artifact_type": "canonical-adjacent",
        "note": "Paper profit-recycling KPIs + its own holdings-based dividend "
                "reconciliation. For headline current dividend use the registry.",
        "writer": "engines/execution/profit_to_dividend_pipeline.py",
    },
    "outputs/reports/money_cockpit.json": {
        "artifact_type": "derived",
        "note": "Republishes the canonical net worth as `net_worth` (+ `networth_breakdown`) "
                "for the /cockpit page and the daily phone brief. NOT a source: on 27-Aug-2026 "
                "this copy read 512,345.50 against a canonical 518,765.25 -- it had frozen on "
                "14-Aug while networth.json moved daily, and nothing could tell. It now carries "
                "`net_worth_source` (file/field/writer + canonical build time + the holdings "
                "count canonical was computed from) and publishes UNKNOWN rather than a value "
                "whose holdings basis no longer matches the store. Guard: "
                "engines/testing/test_networth_single_source.py.",
        "writer": "engines/cockpit/money_cockpit.py",
    },
    "outputs/reports/dividend_goal_velocity.json": {
        "artifact_type": "derived",
        "note": "Its `years_to_goal` is a STRAIGHT-LINE extrapolation of PAST blended monthly-"
                "dividend pace to the Rs 25k goal — a DIFFERENT, backward-looking metric. It is "
                "NOT the canonical years-to-goal. The canonical years-to-goal (forward Monte-Carlo "
                "to the Rs 50k/mo needed corpus) is goal_timeline.json -> years_to_goal.p50.",
        "writer": "engines/scanning/goal_velocity.py",
    },
}


# --------------------------------------------------------------- net-worth field ownership
# Rule #67's failure mode is NOT usually a rival calculation — it is a derived artifact that
# COPIES the canonical value under its OWN field name and then freezes, so the copy and the
# source drift apart with nothing able to notice. That is exactly what happened on 27-Aug-2026:
# money_cockpit.json published `net_worth` Rs 512,345.50 (frozen since 14-Aug) against the
# canonical networth.json `total` Rs 518,765.25. Different field name, same quantity, no alarm.
#
# These aliases are the machine-readable answer to "which field names carry THE net-worth
# rupee total?", so engines/testing/test_networth_single_source.py can sweep every artifact on
# disk and fail the moment a second one appears.
NET_WORTH_FIELD_ALIASES = (
    "net_worth", "net_worth_total", "networth", "networth_total",
    "total_net_worth", "consolidated_networth", "corpus_total",
)

# A field whose name is in NET_WORTH_FIELD_ALIASES but which is DELIBERATELY a different
# quantity must be declared here with the formula that relates it to canonical, so the guard
# can verify the relationship instead of just trusting it. `expected` is evaluated by
# evaluate_alias_exception() against the artifact itself + the canonical total.
NET_WORTH_ALIAS_EXCEPTIONS = {
    ("outputs/reports/allocation_drift.json", "total_net_worth"): {
        "quantity": "net worth PLUS the cash buckets (emergency + opportunity)",
        "formula": "net_worth_total + cash_included",
        "owner": "engines/allocation/allocation_drift.py",
        "expected": lambda doc, canon: (canon + float(doc["cash_included"]))
                    if isinstance(doc.get("cash_included"), (int, float)) else None,
        "note": "Allocation drift measures the whole allocatable balance sheet, so cash belongs "
                "in its denominator. It is genuinely NOT the net-worth KPI. The field name is "
                "unfortunately net-worth-shaped (`total_including_cash` would be honest); "
                "renaming it belongs to whoever owns allocation_drift.py. Declared + "
                "formula-checked here so it can never silently drift from canonical meanwhile.",
    },
}


def evaluate_alias_exception(exc: dict, doc: dict, canonical_total: float):
    """Value a declared alias exception SHOULD hold, or None if its formula cannot evaluate."""
    try:
        return exc["expected"](doc, canonical_total)
    except Exception:
        return None


def canonical_document(name: str):
    """Return (document, spec) for a registered KPI — the WHOLE parsed canonical artifact plus
    its registry spec, from ONE read.

    Why this exists: a consumer that needs a value AND a sibling field (net worth + its
    breakdown) used to do resolve_kpi() for one and a hard-coded open() for the other. Two
    reads of a file that a cron rewrites daily can return two different moments, and the
    hard-coded path is precisely what this registry exists to abolish. One read, one moment.

    Returns (None, reason) on any failure — never fabricates.
    """
    spec = KPI_REGISTRY.get(name)
    if spec is None:
        return None, f"unknown KPI '{name}' (not in registry)"
    path = os.path.join(_ROOT, spec["file"])
    try:
        with open(path, encoding="utf-8") as _f:
            return json.load(_f), spec
    except Exception as e:
        return None, f"{spec['file']} unreadable ({type(e).__name__})"


def field_of(doc: dict, name: str):
    """Pull a registered KPI's field out of an ALREADY-LOADED canonical document.

    Lets a consumer take several KPIs that share one file out of a single read (see
    canonical_document), without hard-coding either the path or the field path.
    """
    spec = KPI_REGISTRY.get(name)
    if spec is None or not isinstance(doc, dict):
        return None
    return _dig(doc, spec["field_path"])


# --------------------------------------------------------------- source freshness
# Rule #67 tells every consumer to read canonical_registry.json FIRST. Until
# 11-Sep-2026 that artifact published each KPI's VALUE under the registry's own
# `_meta.last_verified` — the moment the REGISTRY was written — with nothing to say how old
# the underlying number was. On 11-Sep-2026 it advertised
#     current_monthly_dividend = Rs 405.80   _meta.last_verified = 2026-09-11
# while its source, dividend_roadmap.json, had not been rewritten since 2026-09-03. An 8-day-old
# number wearing a fresh timestamp, in the one file we instruct everyone to trust first.
#
# That is this repo's signature failure mode, not a one-off: the 17-Aug cron that ran 26 times
# off uncommitted state, the AMFI layout change that froze MF NAVs for 8 days while still
# reporting them live. In every case the number was not wrong — its AGE was invisible.
#
# So each registry entry now carries the SOURCE's own stamp plus a computed age_days, and
# validate_registry() flags a KPI whose source has aged past its registered warn threshold —
# not only one whose value fails to resolve.

# Date keys a canonical artifact may stamp itself with, in priority order. Deliberately the
# same list as engines/analysis/system_health.py::_age, so one artifact cannot read FRESH to
# the health monitor and UNKNOWN here. (dividend_roadmap.json stamps `timestamp`, not
# `generated` — reading only `generated`, as this module did until 11-Sep-2026, returned None
# for the single most-read KPI in the system.)
_STAMP_FIELDS = ("generated", "date", "as_of", "timestamp", "detected_at", "updated_at")

# DELIBERATELY NO mtime FALLBACK. system_health's own docstring records why: mtime LIES for
# git-committed artifacts — a checkout or a cron run bumps it, so a frozen number reads 0 days
# old. That is precisely the lie this code exists to kill. No parseable stamp => UNKNOWN age
# (Rule #30: an unknown is reported as UNKNOWN, never as 0).

# Sources no engine writes: the owner edits these by hand, so there is no cadence for them to
# be late against and "old" is not a fault. Declared, not inferred from a missing entry.
_MANUAL_POLICY = {
    "cadence": "manual",
    "fresh_days": None,
    "warn_days": None,
    "threshold_source": "manual store (owner-edited; no cron cadence to be late against)",
}


def _stamp_of(doc) -> tuple:
    """(stamp, field_name) — the artifact's OWN account of when it was produced.

    Returns (None, None) when it makes no such claim; the caller must then report UNKNOWN.
    """
    if not isinstance(doc, dict):
        return None, None
    for f in _STAMP_FIELDS:
        v = doc.get(f)
        if v:
            return v, f
    lv = (doc.get("_meta") or {}).get("last_verified")
    if lv:
        return lv, "_meta.last_verified"
    return None, None


def _age_days(stamp, today: str | None = None):
    """Whole days between a stamp's date and today. None when absent/unparseable — never 0.

    Local calendar date, matching system_health, so the two monitors agree on the boundary.
    """
    if not stamp:
        return None
    today = today or datetime.now().strftime("%Y-%m-%d")
    try:
        return (datetime.strptime(today, "%Y-%m-%d")
                - datetime.strptime(str(stamp)[:10], "%Y-%m-%d")).days
    except ValueError:
        return None


def freshness_policy(name: str) -> dict:
    """How old a KPI's SOURCE is allowed to get, and who says so.

    Thresholds are NOT copied into this module. They are DERIVED from shared/engine_registry.py
    — the registry that already owns cadence/fresh_days/warn_days per artifact — matched on the
    canonical file path. Copying them here would recreate the very bug this module exists to
    prevent: one fact, two numbers, free to drift. A KPI spec may still declare its own
    warn_days (wins), and a file no engine writes gets no threshold at all.
    """
    spec = KPI_REGISTRY.get(name) or {}
    if spec.get("warn_days") is not None:
        return {"cadence": spec.get("cadence", "declared"),
                "fresh_days": spec.get("fresh_days", spec["warn_days"]),
                "warn_days": spec["warn_days"],
                "threshold_source": "kpi spec (explicit)"}
    try:
        from shared import engine_registry as reg
        for e in reg.all_engines():
            if e.get("artifact") == spec.get("file"):
                return {"cadence": e.get("cadence"),
                        "fresh_days": e.get("fresh_days", e.get("warn_days")),
                        "warn_days": e.get("warn_days"),
                        "threshold_source": f"engine_registry:{e['id']}"}
    except Exception:
        # Registry unimportable (e.g. a trimmed export): say the bound is unknown rather than
        # inventing one. A fabricated threshold would silently bless a stale number.
        return {"cadence": None, "fresh_days": None, "warn_days": None,
                "threshold_source": "UNKNOWN (shared/engine_registry.py unimportable)"}
    return dict(_MANUAL_POLICY)


def classify_source_freshness(age_days, fresh_days, warn_days) -> str:
    """PURE. FRESH / WARNING / STALE / UNKNOWN / NO_POLICY.

    Same labels and boundaries as system_health.classify_status, reimplemented (not imported)
    because `shared/` must not depend on `engines/` — that import direction would make the
    KPI registry unusable anywhere the engines package is absent.

      NO_POLICY : no cadence to be late against (a manual store) — age still reported.
      UNKNOWN   : no parseable stamp, so freshness is unverifiable. NOT the same as fresh.
    """
    if warn_days is None:
        return "UNKNOWN" if age_days is None else "NO_POLICY"
    if age_days is None:
        return "UNKNOWN"
    if fresh_days is not None and age_days <= fresh_days:
        return "FRESH"
    if age_days <= warn_days:
        return "WARNING"
    return "STALE"


def source_age(name: str, doc: dict | None = None) -> dict:
    """Age + freshness verdict for a registered KPI's canonical source.

    Pass `doc` when already loaded (canonical_document) so this does not re-read the file —
    two reads of a cron-rewritten file can describe two different moments.
    """
    if doc is None:
        doc, _spec = canonical_document(name)
        if not isinstance(doc, dict):
            doc = {}
    stamp, field = _stamp_of(doc)
    pol = freshness_policy(name)
    age = _age_days(stamp)
    return {
        "source_generated": stamp,
        "source_stamp_field": field,
        "age_days": age,
        "staleness": classify_source_freshness(age, pol["fresh_days"], pol["warn_days"]),
        "fresh_days": pol["fresh_days"],
        "warn_days": pol["warn_days"],
        "cadence": pol["cadence"],
        "threshold_source": pol["threshold_source"],
    }


def provenance(name: str, doc: dict | None = None) -> dict:
    """Where a KPI's value came from AND how old it is, for a derived artifact to STAMP
    next to its copy.

    A copy without provenance is unfalsifiable: nobody can tell whether it still agrees with
    the source. A copy whose provenance omits AGE is only half-falsifiable: it proves where
    the number came from but not whether that number is still current. Pass `doc` when you
    already loaded it via canonical_document() so this does not re-read the file.
    """
    spec = KPI_REGISTRY.get(name) or {}
    if doc is None:
        doc, _spec = canonical_document(name)
        if not isinstance(doc, dict):
            doc = {}
    meta = (doc or {}).get("_meta") or {}
    out = {
        "file": spec.get("file"),
        "field_path": spec.get("field_path"),
        "writer": spec.get("writer"),
        "canonical_generated": (doc or {}).get("generated"),
        "canonical_last_verified": meta.get("last_verified"),
    }
    # `canonical_generated` above reads ONLY the `generated` key and is kept verbatim for
    # existing consumers (engines/cockpit/money_cockpit.py). The keys below are the honest
    # general answer: they find whichever stamp the artifact actually uses, and date it.
    out.update(source_age(name, doc))
    return out


def meta_block(artifact_type: str, generated_by: str, canonical_source: str | None = None) -> dict:
    """Standard `_meta` stamp for any report/JSON (Rule #67).

    artifact_type: canonical | projection | historical | deprecated | canonical-adjacent
    generated_by : the writer module (repo-relative)
    canonical_source: for derived artifacts, which file IS canonical for the value.
    """
    m = {
        "artifact_type": artifact_type,
        "generated_by": generated_by,
        "schema_version": SCHEMA_VERSION,
        "last_verified": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if canonical_source:
        m["canonical_source"] = canonical_source
    return m


def _dig(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def resolve_kpi(name: str):
    """Return (value, source_dict) for a registered KPI by reading its canonical file.
    Returns (None, reason) on any failure — never fabricates."""
    spec = KPI_REGISTRY.get(name)
    if spec is None:
        return None, f"unknown KPI '{name}' (not in registry)"
    path = os.path.join(_ROOT, spec["file"])
    try:
        with open(path, encoding="utf-8") as _f:
            data = json.load(_f)
    except Exception as e:
        return None, f"{spec['file']} unreadable ({type(e).__name__})"
    val = _dig(data, spec["field_path"])
    if val is None:
        return None, f"{spec['file']} has no field {spec['field_path']}"
    return val, {"file": spec["file"], "field_path": spec["field_path"], "writer": spec["writer"]}


def validate_registry(check_staleness: bool = True) -> list:
    """Return a list of problems (empty = healthy).

    Two distinct failures, both of which make a KPI unsafe to read:
      1. RESOLUTION — the canonical file/field does not exist, so there is no value.
      2. STALENESS  — the value resolves, but its source has aged past the warn threshold
         registered for it, so the number is no longer current. A resolving-but-frozen KPI
         is the more dangerous of the two: it looks healthy. Pass check_staleness=False to
         ask the narrower question (does every KPI resolve?) on its own.
    """
    problems = []
    for name in KPI_REGISTRY:
        doc, spec = canonical_document(name)
        if not isinstance(doc, dict):
            problems.append(f"{name}: {spec}")
            continue
        if field_of(doc, name) is None:
            problems.append(f"{name}: {KPI_REGISTRY[name]['file']} has no field "
                            f"{KPI_REGISTRY[name]['field_path']}")
            continue
        if not check_staleness:
            continue
        age = source_age(name, doc)
        if age["staleness"] == "STALE":
            problems.append(
                f"{name}: STALE — source {KPI_REGISTRY[name]['file']} is {age['age_days']}d old "
                f"(warn threshold {age['warn_days']}d, per {age['threshold_source']}); "
                f"{age['source_stamp_field']}={age['source_generated']}. "
                f"The value still resolves but is NOT current — re-run "
                f"{KPI_REGISTRY[name]['writer']}.")
        elif age["staleness"] == "UNKNOWN" and age["warn_days"] is not None:
            problems.append(
                f"{name}: UNKNOWN age — source {KPI_REGISTRY[name]['file']} carries no "
                f"parseable date stamp, so freshness cannot be verified (not the same as fresh).")
    return problems


def write_registry() -> str:
    """Write outputs/reports/canonical_registry.json from KPI_REGISTRY (+ live values + ages)."""
    entries, stale = {}, []
    for name, spec in KPI_REGISTRY.items():
        doc, reason = canonical_document(name)
        if isinstance(doc, dict):
            # ONE read per KPI file: value and age must describe the SAME moment.
            entries[name] = {**spec, "current_value": field_of(doc, name), **source_age(name, doc)}
        else:
            entries[name] = {**spec, "current_value": None, "source_generated": None,
                             "source_stamp_field": None, "age_days": None,
                             "staleness": "UNKNOWN", "unreadable": str(reason)}
        if entries[name]["staleness"] in ("STALE", "UNKNOWN"):
            stale.append(name)
    payload = {
        "_meta": meta_block("canonical", "shared/canonical.py"),
        "purpose": "Single source of truth: which file/field holds each headline KPI. "
                   "Read this FIRST before reading any KPI from a report file.",
        "rule": "ABSOLUTE RULE #67 — one canonical writer per KPI; derived artifacts "
                "must declare artifact_type and never reuse a real field name for a "
                "projected value.",
        "last_verified_means": "_meta.last_verified is when THIS REGISTRY was written — it is "
                               "NOT how old any KPI is. Each value's real age is its own "
                               "kpis.<name>.age_days / .staleness, measured from the source "
                               "artifact's own stamp. (Before 11-Sep-2026 only the registry "
                               "stamp existed, and an 8-day-old dividend figure read as today's.)",
        "kpis": entries,
        "source_freshness": {
            "as_of_date": datetime.now().strftime("%Y-%m-%d"),
            "not_current": stale,
            "problems": validate_registry(),
        },
        "derived_artifacts": DERIVED_ARTIFACTS,
    }
    os.makedirs(os.path.dirname(REGISTRY_FILE), exist_ok=True)
    write_json(REGISTRY_FILE, payload)
    return REGISTRY_FILE


def main():
    problems = validate_registry()
    print("=" * 78)
    print("CANONICAL KPI REGISTRY")
    print("=" * 78)
    for name in KPI_REGISTRY:
        doc, _ = canonical_document(name)
        doc = doc if isinstance(doc, dict) else {}
        val = field_of(doc, name)
        age = source_age(name, doc)
        days = "  ?d" if age["age_days"] is None else f"{age['age_days']:3d}d"
        print(f"  {name:32s} = {val!s:>12}  {days} {age['staleness']:<9s} "
              f"<- {KPI_REGISTRY[name]['file']}")
    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print("  !", p)
    path = write_registry()
    print(f"\nWrote {path}")
    print("Health:", "OK" if not problems else f"{len(problems)} problem(s)")


if __name__ == "__main__":
    main()
