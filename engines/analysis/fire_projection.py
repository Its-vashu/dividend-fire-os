"""
FIRE PROJECTION LAB — the honest goal calculator: given SAVINGS + RETURN + YIELD assumptions,
what corpus and monthly-dividend distribution results, and what is the probability of reaching
₹50,000/month (and ₹25,000/month) in 5 / 7 / 10 / 15 / 20 years.

WHY: this goal is a SAVINGS-RATE
problem, not a market-edge one (walkforward ~coin-flip; dip-edge = drift; short_tf net-negative).
`goal_velocity` extrapolates PAST pace in a straight line; it cannot answer "what SIP / income-
growth / yield actually reaches the goal, and with what probability given market volatility."
This engine does — with a Monte-Carlo that captures SEQUENCE-OF-RETURN risk — and it solves the
inverse: the required SIP per horizon. It is the tool that turns the honest verdict into a plan.

HONESTY (Rule #65, non-negotiable):
  * This is NOT a prediction and NOT alpha. It is standard financial-planning MATH + a Monte-Carlo
    over an ASSUMED return distribution. Every assumption is explicit and configurable.
  * Return mean/vol are ASSUMPTIONS from long-run history (Nifty TR ~12% nominal, ~16% vol), NOT a
    forecast. Yields are ASSUMPTIONS. Change them and the answer changes — that is the point.
  * The ₹50k/₹25k target is in TODAY'S value, so the NOMINAL target INFLATES over the horizon
    (a flat nominal target silently understates the goal — corrected here).
Pure, offline, seed-deterministic (testable). Artifact: outputs/reports/fire_projection.json
"""
from __future__ import annotations

import os
import sys
import random
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

# ---- ASSUMPTIONS (all configurable; defaults = honest long-run values, NOT forecasts) ----
TARGET_MONTHLY = 50000.0          # the mission goal, in TODAY'S value
SECONDARY_TARGET = 25000.0        # the original goal, kept for continuity
MEAN_RETURN_PCT = 12.0            # long-run Indian equity total return (nominal) — ASSUMPTION
VOL_PCT = 16.0                    # annual volatility of that return — ASSUMPTION (historical)
EQUITY_DIV_YIELD_PCT = 3.5        # sustainable diversified dividend yield — ASSUMPTION
HIGHYIELD_SLEEVE_YIELD_PCT = 7.0  # REIT/InvIT/high-yield sleeve distribution yield — ASSUMPTION
INFLATION_PCT = 6.5              # long-run CPI; the today's-value target inflates in nominal ₹
HORIZONS = (5, 7, 10, 15, 20)
N_SIMS = 4000
SEED = 42


# ----------------------------------------------------------------- PURE math
def inflate(amount: float, years: float, infl_pct: float = INFLATION_PCT) -> float:
    return float(amount) * ((1 + infl_pct / 100.0) ** float(years))


def blended_yield(equity_yield_pct: float = EQUITY_DIV_YIELD_PCT,
                  sleeve_yield_pct: float = HIGHYIELD_SLEEVE_YIELD_PCT,
                  sleeve_weight: float = 0.0) -> float:
    """PURE: blended portfolio yield if `sleeve_weight` (0..1) sits in a high-yield (REIT/InvIT)
    sleeve and the rest in equity dividends. sleeve_weight=0 -> pure equity dividend yield."""
    w = max(0.0, min(1.0, sleeve_weight))
    return (1 - w) * equity_yield_pct + w * sleeve_yield_pct


def corpus_for_income(monthly_income: float, yield_pct: float) -> float:
    """PURE: corpus whose dividends at `yield_pct` throw off `monthly_income` per month."""
    if yield_pct <= 0:
        return float("inf")
    return monthly_income * 12.0 / (yield_pct / 100.0)


def deterministic_corpus(p0: float, monthly_sip: float, sip_growth_pct: float,
                         annual_return_pct: float, years: int) -> float:
    """PURE: terminal corpus under the MEAN return path. SIP is contributed monthly (modelled as
    an annual contribution earning ~half the year's return) and grows `sip_growth_pct` per year."""
    r = annual_return_pct / 100.0
    g = sip_growth_pct / 100.0
    corpus = float(p0)
    sip_year = float(monthly_sip) * 12.0
    for _ in range(int(years)):
        corpus = corpus * (1 + r) + sip_year * (1 + r / 2.0)
        sip_year *= (1 + g)
    return corpus


def required_monthly_sip(target_corpus: float, p0: float, sip_growth_pct: float,
                         annual_return_pct: float, years: int) -> float | None:
    """PURE: smallest constant-start monthly SIP (growing sip_growth_pct/yr) that reaches
    target_corpus by `years` under the MEAN path. None if even ₹0 already overshoots."""
    if deterministic_corpus(p0, 0.0, sip_growth_pct, annual_return_pct, years) >= target_corpus:
        return 0.0
    lo, hi = 0.0, 5_000_000.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        if deterministic_corpus(p0, mid, sip_growth_pct, annual_return_pct, years) < target_corpus:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 0)


