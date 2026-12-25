"""
GOAL TIMELINE ENGINE (GTE) — the canonical years-to-goal RECALCULATOR (P0.1, 02-Jul-2026).

WHAT THIS IS (and is NOT):
  * A deterministic + Monte-Carlo RECALCULATION engine. Given the LIVE corpus, the LIVE
    contribution plan, and explicit RETURN / YIELD assumptions, it computes how long the
    Rs 50,000/mo (real) income goal takes, what monthly contribution each horizon needs,
    where new flows are best allocated for terminal INCOME, and whether the "25k ladder
    fund" is a credible path. Every number is recomputed each run — there is NO fixed
    "goal takes N years" statement anywhere (Rule #65: measure, never predict).
  * It is NOT a prediction, NOT alpha, NOT a trade signal. Returns/yields are ASSUMPTIONS
    (return bands 4/6/8% REAL) or MEASURED (asset-class + dip-hold artifacts); the target
    Rs 50k/mo is in TODAY'S value, so — because we work entirely in REAL (net-of-inflation)
    terms — nothing is inflated. Change an assumption and the answer changes. That is the point.

CANONICAL (Rule #67): this is THE writer of `years_to_goal_p50`. The old goal_velocity.json
`years_to_goal` (a straight-line extrapolation of PAST blended pace to Rs 25k) is a DIFFERENT,
derived metric and is marked as such in the registry — no duplicate truth.

HONEST GROUNDING (Rule #65 + the "dip-edge falsified" finding): the ladder/dip-hold edge is
DRIFT + survivorship (random entry beats dip), NOT repeatable alpha. So the allocation search
uses the ladder's HONEST return (market drift minus STCG/churn drag), and the ladder sub-report
PRE-REGISTERS a kill criterion before computing it.

Artifacts:
  outputs/reports/goal_timeline.json          (canonical; years_to_goal.p50 is the KPI)
  outputs/reports/goal_timeline_history.json  (append-only recalc trajectory)
Pure, offline, seed-deterministic (testable). Optional measured asset-class cache read if present.
"""
from __future__ import annotations

import os
import sys
import json
import random
import hashlib
from datetime import datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
# Reuse the ALREADY-TESTED pure planning math (no duplicate truth, Rule #67). These helpers are
# frame-agnostic (they take a plain annual_return_pct and never inflate), so they are safe to use
# in our REAL-terms frame. We do NOT reuse fire_projection.project() (that one inflates the target).
from engines.analysis.fire_projection import (
    deterministic_corpus, corpus_for_income, required_monthly_sip, _pctile,
    _current_corpus, _real_sip,
)

# --------------------------------------------------------------------- assumptions (all explicit)
TARGET_MONTHLY_REAL = 50000.0        # the mission goal, in TODAY'S value (real)
SECONDARY_TARGET_REAL = 25000.0      # the original goal, kept for continuity
REAL_RETURN_BANDS = (4.0, 6.0, 8.0)  # REAL (net-of-inflation) total-return ASSUMPTIONS
MID_RETURN = 6.0                     # headline real return
REAL_VOL_PCT = 15.0                  # assumed REAL annual vol (Monte-Carlo only) — ASSUMPTION
YIELD_BANDS = (3.3, 4.0, 5.0)        # sustainable distribution-yield architecture (H13)
MID_YIELD = 4.0                      # -> needed corpus ~Rs 1.5Cr (H13 honest floor 1.45-1.6Cr)
HORIZONS = (5, 7, 10, 15, 20, 25)    # constraint-map horizons (years)
COST_ROUNDTRIP_PCT = 0.66            # measured round-trip transaction cost
STCG_PCT = 20.0                      # short-term capital-gains tax (ladder churn is short-term)
N_SIMS = 10000                       # Monte-Carlo paths (spec: 10k)
SEED = 42
CAP_YEARS = 60                       # censor horizon for years-to-goal

# --- the "25k ladder fund" (opportunity-fund pot) sub-report ---
LADDER_FUND_START = 25000.0
LADDER_MILESTONES = (30000.0, 40000.0, 80000.0, 150000.0, 400000.0)
LADDER_MC_YEARS = (2, 5, 10, 20)
# reverse-CAGR reality-check references (annual, %). Medallion GROSS capped — its NET to LPs is
# far lower and it is closed; both are cited only as an unrepeatable upper bound.
REF_CAGRS = {"buffett_lifetime_pct": 20.0, "medallion_gross_capped_pct": 39.0}

# --- total-pot milestone dates (item 6) ---
POT_MILESTONES = (400000.0, 1000000.0, 2500000.0, 5000000.0, 10000000.0)  # 4L/10L/25L/50L/1Cr
SIP_SCENARIOS = (3000.0, 6000.0, 10000.0)   # example monthly amounts

ASSET_CACHE = os.path.join(_ROOT, "outputs", "reports", "asset_class_returns.json")


# ============================================================ PURE math (unit-testable)
def needed_corpus(target_monthly_real: float, yield_pct: float) -> float:
    """PURE: corpus whose distributions at `yield_pct` throw off `target_monthly_real`/month
    (today's value). Thin wrapper over the shared helper so the yield-band map is one call."""
    return corpus_for_income(target_monthly_real, yield_pct)


def _monthly_rate(annual_return_pct: float) -> float:
    return (1.0 + annual_return_pct / 100.0) ** (1.0 / 12.0) - 1.0


def years_to_reach(p0: float, monthly_contrib: float, growth_pct: float,
                   annual_return_pct: float, target_corpus: float, cap_years: int = CAP_YEARS):
    """PURE: fractional years for a monthly-contributed pot (contribution grows `growth_pct`/yr,
    stepped annually) at a CONSTANT `annual_return_pct` to first reach `target_corpus`. Monthly
    compounding for sub-year resolution. Returns None if not reached within cap_years."""
    if p0 >= target_corpus:
        return 0.0
    rm = _monthly_rate(annual_return_pct)
    g = growth_pct / 100.0
    corpus, contrib = float(p0), float(monthly_contrib)
    for m in range(1, int(cap_years * 12) + 1):
        corpus = corpus * (1.0 + rm) + contrib
        if corpus >= target_corpus:
            return round(m / 12.0, 2)
        if m % 12 == 0:
            contrib *= (1.0 + g)
    return None


def mc_years_to_goal(p0: float, monthly_contrib: float, growth_pct: float, mean_real: float,
                     vol_pct: float, target_corpus: float, n_sims: int = N_SIMS,
                     seed: int = SEED, cap_years: int = CAP_YEARS) -> dict:
    """PURE + seed-deterministic: distribution of years-to-goal. Each year's REAL return is drawn
    Normal(mean, vol); the random ORDER captures sequence-of-return risk. Censored paths (never
    reach within cap) are set to cap_years so percentiles stay defined and honest."""
    rng = random.Random(seed)
    mu, sigma, g = mean_real / 100.0, vol_pct / 100.0, growth_pct / 100.0
    reach, reached = [], 0
    for _ in range(int(n_sims)):
        if p0 >= target_corpus:
            reach.append(0.0); reached += 1; continue
        corpus, sip_year, hit = float(p0), float(monthly_contrib) * 12.0, None
        for y in range(1, cap_years + 1):
            rr = max(rng.gauss(mu, sigma), -0.60)   # floor a single year at -60%
            newc = corpus * (1.0 + rr) + sip_year * (1.0 + rr / 2.0)
            if newc >= target_corpus:
                frac = (target_corpus - corpus) / (newc - corpus) if newc > corpus else 1.0
                hit = (y - 1) + max(0.0, min(1.0, frac))
                break
            corpus = newc
            sip_year *= (1.0 + g)
        if hit is not None:
            reach.append(round(hit, 2)); reached += 1
        else:
            reach.append(float(cap_years))
    reach.sort()
    return {
        "p10": _pctile(reach, 10), "p50": _pctile(reach, 50), "p90": _pctile(reach, 90),
        "pct_paths_reached": round(100.0 * reached / n_sims, 1),
        "cap_years": cap_years, "n_sims": n_sims,
    }


def constraint_map(needed: float, p0: float, growth_pct: float = 0.0,
                   horizons=HORIZONS, return_bands=REAL_RETURN_BANDS) -> dict:
    """PURE: required FLAT monthly contribution to reach `needed` by each horizon at each REAL
    return band. growth_pct default 0 = a fixed monthly figure (matches the 'Rs X fixed forever'
    frame), so the numbers are directly comparable across cells. Flags infeasible cells."""
    cells = {}
    for y in horizons:
        row = {}
        for r in return_bands:
            req = required_monthly_sip(needed, p0, growth_pct, r, y)
            infeasible = req is None or req >= 4_900_000.0   # near the solver cap => unreachable
            row[str(r)] = {"required_monthly": (None if infeasible else round(req)),
                           "infeasible": bool(infeasible)}
        cells[str(y)] = row
    return cells


def reverse_cagr(start: float, end: float, years: float) -> float:
    """PURE: constant annual growth (%) that turns `start` into `end` over `years`."""
    if start <= 0 or years <= 0:
        return float("inf")
    return round(((end / start) ** (1.0 / years) - 1.0) * 100.0, 1)


