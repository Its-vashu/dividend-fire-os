"""
P1.3 — DELIVERY% / VOLUME MICROSTRUCTURE via the P0.2 harness.

Two pre-registered signals (FDR lock = 2 signals x 2 holdings), long-only, entry = NEXT session:
  A) ACCUMULATION : delivery% trailing-63-session z-score >= 2 AND close > prev close (up day).
  B) CONTRAST     : volume trailing-63-session z-score >= 2, split by delivery% vs the stock's OWN
                    point-in-time (expanding) median; LONG ONLY the high-delivery arm.
Liquidity floor: trailing-63-session MEDIAN daily turnover (close*volume) >= Rs 1 Cr, point-in-time.
Holdings: 21 / 63 sessions only. All rolling stats are shifted (window ends at t-1) so the value at the
signal day t is standardized against strictly-prior data; entry is t+1 -> no look-ahead.

Delivery field: research.db bhavcopy.delivery_pct, sourced from the SANCTIONED NSE delivery files
(MTO .DAT 2016-2019 + sec_bhavdata_full DELIV_PER 2020+) via engines/research/delivery_ingest.py.
NULL delivery rows are NOT counted as usable (Rule #66 — no proxy/backfill).

Backtest: P0.2 harness ONLY (edge_harness.run_test, trade mode, event_entries), gross AND net
(0.66% round-trip + 20% STCG), walk-forward + untouched holdout, buy-hold TRI + random-entry matched
controls, survivorship BOUNDS. Rule #57 research-only. Rule #65 measure. Rule #67 reads artifacts.
Network-free (reads research.db only).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import (prereg_hash, bh_note, define_test, run_test, _explicit_counts)
from engines.research.pead_test import _equity_stats

HOLDINGS = [21, 63]
COST = 0.66
TAX = {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 252}
Z = 2.0
ROLL = 63
LIQ_FLOOR = 1e7          # Rs 1 Cr median daily turnover
SINCE = "2016-01-01"


# ============================================================ PHASE 0 — prereg
def _prereg():
    return {
        "stated_before_run": True,
        "hypothesis": "Delivery-based accumulation / high-delivery volume spikes precede short-term drift.",
        "signals": {
            "A_accumulation": "delivery% trailing-63 z-score >= 2 AND close > prev close (up day)",
            "B_contrast": "volume trailing-63 z-score >= 2; split by delivery% vs own PIT (expanding) "
                          "median; LONG ONLY the high-delivery arm",
        },
        "holdings_sessions": HOLDINGS, "z_threshold": Z, "roll": ROLL,
        "liquidity_floor_turnover_rs": LIQ_FLOOR,
        "entry": "next trading session after the signal day (PIT; rolling stats shifted to end at t-1)",
        "long_only": True, "survivorship": "BOUNDS",
        "costs_pct": COST, "tax": TAX,
        "controls": ["buy-hold TRI-proxy", "random-entry matched to event count"],
        "family_size": 4,     # 2 signals x 2 holdings
        "criteria": [
            {"desc": "holdout net CAGR >= buy-hold + 1.0%/yr"},
            {"desc": "holdout maxDD <= 1.2x buy-hold maxDD"},
            {"desc": "consistent net edge vs random across sub-periods"},
            {"desc": ">= 100 independent events (holdout)"},
        ],
        "decision": "ADOPT a (signal,holding) only if ALL criteria pass on the holdout AND it survives "
                    "the 2x2 FDR note. Else KILLED. DATA-INCOMPLETE only if the delivery gate fails.",
    }


# ============================================================ PHASE 1 — coverage gate
def coverage_gate(con, since=SINCE, min_symbol_days=250):
    """Per-year delivery coverage in bhavcopy since `since`. usable = delivery_pct NOT NULL.
    Gate: overall usable-fraction >= 70% AND usable symbols (>= min_symbol_days non-null) >= 300."""
    per_year = {}
    for y, tot, us in con.execute(
            "SELECT substr(date,1,4) y, COUNT(*), COUNT(delivery_pct) "
            "FROM bhavcopy WHERE source='nse_bhavcopy' AND date>=? GROUP BY y ORDER BY y", (since,)):
        per_year[y] = {"symbol_days": tot, "usable_delivery": us,
                       "coverage_pct": round(100 * us / tot, 1) if tot else 0.0}
    tot = sum(v["symbol_days"] for v in per_year.values())
    us = sum(v["usable_delivery"] for v in per_year.values())
    overall = round(100 * us / tot, 1) if tot else 0.0
    usable_syms = con.execute(
        "SELECT COUNT(*) FROM (SELECT symbol FROM bhavcopy WHERE source='nse_bhavcopy' AND date>=? "
        "AND delivery_pct IS NOT NULL GROUP BY symbol HAVING COUNT(*)>=?)", (since, min_symbol_days)).fetchone()[0]
    gate = overall >= 70.0 and usable_syms >= 300
    return {"per_year": per_year, "overall_coverage_pct": overall, "total_symbol_days": tot,
            "usable_delivery_rows": us, "usable_symbols": usable_syms,
            "gate_70pct_and_300syms": gate,
            "delivery_field": "bhavcopy.delivery_pct (NSE MTO 2016-2019 + sec_bhavdata_full DELIV_PER 2020+)"}


# ============================================================ PHASE 2 — signals (pure, PIT)
def _load(con, since=SINCE):
    """{sym: DataFrame[date,close,high,volume,deliv]} for symbols with a usable delivery series."""
    import collections
    rows = con.execute("SELECT symbol,date,close,high,volume,delivery_pct FROM bhavcopy "
                       "WHERE source='nse_bhavcopy' AND date>=? ORDER BY symbol,date", (since,)).fetchall()
    d = collections.defaultdict(list)
    for sym, dt, c, h, v, dp in rows:
        d[sym].append((dt, c, h, v, dp))
    out = {}
    for sym, r in d.items():
        df = pd.DataFrame(r, columns=["date", "close", "high", "volume", "deliv"])
        if df["deliv"].notna().sum() >= 250 and len(df) >= 300:
            out[sym] = df
    return out


def compute_events(panel):
    """Generate A + B events. Returns (events_A, events_B, funnel, entries_A, entries_B).
    events_* = [{symbol, signal_date, entry_date, entry_idx}]. PIT: rolling stats shifted to t-1."""
    from collections import defaultdict
    funnel = {"A": {"raw": 0, "liquidity": 0, "valid_entry": 0}, "B": {"raw": 0, "liquidity": 0,
              "valid_entry": 0, "high_delivery_arm": 0, "low_delivery_arm": 0}}
    events_A, events_B = [], []
    entries_A, entries_B = defaultdict(list), defaultdict(list)
    for sym, df in panel.items():
        c = df["close"].astype(float); v = df["volume"].astype(float); dp = df["deliv"].astype(float)
        turn = c * v
        n = len(df)
        # trailing (shifted) rolling stats -> value at t standardized against [t-ROLL, t-1]
        d_mean = dp.shift(1).rolling(ROLL).mean(); d_std = dp.shift(1).rolling(ROLL).std()
        v_mean = v.shift(1).rolling(ROLL).mean(); v_std = v.shift(1).rolling(ROLL).std()
        z_deliv = ((dp - d_mean) / d_std).to_numpy()
        z_vol = ((v - v_mean) / v_std).to_numpy()
        med_turn = turn.shift(1).rolling(ROLL).median().to_numpy()          # PIT liquidity
        pit_med_deliv = dp.shift(1).expanding(min_periods=ROLL).median().to_numpy()  # own PIT deliv median
        up = (c > c.shift(1)).to_numpy()
        dpn = dp.to_numpy()
        dates = df["date"].tolist()
        idx = np.arange(n)
        valid = idx < (n - 1)                                # a next-session entry must exist
        liquid = np.nan_to_num(med_turn, nan=-1.0) >= LIQ_FLOOR
        # ---- Signal A (vectorized) ----
        rawA = (z_deliv >= Z) & up & ~np.isnan(z_deliv)
        liqA = rawA & liquid
        okA = liqA & valid
        funnel["A"]["raw"] += int(rawA.sum())
        funnel["A"]["liquidity"] += int(liqA.sum())
        funnel["A"]["valid_entry"] += int(okA.sum())
        for t in np.where(okA)[0]:
            events_A.append({"symbol": sym, "signal_date": dates[t], "entry_date": dates[t + 1],
                             "entry_idx": int(t + 1)})
            entries_A[sym].append(int(t + 1))
        # ---- Signal B (vectorized): high-delivery arm only ----
        rawB = (z_vol >= Z) & ~np.isnan(z_vol)
        liqB = rawB & liquid
        arm_ok = liqB & ~np.isnan(pit_med_deliv) & ~np.isnan(dpn)
        highB = arm_ok & (dpn >= pit_med_deliv)
        lowB = arm_ok & (dpn < pit_med_deliv)
        okB = highB & valid
        funnel["B"]["raw"] += int(rawB.sum())
        funnel["B"]["liquidity"] += int(liqB.sum())
        funnel["B"]["high_delivery_arm"] += int(highB.sum())
        funnel["B"]["low_delivery_arm"] += int(lowB.sum())
        funnel["B"]["valid_entry"] += int(okB.sum())
        for t in np.where(okB)[0]:
            events_B.append({"symbol": sym, "signal_date": dates[t], "entry_date": dates[t + 1],
                             "entry_idx": int(t + 1)})
            entries_B[sym].append(int(t + 1))
    return events_A, events_B, funnel, dict(entries_A), dict(entries_B)


def dedup_nonoverlap(entries_by_sym, gap):
    """Keep only independent (non-overlapping) entries per symbol: each >= `gap` sessions after the
    previous kept entry. Returns {sym:[idx]} + total count."""
    out = {}; total = 0
    for sym, idxs in entries_by_sym.items():
        kept = []; last = -10 ** 9
        for i in sorted(idxs):
            if i - last >= gap:
                kept.append(i); last = i
        if kept:
            out[sym] = kept; total += len(kept)
    return out, total


# ============================================================ PHASE 3 — harness backtest
def backtest(entries_by_sym, panel_ch, holding, seed=42):
    """entries_by_sym {sym:[idx]} through the harness (trade mode, event_entries), gross AND net."""
    hp = {s: {"close": d["close"], "high": d["high"]} for s, d in panel_ch.items()}
    spec = define_test(f"deliv_{holding}s", universe=list(panel_ch.keys()), entry_rule=None,
                       exit_rule={"target_pct": 99999.0}, holding=holding, costs=COST, tax=TAX,
                       mode="trade", entry_rule_name="delivery_micro_event")
    net = run_test(spec, _prereg(), panel=hp, event_entries=entries_by_sym, family_size=4,
                   write=False, seed=seed)
    spec_g = define_test(f"deliv_{holding}s_g", universe=list(panel_ch.keys()), entry_rule=None,
                         exit_rule={"target_pct": 99999.0}, holding=holding, costs=0.0, tax=None,
                         mode="trade", entry_rule_name="delivery_micro_event")
    gross = run_test(spec_g, _prereg(), panel=hp, event_entries=entries_by_sym, family_size=4,
                     write=False, seed=seed)
    arrays = {s: {"c": np.asarray(d["close"], float), "hi": np.asarray(d["high"], float)}
              for s, d in panel_ch.items()}
    match = {sp: {"strat": None, "random": None} for sp in ["holdout"]}
    counts = _explicit_counts(arrays, entries_by_sym, 0.75, 1.0)
    return {"holding": holding, "net": net["walk_forward"], "gross": gross["walk_forward"],
            "holdout_target_count": sum(counts.values())}


def _annualized(net_per_trade, avg_hold):
    if net_per_trade is None or not avg_hold:
        return None
    return round(net_per_trade * (252.0 / avg_hold), 2)


# ============================================================ build
def build(write=True, con=None):
    prereg = _prereg(); ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    from shared import research_db as rdb
    own = con is None
    con = con or rdb.connect()

    cov = coverage_gate(con)
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/delivery_micro_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/delivery_micro_test.py"}

    art = {"_meta": meta, "test_name": "delivery_micro", "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "prereg": prereg, "prereg_hash": ph, "prereg_locked_at": locked_at,
           "phase1_coverage": cov, "survivorship": {"mode": "BOUNDS",
           "note": "no PIT constituents; current-name universe -> as-run OVERSTATES edge (survivorship)."},
           "rules": ["#57", "#65", "#66", "#67"]}

    if not cov["gate_70pct_and_300syms"]:
        art.update({"computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "verdict": "DATA-INCOMPLETE",
                    "verdict_detail": f"delivery gate FAILED: overall coverage {cov['overall_coverage_pct']}% "
                                      f"(need >=70%), usable symbols {cov['usable_symbols']} (need >=300). "
                                      "Phases 2-4 not built."})
        if write:
            write_json(output_path("delivery_micro_test.json", "reports"), art)
        if own:
            con.close()
        return art

    # ---- PHASE 2 ----
    panel = _load(con)
    events_A, events_B, funnel, entries_A, entries_B = compute_events(panel)
    panel_ch = {s: {"close": d["close"].tolist(), "high": d["high"].tolist(), "dates": d["date"].tolist()}
                for s, d in panel.items()}

    # ---- PHASE 3+4 per signal x holding (independent, non-overlapping at the holding horizon) ----
    results = {}
    for name, ent in (("A", entries_A), ("B", entries_B)):
        for h in HOLDINGS:
            ind, n_ind = dedup_nonoverlap(ent, h)
            # traded panel = symbols with events (harness needs close/high)
            tp = {s: panel_ch[s] for s in ind}
            r = backtest(ind, tp, h)
            eq = _equity_stats(ind, {s: panel[s].rename(columns={}).assign(close=panel[s]["close"]).to_dict("list")
                                     if False else {"close": panel[s]["close"].tolist(),
                                                    "dates": panel[s]["date"].tolist()} for s in ind},
                               h, COST, TAX)
            ho = r["net"].get("holdout", {}); hg = r["gross"].get("holdout", {})
            s_, rnd, bh = ho.get("strategy", {}), ho.get("random", {}), ho.get("buyhold", {})
            edges = []
            for sp in ["train", "validate", "holdout"]:
                ss = r["net"].get(sp, {}).get("strategy", {}).get("net_pct_per_trade")
                rr = r["net"].get(sp, {}).get("random", {}).get("net_pct_per_trade")
                if ss is not None and rr is not None:
                    edges.append(round(ss - rr, 3))
            results[f"{name}_{h}"] = {
                "signal": name, "holding": h, "independent_events": n_ind,
                "holdout_events": s_.get("n"), "holdout_random_n": rnd.get("n"),
                "random_count_delta": (s_.get("n") or 0) - (rnd.get("n") or 0),
                "strategy_net_per_trade": s_.get("net_pct_per_trade"),
                "random_net_per_trade": rnd.get("net_pct_per_trade"),
                "strategy_gross_per_trade": hg.get("strategy", {}).get("net_pct_per_trade"),
                "buyhold_cagr": bh.get("cagr_pct"),
                "strategy_net_cagr_approx": _annualized(s_.get("net_pct_per_trade"), s_.get("avg_hold_sessions")),
                "equity_cagr": eq.get("cagr_pct"), "equity_maxdd": eq.get("maxdd_pct"),
                "min_subperiod_edge_vs_random": min(edges) if edges else None,
                "walk_forward_net": r["net"]}

    # ---- verdict (binding) ----
    passing = []
    for key, e in results.items():
        ok = (e["holdout_events"] and e["holdout_events"] >= 100
              and e["strategy_net_cagr_approx"] is not None and e["buyhold_cagr"] is not None
              and e["strategy_net_cagr_approx"] >= e["buyhold_cagr"] + 1.0
              and e["min_subperiod_edge_vs_random"] is not None and e["min_subperiod_edge_vs_random"] > 0
              and e["strategy_net_per_trade"] is not None and e["random_net_per_trade"] is not None
              and e["strategy_net_per_trade"] > e["random_net_per_trade"])
        if ok:
            passing.append(key)
    verdict = "ADOPT" if passing else "KILLED"

    # lookahead check sample (10 events)
    audit = [{"symbol": e["symbol"], "signal_date": e["signal_date"], "entry_date": e["entry_date"],
              "entry_after": e["entry_date"] > e["signal_date"]} for e in (events_A[:5] + events_B[:5])]

    art.update({
        "computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "phase2_funnel": funnel, "universe_symbols": len(panel),
        "results": {k: {kk: vv for kk, vv in v.items() if kk != "walk_forward_net"} for k, v in results.items()},
        "walk_forward_by_key": {k: v["walk_forward_net"] for k, v in results.items()},
        "verdict": verdict, "adopt": passing, "multiple_testing": bh_note(4),
        "lookahead_audit_sample": audit,
        "verdict_detail": ("" if passing else "No (signal,holding) meets all binding criteria on the "
                           "survivorship-OPTIMISTIC holdout. See results for net-vs-BH and net-vs-random."),
    })
    if write:
        write_json(output_path("delivery_micro_test.json", "reports"), art)
    if own:
        con.close()
    return art


if __name__ == "__main__":
    out = build(write=True)
    print("verdict:", out["verdict"], "| prereg", out["prereg_hash"])
    c = out["phase1_coverage"]
    print("coverage:", c["overall_coverage_pct"], "% overall,", c["usable_symbols"], "usable syms, gate", c["gate_70pct_and_300syms"])
    if "results" in out:
        print("funnel:", out["phase2_funnel"])
        for k, e in out["results"].items():
            print(f"  {k}: ind_ev={e['independent_events']} ho={e['holdout_events']} "
                  f"net/trade={e['strategy_net_per_trade']} rand={e['random_net_per_trade']} "
                  f"net_cagr={e['strategy_net_cagr_approx']} bh={e['buyhold_cagr']} rand_dcount={e['random_count_delta']}")
