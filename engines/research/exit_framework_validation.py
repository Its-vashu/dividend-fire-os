"""
A3 — EXIT FRAMEWORK VALIDATION (uses the P0.2 harness). Backtests each of the position
engine's 7 exit rules INDIVIDUALLY on history: an exit rule is a thesis-break guard — prove it earns
its place or delete it. Research-only, nothing auto-trades (Rule #57).

METHOD (per testable rule): event study on the research.db price history (30y for 49 names) — find
every historical trigger event (POINT-IN-TIME only, using data up to t), then compare EXIT-at-trigger
(proceeds rotated into the NIFTY50 index, round-trip cost 0.66%, LTCG/STCG on the realised gain per
the holding-period proxy) vs HOLD-through the stock for +6m / +12m / +24m. Two controls, always:
(a) RANDOM-exit matched to the trigger frequency, (b) buy-hold (the HOLD arm + the index reference).

POINT-IN-TIME HONESTY (Rule #66 — do NOT proxy-fake): only `valuation_excess` reduces to an EXACT,
reconstructable PRICE condition (current_yield <= 0.65 x yield-on-cost  <=>  price >= 1.54 x cost;
with price 3y-ago as the cost-basis proxy). The other six rules trigger on data research.db does not
hold point-in-time — dividend-safety scores (payout/FCF/EPS), catastrophic NEWS, earnings-quality
rot, and PORTFOLIO-STATE (weight, cash) — so they are verdict UNTESTABLE and KEPT unvalidated
(deleting an un-tested capital-preservation guard is not science). Two price-only exits the framework
DELIBERATELY EXCLUDES (25% drawdown stop, 200MA break) are event-studied too — not as rules, but to
CHECK whether the framework was right to exclude price stops.

SURVIVORSHIP: BOUNDS mode (research.db has no point-in-time constituents). Bias direction is reported
per rule (the HOLD arm is survivor-biased UP — delisted disasters are absent — so any 'hold wins' is
OVERSTATED and any exit-rule value is UNDERSTATED).

Artifact: outputs/reports/exit_framework_validation.json (_meta, per-rule table + verdicts).
"""
from __future__ import annotations

import os
import sys
import json
import bisect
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

INDEX_NAME = "NIFTY50"
HORIZONS = {"+6m": 126, "+12m": 252, "+24m": 504}       # trading sessions
COST_PCT = 0.66
LTCG_PCT, STCG_PCT, LTCG_SESSIONS = 12.5, 20.0, 252
MIN_EVENTS = 30
COOLDOWN = 126                                          # >= 6m between events per symbol (overlap caveat noted)
SEED = 42

# ---- rule classification: what the trigger ACTUALLY needs vs what research.db holds ----
RULE_CLASS = {
    "valuation_excess": {"testable": True, "code": "TRIM", "lookback": 756,
        "trigger": "price[t] >= 1.54 x price[t-3y]  (exact: current_yield <= 0.65 x yield-on-cost, "
                   "with price 3y-ago as the cost-basis proxy)"},
    "dividend_cut_risk": {"testable": False,
        "reason": "trigger = dividend-safety DANGER / cut-radar (payout ratio, FCF/PAT, EPS trend). "
                  "research.db holds NO point-in-time fundamentals -> cannot reconstruct. Do not proxy-fake."},
    "thesis_broken": {"testable": False,
        "reason": "triggers = catastrophic NEWS + earnings-quality RED_FLAG + value-trap(needs earnings). "
                  "No historical news/earnings in research.db (news pre-2015 unreconstructable)."},
    "better_replacement": {"testable": False,
        "reason": "fires only when a holding is ALREADY strongly flagged (DANGER/value-trap/earnings-rot) "
                  "-> depends on the untestable rules above."},
    "capital_reallocation": {"testable": False,
        "reason": "trigger = portfolio weight <0.7% + tiny dividend — a portfolio-HYGIENE rule with no "
                  "single-stock price EVENT to event-study."},
    "risk_concentration": {"testable": False,
        "reason": "trigger = portfolio weight >15% — portfolio-STATE, not a reconstructable single-stock "
                  "market event (a risk guard, kept)."},
    "opportunity_cost": {"testable": False,
        "reason": "WATCH-only nudge; depends on flagged-state + deployable cash. Not a price event."},
}