def mc_terminal(p0: float, mean_real: float, vol_pct: float, years: int,
                n_sims: int = N_SIMS, seed: int = SEED) -> list:
    """PURE + seed-deterministic: sorted terminal values of a lump `p0` (no contributions —
    the ladder fund is a fixed pot) after `years` of Normal(mean,vol) REAL returns."""
    rng = random.Random(seed)
    mu, sigma = mean_real / 100.0, vol_pct / 100.0
    out = []
    for _ in range(int(n_sims)):
        c = float(p0)
        for _y in range(int(years)):
            c *= (1.0 + max(rng.gauss(mu, sigma), -0.60))
        out.append(c)
    out.sort()
    return out


def prob_at_least(sorted_vals: list, threshold: float) -> float:
    if not sorted_vals:
        return 0.0
    return round(100.0 * sum(1 for v in sorted_vals if v >= threshold) / len(sorted_vals), 1)


# ============================================================ ladder params (measured, from OOS)
def ladder_params_from_oos() -> dict:
    """Derive the ladder sleeve's return from the measured dip-hold file (dip_hold_oos.json,
    target 3%, RECENT half = the conservative, honest number). Exposes BOTH the naive annualised
    ceiling (the tempting overfit figure) AND the honest return actually used (drift minus STCG
    drag) — because random-entry beats dip (edge = drift, not repeatable alpha; Rule #65)."""
    per_trade_net, avg_days, src = 0.856, 11.0, "fallback_default"
    try:
        d = json.load(open(os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json"),
                           encoding="utf-8"))
        row = next((r for r in d.get("results", []) if abs(float(r.get("target_pct", 0)) - 3.0) < 0.01),
                   None) or (d.get("results") or [None])[0]
        if row:
            half = row.get("second_half") or row.get("full") or {}
            per_trade_net = float(half.get("net_pct_per_trade", per_trade_net))
            avg_days = float(half.get("avg_days_to_resolve", avg_days)) or avg_days
            src = "dip_hold_oos.json (target 3%, recent half)"
    except Exception:
        pass
    cycles = 252.0 / avg_days if avg_days > 0 else 23.0   # trading-day cycles per year
    naive_pretax = ((1.0 + per_trade_net / 100.0) ** cycles - 1.0) * 100.0
    per_cycle_after_tax = per_trade_net * (1.0 - STCG_PCT / 100.0)
    naive_aftertax = ((1.0 + per_cycle_after_tax / 100.0) ** cycles - 1.0) * 100.0
    # HONEST: the edge is drift, so forward expected return ~ market real return; churn only ADDS
    # a tax drag (all gains realised short-term at 20% vs deferred). So honest = MID minus STCG drag.
    honest_real = round(MID_RETURN * (1.0 - STCG_PCT / 100.0), 2)   # 6% * 0.8 = 4.8%
    return {
        "per_trade_net_pct": round(per_trade_net, 3), "avg_days_to_resolve": avg_days,
        "cycles_per_year": round(cycles, 1),
        "naive_annualized_pretax_pct": round(naive_pretax, 1),
        "naive_annualized_aftertax_pct": round(naive_aftertax, 1),
        "honest_real_return_pct": honest_real,
        "source": src,
        "caveat": ("naive_* annualise a per-trade net as if a fresh winning dip is always available "
                   "and repeatable — it is NOT (random entry beats dip; edge = drift + survivorship, "
                   "Rule #65). Ranking + the ladder sub-report use honest_real_return_pct (market "
                   "drift minus STCG churn drag), never the naive figure."),
    }


# ============================================================ sleeves (measured, not assumed)
def sleeve_params(ladder_honest_real: float) -> dict:
    """Flow-destination sleeves with REAL return + terminal distribution YIELD. index/dividend/
    ladder are core; global_us/gold/silver are the diversifiers — grounded in
    MEASURED long-run history (or a measured cache if present), each with an explicit `basis` and
    premium-trap flag. All figures REAL, today's value."""
    s = {
        "index":    {"real_return": MID_RETURN, "yield": 1.5, "premium_trap": False,
                     "basis": "assumption (mid real band); broad Nifty index fund, buy-and-hold (LTCG)"},
        "dividend": {"real_return": 5.0, "yield": MID_YIELD, "premium_trap": False,
                     "basis": "assumption; diversified high-yield / dividend-grower equity, buy-and-hold"},
        "ladder":   {"real_return": ladder_honest_real, "yield": 1.5, "premium_trap": False,
                     "basis": "derived from dip_hold_oos.json (drift minus STCG churn drag) — NOT alpha (Rule #65)"},
        "global_us": {"real_return": 8.0, "yield": 0.6, "premium_trap": True,
                      "basis": "historical_measured (Nasdaq100 in INR ~ high real; CAPPED to top band "
                               "for recency + currency risk)",
                      "note": "Nasdaq 100 ETFs in India often trade above their net asset value; index "
                              "funds and funds of funds are issued at NAV. The return used here is "
                              "capped below the past one (recency and currency risk)."},
        "gold":     {"real_return": 2.5, "yield": 0.0, "premium_trap": False,
                     "basis": "historical_measured (gold long-run real ~1-3%); inflation/crisis hedge, no yield"},
        "silver":   {"real_return": 1.0, "yield": 0.0, "premium_trap": False,
                     "basis": "historical_measured (silver long-run real ~0-2%, high vol); no yield"},
    }
    # Overlay a MEASURED cache if a fetcher has produced one (keeps build() offline-safe).
    try:
        if os.path.exists(ASSET_CACHE):
            cache = json.load(open(ASSET_CACHE, encoding="utf-8")).get("sleeves", {})
            for k, v in cache.items():
                if k in s and isinstance(v, dict):
                    for fld in ("real_return", "yield", "premium_trap"):
                        if fld in v:
                            s[k][fld] = v[fld]
                    s[k]["basis"] = v.get("basis", s[k]["basis"]) + " [measured-cache]"
    except Exception:
        pass
    return s


def allocation_search(monthly_flow: float, growth_pct: float, horizon: int, sleeves: dict,
                      conversion_yield_pct: float = MID_YIELD) -> dict:
    """PURE grid search: split the monthly FLOW across sleeves and rank by TERMINAL income AFTER
    CONVERSION (H3 frame). Income is needed only AT the goal, so we ACCUMULATE for total return and
    convert the WHOLE terminal pot into the ~4% H13 blended income architecture in the final 2-3
    years — i.e. terminal_income_after_conversion = terminal_wealth x conversion_yield / 12. Ranking
    a sleeve by its OWN trailing yield held through accumulation double-frames the problem, so that
    figure is kept only as a secondary `income_if_never_converted` diagnostic. Each sleeve compounds
    separately (flow-only, p0=0). global_us/gold/silver constrained to {0,10,25}%; index/dividend/
    ladder fill the remainder in 10% steps."""
    disc = (0.0, 0.10, 0.25)
    cy = conversion_yield_pct / 100.0 / 12.0

    def terminals(weights: dict):
        wealth = income_own = 0.0
        for name, w in weights.items():
            if w <= 0:
                continue
            sp = sleeves[name]
            c = deterministic_corpus(0.0, monthly_flow * w, growth_pct, sp["real_return"], horizon)
            wealth += c
            income_own += c * (sp["yield"] / 100.0) / 12.0   # secondary diagnostic only
        income_conv = wealth * cy                            # PRIMARY: convert the whole pot at goal
        return round(wealth), round(income_conv), round(income_own)

    results = []
    for gw in disc:
        for goldw in disc:
            for silverw in disc:
                div_total = gw + goldw + silverw
                if div_total > 1.0 + 1e-9:
                    continue
                rem = round(1.0 - div_total, 4)
                # split the remainder across the 3 core sleeves in 0.1 steps
                steps = int(round(rem * 10))
                for i in range(steps + 1):
                    for j in range(steps - i + 1):
                        wi, wd = i / 10.0, j / 10.0
                        wl = round(rem - wi - wd, 4)
                        if wl < -1e-9:
                            continue
                        weights = {"index": round(wi, 4), "dividend": round(wd, 4),
                                   "ladder": round(max(0.0, wl), 4),
                                   "global_us": gw, "gold": goldw, "silver": silverw}
                        wealth, income_conv, income_own = terminals(weights)
                        results.append({"weights": weights, "terminal_wealth": wealth,
                                        "terminal_monthly_income": income_conv,          # after conversion
                                        "income_if_never_converted": income_own})        # diagnostic

    # income-after-conversion is monotone in terminal wealth, so this ranking is now growth-first
    by_income = sorted(results, key=lambda r: r["terminal_monthly_income"], reverse=True)
    by_wealth = sorted(results, key=lambda r: r["terminal_wealth"], reverse=True)
    premium_traps = [{"sleeve": k, "why": v.get("note", "premium/roll risk")}
                     for k, v in sleeves.items() if v.get("premium_trap")]
    best = by_income[0]
    w = best["weights"]
    growth_pct_alloc = int(round((w["index"] + w["global_us"]) * 100))
    return {
        "objective_primary": ("terminal income AFTER conversion = terminal wealth x "
                              f"{conversion_yield_pct}% H13 blended conversion yield / 12 (income is "
                              "needed only AT goal; accumulate total-return, convert in the final 2-3 "
                              "years — H3). Monotone in terminal wealth, so growth-first."),
        "secondary_objective": ("income_if_never_converted = each sleeve held at its OWN trailing yield "
                                "through accumulation — a DIAGNOSTIC only, not the plan (double-frames the goal)."),
        "conversion_yield_pct": conversion_yield_pct,
        "horizon_years": horizon, "monthly_flow": round(monthly_flow, 2), "growth_pct": growth_pct,
        "sleeves": sleeves,
        "top_by_income": by_income[:5],
        "top_by_wealth": by_wealth[:5],
        "best_income_split": best,
        "premium_traps": premium_traps,
        "verdict": (
            "Frame used here (H3): income is needed only at the goal, so the pot grows for total return "
            "first and is converted to the ~"
            f"{conversion_yield_pct}% H13 income architecture in the final 2-3 years. The best split in the model is "
            f"therefore GROWTH-heavy (~{growth_pct_alloc}% index+global-US), ladder "
            f"{int(w['ladder']*100)}% (dominated after STCG+churn drag — edge = drift, Rule #65). "
            "Global/US is modelled through an index fund, because ETFs can trade above their NAV; gold/silver are hedges "
            "(zero yield). The old 'hold dividend yield through accumulation' figure is kept only as the "
            "income_if_never_converted diagnostic."
        ),
    }


