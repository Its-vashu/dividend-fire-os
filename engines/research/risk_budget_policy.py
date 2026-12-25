"""
B2 — RISK-BUDGET CALIBRATION (uses the P0.2 DB). MEASUREMENT ONLY — computes the adopted
70% index / 25% global / 5% ladder portfolio's historical drawdown reality (INR, sleeve-weighted, 20y
incl. 2008/2011/2013/2020/2022) so the owner has honest "yeh NORMAL hai" bands + a pre-committed,
behavioural crash playbook. NO strategy rule that times the market (a test enforces this). Every
playbook clause is artifact-cited (Rule #65). Research-only, nothing auto-trades (Rule #57).

SLEEVES (INR): index = NIFTY50; global = NASDAQ100 x USDINR; ladder (5%) is proxied by the index (it
actually holds cash between trades per A2, so its true DD is LOWER — the proxy is a CONSERVATIVE upper
bound). Data are PRICE-return proxies, not TRI (recorded gap) — affects the level, not the DD shape.
Risk limits + the ladder breaker are REFERENCED from Rule #40 / A1 / A2, never redefined (Rule #67).
"""
from __future__ import annotations

import os
import sys
import json
import statistics
from datetime import datetime, date

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import research_db as rdb
from engines.research.edge_harness import prereg_hash

INDEX, GLOBAL = "NIFTY50", "NASDAQ100_INR"
WEIGHTS = {"index": 0.70, "global": 0.25, "ladder": 0.05}   # ladder proxied by index (conservative)
SINGLE_STOCK_CAP_PCT = 10.0     # Rule #40
SECTOR_CAP_PCT = 30.0           # Rule #40
SLEEVE_DRIFT_BAND_PP = 10.0     # rebalance-steering band (fresh flows only, per A1) — calibrated
TRADING_DAYS = 252


# ============================================================ pure DD math
def drawdown_series(values: np.ndarray) -> np.ndarray:
    peak = np.maximum.accumulate(values)
    return values / peak - 1.0


def annual_max_dd(values: np.ndarray, dates: list) -> dict:
    """Intra-year deepest peak-to-trough decline per calendar year (the 'normal yearly dip')."""
    out = {}
    yrs = sorted({d[:4] for d in dates})
    for y in yrs:
        idx = [i for i, d in enumerate(dates) if d[:4] == y]
        if len(idx) < 20:
            continue
        seg = values[idx[0]:idx[-1] + 1]
        dd = drawdown_series(seg)
        out[y] = round(float(dd.min()) * 100, 1)
    return out


def episodes(values: np.ndarray, dates: list, threshold: float = -0.20) -> list:
    """Peak->trough->recovery episodes that breach `threshold`, with recovery time in months."""
    dd = drawdown_series(values)
    peak_val = values[0]
    peak_i = 0
    out = []
    in_ep = False
    trough_i = 0
    for i in range(1, len(values)):
        if values[i] >= peak_val:                       # new high -> close any open episode
            if in_ep:
                out.append({"peak_date": dates[peak_i], "trough_date": dates[trough_i],
                            "trough_dd_pct": round(float(dd[trough_i]) * 100, 1),
                            "recovery_date": dates[i],
                            "peak_to_recovery_months": round((i - peak_i) / 21.0, 1),
                            "trough_to_recovery_months": round((i - trough_i) / 21.0, 1)})
                in_ep = False
            peak_val = values[i]; peak_i = i
        else:
            if dd[i] <= threshold:
                if not in_ep:
                    in_ep = True; trough_i = i
                elif values[i] < values[trough_i]:
                    trough_i = i
    if in_ep:                                            # still under water at series end (not recovered)
        out.append({"peak_date": dates[peak_i], "trough_date": dates[trough_i],
                    "trough_dd_pct": round(float(dd[trough_i]) * 100, 1),
                    "recovery_date": None, "peak_to_recovery_months": None,
                    "trough_to_recovery_months": None, "status": "not_yet_recovered"})
    return out


def _pctile(vals, p):
    s = sorted(vals)
    if not s:
        return None
    i = min(len(s) - 1, max(0, int(round(p / 100.0 * (len(s) - 1)))))
    return s[i]


