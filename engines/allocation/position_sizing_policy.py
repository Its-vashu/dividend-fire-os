"""
POSITION SIZING POLICY A2 — sizing math on MEASURED numbers only,
NO new backtests. It reads the measured dip edge (dip_hold_oos.json: win rate + the timeout-loss
tail derived from the net) and the ladder cap (allocation_policy.json A1 = Rs 12,000), computes
full Kelly, adopts QUARTER-Kelly, and — because Kelly on this (inflated, drift/survivorship) win
rate is DEGENERATE (it demands leverage) — falls back to hard caps + ruin guards. Every clause
cites its artifact (Rule #65). Nothing auto-trades (Rule #57): sizing guides the OWNER's manual orders.

Key honest finding this file makes explicit: a 92.5% win rate with a fat -11% loss tail makes raw
Kelly ask for ~5x leverage. That is exactly why we DON'T size by Kelly here — quarter-Kelly is still
> 100%, so the BINDING rules are: no leverage, <=25% of the (tiny) ladder fund per position, a 25%
drawdown circuit breaker, a monthly loss budget, and profits sweeping to core (A1). The pre-registered
acceptance is a ruin test, not a return chase.

Outputs: outputs/reports/position_sizing_policy.json (_meta, Rule #67) + an A2 section appended to
docs/policy/CAPITAL_ALLOCATION_POLICY.md (marker-guarded so A1's writer never clobbers it).
"""
from __future__ import annotations

import os
import sys
import json
import math
import random
import statistics
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.live_quote import last_price

DIP_OOS = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
ALLOC_POLICY = os.path.join(_ROOT, "outputs", "reports", "allocation_policy.json")
POLICY_JSON = output_path("position_sizing_policy.json", "reports")
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")

# the ladder's actual universe (matches dip_hold_oos.py UNIVERSE)
LADDER_UNIVERSE = ["COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
                   "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
                   "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET"]

TARGET_PCT = 3.0
COST_PCT = 0.66
MAX_HOLD_SESSIONS = 180
KELLY_FRACTION = 0.25                 # QUARTER-Kelly (the adopted fraction)
CONCENTRATION_CAP = 0.25              # hard: <= 25% of ladder fund per position -> max 4 concurrent
STOCK_PORTFOLIO_CAP_PCT = 10.0        # Rule #40 red-flag: any single direct stock <= 10% of portfolio
DD_CIRCUIT_BREAKER = 0.25             # pause new ladder entries at 25% fund drawdown from peak
MONTHLY_LOSS_BUDGET_FRAC = 0.10       # pause entries for the month if realised loss >= 10% of fund
LOSS_CAP = 0.60                       # worst single-trade loss magnitude modelled (timeout tail)
RUIN_LOSS_LEVEL = 0.50               # "loses >= 50%"
RUIN_MAX_P = 1.0                     # acceptance: P(>=50% loss over 5y) <= 1%
EFFICIENCY_TOL = 0.10                # adopted terminal median >= 90% of fixed-fraction baseline
YEARS = 5
N_SIMS = 10000
SEED = 42


# ============================================================ Kelly (pure)
def kelly_position_fraction(p: float, W: float, L: float) -> float:
    """PURE full-Kelly POSITION fraction for a trade that returns +W (prob p) or -L (prob 1-p),
    W,L positive fractions. f* = (pW - qL)/(W*L). >1 => Kelly asks for LEVERAGE (degenerate)."""
    q = 1 - p
    if W <= 0 or L <= 0:
        return 0.0
    return (p * W - q * L) / (W * L)


