"""
CFO REPORT — the periodic (weekly + monthly) Chief Financial Officer report (V2.0 features #2, #3).

Consolidates WHAT CHANGED this period (dividend run-rate, years-to-goal, dividends received) plus
WHAT IS OUTSTANDING now (top CFO actions, risks, allocation drift, expected dividends) — entirely from
artifacts the daily cron already wrote (Rule #67 — read, never recompute). No prediction (Rule #65),
paper-only (Rule #57); every figure names its source artifact.

`period_delta(...)` and `build_report(...)` are PURE (take pre-loaded data) so they unit-test offline.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, read_json


def _date(s):
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _get(d, *keys):
    """Nested get: _get(rec, 'years_to_goal', 'p50')."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


# --------------------------------------------------------------- pure period math
def period_delta(snapshots: list, field_path, today: datetime, days: int):
    """PURE. Change in a numeric field over the last `days`, using date-stamped snapshots.
    field_path is a str (top-level) or a tuple (nested). Returns {latest, prior, delta} or None."""
    if not isinstance(snapshots, list) or not snapshots:
        return None
    fp = field_path if isinstance(field_path, tuple) else (field_path,)
    dated = []
    for s in snapshots:
        dt = _date(s.get("date") or s.get("generated") or s.get("as_of"))
        val = _get(s, *fp)
        if dt is not None and isinstance(val, (int, float)):
            dated.append((dt, val))
    if not dated:
        return None
    dated.sort()
    latest_dt, latest = dated[-1]
    cutoff = today - timedelta(days=days)
    prior_candidates = [(dt, v) for dt, v in dated if dt <= cutoff]
    prior = prior_candidates[-1][1] if prior_candidates else dated[0][1]
    return {"latest": round(latest, 2), "prior": round(prior, 2), "delta": round(latest - prior, 2)}


def received_in_window(entries: list, today: datetime, days: int) -> float:
    """PURE. Sum of dividend rs_received in the trailing `days`."""
    if not isinstance(entries, list):
        return 0.0
    cut = today - timedelta(days=days)
    tot = 0.0
    for e in entries:
        dt = _date((e or {}).get("pay_date") or (e or {}).get("date"))
        rs = (e or {}).get("rs_received") or (e or {}).get("amount")
        if dt is not None and dt >= cut and isinstance(rs, (int, float)):
            tot += rs
    return round(tot, 2)


def build_report(roadmap_hist, timeline_hist, ledger_entries, cfo, income_risk, drift, today: datetime) -> dict:
    """PURE. Assemble the weekly + monthly rollups from pre-loaded data."""
    rm_snaps = (roadmap_hist or {}).get("snapshots") or []
    tl_snaps = (timeline_hist or {}).get("recalcs") or (timeline_hist or {}).get("snapshots") or []

    def window(days):
        return {
            "dividend_received_rs": received_in_window(ledger_entries, today, days),
            "monthly_dividend_change": period_delta(rm_snaps, "monthly_dividend", today, days),
            "years_to_goal_change": period_delta(tl_snaps, ("years_to_goal", "p50"), today, days),
            "source": "dividend_ledger.json + dividend_roadmap_history.json + goal_timeline_history.json",
        }

    # OUTSTANDING now (same for both periods) — pulled from the current CFO sheet + risk engines
    questions = (cfo or {}).get("questions") or []
    top_actions = [q["answer"] for q in questions if q["id"] in ("today", "highest_improvement")]
    risks_ans = next((q["answer"] for q in questions if q["id"] == "risks"), None)
    drift_ans = next((q["answer"] for q in questions if q["id"] == "allocation_drift"), None)
    dividends_ans = next((q["answer"] for q in questions if q["id"] == "dividends_expected"), None)
    outstanding = {
        "top_actions": top_actions,
        "risks": risks_ans,
        "allocation_drift": drift_ans,
        "dividends_expected": dividends_ans,
        "income_at_risk_pct": _get(income_risk or {}, "income_at_risk", "pct"),
        "needs_rebalance": (drift or {}).get("needs_rebalance"),
        "source": "cfo_advice.json + income_risk.json + allocation_drift.json",
    }
    return {
        "weekly": {"window_days": 7, **window(7)},
        "monthly": {"window_days": 30, **window(30)},
        "outstanding": outstanding,
    }


# --------------------------------------------------------------- build + IO
def build(write: bool = True, today: datetime | None = None) -> dict:
    today = today or datetime.now()
    roadmap_hist = read_json(output_path("dividend_roadmap_history.json", "reports")) or {}
    timeline_hist = read_json(output_path("goal_timeline_history.json", "reports")) or {}
    ledger = read_json(os.path.join(_ROOT, "dividend_ledger.json")) or {}
    cfo = read_json(output_path("cfo_advice.json", "reports")) or {}
    income_risk = read_json(output_path("income_risk.json", "reports")) or {}
    drift = read_json(output_path("allocation_drift.json", "reports")) or {}

    rep = build_report(roadmap_hist, timeline_hist, ledger.get("entries") or [],
                       cfo, income_risk, drift, today)
    try:
        from shared.canonical import meta_block
        meta = meta_block("canonical-adjacent", "engines/advisor/cfo_report.py",
                          canonical_source="outputs/reports/cfo_advice.json")
    except Exception:
        meta = {"artifact_type": "canonical-adjacent", "generated_by": "engines/advisor/cfo_report.py"}
    out = {
        "_meta": meta,
        "generated": today.strftime("%Y-%m-%d %H:%M"),
        **rep,
        "note": ("Weekly + monthly CFO report — what CHANGED + what's OUTSTANDING, from committed "
                 "artifacts only (Rule #67). No prediction (Rule #65); paper-only (Rule #57)."),
    }
    if write:
        from shared.paths import write_json
        write_json(output_path("cfo_report.json", "reports"), out)
    return out


def _print(o: dict) -> None:
    print(f"CFO REPORT ({o['generated']})")
    for per in ("weekly", "monthly"):
        w = o[per]
        print(f"  {per}: received Rs {w['dividend_received_rs']} | "
              f"monthly-div Δ {(w['monthly_dividend_change'] or {}).get('delta')} | "
              f"years-to-goal Δ {(w['years_to_goal_change'] or {}).get('delta')}")
    print("  outstanding:", o["outstanding"]["risks"])


if __name__ == "__main__":
    _print(build())
