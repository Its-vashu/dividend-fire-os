"""
P1.7 (bookkeeping ID, assigned post-reconstruction) — BULK/BLOCK-DEALS edge test.

QUEUE PROVENANCE: bulk/block deals were listed in the pre-closure smart-money signal queue
and only ever existed as a SCANNER — NEVER promoted to a measured P0.2 edge test. Economically DISTINCT from P1.1 (promoter/insider disclosures), P1.3 (delivery%
microstructure) and P1.4 (aggregate FII/DII flow): bulk/block are NAMED large single-stock trades.
This is the first measured edge test. Fresh prereg (the roadmap froze no thresholds).

HYPOTHESIS: a NET-BUY bulk/block-deal day (aggregate published buy qty > sell qty for the stock) precedes
outperformance of a long position (large-investor accumulation is informative).

  Rule #57 research-only.  Rule #65 measured, not predicted.  Rule #66 authentic NSE bulk/block-deal
  archive only; trading/disclosure date PIT (deals disclosed EOD same day -> entry t+1); buy/sell EXACTLY
  from the published field, NO institutional-identity proxy or price-outcome hindsight.  Rule #67 reads
  price/universe artifacts.

Reuses the P1.1 event-study machinery (dedup + backtest_clusters through the P0.2 harness). Prereg hash
LOCKED before any bulk/block data is inspected.
"""
from __future__ import annotations
import os, sys
from datetime import datetime, timezone
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note

ARTIFACT = "bulk_block_test.json"


def prereg():
    return {
        "stated_before_run": True,
        "test_name": "bulk_block_deals",
        "bookkeeping_id": "P1.7 (assigned post-reconstruction; not an original roadmap ID)",
        "roadmap_status": "STUB — smart-money queue signal, scanner-spec'd only; fresh prereg freezes the "
                          "omitted backtest spec.",
        "hypothesis": "A NET-BUY bulk/block-deal day (published buy quantity > sell quantity for the stock) "
                      "precedes outperformance of a long position.",
        "economic_mechanism": "Bulk (>0.5% of listed shares in a day) + block (negotiated large) deals are "
                              "named large-investor trades; net accumulation is theorised to be informative. "
                              "DISTINCT from insider (promoter/KMP), delivery% (aggregate microstructure), "
                              "and FII/DII (aggregate flow).",
        "universe": "NSE stocks appearing in bulk/block deal archives; PIT membership absent -> BOUNDS.",
        "primary_source_event": "NSE historical bulk-deals + block-deals archive: per (date, symbol) sum "
                                "published BUY qty and SELL qty; NET-BUY event iff sum(buy)-sum(sell) > 0. "
                                "One event per symbol per 30-day window (dedup exact duplicates).",
        "exclusions": ["net-sell or net-flat days", "exact-duplicate deal rows",
                       "any identity/classification inferred rather than published"],
        "pit_observation": "NSE discloses bulk/block deals AFTER market close on the SAME trading day -> "
                           "observable at that day's close; entry strictly the NEXT session (t+1).",
        "signal_newly_frozen": "NET-BUY (published buy qty > sell qty) fires the event; dedup one per symbol "
                               "per 30d window. Direction = net-buy -> bullish (frozen).",
        "entry": "deal trading date + 1 trading session (lookahead-safe; EOD disclosure).",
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
            {"desc": ">= 100 independent net-buy events", "left": "total_events", "op": ">=", "right": 100},
        ],
        "decision": "ADOPT a holding ONLY if ALL criteria pass on the honestly-sourced >=5y data AND it "
                    "survives the family FDR (3 holdings). Else KILLED. If the bulk/block data cannot be "
                    "built (>=5y, >=200 symbols, >=1000 PIT event obs), verdict = PARKED-DATA-INCOMPLETE.",
    }


def lock_prereg(write=True):
    pr = prereg(); ph = prereg_hash(pr)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/bulk_block_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/bulk_block_test.py"}
    art = {"_meta": meta, "test_name": "bulk_block_deals",
           "status": "PREREG LOCKED — bulk/block data not yet inspected",
           "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "prereg": pr, "prereg_hash": ph, "prereg_locked_at": locked_at,
           "multiple_testing": bh_note(pr["family_size"]),
           "rules": ["#57", "#65", "#66 authentic NSE bulk/block archive; published buy/sell only; no "
                     "identity proxy; EOD-disclosure PIT", "#67"]}
    if write:
        write_json(output_path(ARTIFACT, "reports"), art)
    return art


if __name__ == "__main__":
    a = lock_prereg(write=True)
    print("BULK/BLOCK PREREG LOCKED | hash", a["prereg_hash"], "| at", a["prereg_locked_at"])