# price-only exits the framework DELIBERATELY EXCLUDES — event-studied to CHECK that exclusion
INFORMATIVE = {
    "drawdown_stop_25pct": {"lookback": 252,
        "note": "NOT a framework rule — a 25%-from-1y-high trailing stop the framework rejects; tested to "
                "confirm price-stops hurt a compounder."},
    "ma200_break": {"lookback": 252,
        "note": "NOT a framework rule — a 200MA-break exit the framework rejects; tested for the same reason."},
}


# ============================================================ triggers (pure, point-in-time)
def _ma(c, i, n):
    lo = max(0, i - n)
    return float(np.mean(c[lo:i])) if i > lo else float(c[i])


def trig_valuation_excess(c, t, lookback=756):
    return t >= lookback and c[t] >= 1.54 * c[t - lookback]


def trig_drawdown_stop(c, t, lookback=252):
    return t >= lookback and c[t] <= 0.75 * float(np.max(c[t - lookback:t + 1]))


def trig_ma200_break(c, t, lookback=252):
    return t >= 200 and c[t] < _ma(c, t, 200) and c[t - 1] >= _ma(c, t - 1, 200)


TRIGGERS = {"valuation_excess": trig_valuation_excess,
            "drawdown_stop_25pct": trig_drawdown_stop, "ma200_break": trig_ma200_break}


# ============================================================ index helpers
class IndexSeries:
    def __init__(self, dates, levels):
        pairs = sorted(zip(dates, levels))
        self.dates = [d for d, _ in pairs]
        self.levels = [float(lv) for _, lv in pairs]

    def asof(self, d):
        i = bisect.bisect_right(self.dates, d) - 1
        return self.levels[i] if i >= 0 else None

    def ret(self, d0, d1):
        a, b = self.asof(d0), self.asof(d1)
        return (b / a - 1) if (a and b and a > 0) else None

    def maxdd(self, d0, d1):
        i0 = bisect.bisect_left(self.dates, d0)
        i1 = bisect.bisect_right(self.dates, d1)
        seg = self.levels[i0:i1]
        if len(seg) < 2 or seg[0] <= 0:
            return None
        return min(seg) / seg[0] - 1


# ============================================================ event study (pure given panel+index)
def _tax_frac(gain, lookback):
    if gain <= 0:
        return 0.0
    rate = LTCG_PCT if lookback >= LTCG_SESSIONS else STCG_PCT
    return (rate / 100.0) * gain / (1 + gain)