# ============================================================ item 6 — milestone dates
def milestone_dates(p0: float, scenarios: dict, milestones=POT_MILESTONES,
                    real_return_pct: float = MID_RETURN, today: "datetime|None" = None) -> dict:
    """Projected DATES the TOTAL pot crosses each milestone, at current inputs + SIP scenarios.
    Deterministic mid-return path (recomputed every run — no fixed date is ever hard-stated)."""
    today = today or datetime.now()
    out = {}
    for name, sc in scenarios.items():
        rows = []
        for mstone in milestones:
            yrs = years_to_reach(p0, sc["monthly"], sc.get("stepup_pct", 0.0), real_return_pct, mstone)
            if yrs is None:
                rows.append({"milestone": mstone, "years": None, "date": None, "beyond_cap": True})
            else:
                d = today + timedelta(days=round(yrs * 365.25))
                rows.append({"milestone": mstone, "years": yrs, "date": d.strftime("%Y-%m")})
        out[name] = rows
    return out


# ============================================================ item 4 — ladder sub-report
PREREGISTERED = {
    "id": "ladder_kill_criterion",
    "stated_before_run": True,
    "hypothesis": ("If P(the Rs 25,000 ladder fund >= Rs 4,00,000 by year 10) < 10%, then the ladder "
                   "fund is NOT a credible path to the Rs 50k/mo goal (ladder != plan); the plan must "
                   "be SIP + income growth."),
    "threshold_pct": 10.0,
}


def ladder_subreport(ladder: dict) -> dict:
    """Can the Rs 25k ladder pot become the goal? MC the fixed pot under the HONEST ladder return
    (primary) AND an OPTIMISTIC ceiling (naive annualised) — both must clear the pre-registered
    10% bar or the ladder is ruled out — plus the reverse-required CAGR vs Buffett/Medallion."""
    honest_mean = ladder["honest_real_return_pct"]
    opt_mean = ladder["naive_annualized_aftertax_pct"]
    honest_vol, opt_vol = REAL_VOL_PCT, 25.0

    def probs(mean, vol):
        band = {}
        for y in LADDER_MC_YEARS:
            terms = mc_terminal(LADDER_FUND_START, mean, vol, y)
            band[str(y)] = {str(int(m)): prob_at_least(terms, m) for m in LADDER_MILESTONES}
        return band

    honest_band, opt_band = probs(honest_mean, honest_vol), probs(opt_mean, opt_vol)
    p_4L_10y_honest = honest_band["10"][str(int(400000))]
    p_4L_10y_opt = opt_band["10"][str(int(400000))]
    rev = {
        "25k_to_4L_in_5y_pct": reverse_cagr(LADDER_FUND_START, 400000.0, 5),
        "25k_to_4L_in_10y_pct": reverse_cagr(LADDER_FUND_START, 400000.0, 10),
        "25k_to_4L_in_20y_pct": reverse_cagr(LADDER_FUND_START, 400000.0, 20),
    }
    ladder_is_plan = p_4L_10y_honest >= PREREGISTERED["threshold_pct"]
    return {
        "fund_start": LADDER_FUND_START,
        "preregistered": PREREGISTERED,
        "milestone_probabilities": {
            "honest": {"mean_real_pct": honest_mean, "vol_pct": honest_vol, "bands": honest_band},
            "optimistic_ceiling": {"mean_real_pct": round(opt_mean, 1), "vol_pct": opt_vol,
                                   "bands": opt_band,
                                   "note": "the naive/overfit case — shown only to prove even the "
                                           "fantasy fails the 4L-by-10y bar"},
        },
        "reverse_required_cagr": rev,
        "references": REF_CAGRS,
        "kill_criterion_result": {
            "P_4L_by_yr10_honest_pct": p_4L_10y_honest,
            "P_4L_by_yr10_optimistic_pct": p_4L_10y_opt,
            "threshold_pct": PREREGISTERED["threshold_pct"],
            "ladder_is_plan": bool(ladder_is_plan),
        },
        "verdict": (
            f"25k->4L needs {rev['25k_to_4L_in_5y_pct']}%/yr over 5y (above even Medallion "
            f"{REF_CAGRS['medallion_gross_capped_pct']}% -> impossible), {rev['25k_to_4L_in_10y_pct']}%/yr "
            f"over 10y (>> Buffett {REF_CAGRS['buffett_lifetime_pct']}%), and only "
            f"{rev['25k_to_4L_in_20y_pct']}%/yr over 20y (market-real -> the only honest path). "
            f"P(4L by yr10) = {p_4L_10y_honest}% honest / {p_4L_10y_opt}% even optimistic — "
            f"{'BELOW' if not ladder_is_plan else 'ABOVE'} the pre-registered 10% bar => "
            f"ladder is {'NOT the plan; SIP + income is' if not ladder_is_plan else 'plausibly part of the plan'}."
        ),
    }


# ============================================================ adopted policy reflection (A1)
def adopted_allocation(p0: float, sip: float, step: float, needed: float) -> dict:
    """Read the locked allocation_policy.json (if present) and reflect the ADOPTED split + its
    years-to-goal at the adopted blended real return. Advisory reflection only — the canonical
    years_to_goal.p50 stays the generic mid-band. Returns a 'no_policy_yet' status if unwritten."""
    path = os.path.join(_ROOT, "outputs", "reports", "allocation_policy.json")
    if not os.path.exists(path):
        return {"status": "no_policy_yet", "note": "run engines/allocation/allocation_policy.py to lock A1"}
    try:
        pol = json.load(open(path, encoding="utf-8"))
        ar = pol.get("acceptance_result", {})
        adopt = ar.get("adopt")
        split = ar.get("new_split") if adopt else ar.get("current_split")
        br = ar.get("new_blended_real_return_pct") if adopt else ar.get("current_blended_real_return_pct")
        det = years_to_reach(p0, sip, step, br, needed) if br else None
        mc = mc_years_to_goal(p0, sip, step, br, REAL_VOL_PCT, needed) if br else {}
        return {"status": pol.get("status"), "policy_id": pol.get("policy_id"),
                "adopted_split": split, "blended_real_return_pct": br,
                "years_to_goal_at_adopted": {"deterministic_years": det, "p10": mc.get("p10"),
                                             "p50": mc.get("p50"), "p90": mc.get("p90")},
                "source": "outputs/reports/allocation_policy.json",
                "note": "years-to-goal at the ADOPTED blended real return; canonical p50 stays generic mid-band (Rule #67)."}
    except Exception as e:
        return {"status": "policy_unreadable", "error": str(e)}


# ============================================================ risk-band reference (B2, read-only)
def risk_dd_bands_ref():
    return _risk_dd_bands()


def _risk_dd_bands() -> dict:
    """READ-ONLY reference to B2's measured drawdown bands (risk_budget_policy.json is the canonical
    writer — Rule #67, no duplicate). Surfaces that the MC P10/P90 timeline already contains crash
    years, so a crash is inside the plan, not a surprise."""
    path = os.path.join(_ROOT, "outputs", "reports", "risk_budget_policy.json")
    if not os.path.exists(path):
        return {"status": "no_risk_bands_yet", "note": "run engines/research/risk_budget_policy.py"}
    try:
        rb = json.load(open(path, encoding="utf-8"))
        b = rb.get("expected_drawdown_bands", {})
        return {"status": "referenced", "source": "outputs/reports/risk_budget_policy.json (canonical writer)",
                "annual_max_dd_P50_pct": b.get("annual_max_dd_P50_pct"),
                "annual_max_dd_P90_pct": b.get("annual_max_dd_P90_pct"),
                "annual_max_dd_P95_pct": b.get("annual_max_dd_P95_pct"),
                "overall_worst_dd_pct": b.get("overall_worst_dd_pct"),
                "note": "the MC P10/P90 years-to-goal already price sequence-of-return risk (vol + -60% floor); "
                        "these measured crash DDs are inside the timeline band, not a surprise (verify, don't duplicate)."}
    except Exception as e:
        return {"status": "risk_bands_unreadable", "error": str(e)}


# ============================================================ inputs hash + recalc history
def inputs_hash(payload: dict) -> str:
    """Short stable hash of the KEY inputs so the recalc trajectory shows WHEN inputs changed."""
    key = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _append_history(record: dict) -> None:
    path = str(output_path("goal_timeline_history.json", "reports"))
    hist = {"recalcs": []}
    if os.path.exists(path):
        try:
            hist = json.load(open(path, encoding="utf-8")) or hist
        except Exception:
            hist = {"recalcs": []}
    recalcs = hist.get("recalcs") or []
    recalcs.append(record)
    hist["recalcs"] = recalcs[-500:]   # keep the last 500 recalcs
    try:
        from shared.canonical import meta_block
        hist["_meta"] = meta_block("historical", "engines/analysis/goal_timeline.py",
                                   canonical_source="goal_timeline.json")
    except Exception:
        hist["_meta"] = {"artifact_type": "historical", "generated_by": "engines/analysis/goal_timeline.py"}
    write_json(path, hist)


