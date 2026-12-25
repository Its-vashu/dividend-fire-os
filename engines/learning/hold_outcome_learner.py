"""
HOLD OUTCOME LEARNER — the genuine, honest learning loop.

The old "learning" engines (auto_improver, evolution_lab,
failure_pattern_learner) were dormant/archived — 0 of 4 wired into the live cycle, so
the system never actually learned from real outcomes.

This is the real loop: read the REAL paper outcomes the system accumulates, compute
each stock's REALIZED win-rate from ACTUAL trades, and write learned_winrates.json.
The conviction funnel reads it and anchors a stock's conviction to its OWN realized
track record instead of only the backtest — so good performers get trusted more,
chronic losers/timeouts get demoted.

EXTENDED 12 Jun 2026: the old version only read the hold ledger and demanded n>=5
per stock, so stocks_learned stayed 0 even after a backfill closed 80 real outcomes.
Now it ingests ALL resolved real-outcome sources, kept in SEPARATE per-strategy
buckets — a 2D quick trade and an 11-14-day dip-hold are DIFFERENT strategies and
must never be pooled into one win-rate:

  dip_hold  <- outputs/trades/hold_ledger.jsonl       (hold_tracker +3%/+5% holds)
  short_tf  <- outputs/trades/mass_paper_trades.json  (2D quick target/stop trades)
            <- live_predictions.json                  (V8 per-TF target outcomes;
               ONE sample per signal — the 4 TF outcomes of one entry are near-
               perfectly correlated, counting all 4 would inflate n)

Small-sample honesty: raw win-rates on n=1-2 are noise, so every bucket stores a
SHRUNK estimate (Bayesian shrink toward the strategy base rate, PRIOR_STRENGTH
pseudo-trades) plus the Wilson 95% lower bound, alongside the raw rate and sample
counts. MIN_TRADES is 1 now — safe because consumers see shrunk rate + n, and the
conviction funnel keeps its own n>=5 gate before trusting the raw rate.

Strategy base rates (priors):
  dip_hold: measured OOS recent-half rate (outputs/reports/dip_hold_oos.json, about 89%)
  short_tf: pooled realized rate across ALL ingested quick-trade outcomes (~21% —
            which CONFIRMS there is no short-term edge; these entries exist to veto
            chronic losers and for diagnostics, NOT to promote quick trades)

Backward compatibility: load_learned() still returns the flat
{symbol: {realized_win_rate, trades, avg_days_to_win}} mapping the conviction funnel
(engines/prediction/phased_conviction_engine.py) expects — dip_hold bucket only —
and each symbol mirrors those legacy keys at top level in learned_winrates.json for
any direct reader. mistakes_analysis.json is deliberately NOT ingested: it analyses
the same mass_paper_trades stops, ingesting it would double-count losses.

HONEST limits (must hold): this refines strategy whitelists from live results — it
does NOT create a short-term edge (the quick-book idea loses money after costs, see
oneday_pop_probe.json). No fabrication.

Runs daily after hold_tracker (cloud post-close). Paper only (Rule #57).
"""
from __future__ import annotations

import os
import sys
import json
import math
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json

HOLD_LEDGER = os.path.join(_ROOT, "outputs", "trades", "hold_ledger.jsonl")
MASS_TRADES = os.path.join(_ROOT, "outputs", "trades", "mass_paper_trades.json")
LIVE_PREDICTIONS = os.path.join(_ROOT, "live_predictions.json")
DIP_HOLD_OOS = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
LEARNED = os.path.join(_ROOT, "outputs", "learning", "learned_winrates.json")
LOG = os.path.join(_ROOT, "outputs", "learning", "learning_log.jsonl")

MIN_TRADES = 1            # shrunk estimates make n=1 safe; funnel keeps its n>=5 gate
PRIOR_STRENGTH = 10       # pseudo-trades pulling small samples toward the base rate
DIP_HOLD_PRIOR_FALLBACK = 0.894    # OOS recent-half (dip_hold_oos.json), if file gone
SHORT_TF_PRIOR_FALLBACK = 0.30     # conservative quick-trade rate if pool too small
SHORT_TF_PRIOR_MIN_POOL = 20       # pooled outcomes needed to trust the pooled prior

