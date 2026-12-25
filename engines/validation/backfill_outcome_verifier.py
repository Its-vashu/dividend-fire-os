"""
BACKFILL OUTCOME VERIFIER — close the verification backlog HONESTLY.
Built: 12-Jun-2026
Purpose: 12 pending targets in root live_predictions.json (signals 03-Jun, never
         verified) + 68 PENDING 2D trades in outputs/trades/mass_paper_trades.json
         (placed 31-May, frozen since 01-Jun) have real check dates that passed.
         Fetch real OHLC and close every record with its TRUE outcome.
Source: yfinance daily OHLC (SYMBOL.NS), raw prices (auto_adjust=False).
Replicates: institutional trade-reconciliation (no trade left unverified).

Outcome logic (chronological, day-by-day, window = dates AFTER entry date
through check_date inclusive):
  - high >= target first          -> TARGET_HIT
  - low  <= stop  first           -> STOP_HIT
  - both touched on the SAME day  -> AMBIGUOUS_SAME_DAY (counted as LOSS — honesty)
  - neither, window expired       -> EXPIRED_FLAT (final return from last close)
  - neither, check_date in future -> left PENDING (window not over — no fake close)
  - no OHLC data at all           -> UNVERIFIABLE_NO_DATA (unrecoverable)

Every failure (stop / ambiguous / negative flat) is appended to
outputs/learning/mistakes_analysis.json with the real reason + regime context.
Summary saved to outputs/reports/backfill_verification_report.json.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime, timedelta

import pandas as pd

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data_batch import fetch_batch
from shared.paths import write_json

LIVE_PRED_FILE = os.path.join(_ROOT, "live_predictions.json")
MASS_TRADES_FILE = os.path.join(_ROOT, "outputs", "trades", "mass_paper_trades.json")
MISTAKES_FILE = os.path.join(_ROOT, "outputs", "learning", "mistakes_analysis.json")
REGIME_FILE = os.path.join(_ROOT, "outputs", "cache", "market_regime.json")
REPORT_FILE = os.path.join(_ROOT, "outputs", "reports", "backfill_verification_report.json")

VERIFIED_BY = "backfill_12jun2026"
TODAY = pd.Timestamp(datetime.now().date())


# ---------------------------------------------------------------- data fetch
def fetch_ohlc(symbols, start, end):
    """Batch-download daily OHLC for NSE symbols. Returns {symbol: DataFrame}.

    Goes through the validated batch boundary. `auto_adjust=False` is deliberate and
    must stay: this engine walks TRADED rupee levels (target/stop placed at signal
    time), so a dividend-back-adjusted series would silently re-price every historical
    outcome. Symbols with no trustworthy High/Low/Close are absent from the result —
    the caller records them as UNVERIFIABLE_NO_DATA rather than closing them.
    """
    frames = fetch_batch(symbols, start=start, end=end, interval="1d",
                         required=("High", "Low", "Close"), min_rows=1,
                         auto_adjust=False)
    out = {}
    for s, df in frames.items():
        df = df.copy()
        # the boundary already tz-strips; the date math here compares whole days
        df.index = pd.to_datetime(df.index).normalize()
        out[s] = df
    return out


# ---------------------------------------------------------------- core check
def verify_outcome(df, entry_date, check_date, target, stop):
    """Walk the window chronologically. Returns dict or None (not due yet)."""
    entry_date = pd.Timestamp(entry_date)
    check_date = pd.Timestamp(check_date)
    win = df[(df.index > entry_date) & (df.index <= check_date)]
    if not len(win):
        # no bars in window at all
        if df.index.max() >= check_date:
            return {"outcome": "UNVERIFIABLE_NO_DATA"}
        return None  # window not started / data not there yet
    result = None
    for day, row in win.iterrows():
        hit_t = float(row["High"]) >= target
        hit_s = float(row["Low"]) <= stop
        if hit_t and hit_s:
            result = ("AMBIGUOUS_SAME_DAY", stop, day)   # loss for honesty
        elif hit_s:
            result = ("STOP_HIT", stop, day)
        elif hit_t:
            result = ("TARGET_HIT", target, day)
        if result:
            break
    partial_final = bool(check_date == TODAY)
    if result is None:
        if df.index.max() >= check_date or (partial_final and win.index.max() == TODAY):
            last = win.iloc[-1]
            result = ("EXPIRED_FLAT", float(last["Close"]), win.index[-1])
        else:
            return None  # check date in future and neither level hit yet
    outcome, exit_price, exit_day = result
    return {
        "outcome": outcome,
        "exit_price": round(float(exit_price), 2),
        "exit_date": exit_day.strftime("%Y-%m-%d"),
        "actual_high": round(float(win["High"].max()), 2),
        "actual_low": round(float(win["Low"].min()), 2),
        "actual_close": round(float(win["Close"].iloc[-1]), 2),
        "partial_final_day": partial_final and outcome == "EXPIRED_FLAT",
    }


def failure_reason(outcome, res, entry, regime):
    """Honest one-line root cause for mistakes_analysis.json."""
    dd = (res["actual_low"] / entry - 1) * 100
    if outcome == "STOP_HIT":
        return (f"Stop hit on {res['exit_date']} (low {res['actual_low']} <= stop, "
                f"max drawdown {dd:.2f}%) — {regime} regime, signal fought the tape")
    if outcome == "AMBIGUOUS_SAME_DAY":
        return (f"Target AND stop both touched {res['exit_date']} (daily bar can't "
                f"order them) — counted as loss for honesty; volatility too wide for level spread")
    return (f"Window expired flat at {res['actual_close']} (never reached target, "
            f"never hit stop) — no momentum follow-through in {regime} regime")


# ---------------------------------------------------------------- processors
def process_live_predictions(ohlc, mistakes, regime, stats):
    data = json.load(open(LIVE_PRED_FILE))
    for batch in data:
        for pred in batch.get("predictions", []):
            sym = pred["symbol"]
            entry = float(pred["cmp_at_signal"])
            df = ohlc.get(sym)
            for tf, tgt in pred.get("targets", {}).items():
                if tgt.get("status") != "PENDING":
                    continue
                key = ("live_predictions", tf)
                stats.setdefault(key, []).append(None)  # placeholder = checked
                if df is None:
                    tgt["status"] = "UNVERIFIABLE_NO_DATA"
                    tgt["verified_date"] = TODAY.strftime("%Y-%m-%d")
                    tgt["verified_by"] = VERIFIED_BY
                    stats[key][-1] = ("UNVERIFIABLE_NO_DATA", 0.0)
                    continue
                res = verify_outcome(df, pred["signal_date"], tgt["check_date"],
                                     float(tgt["target_price"]), float(tgt["stop_price"]))
                if res is None:
                    stats[key][-1] = ("STILL_PENDING_NOT_DUE", 0.0)
                    continue  # honestly not due — leave PENDING
                outcome = res["outcome"]
                tgt["status"] = outcome
                tgt["verified_date"] = TODAY.strftime("%Y-%m-%d")
                tgt["verified_by"] = VERIFIED_BY
                if outcome != "UNVERIFIABLE_NO_DATA":
                    pnl = (res["exit_price"] / entry - 1) * 100
                    tgt["exit_price"] = res["exit_price"]
                    tgt["exit_date"] = res["exit_date"]
                    tgt["actual_pnl_pct"] = round(pnl, 2)
                    if res.get("partial_final_day"):
                        tgt["note"] = "closed on partial final-day bar (intraday session)"
                    stats[key][-1] = (outcome, pnl)
                    if outcome in ("STOP_HIT", "AMBIGUOUS_SAME_DAY") or \
                            (outcome == "EXPIRED_FLAT" and pnl < 0):
                        mistakes.append({
                            "date": TODAY.strftime("%Y-%m-%d"),
                            "source": "live_predictions.json",
                            "symbol": sym, "tf": tf,
                            "entry": entry, "target": tgt["target_price"],
                            "stop": tgt["stop_price"], "outcome": outcome,
                            "pnl_pct": round(pnl, 2),
                            "reason": failure_reason(outcome, res, entry, regime),
                            "regime": regime, "verified_by": VERIFIED_BY,
                        })
                else:
                    stats[key][-1] = (outcome, 0.0)
    write_json(LIVE_PRED_FILE, data)
    return data


def process_mass_trades(ohlc, mistakes, regime, stats):
    data = json.load(open(MASS_TRADES_FILE))
    for tr in data.get("trades", []):
        if tr.get("outcome") != "PENDING":
            continue
        sym, tf = tr["symbol"], tr.get("tf", "?")
        entry = float(tr["entry_price"])
        key = ("mass_paper_trades", tf)
        stats.setdefault(key, []).append(None)
        df = ohlc.get(sym)
        if df is None:
            tr["outcome"] = "UNVERIFIABLE_NO_DATA"
            tr["verified_date"] = TODAY.strftime("%Y-%m-%d")
            tr["verified_by"] = VERIFIED_BY
            stats[key][-1] = ("UNVERIFIABLE_NO_DATA", 0.0)
            continue
        res = verify_outcome(df, tr["date_placed"], tr["check_date"],
                             float(tr["target_price"]), float(tr["stop_price"]))
        if res is None:
            stats[key][-1] = ("STILL_PENDING_NOT_DUE", 0.0)
            continue
        outcome = res["outcome"]
        tr["outcome"] = outcome
        tr["verified_date"] = TODAY.strftime("%Y-%m-%d")
        tr["verified_by"] = VERIFIED_BY
        if outcome != "UNVERIFIABLE_NO_DATA":
            pnl = (res["exit_price"] / entry - 1) * 100
            tr["exit_price"] = res["exit_price"]
            tr["actual_high"] = res["actual_high"]
            tr["actual_low"] = res["actual_low"]
            tr["actual_close"] = res["actual_close"]
            tr["pnl_pct"] = round(pnl, 2)
            stats[key][-1] = (outcome, pnl)
            if outcome in ("STOP_HIT", "AMBIGUOUS_SAME_DAY") or \
                    (outcome == "EXPIRED_FLAT" and pnl < 0):
                mistakes.append({
                    "date": TODAY.strftime("%Y-%m-%d"),
                    "source": "outputs/trades/mass_paper_trades.json",
                    "symbol": sym, "tf": tf,
                    "entry": entry, "target": tr["target_price"],
                    "stop": tr["stop_price"], "outcome": outcome,
                    "pnl_pct": round(pnl, 2),
                    "reason": failure_reason(outcome, res, entry, regime),
                    "regime": regime, "verified_by": VERIFIED_BY,
                })
        else:
            stats[key][-1] = (outcome, 0.0)
    data["last_updated"] = datetime.now().isoformat()
    write_json(MASS_TRADES_FILE, data)
    return data


# ---------------------------------------------------------------- reporting
def summarize(stats):
    rows = []
    for (source, tf), outcomes in sorted(stats.items()):
        counts = {}
        pnls = []
        for outcome, pnl in outcomes:
            counts[outcome] = counts.get(outcome, 0) + 1
            if outcome in ("TARGET_HIT", "STOP_HIT", "AMBIGUOUS_SAME_DAY", "EXPIRED_FLAT"):
                pnls.append(pnl)
        closed = len(pnls)
        wins = counts.get("TARGET_HIT", 0)
        losses = counts.get("STOP_HIT", 0) + counts.get("AMBIGUOUS_SAME_DAY", 0)
        flats = counts.get("EXPIRED_FLAT", 0)
        rows.append({
            "source": source, "tf": tf, "checked": len(outcomes),
            "closed": closed, "target_hit": wins, "stop_hit": counts.get("STOP_HIT", 0),
            "ambiguous_loss": counts.get("AMBIGUOUS_SAME_DAY", 0),
            "expired_flat": flats,
            "still_pending_not_due": counts.get("STILL_PENDING_NOT_DUE", 0),
            "unverifiable": counts.get("UNVERIFIABLE_NO_DATA", 0),
            "hit_rate_pct": round(wins / closed * 100, 1) if closed else None,
            "strict_win_rate_pct": round(wins / (wins + losses) * 100, 1) if (wins + losses) else None,
            "avg_pnl_pct": round(sum(pnls) / closed, 3) if closed else None,
        })
    return rows


def print_table(rows):
    hdr = f"{'SOURCE':<24}{'TF':<5}{'CHK':>4}{'CLS':>4}{'WIN':>4}{'STOP':>5}{'AMB':>4}{'FLAT':>5}{'PEND':>5}{'N/A':>4}{'HIT%':>7}{'AVG%':>8}"
    print("\n" + "=" * len(hdr))
    print("HONEST BACKFILL SUMMARY (hit rate = TARGET_HIT / all closed)")
    print("=" * len(hdr))
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        print(f"{r['source']:<24}{r['tf']:<5}{r['checked']:>4}{r['closed']:>4}"
              f"{r['target_hit']:>4}{r['stop_hit']:>5}{r['ambiguous_loss']:>4}"
              f"{r['expired_flat']:>5}{r['still_pending_not_due']:>5}{r['unverifiable']:>4}"
              f"{str(r['hit_rate_pct']):>7}{str(r['avg_pnl_pct']):>8}")
    print("-" * len(hdr))


def main():
    regime = "UNKNOWN"
    if os.path.exists(REGIME_FILE):
        try:
            regime = json.load(open(REGIME_FILE)).get("regime", "UNKNOWN")
        except Exception:
            pass

    # collect every symbol needing verification
    live = json.load(open(LIVE_PRED_FILE))
    mass = json.load(open(MASS_TRADES_FILE))
    symbols = set()
    for batch in live:
        for p in batch.get("predictions", []):
            if any(t.get("status") == "PENDING" for t in p.get("targets", {}).values()):
                symbols.add(p["symbol"])
    for tr in mass.get("trades", []):
        if tr.get("outcome") == "PENDING":
            symbols.add(tr["symbol"])
    print(f"Symbols needing verification: {len(symbols)} | regime context: {regime}")

    start = "2026-05-28"  # earliest date_placed 31-May; buffer for window starts
    end = (TODAY + timedelta(days=1)).strftime("%Y-%m-%d")
    ohlc = fetch_ohlc(sorted(symbols), start, end)
    missing = sorted(symbols - set(ohlc))
    print(f"OHLC fetched: {len(ohlc)}/{len(symbols)} | no data (delisted/bad symbol): {missing}")

    mistakes = json.load(open(MISTAKES_FILE)) if os.path.exists(MISTAKES_FILE) else []
    if not isinstance(mistakes, list):
        mistakes = [mistakes]
    n_mistakes_before = len(mistakes)

    stats = {}
    process_live_predictions(ohlc, mistakes, regime, stats)
    process_mass_trades(ohlc, mistakes, regime, stats)

    write_json(MISTAKES_FILE, mistakes)

    rows = summarize(stats)
    print_table(rows)
    total_closed = sum(r["closed"] for r in rows)
    total_unverifiable = sum(r["unverifiable"] for r in rows)
    total_pending = sum(r["still_pending_not_due"] for r in rows)
    print(f"\nClosed: {total_closed} | still pending (check date not passed): {total_pending}"
          f" | unverifiable: {total_unverifiable}"
          f" | new mistake entries: {len(mistakes) - n_mistakes_before}")

    report = {
        "run_date": datetime.now().isoformat(),
        "verified_by": VERIFIED_BY,
        "regime_context": regime,
        "symbols_checked": len(symbols),
        "symbols_no_data": missing,
        "outcomes_closed": total_closed,
        "still_pending_not_due": total_pending,
        "unverifiable": total_unverifiable,
        "new_mistake_entries": len(mistakes) - n_mistakes_before,
        "per_timeframe": rows,
        "honest_note": ("Backfill of records left unverified since 31-May/03-Jun. "
                        "AMBIGUOUS_SAME_DAY counted as loss. Targets whose check date "
                        "has not yet passed were left PENDING, not fake-closed."),
    }
    os.makedirs(os.path.dirname(REPORT_FILE), exist_ok=True)
    write_json(REPORT_FILE, report)
    print(f"Report saved: {REPORT_FILE}")


if __name__ == "__main__":
    main()
