"""
FORWARD TEST VERDICT — the Rule #56/#57 go/no-go gate, computed automatically.

THE GATE (Rule #56 + #57, locked 25 May 2026):
  Real money on engine signals ONLY after BOTH:
    1. >= 30 RESOLVED live signals (resolved = WIN or LOSS/TIMEOUT — OPEN/pending
       positions are NEVER counted, and NEVER counted as wins)
    2. >= 60% win rate on the strategy in question

The 30-day forward-test review is due 24-Jun-2026 (test start 25-May-2026), but
until this file nothing actually computed the gate status — it lived in heads and
markdown. This engine compiles the dashboard from ALL resolved real-outcome
sources (same readers as engines/learning/hold_outcome_learner.py) and prints /
saves a plain verdict: gate met or not, what exactly is missing.

Strategies are kept SEPARATE (never pooled — an 11-14 day dip-hold and a 1-2 day
quick trade are different animals):

  dip_hold  <- outputs/trades/hold_ledger.jsonl       (hold_tracker +3%/+5% holds)
  short_tf  <- outputs/trades/mass_paper_trades.json  (1D/2D quick target/stop)
            <- live_predictions.json                  (V8 per-TF signals; ONE
               sample per signal — the per-TF outcomes of one entry are near-
               perfectly correlated, counting all 4 would inflate n)

Honesty requirements baked in:
  - OPEN/unresolved positions = pending. Never wins. Reported separately.
  - Resolution bias / survivorship note when the resolved sample is small:
    wins resolve FAST (target hit in days), losses only resolve at timeout
    (10+ sessions later) — so an early resolved sample is winner-biased.
  - Net P&L uses the realistic 0.66% round-trip cost (Rule #58 / dip_hold_oos).
  - Wilson 95% lower bound shown next to every raw rate (Rule #65: claim only
    what the data can defend).
  - Per Rule #65, the OOS backtest baseline (dip_hold_oos.json) is context ONLY:
    backtest != live. The gate counts LIVE resolved outcomes exclusively.
  - Every strategy reports `falsification_evidence.falsification_evidence_present`:
    a missing/unreadable OOS artifact leaves its veto UNCHECKED (reported loudly),
    never silently cleared — absent evidence is UNKNOWN, not a pass (Rule #30).

Output: outputs/reports/forward_test_verdict.json + console summary.
Read-only on all sources. Paper-only stays in force until the gate is met.
"""
from __future__ import annotations

import os
import sys
import json
import math
from datetime import datetime, date

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.canonical import meta_block

# ----- sources (same files hold_outcome_learner.py reads) --------------------
HOLD_LEDGER = os.path.join(_ROOT, "outputs", "trades", "hold_ledger.jsonl")
MASS_TRADES = os.path.join(_ROOT, "outputs", "trades", "mass_paper_trades.json")
LIVE_PREDICTIONS = os.path.join(_ROOT, "live_predictions.json")
DIP_HOLD_OOS = os.path.join(_ROOT, "outputs", "reports", "dip_hold_oos.json")
OUTPUT = os.path.join(_ROOT, "outputs", "reports", "forward_test_verdict.json")

# ----- the gate (Rule #56/#57) ------------------------------------------------
TEST_START = date(2026, 5, 25)          # 30-day live forward test start
REVIEW_DUE = date(2026, 6, 24)          # 30-day review date
GATE_MIN_RESOLVED = 30                  # resolved live signals needed
GATE_MIN_WINRATE_PCT = 60.0             # win rate needed on those
ROUND_TRIP_COST_PCT = 0.66              # realistic cost, Rs ~5k trade (Rule #58)
SMALL_SAMPLE_N = 30                     # below this, flag survivorship/resolution bias

WIN_STATUSES = {"WIN3", "WIN5", "TARGET_HIT", "HIT"}
LOSS_STATUSES = {"TIMEOUT", "STOP_HIT", "STOP"}
AMBIGUOUS_STATUSES = {"AMBIGUOUS_SAME_DAY"}   # target+stop same candle — unknowable

