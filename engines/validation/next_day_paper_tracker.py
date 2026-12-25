"""
NEXT-DAY PAPER TRACKER — honest forward-test of next_day_plan.json picks.

The whole point (Rule #56/#57): generate tomorrow's 1D/2D/... target+stop picks,
then ACTUALLY CHECK what happened, so we learn the REAL hit-rate from live data
before risking one rupee. No backtest overfitting — pure forward measurement.

CYCLE:
  ingest  -> append today's next_day_plan picks to the paper ledger (status OPEN)
  check   -> for each OPEN pick, look at the sessions AFTER the plan date and decide
             WIN (target touched) / LOSS (stop touched) / EXPIRED (held full window).
             Conservative: if a day's range spans BOTH target and stop, count LOSS
             (worst case) so the win-rate is never flattered.
  report  -> per-timeframe REAL win-rate (cost-adjusted note), printed + saved.

Entry reference = the plan's entry (official close the plan was built on). Targets
and stops are fixed prices, so we just ask whether price touched them in the window.

Paper only. Sends nothing (Telegram stays muted via notify_gate).
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import write_json

PLAN_FILE = os.path.join(_ROOT, "next_day_plan.json")
LEDGER = os.path.join(_ROOT, "outputs", "trades", "next_day_paper_ledger.jsonl")
REPORT = os.path.join(_ROOT, "outputs", "reports", "next_day_paper_report.json")
COST_ROUNDTRIP = 0.66  # % — brokerage+STT+slippage, for net-after-cost note


# ----------------------------------------------------------------------------- ingest
def ingest() -> int:
    """Append today's plan picks to the ledger as OPEN trades. De-dupes per (date,symbol,tf)."""
    if not os.path.exists(PLAN_FILE):
        print("no next_day_plan.json — run next_day_target_generator first")
        return 0
    with open(PLAN_FILE, encoding="utf-8") as f:
        plan = json.load(f)
    picks = plan.get("all_plans") or plan.get("plans") or plan.get("picks") or []
    plan_date = (plan.get("generated") or plan.get("trade_date")
                 or plan.get("date") or datetime.now().isoformat())[:10]

    existing = set()
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            try:
                r = json.loads(line)
                existing.add((r["plan_date"], r["symbol"], r["tf"]))
            except Exception:
                pass

    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    added = 0
    with open(LEDGER, "a", encoding="utf-8") as f:
        for p in picks:
            sym = p.get("symbol")
            entry = p.get("entry") or p.get("entry_price")
            tfs = p.get("all_qualifying_tfs") or p.get("targets") or []
            for tinfo in tfs:
                tf = tinfo.get("tf")
                target = tinfo.get("target_price") or tinfo.get("target")
                stop = tinfo.get("stop_price") or tinfo.get("stop")
                hold = tinfo.get("hold_days") or tinfo.get("hold") or 1
                if not (sym and tf and entry and target and stop):
                    continue
                if (plan_date, sym, tf) in existing:
                    continue
                f.write(json.dumps({
                    "plan_date": plan_date, "symbol": sym, "tf": tf,
                    "entry": float(entry), "target": float(target), "stop": float(stop),
                    "hold_days": int(hold), "status": "OPEN",
                }) + "\n")
                added += 1
    print(f"ingested {added} new TF-picks (plan {plan_date}); ledger -> {LEDGER}")
    return added


