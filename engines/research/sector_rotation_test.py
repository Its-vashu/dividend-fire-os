"""
P1.5 — SECTOR ROTATION (monthly momentum) via the P0.2 harness.

Pre-registered (FDR lock; ONLY these 2 lookbacks): each month rank the NSE sector indices by trailing
126- or 252-session return, hold the TOP-2 equal weight, rebalance ONLY on a top-2 rank change. Costs
0.66%/switched position + STCG 20% (<12m; monthly holds are always short-term). Long-only, BOUNDS.

Data: research.db index_tri sector levels (yfinance NSE sector PRICE indices — is_tri=0 PROXY, a
recorded gap: true TRI would ADD dividend yield to every sector ~equally, so it barely moves the
cross-sectional RANK the signal uses). Benchmark = NIFTY50 buy-hold. Backtest through the P0.2 harness
(each monthly hold of a top-2 sector = an event; feasible-window exact-matched random-entry control,
per fix 0.5b) PLUS an index-level rotation-portfolio equity for the finite CAGR/maxDD (slot/2 style).

Rule #57 research-only. Rule #65 measured. Rule #66 no proxy fabrication (price-index proxy declared).
Network-free (reads research.db). Rule #67 reads artifacts.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone, date

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note, define_test, run_test

LOOKBACKS = [126, 252]
TOP_N = 2
COST = 0.66
TAX = {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 252}
SECTORS = ["NIFTY_IT", "NIFTY_BANK", "NIFTY_AUTO", "NIFTY_FMCG", "NIFTY_PHARMA", "NIFTY_METAL",
           "NIFTY_ENERGY", "NIFTY_REALTY", "NIFTY_PSUBANK", "NIFTY_INFRA", "NIFTY_MEDIA"]


def _prereg():
    return {
        "stated_before_run": True,
        "signal": "monthly: rank sector indices by trailing-L return, hold TOP-2 equal weight, "
                  "rebalance ONLY on a top-2 rank change",
        "lookbacks_sessions": LOOKBACKS, "top_n": TOP_N,
        "costs_pct": COST, "tax": TAX, "long_only": True, "survivorship": "BOUNDS",
        "benchmark": "NIFTY50 buy-hold", "controls": ["buy-hold Nifty TRI", "random-sector matched switches"],
        "family_size": 2,
        "criteria": [{"desc": "holdout net CAGR >= buy-hold + 1.0%/yr"},
                     {"desc": "finite maxDD <= 1.2x buy-hold (index-level)"},
                     {"desc": "consistent net edge across sub-periods"}],
        "decision": "ADOPT a lookback only if ALL criteria pass on the holdout. Else KILLED -> sector-"
                    "rotation folklore closed citing switching-class economics (B1/B3).",
    }


# ============================================================ data gate
def coverage_gate(con, min_years=10, min_sectors=8):
    rows = con.execute("SELECT index_name, COUNT(*), MIN(date), MAX(date) FROM index_tri "
                       "WHERE index_name IN (%s) GROUP BY index_name" % ",".join("?" * len(SECTORS)),
                       SECTORS).fetchall()
    cov = {}
    for nm, cnt, mn, mx in rows:
        yrs = int(mx[:4]) - int(mn[:4])
        cov[nm] = {"rows": cnt, "start": mn, "end": mx, "years": yrs}
    usable = [nm for nm, v in cov.items() if v["years"] >= min_years]
    return {"per_sector": cov, "usable_sectors": len(usable), "usable_list": usable,
            "gate_8x10": len(usable) >= min_sectors, "min_years": min_years}


def _load(con):
    """{sector: {dates:[], level:[]}} on the COMMON date window where ALL sectors exist (PIT-safe rank)."""
    series = {}
    for s in SECTORS:
        d = con.execute("SELECT date, level FROM index_tri WHERE index_name=? ORDER BY date", (s,)).fetchall()
        series[s] = {dt: lv for dt, lv in d}
    common = sorted(set.intersection(*[set(v) for v in series.values()]))
    nifty = dict(con.execute("SELECT date, level FROM index_tri WHERE index_name='NIFTY50' ORDER BY date"))
    return series, common, nifty


# ============================================================ rotation backtest (index-level, finite)
def _month_starts(dates):
    out = []
    prev = None
    for i, d in enumerate(dates):
        ym = d[:7]
        if ym != prev:
            out.append(i); prev = ym
    return out


def rotation_equity(series, common, lookback, cost, tax, lo=0.0, hi=1.0, rng_seed=None):
    """Top-2 momentum rotation daily equity over [lo,hi) of `common`. If rng_seed is set, pick 2
    RANDOM sectors each month (matched switch structure) instead of top-2. Returns dict with
    cagr_pct, maxdd_pct (FINITE), n_switches, n_months. Net of cost + STCG when tax given. PURE."""
    import random as _r
    n = len(common)
    s, e = int(n * lo), int(n * hi)
    idx = list(range(max(lookback, s), e))
    if len(idx) < 60:
        return {"cagr_pct": None, "maxdd_pct": None, "n_switches": 0, "n_months": 0}
    lv = {sec: np.array([series[sec][d] for d in common]) for sec in series}
    ms = [t for t in _month_starts(common) if idx[0] <= t <= idx[-1]]
    rng = _r.Random(rng_seed) if rng_seed is not None else None
    eq = 1.0; curve = []
    held = {}       # sector -> entry_level (0.5 weight each)
    switches = 0
    secs = list(series.keys())
    mi = 0
    for k, t in enumerate(idx):
        # rebalance on a month-start
        if mi < len(ms) and t == ms[mi]:
            if rng is not None:
                top = rng.sample(secs, TOP_N)
            else:
                rets = {sec: (lv[sec][t] / lv[sec][t - lookback] - 1.0) for sec in secs}
                top = sorted(rets, key=lambda x: -rets[x])[:TOP_N]
            new = set(top)
            old = set(held)
            if new != old:
                # exits: cost + STCG on positive gain (0.5 weight each)
                for sec in old - new:
                    gain = lv[sec][t] / held[sec] - 1.0
                    eq *= (1 - 0.5 * cost / 100.0)
                    if tax and gain > 0:
                        eq *= (1 - 0.5 * gain * tax["stcg_pct"] / 100.0)
                for sec in new - old:
                    eq *= (1 - 0.5 * cost / 100.0)      # entry cost
                if old:
                    switches += 1
                held = {sec: lv[sec][t] for sec in top}
            mi += 1
        # daily MTM (equal weight of the 2 held)
        if held and t > idx[0]:
            r = np.mean([lv[sec][t] / lv[sec][t - 1] - 1.0 for sec in held])
            eq *= (1 + r)
        curve.append(eq)
    curve = np.array(curve)
    peak = np.maximum.accumulate(curve)
    maxdd = float(((curve - peak) / peak).min() * 100)
    yrs = max((date.fromisoformat(common[idx[-1]]) - date.fromisoformat(common[idx[0]])).days / 365.0, 0.5)
    cagr = (float(curve[-1]) ** (1 / yrs) - 1) * 100
    return {"cagr_pct": round(cagr, 2), "maxdd_pct": round(maxdd, 2), "n_switches": switches,
            "n_months": len(ms), "n_days": len(curve)}


def nifty_buyhold(nifty, common, lo, hi):
    idx = [common[i] for i in range(int(len(common) * lo), int(len(common) * hi)) if common[i] in nifty]
    lv = [nifty[d] for d in idx]
    if len(lv) < 60:
        return {"cagr_pct": None, "maxdd_pct": None}
    arr = np.array(lv); peak = np.maximum.accumulate(arr)
    maxdd = float(((arr - peak) / peak).min() * 100)
    yrs = max((date.fromisoformat(idx[-1]) - date.fromisoformat(idx[0])).days / 365.0, 0.5)
    return {"cagr_pct": round((float(arr[-1] / arr[0]) ** (1 / yrs) - 1) * 100, 2), "maxdd_pct": round(maxdd, 2)}


# ============================================================ harness event run (per-hold + random)
def _harness_events(series, common, lookback, seed=42):
    """Each monthly top-2 hold = a 21-session event on that sector's panel -> harness trade mode with
    the 0.5b feasible-window exact-matched random-entry control. Returns the walk_forward block."""
    lv = {sec: np.array([series[sec][d] for d in common]) for sec in series}
    ms = _month_starts(common)
    entries = {sec: [] for sec in series}
    for t in ms:
        if t < lookback:
            continue
        rets = {sec: (lv[sec][t] / lv[sec][t - lookback] - 1.0) for sec in series}
        for sec in sorted(rets, key=lambda x: -rets[x])[:TOP_N]:
            entries[sec].append(t)
    panel = {sec: {"close": lv[sec].tolist(), "high": (lv[sec] * 1.001).tolist()} for sec in series}
    spec = define_test(f"rot_{lookback}", universe=list(series.keys()), entry_rule=None,
                       exit_rule={"target_pct": 99999.0}, holding=21, costs=COST, tax=TAX,
                       mode="trade", entry_rule_name="sector_rotation_hold")
    out = run_test(spec, _prereg(), panel=panel, event_entries={k: v for k, v in entries.items() if v},
                   family_size=2, write=False, seed=seed)
    return out["walk_forward"]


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
        meta = meta_block("research", "engines/research/sector_rotation_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/sector_rotation_test.py"}
    art = {"_meta": meta, "test_name": "sector_rotation", "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "prereg": prereg, "prereg_hash": ph, "prereg_locked_at": locked_at,
           "phase_b1_coverage": cov, "survivorship": {"mode": "BOUNDS",
           "note": "sector indices are current NSE definitions (constituents change over time) -> BOUNDS; "
                   "levels are PRICE proxies (is_tri=0), a recorded gap."},
           "rules": ["#57", "#65", "#66", "#67"]}
    if not cov["gate_8x10"]:
        art.update({"computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "verdict": "DATA-INCOMPLETE",
                    "verdict_detail": f"sector coverage gate FAILED: {cov['usable_sectors']} sectors "
                                      "with >=10yr (need >=8)."})
        if write:
            write_json(output_path("sector_rotation_test.json", "reports"), art)
        if own:
            con.close()
        return art

    series, common, nifty = _load(con)
    results = {}
    for L in LOOKBACKS:
        # holdout = last 25% of the common window; train/validate the rest (sub-period consistency)
        splits = {"train": (0.0, 0.5), "validate": (0.5, 0.75), "holdout": (0.75, 1.0)}
        by_split = {}
        for sp, (lo, hi) in splits.items():
            strat = rotation_equity(series, common, L, COST, TAX, lo, hi)
            strat_g = rotation_equity(series, common, L, 0.0, None, lo, hi)
            rnd = rotation_equity(series, common, L, COST, TAX, lo, hi, rng_seed=1000 + L + int(lo * 100))
            bh = nifty_buyhold(nifty, common, lo, hi)
            by_split[sp] = {"net": strat, "gross": strat_g, "random_sector": rnd, "nifty_bh": bh}
        harness = _harness_events(series, common, L)
        results[str(L)] = {"by_split": by_split, "harness_walk_forward": harness}

    # ---- verdict per lookback (binding) ----
    verdict = "KILLED"; passing = []
    for L, r in results.items():
        ho = r["by_split"]["holdout"]
        s, bh, rnd = ho["net"], ho["nifty_bh"], ho["random_sector"]
        edges = []
        for sp in ["train", "validate", "holdout"]:
            ss = r["by_split"][sp]["net"]["cagr_pct"]; bb = r["by_split"][sp]["nifty_bh"]["cagr_pct"]
            if ss is not None and bb is not None:
                edges.append(round(ss - bb, 2))
        ok = (s["cagr_pct"] is not None and bh["cagr_pct"] is not None
              and s["cagr_pct"] >= bh["cagr_pct"] + 1.0
              and s["maxdd_pct"] is not None and s["maxdd_pct"] > -100.0
              and bh["maxdd_pct"] is not None and s["maxdd_pct"] >= 1.2 * bh["maxdd_pct"]   # DD magnitude <=1.2x (both negative)
              and edges and min(edges) > 0)
        r["holdout_summary"] = {"net_cagr": s["cagr_pct"], "nifty_bh_cagr": bh["cagr_pct"],
                                "net_maxdd": s["maxdd_pct"], "nifty_bh_maxdd": bh["maxdd_pct"],
                                "random_sector_cagr": rnd["cagr_pct"],
                                "cagr_delta_vs_bh": (round(s["cagr_pct"] - bh["cagr_pct"], 2)
                                                     if s["cagr_pct"] is not None and bh["cagr_pct"] is not None else None),
                                "cagr_delta_vs_random": (round(s["cagr_pct"] - rnd["cagr_pct"], 2)
                                                         if s["cagr_pct"] is not None and rnd["cagr_pct"] is not None else None),
                                "min_subperiod_edge_vs_bh": min(edges) if edges else None,
                                "passes": bool(ok)}
        if ok:
            passing.append(L)
    if passing:
        verdict = "ADOPT"

    art.update({
        "computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "common_window": [common[0], common[-1]], "n_sectors": len(series),
        "results": results, "verdict": verdict, "adopt_lookbacks": passing,
        "multiple_testing": bh_note(2),
        "verdict_detail": ("" if passing else "No lookback beats Nifty buy-hold by +1%/yr net with "
                           "finite DD <=1.2x and sub-period consistency."),
        "sector_rotation_folklore": ("OPEN" if passing else
                                     "CLOSED — sector-rotation momentum folklore does not survive net of "
                                     "switching costs+STCG vs buy-hold; consistent with switching-class "
                                     "economics (B1 vol-targeting + B3 regime-guard both KILLED on the "
                                     "same cost drag)."),
    })
    if write:
        write_json(output_path("sector_rotation_test.json", "reports"), art)
    if own:
        con.close()
    return art


if __name__ == "__main__":
    out = build(write=True)
    print("verdict:", out["verdict"], "| prereg", out["prereg_hash"], "| gate", out["phase_b1_coverage"]["gate_8x10"],
          "usable", out["phase_b1_coverage"]["usable_sectors"])
    if "results" in out:
        print("common window:", out["common_window"])
        for L, r in out["results"].items():
            h = r["holdout_summary"]
            print(f"  L={L}: net_cagr={h['net_cagr']} nifty_bh={h['nifty_bh_cagr']} dVsBH={h['cagr_delta_vs_bh']} "
                  f"dVsRand={h['cagr_delta_vs_random']} netDD={h['net_maxdd']} bhDD={h['nifty_bh_maxdd']} "
                  f"minSubEdge={h['min_subperiod_edge_vs_bh']} pass={h['passes']}")
        print("folklore:", out["sector_rotation_folklore"][:60])