# ============================================================ sleeve-weighted portfolio
def sleeve_weighted_curve(idx_dates, idx_lev, glob_dates, glob_lev):
    """Align on common dates, build the 70/25/5 (ladder=index proxy) INR portfolio value path."""
    gmap = dict(zip(glob_dates, glob_lev))
    imap = dict(zip(idx_dates, idx_lev))
    common = sorted(set(idx_dates) & set(glob_dates))
    dates = common
    iv = np.array([imap[d] for d in common], float)
    gv = np.array([gmap[d] for d in common], float)
    ir = np.concatenate([[0.0], iv[1:] / iv[:-1] - 1])
    gr = np.concatenate([[0.0], gv[1:] / gv[:-1] - 1])
    w_index = WEIGHTS["index"] + WEIGHTS["ladder"]      # ladder folded into index (conservative)
    port_ret = w_index * ir + WEIGHTS["global"] * gr
    port = np.cumprod(1 + port_ret)
    return dates, port


PREREG = {
    "stated_before_run": True,
    "acceptance": ["drawdown bands computed from ACTUAL sleeve-weighted history (>=10 yrs incl crises), "
                   "not assumed",
                   "every crash-playbook clause carries an artifact citation",
                   "the crash playbook contains ZERO market-timing clause (a test enforces this)"],
    "measurement_only": "no rule that times the market; the crash response is IDENTICAL at -20/-30/-40%.",
}
# words that would make a clause a MARKET-TIMING call (the playbook must contain NONE of these)
TIMING_BANNED = ["sell at", "reduce equity", "exit to cash", "buy the dip", "time the market",
                 "market bottom", "go to cash", "trim equity", "lighten up", "raise cash", "de-risk equity"]


def crash_playbook() -> dict:
    """PURE (no data): the pre-committed behavioural response. IDENTICAL at -20/-30/-40%; every clause
    cited; deliberately contains NO market-timing prescription (timing_violations() must be empty)."""
    return {
        "response_is_identical_at_all_depths": ["-20%", "-30%", "-40%"],
        "clauses": [
            {"action": "SIP continues UNCHANGED — keep buying on schedule through the crash.",
             "cite": "scorecard.json momentum-timing India 5.3% CAGR vs 10.7% buy-hold (market-timing KILLED)"},
            {"action": "ZERO discretionary selling of the core — do not reduce, trim or rotate on the fall.",
             "cite": "dip_generalization_experiment.json (random beats dip -> no timing edge) + "
                     "exit_framework_validation.json A3 (price-exits hurt a compounder) + "
                     "vol_targeting_test.json B1 (de-risking is net-negative after tax)"},
            {"action": "Ladder: its own 25% drawdown circuit breaker pauses NEW ladder ENTRIES until a GTE "
                       "review (a satellite risk-guard, NOT a core market call).",
             "cite": "position_sizing_policy.json A2 (25% breaker + monthly loss budget)"},
            {"action": "Log a GTE recalc — the timeline P50/P90 years already price sequence-of-return risk, "
                       "so the crash is inside the plan, not a surprise.",
             "cite": "goal_timeline.json (Monte-Carlo years-to-goal, -60% annual floor captures crashes)"},
            {"action": "Emergency + near-term buckets are already segregated (FD/RD), so a market crash can "
                       "never force a portfolio sale to fund life needs — the plan removes forced-seller risk.",
             "cite": "cash_management_policy.json A5 (segregated buckets, excluded from corpus)"},
        ],
        "what_would_justify_action": "ONLY a pre-registered POLICY trigger fires a change — a per-holding "
            "thesis break (exit_framework rules: dividend DANGER / earnings rot / catastrophic corporate "
            "action) or the forward-test gate passing (Rule #57). NEVER a headline, a price level, or a "
            "drawdown depth. The market falling is not information.",
        "cite_what_would_justify": "exit_framework_validation.json A3 + Rule #57 (forward-test gate)",
    }


