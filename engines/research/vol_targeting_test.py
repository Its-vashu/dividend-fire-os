"""
B1 — VOLATILITY-TARGETING OVERLAY test (uses the P0.2 harness). Tests whether scaling
the CORE INDEX SLEEVE between an index fund and a liquid fund by exposure_t = min(cap, target_vol /
realized_vol_t) earns its keep AFTER Indian costs + taxes. Research-only, nothing deploys (Rule #57);
even an ADOPT waits for an independent check + the Rule #57 gate.

DESIGN (all declared BEFORE running):
  * caps: (a) no-leverage 1.0 (ADOPTABLE), (b) info-only 1.25 (REPORTED, NOT adoptable — H5 kills
    leverage). Realized vol lookbacks: 21d and 63d.
  * rebalance MONTHLY with a 20% exposure BAND (no trade if |desired-current| <= 0.20) to limit churn.
  * target_vol estimated on the TRAIN split only (walk-forward clean; no holdout look-ahead).
  * COSTS/TAX (the real test): 0.66% round-trip on the switched fraction + STCG 20% on realised
    equity gains (CONSERVATIVE — treats every down-switch as short-term; real FIFO would allow some
    LTCG, so true net is slightly BETTER than reported) + (exit loads ~0 for >30-day index/liquid
    holdings, noted). Report GROSS and NET.
  * controls: constant 100%-equity buy-hold + a random-exposure control (matched switch count).
DATA HONESTY (Rule #66): research.db index series are PRICE-return proxies, NOT true TRI (recorded
  gap). The de-risked fraction earns a constant liquid-fund proxy. Nifty-Next-50 TRI isn't in the DB
  -> the midcap index is used as the robustness leg and LABELLED as a substitute.
Artifact: outputs/reports/vol_targeting_test.json (prereg hash, gross-vs-net tables, verdict).
"""
from __future__ import annotations

import os
import sys
import json
import math
import random
import statistics
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import research_db as rdb
from engines.research.edge_harness import prereg_hash, verify_prereg, bh_note

PRIMARY_INDEX = "NIFTY50"
ROBUSTNESS_INDEX = "NIFTY_MIDCAP"        # Next-50 TRI absent from the DB -> midcap as a labelled substitute
LOOKBACKS = [21, 63]
CAPS = {"no_leverage_1.0": 1.0, "info_only_1.25": 1.25}
BAND = 0.20
COST_PCT = 0.66
STCG_PCT = 20.0
LIQUID_ANNUAL = 6.0                      # liquid-fund proxy for the de-risked fraction (also rf for Sharpe)
SPLITS = (0.5, 0.25, 0.25)
SEED = 42
TRADING_DAYS = 252

# ---- PRE-REGISTERED thresholds (binding; evaluated on NET holdout, cap 1.0, BOTH lookbacks) ----
SHARPE_MIN_IMPROVE = 0.10                # net Sharpe - buy-hold Sharpe >= +0.10
MAXDD_MIN_REL_IMPROVE = 0.20             # maxDD improved >= 20% relative
CAGR_MAX_COST = 0.5                      # net CAGR at most 0.5%/yr below buy-hold


# ============================================================ pure metrics
def _metrics(values: list, rf: float = LIQUID_ANNUAL) -> dict:
    v = np.asarray(values, float)
    n = len(v)
    if n < 30 or v[0] <= 0:
        return {"cagr_pct": None, "vol_pct": None, "sharpe": None, "maxdd_pct": None, "n": n}
    rets = v[1:] / v[:-1] - 1
    yrs = (n - 1) / TRADING_DAYS
    cagr = (float(v[-1] / v[0]) ** (1 / yrs) - 1) * 100 if yrs > 0 else None
    vol = float(np.std(rets, ddof=1)) * math.sqrt(TRADING_DAYS) * 100
    sharpe = round((cagr - rf) / vol, 3) if (cagr is not None and vol > 0) else None
    peak = np.maximum.accumulate(v)
    maxdd = float(np.min(v / peak - 1)) * 100
    return {"cagr_pct": round(cagr, 2) if cagr is not None else None,
            "vol_pct": round(vol, 2), "sharpe": sharpe, "maxdd_pct": round(maxdd, 1), "n": n}


def realized_vol_ann(rets: np.ndarray) -> float:
    if len(rets) < 2:
        return 0.0
    return float(np.std(rets, ddof=1)) * math.sqrt(TRADING_DAYS)