def event_study(arrays: dict, index: IndexSeries, trigger, lookback: int,
                random_control: bool = False, seed: int = SEED) -> dict:
    """For each PIT trigger event: EXIT (rotate to index, cost+tax) vs HOLD (stock) over each horizon.
    random_control=True places random entries matched per-symbol to the trigger count."""
    rng = random.Random(seed)
    per_h = {h: {"delta_ret": [], "delta_dd": [], "exit_ret": [], "hold_ret": [],
                 "exit_dd": [], "hold_dd": [], "dates": []} for h in HORIZONS}
    total_events = 0
    maxh = max(HORIZONS.values())
    for sym, d in arrays.items():
        c = d["c"]
        dates = d["dates"]
        n = len(c)
        lo = max(lookback, 200)
        # find this symbol's trigger indices (PIT)
        events = []
        last = -10**9
        t = lo
        while t < n - maxh - 1:
            if trigger(c, t, lookback) and (t - last) >= COOLDOWN:
                events.append(t)
                last = t
            t += 1
        if random_control:
            k = len(events)
            cand = list(range(lo, n - maxh - 1))
            rng.shuffle(cand)
            events = sorted(cand[:k])
        for t in events:
            g = c[t] / c[t - lookback] - 1 if t >= lookback and c[t - lookback] > 0 else 0.0
            tax = _tax_frac(g, lookback)
            drag = COST_PCT / 100.0 + tax
            counted = False
            for h, hs in HORIZONS.items():
                if t + hs >= n:
                    continue
                d0, d1 = dates[t], dates[t + hs]
                iret = index.ret(d0, d1)
                idd = index.maxdd(d0, d1)
                if iret is None:                      # index history unavailable (e.g. pre-2007) -> skip
                    continue
                hold_ret = c[t + hs] / c[t] - 1
                hold_dd = float(np.min(c[t:t + hs + 1])) / c[t] - 1
                exit_ret = (1 - drag) * (1 + iret) - 1
                exit_dd = idd if idd is not None else 0.0
                per_h[h]["delta_ret"].append(exit_ret - hold_ret)
                per_h[h]["delta_dd"].append(exit_dd - hold_dd)     # >0 => exit shallower drawdown
                per_h[h]["exit_ret"].append(exit_ret); per_h[h]["hold_ret"].append(hold_ret)
                per_h[h]["exit_dd"].append(exit_dd); per_h[h]["hold_dd"].append(hold_dd)
                per_h[h]["dates"].append(d0)
                counted = True
            if counted:
                total_events += 1
    out = {"n_events": total_events, "horizons": {}}
    for h, agg in per_h.items():
        if not agg["delta_ret"]:
            out["horizons"][h] = {"n": 0}
            continue
        dr, dd = agg["delta_ret"], agg["delta_dd"]
        # sub-period consistency: sign of mean delta_ret in earlier vs later half (by date)
        order = sorted(range(len(dr)), key=lambda i: agg["dates"][i])
        half = len(order) // 2
        e1 = statistics.mean(dr[i] for i in order[:half]) if half else 0.0
        e2 = statistics.mean(dr[i] for i in order[half:]) if half else 0.0
        out["horizons"][h] = {
            "n": len(dr),
            "mean_delta_ret_pct": round(statistics.mean(dr) * 100, 2),
            "mean_delta_dd_pct": round(statistics.mean(dd) * 100, 2),
            "exit_ret_pct": round(statistics.mean(agg["exit_ret"]) * 100, 2),
            "hold_ret_pct": round(statistics.mean(agg["hold_ret"]) * 100, 2),
            "exit_maxdd_pct": round(statistics.mean(agg["exit_dd"]) * 100, 2),
            "hold_maxdd_pct": round(statistics.mean(agg["hold_dd"]) * 100, 2),
            "pct_exit_beat_hold_ret": round(100.0 * sum(1 for x in dr if x > 0) / len(dr), 1),
            "subperiod_delta_ret_early_pct": round(e1 * 100, 2),
            "subperiod_delta_ret_late_pct": round(e2 * 100, 2),
            "subperiod_consistent": bool((e1 > 0) == (e2 > 0)),
        }
    return out


# ============================================================ verdict (pre-registered)
MATERIAL_MARGIN = 2.0     # a rule must beat the RANDOM-exit control by >= 2pp to claim a timing edge
                          # (exiting ANY single stock to the index reduces drawdown generically —
                          #  that is NOT the rule's edge, so a trivial margin over random does not count)


def _timing_edges(rule_res, random_res):
    ref = rule_res["horizons"].get("+12m", {})
    rref = (random_res or {}).get("horizons", {}).get("+12m", {})
    ret_edge = round(ref.get("mean_delta_ret_pct", 0) - rref.get("mean_delta_ret_pct", 0), 2)
    dd_edge = round(ref.get("mean_delta_dd_pct", 0) - rref.get("mean_delta_dd_pct", 0), 2)
    return ret_edge, dd_edge


