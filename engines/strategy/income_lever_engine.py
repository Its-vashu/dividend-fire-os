"""
INCOME LEVER ENGINE — the honest #1 lever the rest of the system avoids.

WHY: the system's OWN math (strategy_lab) shows INCOME dwarfs trading alpha ~200x — the
dip-hold result is ~Rs50-105/month on a small portfolio, while a raise from Rs20k to Rs40k
is Rs20k/month. Yet the highest-leverage path to Rs25k/mo dividend had ZERO code (only a
text line). This models, honestly, how each income level + the SIP it supports changes
the years-to-Rs25k/mo goal — pure cashflow/compounding, NO market prediction (Rule #65).

Output: outputs/reports/income_goal.json -> rendered on /income beside the SIP math.
The blunt truth, in code: a small portfolio cannot reach Rs25k/mo by trading;
income + SIP + compounding does.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

# Demo defaults (Rule #20 timeline math); change them to your own numbers
P0 = 200000.0           # current portfolio
EQ_RETURN = 0.12        # long-term equity CAGR (reasonable-optimistic for India)
YOC = 0.06              # dividend yield-on-cost at maturity
INFL = 0.06
LIVING = 5000.0         # baseline monthly living expense
SIP_RATE = 0.55         # fraction of (income - living) that becomes SIP
TARGET_MONTHLY = 25000.0
INCOME_LEVELS = [10000, 20000, 30000, 50000, 75000]


# ----------------------------------------------------------------- pure math
def sip_from_income(income, living: float = LIVING, rate: float = SIP_RATE) -> float:
    """PURE. Honest SIP an income can sustain = (income - living) * savings-rate, floored 0."""
    return round(max(0.0, (float(income) - living) * rate))


def years_to(sip0, stepup: float = 0.0, p0: float = P0, r: float = EQ_RETURN,
             target_monthly: float = TARGET_MONTHLY, yoc: float = YOC,
             infl=None, cap_months: int = 600):
    """PURE. Months-stepped compounding until the corpus yields target_monthly/mo. If infl
    is given, the target grows with inflation (REAL Rs25k); else NOMINAL. None if >50y."""
    target_nominal = target_monthly * 12 / yoc
    c, sip = float(p0), float(sip0)
    for m in range(1, cap_months + 1):
        c = c * (1 + r / 12) + sip
        if m % 12 == 0:
            sip *= (1 + stepup)
        yrs = m / 12.0
        if infl is None:
            if c >= target_nominal:
                return round(yrs, 1)
        else:
            need = target_monthly * (1 + infl) ** yrs * 12 / yoc
            if c >= need:
                return round(yrs, 1)
    return None


def scenarios(p0: float = P0, levels=None) -> list:
    """PURE. Per income level: the SIP it supports + years-to-Rs25k (nominal + real)."""
    out = []
    for inc in (levels or INCOME_LEVELS):
        sip = sip_from_income(inc)
        out.append({
            "income": inc, "sip": sip,
            "years_nominal": years_to(sip, p0=p0),
            "years_real": years_to(sip, p0=p0, infl=INFL),
        })
    return out


def marginal_sensitivity(income: float, p0: float = P0,
                         deltas=(500, 1000, 2000, 5000)) -> list:
    """PURE. From the ACTUAL income, how many REAL years/months each extra Rs/mo shaves —
    the marginal rupee at a low income has the LARGEST impact (curve steepest at the bottom)."""
    base_years = years_to(sip_from_income(income), p0=p0, infl=INFL)
    out = []
    for d in deltas:
        y = years_to(sip_from_income(income + d), p0=p0, infl=INFL)
        sooner = (round(base_years - y, 1) if base_years and y else None)
        out.append({
            "extra": d, "new_income": round(income + d),
            "new_sip": sip_from_income(income + d),
            "years_real": y,
            "years_sooner": sooner,
            "months_sooner": (round(sooner * 12) if sooner is not None else None),
        })
    return out


def milestone_ladder(current_income: float, p0: float = P0, rungs=None) -> list:
    """PURE. Skill-income milestone rungs vs CURRENT income: years-to-goal + years sooner."""
    base_years = years_to(sip_from_income(current_income), p0=p0, infl=INFL)
    labels = {10000: "entry", 15000: "first freelance gigs", 30000: "junior dev / steady freelance",
              50000: "mid dev / solid freelance", 75000: "senior / agency"}
    rungs = rungs or [r for r in (15000, 30000, 50000, 75000) if r > current_income]
    out = []
    for inc in rungs:
        y = years_to(sip_from_income(inc), p0=p0, infl=INFL)
        out.append({
            "income": inc, "label": labels.get(inc, ""),
            "sip": sip_from_income(inc), "years_real": y,
            "years_sooner": (round(base_years - y, 1) if base_years and y else None),
        })
    return out


def edge_compare() -> dict:
    """PURE. Best-case trading result in Rs/mo next to an income jump in Rs/mo."""
    # trade_edge_mo is the best-case OBSERVED trading result on a small portfolio from
    # dip-hold, which was called "the one validated edge" until FALSIFIED 26-Jun-2026 — a
    # matched random entry beats it (dip_steelman.json, trade-level n=1382, p=0.0;
    # dip_clusterrobust.json, stock-level clustering-robust, random beat dip in 45 of 47
    # stocks, p=0.0). Kept as-is rather than zeroed: even this generous, no-longer-"edge"
    # figure still loses to income by ~190x, which is the honest point either way — and the
    # real comparison is now MORE lopsided in income's favour, since Rs105/mo overstates a
    # trading approach that has since been shown to have no edge at all.
    trade_edge_mo = 105.0
    income_jump_mo = 20000.0        # e.g. Rs20k -> Rs40k salary
    return {"trade_edge_per_month": trade_edge_mo, "income_jump_per_month": income_jump_mo,
            "income_vs_trade_x": round(income_jump_mo / trade_edge_mo),
            "note": ("The best case for the dip idea on a small portfolio was about Rs 50-105 a "
                     "month, and entries on random days did better. A salary change from "
                     "Rs 20,000 to Rs 40,000 adds about Rs 20,000 a month.")}


# ----------------------------------------------------------------- build
def build(write: bool = True, p0: float = P0) -> dict:
    sc = scenarios(p0)
    base = next((s for s in sc if s["income"] == 10000), sc[0])
    best = next((s for s in sc if s["income"] == 50000), sc[-1])
    saved = (round(base["years_real"] - best["years_real"], 1)
             if base["years_real"] and best["years_real"] else None)
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "portfolio_now": p0,
        "assumptions": {"equity_cagr_pct": EQ_RETURN * 100, "yield_on_cost_pct": YOC * 100,
                        "inflation_pct": INFL * 100, "living_expense": LIVING,
                        "sip_rate_pct": round(SIP_RATE * 100, 1), "target_monthly": TARGET_MONTHLY},
        "scenarios": sc,
        "edge_compare": edge_compare(),
        "headline": (f"With an income of Rs {best['income']:,.0f} instead of Rs {base['income']:,.0f} a month, "
                      f"the Rs {TARGET_MONTHLY:,.0f}/mo goal comes about {saved} years sooner"
                     if saved else "A higher income brings the goal closer"),
        "honest_note": ("Income is the biggest lever here: on a small portfolio the goal comes from "
                        "income, the monthly SIP and compounding, not from trading. The numbers are "
                        f"cashflow math with {EQ_RETURN*100:.0f}% equity growth and "
                        f"{YOC*100:.0f}% yield on cost assumed, not a forecast."),
    }
    if write:
        write_json(output_path("income_goal.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"INCOME LEVER ({out['generated']}) — portfolio Rs {out['portfolio_now']:,.0f}")
    print(out["headline"])
    print(f"{'income':>8}{'SIP':>8}{'yrs(nominal)':>14}{'yrs(real)':>11}")
    for s in out["scenarios"]:
        print(f"{s['income']:>8}{s['sip']:>8}{str(s['years_nominal']):>14}{str(s['years_real']):>11}")
    ec = out["edge_compare"]
    print(f"\nIncome jump vs trading edge: ~{ec['income_vs_trade_x']}x — {ec['note']}")


if __name__ == "__main__":
    # Use the REAL consolidated net worth as the starting corpus (not the hardcoded default),
    # so the committed income_goal.json matches what /income shows. Fall back to default.
    _p0 = P0
    try:
        from shared import networth as _nw
        _p0 = _nw.total_networth() or P0
    except Exception:
        pass
    _print(build(p0=_p0))