# ----- FALSIFICATION VETO (added 27-Aug-2026) --------------------------------
# The gate is a SAFETY interlock: it must never open real money for a strategy the repo's
# OWN out-of-sample evidence has already falsified. dip_hold reached gate_met=True with a
# 100% "win rate" that is an ARTEFACT — a hold only ever RESOLVES by hitting +3% and never
# by a loss (no STOP in the ledger), so the resolved set is winners by construction and the
# rate cannot fall below 100 no matter how the edge really behaves. Meanwhile the honest OOS
# artifacts refute the edge itself:
#   outputs/reports/dip_steelman.json  -> dip net +0.865%/trade vs RANDOM +1.905%,
#                                         dip_beats_random False (z -4.92, p 0.0)
#   outputs/reports/dip_clusterrobust.json -> random beats dip on 45 of 47 stocks
#                                             (Wilcoxon z -5.59, p 0.0)
# So two independent, pre-registered tests say random entry does BETTER. A gate that ignores
# that is not a gate. Two vetoes below. Neither can be satisfied by more live samples; only
# a NEW passing OOS artifact could lift the falsified veto (Rule #65).
# The veto is DERIVED FROM THE EVIDENCE ON DISK, never hardcoded — so the day a new OOS
# artifact shows the edge beating its control, the veto lifts on its own with no code edit.
FALSIFICATION_EVIDENCE = {
    "dip_hold": os.path.join(_ROOT, "outputs", "reports", "dip_steelman.json"),
}
# A strategy whose ledger can record a WIN but structurally cannot record a LOSS has a
# resolution-biased win rate that is meaningless for the gate.
LOSSLESS_LEDGER_STRATEGIES = {"dip_hold"}


def _load_falsification_evidence(name: str) -> tuple[list | None, dict]:
    """Read a strategy's OOS falsification artifact -> (rows_or_None, status_block).

    ONE reader for both consumers below, so the veto and the reported evidence status can
    never disagree about what is on disk. rows is None whenever the artifact could not be
    read at all (not registered / missing / unparseable) — which is NOT the same thing as
    "read it and found no falsification", and the status block says which it was.

    Rule #30: an absent artifact is UNKNOWN, never a pass. `falsification_evidence_present`
    is the explicit flag for that; for a strategy with no artifact registered at all it is
    None (unknown), not False (checked and absent).
    """
    path = FALSIFICATION_EVIDENCE.get(name)
    if not path:
        return None, {
            "registered": False,
            "path": None,
            "falsification_evidence_present": None,      # UNKNOWN, not False (Rule #30)
            "status": "NONE_REGISTERED",
            "note": (f"no OOS falsification artifact is registered for {name}; whether a "
                     "matched control beats it has not been tested here. UNKNOWN — "
                     "not a clearance."),
        }
    rel = os.path.relpath(path, _ROOT).replace("\\", "/")
    if not os.path.exists(path):
        return None, {
            "registered": True,
            "path": rel,
            "falsification_evidence_present": False,
            "status": "MISSING",
            "note": (f"registered falsification evidence {rel} is NOT on disk, so the OOS "
                     "veto for this strategy could not be evaluated at all. Absence of "
                     "evidence is not evidence — this is an UNCHECKED veto, never a pass "
                     "(Rule #30/#65)."),
        }
    try:
        with open(path, encoding="utf-8") as f:
            rows = (json.load(f) or {}).get("rows") or []
    except (OSError, ValueError) as exc:
        return None, {
            "registered": True,
            "path": rel,
            "falsification_evidence_present": False,
            "status": "UNREADABLE",
            "error": f"{type(exc).__name__}: {exc}",
            "note": (f"registered falsification evidence {rel} exists but could not be "
                     "parsed, so the OOS veto for this strategy could not be evaluated. "
                     "Unreadable is UNKNOWN, never a pass (Rule #30/#65)."),
        }
    if not rows:
        # File is on disk but carries no comparison rows — e.g. its shape changed upstream
        # (this repo has lost a feed to exactly that before). Readable-but-empty tests
        # nothing, so it is UNCHECKED too, not a clean bill of health.
        return rows, {
            "registered": True,
            "path": rel,
            "falsification_evidence_present": False,
            "status": "EMPTY",
            "rows": 0,
            "note": (f"registered falsification evidence {rel} is on disk but contains no "
                     "comparison rows, so nothing was actually tested. UNCHECKED, never a "
                     "pass (Rule #30/#65)."),
        }
    return rows, {
        "registered": True,
        "path": rel,
        "falsification_evidence_present": True,
        "status": "READ",
        "rows": len(rows),
    }