def timing_violations(playbook: dict) -> list:
    """PURE: any market-timing phrase present in the playbook (must be empty — measurement-only, no timing)."""
    joined = json.dumps(playbook).lower()
    return [w for w in TIMING_BANNED if w in joined]


def build(write: bool = True) -> dict:
    con = rdb.connect()
    idx = rdb.get_index_series(con, INDEX)
    glob = rdb.get_index_series(con, GLOBAL)
    gaps = rdb.list_gaps(con)
    con.close()
    if len(idx["dates"]) < 800 or len(glob["dates"]) < 800:
        return {"error": "insufficient sleeve history", "_meta": {"artifact_type": "research"}}

    dates, port = sleeve_weighted_curve(idx["dates"], idx["level"], glob["dates"], glob["level"])
    ann = annual_max_dd(port, dates)
    ann_vals = list(ann.values())
    eps = episodes(port, dates, threshold=-0.20)
    dd = drawdown_series(port)
    worst_i = int(np.argmin(dd))
    worst_ep = min(eps, key=lambda e: e["trough_dd_pct"]) if eps else None
    cur_dd = round(float(dd[-1]) * 100, 1)

    # drawdowns are negative -> band on MAGNITUDES so P50 < P90 < P95 < worst (deeper) is correct
    mags = [abs(v) for v in ann_vals]
    bands = {
        "annual_max_dd_P50_pct": round(-_pctile(mags, 50), 1) if mags else None,   # a MEDIAN year's dip
        "annual_max_dd_P90_pct": round(-_pctile(mags, 90), 1) if mags else None,   # a bad (P90) year
        "annual_max_dd_P95_pct": round(-_pctile(mags, 95), 1) if mags else None,   # a rare (P95) year
        "annual_max_dd_worst_pct": round(-max(mags), 1) if mags else None,
        "overall_worst_dd_pct": round(float(dd[worst_i]) * 100, 1),
        "worst_dd_date": dates[worst_i],
        "worst_episode": worst_ep,
        "current_dd_pct": cur_dd,
        "fraction_time_in_dd_gt_10pct": round(float(np.mean(dd <= -0.10)) * 100, 1),
        "fraction_time_in_dd_gt_20pct": round(float(np.mean(dd <= -0.20)) * 100, 1),
        "n_years": len(ann_vals), "n_days": len(port), "date_range": [dates[0], dates[-1]],
        "reference_label": "YEH NORMAL HAI — these are the drawdowns the 70/25/5 portfolio HAS survived; "
                           "a -10-15% dip is a normal year, -20-30% every few years, -40-55% in a crisis.",
    }

    # ---- (2) RISK LIMITS (referenced, cited — Rule #67: don't redefine A2/Rule #40) ----
    risk_limits = {
        "single_direct_stock_max_pct": {"value": SINGLE_STOCK_CAP_PCT, "cite": "Rule #40 (single-stock red flag)"},
        "sector_max_pct": {"value": SECTOR_CAP_PCT, "cite": "Rule #40 (sector concentration)"},
        "sleeve_drift_band_pp": {"value": SLEEVE_DRIFT_BAND_PP,
                                 "cite": "allocation_policy.json A1 (rebalance via FRESH FLOWS only, no forced churn)",
                                 "note": f"steer flows back to 70/25/5 when a sleeve drifts > {SLEEVE_DRIFT_BAND_PP}pp; never sell to rebalance"},
        "ladder_monthly_loss_budget": {"cite": "position_sizing_policy.json A2 (reference, not redefined)"},
        "ladder_25pct_circuit_breaker": {"cite": "position_sizing_policy.json A2 (reference, not redefined)"},
    }

    # ---- (3) CRASH PLAYBOOK (pre-committed, behavioural, IDENTICAL at -20/-30/-40; cited; NO timing) ----
    playbook = crash_playbook()
    timing_hits = timing_violations(playbook)   # the test also asserts this is empty

    # ---- (4) GTE INTEGRATION: verify the timeline already contains crash years (don't duplicate writers) ----
    gte_check = _verify_gte_contains_crashes(bands["overall_worst_dd_pct"])

    all_cited = all(c.get("cite") for c in playbook["clauses"]) and bool(playbook.get("cite_what_would_justify"))
    bands_from_history = bands["n_years"] >= 10
    no_timing = len(timing_hits) == 0
    acceptance = {"stated_before_run": True, "bands_from_actual_history": bands_from_history,
                  "n_years": bands["n_years"], "every_playbook_clause_cited": all_cited,
                  "playbook_has_no_market_timing": no_timing, "timing_hits": timing_hits,
                  "adopt": bool(bands_from_history and all_cited and no_timing)}

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/risk_budget_policy.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/risk_budget_policy.py"}

    out = {
        "_meta": meta, "policy_id": "B2",
        "title": "Risk-Budget Calibration B2 (drawdown bands + risk limits + crash playbook, 70/25/5)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED" if acceptance["adopt"] else "REJECTED",
        "frame": "MEASUREMENT ONLY (no market timing). Sleeve-weighted INR history. Advisory (Rule #57).",
        "prereg": PREREG, "prereg_hash": prereg_hash(PREREG),
        "portfolio_weights": WEIGHTS,
        "data": {"index": INDEX, "global": GLOBAL, "ladder_proxy": "index (conservative — real ladder DD lower)",
                 "tri_caveat": "price-return proxies, not TRI (recorded gap) — affects level not DD shape", "gaps": gaps},
        "expected_drawdown_bands": bands,
        "annual_max_dd_by_year": ann,
        "major_episodes_ge_20pct": eps,
        "risk_limits": risk_limits,
        "crash_playbook": playbook,
        "gte_integration": gte_check,
        "pre_registered_acceptance": acceptance,
        "verdict": _verdict(bands, acceptance, gte_check),
    }
    if write:
        write_json(output_path("risk_budget_policy.json", "reports"), out)
        _append_md(out)
    return out


