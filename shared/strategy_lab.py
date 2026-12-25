"""
STRATEGY LAB — one scorecard for every trading idea that was tested.

Puts the measured out-of-sample artifacts side by side: each strategy with its OOS
hit-rate, its result after costs, its live paper record and a VALIDATED / UNPROVEN /
WEAK / NET-NEGATIVE verdict.

It shows WALK-FORWARD OOS + live paper results and not in-sample backtests, including
the strategies that FAIL (Rule #65). Nothing here trades (Rule #57).

Reads (never recomputes; the engines write these):
  outputs/reports/dip_hold_oos.json        (dip-hold +3% measured base rate — FALSIFIED
                                             as a timing edge 26-Jun-2026, see classify())
  outputs/reports/forward_test_verdict.json(live paper record + Rule #57 gate)
  outputs/reports/walkforward_results.json (directional timeframe engine OOS)
  outputs/reports/oneday_pop_probe.json    (quick-book probe — net negative)
  outputs/signals/dip_hold_candidates.json (live dip-hold scan)
  outputs/signals/deep_value_alert.json    (live deep-value scan)
Pure classify() is unit-tested; loaders degrade to "data unavailable" (Rule #30).
"""
from __future__ import annotations

import os
import json

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

MIN_OOS_PCT = 60.0          # Rule #56/#57 deploy bar
MIN_SAMPLE = 30             # below this, a hit-rate is not trustworthy
FAIL_BELOW_PCT = 55.0       # at/under coin-flip-ish = FAILED for a directional bet


def _load(rel: str) -> dict:
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


# ----------------------------------------------------------------- pure verdict
def classify(hit_rate, net_per_trade, sample_n, beats_random=None,
             min_oos: float = MIN_OOS_PCT, min_sample: int = MIN_SAMPLE,
             fail_below: float = FAIL_BELOW_PCT) -> str:
    """PURE. Honest verdict from MEASURED numbers:
      NET-NEGATIVE : positive-looking but loses after cost (net<0)  -> never deploy
      UNPROVEN     : no OOS / sample too small                      -> paper/research only
      FAILED       : OOS at/under coin-flip (<fail_below)           -> don't deploy
      WEAK         : OOS between fail_below and min_oos             -> not enough edge
      FALSIFIED    : clears the OOS/sample/net bar, BUT a matched   -> proven WORSE than a
                     random-entry control specifically beat it        baseline, not just weak
      NOT_TESTED   : clears the OOS/sample/net bar, but no control  -> looks good, unconfirmed
                     has ever been run against it
      VALIDATED    : clears the bar AND a control was run AND beat  -> the deployable bar
                     (beats_random=True)

    hit_rate>=min_oos AND net>0 alone is not enough: dip-hold's raw OOS numbers
    (93.3%/89.0%) pass that bar, but dip_steelman.json (n=1382, p=0.0) and
    dip_clusterrobust.json (random beat dip in 45/47 stocks, p=0.0) both show a matched
    random entry beats it. Absence of a control is not evidence of an edge -
    `beats_random` must be an explicit True from a real control result before this
    function says VALIDATED; False VETOES to FALSIFIED, and None (no control run) is
    NOT_TESTED, never a silent default to VALIDATED.

    The control check applies ONLY at the point that would otherwise return VALIDATED -
    a strategy that already loses money, fails the coin-flip bar, or lacks enough sample
    does not need a control to be disqualified; those existing, stronger checks still
    short-circuit first and are UNCHANGED by beats_random.
    """
    if net_per_trade is not None and net_per_trade < 0:
        return "NET-NEGATIVE"
    if hit_rate is None or sample_n is None:
        return "UNPROVEN"
    if sample_n < min_sample:
        return "UNPROVEN"
    if hit_rate < fail_below:
        return "FAILED"
    if hit_rate >= min_oos and (net_per_trade is None or net_per_trade > 0):
        if beats_random is False:
            return "FALSIFIED"
        if beats_random is None:
            return "NOT_TESTED"
        return "VALIDATED"
    return "WEAK"


def _control_result(target_pct: float):
    """(beats_random, source_file) for a target: True/False if a real control result
    exists and says so, (None, None) if no control has ever been run at this target.

    Checks dip_steelman.json first (trade-level paired random-entry test) and falls back
    to dip_clusterrobust.json (stock-level, clustering-robust sign-test majority) - two
    independent methodologies, either one a genuine control, never a guess (Rule #66).
    """
    st = _load("outputs/reports/dip_steelman.json")
    for r in st.get("rows", []):
        if (abs(float(r.get("target", -1)) - target_pct) < 0.01
                and r.get("dip_beats_random") is not None):
            return bool(r["dip_beats_random"]), "outputs/reports/dip_steelman.json"

    cr = _load("outputs/reports/dip_clusterrobust.json")
    row = (cr.get("targets") or {}).get(str(target_pct))
    if row:
        sign = row.get("sign_test") or {}
        db, rb = sign.get("dip_better"), sign.get("random_better")
        if db is not None and rb is not None:
            return (db > rb), "outputs/reports/dip_clusterrobust.json"

    return None, None


