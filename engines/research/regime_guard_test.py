"""
B3 — COMPOSITE REGIME-FILTER drawdown guard test (uses the P0.2 harness). Tests a 4-indicator
RED/GREEN filter used ONLY to cut the CORE INDEX sleeve to 50% in stress, AFTER Indian costs+taxes.
Same tax/cost drag that KILLED B1 (vol targeting) applies here. Research-only (Rule #57).

INDICATORS (DECLARED UPFRONT — multiple-testing lock, NO post-hoc additions):
  (1) trend  : NIFTY50 close below its 200DMA            -> stressed
  (2) FII    : 63d net cumulative flow negative           -> stressed   [DATA GAP: research.db has only
               7 FII rows -> NOT reconstructable over 20y -> treated NEUTRAL historically, documented]
  (3) VIX    : India VIX above a fixed 20 level           -> stressed
  (4) repo   : RBI repo rate RISING vs 6 months ago       -> stressed   [point-in-time RBI schedule]
COMPOSITE: RED if >= 2 of 4 stressed, else GREEN. RULE: RED -> index exposure 50% (rest liquid),
GREEN -> 100%. HYSTERESIS: the raw state must persist 21 sessions before the effective state switches
(churn limit). Ladder + global sleeves untouched.
COSTS/TAX (the real test): 0.66% round-trip/switch + STCG 20% on realised equity gains (conservative:
all short-term) + exit loads ~0 (>30d). GROSS and NET reported. Controls: 100% buy-hold + random-
switch matched to the guard's switch count. Data: NIFTY50 (INR, price PROXY not TRI) + midcap as a
LABELLED Nifty-Next-50 substitute (Next-50 TRI absent). Walk-forward: train/validate/untouched holdout.
"""
from __future__ import annotations

import os
import sys
import json
import bisect
import random
from datetime import datetime, date

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import research_db as rdb
from engines.research.edge_harness import prereg_hash, bh_note
from engines.research.vol_targeting_test import _metrics, buyhold   # reuse B1 metrics (DRY)

INDEX = "NIFTY50"
VIX = "INDIA_VIX"
ROBUSTNESS_INDEX = "NIFTY_MIDCAP"
COST_PCT = 0.66
STCG_PCT = 20.0
LIQUID_ANNUAL = 6.0
TRADING_DAYS = 252
SPLITS = (0.5, 0.25, 0.25)
SEED = 42
HYSTERESIS = 21
VIX_STRESS_LEVEL = 20.0
RED_EXPOSURE = 0.5
MA_WINDOW = 200

# pre-registered thresholds (binding, NET holdout, primary index)
MAXDD_MIN_REL_IMPROVE = 0.25
CAGR_MAX_COST = 0.5

# RBI repo rate schedule (effective_date, repo_pct) — public, point-in-time (approx. major turns).
REPO_SCHEDULE = [
    ("2007-01-01", 7.25), ("2008-06-24", 8.5), ("2008-10-20", 8.0), ("2008-12-08", 6.5),
    ("2009-04-21", 4.75), ("2010-03-19", 5.0), ("2010-07-27", 5.75), ("2011-05-03", 7.25),
    ("2011-10-25", 8.5), ("2012-04-17", 8.0), ("2013-01-29", 7.75), ("2013-09-20", 7.5),
    ("2014-01-28", 8.0), ("2015-01-15", 7.75), ("2015-09-29", 6.75), ("2016-04-05", 6.5),
    ("2016-10-04", 6.25), ("2017-08-02", 6.0), ("2018-06-06", 6.25), ("2018-08-01", 6.5),
    ("2019-02-07", 6.25), ("2019-08-07", 5.4), ("2019-10-04", 5.15), ("2020-03-27", 4.4),
    ("2020-05-22", 4.0), ("2022-05-04", 4.4), ("2022-08-05", 5.4), ("2022-12-07", 6.25),
    ("2023-02-08", 6.5), ("2025-02-07", 6.25), ("2025-04-09", 6.0),
]
_REPO_DATES = [d for d, _ in REPO_SCHEDULE]
_REPO_RATES = [r for _, r in REPO_SCHEDULE]


# ============================================================ indicators (pure, point-in-time)
def _repo_at(d: str) -> float:
    i = bisect.bisect_right(_REPO_DATES, d) - 1
    return _REPO_RATES[i] if i >= 0 else _REPO_RATES[0]


def _minus_180(d: str) -> str:
    try:
        return (date.fromisoformat(d[:10]).toordinal() - 180)
    except Exception:
        return None


def _repo_rising(d: str) -> bool:
    try:
        prior = date.fromordinal(date.fromisoformat(d[:10]).toordinal() - 180).isoformat()
        return _repo_at(d) > _repo_at(prior)
    except Exception:
        return False