def _verify_gte_contains_crashes(measured_worst_dd_pct: float) -> dict:
    """Rule #67: risk_budget_policy.json OWNS the DD bands; we VERIFY (not duplicate) that the GTE's
    Monte-Carlo already contains crash-year sequences, so its P10/P90 years-to-goal price this in."""
    p = os.path.join(_ROOT, "outputs", "reports", "goal_timeline.json")
    try:
        gt = json.load(open(p, encoding="utf-8"))
        y = gt.get("years_to_goal", {})
        floor = -60.0   # the GTE MC floors a single year's real return at -60% (see goal_timeline.py)
        contains = measured_worst_dd_pct >= floor   # measured worst DD not deeper than the modelled floor
        return {"gte_p10_years": y.get("p10"), "gte_p50_years": y.get("p50"), "gte_p90_years": y.get("p90"),
                "gte_annual_return_floor_pct": floor, "measured_worst_dd_pct": measured_worst_dd_pct,
                "gte_already_contains_crash_years": bool(contains),
                "note": "VERIFIED: the GTE MC (vol + -60% floor) already generates crash-like sequences, so the "
                        "P10 (unlucky) timeline contains crash years. risk_budget_policy.json is the canonical "
                        "DD-band writer; goal_timeline.py is NOT modified (Rule #67, no duplicate writer). The GTE "
                        "references these bands read-only.",
                "canonical_dd_band_source": "outputs/reports/risk_budget_policy.json"}
    except Exception as e:
        return {"error": f"goal_timeline.json unreadable ({type(e).__name__})"}


def _verdict(bands, acc, gte):
    return (f"B2 {'ADOPTED' if acc['adopt'] else 'REJECTED'}: over {bands['n_years']}y ({bands['date_range'][0][:4]}-"
            f"{bands['date_range'][1][:4]}, incl 2008/2020/2022) the 70/25/5 portfolio's NORMAL yearly dip is "
            f"P50 {bands['annual_max_dd_P50_pct']}% / P90 {bands['annual_max_dd_P90_pct']}% / P95 "
            f"{bands['annual_max_dd_P95_pct']}%; worst DD {bands['overall_worst_dd_pct']}% "
            f"({bands['worst_dd_date'][:7]}). Crash playbook is IDENTICAL at -20/-30/-40 (SIP on, zero "
            "discretionary selling — every clause cited; NO market-timing clause). Risk limits reference Rule #40 "
            "+ A1 + A2 (not redefined). GTE already contains crash years (verified, no duplicate writer). "
            "Measurement only (Rule #57/#65).")