def _dip_hold_oos(target_pct: float):
    """(hit_recent, net_recent, sample_recent, hit_full, full_trades) for a target."""
    d = _load("outputs/reports/dip_hold_oos.json")
    for r in d.get("results", []):
        if abs(float(r.get("target_pct", 0)) - target_pct) < 0.01:
            sh = r.get("second_half") or {}
            full = r.get("full") or {}
            return (sh.get("win_rate_pct"), sh.get("net_pct_per_trade"), sh.get("trades"),
                    full.get("win_rate_pct"), full.get("trades"))
    return (None, None, None, None, None)


# ----------------------------------------------------------------- card builders
def _edge_card_text(verdict: str):
    """(name_suffix, deploy_note) - the dip-hold cards' name/deploy_note used to
    unconditionally claim 'the ONE validated edge' / 'Best edge we have' regardless of
    verdict. The text must match whatever classify() says, or a card can show
    'FALSIFIED' next to a name that still calls it validated."""
    if verdict == "FALSIFIED":
        return (" — FALSIFIED (random beats it OOS)",
                "FALSIFIED: dip_steelman.json + dip_clusterrobust.json both show a "
                "matched RANDOM entry beats this OOS (p=0.0 on both). The numbers look "
                "good on their own, but they come from the general rise of these shares "
                "and not from the timing. Paper-only (Rule #57).")
    if verdict == "VALIDATED":
        return (" — beat a random-entry control",
                "Clears the test bar AND beats a matched random-entry control. Still "
                "PAPER-ONLY (Rule #57) till 30+ resolved live @60%+. Even at full tilt "
                "the expected monthly amount is small relative to the capital used.")
    return ("", "Meets the raw OOS/sample/net bar, but no random-entry control has been "
               "run against it — NOT_TESTED means unconfirmed, not validated. Paper-only.")


def _dip_hold_card() -> dict:
    hit, net, n, hit_full, n_full = _dip_hold_oos(3.0)
    fv = _load("outputs/reports/forward_test_verdict.json").get("strategies", {}).get("dip_hold", {})
    live = _load("outputs/signals/dip_hold_candidates.json").get("candidates", []) or []
    beats_random, _src = _control_result(3.0)
    verdict = classify(hit, net, n, beats_random=beats_random)
    name_suffix, deploy_note = _edge_card_text(verdict)
    paper = None
    if fv:
        paper = (f"live paper: {fv.get('resolved', 0)} resolved, {fv.get('wins', 0)}W/"
                 f"{fv.get('losses', 0)}L (Wilson-LB95 {fv.get('win_rate_wilson_lb95_pct', '?')}%); "
                 f"{fv.get('pending_open', 0)} open. Gate {fv.get('resolved', 0)}/30 resolved.")
    return {
        "key": "dip_hold_3pct", "category": "dip_hold",
        "name": f"Dip-Hold +3%{name_suffix}",
        "rules": "A name from the 20-name list is 3-15% below its 20-day high WHILE ABOVE its "
                 "200-day average -> held until +3% (median ~11-14 sessions, max 180).",
        "oos_hit_pct": hit, "oos_sample": n, "oos_full_pct": hit_full, "oos_full_trades": n_full,
        "net_per_trade_pct": net, "verdict": verdict, "beats_random": beats_random,
        "live_signals": len(live), "paper_forward": paper,
        "deploy_note": deploy_note,
        "source": "outputs/reports/dip_hold_oos.json + forward_test_verdict.json + "
                  "dip_steelman.json/dip_clusterrobust.json (control)",
    }


def _dip_hold5_card() -> dict:
    hit, net, n, hit_full, n_full = _dip_hold_oos(5.0)
    beats_random, _src = _control_result(5.0)
    verdict = classify(hit, net, n, beats_random=beats_random)
    name_suffix, base_note = _edge_card_text(verdict)
    return {
        "key": "dip_hold_5pct", "category": "dip_hold",
        "name": f"Dip-Hold +5% (slower, bigger target){name_suffix}",
        "rules": "Same setup as +3% but held to +5% — higher net per trade, longer wait (~22 sessions).",
        "oos_hit_pct": hit, "oos_sample": n, "oos_full_pct": hit_full, "oos_full_trades": n_full,
        "net_per_trade_pct": net, "verdict": verdict, "beats_random": beats_random,
        "live_signals": None, "paper_forward": None,
        "deploy_note": base_note,
        "source": "outputs/reports/dip_hold_oos.json + dip_steelman.json/"
                  "dip_clusterrobust.json (control)",
    }