def _falsification_evidence_status(name: str) -> dict:
    """Is this strategy's OOS falsification artifact actually readable right now?

    Surfacing this matters because BOTH the falsification veto below AND the repo-wide
    stale-edge guard (engines/testing/test_no_stale_edge_claims.py, which derives its target
    set from THIS artifact's what_is_missing) go quiet together if the evidence file ever
    vanishes. Without this flag that disappearance is indistinguishable from "checked, and
    nothing falsified" — a silent single point of failure. The flag does NOT change the gate:
    inventing a falsification from a missing file would be fabrication (Rule #30).
    """
    return _load_falsification_evidence(name)[1]


def _falsification_check(name: str) -> dict | None:
    """Return a veto dict if this strategy's own OOS artifact says it loses to its control.

    dip_steelman.json rows compare the dip entry against a matched RANDOM entry per target.
    `dip_beats_random: false` on the deployed target means the pre-registered control WON.
    Missing/unreadable artifact -> no veto (absence of evidence is not evidence), and the
    caller still applies the resolution-bias veto separately — but the absence is now
    REPORTED via _falsification_evidence_status() instead of vanishing silently.
    """
    rows, status = _load_falsification_evidence(name)
    if not rows:
        return None
    beaten = [r for r in rows if r.get("dip_beats_random") is False]
    if not beaten:
        return None
    r = beaten[0]
    return {
        "reason": (f"OOS-falsified: a matched RANDOM entry beats this edge — dip net "
                   f"{r.get('dip_net')}%/trade vs random {r.get('rand_net')}%/trade "
                   f"(z {r.get('dip_vs_rand_z')}, p {r.get('dip_vs_rand_p')}, "
                   f"n {r.get('dip_n')}). Only a NEW passing OOS artifact can lift this."),
        "evidence": [status["path"]],
    }


# ------------------------------------------------------------------ statistics
def _wilson_lb(wins: int, n: int, z: float = 1.96) -> float:
    """Wilson score 95% lower bound — what the data can actually defend."""
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return max(0.0, (centre - margin) / denom)


# --------------------------------------------------------------- source readers
def _read_hold_ledger() -> dict:
    """Dip-hold paper positions -> resolved samples + pending count.

    Resolved = WIN3/WIN5/TIMEOUT. OPEN rows are pending — never wins.
    Gross P&L: cur_ret_pct at exit (WIN3 rows carry +3.0 by construction)."""
    if not os.path.exists(HOLD_LEDGER):
        return {"samples": [], "pending": 0, "available": False}
    with open(HOLD_LEDGER, encoding="utf-8") as _f:
        rows = [json.loads(l) for l in _f if l.strip()]
    samples, pending = [], 0
    for r in rows:
        st = r.get("status")
        if st in ("WIN3", "WIN5", "TIMEOUT"):
            samples.append({"symbol": r.get("symbol"),
                            "win": st in WIN_STATUSES,
                            "gross_pnl_pct": r.get("cur_ret_pct"),
                            "days_held": r.get("days_held", 0),
                            "source": "hold_ledger"})
        else:                                   # OPEN / anything unresolved
            pending += 1
    return {"samples": samples, "pending": pending, "available": True}