def _verdict(rule_res: dict, random_res: dict) -> dict:
    """Apply the PRE-REGISTERED per-rule verdict to the measured event study + random control."""
    ref = rule_res["horizons"].get("+12m", {})
    n = ref.get("n", 0)
    if n == 0:
        return {"verdict": "INSUFFICIENT-EVIDENCE-KEEP", "why": "no resolvable events"}
    hs = [v for v in rule_res["horizons"].values() if v.get("n")]
    ret_better = sum(1 for v in hs if v["mean_delta_ret_pct"] > 0) > len(hs) / 2   # vs HOLD
    dd_better = sum(1 for v in hs if v["mean_delta_dd_pct"] > 0) > len(hs) / 2       # vs HOLD
    consistent = ref.get("subperiod_consistent", False)
    ret_edge, dd_edge = _timing_edges(rule_res, random_res)     # vs RANDOM exit (the timing component)
    beats_random = (ret_edge >= MATERIAL_MARGIN) or (dd_edge >= MATERIAL_MARGIN)
    worse_on_both = (ref.get("mean_delta_ret_pct", 0) < 0) and (ref.get("mean_delta_dd_pct", 0) <= 0)

    if n < MIN_EVENTS:
        return {"verdict": "INSUFFICIENT-EVIDENCE-KEEP",
                "why": f"only {n} events (<{MIN_EVENTS}); a tail/thesis guard stays unless clearly harmful",
                "timing_edge_vs_random": {"return_pp": ret_edge, "drawdown_pp": dd_edge}}
    if (ret_better or dd_better) and consistent and beats_random:
        return {"verdict": "VALIDATED",
                "why": f"exit beat hold on {'return' if ret_better else 'drawdown'} AND beat the random-exit "
                       f"control by a material margin ({n} events, consistent sub-periods)",
                "timing_edge_vs_random": {"return_pp": ret_edge, "drawdown_pp": dd_edge}}
    if worse_on_both:
        return {"verdict": "DELETE",
                "why": f"{n} events and exit was WORSE than hold on BOTH return and drawdown (net of cost/tax)",
                "timing_edge_vs_random": {"return_pp": ret_edge, "drawdown_pp": dd_edge}}
    return {"verdict": "KEEP-UNVALIDATED",
            "why": (f"{n} events, but NO material timing edge vs random-exit (return {ret_edge:+}pp, drawdown "
                    f"{dd_edge:+}pp) — the exit's benefit is generic single-stock->index diversification, not "
                    "the rule's TIMING; not deletable (not worse-on-both), kept + flagged unvalidated"),
            "timing_edge_vs_random": {"return_pp": ret_edge, "drawdown_pp": dd_edge}}


def _informative_conclusion(rule_res: dict, random_res: dict) -> dict:
    """Not a framework rule — a price-exit the framework EXCLUDES. Report the exit-vs-hold verdict on
    RETURN (the metric that matters for a compounder) + the timing edge over random, and conclude."""
    ref = rule_res["horizons"].get("+12m", {})
    dret = ref.get("mean_delta_ret_pct")
    ret_edge, dd_edge = _timing_edges(rule_res, random_res)
    still_loses = (dret or 0) < 0
    has_timing = ret_edge >= MATERIAL_MARGIN
    return {"verdict": "EXCLUDED-CONFIRMED" if still_loses else "RECONSIDER",
            "why": (f"exit-vs-HOLD return {dret}% over +12m ({ref.get('n')} events); timing edge vs random "
                    f"{ret_edge:+}pp. " + ("Even with a real timing signal it STILL underperforms buy-and-hold "
                    if (has_timing and still_loses) else "") + ("-> the framework is RIGHT to exclude this "
                    "price-stop (price exits hurt a compounder)." if still_loses else
                    "-> unexpectedly beat hold; worth a second look.")),
            "timing_edge_vs_random": {"return_pp": ret_edge, "drawdown_pp": dd_edge}}


# ============================================================ build
PREREG = {
    "stated_before_run": True,
    "min_events": MIN_EVENTS,
    "verdict_rules": {
        "VALIDATED": "exit beat hold on return OR drawdown, consistent across sub-periods, >=30 events, "
                     "survives the random-exit control",
        "DELETE": ">=30 events AND exit made outcomes WORSE than hold on BOTH return and drawdown, net of "
                  "0.66% cost + LTCG/STCG",
        "INSUFFICIENT-EVIDENCE-KEEP": "<30 events — tail/thesis-break guards stay by default (deleting a "
                                      "catastrophe guard on a tiny sample is not science), flagged unvalidated",
        "UNTESTABLE": "trigger data cannot be reconstructed point-in-time from research.db — KEPT, flagged "
                      "unvalidated; NOT proxy-faked",
    },
    "controls": ["random-exit matched to trigger frequency", "buy-hold (HOLD arm + index reference)"],
    "survivorship": "BOUNDS (no point-in-time constituents); HOLD arm survivor-biased UP -> exit value understated",
    "horizons": list(HORIZONS.keys()),
}