WIN_STATUSES = {"WIN3", "WIN5", "TARGET_HIT", "HIT"}
LOSS_STATUSES = {"TIMEOUT", "STOP_HIT", "STOP"}
AMBIGUOUS_STATUSES = {"AMBIGUOUS_SAME_DAY"}   # target+stop same candle — unknowable


# ------------------------------------------------------------------ statistics
def _wilson_lb(wins: int, n: int, z: float = 1.96) -> float:
    """Wilson score 95% lower bound — what the data can actually defend."""
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return max(0.0, (centre - margin) / denom)


def _shrunk(wins: int, n: int, prior: float) -> float:
    """Bayesian shrink toward the strategy base rate (PRIOR_STRENGTH pseudo-trades)."""
    return (wins + PRIOR_STRENGTH * prior) / (n + PRIOR_STRENGTH)


# --------------------------------------------------------------- source readers
def _read_hold_ledger() -> list:
    """Resolved dip-hold outcomes -> [{symbol, win, days_held, source}]."""
    if not os.path.exists(HOLD_LEDGER):
        return []
    rows = [json.loads(l) for l in open(HOLD_LEDGER, encoding="utf-8") if l.strip()]
    out = []
    for r in rows:
        st = r.get("status")
        if st in ("WIN3", "WIN5", "TIMEOUT"):   # resolved only
            out.append({"symbol": r["symbol"], "win": st in WIN_STATUSES,
                        "days_held": r.get("days_held", 0), "source": "hold_ledger"})
    return out


def _read_mass_trades() -> tuple:
    """2D quick paper trades -> (samples, ambiguous_by_symbol, raw_resolved_count)."""
    if not os.path.exists(MASS_TRADES):
        return [], {}, 0
    try:
        data = json.load(open(MASS_TRADES, encoding="utf-8")) or {}
    except Exception:
        return [], {}, 0
    samples, ambiguous, resolved = [], {}, 0
    for t in data.get("trades", []):
        oc = t.get("outcome")
        if oc in AMBIGUOUS_STATUSES:
            resolved += 1
            ambiguous[t["symbol"]] = ambiguous.get(t["symbol"], 0) + 1
        elif oc in WIN_STATUSES or oc in LOSS_STATUSES:
            resolved += 1
            samples.append({"symbol": t["symbol"], "win": oc in WIN_STATUSES,
                            "tf": t.get("tf", "2D"), "pnl_pct": t.get("pnl_pct"),
                            "source": "mass_paper_trades"})
    return samples, ambiguous, resolved


def _read_live_predictions() -> tuple:
    """V8 batch predictions -> (samples, tf_outcomes_seen).

    One sample per (symbol, signal): prefer the primary TF's resolved outcome,
    else the shortest resolved TF. The 4 TF outcomes of one entry share the same
    entry price/direction (near-perfectly correlated) — counting each would
    fabricate sample size."""
    if not os.path.exists(LIVE_PREDICTIONS):
        return [], 0
    try:
        batches = json.load(open(LIVE_PREDICTIONS, encoding="utf-8")) or []
    except Exception:
        return [], 0
    samples, tf_seen = [], 0
    for b in batches if isinstance(batches, list) else []:
        for p in b.get("predictions", []):
            targets = p.get("targets", {}) or {}
            resolved = {tf: t for tf, t in targets.items()
                        if t.get("status") in WIN_STATUSES | LOSS_STATUSES}
            tf_seen += len(resolved)
            if not resolved:
                continue
            primary = f"{p.get('primary_tf')}D"
            tf = primary if primary in resolved else \
                min(resolved, key=lambda k: resolved[k].get("days", 999))
            t = resolved[tf]
            samples.append({"symbol": p["symbol"], "win": t["status"] in WIN_STATUSES,
                            "tf": tf, "pnl_pct": t.get("actual_pnl_pct"),
                            "source": "live_predictions"})
    return samples, tf_seen


def _dip_hold_prior() -> float:
    """Validated OOS recent-half +3% rate — the honest dip-hold base rate."""
    try:
        d = json.load(open(DIP_HOLD_OOS, encoding="utf-8"))
        for r in d.get("results", []):
            if r.get("target_pct") == 3.0:
                return r["second_half"]["win_rate_pct"] / 100.0
    except Exception:
        pass
    return DIP_HOLD_PRIOR_FALLBACK