def _read_mass_trades() -> dict:
    """1D/2D quick paper trades -> resolved samples + pending + ambiguous."""
    if not os.path.exists(MASS_TRADES):
        return {"samples": [], "pending": 0, "ambiguous": 0, "available": False}
    try:
        with open(MASS_TRADES, encoding="utf-8") as _f:
            data = json.load(_f) or {}
    except Exception:
        return {"samples": [], "pending": 0, "ambiguous": 0, "available": False}
    samples, pending, ambiguous = [], 0, 0
    for t in data.get("trades", []):
        oc = t.get("outcome")
        if oc in AMBIGUOUS_STATUSES:
            ambiguous += 1                       # excluded: unknowable, not a win
        elif oc in WIN_STATUSES or oc in LOSS_STATUSES:
            samples.append({"symbol": t.get("symbol"),
                            "win": oc in WIN_STATUSES,
                            "gross_pnl_pct": t.get("pnl_pct"),
                            "source": "mass_paper_trades"})
        else:                                    # no outcome yet
            pending += 1
    return {"samples": samples, "pending": pending, "ambiguous": ambiguous,
            "available": True}


def _read_live_predictions() -> dict:
    """V8 batch signals -> ONE resolved sample per signal (primary TF preferred,
    else shortest resolved TF) + pending signal count. Per-TF outcomes of one
    entry are near-perfectly correlated — counting each would fabricate n."""
    if not os.path.exists(LIVE_PREDICTIONS):
        return {"samples": [], "pending": 0, "available": False}
    try:
        batches = json.load(open(LIVE_PREDICTIONS, encoding="utf-8")) or []
    except Exception:
        return {"samples": [], "pending": 0, "available": False}
    samples, pending = [], 0
    for b in batches if isinstance(batches, list) else []:
        for p in b.get("predictions", []):
            targets = p.get("targets", {}) or {}
            resolved = {tf: t for tf, t in targets.items()
                        if t.get("status") in WIN_STATUSES | LOSS_STATUSES}
            if not resolved:
                pending += 1
                continue
            primary = f"{p.get('primary_tf')}D"
            tf = primary if primary in resolved else \
                min(resolved, key=lambda k: resolved[k].get("days", 999))
            t = resolved[tf]
            samples.append({"symbol": p.get("symbol"),
                            "win": t["status"] in WIN_STATUSES,
                            "gross_pnl_pct": t.get("actual_pnl_pct"),
                            "source": "live_predictions"})
    return {"samples": samples, "pending": pending, "available": True}


def _oos_baseline() -> dict:
    """Validated OOS backtest baseline (context ONLY — backtest != live gate)."""
    try:
        d = json.load(open(DIP_HOLD_OOS, encoding="utf-8"))
        for r in d.get("results", []):
            if r.get("target_pct") == 3.0:
                return {"win_rate_full_pct": r["full"]["win_rate_pct"],
                        "win_rate_recent_half_pct": r["second_half"]["win_rate_pct"],
                        "net_pct_per_trade_recent": r["second_half"]["net_pct_per_trade"],
                        "oos_trades": r["full"]["trades"],
                        "artifact": "outputs/reports/dip_hold_oos.json",
                        "note": "OOS BACKTEST baseline for context — the live gate "
                                "counts ONLY resolved live signals (Rule #65)"}
    except Exception:
        pass
    return {"note": "dip_hold_oos.json unavailable", "artifact": None}