def composite_states(dates, close, vix_map):
    """PURE: per-day RED/GREEN before hysteresis. FII is a documented gap -> neutral (never stressed)."""
    close = np.asarray(close, float)
    raw = []
    stressed_counts = {"trend": 0, "vix": 0, "repo": 0, "fii_neutral_gap": 0}
    for i, d in enumerate(dates):
        ma = float(np.mean(close[max(0, i - MA_WINDOW):i])) if i >= 1 else close[i]
        s_trend = close[i] < ma
        v = vix_map.get(d)
        s_vix = (v is not None and v > VIX_STRESS_LEVEL)
        s_repo = _repo_rising(d)
        s_fii = False                                        # DATA GAP -> neutral
        cnt = int(s_trend) + int(s_vix) + int(s_repo) + int(s_fii)
        stressed_counts["trend"] += int(s_trend); stressed_counts["vix"] += int(s_vix)
        stressed_counts["repo"] += int(s_repo)
        raw.append("RED" if cnt >= 2 else "GREEN")
    return raw, stressed_counts


def apply_hysteresis(raw, k=HYSTERESIS):
    """PURE: the effective state switches only after the raw state has persisted k sessions."""
    eff = raw[0]
    pending = raw[0]
    pend = 0
    out = []
    for r in raw:
        if r == eff:
            pending, pend = eff, 0
        else:
            if r == pending:
                pend += 1
            else:
                pending, pend = r, 1
            if pend >= k:
                eff, pend = pending, 0
        out.append(eff)
    return out


# ============================================================ regime backtest (pure, avg-cost STCG)
def regime_backtest(levels, dates, eff, net: bool) -> dict:
    lv = np.asarray(levels, float)
    n = len(lv)
    eq_ret = np.concatenate([[0.0], lv[1:] / lv[:-1] - 1])
    liq_daily = (1 + LIQUID_ANNUAL / 100.0) ** (1 / TRADING_DAYS) - 1
    exp0 = 1.0 if eff[0] == "GREEN" else RED_EXPOSURE
    E = exp0; B = exp0; L = 1.0 - exp0
    values = [1.0]; switches = 0; cost_paid = tax_paid = 0.0
    cur = eff[0]
    for i in range(1, n):
        E *= (1 + eq_ret[i]); L *= (1 + liq_daily)
        if eff[i] != cur:
            cur = eff[i]
            port = E + L
            target_E = (1.0 if cur == "GREEN" else RED_EXPOSURE) * port
            switches += 1
            if target_E < E:                                # SELL equity (enter RED)
                sell = E - target_E; frac = sell / E if E > 0 else 0.0
                gain = frac * (E - B); B *= (1 - frac); E -= sell; L += sell
                if net:
                    c = COST_PCT / 100 * sell; t = STCG_PCT / 100 * max(0.0, gain)
                    cost_paid += c; tax_paid += t; L -= (c + t)
            else:                                            # BUY equity (back to GREEN)
                buy = target_E - E; E += buy; B += buy; L -= buy
                if net:
                    c = COST_PCT / 100 * buy; cost_paid += c; L -= c
        values.append(E + L)
    return {"values": values, "switches": switches,
            "cost_drag_pct": round(cost_paid * 100, 3), "tax_drag_pct": round(tax_paid * 100, 3)}


def random_switch(levels, dates, n_switches, net: bool, seed=SEED) -> dict:
    """Random-switch control: flip 100%<->50% at n_switches random month-ends (matched count)."""
    lv = np.asarray(levels, float); n = len(lv)
    eq_ret = np.concatenate([[0.0], lv[1:] / lv[:-1] - 1])
    liq_daily = (1 + LIQUID_ANNUAL / 100.0) ** (1 / TRADING_DAYS) - 1
    month_ends = [i for i in range(1, n) if dates[i][:7] != dates[i - 1][:7]]
    rng = random.Random(seed); rng.shuffle(month_ends)
    flips = sorted(month_ends[:max(0, n_switches)])
    E = B = 1.0; L = 0.0; values = [1.0]; state = "GREEN"
    fset = set(flips)
    for i in range(1, n):
        E *= (1 + eq_ret[i]); L *= (1 + liq_daily)
        if i in fset:
            state = "RED" if state == "GREEN" else "GREEN"
            port = E + L; target_E = (1.0 if state == "GREEN" else RED_EXPOSURE) * port
            if target_E < E:
                sell = E - target_E; frac = sell / E if E > 0 else 0
                gain = frac * (E - B); B *= (1 - frac); E -= sell; L += sell
                if net:
                    L -= (COST_PCT / 100 * sell + STCG_PCT / 100 * max(0.0, gain))
            else:
                buy = target_E - E; E += buy; B += buy; L -= buy
                if net:
                    L -= COST_PCT / 100 * buy
        values.append(E + L)
    return {"values": values}