# --------------------------------------------------------------- bucket builder
def _bucket(samples: list, prior: float, today: str) -> dict:
    n = len(samples)
    wins = sum(1 for s in samples if s["win"])
    return {"realized_win_rate": round(wins / n * 100, 1),
            "shrunk_win_rate": round(_shrunk(wins, n, prior) * 100, 1),
            "wilson_lb_95": round(_wilson_lb(wins, n) * 100, 1),
            "trades": n, "wins": wins,
            "sources": sorted({s["source"] for s in samples}),
            "updated": today}


def learn() -> dict:
    today = datetime.now().strftime("%Y-%m-%d")

    hold_samples = _read_hold_ledger()
    mass_samples, mass_ambiguous, mass_resolved = _read_mass_trades()
    lp_samples, lp_tf_seen = _read_live_predictions()
    short_samples = mass_samples + lp_samples

    if not hold_samples and not short_samples:
        print("no resolved outcomes in any source yet — nothing to learn from")
        return {"learned": {}, "note": "no outcomes yet"}

    dip_prior = _dip_hold_prior()
    # short_tf prior = the strategy's OWN pooled realized rate (honest: ~21%)
    pool_wins = sum(1 for s in short_samples if s["win"])
    short_prior = (pool_wins / len(short_samples)
                   if len(short_samples) >= SHORT_TF_PRIOR_MIN_POOL
                   else SHORT_TF_PRIOR_FALLBACK)

    by_sym_hold, by_sym_short = {}, {}
    for s in hold_samples:
        by_sym_hold.setdefault(s["symbol"], []).append(s)
    for s in short_samples:
        by_sym_short.setdefault(s["symbol"], []).append(s)

    learned = {}
    for sym, trades in by_sym_hold.items():
        if len(trades) < MIN_TRADES:
            continue
        b = _bucket(trades, dip_prior, today)
        wins = [t for t in trades if t["win"]]
        b["avg_days_to_win"] = (round(float(np.mean([t.get("days_held", 0) for t in wins])), 1)
                                if wins else None)
        learned.setdefault(sym, {})["dip_hold"] = b
    for sym, trades in by_sym_short.items():
        if len(trades) < MIN_TRADES:
            continue
        b = _bucket(trades, short_prior, today)
        pnls = [t["pnl_pct"] for t in trades if t.get("pnl_pct") is not None]
        b["avg_pnl_pct"] = round(float(np.mean(pnls)), 2) if pnls else None
        by_tf = {}
        for t in trades:
            d = by_tf.setdefault(t.get("tf", "?"), {"n": 0, "wins": 0})
            d["n"] += 1
            d["wins"] += 1 if t["win"] else 0
        b["by_tf"] = by_tf
        if sym in mass_ambiguous:
            b["ambiguous_excluded"] = mass_ambiguous[sym]
        learned.setdefault(sym, {})["short_tf"] = b

    # legacy mirror: old consumers read {sym: {realized_win_rate, trades, ...}} with
    # dip-hold semantics — keep those keys at symbol top level when dip_hold exists
    for sym, entry in learned.items():
        if "dip_hold" in entry:
            for k in ("realized_win_rate", "trades", "avg_days_to_win", "updated"):
                entry[k] = entry["dip_hold"][k]

    total_used = len(hold_samples) + len(short_samples)
    out = {"generated": datetime.now().isoformat(timespec="seconds"),
           "min_trades": MIN_TRADES, "prior_strength": PRIOR_STRENGTH,
           "stocks_learned": len(learned),
           "total_resolved_outcomes": total_used,
           "strategy_base_rates": {
               "dip_hold": {"win_rate_pct": round(dip_prior * 100, 1),
                            "source": "dip_hold_oos.json second_half (OOS rate; random entry did better)"},
               "short_tf": {"win_rate_pct": round(short_prior * 100, 1),
                            "source": f"pooled realized outcomes (n={len(short_samples)})"}},
           "sources": {
               "hold_ledger": {"resolved": len(hold_samples)},
               "mass_paper_trades": {"resolved": mass_resolved,
                                     "used": len(mass_samples),
                                     "ambiguous_excluded": sum(mass_ambiguous.values())},
               "live_predictions": {"tf_outcomes_seen": lp_tf_seen,
                                    "signals_used": len(lp_samples),
                                    "note": "one sample per signal (primary TF) — "
                                            "per-TF outcomes of one entry are correlated"}},
           "learned": learned,
           "note": ("Per-stock PER-STRATEGY rates from REAL paper outcomes. dip_hold "
                    "and short_tf are never pooled (different strategies). Small "
                    "samples are shrunk toward the strategy base rate "
                    "(prior_strength=%d) — trust shrunk_win_rate/wilson_lb_95, not "
                    "the raw rate, below n~10. The conviction funnel anchors to "
                    "dip_hold once n>=5. short_tf entries are for VETOING chronic "
                    "losers — quick trades lost money after costs in oneday_pop_probe."
                    % PRIOR_STRENGTH)}

    os.makedirs(os.path.dirname(LEARNED), exist_ok=True)
    write_json(LEARNED, out)
    # append a learning-log line so progress is auditable
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": out["generated"], "stocks_learned": len(learned),
                                "resolved": total_used,
                                "dip_hold_resolved": len(hold_samples),
                                "short_tf_resolved": len(short_samples)}) + "\n")
    except Exception:
        pass

    print("=" * 70)
    print("HOLD OUTCOME LEARNER — learning from REAL paper results")
    print("=" * 70)
    print(f"Resolved outcomes used: {total_used} "
          f"(dip_hold {len(hold_samples)} | short_tf {len(short_samples)}) | "
          f"stocks learned: {len(learned)}")
    print(f"Strategy base rates: dip_hold {dip_prior*100:.1f}% (OOS, random entry did better) | "
          f"short_tf {short_prior*100:.1f}% (pooled realized)")
    dips = {s: e["dip_hold"] for s, e in learned.items() if "dip_hold" in e}
    if dips:
        print("\nDIP_HOLD (paper test, idea falsified):")
        for sym, d in sorted(dips.items(), key=lambda x: -x[1]["shrunk_win_rate"]):
            print(f"  {sym:12} raw {d['realized_win_rate']}% -> shrunk "
                  f"{d['shrunk_win_rate']}% (n={d['trades']}, wilson_lb {d['wilson_lb_95']}%)")
    shorts = {s: e["short_tf"] for s, e in learned.items() if "short_tf" in e}
    if shorts:
        ranked = sorted(shorts.items(), key=lambda x: -x[1]["shrunk_win_rate"])
        print(f"\nSHORT_TF (no validated edge — veto/diagnostic only), "
              f"{len(shorts)} stocks; best/worst 5:")
        for sym, d in ranked[:5] + ranked[-5:]:
            print(f"  {sym:12} raw {d['realized_win_rate']}% -> shrunk "
                  f"{d['shrunk_win_rate']}% (n={d['trades']}, avg pnl {d['avg_pnl_pct']}%)")
    print("\nHONEST: this refines per-strategy track records from live data; it does")
    print("NOT manufacture a short-term edge (none exists — short_tf pooled rate above).")
    return out


def load_learned(strategy: str = "dip_hold") -> dict:
    """Helper the conviction funnel uses to read learned per-stock win-rates.

    Returns the flat {symbol: {realized_win_rate, trades, ...}} shape the funnel
    has always consumed, sourced from the requested strategy bucket (dip_hold by
    default — short_tf outcomes are a DIFFERENT strategy and are never blended
    in). Reads both the new per-strategy format and the old flat one."""
    try:
        data = (json.load(open(LEARNED, encoding="utf-8")) or {}).get("learned", {})
    except Exception:
        return {}
    flat = {}
    for sym, entry in data.items():
        if not isinstance(entry, dict):
            continue
        if strategy in entry:
            flat[sym] = entry[strategy]
        elif strategy == "dip_hold" and "realized_win_rate" in entry \
                and "short_tf" not in entry:
            flat[sym] = entry   # old flat format (pre 12 Jun 2026)
    return flat


if __name__ == "__main__":
    learn()