# --------------------------------------------------------------- strategy stats
def _strategy_block(name: str, samples: list, pending: int) -> dict:
    """Per-strategy resolved stats + the Rule #56/#57 gate for THIS strategy."""
    n = len(samples)
    wins = sum(1 for s in samples if s["win"])
    raw = wins / n * 100 if n else 0.0
    wilson = _wilson_lb(wins, n) * 100
    gross = [s["gross_pnl_pct"] for s in samples if s.get("gross_pnl_pct") is not None]
    avg_gross = sum(gross) / len(gross) if gross else None
    avg_net = (avg_gross - ROUND_TRIP_COST_PCT) if avg_gross is not None else None

    gate_resolved_ok = n >= GATE_MIN_RESOLVED
    gate_winrate_ok = n > 0 and raw >= GATE_MIN_WINRATE_PCT

    # --- the two vetoes. Either one forces the gate CLOSED regardless of live stats. ---
    losses_observed = n - wins
    lossless = name in LOSSLESS_LEDGER_STRATEGIES and n > 0 and losses_observed == 0
    falsified = _falsification_check(name)
    gate_met = gate_resolved_ok and gate_winrate_ok and not lossless and not falsified

    # Whether the OOS veto could even be EVALUATED. Reported, never gated on: a missing
    # artifact must not manufacture a falsification (that would be fabricating evidence), but
    # it must not vanish silently either — the veto and the repo-wide stale-edge guard both
    # key off this artifact, so they would go quiet together with no signal at all.
    evidence = _falsification_evidence_status(name)
    evidence["veto_active"] = bool(falsified)

    missing = []
    if falsified:
        missing.append(f"FALSIFIED — {falsified['reason']}")
    elif evidence["registered"] and not evidence["falsification_evidence_present"]:
        # NOTE: deliberately avoids the token "falsified" in any case — consumers of
        # what_is_missing (this module's own self-check test and
        # engines/testing/test_no_stale_edge_claims.py) treat that token as "this strategy IS
        # falsified", and an UNCHECKED veto is not a falsification.
        missing.append(
            f"UNCHECKED OOS veto: {evidence['note']} Verdict for {name} rests only on the "
            f"remaining checks below.")
    if lossless:
        missing.append(
            f"resolution-biased sample: {n} resolved, {losses_observed} losses. This ledger "
            f"closes a position only on a win, so the {raw:.1f}% win rate is forced by "
            f"construction and cannot be used for the gate. {pending} still open.")
    if not gate_resolved_ok:
        missing.append(f"only {n} resolved {name.replace('_', '-')}"
                       f"{'s' if n != 1 else ''}, need {GATE_MIN_RESOLVED - n} more")
    if n > 0 and not gate_winrate_ok:
        missing.append(f"win rate {raw:.1f}% is below the {GATE_MIN_WINRATE_PCT:.0f}% gate")
    if n == 0:
        missing.append("no resolved outcomes at all yet")

    block = {
        "resolved": n,
        "pending_open": pending,
        "wins": wins,
        "losses": n - wins,
        "win_rate_raw_pct": round(raw, 1),
        "win_rate_wilson_lb95_pct": round(wilson, 1),
        "avg_gross_pnl_pct": round(avg_gross, 2) if avg_gross is not None else None,
        "avg_net_pnl_pct": round(avg_net, 2) if avg_net is not None else None,
        "cost_assumption_pct": ROUND_TRIP_COST_PCT,
        "gate": {"min_resolved": GATE_MIN_RESOLVED,
                 "min_win_rate_pct": GATE_MIN_WINRATE_PCT,
                 "resolved_ok": gate_resolved_ok,
                 "win_rate_ok": gate_winrate_ok,
                 "gate_met": gate_met},
        "falsification_evidence": evidence,
        "what_is_missing": missing,
    }
    # Resolution/survivorship bias: with pending positions outstanding, wins
    # resolve fast (target hit) while losses only resolve at timeout — a small
    # early resolved sample is winner-biased. Say so plainly.
    if n < SMALL_SAMPLE_N:
        note = (f"SMALL SAMPLE (n={n} < {SMALL_SAMPLE_N}): treat the raw rate as "
                f"provisional — Wilson 95% LB is {wilson:.1f}%.")
        if pending > 0:
            note += (f" RESOLUTION BIAS: {pending} positions still OPEN; wins "
                     "resolve quickly at target, losses only at timeout, so the "
                     "resolved-so-far sample is skewed toward winners.")
        block["survivorship_note"] = note
    return block