def kelly_from_measured(win_pct: float, target_pct: float, net_pct: float,
                        cost_pct: float = COST_PCT) -> dict:
    """Derive p, W, the (implied) avg-loss tail L, and Kelly from the MEASURED dip numbers.
    W = target - cost (per win). L is BACKED OUT of the identity net = p*W + q*L (so the loss tail
    is measured, not assumed): L = (net - p*W)/q."""
    p = win_pct / 100.0
    q = 1 - p
    W = (target_pct - cost_pct) / 100.0
    net = net_pct / 100.0
    L_signed = (net - p * W) / q if q > 0 else 0.0     # negative (a loss)
    L = abs(L_signed)
    f_pos = kelly_position_fraction(p, W, L)
    return {"p": round(p, 4), "q": round(q, 4), "win_pct": win_pct,
            "avg_win_pct": round(W * 100, 3), "avg_loss_pct": round(L_signed * 100, 3),
            "odds_b": round(W / L, 4) if L > 0 else None,
            "full_kelly_position_fraction": round(f_pos, 3),
            "full_kelly_risk_fraction": round(f_pos * L, 3),
            "quarter_kelly_position_fraction": round(f_pos * KELLY_FRACTION, 3),
            "degenerate_leverage": bool(f_pos * KELLY_FRACTION > 1.0)}