def monte_carlo_terminals(p0: float, monthly_sip: float, sip_growth_pct: float,
                          mean_return_pct: float, vol_pct: float, years: int,
                          n_sims: int = N_SIMS, seed: int = SEED) -> list:
    """PURE + seed-deterministic: n_sims terminal corpora. Each year's return is drawn from
    Normal(mean, vol); the random ORDER of good/bad years is what makes this capture
    SEQUENCE-OF-RETURN risk (a bad early year on a small corpus differs from a bad late year)."""
    rng = random.Random(seed)
    mu, sigma, g = mean_return_pct / 100.0, vol_pct / 100.0, sip_growth_pct / 100.0
    out = []
    for _ in range(int(n_sims)):
        corpus, sip_year = float(p0), float(monthly_sip) * 12.0
        for _y in range(int(years)):
            r = max(rng.gauss(mu, sigma), -0.60)   # floor a single year at -60%
            corpus = corpus * (1 + r) + sip_year * (1 + r / 2.0)
            sip_year *= (1 + g)
        out.append(corpus)
    out.sort()
    return out


def _pctile(sorted_vals: list, p: float) -> float:
    if not sorted_vals:
        return 0.0
    i = min(len(sorted_vals) - 1, max(0, int(round(p / 100.0 * (len(sorted_vals) - 1)))))
    return sorted_vals[i]


def prob_at_least(sorted_vals: list, threshold: float) -> float:
    if not sorted_vals:
        return 0.0
    n_ok = sum(1 for v in sorted_vals if v >= threshold)
    return round(100.0 * n_ok / len(sorted_vals), 1)


def project(p0: float, monthly_sip: float, sip_growth_pct: float, years: int,
            *, mean_return_pct: float = MEAN_RETURN_PCT, vol_pct: float = VOL_PCT,
            yield_pct: float = EQUITY_DIV_YIELD_PCT, infl_pct: float = INFLATION_PCT,
            target_monthly: float = TARGET_MONTHLY, n_sims: int = N_SIMS, seed: int = SEED) -> dict:
    """PURE: one full scenario for one horizon — deterministic corpus + Monte-Carlo band +
    P(reach target) + the required SIP, all with the INFLATED (today's-value) target."""
    terms = monte_carlo_terminals(p0, monthly_sip, sip_growth_pct, mean_return_pct, vol_pct,
                                  years, n_sims, seed)
    det = deterministic_corpus(p0, monthly_sip, sip_growth_pct, mean_return_pct, years)
    target_nominal = inflate(target_monthly, years, infl_pct)         # today's ₹ -> nominal
    needed_corpus = corpus_for_income(target_nominal, yield_pct)      # corpus for that income
    req_sip = required_monthly_sip(needed_corpus, p0, sip_growth_pct, mean_return_pct, years)
    p50 = _pctile(terms, 50)
    return {
        "years": years,
        "target_today": round(target_monthly),
        "target_nominal_then": round(target_nominal),
        "needed_corpus": round(needed_corpus),
        "corpus_p10": round(_pctile(terms, 10)), "corpus_p50": round(p50),
        "corpus_p90": round(_pctile(terms, 90)), "corpus_mean": round(sum(terms) / len(terms)),
        "median_monthly_dividend_todays_value": round((p50 * yield_pct / 100.0 / 12.0)
                                                      / ((1 + infl_pct / 100.0) ** years)),
        "prob_reach_target_pct": prob_at_least(terms, needed_corpus),
        "required_monthly_sip_for_target": req_sip,
    }


# ----------------------------------------------------------------- gather + build
def _current_corpus(path: str = None):
    """Real net worth from the canonical artifact, or None if it is unavailable.

    NO fabrication (Rule #1/#30). The old code returned a hardcoded 200000.0 when
    networth.json was missing/unreadable OR its total was 0 -- and goal_timeline imports
    this exact function for the p0 that feeds the CANONICAL years_to_goal_p50, so a guessed
    corpus would be published as a measured projection. It returns None instead; the caller
    must refuse to publish rather than invent a starting corpus.
    """
    p = path or os.path.join(_ROOT, "outputs", "reports", "networth.json")
    try:
        import json
        total = float(json.load(open(p, encoding="utf-8")).get("total"))
    except Exception:
        return None
    return total if (total == total and total not in (float("inf"), float("-inf")) and total > 0) else None


def _real_sip():
    """The user's ACTUALLY-configured SIP + step-up (Rule #67: the income_store is the source),
    or the conservative default if none has been set yet."""
    try:
        from shared.income_store import get_sip
        s = get_sip()
        amt = float(s.get("amount") or 0)
        if amt > 0:
            return amt, float(s.get("stepup_pct") or 0), "income_store"
    except Exception:
        pass
    return 5000.0, 0.0, "default_assumption"


