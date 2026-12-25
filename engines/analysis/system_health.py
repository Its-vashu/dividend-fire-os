"""
SYSTEM HEALTH — "har cheez par nazar": one self-verification monitor over the WHOLE system.

WHY: a broken engine should never go unnoticed. This is the watchdog: every day it checks that every engine
is wired (not silently orphaned), every key artifact is FRESH (not silently rotting), the
validated edge + real-money gate are healthy, and notifications are on — and gives an
honest health score + a machine-counted capability ledger (deflating any "200+ tools" hype).

HONEST (Rule #65): pure inventory + freshness facts — no prediction. Complements
system_advisor (what to do) and a periodic manual review (big ideas). Together =
nothing escapes notice.
"""
from __future__ import annotations

import os
import sys
import glob
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

RUN_STATUS_FILE = os.environ.get("RUN_STATUS") or os.path.join(_ROOT, "outputs", "run_status.json")

# FALLBACK freshness list (relative path, max fresh days, label). The PRIMARY source is now
# shared/engine_registry.py; this inline list is used ONLY if that registry can't be imported,
# so health degrades safely (loud) instead of going dark. Kept for backward compatibility.
WATCHED_ARTIFACTS = [
    ("outputs/signals/deep_value_alert.json", 2, "deep-value scan"),
    ("outputs/signals/deep_verify_top.json", 2, "deep-verify (top picks)"),
    ("outputs/reports/dip_hold_oos.json", 16, "dip-hold OOS record (weekly)"),
    ("outputs/reports/holding_actions.json", 4, "portfolio actions"),  # 2->4: weekend-safe, match registry (27-Jul-2026)
    ("outputs/reports/system_advisor.json", 2, "advisor"),
    ("outputs/reports/forward_test_verdict.json", 3, "real-money gate"),
    ("outputs/reports/event_radar.json", 3, "event radar"),
    ("outputs/reports/dividend_roadmap.json", 4, "dividend goal"),
    ("outputs/reports/portfolio_risk.json", 4, "portfolio risk"),
    # 23-Jun batch — watch the new sleeve so a silent AMFI/networth stall trips WATCH
    # (else the mutual funds could freeze while the dashboard still says HEALTHY).
    ("outputs/reports/networth.json", 3, "consolidated net worth"),
    ("outputs/reports/mf_nav.json", 4, "MF NAV (AMFI)"),
    ("outputs/reports/mf_leak.json", 16, "MF Direct/Regular leak"),
    ("outputs/reports/drawdown_lens.json", 4, "dip vs value-trap lens"),
    ("outputs/reports/earnings_quality.json", 4, "earnings-quality rot detector"),
    ("nse_equity_master.json", 10, "NSE universe"),
]
_REF_FILES = (".github/workflows/autonomous_daily.yml", "app/routes.py",
              "app/engines.py", "app/scheduler.py", "scripts/autonomous_brief.py")

# Score bands + the CORE-down penalty (applied in build(); see the comment there).
# HEALTHY_FLOOR/WATCH_FLOOR mirror the verdict boundaries below — a score at or above
# HEALTHY_FLOOR reads as "healthy" to a human glancing at the dashboard, so a run with a
# dead CORE engine must be forced BELOW that floor. CORE_DOWN_PENALTY is the fixed block
# subtracted per FAILED/STALE core engine so 5 dead engines score worse than 1.
HEALTHY_FLOOR = 80
WATCH_FLOOR = 60
CORE_DOWN_PENALTY = 10


# ----------------------------------------------------------------- pure helpers
def classify_freshness(age_days, max_days) -> str:
    """PURE. FRESH / STALE / MISSING. (Legacy 3-state helper — kept for backward compatibility.)"""
    if age_days is None:
        return "MISSING"
    return "FRESH" if age_days <= max_days else "STALE"