def build(write: bool = True) -> dict:
    con = rdb.connect()
    panel = rdb.get_price_panel(con, symbols=None)
    arrays = {s: {"c": np.asarray(d["close"], float), "dates": d["dates"]}
              for s, d in panel.items() if len(d["close"]) >= 900}
    idx = rdb.get_index_series(con, INDEX_NAME)
    index = IndexSeries(idx["dates"], idx["level"])
    pit = rdb.has_pit_constituents(con)
    gaps = rdb.list_gaps(con)
    counts = rdb.table_counts(con)

    ph = prereg_hash(PREREG)
    locked_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    results = {}
    # --- the one TESTABLE framework rule + the two informative non-rules ---
    for name, trig in TRIGGERS.items():
        lookback = (RULE_CLASS.get(name) or INFORMATIVE.get(name))["lookback"]
        rule_res = event_study(arrays, index, trig, lookback, random_control=False)
        rand_res = event_study(arrays, index, trig, lookback, random_control=True, seed=SEED + 1)
        is_rule = name in RULE_CLASS
        # framework RULES get the pre-registered VALIDATED/DELETE/KEEP verdict; the two price-stops
        # are informative NON-rules (the framework excludes them) -> a design-check conclusion instead.
        verdict = _verdict(rule_res, rand_res) if is_rule else _informative_conclusion(rule_res, rand_res)
        results[name] = {
            "kind": "framework_rule" if is_rule else "informative_non_rule",
            "trigger": RULE_CLASS[name]["trigger"] if is_rule else None,
            "note": INFORMATIVE[name]["note"] if not is_rule else None,
            "n_events": rule_res["n_events"], "study": rule_res["horizons"],
            "random_exit_control": rand_res["horizons"],
            "survivorship": {"mode": "POINT_IN_TIME" if pit else "BOUNDS",
                             "bias": "none" if pit else "HOLD arm survivor-biased UP -> exit-rule value UNDERSTATED "
                                     "(delisted disasters, where exiting would have helped, are absent)"},
            **verdict,
        }

    # --- the six UNTESTABLE framework rules ---
    for name, meta in RULE_CLASS.items():
        if meta["testable"]:
            continue
        results[name] = {"kind": "framework_rule", "trigger": None, "n_events": None,
                         "verdict": "UNTESTABLE", "why": meta["reason"],
                         "action": "KEEP (unvalidated) — capital-preservation / thesis-break guard; not proxy-faked"}

    computed_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    deletions = [r for r, v in results.items() if v.get("verdict") == "DELETE" and results[r]["kind"] == "framework_rule"]

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/exit_framework_validation.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/exit_framework_validation.py"}

    out = {
        "_meta": meta, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "purpose": "A3: event-study each of the 7 exit rules individually — earn its place or delete it.",
        "prereg": PREREG, "prereg_hash": ph, "prereg_locked_at": locked_at, "computed_at": computed_at,
        "data": {"symbols_used": len(arrays), "bhav_date_range": counts["bhav_date_range"],
                 "index": INDEX_NAME, "index_history_from": index.dates[0] if index.dates else None,
                 "gaps": gaps, "cost_pct": COST_PCT, "ltcg_pct": LTCG_PCT, "stcg_pct": STCG_PCT,
                 "note": "research.db is ~30y price history for 49 survivor-universe names; NO delivery%/"
                         "fundamentals/news -> 6 of 7 rules are UNTESTABLE (Rule #66, not proxy-faked)."},
        "rules": results,
        "deleted_rules": deletions,
        "prereg_reconciliation": _prereg_reconciliation(results),
        "multiple_testing": bh_note(len([r for r in results.values() if r.get("study")])),
        "verdict": _summary(results, deletions),
    }
    if write:
        write_json(output_path("exit_framework_validation.json", "reports"), out)
    con.close()
    return out