# ============================================================ YEARS LEDGER (Rs 25,000/mo)
# WHY THIS LIVES HERE (Rule #67): goal_timeline is ALREADY the registered canonical writer of
# years-to-goal. A second module computing years would be exactly the divergence Rule #67 exists
# to stop, so the phone/Telegram "What Buys Me Years" ledger is computed here and merely COPIED
# by engines/advisor/answer_pack.py.
#
# It answers a DIFFERENT question from the block above: Rs 25,000/mo (the owner's stated goal,
# dividend_roadmap.target_monthly) at a 3.5% withdrawal rate, with the SIP FLAT in
# real terms. The existing Rs 50,000 / 4%-yield / step-up block is untouched -- two targets, two
# distinctly-named KPIs, one writer.
#
# EVERY constant below is an ASSUMPTION, not a measurement, and each is printed into the row's
# detail[] so no number that reaches the phone is un-sourced (Rule #1).
# ---------------------------------------------------------------------------------------------
# THE STATED GOAL + THE WITHDRAWAL-RATE BAND
#
# The published figure answers the stated goal (Rs 25,000/mo, not the Rs 50,000 stretch), at a
# 3.0-3.5% withdrawal rate (the Indian evidence, not 4%), with no SIP step-up by default (a
# step-up is a CAREER assumption). Each choice makes the answer WORSE, and more honest.
# ---------------------------------------------------------------------------------------------
STATED_GOAL_FALLBACK = 25000.0   # used ONLY if the canonical field is unreadable, and said so

# The withdrawal rate is published as a BAND, never as one confident number. 3.5% is the PLAN
# (the top of the researched range); 3.0% is the safe end; 4.0% is kept solely so the old
# assumption stays visible and comparable rather than quietly disappearing.
SWR_BANDS_PCT = (3.0, 3.5, 4.0)
SWR_PLAN_PCT = 3.5
SWR_SOURCE = {
    "title": "Balancing Acts: Safe Withdrawal Rates in the Indian Context",
    "authors": "Rajan Raju, Ravi Saraogi",
    "ref": "SSRN 4697720 (doi 10.2139/ssrn.4697720), 17-Jan-2024",
    "award": "1st Prize, 1st International Research Conference on Pension (IRCP 2025), New Delhi",
    "finding": ("The often cited 4% rule is not appropriate in India's context; rather a range "
                "between 3.0% and 3.5% is more appropriate."),
    "confirmed_by": ("Rajan Raju, 'Safe Withdrawal Rates in India: Balancing Portfolio "
                     "Sustainability and Flexibility (1992-2024)', SSRN 5114252, 28-Jan-2025 — "
                     "same 3.0-3.5% conclusion; failure risk rises sharply above ~3.75%, and "
                     "moderate 20-50% equity allocations sustain the highest SWRs."),
    "verified": ("28-Aug-2026, two independent sources agreeing. HONEST LIMIT: SSRN returns "
                 "HTTP 403 to automated fetches, so the abstract text was read via search "
                 "results and the 2025 follow-up, NOT from the PDF itself (Rule #1/#66)."),
    "why_it_matters": ("A withdrawal rate is a DIVISOR: the needed corpus is target x 12 / SWR. "
                       "Assuming 4% instead of 3.5% understates the corpus by ~14%; assuming "
                       "6% understates it by ~42%. This is the single highest-leverage "
                       "assumption in the whole plan."),
    "not_a_forecast": ("A historical safe-withdrawal study is evidence about the PAST, not a "
                       "guarantee about retirement (Rule #65)."),
}

# Step-up: 0% REAL is the only defensible default. A rising REAL SIP is a bet that income
# rises faster than inflation, every year, for decades — that is a CAREER plan, and it must be
# labelled as one wherever it is used, never left to look like a neutral slider setting.
STEPUP_REAL_DEFAULT_PCT = 0.0
STEPUP_HORIZON_YEARS = 20

LEDGER_SWR_PCT = SWR_PLAN_PCT    # back-compat alias; the plan rate has one definition only
LEDGER_CAP_YEARS = 80            # censor horizon for the ledger MC. NOT 60: at this contribution a
                                 # 60y cap censors p90 exactly AT the cap, which would publish the cap
                                 # as if it were a percentile. 80 lets p90 be a real number.
INCOME_BUMP_RS = 5000.0          # ASSUMPTION: extra monthly income
REINVEST_SHARE = 0.60            # ASSUMPTION: share of the bump actually invested
JOB_SALARY_RS = 35000.0          # ASSUMPTION: salary after one job change
JOB_SIP_RS = 15000.0             # ASSUMPTION: the SIP paired with that salary.
                                 # NOTE: income_lever_engine.sip_from_income(35000) returns
                                 # Rs 17,050 (a bigger saving). The lower figure is used here and
                                 # the difference is stated in the row's detail[].
EDGE_TRADES_PER_MONTH_BASIS = 21  # ASSUMPTION: trading sessions per month, used as
                                  # trades_per_month = BASIS / avg_days_to_resolve


def _half_up(x, nd=1):
    """PURE: round half AWAY FROM ZERO (Python's default is half-to-even, which renders
    -1.25 as -1.2 and would silently understate a ledger row by a tenth of a year)."""
    if x is None:
        return None
    from decimal import Decimal, ROUND_HALF_UP
    q = Decimal(1).scaleb(-nd)
    return float(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))


def _y(x):
    """PURE: a years value as a display string, 1 decimal (Rule #23)."""
    return "pata nahi" if x is None else f"{_half_up(x, 1):.1f}"


def canonical_target_monthly(root: str = None):
    """The owner's STATED monthly goal, READ from the canonical field — never a literal.

    dividend_roadmap.json:target_monthly is the registered canonical carrier of the goal
    figure. Hardcoding 25000 here would mean that changing the goal in one place silently
    left this engine answering the old one — which is exactly the Rule #67 divergence that
    let a Rs 50,000 target become the phone's headline in the first place.

    Returns (value, source_str). A missing/garbage artifact falls back to the
    stated goal and SAYS SO in the source string (Rule #1/#30 — never a silent default).
    """
    path = os.path.join(root or _ROOT, "outputs", "reports", "dividend_roadmap.json")
    try:
        with open(path, encoding="utf-8") as f:
            v = float((json.load(f) or {}).get("target_monthly"))
        if v > 0:
            return v, "outputs/reports/dividend_roadmap.json:target_monthly (canonical)"
    except Exception:
        pass
    return STATED_GOAL_FALLBACK, (
        f"FALLBACK Rs {STATED_GOAL_FALLBACK:,.0f}/mo (stated goal) — "
        "dividend_roadmap.json:target_monthly was missing or unreadable")


def swr_needed(target_monthly_real: float, swr_pct: float) -> float:
    """PURE: corpus whose `swr_pct` annual withdrawal funds `target_monthly_real`/mo, in
    TODAY'S rupees. The SWR is a divisor, so this is where a wrong rate does its damage."""
    return target_monthly_real * 12.0 / (swr_pct / 100.0)


def swr_band_table(target_monthly_real: float, bands=SWR_BANDS_PCT) -> dict:
    """PURE: needed corpus at each withdrawal rate in the band. Published as a BAND because
    one number would imply a precision the underlying research explicitly does not claim."""
    return {f"{b:.1f}": round(swr_needed(target_monthly_real, b)) for b in bands}


def naive_yield_gap(target_monthly_real: float, naive_pct: float = 6.0) -> dict:
    """PURE: what a naive 'corpus x 6%' shortcut claims, and by how much it understates.

    Older artifacts in this repo size retirement off a 6% distribution yield. Publishing the
    GAP (rather than quietly fixing it) is the point: the owner should see the size of the
    error in the plan, in rupees."""
    naive = swr_needed(target_monthly_real, naive_pct)
    return {
        "naive_pct": naive_pct,
        "naive_needed": round(naive),
        "understates_vs_plan": round(swr_needed(target_monthly_real, SWR_PLAN_PCT) - naive),
        "understates_vs_safest": round(swr_needed(target_monthly_real, min(SWR_BANDS_PCT)) - naive),
        "note": (f"A {naive_pct}% withdrawal assumption is above the researched 3.0-3.5% Indian "
                 "range; the shortfall below is how much corpus it fails to ask for."),
    }