# ============================================================ walk-forward + verdict
def _windows(n):
    a, b = int(n * SPLITS[0]), int(n * (SPLITS[0] + SPLITS[1]))
    return {"train": (0, a), "validate": (a, b), "holdout": (b, n)}


def _cond(guard_net: dict, bh: dict) -> dict:
    dd_o, dd_b = guard_net.get("maxdd_pct"), bh.get("maxdd_pct")
    cg_o, cg_b = guard_net.get("cagr_pct"), bh.get("cagr_pct")
    dd_rel = ((abs(dd_b) - abs(dd_o)) / abs(dd_b)) if (dd_o is not None and dd_b) else None
    maxdd_ok = dd_rel is not None and dd_rel >= MAXDD_MIN_REL_IMPROVE
    cagr_cost = (cg_b - cg_o) if (cg_o is not None and cg_b is not None) else None
    cagr_ok = cagr_cost is not None and cagr_cost <= CAGR_MAX_COST
    return {"maxdd_rel_improve": round(dd_rel, 3) if dd_rel is not None else None, "maxdd_ok": bool(maxdd_ok),
            "cagr_cost_pct": round(cagr_cost, 2) if cagr_cost is not None else None, "cagr_ok": bool(cagr_ok)}


def _run_index(levels, dates, vix_map):
    n = len(levels)
    raw, scount = composite_states(dates, levels, vix_map)
    eff = apply_hysteresis(raw)
    gross = regime_backtest(levels, dates, eff, net=False)
    net = regime_backtest(levels, dates, eff, net=True)
    rnd = random_switch(levels, dates, net["switches"], net=True)
    bh = buyhold(levels)
    win = _windows(n)
    per_split = {}
    for sp, (a, b) in win.items():
        per_split[sp] = {"guard_gross": _metrics(gross["values"][a:b]), "guard_net": _metrics(net["values"][a:b]),
                         "buyhold": _metrics(bh[a:b]), "random_net": _metrics(rnd["values"][a:b])}
    full = {"guard_gross": _metrics(gross["values"]), "guard_net": _metrics(net["values"]),
            "buyhold": _metrics(bh), "random_net": _metrics(rnd["values"])}
    pct_red = round(100.0 * sum(1 for s in eff if s == "RED") / len(eff), 1)
    return {"n_days": n, "switches": net["switches"], "pct_time_RED": pct_red,
            "net_cost_drag_pct": net["cost_drag_pct"], "net_tax_drag_pct": net["tax_drag_pct"],
            "stressed_day_counts": scount, "splits": {k: list(v) for k, v in win.items()},
            "per_split": per_split, "full_period": full}


PREREG = {
    "stated_before_run": True,
    "indicators_declared": ["trend<200DMA", "FII 63d<0 (DATA GAP->neutral)", f"India VIX>{VIX_STRESS_LEVEL}",
                            "RBI repo rising vs 6m ago"],
    "composite": "RED if >=2 of 4 stressed; RED->50% index exposure, GREEN->100%; 21-session hysteresis",
    "adopt_conditions_net_holdout": {"maxdd": f">= {int(MAXDD_MIN_REL_IMPROVE*100)}% relative improvement",
                                     "cagr_cost": f"<= {CAGR_MAX_COST}%/yr vs buy-hold",
                                     "consistency": "direction consistent across train/validate/holdout"},
    "else": "KILLED -> the entire 'exit-on-macro-stress' class joins the DO-NOT-RETEST list",
    "multiple_testing": "4 indicators + 1 composite rule declared UPFRONT; NO post-hoc additions.",
    "controls": ["100% buy-hold", "random-switch matched count"],
    "costs": {"switch_roundtrip_pct": COST_PCT, "stcg_pct": STCG_PCT},
}