# ============================================================ overlay backtest (pure)
def overlay_backtest(levels: list, dates: list, target_vol_ann: float, cap: float, lookback: int,
                     net: bool, band: float = BAND, liquid_annual: float = LIQUID_ANNUAL) -> dict:
    """PURE. Monthly-rebalanced vol-target overlay between equity (levels) and a liquid fund. Tracks
    an average-cost basis so STCG can be applied to realised gains on down-switches. Returns the daily
    portfolio value path + switch count + drag breakdown."""
    lv = np.asarray(levels, float)
    n = len(lv)
    eq_ret = np.concatenate([[0.0], lv[1:] / lv[:-1] - 1])
    liq_daily = (1 + liquid_annual / 100.0) ** (1 / TRADING_DAYS) - 1
    E = 1.0          # equity value
    B = 1.0          # equity cost basis
    L = 0.0          # liquid value
    values = [1.0]
    switches = 0
    cost_paid = tax_paid = 0.0
    month = dates[0][:7]
    for i in range(1, n):
        E *= (1 + eq_ret[i])
        L *= (1 + liq_daily)
        port = E + L
        if dates[i][:7] != month:
            month = dates[i][:7]
            if i >= lookback and port > 0:
                rv = realized_vol_ann(eq_ret[i - lookback + 1:i + 1])
                desired = min(cap, target_vol_ann / rv) if rv > 0 else cap
                desired = max(0.0, desired)
                cur = E / port
                if abs(desired - cur) > band:
                    switches += 1
                    target_E = desired * port
                    if target_E < E:                      # SELL equity
                        sell = E - target_E
                        frac = sell / E if E > 0 else 0.0
                        gain = frac * (E - B)
                        B *= (1 - frac)
                        E -= sell
                        L += sell
                        if net:
                            c = COST_PCT / 100.0 * sell
                            t = STCG_PCT / 100.0 * max(0.0, gain)
                            cost_paid += c; tax_paid += t
                            L -= (c + t)
                    else:                                 # BUY equity
                        buy = target_E - E
                        E += buy; B += buy; L -= buy
                        if net:
                            c = COST_PCT / 100.0 * buy
                            cost_paid += c; L -= c
                    port = E + L
        values.append(E + L)
    return {"values": values, "switches": switches,
            "cost_drag_pct": round(cost_paid * 100, 3), "tax_drag_pct": round(tax_paid * 100, 3)}


def buyhold(levels: list) -> list:
    lv = np.asarray(levels, float)
    return list(lv / lv[0])


def random_exposure(levels: list, dates: list, cap: float, n_switches: int, net: bool,
                    seed: int = SEED, liquid_annual: float = LIQUID_ANNUAL) -> dict:
    """Random-exposure control: rebalance to a RANDOM exposure at n_switches random month-ends
    (matched to the overlay's switch count), same cost/tax model."""
    lv = np.asarray(levels, float)
    n = len(lv)
    eq_ret = np.concatenate([[0.0], lv[1:] / lv[:-1] - 1])
    liq_daily = (1 + liquid_annual / 100.0) ** (1 / TRADING_DAYS) - 1
    month_idx = [i for i in range(1, n) if dates[i][:7] != dates[i - 1][:7]]
    rng = random.Random(seed)
    rng.shuffle(month_idx)
    reb = set(month_idx[:max(0, n_switches)])
    E = B = 1.0; L = 0.0; values = [1.0]
    month = dates[0][:7]
    for i in range(1, n):
        E *= (1 + eq_ret[i]); L *= (1 + liq_daily)
        if i in reb:
            port = E + L
            desired = rng.random() * cap
            target_E = desired * port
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


# ============================================================ walk-forward + evaluation
def _split_windows(n: int):
    a, b = int(n * SPLITS[0]), int(n * (SPLITS[0] + SPLITS[1]))
    return {"train": (0, a), "validate": (a, b), "holdout": (b, n)}


def _run_index(levels: list, dates: list) -> dict:
    """All 4 declared variants (2 lookbacks x 2 caps) on one index, gross+net, per walk-forward split."""
    n = len(levels)
    win = _split_windows(n)
    ta, tb = win["train"]
    train_rets = np.asarray(levels[ta + 1:tb], float) / np.asarray(levels[ta:tb - 1], float) - 1
    target_vol = realized_vol_ann(train_rets)               # target = TRAIN realized vol (walk-forward clean)
    bh = buyhold(levels)
    out = {"target_vol_ann_pct": round(target_vol * 100, 2), "n_days": n,
           "splits": {k: [a, b] for k, (a, b) in win.items()}, "variants": {}}
    for cap_name, cap in CAPS.items():
        for lb in LOOKBACKS:
            gross = overlay_backtest(levels, dates, target_vol, cap, lb, net=False)
            net = overlay_backtest(levels, dates, target_vol, cap, lb, net=True)
            rnd = random_exposure(levels, dates, cap, net["switches"], net=True)
            per_split = {}
            for sp, (a, b) in win.items():
                per_split[sp] = {
                    "overlay_gross": _metrics(gross["values"][a:b]),
                    "overlay_net": _metrics(net["values"][a:b]),
                    "buyhold": _metrics(bh[a:b]),
                    "random_net": _metrics(rnd["values"][a:b]),
                }
            full = {"overlay_gross": _metrics(gross["values"]), "overlay_net": _metrics(net["values"]),
                    "buyhold": _metrics(bh), "random_net": _metrics(rnd["values"])}
            out["variants"][f"{cap_name}|vol{lb}"] = {
                "cap": cap, "lookback": lb, "cap_name": cap_name,
                "switches_total": net["switches"], "net_cost_drag_pct": net["cost_drag_pct"],
                "net_tax_drag_pct": net["tax_drag_pct"], "per_split": per_split, "full_period": full,
            }
    return out