def stepup_disclosure(sip_monthly: float, stepup_real_pct: float,
                      years: int = STEPUP_HORIZON_YEARS, infl_pct: float = None) -> dict:
    """PURE: what a SIP step-up actually DEMANDS, in both real and nominal rupees.

    A '10% step-up' reads like a harmless setting. In a REAL-terms model it means the SIP
    must out-run inflation by 10% every year for decades — nominally ~17%/yr — which is a
    statement about CAREER income, not about a savings app. Non-zero step-ups are therefore
    flagged, and the year-N nominal figure is printed so the assumption cannot hide inside
    a percentage sign.
    """
    if infl_pct is None:
        from engines.analysis.fire_projection import INFLATION_PCT
        infl_pct = INFLATION_PCT
    real_g = stepup_real_pct / 100.0
    nominal_g = (1.0 + real_g) * (1.0 + infl_pct / 100.0) - 1.0
    return {
        "stepup_real_pct": stepup_real_pct,
        "is_career_assumption": stepup_real_pct > 0.0,
        "assumed_inflation_pct": infl_pct,
        "nominal_stepup_pct": round(nominal_g * 100.0, 2),
        "horizon_years": years,
        "sip_real_at_horizon": round(sip_monthly * (1.0 + real_g) ** years, 2),
        "sip_nominal_at_horizon": round(sip_monthly * (1.0 + nominal_g) ** years, 2),
        "note": (
            f"ASSUMPTION, not a setting: {stepup_real_pct}%/yr REAL step-up on top of "
            f"{infl_pct}% assumed inflation = {round(nominal_g * 100.0, 2)}%/yr NOMINAL. "
            f"Rs {sip_monthly:,.0f}/mo today becomes "
            f"Rs {sip_monthly * (1.0 + nominal_g) ** years:,.0f}/mo nominal by year {years}. "
            "Whether that happens is a CAREER question (income), not a portfolio question."
            if stepup_real_pct > 0 else
            f"Flat in REAL terms (0% step-up) — the honest default. Even so the nominal SIP "
            f"must rise ~{infl_pct}%/yr to Rs {sip_monthly * (1.0 + nominal_g) ** years:,.0f}/mo "
            f"by year {years} just to keep the same purchasing power."),
    }


def running_sip(root: str = None):
    """The SIP actually DEBITING today, summed from assets.json (broker-sourced, Rule #66).

    A PAUSED SIP is not a contribution, so it is excluded from the total and reported
    separately — counting it would overstate the only lever that actually moves the goal.
    Returns (monthly, source_str, paused_extra).
    """
    path = os.path.join(root or _ROOT, "assets.json")
    try:
        with open(path, encoding="utf-8") as f:
            mf = (json.load(f) or {}).get("mf") or []
    except Exception:
        return None, "assets.json unreadable — running SIP unknown", 0.0
    total = sum(float(f.get("sip_amount") or 0) for f in mf)
    paused = sum(float(f.get("sip_amount_when_resumed") or 0)
                 for f in mf if f.get("sip_paused_until") and not float(f.get("sip_amount") or 0))
    return (round(total, 2),
            "assets.json mf[].sip_amount (broker-sourced; paused SIPs excluded)",
            round(paused, 2))


def ledger_needed_corpus(target_monthly_real: float = None,
                         swr_pct: float = None) -> float:
    """PURE: corpus that throws off `target_monthly_real`/mo at `swr_pct` withdrawal (today's value).
    Defaults resolve to the CANONICAL goal and the PLAN withdrawal rate, not to literals."""
    if target_monthly_real is None:
        target_monthly_real = canonical_target_monthly()[0]
    return swr_needed(target_monthly_real, swr_pct if swr_pct is not None else SWR_PLAN_PCT)


def edge_row_inputs(dip_oos: dict, capital: dict, verdict: dict) -> dict:
    """PURE: the measured-edge row's inputs + arithmetic, from OOS ARTIFACTS ONLY.

    Rs/month = opportunity-fund TARGET x net_pct_per_trade x (21 / avg_days_to_resolve)

    Deliberately does NOT read income_goal.json: its Rs 105/mo `trade_edge_per_month` is a
    HARDCODED constant inside a Jun-23 engine, in a months-stale artifact, on the 6%
    yield-on-cost frame this engine does not use. Every input here is a dated OOS field instead.

    Returns {} when the OOS artifact is missing/unusable -- the caller then emits a GAP row
    rather than a fabricated number (Rule #30).
    """
    rows = (dip_oos or {}).get("results") or []
    row3 = next((r for r in rows if abs(float(r.get("target_pct") or 0) - 3.0) < 1e-9), None)
    sh = (row3 or {}).get("second_half") or {}
    net_pct = sh.get("net_pct_per_trade")
    days = sh.get("avg_days_to_resolve")
    if net_pct is None or not days:
        return {}
    opp = (capital or {}).get("opportunity") or {}
    target = opp.get("target")
    balance = opp.get("balance")
    if target is None:
        return {}
    trades_per_month = EDGE_TRADES_PER_MONTH_BASIS / float(days)
    rs_per_month = float(target) * (float(net_pct) / 100.0) * trades_per_month
    v = (verdict or {}).get("verdict") or {}
    return {
        "fund_target": float(target),
        "fund_balance": (float(balance) if balance is not None else None),
        "net_pct_per_trade": float(net_pct),
        "avg_days_to_resolve": float(days),
        "trades_per_month": round(trades_per_month, 3),
        "rs_per_month": round(rs_per_month, 2),
        "gate_met": v.get("gate_met"),
        "what_is_missing": [str(m) for m in (v.get("what_is_missing") or [])],
    }


def _ledger_row(rid, label, effort, kind, new_contrib, p0, needed, base_years, detail, sources):
    """PURE: one ledger row. years_delta is NEGATIVE when the action saves years."""
    new_years = years_to_reach(p0, new_contrib, 0.0, MID_RETURN, needed, cap_years=LEDGER_CAP_YEARS)
    delta = (round(new_years - base_years, 2)
             if (new_years is not None and base_years is not None) else None)
    return {
        "id": rid,
        "label_str": label,
        "years_delta": delta,
        "years_delta_str": (f"{_half_up(delta, 1):+.1f} saal" if delta is not None else "pata nahi"),
        "new_contribution_monthly": round(float(new_contrib), 2),
        "new_years_det": new_years,
        "effort_str": effort,
        "kind": kind,
        "detail": detail,
        "sources": sources,
    }


def _return_matching_extra_contribution(p0, base_monthly, extra_monthly, years):
    """PURE: the real return at which the BASE contribution reaches, in `years`, what the
    base+extra contribution reaches at MID_RETURN. Bisection; None if not bracketed."""
    target = deterministic_corpus(p0, base_monthly + extra_monthly, 0.0, MID_RETURN, years)
    lo, hi = MID_RETURN, 60.0
    if deterministic_corpus(p0, base_monthly, 0.0, hi, years) < target:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if deterministic_corpus(p0, base_monthly, 0.0, mid, years) < target:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 2)


