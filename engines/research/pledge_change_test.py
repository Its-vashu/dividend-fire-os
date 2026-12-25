"""
P1.8 (bookkeeping ID, assigned post-reconstruction) — PROMOTER PLEDGE-CHANGE edge test.

QUEUE PROVENANCE: promoter pledge changes were listed in the pre-closure smart-money signal queue
and only ever existed as a SCANNER (pledge% alerts), NEVER promoted to a measured P0.2 edge test. Pledge also
appears ONLY as EXCLUDED noise in P1.1's insider-buying hypothesis + a dividend-safety risk factor.
It is economically DISTINCT from P1.1 (open-market BUYING): a pledge is a financing/collateral action.
This is the first measured edge test of the hypothesis. Fresh prereg (the roadmap froze no thresholds).

HYPOTHESIS (bullish side, harness-testable long event study): a promoter / promoter-group PLEDGE REVOKE
(de-leveraging — the promoter repays a loan and frees pledged shares) precedes outperformance.

  Rule #57 research-only.  Rule #65 measured, not predicted.  Rule #66 authentic NSE corporates-pit
  disclosures only; disclosure(PIT) date for entry, never txn-date hindsight; creation-vs-revoke taken
  EXACTLY from the source classification, no inference.  Rule #67 reads price/universe artifacts.

Reuses the P1.1 event-study machinery (find_clusters-style dedup + backtest_clusters through the P0.2
harness). Prereg hash LOCKED before any pledge data is inspected.
"""
from __future__ import annotations
import os, sys
from datetime import datetime, timezone
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note

ARTIFACT = "pledge_change_test.json"


def prereg():
    return {
        "stated_before_run": True,
        "test_name": "promoter_pledge_change",
        "bookkeeping_id": "P1.8 (assigned post-reconstruction; not an original roadmap ID)",
        "roadmap_status": "STUB — smart-money queue signal, scanner-spec'd only; fresh prereg freezes the "
                          "omitted backtest spec.",
        "hypothesis": "A promoter/promoter-group PLEDGE REVOKE (de-leveraging: repaying a loan and freeing "
                      "pledged shares) precedes outperformance of a long position.",
        "economic_mechanism": "Pledge revoke signals improving promoter/company finances + reduced forced-"
                              "sale/margin-call overhang -> a positive re-rating catalyst. DISTINCT from "
                              "P1.1 open-market BUYING (cash-conviction) — pledge is a financing action.",
        "universe": "NSE stocks with promoter/promoter-group pledge disclosures (corporates-pit), point-in-"
                    "time membership absent -> survivorship BOUNDS (optimistic).",
        "primary_source_event": "NSE /api/corporates-pit per-symbol: acqMode == 'Revokation of Pledge' OR "
                                "tdpTransactionType == 'Pledge Revoke', personCategory in {Promoters, "
                                "Promoter Group}. Event = the disclosure date of such a revoke (one event "
                                "per symbol per 90-day window; dedup exact duplicates).",
        "exclusions": ["non-promoter/non-promoter-group persons", "Pledge CREATION", "all non-pledge modes",
                       "exact-duplicate disclosures"],
        "pit_observation": "disclosure/broadcast date ('date' field); entry strictly AFTER it (t+1). "
                           "Transaction date NEVER used.",
        "signal_newly_frozen": "one promoter pledge-REVOKE disclosure fires the event; dedup to one per "
                               "symbol per 90d window (mirrors P1.1). Direction = revoke->bullish (frozen).",
        "entry": "disclosure_date + 1 trading session (lookahead-safe).",
        "variants_holding": ["3m", "6m", "12m"],
        "costs_pct": 0.66,
        "tax": {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 365},
        "controls": ["buy-hold PRICE index (survivor panel; is_tri=0)", "random-entry matched to feasible event count"],
        "survivorship": "BOUNDS (no PIT constituents) -> as-run number is the OPTIMISTIC bound.",
        "family_size": 3,
        "min_independent_events": 100,
        "criteria": [
            {"desc": "holdout net CAGR >= buy-hold + 1.0%/yr", "left": "holdout.net_cagr_pct",
             "op": ">=", "right": "holdout.buyhold_cagr_plus_1"},
            {"desc": "holdout beats random-entry (random_minus_strategy_net < 0)",
             "left": "holdout.random_minus_strategy_net", "op": "<", "right": 0.0},
            {"desc": ">= 100 independent revoke events", "left": "total_events", "op": ">=", "right": 100},
        ],
        "decision": "ADOPT a holding ONLY if ALL criteria pass on the honestly-sourced >=5y data AND it "
                    "survives the family FDR (3 holdings). Else KILLED. If the pledge-revoke data cannot be "
                    "built (>=5y, >=200 symbols, >=1000 promoter pledge PIT obs), verdict = "
                    "PARKED-DATA-INCOMPLETE.",
    }


def lock_prereg(write=True):
    pr = prereg(); ph = prereg_hash(pr)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/pledge_change_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/pledge_change_test.py"}
    art = {"_meta": meta, "test_name": "promoter_pledge_change",
           "status": "PREREG LOCKED — pledge data not yet inspected",
           "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "prereg": pr, "prereg_hash": ph, "prereg_locked_at": locked_at,
           "multiple_testing": bh_note(pr["family_size"]),
           "rules": ["#57", "#65", "#66 authentic corporates-pit; source-grounded creation/revoke; no "
                     "txn-date hindsight", "#67"]}
    if write:
        write_json(output_path(ARTIFACT, "reports"), art)
    return art


if __name__ == "__main__":
    a = lock_prereg(write=True)
    print("PLEDGE PREREG LOCKED | hash", a["prereg_hash"], "| at", a["prereg_locked_at"])
