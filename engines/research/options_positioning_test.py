"""
P1.6 — OPTIONS-POSITIONING COMPLETENESS TEST (index option-chain OI -> short-horizon Nifty timing).

ROADMAP RECONSTRUCTION: P1.6 was a FROZEN-ROADMAP *stub*, never executed. The planning notes
named under "source" below are not part of this repository; all they specified was:
  * scope: "Nifty + Bank Nifty + top stocks"
  * variables: PCR (Put-Call Ratio), Max-Pain strike, OI build-up by strike, IV changes
  * folklore thresholds ONLY: "PCR < 0.7 = bullish, > 1.3 = bearish"; "max pain = magnet"
  * intended use: a DAILY report feeding short-term directional (cash/index) timing
It does NOT freeze holding periods, entry timing, benchmark/control, costs, kill criteria, or a backtest
family. So this is a HYPOTHESIS STUB -> ONE fresh prereg is created below, with every choice
the roadmap omitted explicitly marked `newly_frozen`. No parameter sweep beyond the declared family.

  Rule #57 research-only.  Rule #65 measured, not predicted.  Rule #66 authentic NSE derivatives data
  only (F&O bhavcopy) — NO proxy/fabricated/reconstructed option observations; NO future-chain / expiry
  outcome used for max-pain.  Rule #67 reads the canonical NIFTY 50 index series; does not redefine KPIs.

The prereg hash is LOCKED before any options-data inspection (lock_prereg, run first).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note

ARTIFACT = "options_positioning_test.json"
UNDERLYING = "NIFTY50"   # canonical index_tri series (is_tri=0 = PRICE index)


# ============================================================ roadmap reconstruction (saved in the result)
ROADMAP_RECONSTRUCTION = {
    "original_hypothesis": "Option-chain positioning (PCR, max-pain, OI build-up, IV) on the index "
                           "predicts short-term direction; 'PCR<0.7 = bullish, >1.3 = bearish', "
                           "'max pain = magnet' (folklore).",
    "original_scope": "Nifty + Bank Nifty + top stocks (BUILD_ROADMAP Tool #11 output line).",
    "frozen_variables": ["PCR (put/call ratio)", "Max-Pain strike", "OI build-up by strike", "IV changes"],
    "intended_use": "daily report -> short-term cash/index directional timing.",
    "prior_expected_edge": "NONE quantified (folklore bands only).",
    "frozen_thresholds_holdings_criteria": False,   # only directional folklore; no backtest spec
    "source": ["docs/guides/BUILD_ROADMAP.md (Tool #11 options_max_pain.py)",
               "docs/decisions/BLOG_POST.md (Phase-2 smart-money signals queue)",
               "docs/guides/POWER_FEATURES_YOU_MIGHT_NOT_KNOW.md / STOCK_ANALYSIS_TEMPLATE.md (PCR bands)"],
    "live_engine_status": "engines/scanning/options_max_pain.py source absent (only a .pyc) — it was a "
                          "LIVE daily scanner, never a backtest; no thresholds recoverable from it.",
}


# ============================================================ PIT signal math (pure; NO data touched)
def compute_pcr_oi(chain):
    """PCR on OPEN INTEREST for one trading day's near-expiry chain. chain = list of dicts with
    option_type ('CE'/'PE') and open_interest. Returns put_OI/call_OI, or None if call OI == 0
    (zero denominator handled explicitly). PURE, PIT (uses only that day's chain)."""
    ce = sum(float(r["open_interest"]) for r in chain if r.get("option_type") == "CE")
    pe = sum(float(r["open_interest"]) for r in chain if r.get("option_type") == "PE")
    if ce <= 0:
        return None
    return pe / ce


def compute_max_pain(chain):
    """Max-pain strike from ONE day's strike-OI snapshot, PIT-correct. For each candidate settlement S
    (each listed strike), total option-writer payout =
        sum_K [ CE_OI_K * max(0, S - K) + PE_OI_K * max(0, K - S) ].
    Max-pain = the S minimising that total. Uses ONLY the contemporaneous OI — NEVER the expiry outcome
    or any future chain state. Returns (maxpain_strike, n_strikes) or (None,0) if <3 strikes. PURE."""
    by_strike = {}
    for r in chain:
        k = float(r["strike"]); ot = r.get("option_type")
        oi = float(r["open_interest"])
        d = by_strike.setdefault(k, {"CE": 0.0, "PE": 0.0})
        if ot in ("CE", "PE"):
            d[ot] += oi
    strikes = sorted(by_strike)
    if len(strikes) < 3:
        return None, len(strikes)
    best_S, best_pain = None, None
    for S in strikes:
        pain = 0.0
        for K in strikes:
            pain += by_strike[K]["CE"] * max(0.0, S - K)
            pain += by_strike[K]["PE"] * max(0.0, K - S)
        if best_pain is None or pain < best_pain:
            best_pain, best_S = pain, S
    return best_S, len(strikes)


# ============================================================ the FROZEN fresh pre-registration
def prereg():
    """The BINDING fresh pre-registration for P1.6 (deterministic -> stable hash). Every choice the
    roadmap omitted is marked `newly_frozen`. Locked BEFORE any options-data inspection."""
    return {
        "stated_before_run": True,
        "test_name": "options_positioning_p1_6",
        "roadmap_status": "STUB — folklore thresholds only; this prereg freezes the omitted backtest spec.",
        "hypothesis": "Index option-chain positioning predicts short-horizon NIFTY 50 direction: low PCR "
                      "(call-heavy = bullish per roadmap folklore) and spot-below-max-pain (upward "
                      "'magnet') precede outperformance of a long-Nifty position.",
        "economic_mechanism": "Option writers' OI reveals dealer/institution positioning; PCR (put/call "
                              "OI) and the max-pain strike are theorised to anchor/predict spot short-term.",
        "underlying": {"symbol": UNDERLYING, "series": "research.db index_tri NIFTY50 (is_tri=0 = PRICE)",
                       "newly_frozen": "scope NARROWED from roadmap's 'Nifty + Bank Nifty + top stocks' "
                                       "to NIFTY 50 index ONLY — the single cleanest/most-liquid underlying "
                                       "(minimal defensible family)."},
        "options_variables": {
            "PCR_oi": "sum(PE open_interest)/sum(CE open_interest) over the CURRENT near-expiry chain, "
                      "from day-t EOD F&O bhavcopy OI (NOT volume); zero CE OI -> undefined (day skipped).",
            "max_pain": "strike minimising total writer payout sum_K[CE_OI_K*max(0,S-K)+PE_OI_K*max(0,K-S)] "
                        "over listed strikes S, from day-t OI ONLY; NEVER expiry outcome / future chain "
                        "(no-hindsight clause).",
            "newly_frozen": "PCR is OI-based (not volume); near-expiry chain only; both PIT from day-t close.",
        },
        "signals": {
            "family_size": 2,
            "A_PCR_timing": {"rule": "LONG NIFTY for t+1 iff PCR_oi(t) < 1.0 else CASH",
                             "newly_frozen": "binary divider 1.0 (roadmap gave 0.7/1.3 bands but no binary "
                                             "backtest cutoff); direction = roadmap's 'low PCR = bullish'."},
            "B_maxpain_magnet": {"rule": "LONG NIFTY for t+1 iff spot_t < max_pain_strike(t) else CASH",
                                 "newly_frozen": "magnet direction (below max-pain -> expect up) frozen "
                                                 "from the 'max pain = magnet' folklore."},
            "note": "ONLY these two signals; no threshold sweep; no third variant.",
        },
        "entry_timing": "signal computed from day-t EOD OI; position entered at t+1 close (lookahead-safe; "
                        "OI is known at t close).",
        "holding_sessions": 5,   # ~1 week
        "holding_newly_frozen": "5 trading sessions (~1 week) — the near-term horizon options positioning "
                                "is theorised to inform; single holding, no sweep.",
        "backtest_mode": "P0.2 harness TRADE mode with event_entries on the NIFTY50 index-level panel "
                         "(close=high=index level; target unreachable -> time exit at 5 sessions).",
        "costs_pct": 0.66,
        "tax": {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 365},
        "benchmark": "buy-hold NIFTY 50 over the window — PRICE index (is_tri=0; TRI absent) -> labelled "
                     "PRICE; true TRI bar ~1.3%/yr higher (kill therefore conservative).",
        "controls": ["buy-hold PRICE index", "random-entry matched to feasible event count"],
        "survivorship": "index-level single underlying -> constituent-survivorship N/A (the index is a "
                        "maintained construct; noted, not BOUNDS in the stock sense).",
        "min_independent_events": 100,
        "criteria": [
            {"desc": "holdout slot-portfolio net CAGR >= buy-hold + 1.0%/yr",
             "left": "holdout.net_cagr_pct", "op": ">=", "right": "holdout.buyhold_cagr_plus_1"},
            {"desc": "holdout strategy beats random-entry (random_minus_strategy_net < 0)",
             "left": "holdout.random_minus_strategy_net", "op": "<", "right": 0.0},
            {"desc": ">= 100 independent signal events",
             "left": "total_events", "op": ">=", "right": 100},
        ],
        "decision": "ADOPT a signal ONLY if ALL criteria pass on the honestly-sourced >=5y PIT options "
                    "data AND it survives the family FDR (2 tests). Else KILLED. If the PIT options data "
                    "cannot be built (>=5y, >=1000 trading dates, contract-level OI, no future-chain "
                    "reconstruction), verdict = PARKED-DATA-INCOMPLETE (neither ADOPT nor KILL).",
        "no_max_pain_hindsight": "max-pain for date t computed ONLY from expiry/strike OI observable on/"
                                 "before t; never from expiry outcome or future chain state.",
    }


def lock_prereg(write=True):
    """Write the frozen prereg + roadmap reconstruction + hash + lock timestamp BEFORE any options data
    is inspected. Deterministic prereg -> stable hash (verify_prereg passes on a later data-complete run)."""
    pr = prereg()
    ph = prereg_hash(pr)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/options_positioning_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/options_positioning_test.py"}
    artifact = {
        "_meta": meta,
        "test_name": "options_positioning_p1_6",
        "status": "PREREG LOCKED — options-data inspection not yet started",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "roadmap_reconstruction": ROADMAP_RECONSTRUCTION,
        "prereg": pr,
        "prereg_hash": ph,
        "prereg_locked_at": locked_at,
        "multiple_testing": bh_note(pr["signals"]["family_size"]),
        "rules": ["#57 research-only", "#65 measure-not-predict", "#66 authentic NSE F&O data only, no "
                  "future-chain/max-pain lookahead", "#67 reads canonical NIFTY50 index"],
    }
    if write:
        write_json(output_path(ARTIFACT, "reports"), artifact)
    return artifact


if __name__ == "__main__":
    a = lock_prereg(write=True)
    print("P1.6 PREREG LOCKED")
    print("prereg_hash:", a["prereg_hash"])
    print("prereg_locked_at:", a["prereg_locked_at"])
    print("frozen_thresholds_in_roadmap:", a["roadmap_reconstruction"]["frozen_thresholds_holdings_criteria"])
    print("artifact:", output_path(ARTIFACT, "reports"))