def years_ledger(p0: float, baseline_monthly: float, unpause_extra: float,
                 edge: dict, birth_year=None, today_year: int = None) -> dict:
    """PURE: the whole "What Buys Me Years" block for the Rs 25,000/mo goal.

    p0               current corpus (networth.json:total)
    baseline_monthly the SIP actually running (income.json:sip.amount)
    unpause_extra    assets.json mf[].sip_amount_when_resumed for a PAUSED SIP (0 if none)
    edge             edge_row_inputs(...) output ({} -> the edge row is emitted as a GAP row)
    birth_year       income.json:owner.birth_year, or None -> age_at_goal stays null. An age
                     derived from prose is exactly the un-sourced number Rule #1 forbids.
    """
    today_year = today_year or datetime.now().year
    # Target READ from the canonical field every run (Rule #67) — never a module literal,
    # so changing the goal in dividend_roadmap cannot leave this block answering the old one.
    target_real, target_src = canonical_target_monthly()
    needed = ledger_needed_corpus(target_real, SWR_PLAN_PCT)
    base_det = years_to_reach(p0, baseline_monthly, 0.0, MID_RETURN, needed,
                              cap_years=LEDGER_CAP_YEARS)
    base_mc = mc_years_to_goal(p0, baseline_monthly, 0.0, MID_RETURN, REAL_VOL_PCT, needed,
                               cap_years=LEDGER_CAP_YEARS)
    age_at_goal = (int(round(today_year + base_det - int(birth_year)))
                   if (birth_year and base_det is not None) else None)

    basis_str = (
        f"Rs {target_real:,.0f}/mo aaj ke rupaye mein - {SWR_PLAN_PCT}% nikaalne ki dar "
        f"-> Rs {needed:,.0f} chahiye - {MID_RETURN}% real return - SIP flat "
        "(inflation ke saath nahi badhta)"
    )
    headline = (f"Rs {target_real:,.0f}/mo aaj ke hisaab se: {_y(base_det)} saal"
                + (f" - umar {age_at_goal}." if age_at_goal is not None else "."))

    gt_src = {"file": "outputs/reports/goal_timeline.json", "field": "years_ledger.rows[]"}
    add_src = {"file": "engines/analysis/goal_timeline.py",
               "field": "JOB_SALARY_RS, JOB_SIP_RS, INCOME_BUMP_RS, REINVEST_SHARE"}
    rows = []

    # --- career: one job change (the biggest row, and an ASSUMPTION end to end) ---
    job_years = years_to_reach(p0, JOB_SIP_RS, 0.0, MID_RETURN, needed, cap_years=LEDGER_CAP_YEARS)
    rows.append(_ledger_row(
        "job_35k", f"Rs {JOB_SALARY_RS:,.0f}/mo ki job", "[career]", "action",
        JOB_SIP_RS, p0, needed, base_det,
        [f"Salary Rs {JOB_SALARY_RS:,.0f} -> SIP Rs {JOB_SIP_RS:,.0f}/mo "
         "(ASSUMPTION).",
         f"{_y(base_det)} saal -> {_y(job_years)} saal.",
         "Is repo ka apna income_lever_engine.sip_from_income(35000) Rs 17,050 deta hai; "
         "yahan kam wala figure Rs 15,000 rakha gaya hai.",
         "Ye ek assumption hai, maapa hua number nahi."],
        [add_src, gt_src]))

    # --- income bump ---
    bump_sip = baseline_monthly + INCOME_BUMP_RS * REINVEST_SHARE
    bump_years = years_to_reach(p0, bump_sip, 0.0, MID_RETURN, needed, cap_years=LEDGER_CAP_YEARS)
    rows.append(_ledger_row(
        "income_plus_5k",
        f"Rs {INCOME_BUMP_RS:,.0f}/mo extra kamao, {REINVEST_SHARE * 100:.0f}% invest karo",
        "[12 mahine]", "action", bump_sip, p0, needed, base_det,
        [f"ASSUMPTION: Rs {INCOME_BUMP_RS:,.0f} ka {REINVEST_SHARE * 100:.0f}% = "
         f"Rs {INCOME_BUMP_RS * REINVEST_SHARE:,.0f} -> SIP Rs {bump_sip:,.0f}/mo.",
         f"{_y(base_det)} saal -> {_y(bump_years)} saal.",
         "Dono numbers (Rs 5,000 aur 60%) assumptions hain, maape hue nahi."],
        [add_src, gt_src]))

    # --- the cheapest un-taken action: un-pause a paused SIP (fully artifact-sourced) ---
    if unpause_extra and unpause_extra > 0:
        new_c = baseline_monthly + unpause_extra
        up_years = years_to_reach(p0, new_c, 0.0, MID_RETURN, needed, cap_years=LEDGER_CAP_YEARS)
        rows.append(_ledger_row(
            "unpause_sip", f"Paused SIP chaalu karo (Rs {unpause_extra:,.0f}/mo)",
            "[abhi karo]", "action", new_c, p0, needed, base_det,
            ["Paisa pehle se tumhara hai - sirf SIP dobara chaalu karni hai.",
             f"{_y(base_det)} saal -> {_y(up_years)} saal.",
             "Ye row poori tarah artifact se aayi hai (koi assumption nahi)."],
            [{"file": "assets.json",
              "field": "mf[].sip_paused_until / sip_amount_when_resumed"}, gt_src]))

    # --- the measured trading edge: one row on the SAME list, carrying its own falsification ---
    if edge:
        edge_c = baseline_monthly + edge["rs_per_month"]
        bal = edge.get("fund_balance")
        det = [
            (f"Rs {edge['fund_target']:,.0f} opportunity fund (TARGET) x "
             f"{edge['net_pct_per_trade']}% net/trade x {edge['trades_per_month']} trades/mahina "
             f"(= {EDGE_TRADES_PER_MONTH_BASIS}/{edge['avg_days_to_resolve']:.0f} din) "
             f"= Rs {edge['rs_per_month']:,.0f}/mo."),
        ]
        if bal is not None:
            det.append(f"Aaj asli value 0 saal hai - fund mein Rs {bal:,.0f} hai.")
        det.extend(edge.get("what_is_missing") or [])
        det.append("Rule #57 gate NOT met - paper-only." if edge.get("gate_met") is False
                   else f"Rule #57 gate status: {edge.get('gate_met')}.")
        rows.append(_ledger_row(
            "measured_edge", "Is system ka har maapa hua trading edge, milaakar",
            "[roz kaam]", "measured_edge", edge_c, p0, needed, base_det, det,
            [{"file": "outputs/reports/dip_hold_oos.json",
              "field": "results[target_pct=3].second_half"},
             {"file": "capital_store.json", "field": "opportunity.target / opportunity.balance"},
             {"file": "outputs/reports/forward_test_verdict.json",
              "field": "verdict.what_is_missing"},
             gt_src]))
    else:
        rows.append({
            "id": "measured_edge", "label_str": "Is system ka har maapa hua trading edge, milaakar",
            "years_delta": None, "years_delta_str": "pata nahi",
            "new_contribution_monthly": None, "new_years_det": None,
            "effort_str": "[roz kaam]", "kind": "measured_edge",
            "detail": ["pata nahi - outputs/reports/dip_hold_oos.json pending.",
                       "Koi number nahi dikhaya ja raha (Rule #30): OOS artifact ke bina "
                       "edge ki koi maapi hui value nahi hai."],
            "sources": [{"file": "outputs/reports/dip_hold_oos.json",
                         "field": "results[target_pct=3].second_half"}],
        })

    rows.sort(key=lambda r: (r["years_delta"] is None,
                             r["years_delta"] if r["years_delta"] is not None else 0.0))

    # Closing line: price the contribution gap in RETURN units, so "beat the market" and
    # "invest more" are comparable. Recomputed every run, never hard-stated.
    extra = INCOME_BUMP_RS * REINVEST_SHARE
    need_ret = _return_matching_extra_contribution(p0, baseline_monthly, extra, 20)
    closing = (f"Rs {extra:,.0f}/mo zyada daalna = 20 saal tak har saal market ko "
               f"{need_ret - MID_RETURN:.2f}% se harana. Ek hi cheez mumkin hai."
               if need_ret is not None else
               f"Rs {extra:,.0f}/mo zyada daalna: return-equivalent nahi nikala ja saka.")

    return {
        "basis_str": basis_str,
        "target_monthly_real": target_real,
        "target_source": target_src,
        "swr_pct": SWR_PLAN_PCT,
        "swr_source": SWR_SOURCE,
        "needed_corpus": round(needed, 2),
        "assumptions": {
            "real_return_pct": MID_RETURN, "real_vol_pct": REAL_VOL_PCT,
            "swr_pct": SWR_PLAN_PCT, "cap_years": LEDGER_CAP_YEARS,
            "income_bump_rs": INCOME_BUMP_RS, "reinvest_share": REINVEST_SHARE,
            "job_salary_rs": JOB_SALARY_RS, "job_sip_rs": JOB_SIP_RS,
            "edge_trades_per_month_basis": EDGE_TRADES_PER_MONTH_BASIS,
            "note": ("Return/vol/SWR plus the income and career figures are ASSUMPTIONS, printed in "
                     "every row's detail[]. Only the un-pause row and the measured-edge row are "
                     "fully artifact-sourced."),
        },
        "baseline": {
            "contribution_monthly": round(float(baseline_monthly), 2),
            "years_det": base_det,
            "years_mc": {"p10": base_mc["p10"], "p50": base_mc["p50"], "p90": base_mc["p90"],
                         "pct_paths_reached": base_mc["pct_paths_reached"]},
            "age_at_goal": age_at_goal,
            "headline_str": headline,
        },
        "rows": rows,
        "closing_str": closing,
        # v1: NO decumulation model exists anywhere in this repo (goal_timeline and
        # fire_projection both stop at corpus-hit), so the "corpus lasts 40 years in N of 100
        # futures" line is NOT emitted rather than estimated (Rule #1/#30).
        "survival_str": None,
    }