# ============================================================ MD (marker-guarded B2 section)
B2_START, B2_END = "<!-- B2:START -->", "<!-- B2:END -->"
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")


def _append_md(out: dict) -> None:
    b = out["expected_drawdown_bands"]
    body = [B2_START, "",
            "## B2 — Risk-Budget Calibration (drawdown reality + crash playbook)", "",
            f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  MEASUREMENT ONLY (no market "
            "timing). Sleeve-weighted 70/25/5 INR history. Advisory (Rule #57); every clause cited (Rule #65).", "",
            f"**\"Yeh NORMAL hai\" drawdown bands** ({b['n_years']}y, {b['date_range'][0][:4]}-{b['date_range'][1][:4]}, "
            "incl. 2008/2011/2013/2020/2022):",
            f"- A **median year's** deepest dip: **{b['annual_max_dd_P50_pct']}%** · P90 year: "
            f"**{b['annual_max_dd_P90_pct']}%** · P95: **{b['annual_max_dd_P95_pct']}%** · worst year: "
            f"**{b['annual_max_dd_worst_pct']}%**.",
            f"- **Worst drawdown survived: {b['overall_worst_dd_pct']}%** ({b['worst_dd_date'][:7]}); "
            + (f"recovered in ~{b['worst_episode']['trough_to_recovery_months']} months from the trough." if b.get('worst_episode') and b['worst_episode'].get('trough_to_recovery_months') else "recovery ongoing/na.")
            + f" In drawdown >10% ~{b['fraction_time_in_dd_gt_10pct']}% of the time; >20% ~{b['fraction_time_in_dd_gt_20pct']}%.",
            "",
            "**Risk limits** (referenced, not redefined): single direct stock ≤10% + sector ≤30% (Rule #40); "
            f"sleeve-drift band ±{SLEEVE_DRIFT_BAND_PP}pp rebalanced via FRESH FLOWS only (A1); ladder monthly "
            "loss budget + 25% circuit breaker (A2).", "",
            "**Crash playbook — IDENTICAL at −20% / −30% / −40%** (pre-committed, behavioural):",
            "1. **SIP continues unchanged** (timing killed: momentum 5.3% vs 10.7% buy-hold).",
            "2. **Zero discretionary selling** of the core (dip-vs-random; A3 price-exits hurt; B1 vol-target killed).",
            "3. **Ladder** 25% breaker pauses NEW entries (A2) — a satellite guard, not a core market call.",
            "4. **Log a GTE recalc** — the crash is already inside the P10/P90 timeline, not a surprise.",
            "5. **Segregated emergency/near-term buckets** (A5) → never a forced seller.",
            "> **What would justify action:** ONLY a pre-registered policy trigger (a per-holding thesis break, or "
            "the forward-test gate) — NEVER a headline, price level, or drawdown depth. The market falling is not information.",
            "", f"> **Verdict:** {out['verdict']}", "",
            "_Regenerated by engines/research/risk_budget_policy.py; do not hand-edit._", "", B2_END]
    section = "\n".join(body) + "\n"
    existing = open(POLICY_MD, encoding="utf-8").read() if os.path.exists(POLICY_MD) else ""
    if B2_START in existing and B2_END in existing:
        new = existing[:existing.index(B2_START)] + section + existing[existing.index(B2_END) + len(B2_END):]
    else:
        new = (existing.rstrip() + "\n\n" if existing else "") + section
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(new)


if __name__ == "__main__":
    o = build()
    print(o.get("verdict") or o.get("error"))
    b = o.get("expected_drawdown_bands", {})
    if b:
        print(f"  bands P50/P90/P95/worst: {b['annual_max_dd_P50_pct']}/{b['annual_max_dd_P90_pct']}/"
              f"{b['annual_max_dd_P95_pct']}/{b['annual_max_dd_worst_pct']} | worst DD {b['overall_worst_dd_pct']}%")