class CorpusUnavailableError(RuntimeError):
    """Net worth could not be determined, so no projection can be honestly published."""


def build(write: bool = True, monthly_sip=None, sip_growth_pct=None) -> dict:
    p0 = _current_corpus()
    if p0 is None:
        # Fail closed (Rule #1/#30): do not overwrite the last-good artifact with a
        # projection built on a guessed corpus. run_engine records this and the prior
        # artifact stays; system_health flags the staleness honestly.
        raise CorpusUnavailableError(
            "networth.json missing/zero — refusing to publish a fabricated FIRE projection")
    amt, step, sip_src = _real_sip()
    if monthly_sip is None:
        monthly_sip = amt
    else:
        sip_src = "explicit_arg"
    if sip_growth_pct is None:
        sip_growth_pct = step
    # BASE: the user's REAL configured SIP + step-up (or default) — the honest floor.
    base = [project(p0, monthly_sip, sip_growth_pct, y) for y in HORIZONS]
    # INCOME-GROWTH: same SIP start but rising 15%/yr (Lever-2 — the dominant variable).
    income = [project(p0, monthly_sip, 15.0, y) for y in HORIZONS]
    # HIGH-YIELD SLEEVE: 25% in REIT/InvIT (7%) -> blended yield lowers the corpus needed.
    yb = blended_yield(sleeve_weight=0.25)
    sleeve = [project(p0, monthly_sip, sip_growth_pct, y, yield_pct=yb) for y in HORIZONS]

    try:
        from shared.canonical import meta_block
        meta = meta_block("projection", "engines/analysis/fire_projection.py",
                          canonical_source="networth.json")
    except Exception:
        meta = {"artifact_type": "projection", "generated_by": "engines/analysis/fire_projection.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "assumptions": {
            "current_corpus": round(p0), "monthly_sip": monthly_sip,
            "sip_growth_pct": sip_growth_pct, "sip_source": sip_src,
            "mean_return_pct": MEAN_RETURN_PCT, "vol_pct": VOL_PCT,
            "equity_div_yield_pct": EQUITY_DIV_YIELD_PCT,
            "highyield_sleeve_yield_pct": HIGHYIELD_SLEEVE_YIELD_PCT,
            "inflation_pct": INFLATION_PCT, "n_sims": N_SIMS,
            "note": ("ASSUMPTIONS, not forecasts (Rule #65). Return mean/vol from long-run Nifty TR; "
                     "yields are sustainable-yield assumptions; target is TODAY'S value and inflates. "
                     "This is planning math + Monte-Carlo (sequence-of-return risk), NOT alpha."),
        },
        "target_monthly_today": TARGET_MONTHLY,
        "scenario_base_currentSIP_noincome_growth": base,
        "scenario_income_growth_15pct": income,
        "scenario_highyield_sleeve_25pct_reit_invit": sleeve,
        "verdict": _verdict(base, income),
    }
    if write:
        write_json(output_path("fire_projection.json", "reports"), out)
    return out


def _verdict(base: list, income: list) -> str:
    b10 = next((s for s in base if s["years"] == 10), None)
    i10 = next((s for s in income if s["years"] == 10), None)
    if not b10:
        return "insufficient scenarios"
    return (f"At current SIP, P(Rs 50k/mo in 10y) = {b10['prob_reach_target_pct']}%; even with 15%/yr "
            f"income growth = {i10['prob_reach_target_pct'] if i10 else '?'}%. The binding lever is "
            f"SIP size: reaching the goal in 10y needs ~Rs {b10['required_monthly_sip_for_target']:,.0f}/mo. "
            f"Income growth moves the needle far more than any market assumption.")


def _print(out: dict) -> None:
    a = out["assumptions"]
    print(f"FIRE PROJECTION ({out['generated']} IST) - target Rs {int(out['target_monthly_today']):,}/mo (today's value)")
    print(f"  corpus now Rs {a['current_corpus']:,} | SIP Rs {a['monthly_sip']:,.0f}/mo | "
          f"return {a['mean_return_pct']}%+/-{a['vol_pct']}% | yield {a['equity_div_yield_pct']}% | infl {a['inflation_pct']}%")
    for label, key in [("BASE (current SIP)", "scenario_base_currentSIP_noincome_growth"),
                       ("INCOME +15%/yr", "scenario_income_growth_15pct")]:
        print(f"  -- {label} --")
        for s in out[key]:
            print(f"    {s['years']:>2}y: P(Rs50k)={s['prob_reach_target_pct']:>4}%  "
                  f"corpus p50 Rs {s['corpus_p50']:,}  (need Rs {s['needed_corpus']:,})  "
                  f"req SIP Rs {s['required_monthly_sip_for_target']:,.0f}/mo")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