def _ledger_gather() -> dict:
    """Read-only inputs for the ledger. Never fetches; a missing input yields an honest empty."""
    from shared.paths import read_json
    dip = read_json(os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json"), {}) or {}
    cap = read_json(os.path.join(_ROOT, "capital_store.json"), {}) or {}
    ver = read_json(os.path.join(_ROOT, "outputs", "reports", "forward_test_verdict.json"), {}) or {}
    assets = read_json(os.path.join(_ROOT, "assets.json"), {}) or {}
    unpause = 0.0
    for mf in (assets.get("mf") or []):
        if mf.get("sip_paused_until") and float(mf.get("sip_amount") or 0) == 0:
            unpause += float(mf.get("sip_amount_when_resumed") or 0)
    inc = read_json(os.path.join(_ROOT, "income.json"), {}) or {}
    return {"edge": edge_row_inputs(dip, cap, ver),
            "unpause_extra": round(unpause, 2),
            "birth_year": (inc.get("owner") or {}).get("birth_year")}


def _years_block(p0, monthly, stepup_real_pct, needed, label, source, cap_years=None):
    """One 'how long at this contribution' answer: deterministic + the MC band beside it."""
    cap = cap_years or LEDGER_CAP_YEARS
    if monthly is None:
        return {"label": label, "monthly": None, "source": source, "years_det": None,
                "years_mc": {}, "note": "contribution unknown — no years published (Rule #30)"}
    mc = mc_years_to_goal(p0, monthly, stepup_real_pct, MID_RETURN, REAL_VOL_PCT, needed,
                          cap_years=cap)
    return {
        "label": label,
        "monthly": round(float(monthly), 2),
        "stepup_real_pct": stepup_real_pct,
        "source": source,
        "years_det": years_to_reach(p0, monthly, stepup_real_pct, MID_RETURN, needed, cap_years=cap),
        "years_mc": {"p10": mc["p10"], "p50": mc["p50"], "p90": mc["p90"],
                     "pct_paths_reached": mc["pct_paths_reached"]},
        "stepup_disclosure": stepup_disclosure(monthly, stepup_real_pct),
    }


def primary_goal_block(p0: float, configured_monthly: float, configured_step: float,
                       configured_src: str) -> dict:
    """THE answer to the owner's stated goal: Rs 25,000/mo in TODAY's rupees.

    Everything here is arithmetic on stated assumptions (Rule #65). Nothing is forecast.
    Three deliberate honesty choices:
      * the target is READ from the canonical field, so it cannot drift from the real goal;
      * the withdrawal rate is a BAND (3.0/3.5/4.0) with 3.5% named as the plan and cited;
      * both the SIP actually RUNNING and the CONFIGURED SIP are answered, because they
        differ by a 10%/yr step-up that is really a career assumption.
    """
    target, target_src = canonical_target_monthly()
    band = swr_band_table(target)
    needed_plan = swr_needed(target, SWR_PLAN_PCT)

    run_amt, run_src, paused_extra = running_sip()
    at_running = _years_block(
        p0, run_amt, STEPUP_REAL_DEFAULT_PCT, needed_plan,
        "SIP actually running today", run_src)
    at_configured = _years_block(
        p0, configured_monthly, configured_step, needed_plan,
        "configured SIP (with its step-up assumption)", configured_src)

    reconciled = (run_amt is not None
                  and abs(float(run_amt) - float(configured_monthly or 0)) < 1.0)
    return {
        "target_monthly_real": target,
        "target_source": target_src,
        "swr": {
            "plan_pct": SWR_PLAN_PCT,
            "bands_pct": list(SWR_BANDS_PCT),
            "needed_corpus_by_swr": band,
            "needed_corpus_plan": round(needed_plan),
            "source": SWR_SOURCE,
            "note": ("A band, not a point estimate: the cited research gives a RANGE, so "
                     "publishing one confident number would overstate what is known."),
        },
        "naive_yield_gap": naive_yield_gap(target),
        "at_running_sip": at_running,
        "at_configured_sip": at_configured,
        "contribution_reconciliation": {
            "running_monthly": run_amt,
            "configured_monthly": round(float(configured_monthly or 0), 2),
            "agree": reconciled,
            "paused_monthly_excluded": paused_extra,
            "note": ("assets.json (broker) and income_store agree on the AMOUNT; they differ "
                     "only in the step-up assumption, which is the honest comparison below."
                     if reconciled else
                     "assets.json (broker truth, Rule #66) and income_store DISAGREE on the "
                     "monthly amount — the broker figure is authoritative; fix income_store."),
            "paused_note": (f"Rs {paused_extra:,.0f}/mo of SIP is PAUSED and deliberately not "
                            "counted as a contribution." if paused_extra else "no paused SIP"),
        },
        "stepup_policy": {
            "default_real_pct": STEPUP_REAL_DEFAULT_PCT,
            "configured_real_pct": configured_step,
            "note": ("0% REAL is the default because a rising real SIP is a bet on future income "
                     "out-running inflation every year for decades. Any non-zero value is a "
                     "CAREER assumption and is labelled as one wherever it is used — it is "
                     "never a neutral setting."),
        },
        "cost_of_the_stepup_assumption_years": (
            round(at_running["years_det"] - at_configured["years_det"], 2)
            if (at_running["years_det"] is not None
                and at_configured["years_det"] is not None) else None),
        "frame": (
            f"Rs {target:,.0f}/mo in TODAY'S rupees at a {SWR_PLAN_PCT}% withdrawal rate needs "
            f"~Rs {needed_plan:,.0f}. Real (net-of-inflation) return assumed {MID_RETURN}%. "
            "This is ARITHMETIC ON STATED ASSUMPTIONS, NOT a forecast or a prediction "
            "(Rule #65) — every input above is named so the answer can be re-derived or "
            "disagreed with. The binding lever is the CONTRIBUTION (income), not the market."),
    }


# ============================================================ build
def build(write: bool = True) -> dict:
    p0 = _current_corpus()
    if p0 is None:
        # This is THE canonical writer of years_to_goal_p50. A guessed corpus would be
        # published as a measured KPI, so fail closed (Rule #1/#30/#65) and keep the last
        # good goal_timeline.json rather than overwrite it with a fabricated projection.
        from engines.analysis.fire_projection import CorpusUnavailableError
        raise CorpusUnavailableError(
            "networth.json missing/zero — refusing to publish a fabricated years_to_goal")
    sip_amt, sip_step, sip_src = _real_sip()   # income_store (Rule #67 source) or default

    # --- corpus by sleeve (from the canonical net-worth artifact) ---
    corpus_by_sleeve = {}
    try:
        nw = json.load(open(os.path.join(_ROOT, "outputs", "reports", "networth.json"), encoding="utf-8"))
        corpus_by_sleeve = {k: v.get("value") for k, v in (nw.get("breakdown") or {}).items()}
    except Exception:
        corpus_by_sleeve = {}
    # the "25k ladder / opportunity fund" pot (capital store)
    ladder_fund = LADDER_FUND_START
    try:
        cs = json.load(open(os.path.join(_ROOT, "capital_store.json"), encoding="utf-8"))
        ladder_fund = float((cs.get("opportunity") or {}).get("target") or LADDER_FUND_START)
    except Exception:
        pass

    # --- needed corpus across the yield architecture band (H13) ---
    needed_by_yield = {str(y): round(needed_corpus(TARGET_MONTHLY_REAL, y)) for y in YIELD_BANDS}
    needed_mid = needed_corpus(TARGET_MONTHLY_REAL, MID_YIELD)

    # ---- ITEM 1: years-to-goal at CURRENT inputs (configured SIP) + scenarios ----
    def yrs_block(monthly, step):
        det = years_to_reach(p0, monthly, step, MID_RETURN, needed_mid)
        mc = mc_years_to_goal(p0, monthly, step, MID_RETURN, REAL_VOL_PCT, needed_mid)
        return {"contribution_monthly": round(monthly, 2), "stepup_pct": step,
                "deterministic_years": det, **mc}

    primary = yrs_block(sip_amt, sip_step)   # the canonical scenario (income_store)
    years_to_goal = {
        "scenario": f"configured_sip ({sip_src})",
        "needed_corpus": round(needed_mid), "yield_pct": MID_YIELD, "real_return_pct": MID_RETURN,
        "real_vol_pct": REAL_VOL_PCT,
        "deterministic_years": primary["deterministic_years"],
        "p10": primary["p10"], "p50": primary["p50"], "p90": primary["p90"],
        "pct_paths_reached": primary["pct_paths_reached"], "cap_years": CAP_YEARS,
        "scenarios": {
            "configured_sip": primary,
            "fixed_3000": yrs_block(3000.0, 0.0),
            "fixed_6000": yrs_block(6000.0, 0.0),
            "fixed_10000": yrs_block(10000.0, 0.0),
        },
    }

    # ---- ITEM 2: constraint map (required flat monthly contribution) ----
    cmap = {
        "objective": ("flat monthly contribution (growth 0%) to reach the mid-yield needed corpus "
                      f"Rs {round(needed_mid):,} by each horizon at each REAL return band"),
        "growth_pct": 0.0, "needed_corpus_mid": round(needed_mid),
        "needed_corpus_by_yield": needed_by_yield,
        "cells": constraint_map(needed_mid, p0, growth_pct=0.0),
    }

    # ---- ITEM 3 + 7: allocation search (incl global/US + gold/silver, premium traps) ----
    ladder = ladder_params_from_oos()
    sleeves = sleeve_params(ladder["honest_real_return_pct"])
    alloc = allocation_search(sip_amt if sip_amt > 0 else 3000.0, sip_step, 15, sleeves)
    alloc["ladder_detail"] = ladder

    # ---- ITEM 4: ladder sub-report (pre-registered kill criterion) ----
    ladder_sub = ladder_subreport(ladder)

    # ---- ITEM 6: milestone dates (total pot) ----
    scenarios = {
        "configured_sip": {"monthly": sip_amt, "stepup_pct": sip_step},
        "fixed_3000": {"monthly": 3000.0, "stepup_pct": 0.0},
        "fixed_6000": {"monthly": 6000.0, "stepup_pct": 0.0},
        "fixed_10000": {"monthly": 10000.0, "stepup_pct": 0.0},
    }
    mdates = {"milestones": list(POT_MILESTONES), "real_return_pct": MID_RETURN,
              "note": "deterministic mid-return path, recomputed every run (no fixed date is ever hard-stated)",
              "by_scenario": milestone_dates(p0, scenarios)}

    # ---- ADOPTED POLICY reflection (A1): if allocation_policy.json exists, surface the adopted split
    # and recompute years-to-goal at its blended real return (canonical p50 stays the generic mid-band). ----
    adopted = adopted_allocation(p0, sip_amt, sip_step, needed_mid)

    # ---- YEARS LEDGER: the Rs 25,000/mo "What Buys Me Years" block (phone + Telegram).
    # Separate target, separate KPI names (years_to_goal_25k_det / goal_needed_corpus_25k),
    # SAME writer -- Rule #67. answer_pack only COPIES this; they never recompute.
    lg = _ledger_gather()
    ledger = years_ledger(p0, sip_amt, lg["unpause_extra"], lg["edge"], birth_year=lg["birth_year"])

    # ---- PRIMARY GOAL: the stated Rs 25,000/mo goal, at a researched withdrawal
    # band, with the step-up assumption exposed rather than assumed. This is the block the
    # phone/KPI reads; the Rs 50,000 mission block below it is kept as a STRETCH target. ----
    primary = primary_goal_block(p0, sip_amt, sip_step, sip_src)
    risk_bands = _risk_dd_bands()   # read-only reference to B2's measured DD bands (Rule #67: not our writer)

    # ---- meta + assemble ----
    try:
        from shared.canonical import meta_block
        meta = meta_block("canonical", "engines/analysis/goal_timeline.py", canonical_source="networth.json")
    except Exception:
        meta = {"artifact_type": "canonical", "generated_by": "engines/analysis/goal_timeline.py"}

    hkey = {"p0": round(p0), "sip": round(sip_amt, 2), "step": sip_step, "target": TARGET_MONTHLY_REAL,
            "mid_yield": MID_YIELD, "mid_return": MID_RETURN, "bands": REAL_RETURN_BANDS}
    ih = inputs_hash(hkey)

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "frame": ("ALL figures in TODAY'S rupees; returns are REAL (net-of-inflation) 4/6/8% bands, "
                  "so nothing is inflated. RECALCULATION, not prediction (Rule #65). No fixed "
                  "years/date is ever hard-stated — always computed. "
                  "READ `primary_goal` FIRST: it answers the owner's STATED goal (Rs 25,000/mo, "
                  "canonically sourced) at the researched 3.0-3.5% Indian withdrawal band with a "
                  "flat real SIP. `target_monthly_real`/`years_to_goal` below answer a DIFFERENT, "
                  "harder question — the Rs 50,000/mo STRETCH mission at a 4% yield with a 10%/yr "
                  "step-up — and are kept unrenamed because shared/canonical.py registers them "
                  "(Rule #67). Two targets, two names, one writer."),
        "primary_goal": primary,
        "target_monthly_real": TARGET_MONTHLY_REAL,
        "target_role": ("STRETCH mission, NOT the owner's stated goal — see primary_goal "
                        "for the Rs 25,000/mo answer"),
        "secondary_target_monthly_real": SECONDARY_TARGET_REAL,
        "assumptions": {
            "real_return_bands_pct": list(REAL_RETURN_BANDS), "mid_return_pct": MID_RETURN,
            "real_vol_pct": REAL_VOL_PCT, "yield_bands_pct": list(YIELD_BANDS), "mid_yield_pct": MID_YIELD,
            "cost_roundtrip_pct": COST_ROUNDTRIP_PCT, "stcg_pct": STCG_PCT, "n_sims": N_SIMS,
            "note": ("Return bands + vol + yields are ASSUMPTIONS/MEASURED grounds, NOT forecasts. "
                     "The binding lever is the CONTRIBUTION (income), not the market assumption."),
        },
        "inputs": {
            "corpus_total": round(p0), "corpus_source": "networth.json (canonical net worth)",
            "corpus_by_sleeve": corpus_by_sleeve,
            "ladder_fund_start": ladder_fund,
            "contribution": {
                "configured_sip_monthly": round(sip_amt, 2), "configured_sip_stepup_pct": sip_step,
                "source": sip_src,
                "declared_plan_monthly": 3000.0,
                "measured_run_rate_monthly": None,
                "measured_status": "insufficient_clean_ledger",
                "measured_note": ("No clean contribution ledger exists yet: portfolio-value deltas mix "
                                  "one-time lump deployments + market moves (Rule #66), so a measured "
                                  "monthly run-rate is not separable. The configured SIP (income_store) "
                                  "is used as the honest contribution; the Rs 3,000 flat line is an example scenario."),
            },
            "needed_corpus_by_yield": needed_by_yield, "needed_corpus_mid": round(needed_mid),
        },
        "years_to_goal": years_to_goal,
        "years_ledger": ledger,
        "constraint_map": cmap,
        "allocation_search": alloc,
        "ladder_subreport": ladder_sub,
        "milestone_dates": mdates,
        "adopted_allocation": adopted,
        "risk_dd_bands": risk_bands,
        "inputs_hash": ih,
        "recalc_history_file": "outputs/reports/goal_timeline_history.json",
        "verdict": _verdict(years_to_goal, cmap, ladder_sub, alloc, primary),
    }

    if write:
        write_json(output_path("goal_timeline.json", "reports"), out)
        _append_history({"date": out["generated"], "inputs_hash": ih,
                         "p50_years": years_to_goal["p50"], "needed_corpus": round(needed_mid),
                         "contribution_monthly": round(sip_amt, 2), "corpus_total": round(p0)})
    return out