# 5-state health (Backlog Item #1): adds WARNING (approaching staleness), FAILED (the engine
# crashed THIS run per the execution log, even if an older artifact is still fresh — the
# silent-staleness early warning) and UNKNOWN (no parseable date / no info) alongside FRESH/STALE.
def classify_status(age_days, fresh_days, warn_days, run_status=None, has_artifact=True) -> str:
    """PURE. FRESH / WARNING / STALE / FAILED / UNKNOWN. Precedence: FAILED > age-based."""
    if run_status == "failed":
        return "FAILED"
    if not has_artifact:
        return "FRESH" if run_status == "ok" else "UNKNOWN"
    if age_days is None:
        return "UNKNOWN"
    if age_days <= fresh_days:
        return "FRESH"
    if age_days <= warn_days:
        return "WARNING"
    return "STALE"


def _load_run_status() -> dict:
    """id -> latest execution-log record ({status, duration_s, exception, ...}) for THIS run.
    Absent (local/scheduler runs, or before any wrapped engine ran) -> {} (freshness-only)."""
    try:
        with open(RUN_STATUS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        latest = {}
        for rec in d.get("engines", []):
            if isinstance(rec, dict) and rec.get("id"):
                latest[rec["id"]] = rec  # last write wins (an engine may run twice/day)
        return latest
    except Exception:
        return {}


def _entries() -> list:
    """The artifacts to watch + their criticality/thresholds. PRIMARY = engine_registry;
    FALLBACK (fail-safe, loud) = the inline WATCHED_ARTIFACTS treated as core."""
    try:
        from shared import engine_registry as reg
        out = [{"id": e["id"], "artifact": e["artifact"], "label": e["label"],
                "criticality": e.get("criticality", "core"),
                "fresh_days": e.get("fresh_days", e.get("warn_days", 3)),
                "warn_days": e.get("warn_days", 3)} for e in reg.watched()]
        if out:
            return out
    except Exception:
        pass
    return [{"id": os.path.basename(rel).replace(".json", ""), "artifact": rel, "label": label,
             "criticality": "core", "fresh_days": maxd, "warn_days": maxd}
            for rel, maxd, label in WATCHED_ARTIFACTS]


def _load(rel):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


def _age(rel, today):
    """Age in days from a file's own date field, else file mtime.

    The field list must cover every date key a watched artifact actually uses, because the
    mtime fallback LIES for git-committed artifacts: a checkout/run bumps mtime, so an
    artifact whose data is weeks stale still reads FRESH. market_regime.json (which gates
    strategy multipliers + the brief) stamps `detected_at`; `updated_at` is the price-cache
    key -- both were missing here, so their staleness was invisible to the health monitor.
    """
    d = _load(rel)
    stamp = None
    if isinstance(d, dict):
        stamp = (d.get("generated") or d.get("date") or d.get("as_of")
                 or d.get("timestamp") or d.get("detected_at") or d.get("updated_at")
                 or (d.get("_meta") or {}).get("last_verified"))
    if stamp:
        try:
            return (datetime.strptime(today, "%Y-%m-%d")
                    - datetime.strptime(str(stamp)[:10], "%Y-%m-%d")).days
        except ValueError:
            pass
    p = os.path.join(_ROOT, rel)
    if os.path.exists(p):
        try:
            mt = datetime.fromtimestamp(os.path.getmtime(p))
            return (datetime.strptime(today, "%Y-%m-%d") - mt.replace(hour=0, minute=0, second=0, microsecond=0)).days
        except Exception:
            return None
    return None


# ----------------------------------------------------------------- scans
def scan_engines() -> dict:
    """Machine-counted capability ledger: which engines/*.py are WIRED (referenced in the
    cron / app / brief) vs ORPHANED (built but not used anywhere)."""
    base_refs = ""
    for rf in _REF_FILES:
        p = os.path.join(_ROOT, rf)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as _f:
                    base_refs += _f.read()
            except Exception:
                pass
    mods, file_text = [], {}
    for p in glob.glob(os.path.join(_ROOT, "engines", "**", "*.py"), recursive=True):
        rel = os.path.relpath(p, _ROOT).replace("\\", "/")
        base = os.path.basename(p)
        if base == "__init__.py" or "/testing/" in rel:
            continue
        mods.append((rel, base[:-3]))
        try:
            with open(p, encoding="utf-8") as _f:
                file_text[rel] = _f.read()
        except Exception:
            file_text[rel] = ""
    # WIRED = name referenced in cron/app/brief OR imported by ANOTHER engine
    # (exclude the module's own file so a self-mention doesn't count as wired).
    wired, orphaned = [], []
    for rel, name in mods:
        in_base = name in base_refs
        in_other = any(name in txt for r2, txt in file_text.items() if r2 != rel)
        (wired if (in_base or in_other) else orphaned).append(rel)
    return {"total": len(mods), "wired": len(wired), "orphaned": len(orphaned),
            "orphaned_list": sorted(orphaned)}


def _edge_statement(fv: dict) -> str:
    """PURE: the honest one-line edge claim, read from forward_test_verdict.json's OWN
    dip_hold verdict (`fv`) — never a hardcoded assertion. Three distinct states, never
    conflated: FALSIFIED (an artifact explicitly refuted the edge), validated (the real-
    money gate is actually met), or simply not-yet-met (an ordinary insufficient-sample
    state that is NEITHER of the other two claims)."""
    missing = fv.get("what_is_missing") or []
    falsified = any("FALSIFIED" in str(m).upper() for m in missing)
    gate_met = (fv.get("gate") or {}).get("gate_met")
    if falsified:
        return ("dip-hold FALSIFIED (a matched RANDOM entry beats it OOS) — "
                "paper-only, no validated edge (Rule #65).")
    if gate_met:
        return "The forward-test gate is met (dip-hold +3%). Paper-only (Rule #57)."
    return "No validated edge yet — real-money gate not met, paper-only (Rule #57)."


def build(write: bool = True) -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    run_map = _load_run_status()
    arts = []
    for e in _entries():
        rel = e["artifact"]
        age = _age(rel, today) if rel else None
        rec = run_map.get(e["id"])
        rstat = rec.get("status") if rec else None
        status = classify_status(age, e["fresh_days"], e["warn_days"], rstat, has_artifact=bool(rel))
        row = {"file": rel, "id": e["id"], "label": e["label"], "criticality": e["criticality"],
               "age_days": age, "max_days": e["warn_days"], "fresh_days": e["fresh_days"],
               "warn_days": e["warn_days"], "status": status}
        if rec:
            row["run"] = {"status": rec.get("status"), "duration_s": rec.get("duration_s"),
                          "exception": rec.get("exception")}
        arts.append(row)

    def _labels(st):
        return [a["label"] for a in arts if a["status"] == st]
    fresh = sum(1 for a in arts if a["status"] == "FRESH")
    warning = _labels("WARNING")
    stale = _labels("STALE")
    failed = _labels("FAILED")
    unknown = _labels("UNKNOWN")
    core_bad = [a for a in arts if a["criticality"] == "core" and a["status"] in ("FAILED", "STALE")]

    eng = scan_engines()

    oos = _load("outputs/reports/dip_hold_oos.json") or {}
    edge_age = _age("outputs/reports/dip_hold_oos.json", today)
    decisions_logged = (_load("outputs/reports/decision_journal.json") or {}).get("total_entries", 0)
    fv = (_load("outputs/reports/forward_test_verdict.json") or {}).get("strategies", {}).get("dip_hold", {})
    gate_def = (_load("outputs/reports/forward_test_verdict.json") or {}).get("gate_definition", {})

    try:
        from shared.notify_gate import notifications_enabled
        notify_on = notifications_enabled()
    except Exception:
        notify_on = None

    # health score: weighted freshness (70%, WARNING counts half) + engine-wired ratio (30%)
    fresh_pts = sum(1.0 if a["status"] == "FRESH" else (0.5 if a["status"] == "WARNING" else 0.0)
                    for a in arts)
    fresh_pct = fresh_pts / len(arts) * 100 if arts else 0
    wired_pct = eng["wired"] / eng["total"] * 100 if eng["total"] else 0
    score = round(0.7 * fresh_pct + 0.3 * wired_pct)
    # CORE-DOWN PENALTY (11-Sep-2026). The averages above could read 95/100 while a CORE
    # engine was FAILED/STALE, because one or two dead engines barely move a 67-artifact
    # mean and the wired-ratio term does not move at all. The verdict correctly said WATCH,
    # but the NUMBER printed beside it said healthy — so nobody heard it (the cron drifted
    # unattended 03->11 Sep 2026 while the dashboard showed a reassuring score). Score and
    # verdict must move in the SAME direction: a dead CORE engine caps the score below the
    # HEALTHY floor and costs a fixed block each. The verdict expression below is UNCHANGED
    # (it is already correct) — it simply now reads an honest number.
    if core_bad:
        score = max(0, min(score, HEALTHY_FLOOR - 1) - CORE_DOWN_PENALTY * len(core_bad))
    # HEALTHY needs a high score AND no CORE engine FAILED/STALE (the gate's own condition).
    verdict = "HEALTHY" if score >= 80 and not core_bad else ("WATCH" if score >= 60 else "DEGRADED")

    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "health_score": score, "verdict": verdict,
        "artifacts": {"fresh": fresh, "total": len(arts),
                      "warning": warning, "stale": stale, "failed": failed, "unknown": unknown,
                      "missing": unknown,  # 'missing' kept = UNKNOWN labels (backward compatibility)
                      "core_down": [a["label"] for a in core_bad], "detail": arts},
        "engines": eng,
        "edge": {"age_days": edge_age,
                 "win_rate_recent_pct": next((r.get("second_half", {}).get("win_rate_pct")
                                              for r in oos.get("results", [])
                                              if abs(float(r.get("target_pct", 0)) - 3.0) < 0.01), None)},
        "gate": {"resolved": fv.get("resolved"), "needed": gate_def.get("min_resolved", 30),
                 "win_wilson_lb": fv.get("win_rate_wilson_lb95_pct")},
        "notifications_enabled": notify_on,
        # Read from fv's OWN current verdict: a hardcoded "ONE validated edge (dip-hold +3%)"
        # goes stale once forward_test_verdict.json (loaded above as `fv`) says "FALSIFIED: a
        # matched RANDOM entry beats this edge". This artifact is what others quote from.
        # In honest_statement, FALSIFIED wins if that word is in what_is_missing. A gate_met=False for an ordinary
        # reason, e.g. too few resolved trades, is a DIFFERENT, lesser claim and must not be
        # inflated into either "validated" or "FALSIFIED".
        "validated_edges": (1 if fv.get("gate", {}).get("gate_met") else 0),
        "decisions_logged": decisions_logged,
        "honest_statement": (f"{eng['wired']} engines wired ({eng['orphaned']} orphaned), "
                             f"{fresh}/{len(arts)} artifacts fresh, {decisions_logged} decisions logged"
                             + (f", {len(core_bad)} CORE down" if core_bad else "")
                             + ". " + _edge_statement(fv)),
    }
    if write:
        write_json(output_path("system_health.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"SYSTEM HEALTH ({out['generated']}) — {out['verdict']} score {out['health_score']}/100")
    a = out["artifacts"]
    print(f"  artifacts: {a['fresh']}/{a['total']} fresh"
          + (f" | FAILED: {', '.join(a['failed'])}" if a.get("failed") else "")
          + (f" | STALE: {', '.join(a['stale'])}" if a["stale"] else "")
          + (f" | WARNING: {', '.join(a['warning'])}" if a.get("warning") else "")
          + (f" | UNKNOWN: {', '.join(a['missing'])}" if a["missing"] else ""))
    e = out["engines"]
    print(f"  engines: {e['wired']} wired / {e['orphaned']} orphaned / {e['total']} total")
    print(f"  edge: {out['edge']['age_days']}d old, {out['edge']['win_rate_recent_pct']}% recent | "
          f"gate {out['gate']['resolved']}/{out['gate']['needed']}")
    print(f"  notifications: {out['notifications_enabled']}")
    print(" ", out["honest_statement"])
    if e["orphaned_list"]:
        print("  ORPHANED:", ", ".join(os.path.basename(x) for x in e["orphaned_list"][:15]))


if __name__ == "__main__":
    _print(build())