# ------------------------------------------------------------------------------ check
def _resolve(rec):
    """Return outcome dict for one OPEN ledger record using sessions after plan_date.

    Returns None => the pick STAYS OPEN (pending). That deliberately includes the case
    where no trustworthy history came back.

    Bars come through shared.market_data.fetch_history — THE validated
    read boundary — instead of a raw yfinance history call.
      * required=("High","Low","Close"): this walks a window testing TARGET and STOP
        TOUCHES, so a bar with a NaN / inf / non-positive High-Low-Close is corrupt and
        is DROPPED. A NaN High must never read as "target not touched" (which would
        push the record toward LOSS/EXPIRED), and a NaN Low must never read as "stop
        not touched".
      * On a fetch failure the record is left OPEN, never graded LOSS or EXPIRED. A
        vendor outage writing a fabricated loss into this ledger would corrupt exactly
        the live-forward-test evidence Rule #57's 60%-on-30-resolved gate is read from.
    """
    h = fetch_history(rec["symbol"], period="3mo",
                      required=("High", "Low", "Close"), min_rows=1)
    if h is None:
        return None  # unfetchable — stays OPEN, never a fabricated outcome
    after = h[h.index > datetime.fromisoformat(rec["plan_date"])]
    if after.empty:
        return None  # no session yet — still OPEN
    window = after.iloc[: rec["hold_days"]]
    if window.empty:
        return None
    target, stop = rec["target"], rec["stop"]
    for dt, row in window.iterrows():
        hi, lo = float(row["High"]), float(row["Low"])
        # conservative: stop checked first when a single day spans both
        if lo <= stop:
            return {"status": "LOSS", "exit_date": dt.strftime("%Y-%m-%d"),
                    "ret_pct": round((stop / rec["entry"] - 1) * 100, 2)}
        if hi >= target:
            return {"status": "WIN", "exit_date": dt.strftime("%Y-%m-%d"),
                    "ret_pct": round((target / rec["entry"] - 1) * 100, 2)}
    # full window done?
    if len(window) >= rec["hold_days"]:
        last_close = float(window.iloc[-1]["Close"])
        return {"status": "EXPIRED", "exit_date": window.index[-1].strftime("%Y-%m-%d"),
                "ret_pct": round((last_close / rec["entry"] - 1) * 100, 2)}
    return None  # window not elapsed yet


def check() -> dict:
    if not os.path.exists(LEDGER):
        print("no ledger yet — run ingest first")
        return {}
    rows = [json.loads(ln) for ln in open(LEDGER, encoding="utf-8") if ln.strip()]
    changed = 0
    for r in rows:
        if r.get("status") != "OPEN":
            continue
        out = _resolve(r)
        if out:
            r.update(out)
            changed += 1
    with open(LEDGER, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"checked; {changed} picks resolved")
    return report(rows)


# ----------------------------------------------------------------------------- report
def report(rows=None) -> dict:
    if rows is None:
        rows = [json.loads(ln) for ln in open(LEDGER, encoding="utf-8") if ln.strip()] \
            if os.path.exists(LEDGER) else []
    by_tf: dict = {}
    for r in rows:
        tf = r["tf"]
        d = by_tf.setdefault(tf, {"WIN": 0, "LOSS": 0, "EXPIRED": 0, "OPEN": 0,
                                  "target_pct": round((r["target"] / r["entry"] - 1) * 100, 2)})
        d[r.get("status", "OPEN")] = d.get(r.get("status", "OPEN"), 0) + 1
    out = {"generated": datetime.now().isoformat(timespec="seconds"), "by_tf": {}, "total": len(rows)}
    for tf, d in sorted(by_tf.items()):
        resolved = d["WIN"] + d["LOSS"] + d["EXPIRED"]
        decided = d["WIN"] + d["LOSS"]
        hit = round(d["WIN"] / decided * 100, 1) if decided else None
        net = round(d["target_pct"] - COST_ROUNDTRIP, 2)
        out["by_tf"][tf] = {**d, "resolved": resolved,
                            "win_rate_pct": hit, "net_after_cost_pct": net}
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    write_json(REPORT, out)

    print("=" * 70)
    print(f"NEXT-DAY PAPER TRACKER — REAL forward-test ({out['total']} picks logged)")
    print("=" * 70)
    print(f"{'TF':>4}{'WIN':>5}{'LOSS':>6}{'EXPIR':>7}{'OPEN':>6}{'WIN%':>7}{'NET/trade':>11}")
    for tf, d in out["by_tf"].items():
        wr = f"{d['win_rate_pct']}%" if d["win_rate_pct"] is not None else "  -"
        print(f"{tf:>4}{d['WIN']:>5}{d['LOSS']:>6}{d['EXPIRED']:>7}{d['OPEN']:>6}{wr:>7}{d['net_after_cost_pct']:>10}%")
    print("\nNET/trade = target% minus 0.66% round-trip cost (only earned when WIN).")
    print("Real money ONLY if a TF clears 60%+ WIN on a real sample (~30+ resolved).")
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