def _verdict(ytg: dict, cmap: dict, ladder_sub: dict, alloc: dict, primary: dict = None) -> str:
    p50 = ytg["p50"]
    req10 = cmap["cells"]["10"]["6.0"]["required_monthly"]
    fixed3k = ytg["scenarios"]["fixed_3000"]["deterministic_years"]
    req10_str = f"~Rs {req10:,}/mo" if req10 else "an infeasible monthly contribution"
    k = ladder_sub["kill_criterion_result"]
    ladder_str = "part of the plan" if k["ladder_is_plan"] else "NOT the plan; SIP + income is"

    # The stated goal leads. The Rs 50,000 mission follows, flagged as the stretch, so the
    # verdict never opens with the stretch-target years.
    head = ""
    if primary:
        run, cfg = primary["at_running_sip"], primary["at_configured_sip"]
        head = (
            f"STATED GOAL Rs {primary['target_monthly_real']:,.0f}/mo real at a "
            f"{primary['swr']['plan_pct']}% withdrawal rate (Raju & Saraogi, SSRN 4697720: the 4% "
            f"rule does not hold in India) needs ~Rs {primary['swr']['needed_corpus_plan']:,}. "
            f"At the SIP actually running (Rs {run['monthly']:,.0f}/mo, FLAT in real terms) that is "
            f"{run['years_det']}y deterministic / P50 {run['years_mc'].get('p50')}y. "
            f"The configured 10%/yr step-up would say {cfg['years_det']}y — "
            f"{primary['cost_of_the_stepup_assumption_years']} years faster — but that is a CAREER "
            f"assumption (income out-pacing inflation by 10% a year, i.e. "
            f"Rs {cfg['stepup_disclosure']['sip_nominal_at_horizon']:,.0f}/mo nominal by year 20), "
            f"not a portfolio setting. Income is the lever. "
        )
    return head + (
        f"STRETCH mission: at the configured SIP, P50 years-to-(Rs50k/mo real) = {p50}y (mid 6% real, 4% yield, "
        f"needed ~Rs {ytg['needed_corpus']:,}). At a FIXED Rs 3,000/mo it is ~{fixed3k}y — the "
        f"contribution is the binding lever. Reaching the goal in 10y needs {req10_str}. "
        f"Ladder verdict: {ladder_str} (P(4L by yr10) {k['P_4L_by_yr10_honest_pct']}% < 10%). "
        f"The best split in the model is growth-heavy (index and global/US through an index fund) and is "
        f"converted to the ~4% income architecture in the final 2-3 years (H3); ladder <=5% "
        f"(dominated), gold/silver as hedges."
    )


def _print(out: dict) -> None:
    y = out["years_to_goal"]
    pg = out.get("primary_goal") or {}
    if pg:
        r, c = pg["at_running_sip"], pg["at_configured_sip"]
        print(f"GOAL TIMELINE ({out['generated']}) — GOAL Rs {int(pg['target_monthly_real']):,}/mo real "
              f"@ {pg['swr']['plan_pct']}% withdrawal -> needs Rs {pg['swr']['needed_corpus_plan']:,}")
        print(f"  at SIP RUNNING Rs {r['monthly']:,.0f}/mo flat : det {r['years_det']}y | "
              f"P10 {r['years_mc'].get('p10')} / P50 {r['years_mc'].get('p50')} / P90 {r['years_mc'].get('p90')}")
        print(f"  at CONFIGURED SIP (+{c['stepup_real_pct']}%/yr REAL, a CAREER assumption): det {c['years_det']}y "
              f"-> the step-up alone is worth {pg['cost_of_the_stepup_assumption_years']}y")
        print(f"  withdrawal band: " + " | ".join(
            f"{k}%=Rs {v:,}" for k, v in pg["swr"]["needed_corpus_by_swr"].items()))
    print(f"--- STRETCH mission Rs {int(out['target_monthly_real']):,}/mo real (NOT the stated goal) ---")
    print(f"  corpus Rs {out['inputs']['corpus_total']:,} | SIP Rs {out['inputs']['contribution']['configured_sip_monthly']:,.0f}/mo "
          f"(+{out['inputs']['contribution']['configured_sip_stepup_pct']}%/yr) | needed ~Rs {y['needed_corpus']:,}")
    print(f"  years-to-goal: det {y['deterministic_years']} | P10 {y['p10']} / P50 {y['p50']} / P90 {y['p90']} "
          f"({y['pct_paths_reached']}% paths reach within {y['cap_years']}y)")
    print(f"    fixed 3k: {y['scenarios']['fixed_3000']['deterministic_years']}y | "
          f"6k: {y['scenarios']['fixed_6000']['deterministic_years']}y | "
          f"10k: {y['scenarios']['fixed_10000']['deterministic_years']}y")
    print("  constraint map (required flat Rs/mo to reach mid-need):")
    for yr in ("5", "10", "20"):
        row = out["constraint_map"]["cells"][yr]
        print(f"    {yr:>2}y: 4%={row['4.0']['required_monthly']}  6%={row['6.0']['required_monthly']}  8%={row['8.0']['required_monthly']}")
    b = out["allocation_search"]["best_income_split"]
    print(f"  best income split: {b['weights']} -> Rs {b['terminal_monthly_income']:,}/mo income @15y")
    k = out["ladder_subreport"]["kill_criterion_result"]
    print(f"  ladder: P(4L by yr10) honest {k['P_4L_by_yr10_honest_pct']}% / opt {k['P_4L_by_yr10_optimistic_pct']}% "
          f"-> ladder_is_plan={k['ladder_is_plan']}")
    print("  " + out["verdict"])


def main():
    _print(build())


if __name__ == "__main__":
    main()