# ============================================================ min-ticket feasibility (pure given prices)
def min_ticket_table(prices: dict, per_position_budget: float) -> dict:
    """Which universe names are buyable in WHOLE shares within the per-position budget? PURE."""
    rows, buyable = [], []
    for sym, px in sorted(prices.items(), key=lambda kv: (kv[1] is None, kv[1] or 0)):
        if px is None or px <= 0:
            rows.append({"symbol": sym, "price": None, "whole_shares": 0, "buyable": False}); continue
        shares = int(per_position_budget // px)
        ok = shares >= 1
        rows.append({"symbol": sym, "price": round(px, 2), "whole_shares": shares, "buyable": ok})
        if ok:
            buyable.append(sym)
    return {"per_position_budget": round(per_position_budget), "rows": rows,
            "buyable": buyable, "n_buyable": len(buyable), "n_universe": len(prices)}


# ============================================================ ruin Monte-Carlo (pure, seeded)
def ruin_mc(fund0: float, cap: float, per_pos_frac: float, n_slots: int, p_win: float,
            W: float, loss_mean: float, use_guards: bool, rounds: int,
            n_sims: int = N_SIMS, seed: int = SEED) -> dict:
    """PURE + seeded. Round-based: each round opens n_slots positions (each per_pos_frac of the
    fund), resolves them from the measured dist (win +W; loss ~ Exp(mean=loss_mean) capped at
    LOSS_CAP — a FAT tail to stress ruin), sweeps profit above `cap` to core (A1). Guards are
    TEMPORARY PAUSES (faithful to the clauses, not permanent stops): the monthly loss budget pauses
    NEW entries for the REST of the month (resumes next month); the 25% drawdown circuit breaker
    pauses NEW entries for ~1 month (until the next GTE review clears the variance-driven DD on the
    satellite). Reports P(fund ever <= 50% of start)."""
    rng = random.Random(seed)
    rpm = max(1, int(round(rounds / (YEARS * 12.0))))   # rounds per month
    cooldown = rpm                                       # breaker pause ~ 1 month (GTE review cadence)
    ruin = 0
    terminals, swepts, mdds = [], [], []
    for _ in range(n_sims):
        fund = peak = minf = fund0
        swept = 0.0
        pause_until = 0            # absolute round index entries are paused until (circuit breaker)
        month_loss = 0.0
        month_paused = False       # monthly-loss-budget pause (resets each month)
        for r in range(rounds):
            if r % rpm == 0:       # month boundary -> reset the monthly budget + its pause
                month_loss = 0.0
                month_paused = False
            paused = use_guards and (r < pause_until or month_paused)
            if not paused:
                pos = per_pos_frac * fund
                pl = rloss = 0.0
                for _k in range(n_slots):
                    if rng.random() < p_win:
                        pl += pos * W
                    else:
                        lf = min(LOSS_CAP, rng.expovariate(1.0 / loss_mean))
                        pl -= pos * lf
                        rloss += pos * lf
                fund += pl
                if fund > cap:
                    swept += fund - cap
                    fund = cap
                month_loss += rloss
                if fund <= 0:
                    fund = 0.0
                    minf = 0.0
                    break
                if use_guards:
                    if fund <= (1 - DD_CIRCUIT_BREAKER) * peak:
                        pause_until = r + 1 + cooldown          # ~1-month review pause
                    elif month_loss >= MONTHLY_LOSS_BUDGET_FRAC * fund:
                        month_paused = True                     # pause rest of THIS month
            minf = min(minf, fund)
            peak = max(peak, fund)
        if minf <= (1 - RUIN_LOSS_LEVEL) * fund0:
            ruin += 1
        terminals.append(fund + swept)
        swepts.append(swept)
        mdds.append(round((1 - minf / fund0) * 100, 1))
    terminals.sort()
    return {"p_ruin_50pct": round(100.0 * ruin / n_sims, 3),
            "terminal_total_median": round(statistics.median(terminals)),
            "swept_to_core_median": round(statistics.median(swepts)),
            "max_drawdown_p95_pct": round(sorted(mdds)[int(0.95 * len(mdds))], 1),
            "pause_semantics": "monthly budget = rest-of-month; breaker = ~1-month GTE-review pause (not a permanent stop)",
            "n_sims": n_sims, "rounds": rounds, "use_guards": use_guards}


# ============================================================ prices (network inside fn)
def _fetch_prices(symbols=LADDER_UNIVERSE) -> dict:
    """{symbol: live price or None} via the validated quote boundary (B2).

    Was `float(px) if px else None` on fast_info.last_price — NaN is TRUTHY, so a NaN
    quote survived and then blew up `int(budget // nan)` in min_ticket_table (or, worse,
    would have been sized on). shared.live_quote maps NaN/inf/<=0/missing to None, and
    min_ticket_table already treats None as NOT buyable — the symbol is skipped, never
    sized on a hole. No stored/previous price is ever substituted.
    """
    return {s: last_price(s) for s in symbols}


# ============================================================ build
def build(write: bool = True, prices: dict = None) -> dict:
    dip = json.load(open(DIP_OOS, encoding="utf-8"))
    row = next(r for r in dip["results"] if r["target_pct"] == TARGET_PCT)
    full = row["full"]
    recent = row["second_half"]
    ladder_cap = json.load(open(ALLOC_POLICY, encoding="utf-8"))["policy"]["2_ladder_fund_sizing"][
        "measured_values"]["ladder_cap_now"]

    # (1a) Kelly on the MEASURED edge (full sample headline + recent-half conservative)
    kelly_full = kelly_from_measured(full["win_rate_pct"], TARGET_PCT, full["net_pct_per_trade"])
    kelly_recent = kelly_from_measured(recent["win_rate_pct"], TARGET_PCT, recent["net_pct_per_trade"])

    # adopted per-position = min(quarter-Kelly, concentration cap). Quarter-Kelly is degenerate
    # (>100% = leverage) -> the concentration cap binds. This IS the honest result.
    qk = kelly_full["quarter_kelly_position_fraction"]
    per_pos_frac = round(min(qk, CONCENTRATION_CAP), 4)
    max_concurrent = int(1.0 // per_pos_frac)
    per_position_rs = round(per_pos_frac * ladder_cap)

    # (1b) min-ticket feasibility at the per-position budget
    if prices is None:
        prices = _fetch_prices()
    feas = min_ticket_table(prices, per_position_rs)

    # ---- PRE-REGISTERED ACCEPTANCE (written BEFORE the MC is run) ----
    prereg = {
        "stated_before_run": True,
        "rules": [
            f"RUIN: P(ladder fund loses >= {int(RUIN_LOSS_LEVEL*100)}% over {YEARS}y) <= {RUIN_MAX_P}% "
            "under the adopted rules (quarter-Kelly-capped size + 25% DD circuit breaker + 10%/mo loss "
            "budget + profits sweep to core).",
            f"EFFICIENCY: adopted terminal median >= (1-{EFFICIENCY_TOL:.0%}) x the fixed-fraction "
            "baseline (the guards must not cost much).",
        ],
        "adopt_if": "BOTH rules pass; else report which fails and current sizing stands.",
        "metric": "round-based Monte-Carlo of the ladder fund over 5y on the measured trade distribution "
                  "(win +2.34%, loss ~Exp(mean=|measured avg loss|) capped -60%).",
    }

    # ---- compute (after the rules are fixed) ----
    W = kelly_full["avg_win_pct"] / 100.0
    loss_mean = abs(kelly_full["avg_loss_pct"]) / 100.0
    p_win = kelly_full["p"]
    rounds = int(round((252.0 / full["avg_days_to_resolve"]) * YEARS))   # ~18/yr * 5
    adopted = ruin_mc(ladder_cap, ladder_cap, per_pos_frac, max_concurrent, p_win, W, loss_mean,
                      use_guards=True, rounds=rounds)
    baseline = ruin_mc(ladder_cap, ladder_cap, per_pos_frac, max_concurrent, p_win, W, loss_mean,
                       use_guards=False, rounds=rounds)
    ruin_pass = adopted["p_ruin_50pct"] <= RUIN_MAX_P
    eff_pass = adopted["terminal_total_median"] >= (1 - EFFICIENCY_TOL) * baseline["terminal_total_median"]
    adopt = bool(ruin_pass and eff_pass)
    fails = [] if adopt else ([] if ruin_pass else ["RUIN"]) + ([] if eff_pass else ["EFFICIENCY"])

    monthly_loss_budget_rs = round(MONTHLY_LOSS_BUDGET_FRAC * ladder_cap)

    # ---- the clauses, each citing its artifact (Rule #65) ----
    policy = {
        "1_ladder_sleeve_sizing": {
            "clause": (f"Ladder fund Rs {ladder_cap:,} (A1). Full Kelly on the MEASURED edge (win "
                       f"{full['win_rate_pct']}%, avg win +{kelly_full['avg_win_pct']}%, avg loss "
                       f"{kelly_full['avg_loss_pct']}% incl the 180-session timeout tail) = position "
                       f"fraction {kelly_full['full_kelly_position_fraction']} -> that is >1 = LEVERAGE, "
                       "degenerate (the 92.5% win rate is drift/survivorship, not a real edge, per A1). "
                       f"Quarter-Kelly = {qk} (still > 1). So Kelly is NON-BINDING; the concentration cap "
                       f"governs: per-position <= {int(CONCENTRATION_CAP*100)}% of the ladder fund = Rs "
                       f"{per_position_rs:,}, MAX {max_concurrent} concurrent positions, no leverage."),
            "cite": "dip_hold_oos.json (win_rate 92.5%, net 1.32%, max_hold 180) + allocation_policy.json A1 (ladder cap)",
            "measured_values": {"kelly_full": kelly_full, "kelly_recent_half": kelly_recent,
                                "per_position_fraction": per_pos_frac, "per_position_rs": per_position_rs,
                                "max_concurrent": max_concurrent},
        },
        "1b_min_ticket_feasibility": {
            "clause": (f"At Rs {per_position_rs:,}/position, {feas['n_buyable']}/{feas['n_universe']} "
                       "universe names are buyable in whole shares. "
                       + ("HONEST: the affordable subset is narrow and PSU/energy-heavy — the ladder cannot "
                          "diversify beyond cheap names, so it is a token/learning allocation, not a "
                          "sizeable strategy." if feas["n_buyable"] < 8 else
                          "The affordable subset skews to cheaper PSU/energy names (expensive quality names "
                          "like MARUTI/TITAN/HAL fall outside one position) — a concentration to note.")),
            "cite": ("live yfinance prices via shared/live_quote.py (validated this run; a symbol "
                     "without a trustworthy quote is counted NOT buyable, never sized on) + "
                     "LADDER_UNIVERSE (= dip_hold_oos.py universe)"),
            "measured_values": {"buyable": feas["buyable"], "n_buyable": feas["n_buyable"],
                                "not_buyable": [r["symbol"] for r in feas["rows"] if not r["buyable"]]},
        },
        "2_core_sleeves": {
            "clause": ("Index/global FUNDS need no per-name sizing (they are diversified vehicles). HARD "
                       f"RULE for any DIRECT stock (core or ladder): <= {STOCK_PORTFOLIO_CAP_PCT:.0f}% of "
                       "TOTAL portfolio — the Rule #40 single-stock red-flag threshold."),
            "cite": "Rule #40 (single-stock concentration red flag; portfolio_risk_engine.py alerts)",
            "measured_values": {"single_stock_cap_pct": STOCK_PORTFOLIO_CAP_PCT},
        },
        "3_ruin_guards": {
            "clause": (f"Binding ruin guards: (a) MONTHLY loss budget = {int(MONTHLY_LOSS_BUDGET_FRAC*100)}% "
                       f"of the ladder fund (Rs {monthly_loss_budget_rs:,}) — breach pauses new entries for "
                       f"the month; (b) CIRCUIT BREAKER — if ladder fund drawdown > {int(DD_CIRCUIT_BREAKER*100)}% "
                       "from peak, ALL new ladder entries pause until a GTE review run; (c) ladder PROFITS "
                       "sweep to core per A1 — the ladder is NEVER re-sized up on a hot streak."),
            "cite": "A1 (profits sweep) + Rule #60 (protect capital) + this file's pre-registered ruin MC",
            "measured_values": {"monthly_loss_budget_rs": monthly_loss_budget_rs,
                                "dd_circuit_breaker_pct": DD_CIRCUIT_BREAKER * 100},
        },
    }

    acceptance = {
        "adopted_rules_mc": adopted, "fixed_fraction_baseline_mc": baseline,
        "ruin_threshold_pct": RUIN_MAX_P, "ruin_pass": ruin_pass,
        "efficiency_tolerance": EFFICIENCY_TOL, "efficiency_pass": eff_pass,
        "adopt": adopt, "fails": fails,
    }

    try:
        from shared.canonical import meta_block
        meta = meta_block("policy", "engines/allocation/position_sizing_policy.py",
                          canonical_source="dip_hold_oos.json")
    except Exception:
        meta = {"artifact_type": "policy", "generated_by": "engines/allocation/position_sizing_policy.py"}

    out = {
        "_meta": meta, "policy_id": "A2",
        "title": "Position Sizing Policy A2 (ladder Kelly->caps, core 10% rule, ruin guards)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED" if adopt else f"REJECTED — fails: {', '.join(fails)}",
        "frame": "Sizing on measured numbers; advisory only, owner executes manually (Rule #57). No new backtests.",
        "sources": {"dip_hold_oos": "outputs/reports/dip_hold_oos.json",
                    "allocation_policy": "outputs/reports/allocation_policy.json",
                    "goal_timeline": "outputs/reports/goal_timeline.json (ladder_subreport)",
                    "live_prices": ("yfinance fast_info via shared/live_quote.py (validated this run: "
                                    "NaN/inf/<=0/missing -> no price; no stored fallback)")},
        "pre_registered_acceptance": prereg, "acceptance_result": acceptance,
        "min_ticket_feasibility": feas, "policy": policy,
        "execution_note": "Nothing auto-trades (Rule #57). Sizing guides the owner's manual orders only.",
        "verdict": (
            f"A2 {'ADOPTED' if adopt else 'REJECTED ('+', '.join(fails)+')'}: full Kelly = "
            f"{kelly_full['full_kelly_position_fraction']} (LEVERAGE, degenerate), quarter-Kelly {qk} still "
            f">1 -> concentration cap binds: <= {int(CONCENTRATION_CAP*100)}%/position (Rs {per_position_rs:,}), "
            f"max {max_concurrent} concurrent. Min-ticket: {feas['n_buyable']}/{feas['n_universe']} buyable. "
            f"Ruin MC: P(>=50% loss/5y) = {adopted['p_ruin_50pct']}% (bar <= {RUIN_MAX_P}%); terminal median "
            f"Rs {adopted['terminal_total_median']:,} vs baseline Rs {baseline['terminal_total_median']:,}. "
            f"Core: any single stock <= {STOCK_PORTFOLIO_CAP_PCT:.0f}% (Rule #40). Guards: 25% DD breaker + "
            f"Rs {monthly_loss_budget_rs:,}/mo loss budget + profits sweep to core."
        ),
    }
    if write:
        write_json(POLICY_JSON, out)
        _append_md(out)
    return out


# ============================================================ MD (marker-guarded A2 section)
A2_START = "<!-- A2:START -->"
A2_END = "<!-- A2:END -->"


def _append_md(out: dict) -> None:
    a = out["acceptance_result"]
    k = out["policy"]["1_ladder_sleeve_sizing"]["measured_values"]["kelly_full"]
    feas = out["min_ticket_feasibility"]
    body = [A2_START, "",
            "## A2 — Position Sizing Policy", "",
            f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  "
            "Advisory only (Rule #57). Sizing on measured numbers; every clause cites its artifact (Rule #65).", "",
            f"- **Kelly (measured):** win {k['win_pct']}%, avg win +{k['avg_win_pct']}%, avg loss "
            f"{k['avg_loss_pct']}% (incl. the 180-session timeout tail) → full Kelly position fraction "
            f"**{k['full_kelly_position_fraction']}** = *leverage, degenerate* (the win rate is drift/"
            f"survivorship, not a real edge — A1). Quarter-Kelly {k['quarter_kelly_position_fraction']} is "
            "still > 1, so Kelly is **non-binding**.",
            f"- **Adopted ladder sizing:** ≤ 25% of the Rs 12,000 ladder fund per position "
            f"(Rs {out['policy']['1_ladder_sleeve_sizing']['measured_values']['per_position_rs']:,}), "
            f"**max {out['policy']['1_ladder_sleeve_sizing']['measured_values']['max_concurrent']} concurrent**, "
            "no leverage.",
            f"- **Min-ticket feasibility:** {feas['n_buyable']}/{feas['n_universe']} universe names buyable in "
            f"whole shares at that budget → {', '.join(feas['buyable'][:12])}{'…' if feas['n_buyable']>12 else ''}.",
            f"- **Core:** any single direct stock ≤ 10% of total portfolio (Rule #40).",
            f"- **Ruin guards:** 25% drawdown circuit breaker (pause → GTE review); "
            f"Rs {out['policy']['3_ruin_guards']['measured_values']['monthly_loss_budget_rs']:,}/mo loss budget; "
            "profits sweep to core (A1), never re-size ladder up.",
            f"- **Pre-registered acceptance:** P(≥50% loss over 5y) = **{a['adopted_rules_mc']['p_ruin_50pct']}%** "
            f"(bar ≤ {a['ruin_threshold_pct']}%) → {'PASS' if a['ruin_pass'] else 'FAIL'}; terminal median "
            f"Rs {a['adopted_rules_mc']['terminal_total_median']:,} vs baseline "
            f"Rs {a['fixed_fraction_baseline_mc']['terminal_total_median']:,} → "
            f"{'PASS' if a['efficiency_pass'] else 'FAIL'}. **{out['status']}.**",
            "", f"> **Verdict:** {out['verdict']}", "",
            "_Regenerated by engines/allocation/position_sizing_policy.py; do not hand-edit._", "", A2_END]
    section = "\n".join(body) + "\n"
    existing = ""
    if os.path.exists(POLICY_MD):
        existing = open(POLICY_MD, encoding="utf-8").read()
    if A2_START in existing and A2_END in existing:
        pre = existing[:existing.index(A2_START)]
        post = existing[existing.index(A2_END) + len(A2_END):]
        new = pre + section + post
    else:
        new = (existing.rstrip() + "\n\n" if existing else "") + section
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(new)


def _print(out: dict) -> None:
    print(f"POSITION SIZING POLICY A2 — {out['status']}")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