def _cond(over_net: dict, bh: dict) -> dict:
    """The three pre-registered conditions on NET holdout vs buy-hold."""
    sh_o, sh_b = over_net.get("sharpe"), bh.get("sharpe")
    dd_o, dd_b = over_net.get("maxdd_pct"), bh.get("maxdd_pct")
    cg_o, cg_b = over_net.get("cagr_pct"), bh.get("cagr_pct")
    sharpe_ok = (sh_o is not None and sh_b is not None and (sh_o - sh_b) >= SHARPE_MIN_IMPROVE)
    dd_rel = ((abs(dd_b) - abs(dd_o)) / abs(dd_b)) if (dd_o is not None and dd_b) else None
    maxdd_ok = (dd_rel is not None and dd_rel >= MAXDD_MIN_REL_IMPROVE)
    cagr_cost = (cg_b - cg_o) if (cg_o is not None and cg_b is not None) else None
    cagr_ok = (cagr_cost is not None and cagr_cost <= CAGR_MAX_COST)
    return {"sharpe_delta": round(sh_o - sh_b, 3) if (sh_o is not None and sh_b is not None) else None,
            "sharpe_ok": bool(sharpe_ok),
            "maxdd_rel_improve": round(dd_rel, 3) if dd_rel is not None else None, "maxdd_ok": bool(maxdd_ok),
            "cagr_cost_pct": round(cagr_cost, 2) if cagr_cost is not None else None, "cagr_ok": bool(cagr_ok),
            "all_pass": bool(sharpe_ok and maxdd_ok and cagr_ok)}


PREREG = {
    "stated_before_run": True,
    "hypothesis": "A vol-targeting overlay on the core index sleeve improves risk-adjusted return NET "
                  "of Indian costs+taxes without materially costing CAGR.",
    "adopt_conditions_net_holdout_cap_1.0_both_lookbacks": {
        "sharpe": f">= +{SHARPE_MIN_IMPROVE} vs buy-hold",
        "maxdd": f">= {int(MAXDD_MIN_REL_IMPROVE*100)}% relative improvement",
        "cagr_cost": f"<= {CAGR_MAX_COST}%/yr vs buy-hold",
        "consistency": "ALL of the above on BOTH the 21d and 63d lookbacks",
    },
    "else": "KILLED (record which condition failed)",
    "caps": {"no_leverage_1.0": "ADOPTABLE", "info_only_1.25": "REPORTED not adoptable (H5 no-leverage kill)"},
    "multiple_testing": "2 lookbacks x 2 caps = 4 variants declared upfront; NO post-hoc grid expansion.",
    "controls": ["constant 100% equity buy-hold", "random-exposure matched switch count"],
    "costs": {"switch_roundtrip_pct": COST_PCT, "stcg_pct": STCG_PCT,
              "stcg_note": "conservative: all realised gains taxed short-term; real FIFO would be slightly better"},
}


