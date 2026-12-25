"""
EDGE HEALTH MONITOR — weekly watchdog for the dip-hold +3% measured base rate.

~~the ONLY validated edge~~ dip-hold was FALSIFIED as a timing edge 26-Jun-2026 — a matched
random entry beats it (dip_steelman.json n=1382 p=0.0; dip_clusterrobust.json 45/47 stocks
p=0.0). This monitor's THRESHOLDS and MECHANISM are unaffected by that: the strategy remains
net-positive (drift + survivorship, per docs/DIP_HOLD_GENERALIZATION.md's own honest caveats),
and watching whether even that measured number keeps holding up over time is still real,
useful monitoring — only the module's OLD, no-longer-accurate "validated edge" framing of
WHAT is being watched needed correcting.

WHY THIS EXISTS (12 Jun 2026): the dip-hold edge is DECAYING across the OOS split
(win 97.6% first half -> 89.4% recent half; net +2.10% -> +0.69%/trade). Nothing
watched whether it keeps degrading — the system would happily keep recommending
the edge on stale validation. This monitor runs WEEKLY (Saturday cron) and blends:
  1. the canonical OOS artifact   outputs/reports/dip_hold_oos.json (Rule #65)
  2. the live paper hold ledger   outputs/trades/hold_ledger.jsonl  (Rule #57)
into one freshness + health verdict written to outputs/reports/edge_health.json.

HEALTH THRESHOLDS (documented per Rule #65 — applied to the RECENT-HALF stats of
the +3% target row in dip_hold_oos.json, because the recent half is the honest
"is it still working NOW" view):
  HEALTHY  : recent-half win-rate >= 85.0%  AND  net/trade >= +0.50%
  WATCH    : recent-half win-rate >= 75.0%  AND  net/trade >= +0.30%  (not HEALTHY)
  DEGRADED : below either WATCH floor (win < 75.0% OR net < +0.30%),
             or the OOS artifact / +3% row is missing entirely.

STALE_VALIDATION flag (independent of status): set when the OOS artifact is older
than MAX_ARTIFACT_AGE_DAYS (45). A stale artifact means the status rests on old
evidence -> recommendation: re-run the prober
    python engines/validation/dip_hold_oos.py
(runtime ~1-3 min: 20 tickers x 5y daily bars via yfinance — well under 10 min).

MODES:
  default       : FAST — reads the two local files only, no network fetch.
  --revalidate  : re-runs the dip_hold_oos prober FIRST (refreshes the artifact,
                  ~1-3 min network time), then evaluates the fresh numbers.

LIVE LEDGER VIEW (informational until the Rule #57 gate is met): resolved record
(WIN3/WIN5/TIMEOUT), survivorship-corrected honest win-rate (same MATURITY=14
sessions convention as hold_tracker.py), and the Rule #57 deployment gate
(60%+ win-rate on 30+ RESOLVED live signals) — paper-only until then.

Output: outputs/reports/edge_health.json {status, stale_validation, reasons[],
metrics, thresholds, checked}. Paper/analysis only — never trades.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.canonical import meta_block

OOS_ARTIFACT = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
HOLD_LEDGER = os.path.join(_ROOT, "outputs", "trades", "hold_ledger.jsonl")
OUTPUT = os.path.join(_ROOT, "outputs", "reports", "edge_health.json")

EDGE_NAME = "dip_hold_+3pct"
TARGET_PCT = 3.0                  # the canonical measured-base-rate row in the artifact (not a validated edge — see module docstring)

# --- thresholds (see module docstring) ---
HEALTHY_WIN_PCT = 85.0
HEALTHY_NET_PCT = 0.50
WATCH_WIN_PCT = 75.0
WATCH_NET_PCT = 0.30
MAX_ARTIFACT_AGE_DAYS = 45        # older than this -> STALE_VALIDATION flag

# Same convention as hold_tracker.py: an OPEN hold >= 14 sessions without a target
# hit counts in the honest denominator (survivorship correction).
MATURITY_SESSIONS = 14
RULE57_MIN_RESOLVED = 30          # Rule #57/#65: 30+ resolved live signals ...
RULE57_MIN_WIN_PCT = 60.0         # ... at 60%+ before any real-money deployment

THRESHOLDS = {
    "basis": "recent-half (second_half) OOS stats of the +3% target row",
    "healthy": {"win_rate_pct_min": HEALTHY_WIN_PCT, "net_pct_per_trade_min": HEALTHY_NET_PCT},
    "watch": {"win_rate_pct_min": WATCH_WIN_PCT, "net_pct_per_trade_min": WATCH_NET_PCT},
    "degraded": "below either WATCH floor, or artifact/+3% row missing",
    "stale_validation_max_age_days": MAX_ARTIFACT_AGE_DAYS,
}


def _atomic_write_json(path: str, obj) -> None:
    """Crash-safe write (repo convention): tmp file + os.replace."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_json(path, obj)


