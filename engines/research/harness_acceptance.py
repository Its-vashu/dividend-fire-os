"""
HARNESS ACCEPTANCE (P0.2) — the harness is only TRUSTED after it reproduces two KNOWN results:
  (a) dip-vs-random: random entry BEATS the dip rule (per dip_generalization_experiment.json:
      random win 97.3% > dip 93.1%). If our machine says the same on freshly-ingested data, the
      trade backtest + matched random control are wired correctly.
  (b) index momentum-timing UNDERPERFORMS buy-and-hold (per scorecard.json india: timing CAGR
      5.3% < buy-hold 10.7%). If our machine says the same, the timing backtest + buy-hold control
      are wired correctly.
Both criteria are PRE-REGISTERED before the run. PASS = direction reproduced (tolerance = sign of
the effect, not exact magnitude — a different universe/window shifts levels but not the finding).
Writes outputs/reports/harness_acceptance.json. Network (yfinance) via research_ingest; research-only.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import research_db as rdb
from engines.research import research_ingest as ing
from engines.research import edge_harness as H

# reference values (from the artifacts we must reproduce the DIRECTION of)
REF = {
    "dip_generalization": {"dip_win_pct": 93.1, "random_win_pct": 97.3, "dip_net": 0.865,
                           "random_net": 1.875, "source": "outputs/reports/dip_generalization_experiment.json"},
    "scorecard_momentum_india": {"strat_cagr": 5.3, "bh_cagr": 10.7,
                                 "source": "outputs/cache/scorecard.json"},
}


def _ensure_data(con, min_symbols=25, reingest=False):
    counts = rdb.table_counts(con)
    if reingest or (counts.get("distinct_bhav_symbols") or 0) < min_symbols:
        rdb.seed_unknown_gaps(con)
        ing.ingest_prices(con, ing.RESEARCH_UNIVERSE, period="10y")
        ing.ingest_corp_actions(con, ing.RESEARCH_UNIVERSE[:20])
        ing.ingest_indices(con)
        ing.ingest_fii_dii(con)
        ing.seed_constituents(con)
    return rdb.table_counts(con)


def _monthly(levels_daily, dates_daily):
    """Last observation per calendar month -> monthly series (for 12-month momentum)."""
    out, seen = [], None
    pairs = sorted(zip(dates_daily, levels_daily))
    monthly = {}
    for d, lv in pairs:
        monthly[d[:7]] = lv        # YYYY-MM -> last level in that month (sorted, so last wins)
    for k in sorted(monthly):
        out.append(monthly[k])
    return out


def run(write=True, reingest=False) -> dict:
    con = rdb.connect()
    counts = _ensure_data(con, reingest=reingest)

    # ---- (a) dip vs random (trade mode) ----
    dip_prereg = {
        "stated_before_run": True,
        "hypothesis": "The dip rule has NO edge over random entry on the HOLDOUT (reproducing "
                      "dip_generalization's central claim: random >= dip; ref random 97.3% net 1.875 "
                      "vs dip 93.1% net 0.865). Criteria capture 'no dip edge' robustly (net-delta + "
                      "win-rate band), since exact effect size shifts with universe/window.",
        "primary_metric": "holdout: random-minus-dip net/trade and win-rate delta",
        "criteria": [
            {"desc": "random net/trade >= dip net/trade (dip has NO economic edge over random)",
             "left": "holdout.random_minus_strategy_net", "op": ">=", "right": 0.0},
            {"desc": "random win-rate not materially below dip (within 2pp -> no dip win-rate edge)",
             "left": "holdout.random_minus_strategy_win", "op": ">=", "right": -2.0},
            {"desc": "dip win-rate in a sane band >=80 (machine sanity)",
             "left": "holdout.strategy.win_rate_pct", "op": ">=", "right": 80.0},
        ],
        "reference": REF["dip_generalization"],
    }
    dip_spec = H.define_test("acceptance_dip_vs_random", universe=ing.RESEARCH_UNIVERSE,
                             entry_rule=H.dip_entry, entry_rule_name="dip_entry(0.95x20d high, >200MA)",
                             exit_rule={"target_pct": 3.0}, holding=180, costs=0.66, tax=None)
    dip_art = H.run_test(dip_spec, dip_prereg, con=con, family_size=2, seed=42, write=write)

    # ---- (b) momentum timing vs buy-hold (timing mode, full series to mirror the reference) ----
    idx = rdb.get_index_series(con, "NIFTY50")
    monthly = _monthly(idx["level"], idx["dates"]) if idx["level"] else []
    mom_prereg = {
        "stated_before_run": True,
        "hypothesis": "12-month index momentum-timing UNDERPERFORMS buy-and-hold on the CAGR "
                      "(reproducing scorecard india: timing 5.3% < buy-hold 10.7%).",
        "primary_metric": "full-period CAGR: timing vs buy-hold",
        "criteria": [
            {"desc": "timing CAGR < buy-hold CAGR (timing underperforms)",
             "left": "holdout.strategy.cagr_pct", "op": "<", "right": "holdout.buyhold.cagr_pct"},
        ],
        "reference": REF["scorecard_momentum_india"],
        "note": "splits=(0,0,1): holdout = full series, to mirror the reference's full-period statistic.",
    }
    mom_spec = H.define_test("acceptance_momentum_vs_buyhold", universe="NIFTY50",
                             mode="timing", signal=H.mom12_signal)
    if len(monthly) >= 36:
        mom_art = H.run_test(mom_spec, mom_prereg, con=con, index_levels=monthly,
                             splits=(0.0, 0.0, 1.0), family_size=2, seed=42, write=write)
    else:
        mom_art = {"error": f"insufficient monthly index history ({len(monthly)} months) — "
                            "reproduction of (b) needs >=36 months; recorded as a data gap.",
                   "prereg_evaluation": {"all_pass": False}}

    dip_pass = dip_art.get("prereg_evaluation", {}).get("all_pass", False)
    mom_pass = mom_art.get("prereg_evaluation", {}).get("all_pass", False)

    def _hsum(a):
        if "walk_forward" not in a:
            return {"error": a.get("error")}
        h = a["walk_forward"].get("holdout", {})
        return {"holdout": h, "prereg_hash": a.get("prereg_hash"),
                "prereg_verified": H.verify_prereg(a), "all_pass": a["prereg_evaluation"]["all_pass"],
                "artifact": f"outputs/research/harness_{a['test_name']}.json".lower().replace(" ", "_")}

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/harness_acceptance.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/harness_acceptance.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "purpose": "Prove the edge-test harness reproduces 2 KNOWN results before it is trusted (P0.2).",
        "reference": REF,
        "tests": {"dip_vs_random": _hsum(dip_art), "momentum_timing_vs_buyhold": _hsum(mom_art)},
        "acceptance": {"dip_vs_random_pass": bool(dip_pass),
                       "momentum_underperforms_pass": bool(mom_pass),
                       "all_pass": bool(dip_pass and mom_pass)},
        "data_provenance": {"counts": counts, "gaps": rdb.list_gaps(con)},
        "multiple_testing": H.bh_note(2),
        "verdict": _verdict(dip_art, mom_art, dip_pass, mom_pass),
    }
    if write:
        write_json(output_path("harness_acceptance.json", "reports"), out)
    con.close()
    return out


def _verdict(dip_art, mom_art, dip_pass, mom_pass):
    dh = dip_art.get("walk_forward", {}).get("holdout", {})
    ds, dr = dh.get("strategy", {}), dh.get("random", {})
    mh = mom_art.get("walk_forward", {}).get("holdout", {}) if "walk_forward" in mom_art else {}
    ms, mb = mh.get("strategy", {}), mh.get("buyhold", {})
    both = dip_pass and mom_pass
    return (
        f"(a) dip {ds.get('win_rate_pct')}% vs random {dr.get('win_rate_pct')}% -> "
        f"random {'beats' if dip_pass else 'does NOT beat'} dip (ref 93.1 vs 97.3). "
        f"(b) timing {ms.get('cagr_pct')}% vs buy-hold {mb.get('cagr_pct')}% -> timing "
        f"{'underperforms' if mom_pass else 'does NOT clearly underperform'} (ref 5.3 vs 10.7). "
        f"HARNESS {'TRUSTED (both acceptance results reproduced)' if both else 'NOT yet trusted'}. "
        "Data caveats: survivorship-BOUNDS (no PIT constituents), TRI proxy (price index), delivery%/"
        "SAST gaps — all recorded. Research-only (Rule #57)."
    )


if __name__ == "__main__":
    import json as _json
    r = run(write=True, reingest=False)
    print(_json.dumps({"acceptance": r["acceptance"],
                       "dip_holdout": r["tests"]["dip_vs_random"].get("holdout", {}).get("strategy", {}),
                       "dip_random": r["tests"]["dip_vs_random"].get("holdout", {}).get("random", {}),
                       "mom": r["tests"]["momentum_timing_vs_buyhold"].get("holdout", {}),
                       "verdict": r["verdict"]}, indent=2))