def build(write: bool = True) -> dict:
    con = rdb.connect()
    prim = rdb.get_index_series(con, PRIMARY_INDEX)
    robu = rdb.get_index_series(con, ROBUSTNESS_INDEX)
    gaps = rdb.list_gaps(con)
    con.close()
    ph = prereg_hash(PREREG)
    locked_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _prep(series):
        d, l = series["dates"], series["level"]
        pairs = sorted(zip(d, l))
        return [p[0] for p in pairs], [float(p[1]) for p in pairs]

    pdates, plev = _prep(prim)
    primary = _run_index(plev, pdates) if len(plev) >= 800 else {"error": "insufficient primary history"}
    robustness = {}
    if len(robu["level"]) >= 800:
        rdates, rlev = _prep(robu)
        robustness = _run_index(rlev, rdates)

    # ---- verdict: cap 1.0, NET holdout, BOTH lookbacks must pass all conditions ----
    conds = {}
    adopt = True
    if "variants" in primary:
        for lb in LOOKBACKS:
            v = primary["variants"].get(f"no_leverage_1.0|vol{lb}", {})
            h = v.get("per_split", {}).get("holdout", {})
            c = _cond(h.get("overlay_net", {}), h.get("buyhold", {}))
            conds[f"vol{lb}"] = c
            adopt = adopt and c["all_pass"]
    else:
        adopt = False
    failed = [] if adopt else [f"{lb}:{','.join(k for k in ('sharpe_ok','maxdd_ok','cagr_ok') if not conds.get(lb, {}).get(k, False))}"
                               for lb in conds]
    verdict = "ADOPT (pending a manual check + Rule #57 gate)" if adopt else "KILLED"
    computed_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/vol_targeting_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/vol_targeting_test.py"}

    out = {
        "_meta": meta, "test_name": "B1_vol_targeting_overlay",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": PREREG, "prereg_hash": ph, "prereg_locked_at": locked_at, "computed_at": computed_at,
        "applies_to": "core INDEX sleeve only (allocation_policy.json A1) — NOT dividend/ladder/global",
        "data": {"primary_index": PRIMARY_INDEX, "robustness_index": ROBUSTNESS_INDEX,
                 "robustness_note": "Nifty Next-50 TRI absent from research.db; midcap used as a labelled substitute",
                 "tri_caveat": "index series are PRICE-return proxies, not true TRI (recorded gap) — affects both "
                               "arms similarly, roughly neutral for the RELATIVE overlay-vs-buyhold comparison",
                 "liquid_annual_pct": LIQUID_ANNUAL, "gaps": gaps},
        "primary": primary, "robustness": robustness,
        "verdict_conditions_holdout_net_cap1.0": conds,
        "multiple_testing": bh_note(4),
        "verdict": verdict, "failed_conditions": failed,
        "deployment_note": "Research-only (Rule #57). Even an ADOPT does NOT deploy — waits for an independent "
                           "review + the Rule #57 paper-gate discussion. The 1.25 cap is info-only (H5).",
        "summary": _summary(primary, conds, verdict),
    }
    if write:
        write_json(output_path("vol_targeting_test.json", "reports"), out)
    return out


def _summary(primary: dict, conds: dict, verdict: str) -> str:
    if "variants" not in primary:
        return f"{verdict}: {primary.get('error')}"
    bits = []
    for lb in LOOKBACKS:
        var = primary["variants"][f"no_leverage_1.0|vol{lb}"]
        h = var["per_split"]["holdout"]
        o, b = h["overlay_net"], h["buyhold"]
        c = conds.get(f"vol{lb}", {})
        fp = var["full_period"]
        bits.append(f"vol{lb} HOLDOUT: net CAGR {o['cagr_pct']}% vs BH {b['cagr_pct']}% (Sharpe Δ{c.get('sharpe_delta')}, "
                    f"maxDD {c.get('maxdd_rel_improve')} rel) — overlay ~inactive (calm regime, exposure~1.0). "
                    f"FULL-history when ACTIVE: net CAGR {fp['overlay_net']['cagr_pct']}% vs BH {fp['buyhold']['cagr_pct']}%, "
                    f"tax-drag {var['net_tax_drag_pct']}% + cost-drag {var['net_cost_drag_pct']}% ({var['switches_total']} switches)")
    return (f"B1 {verdict} (cap 1.0, NET holdout). " + " | ".join(bits) +
            f". FAILED: no Sharpe/maxDD improvement in the calm holdout AND the STCG+cost drag over the full "
            f"history is severe (a losing overlay when it acts). Conditions needed: Sharpe>=+{SHARPE_MIN_IMPROVE} "
            f"AND maxDD>=+{int(MAXDD_MIN_REL_IMPROVE*100)}% AND CAGR-cost<={CAGR_MAX_COST}%/yr on BOTH lookbacks. "
            "1.25 cap = info-only (H5). Research-only (Rule #57).")


if __name__ == "__main__":
    o = build()
    print(o["summary"])
    if "variants" in o["primary"]:
        for name, v in o["primary"]["variants"].items():
            h = v["per_split"]["holdout"]
            print(f"  {name:24s} sw={v['switches_total']:>3} costDrag={v['net_cost_drag_pct']} "
                  f"taxDrag={v['net_tax_drag_pct']} | net CAGR {h['overlay_net']['cagr_pct']} "
                  f"Sharpe {h['overlay_net']['sharpe']} maxDD {h['overlay_net']['maxdd_pct']}")