# ---------------------------------------------------------------------- verdict
def build_verdict() -> dict:
    today = date.today()

    hold = _read_hold_ledger()
    mass = _read_mass_trades()
    livep = _read_live_predictions()

    dip = _strategy_block("dip_hold", hold["samples"], hold["pending"])
    short_samples = mass["samples"] + livep["samples"]
    short_pending = mass["pending"] + livep["pending"]
    short = _strategy_block("short_tf", short_samples, short_pending)
    short["ambiguous_excluded"] = mass.get("ambiguous", 0)

    days_in_test = (today - TEST_START).days
    days_to_review = (REVIEW_DUE - today).days

    # Deployment verdict keys off dip_hold: it is the strategy this gate would deploy IF it
    # ever passes (Rule #65). short_tf is measured for veto/diagnostics, not deployment.
    # dip_falsified is computed ONCE here (not "only when gate_met is False") specifically so
    # verdict.deployment_strategy below can be DERIVED from the same veto that already decided
    # gate_met, instead of being a hand-written label that can drift out of sync with it — see
    # the 28-Aug-2026 fix note further down for the incident this closes.
    gate_met = dip["gate"]["gate_met"]
    dip_falsified = _falsification_check("dip_hold")
    missing = []
    for label, blk in (("dip_hold", dip), ("short_tf", short)):
        missing += [f"{label}: {m}" for m in blk["what_is_missing"]]

    if gate_met:
        reco = ("Gate MET on dip_hold. Ye sirf test ka result hai, salah nahi: ye tool "
                "koi order nahi lagata.")
    else:
        dip_n, dip_wr = dip["resolved"], dip["win_rate_raw_pct"]
        falsified = dip_falsified
        if falsified:
            # Do NOT say "wait for more samples" — no number of samples can lift this.
            reco = (f"Gate NOT met — real money abhi NAHI, aur ab ye intezaar ka maamla "
                    f"NAHI hai. Dip-hold OOS-FALSIFIED hai: random entry usse behtar karti "
                    f"hai (dip_steelman p=0.0; dip_clusterrobust me 47 me se 45 stocks pe "
                    f"random jeeta). Live ledger ka {dip_wr:.1f}% win rate isliye dikhta hai "
                    f"kyunki hold sirf +3% par band hota hai, haar par kabhi nahi — "
                    f"{dip_n} resolved me {dip['losses']} loss. {dip['pending_open']} abhi "
                    f"OPEN hain. Aur samples se ye gate kabhi nahi khulega; sirf ek NAYA "
                    f"paas hone wala OOS artifact hi ise khol sakta hai (Rule #65). "
                    f"Short-TF ({short['resolved']} resolved @ "
                    f"{short['win_rate_raw_pct']:.1f}%) bhi confirm karta hai ki quick "
                    f"trades me koi edge nahi.")
        else:
            # The OOS veto could not be evaluated (evidence file gone/unreadable) -> say so
            # FIRST. Without this the reco reads like an ordinary "just wait for more
            # samples" case, which is exactly the silent degradation this block guards.
            ev = dip.get("falsification_evidence", {})
            ev_warn = ""
            if ev.get("registered") and not ev.get("falsification_evidence_present"):
                ev_warn = (f"CHETAVNI: dip-hold ka OOS falsification-evidence "
                           f"({ev.get('path')}) padha hi nahi ja saka "
                           f"({ev.get('status')}) — woh veto is baar CHECK HI NAHI hua. "
                           f"Iska matlab 'edge theek hai' NAHI; matlab pata hi nahi chala. "
                           f"File wapas laao ya naya OOS artifact banao. ")
            # Only claim the sample is short when it actually is — with 163 resolved rows a
            # "need 30+" sentence would be plainly false.
            need = (f"gate ko {GATE_MIN_RESOLVED}+ resolved chahiye. "
                    if dip_n < GATE_MIN_RESOLVED else "")
            reco = (f"{ev_warn}"
                    f"Gate NOT met — real money abhi NAHI (Rule #57 paper-only jaari). "
                    f"Dip-hold ke paas {dip_n} resolved outcomes hain "
                    f"({dip_wr:.1f}% win rate, Wilson LB "
                    f"{dip['win_rate_wilson_lb95_pct']:.1f}%), {need}"
                    f"{dip['pending_open']} dip-holds abhi OPEN hain — unke resolve "
                    f"hone ka intezaar karo, jaldbaazi se sample winner-biased "
                    f"dikhega. Short-TF ({short['resolved']} resolved @ "
                    f"{short['win_rate_raw_pct']:.1f}%) confirm karta hai ki quick "
                    f"trades me koi edge nahi — woh kabhi deploy nahi hoga.")

    out = {
        # Rule #67 provenance: canonical for the Rule #56/#57 deployment gate
        # (gate_met + the live resolved tallies). It is the ONLY writer of that
        # verdict. The OOS numbers it echoes under
        # `oos_backtest_baseline_context_only` are READ from dip_hold_oos.json
        # (that block names its own artifact) — never recomputed here.
        "_meta": meta_block("canonical", "engines/validation/forward_test_verdict.py"),
        "generated": datetime.now().isoformat(timespec="seconds"),
        "test_start": TEST_START.isoformat(),
        "review_due": REVIEW_DUE.isoformat(),
        "days_in_test": days_in_test,
        "days_to_review": days_to_review,
        "gate_definition": {
            "rule": "Rule #56/#57: real money ONLY after >=30 RESOLVED live "
                    "signals AND >=60% win rate on the strategy in question. "
                    "OPEN positions are pending — never counted, never wins.",
            "min_resolved": GATE_MIN_RESOLVED,
            "min_win_rate_pct": GATE_MIN_WINRATE_PCT,
        },
        "strategies": {"dip_hold": dip, "short_tf": short},
        "sources": {
            "hold_ledger": {"path": "outputs/trades/hold_ledger.jsonl",
                            "available": hold["available"],
                            "resolved": len(hold["samples"]),
                            "pending_open": hold["pending"]},
            "mass_paper_trades": {"path": "outputs/trades/mass_paper_trades.json",
                                  "available": mass["available"],
                                  "resolved_used": len(mass["samples"]),
                                  "ambiguous_excluded": mass.get("ambiguous", 0),
                                  "pending": mass["pending"]},
            "live_predictions": {"path": "live_predictions.json",
                                 "available": livep["available"],
                                 "signals_used": len(livep["samples"]),
                                 "pending_signals": livep["pending"],
                                 "note": "one sample per signal (primary TF) — "
                                         "per-TF outcomes are correlated"},
        },
        "oos_backtest_baseline_context_only": _oos_baseline(),
        "verdict": {
            "gate_met": gate_met,
            # FIXED 28-Aug-2026: this used to be a hardcoded literal string, "dip_hold (only
            # validated edge — Rule #65)", that never changed regardless of what the rest of
            # this artifact said. When dip_hold was later OOS-falsified (dip_steelman.json,
            # dip_clusterrobust.json — a matched random entry beats it) and what_is_missing[0]
            # started saying "FALSIFIED", this label kept calling it "the only validated edge"
            # one field away — one canonical artifact asserting both at once. gate_met and the
            # veto logic were NEVER wrong (dip_falsified already gates gate_met above); only
            # this text label had drifted. It is now DERIVED from the same dip_falsified/
            # gate_met state everything else here already uses, so it cannot drift again —
            # test_forward_test_verdict.py::test_no_field_calls_a_falsified_strategy_validated
            # asserts this mechanically on every future artifact this module writes.
            "deployment_strategy": (
                "dip_hold — gate MET, see recommendation for sizing" if gate_met else
                "none — dip_hold is FALSIFIED (see what_is_missing[0]); not deployable, not "
                "\"the validated edge\", regardless of live win rate" if dip_falsified else
                "none — gate not yet met (see what_is_missing)"
            ),
            "what_is_missing": missing,
            "recommendation": reco,
        },
        "note": ("Auto-computed go/no-go for the 30-day forward test review. "
                 "Backtest numbers are context only; the gate counts resolved "
                 "LIVE outcomes exclusively. Strategies never pooled."),
    }
    return out


