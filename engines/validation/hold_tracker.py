"""
HOLD TRACKER — grades the paper holds of the dip test.

The "0 hit today" panic comes from measuring a 3-WEEK hold strategy with a 1-DAY
stopwatch. Investigation (8 Jun) proved: only ~19% of eventual +3% wins land on
day 1; 85% land within 14 sessions; avg win = ~9 trading days. So a pick sitting
green-but-not-yet-+3% on day 1 is NORMAL and on track, not a failure.

This tracker holds each paper pick OPEN until it hits +3% (WIN) / +5% (WIN5) or the
180-session window expires (TIMEOUT), and meanwhile shows DAYS-HELD + PROGRESS%
toward the target — so the dashboard/brief never again shows a misleading "0 hit".

ingest : append today's paper picks to the hold ledger (dedup per date+symbol)
check  : update each OPEN pick from live bars (WIN3 / WIN5 / TIMEOUT / OPEN+progress)
report : honest summary — hit so far, still-maturing (avg days + avg progress), timed out

Paper only (Rule #57). Prices live via the validated read boundary
shared.market_data.fetch_history (Rule #1) — a bar that cannot be trusted is dropped,
and a symbol that cannot be fetched leaves its hold OPEN rather than fabricating an
outcome into the evidence ledger.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import write_json

SRC = os.path.join(_ROOT, "outputs", "signals", "phased_conviction.json")
LEDGER = os.path.join(_ROOT, "outputs", "trades", "hold_ledger.jsonl")
REPORT = os.path.join(_ROOT, "outputs", "reports", "hold_tracker_report.json")
MAX_HOLD_SESSIONS = 180
# ~85% of eventual +3% wins land within 14 sessions (8 Jun study). An OPEN pick
# held >= this many sessions WITHOUT hitting target is a probable-loss-in-progress
# and is counted in the honest_view denominator (survivorship correction).
MATURITY_SESSIONS = 14


def _read_ledger():
    if not os.path.exists(LEDGER):
        return []
    return [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]


def _write_ledger(rows):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def ingest() -> int:
    if not os.path.exists(SRC):
        print("no phased_conviction.json — run the funnel first")
        return 0
    d = json.load(open(SRC, encoding="utf-8"))
    plan_date = (d.get("generated") or datetime.now().isoformat())[:10]
    buys = [r for r in d.get("candidates", []) if r.get("verdict") == "BUY"]

    rows = _read_ledger()
    have = {(r["plan_date"], r["symbol"]) for r in rows}
    added = 0
    for r in buys:
        key = (plan_date, r["symbol"])
        if key in have:
            continue
        a = r.get("action", {})
        entry = a.get("entry") or r.get("cmp")
        if not entry:
            continue
        rows.append({
            "plan_date": plan_date, "symbol": r["symbol"], "cap": r.get("cap"),
            "entry": float(entry),
            "target_3pct": a.get("target_3pct") or round(entry * 1.03, 2),
            "target_5pct": a.get("target_5pct") or round(entry * 1.05, 2),
            "conviction": r.get("conviction_pct"),
            "status": "OPEN", "days_held": 0, "progress_pct": 0.0, "cur_ret_pct": 0.0,
        })
        added += 1
    _write_ledger(rows)
    print(f"added {added} new paper holds (plan {plan_date}); total {len(rows)}")
    return added


def _resolve(r):
    """Update one OPEN hold from validated sessions after plan_date.

    Bars come through shared.market_data.fetch_history — THE validated
    read boundary — instead of a raw yfinance history call.
      * required=("High","Low","Close"): this walks a window looking for a TARGET
        TOUCH, so a bar whose High/Low/Close is NaN / inf / non-positive is a corrupt
        bar and is DROPPED. It must never be silently read as "target not touched",
        which would write a fabricated not-yet-won day into the evidence ledger.
      * fetch_history returns None (never raises) when nothing trustworthy came back.
        The hold is then LEFT OPEN / PENDING with an explicit note — an unfetchable
        symbol is never recorded as a TIMEOUT or a stalled progress number, because
        those are outcomes and Rule #65 evidence is built from outcomes.
    """
    h = fetch_history(r["symbol"], period="1y",
                      required=("High", "Low", "Close"), min_rows=1)
    if h is None:
        r["last_check_note"] = (f"{datetime.now().strftime('%Y-%m-%d %H:%M')}: no "
                                "trustworthy history — left OPEN (pending), not graded")
        return r
    r.pop("last_check_note", None)
    after = h[h.index > datetime.fromisoformat(r["plan_date"])]
    if after.empty:
        return r
    window = after.iloc[:MAX_HOLD_SESSIONS]
    entry, t3, t5 = r["entry"], r["target_3pct"], r["target_5pct"]
    for i, (dt, row) in enumerate(window.iterrows(), start=1):
        if float(row["High"]) >= t3:
            r["status"] = "WIN3" if float(row["High"]) < t5 else "WIN5"
            r["days_held"] = i
            r["exit_date"] = dt.strftime("%Y-%m-%d")
            r["cur_ret_pct"] = round((t3 / entry - 1) * 100, 2)
            r["progress_pct"] = 100.0
            return r
    # still open
    last = float(window.iloc[-1]["Close"])
    r["days_held"] = len(window)
    r["cur_ret_pct"] = round((last / entry - 1) * 100, 2)
    r["progress_pct"] = round(max(0.0, (last / entry - 1) / 0.03 * 100), 1)  # % of the +3% covered
    if len(window) >= MAX_HOLD_SESSIONS:
        r["status"] = "TIMEOUT"
        r["exit_date"] = window.index[-1].strftime("%Y-%m-%d")
    return r


def check() -> dict:
    rows = _read_ledger()
    for r in rows:
        if r.get("status") == "OPEN":
            _resolve(r)
    _write_ledger(rows)
    return report(rows)


def _honest_view(rows, maturity=MATURITY_SESSIONS) -> dict:
    """Survivorship-corrected win rate. Winners EXIT the OPEN pool early (they
    resolve the moment +3% is hit), so 'win rate of resolved holds' is biased
    toward 100% BY CONSTRUCTION — the not-yet-winners are all still sitting in
    OPEN. Correction: OPEN holds matured >= `maturity` sessions without a target
    hit count in the denominator alongside resolved holds."""
    wins = [r for r in rows if r.get("status") in ("WIN3", "WIN5")]
    timeout = [r for r in rows if r.get("status") == "TIMEOUT"]
    matured_open = [r for r in rows
                    if r.get("status") == "OPEN" and (r.get("days_held") or 0) >= maturity]
    denom = len(wins) + len(timeout) + len(matured_open)
    # key order matters: autonomous_brief renders the first few scalars
    return {
        "honest_win_rate_pct": round(len(wins) / denom * 100, 1) if denom else None,
        "denominator": denom,
        "resolved_wins": len(wins),
        "open_matured_count": len(matured_open),
        "resolved_total": len(wins) + len(timeout),
        "maturity_sessions": maturity,
        "definition": f"resolved wins / (resolved + OPEN held >= {maturity} sessions)",
    }


def report(rows=None) -> dict:
    rows = rows if rows is not None else _read_ledger()
    total = len(rows)
    win3 = [r for r in rows if r.get("status") in ("WIN3", "WIN5")]
    win5 = [r for r in rows if r.get("status") == "WIN5"]
    timeout = [r for r in rows if r.get("status") == "TIMEOUT"]
    open_ = [r for r in rows if r.get("status") == "OPEN"]
    resolved = len(win3) + len(timeout)
    out = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "total_holds": total,
        "hit_3pct": len(win3), "hit_5pct": len(win5),
        "still_maturing": len(open_), "timed_out": len(timeout),
        "win_rate_resolved_pct": round(len(win3) / resolved * 100, 1) if resolved else None,
        "avg_days_to_win": round(float(np.mean([r["days_held"] for r in win3])), 1) if win3 else None,
        "open_avg_days": round(float(np.mean([r["days_held"] for r in open_])), 1) if open_ else None,
        "open_avg_progress_pct": round(float(np.mean([r["progress_pct"] for r in open_])), 1) if open_ else None,
        # --- survivorship-free additions (12 Jun) — existing keys above kept as-is ---
        "open_count": len(open_),
        "open_unrealized_pnl_pct": {
            "avg": round(float(np.mean([r.get("cur_ret_pct", 0.0) for r in open_])), 2) if open_ else None,
            "per_position": [
                {"symbol": r["symbol"], "plan_date": r.get("plan_date"),
                 "days_held": r.get("days_held", 0),
                 "unrealized_pnl_pct": r.get("cur_ret_pct", 0.0)}
                for r in sorted(open_, key=lambda r: r.get("cur_ret_pct") or 0.0)  # worst first
            ],
        },
        "honest_view": _honest_view(rows),
        "survivorship_note": (
            "win_rate_resolved_pct counts only CLOSED holds — and holds close early "
            "precisely BECAUSE they won (+3% hit), while not-yet-winners stay OPEN. "
            "Resolved-only win rate is therefore biased toward 100% by construction "
            "(survivorship). Use honest_view, which also counts OPEN holds matured "
            f"beyond {MATURITY_SESSIONS} sessions without a target hit."
        ),
        "holds": sorted(rows, key=lambda r: (r.get("status") != "OPEN", -(r.get("progress_pct") or 0))),
    }
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    write_json(REPORT, out)

    print("=" * 78)
    print(f"HOLD TRACKER — paper holds of the dip test (target = +3% over up to {MAX_HOLD_SESSIONS} sessions)")
    print("=" * 78)
    print(f"Total holds: {total} | HIT +3%: {len(win3)} (of which +5%: {len(win5)}) | "
          f"maturing: {len(open_)} | timed out: {len(timeout)}")
    if win3:
        print(f"Win-rate (resolved): {out['win_rate_resolved_pct']}% | avg days-to-win: {out['avg_days_to_win']}")
    if open_:
        print(f"Maturing: avg {out['open_avg_days']} days held, avg {out['open_avg_progress_pct']}% of the way to +3% | "
              f"avg unrealized P&L: {out['open_unrealized_pnl_pct']['avg']}%")
    hv = out["honest_view"]
    if hv["honest_win_rate_pct"] is not None:
        print(f"HONEST win-rate (resolved + {hv['open_matured_count']} matured-open >= {MATURITY_SESSIONS} sessions): "
              f"{hv['honest_win_rate_pct']}% on n={hv['denominator']} — resolved-only is survivorship-biased")
    print("-" * 78)
    print(f"{'STOCK':12}{'STATUS':9}{'DAYS':>5}{'RET%':>8}{'->+3%':>8}")
    for r in out["holds"][:25]:
        print(f"{r['symbol']:12}{r.get('status',''):9}{r.get('days_held',0):>5}"
              f"{r.get('cur_ret_pct',0):>7}%{r.get('progress_pct',0):>7}%")
    print("\nNOTE: day-1 'not yet +3%' is NORMAL — only ~19% of wins land day-1, ~85% by 14 sessions.")
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "report"
    if mode == "ingest":
        ingest()
    elif mode == "check":
        check()
    else:
        report()


if __name__ == "__main__":
    main()