# ---------------------------------------------------------------- OOS artifact
def _read_oos_artifact() -> dict | None:
    if not os.path.exists(OOS_ARTIFACT):
        return None
    try:
        with open(OOS_ARTIFACT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _artifact_age_days(artifact: dict) -> float | None:
    try:
        gen = datetime.fromisoformat(artifact["generated"])
        return round((datetime.now() - gen).total_seconds() / 86400, 1)
    except Exception:
        return None


def _edge_row(artifact: dict) -> dict | None:
    """The +3% target row — the base rate this monitor watches (Rule #65)."""
    for r in artifact.get("results", []):
        if r.get("target_pct") == TARGET_PCT:
            return r
    return None


# ----------------------------------------------------------------- live ledger
def _read_ledger() -> list[dict]:
    if not os.path.exists(HOLD_LEDGER):
        return []
    rows = []
    with open(HOLD_LEDGER, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    return rows


def _live_metrics(rows: list[dict]) -> dict:
    """Live paper record so far. Resolved = WIN3/WIN5/TIMEOUT. Honest view also
    counts OPEN holds matured >= MATURITY_SESSIONS without a hit (winners exit
    the OPEN pool early, so resolved-only is survivorship-biased)."""
    wins = [r for r in rows if r.get("status") in ("WIN3", "WIN5")]
    timeouts = [r for r in rows if r.get("status") == "TIMEOUT"]
    open_ = [r for r in rows if r.get("status") == "OPEN"]
    matured_open = [r for r in open_ if (r.get("days_held") or 0) >= MATURITY_SESSIONS]
    resolved = len(wins) + len(timeouts)
    honest_denom = resolved + len(matured_open)
    win_rate_resolved = round(len(wins) / resolved * 100, 1) if resolved else None
    return {
        "ledger": HOLD_LEDGER.replace(_ROOT + os.sep, "").replace(os.sep, "/"),
        "total_holds": len(rows),
        "resolved": resolved,
        "wins": len(wins),
        "timeouts": len(timeouts),
        "open": len(open_),
        "open_matured_ge_14_sessions": len(matured_open),
        "win_rate_resolved_pct": win_rate_resolved,
        "honest_win_rate_pct": (round(len(wins) / honest_denom * 100, 1)
                                if honest_denom else None),
        "honest_denominator": honest_denom,
        "rule57_gate": {
            "required": f"{RULE57_MIN_WIN_PCT:.0f}%+ win-rate on "
                        f"{RULE57_MIN_RESOLVED}+ RESOLVED live signals",
            "resolved_so_far": resolved,
            "met": bool(resolved >= RULE57_MIN_RESOLVED
                        and (win_rate_resolved or 0) >= RULE57_MIN_WIN_PCT),
        },
    }


# ---------------------------------------------------------------- classification
def _classify(recent: dict | None) -> tuple[str, list[str]]:
    """HEALTHY / WATCH / DEGRADED from recent-half OOS stats (see docstring)."""
    if not recent:
        return "DEGRADED", ["no recent-half (+3% row) stats in OOS artifact — edge unproven"]
    win = recent.get("win_rate_pct")
    net = recent.get("net_pct_per_trade")
    if win is None or net is None:
        return "DEGRADED", ["recent-half stats incomplete in OOS artifact"]
    reasons = []
    if win >= HEALTHY_WIN_PCT and net >= HEALTHY_NET_PCT:
        status = "HEALTHY"
        reasons.append(f"recent-half win {win}% >= {HEALTHY_WIN_PCT}% (HEALTHY floor)")
        reasons.append(f"recent-half net +{net}%/trade >= +{HEALTHY_NET_PCT}% (HEALTHY floor)")
    elif win >= WATCH_WIN_PCT and net >= WATCH_NET_PCT:
        status = "WATCH"
        reasons.append(f"recent-half win {win}% in WATCH band "
                       f"[{WATCH_WIN_PCT}%, {HEALTHY_WIN_PCT}%) or net +{net}%/trade "
                       f"in [{WATCH_NET_PCT}, {HEALTHY_NET_PCT})")
    else:
        status = "DEGRADED"
        if win < WATCH_WIN_PCT:
            reasons.append(f"recent-half win {win}% < {WATCH_WIN_PCT}% (WATCH floor) — edge decayed")
        if net < WATCH_NET_PCT:
            reasons.append(f"recent-half net +{net}%/trade < +{WATCH_NET_PCT}% (WATCH floor) — "
                           "edge no longer pays after costs")
    return status, reasons


def run(revalidate: bool = False) -> dict:
    if revalidate:
        # Heavy path (~1-3 min, 20 tickers x 5y via yfinance): refresh the
        # canonical OOS artifact first, then judge the fresh numbers.
        print("--revalidate: re-running dip_hold_oos prober (this fetches data, ~1-3 min)...")
        from engines.validation import dip_hold_oos
        dip_hold_oos.run()
        print()

    checked = datetime.now().isoformat(timespec="seconds")
    artifact = _read_oos_artifact()
    rows = _read_ledger()
    live = _live_metrics(rows)

    reasons: list[str] = []
    stale = False

    if artifact is None:
        status = "DEGRADED"
        stale = True
        reasons.append(f"OOS artifact missing/unreadable ({OOS_ARTIFACT}) — edge has NO "
                       "current validation. Re-run: python engines/validation/dip_hold_oos.py")
        age_days = None
        edge = None
    else:
        age_days = _artifact_age_days(artifact)
        edge = _edge_row(artifact)
        recent = (edge or {}).get("second_half")
        status, reasons = _classify(recent)

        # freshness (independent flag — health status above rests on this evidence)
        if age_days is None:
            stale = True
            reasons.append("OOS artifact has no parseable 'generated' timestamp — treat as stale; "
                           "re-run: python engines/validation/dip_hold_oos.py")
        elif age_days > MAX_ARTIFACT_AGE_DAYS:
            stale = True
            reasons.append(f"STALE_VALIDATION: OOS artifact is {age_days} days old "
                           f"(> {MAX_ARTIFACT_AGE_DAYS}) — status rests on outdated evidence. "
                           "Re-run: python engines/validation/dip_hold_oos.py (~1-3 min), "
                           "or run this monitor with --revalidate")
        else:
            reasons.append(f"OOS artifact fresh: {age_days} days old (<= {MAX_ARTIFACT_AGE_DAYS})")

        # decay context (the reason this monitor exists)
        if edge and edge.get("first_half") and edge.get("second_half"):
            f1, f2 = edge["first_half"], edge["second_half"]
            reasons.append(
                f"decay track: win {f1['win_rate_pct']}% -> {f2['win_rate_pct']}% "
                f"({round(f2['win_rate_pct'] - f1['win_rate_pct'], 1):+} pts), "
                f"net +{f1['net_pct_per_trade']}% -> +{f2['net_pct_per_trade']}%/trade")

    # live record context (informational until Rule #57 gate met)
    if live["resolved"]:
        reasons.append(f"live paper record: {live['wins']}W/{live['timeouts']}T of "
                       f"{live['resolved']} resolved ({live['win_rate_resolved_pct']}%), "
                       f"{live['open']} still open — Rule #57 gate "
                       f"{'MET' if live['rule57_gate']['met'] else 'NOT met'} "
                       f"({live['resolved']}/{RULE57_MIN_RESOLVED} resolved)")
    else:
        reasons.append(f"live paper record: 0 resolved holds yet ({live['open']} open) — "
                       "Rule #57 gate not met, paper-only stands")

    metrics = {
        "edge": EDGE_NAME,
        "oos_artifact": OOS_ARTIFACT.replace(_ROOT + os.sep, "").replace(os.sep, "/"),
        "artifact_generated": (artifact or {}).get("generated"),
        "artifact_age_days": age_days,
        "oos_full": (edge or {}).get("full"),
        "oos_first_half": (edge or {}).get("first_half"),
        "oos_recent_half": (edge or {}).get("second_half"),
        "live": live,
    }
    out = {
        # Rule #67 provenance: canonical-adjacent. The status/staleness verdict is this
        # engine's own, but every OOS number in `metrics` is READ from the canonical
        # artifact below — never recomputed here, so the two can't diverge.
        "_meta": meta_block("canonical-adjacent",
                            "engines/validation/edge_health_monitor.py",
                            canonical_source="outputs/reports/dip_hold_oos.json"),
        "status": status,
        "stale_validation": stale,
        "reasons": reasons,
        "metrics": metrics,
        "thresholds": THRESHOLDS,
        "checked": checked,
    }
    _atomic_write_json(OUTPUT, out)

    # ---- console summary ----
    print("=" * 78)
    print(f"EDGE HEALTH — {EDGE_NAME} (weekly watchdog, Rule #65)")
    print("=" * 78)
    print(f"STATUS: {status}{'  [STALE_VALIDATION]' if stale else ''}")
    rh = metrics["oos_recent_half"]
    if rh:
        print(f"Recent-half OOS: win {rh['win_rate_pct']}% | net +{rh['net_pct_per_trade']}%/trade "
              f"| {rh['trades']} trades | artifact {age_days} days old")
    print(f"Live ledger: {live['wins']}W/{live['timeouts']}T resolved={live['resolved']} "
          f"open={live['open']} | honest win "
          f"{live['honest_win_rate_pct']}% (n={live['honest_denominator']}) | "
          f"Rule #57 gate {'MET' if live['rule57_gate']['met'] else 'NOT met'}")
    print("-" * 78)
    for r in reasons:
        print(f"  - {r}")
    print(f"\nSaved -> {OUTPUT}")
    return out


def main():
    revalidate = "--revalidate" in sys.argv[1:]
    run(revalidate=revalidate)


if __name__ == "__main__":
    main()