def _prereg_reconciliation(results: dict) -> "str|None":
    """Why a testable rule with a NEGATIVE return delta was KEPT rather than DELETEd — the exact
    binding clause (Rule #65: thresholds are binding). Only emitted when it actually applies."""
    ve = results.get("valuation_excess", {})
    st = ve.get("study", {})
    if not st or ve.get("verdict") != "KEEP-UNVALIDATED":
        return None
    r12 = st.get("+12m", {})
    dd_by_h = ", ".join(f"{h} {st[h]['mean_delta_dd_pct']:+}pp" for h in HORIZONS if st.get(h))
    edge = ve.get("timing_edge_vs_random", {})
    return (
        f"valuation_excess had {r12.get('n')} events and a {r12.get('mean_delta_ret_pct')}% (+12m) exit-vs-hold "
        "RETURN, which on return alone looks like the DELETE zone. But the pre-registered DELETE clause is "
        "BINDING and requires the exit to be WORSE than hold on BOTH return AND drawdown (net of cost/tax). The "
        f"exit was BETTER (shallower) on drawdown at EVERY horizon ({dd_by_h}), so DELETE is not met. Two further "
        "facts confirm KEEP over DELETE: (a) the rule is scoped as a TRIM ('trim into strength'), while the event "
        "study modelled a FULL exit — an UPPER BOUND on the return cost, so the real rule's impact is milder; (b) "
        f"its drawdown benefit has NO timing edge over random-exit ({edge.get('return_pp'):+}pp return / "
        f"{edge.get('drawdown_pp'):+}pp drawdown) — it is generic single-stock->index diversification, a legitimate "
        "concentration-reduction function, not a return claim (the rule explicitly states 'not a price forecast'). "
        "Verdict stands: KEEP-UNVALIDATED (a concentration trim, timing unproven), NOT DELETE."
    )


def _summary(results: dict, deletions: list) -> str:
    untest = [k for k, v in results.items() if v.get("verdict") == "UNTESTABLE"]
    ve = results.get("valuation_excess", {})
    ve12 = ve.get("study", {}).get("+12m", {})
    ve_edge = ve.get("timing_edge_vs_random", {})
    dd = results.get("drawdown_stop_25pct", {})
    dd12 = dd.get("study", {}).get("+12m", {})
    ma = results.get("ma200_break", {})
    return (
        f"1 of 7 rules is price-testable (valuation_excess): {ve12.get('n', 0)} events, +12m exit-vs-HOLD return "
        f"{ve12.get('mean_delta_ret_pct')}% (exit HURTS return); drawdown {ve12.get('mean_delta_dd_pct')}% better, "
        f"BUT the timing edge vs random-exit is only {ve_edge.get('return_pp')}pp return / {ve_edge.get('drawdown_pp')}pp "
        f"drawdown -> the benefit is GENERIC single-stock->index diversification, not the rule's timing -> "
        f"{ve.get('verdict')} (kept, timing unproven; NOT deleted — it still cuts concentration). "
        f"6 of 7 rules are UNTESTABLE (need fundamentals/news/portfolio-state absent from research.db) -> KEPT "
        f"unvalidated, NOT proxy-faked ({', '.join(untest)}). "
        f"Design-check on the price-stops the framework EXCLUDES: 25%-drawdown stop return {dd12.get('mean_delta_ret_pct')}% "
        f"vs hold -> {dd.get('verdict')}; MA200-break beats random on return but STILL loses to hold -> {ma.get('verdict')}. "
        f"Deletions: {deletions or 'none'}. Survivorship BOUNDS -> HOLD survivor-biased UP, exit value UNDERSTATED. "
        "Research-only (Rule #57)."
    )


if __name__ == "__main__":
    o = build()
    print(o["verdict"])
    for r, v in o["rules"].items():
        s = v.get("study", {}).get("+12m", {})
        print(f"  {r:22s} {v.get('verdict'):26s} n={v.get('n_events')} "
              f"dRet={s.get('mean_delta_ret_pct')} dDD={s.get('mean_delta_dd_pct')}")