def _deep_value_card() -> dict:
    d = _load("outputs/signals/deep_value_alert.json")
    n_buy = (d.get("counts") or {}).get("buy_eligible")
    return {
        "key": "deep_value", "category": "unproven",
        "name": "Deep-Value Mean-Reversion (below 200-DMA)",
        "rules": "A name 20% or more below its 52-week high AND at or below its 200-day average, "
                 "held for a recovery. (A DIFFERENT setup from dip-hold.)",
        "oos_hit_pct": None, "oos_sample": None, "oos_full_pct": None, "oos_full_trades": None,
        "net_per_trade_pct": None, "verdict": "UNPROVEN",
        "live_signals": n_buy, "paper_forward": None,
        "deploy_note": "Never tested out of sample, so there is no hit rate to show.",
        "source": "outputs/signals/deep_value_alert.json",
    }


def _directional_card() -> dict:
    m = _load("outputs/reports/walkforward_results.json").get("metrics", {})
    d30 = (m.get("30") or {})
    hit, n = d30.get("hit_rate"), d30.get("total")
    spread = {k: (v or {}).get("hit_rate") for k, v in m.items()} if m else {}
    return {
        "key": "directional_tf", "category": "failed",
        "name": "Directional timeframe signals (15/30/60/90d)",
        "rules": "Predict that the price goes up over a fixed horizon.",
        "oos_hit_pct": hit, "oos_sample": n, "oos_full_pct": None, "oos_full_trades": None,
        "net_per_trade_pct": None, "verdict": classify(hit, None, n),
        "live_signals": None, "paper_forward": (f"walk-forward OOS by horizon: " +
                                                ", ".join(f"{k}d {v}%" for k, v in spread.items()) if spread else None),
        # Read from walkforward_results.json: a hardcoded OOS range would go stale.
        "deploy_note": (
            "Mixed results"
            + (f" ({', '.join(f'{k}d {v}%' for k, v in spread.items())})" if spread else "")
            + (f" on only {n} trades per horizon" if n else "")
            + ". Predicting the direction did not work reliably (Rule #65)."),
        "source": "outputs/reports/walkforward_results.json",
    }


def _quickpop_card() -> dict:
    qb = _load("outputs/reports/oneday_pop_probe.json").get("quick_book_1.5pct", {})
    hit, net, n = qb.get("win_rate_pct"), qb.get("net_per_trade_pct"), qb.get("trades")
    measured = f" ({net:+.2f}%/trade on {n} trades)" if net is not None and n else ""
    return {
        "key": "quick_pop", "category": "negative",
        "name": "Quick-book +1.5% pop (1-2 day)",
        "rules": "Enter after a dip and close after a small +1-1.5% pop in 1-2 days.",
        "oos_hit_pct": hit, "oos_sample": n, "oos_full_pct": None, "oos_full_trades": None,
        "net_per_trade_pct": net, "verdict": classify(hit, net, n),
        "live_signals": None, "paper_forward": None,
        "deploy_note": f"Lost money after costs{measured}. The transaction cost is larger "
                       "than the small move.",
        "source": "outputs/reports/oneday_pop_probe.json",
    }


def build_scorecard() -> dict:
    """Assemble all strategy cards + a one-line honest summary."""
    cards = [_dip_hold_card(), _dip_hold5_card(), _deep_value_card(),
             _directional_card(), _quickpop_card()]
    # NOT_TESTED sorts ahead of UNPROVEN/WEAK (its raw numbers DO clear the test bar,
    # it is only unconfirmed against a control) but behind VALIDATED; FALSIFIED sorts
    # behind FAILED (a control specifically disproved it - a stronger, more specific
    # claim than merely failing a raw coin-flip bar).
    order = {"VALIDATED": 0, "NOT_TESTED": 1, "UNPROVEN": 2, "WEAK": 3,
             "FAILED": 4, "FALSIFIED": 5, "NET-NEGATIVE": 6}
    cards.sort(key=lambda c: order.get(c["verdict"], 9))
    n_val = sum(1 for c in cards if c["verdict"] == "VALIDATED")
    validated_names = [c["name"].split(" — ")[0] for c in cards if c["verdict"] == "VALIDATED"]
    falsified_names = [c["name"].split(" — ")[0] for c in cards if c["verdict"] == "FALSIFIED"]
    # Built from the cards: a hardcoded strategy name would stay even when n_val is 0.
    # Name only what is ACTUALLY validated, or say plainly that none is.
    if n_val:
        edge_txt = f"{n_val} idea(s) beat a random entry: {', '.join(validated_names)}."
    elif falsified_names:
        edge_txt = (f"No idea here beat a random entry. {', '.join(falsified_names)}: FALSIFIED "
                    f"(random entry beats it OOS).")
    else:
        edge_txt = "No idea here beat a random entry."
    return {
        "strategies": cards,
        "n_validated": n_val,
        "summary": (f"{edge_txt} Directional/quick-book "
                    "FAIL or lose after cost. Measured out of sample. "
                    "Paper-only (Rule #57), no orders are placed."),
        "disclaimer": ("It does NOT trade and does NOT promise profit. It shows which ideas held up "
                       "out of sample (Rule #65) and which did not. No reliable "
                       "directional edge was found."),
    }