def build(write: bool = True) -> dict:
    con = rdb.connect()
    idx = rdb.get_index_series(con, INDEX)
    vix = rdb.get_index_series(con, VIX)
    robu = rdb.get_index_series(con, ROBUSTNESS_INDEX)
    gaps = rdb.list_gaps(con)
    con.close()
    ph = prereg_hash(PREREG); locked = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    vix_map = dict(zip(vix["dates"], vix["level"]))
    # align index to the common window where VIX exists
    pairs = sorted((d, l) for d, l in zip(idx["dates"], idx["level"]) if d in vix_map)
    dates = [p[0] for p in pairs]; lev = [p[1] for p in pairs]
    primary = _run_index(lev, dates, vix_map) if len(lev) >= 800 else {"error": "insufficient history"}

    robustness = {}
    if len(robu["level"]) >= 800:
        rpairs = sorted((d, l) for d, l in zip(robu["dates"], robu["level"]) if d in vix_map)
        if len(rpairs) >= 800:
            robustness = _run_index([p[1] for p in rpairs], [p[0] for p in rpairs], vix_map)

    conds, adopt = {}, True
    if "per_split" in primary:
        for sp in ("train", "validate", "holdout"):
            ps = primary["per_split"][sp]
            conds[sp] = _cond(ps["guard_net"], ps["buyhold"])
        h = conds["holdout"]
        # direction consistent = the guard reduces maxDD (dd improvement >=0) across ALL splits
        consistent = all((conds[sp]["maxdd_rel_improve"] or -1) >= 0 for sp in conds)
        adopt = bool(h["maxdd_ok"] and h["cagr_ok"] and consistent)
        conds["consistency_across_subperiods"] = consistent
    else:
        adopt = False
    verdict = "ADOPT (pending a manual check + Rule #57 gate)" if adopt else "KILLED"
    computed = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    do_not_retest = None
    if not adopt:
        do_not_retest = {
            "class": "exit-on-macro-stress (any market/macro-signal that cuts core equity in stress)",
            "status": "DO-NOT-RETEST",
            "why": "KILLED after costs+taxes here; the same tax/cost drag killed B1 (vol targeting). The core "
                   "stays 100% invested; only per-holding thesis breaks (exit_framework) or the forward-test "
                   "gate change anything (Rule #57). Macro stress is not a core-sell signal.",
            "citations": ["outputs/reports/vol_targeting_test.json (B1 kill)",
                          "outputs/reports/regime_guard_test.json (this artifact, B3 kill)"],
        }

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/regime_guard_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/regime_guard_test.py"}

    out = {
        "_meta": meta, "test_name": "B3_regime_guard", "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": PREREG, "prereg_hash": ph, "prereg_locked_at": locked, "computed_at": computed,
        "applies_to": "core INDEX sleeve only (drawdown guard) — ladder/global untouched",
        "data": {"index": INDEX, "vix": VIX, "robustness_index": ROBUSTNESS_INDEX,
                 "robustness_note": "Nifty Next-50 TRI absent; midcap as labelled substitute",
                 "fii_gap": "research.db has only 7 FII rows -> FII 63d NOT reconstructable over 20y -> treated "
                            "NEUTRAL (never stressed); the composite effectively ran on trend+VIX+repo",
                 "tri_caveat": "price-return proxies, not TRI (recorded gap)", "gaps": gaps},
        "primary": primary, "robustness": robustness,
        "verdict_conditions_holdout_net": conds, "multiple_testing": bh_note(1),
        "verdict": verdict, "do_not_retest": do_not_retest,
        "deployment_note": "Research-only (Rule #57). Even an ADOPT waits for a manual check + the paper-gate.",
        "summary": _summary(primary, conds, verdict, do_not_retest),
    }
    if write:
        write_json(output_path("regime_guard_test.json", "reports"), out)
    return out


def _summary(primary, conds, verdict, dnr):
    if "per_split" not in primary:
        return f"{verdict}: {primary.get('error')}"
    h = primary["per_split"]["holdout"]; fp = primary["full_period"]
    ch = conds.get("holdout", {})
    s = (f"B3 {verdict} (NET holdout). Guard RED {primary['pct_time_RED']}% of days, {primary['switches']} switches "
         f"(tax-drag {primary['net_tax_drag_pct']}% + cost {primary['net_cost_drag_pct']}%). HOLDOUT: net CAGR "
         f"{h['guard_net']['cagr_pct']}% vs BH {h['buyhold']['cagr_pct']}% (cost {ch.get('cagr_cost_pct')}pp, need "
         f"<={CAGR_MAX_COST}); maxDD {h['guard_net']['maxdd_pct']}% vs {h['buyhold']['maxdd_pct']}% "
         f"({ch.get('maxdd_rel_improve')} rel, need >={MAXDD_MIN_REL_IMPROVE}). FULL: net CAGR {fp['guard_net']['cagr_pct']}% "
         f"vs BH {fp['buyhold']['cagr_pct']}%, maxDD {fp['guard_net']['maxdd_pct']}% vs {fp['buyhold']['maxdd_pct']}%.")
    if dnr:
        s += " -> 'exit-on-macro-stress' class = DO-NOT-RETEST (cites B1 + B3)."
    return s + " FII data-gap -> neutral. Research-only (Rule #57)."


if __name__ == "__main__":
    o = build()
    print(o["summary"])
    if "per_split" in o["primary"]:
        p = o["primary"]
        for sp in ("train", "validate", "holdout"):
            g, b = p["per_split"][sp]["guard_net"], p["per_split"][sp]["buyhold"]
            print(f"  {sp:9s} net CAGR {g['cagr_pct']} vs BH {b['cagr_pct']} | maxDD {g['maxdd_pct']} vs {b['maxdd_pct']}")
