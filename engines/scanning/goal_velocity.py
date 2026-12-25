"""
GOAL VELOCITY TRACKER — how fast the monthly dividend is actually rising, and the honest
years-to-₹25k at that pace.

WHY: /goal showed WHERE we are (monthly dividend and % of goal) but not HOW FAST it's moving or WHETHER
that pace reaches ₹25k in a lifetime. This reads the real dividend_roadmap_history snapshots
and computes the blended progress velocity + projection.

HONEST (Rule #65, critical): velocity = the BLENDED monthly-dividend progress rate — it mixes
(a) new capital deployed, (b) dividend reinvestment, and (c) organic dividend growth. It is NOT
purely organic and NOT a forecast; "years to goal at this pace" is a straight-line extrapolation
of PAST paper-tracked progress, shown so the user sees the gap honestly. Output artifact is
`dividend_goal_velocity.json` (NOT the deprecated goal_velocity.json, which held a non-canonical
hypothetical). Pure core unit-testable offline.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

TARGET_MONTHLY = 25000.0
# The ₹25k goal is in TODAY'S value (real terms). Over a long horizon the NOMINAL rupees needed
# inflate, so a fixed nominal target silently understates the goal. Default long-run CPI ~6.5%.
INFLATION_PCT = 6.5


def inflate(amount: float, years: float, infl_pct: float = INFLATION_PCT) -> float:
    """PURE: nominal value of `amount` (today's ₹) after `years` at `infl_pct` inflation."""
    return round(float(amount) * ((1 + infl_pct / 100.0) ** float(years)), 2)


def real_years_to_goal(current: float, velocity: float, target: float,
                       infl_pct: float = INFLATION_PCT, cap_years: int = 80):
    """PURE: months/years for a FIXED additive pace to reach an INFLATING target.
    Returns (years|None, status). A flat ₹/mo pace cannot catch an exponentially rising
    target — that honest result is 'target_outpaces_pace' (the real goal needs compounding
    growth + rising SIP/income, not a constant additive pace)."""
    if velocity is None or velocity <= 0:
        return None, "no_positive_velocity"
    r = 1 + infl_pct / 100.0
    for m in range(1, cap_years * 12 + 1):
        if (current + velocity * m) >= target * (r ** (m / 12.0)):
            return round(m / 12.0, 1), "reached"
    return None, "target_outpaces_pace"


def _days_between(d0: str, d1: str):
    try:
        return (datetime.strptime(d1[:10], "%Y-%m-%d") - datetime.strptime(d0[:10], "%Y-%m-%d")).days
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------- PURE math
def compute_velocity(snapshots: list, target: float = TARGET_MONTHLY,
                     infl_pct: float = INFLATION_PCT) -> dict:
    """PURE. snapshots = [{date 'YYYY-MM-DD', monthly_dividend}] -> velocity + projection.
    Honest about insufficient/stalled history (no fabricated months_to_goal). Adds an
    inflation-adjusted (real-terms) view: the ₹25k goal is in TODAY'S value, so the nominal
    target inflates over the horizon (correctness fix — a flat nominal target misleads)."""
    snaps = sorted([s for s in (snapshots or []) if s.get("date") and s.get("monthly_dividend") is not None],
                   key=lambda s: s["date"])
    if len(snaps) < 2:
        return {"status": "insufficient_history", "n": len(snaps),
                "velocity_per_month": None, "months_to_goal": None, "years_to_goal": None,
                "current_monthly": (snaps[-1]["monthly_dividend"] if snaps else None)}

    first, last = snaps[0], snaps[-1]
    span_days = _days_between(first["date"], last["date"])
    m0, m1 = float(first["monthly_dividend"]), float(last["monthly_dividend"])
    added = round(m1 - m0, 2)
    velocity = round(added / (span_days / 30.0), 2) if span_days and span_days > 0 else None

    # recent velocity = last two snapshots
    rs0, rs1 = snaps[-2], snaps[-1]
    rdays = _days_between(rs0["date"], rs1["date"])
    recent_velocity = (round((float(rs1["monthly_dividend"]) - float(rs0["monthly_dividend"]))
                             / (rdays / 30.0), 2) if rdays and rdays > 0 else None)

    gap = round(target - m1, 2)
    needed_15y = round(gap / (15 * 12), 2)
    needed_20y = round(gap / (20 * 12), 2)

    # Inflation-adjusted (real-terms) view: the ₹25k goal is in TODAY's value, so the NOMINAL
    # rupees needed in 15/20y are higher. The honest needed-pace targets the INFLATED figure.
    target_20y_nominal = inflate(target, 20, infl_pct)
    target_15y_nominal = inflate(target, 15, infl_pct)
    needed_20y_real = round((target_20y_nominal - m1) / (20 * 12), 2)
    needed_15y_real = round((target_15y_nominal - m1) / (15 * 12), 2)

    if velocity is None or velocity <= 0:
        return {"status": "stalled_or_negative", "n": len(snaps),
                "first": first, "last": last, "span_days": span_days, "added": added,
                "velocity_per_month": velocity, "recent_velocity_per_month": recent_velocity,
                "current_monthly": m1, "gap_to_goal": gap, "months_to_goal": None,
                "years_to_goal": None, "needed_velocity_15y": needed_15y,
                "needed_velocity_20y": needed_20y, "on_track_20y": False,
                "inflation_pct": infl_pct, "target_20y_nominal": target_20y_nominal,
                "needed_velocity_20y_real": needed_20y_real, "on_track_20y_real": False}

    months_to_goal = round(gap / velocity, 0)
    years_to_goal = round(months_to_goal / 12.0, 1)
    real_yrs, real_status = real_years_to_goal(m1, velocity, target, infl_pct)
    return {
        "status": "ok", "n": len(snaps),
        "first": first, "last": last, "span_days": span_days, "added": added,
        "velocity_per_month": velocity, "recent_velocity_per_month": recent_velocity,
        "current_monthly": m1, "gap_to_goal": gap,
        "months_to_goal": months_to_goal, "years_to_goal": years_to_goal,
        "needed_velocity_15y": needed_15y, "needed_velocity_20y": needed_20y,
        "on_track_20y": velocity >= needed_20y,
        # --- inflation-adjusted (real-terms) correctness view ---
        "inflation_pct": infl_pct,
        "target_15y_nominal": target_15y_nominal, "target_20y_nominal": target_20y_nominal,
        "needed_velocity_15y_real": needed_15y_real, "needed_velocity_20y_real": needed_20y_real,
        "on_track_20y_real": velocity >= needed_20y_real,
        "years_to_goal_nominal_ignores_inflation": years_to_goal,
        "real_years_to_goal": real_yrs, "real_status": real_status,
    }


# ----------------------------------------------------------------- gather + build
def gather() -> dict:
    snaps = []
    p = os.path.join(_ROOT, "outputs", "reports", "dividend_roadmap_history.json")
    if os.path.exists(p):
        try:
            snaps = (json.load(open(p, encoding="utf-8")) or {}).get("snapshots") or []
        except Exception:
            snaps = []
    return compute_velocity(snaps)


def build(write: bool = True) -> dict:
    v = gather()
    # reconcile the current figure with the canonical KPI (Rule #67) when available
    try:
        from shared.canonical import resolve_kpi
        cm, _ = resolve_kpi("current_monthly_dividend")
        if cm is not None:
            v["current_monthly_canonical"] = cm
    except Exception:
        pass
    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/scanning/goal_velocity.py",
                          canonical_source="dividend_roadmap_history.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/scanning/goal_velocity.py"}
    # Current purchasing power = current monthly dividend expressed against the REAL (today's-value)
    # ₹25k goal. Both are in today's rupees, so this is honest real-terms progress (not a forecast).
    _cm = v.get("current_monthly") or v.get("current_monthly_canonical")
    purchasing_power_pct = round(_cm / TARGET_MONTHLY * 100, 2) if _cm else None
    # The four required, clearly-labelled outputs (assumption: inflation_pct, configurable).
    goal_view = {
        "nominal_target_today": TARGET_MONTHLY,
        "real_target_20y_nominal": v.get("target_20y_nominal"),
        "current_purchasing_power_pct_of_real_goal": purchasing_power_pct,
        "years_to_goal_nominal": v.get("years_to_goal"),
        "years_to_goal_todays_money": v.get("real_years_to_goal"),
        "inflation_assumption_pct": INFLATION_PCT,
        "assumption_note": "inflation is a CONFIGURABLE ASSUMPTION (not predicted); default 6.5% long-run CPI",
    }

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "target_monthly": TARGET_MONTHLY,
        "target_monthly_basis": "today's value (real); nominal target inflates over the horizon",
        "inflation_pct": INFLATION_PCT,
        "current_purchasing_power_pct": purchasing_power_pct,
        # Rule #67: this file's years_to_goal is a BACKWARD-LOOKING straight-line pace metric, NOT
        # the canonical years-to-goal. The canonical (forward Monte-Carlo) lives in goal_timeline.json.
        "canonical_years_to_goal_source": "outputs/reports/goal_timeline.json (years_to_goal.p50)",
        "years_to_goal_basis": "straight-line extrapolation of PAST blended pace to Rs 25k (derived, not canonical)",
        "goal_view": goal_view,
        **v,
        "note": ("Velocity = BLENDED monthly-dividend progress rate (new capital + reinvest + organic "
                 "growth), from real paper-tracked history snapshots. 'Years to goal at this pace' is a "
                 "straight-line extrapolation, NOT a forecast (Rule #65). CORRECTNESS: ₹25k is in "
                 "TODAY'S value — the nominal target inflates (₹25k → ~₹"
                 + f"{int(inflate(TARGET_MONTHLY, 20))//1000}k in 20y @ {INFLATION_PCT}%); a flat "
                 "additive pace cannot catch an inflating target, so the real accelerant stays dividend "
                 "GROWTH + rising SIP/income, not a constant ₹/mo pace."),
    }
    if write:
        write_json(output_path("dividend_goal_velocity.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"GOAL VELOCITY ({out['generated']} IST) — status {out['status']}")
    print(f"  current Rs {out.get('current_monthly')}/mo · velocity Rs {out.get('velocity_per_month')}/mo per month "
          f"(recent {out.get('recent_velocity_per_month')})")
    print(f"  at this pace: {out.get('years_to_goal')} years to Rs 25k (NOMINAL, ignores inflation) · "
          f"needed for 20y: Rs {out.get('needed_velocity_20y')}/mo per month · on_track_20y={out.get('on_track_20y')}")
    print(f"  REAL (inflation {out.get('inflation_pct')}%): Rs 25k today = Rs {out.get('target_20y_nominal')} in 20y · "
          f"needed REAL pace 20y: Rs {out.get('needed_velocity_20y_real')}/mo per month · "
          f"real_years_to_goal={out.get('real_years_to_goal')} ({out.get('real_status')})")


if __name__ == "__main__":
    _print(build())