def _atomic_write_json(path: str, obj: dict) -> None:
    """Write JSON via tmp + os.replace (atomic, crash-safe)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_json(path, obj)


def _print_summary(out: dict) -> None:
    dip = out["strategies"]["dip_hold"]
    short = out["strategies"]["short_tf"]
    v = out["verdict"]
    print("=" * 70)
    print("FORWARD TEST VERDICT — Rule #56/#57 go/no-go gate")
    print("=" * 70)
    print(f"Test start {out['test_start']} | day {out['days_in_test']} of 30 | "
          f"review due {out['review_due']} ({out['days_to_review']} days)")
    print(f"Gate: >= {GATE_MIN_RESOLVED} resolved AND >= "
          f"{GATE_MIN_WINRATE_PCT:.0f}% win rate (per strategy)")
    print()
    for name, blk in (("DIP_HOLD (deployment candidate)", dip),
                      ("SHORT_TF (veto/diagnostic only)", short)):
        g = blk["gate"]
        print(f"{name}")
        print(f"  resolved {blk['resolved']:4d} | pending/OPEN {blk['pending_open']:4d} | "
              f"wins {blk['wins']} / losses {blk['losses']}")
        print(f"  win rate raw {blk['win_rate_raw_pct']}% | "
              f"Wilson 95% LB {blk['win_rate_wilson_lb95_pct']}%")
        print(f"  avg P&L gross {blk['avg_gross_pnl_pct']}% -> net "
              f"{blk['avg_net_pnl_pct']}% (after {ROUND_TRIP_COST_PCT}% round-trip)")
        print(f"  gate: resolved_ok={g['resolved_ok']} win_rate_ok={g['win_rate_ok']} "
              f"-> {'MET' if g['gate_met'] else 'NOT MET'}")
        ev = blk.get("falsification_evidence") or {}
        if ev.get("registered") and not ev.get("falsification_evidence_present"):
            print(f"  ! OOS VETO NOT CHECKED — evidence {ev.get('path')} "
                  f"{ev.get('status')}. Unchecked, NOT cleared.")
        if blk.get("survivorship_note"):
            print(f"  ! {blk['survivorship_note']}")
        if blk.get("ambiguous_excluded"):
            print(f"  (ambiguous same-day excluded: {blk['ambiguous_excluded']})")
        print()
    print("-" * 70)
    print(f"VERDICT: gate_met = {v['gate_met']}")
    for m in v["what_is_missing"]:
        print(f"  missing -> {m}")
    print()
    print(f"IN WORDS: {v['recommendation']}")
    base = out["oos_backtest_baseline_context_only"]
    if base.get("artifact"):
        print()
        print(f"(Context only: OOS backtest {base['win_rate_full_pct']}% full / "
              f"{base['win_rate_recent_half_pct']}% recent half on "
              f"{base['oos_trades']} trades — backtest != live, gate ignores it.)")
    print("=" * 70)


def main() -> dict:
    out = build_verdict()
    _atomic_write_json(OUTPUT, out)
    _print_summary(out)
    print(f"saved -> {os.path.relpath(OUTPUT, _ROOT)}")
    return out


if __name__ == "__main__":
    main()
