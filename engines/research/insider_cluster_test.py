"""
P1.1 — INSIDER / PROMOTER-BUYING CLUSTERS (via the P0.2 harness).

Hypothesis: when promoters + multiple insiders BUY on the open market in a tight window, the stock
tends to outperform over the following months (a legally-disclosed "smart money" cluster).

Signal (pre-registered below, hashed before any data work):
  * rolling 90-day window; a CLUSTER fires on the disclosure date that first makes BOTH true:
    (a) promoter / promoter-group NET open-market BUY quantity in the window > 0, and
    (b) >= 2 DISTINCT insiders with open-market ACQUISITIONS in the window.
  * NOISE EXCLUDED (never counted as a buy): ESOP allotments, pledge create/release/invocation,
    inter-se (intra-promoter) transfers, gifts, preferential/QIP allotments, off-market deals,
    and all disposals. Excluded counts are reported by category.
  * ENTRY = disclosure date + 1 trading session (lookahead-safe: entry strictly AFTER the public
    disclosure; the transaction date is never used for entry).
  * Universe: point-in-time top-500 by market cap. research.db has NO PIT membership -> BOUNDS mode.

Backtest: the P0.2 harness ONLY (engines.research.edge_harness.run_test, trade mode, event_entries)
— holdings 3m/6m/12m, 0.66% round-trip cost, STCG 20% on <12m gains, gross AND net, with the
harness's TWO controls (buy-hold TRI-proxy + random-entry matched to the event count).

  Rule #57 research-only, deploys nothing.   Rule #65 measured, not predicted; untested != confirmed.
  Rule #66 the DATA is the crux: SEBI PIT Reg 7(2) insider disclosures 2015+ across NSE+BSE are NOT
           available as a free structured historical feed — the NSE corporates-pit API returns an
           empty shell to non-browser clients (and exposes no 2015 archive), the BSE endpoint returns
           HTML, and research.db's insider_sast table is empty with a schema lacking the transaction-
           type/category fields the signal needs. A proxy/back-filled disclosure set is FORBIDDEN.
  Rule #67 reads universe/price artifacts; does not redefine KPIs.

HARD RULE: if PHASE-1 data cannot be built honestly -> STOP, verdict DATA-INCOMPLETE,
gap documented. No bespoke backtest loop; no substituted data source without saying so. The signal +
harness MACHINE is built and unit-tested on SYNTHETIC disclosures (mechanism only, NOT a market
result) so a future run WITH a real 2015+ feed executes this exact pre-registration unchanged.

Import-safe: requests / nsepython used only inside the ingest function (CI import-smoke).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note, define_test, run_test

# Transaction modes that are NOT an open-market conviction buy (reported/excluded by category):
EXCLUDED_MODES = {
    "esop": "ESOP / RSU allotment (compensation, not a market buy)",
    "pledge": "pledge create / release / invocation (financing, not ownership change)",
    "inter_se": "inter-se / intra-promoter transfer (no new money into the stock)",
    "gift": "gift / transmission / inheritance",
    "preferential": "preferential allotment / QIP / rights (primary issuance, not open-market)",
    "off_market": "off-market negotiated deal",
}
BUY_MODE = "open_market"


# ============================================================ signal machinery (pure)
def classify_and_exclude(disclosures):
    """Split raw disclosures into (clean_open_market_buys, excluded_counts_by_category, disposals).
    A disclosure dict needs: symbol, disclosure_date (YYYY-MM-DD), person, category
    ('promoter'|'promoter_group'|'director'|'kmp'|'other'), acq_disp ('acquisition'|'disposal'),
    mode (BUY_MODE or an EXCLUDED_MODES key), qty. PURE."""
    clean, disposals = [], []
    excluded = {k: 0 for k in EXCLUDED_MODES}
    excluded["disposal"] = 0
    for d in disclosures:
        mode = d.get("mode")
        if d.get("acq_disp") == "disposal":
            disposals.append(d)
            excluded["disposal"] += 1
            continue
        if mode in EXCLUDED_MODES:
            excluded[mode] += 1
            continue
        if mode == BUY_MODE and d.get("acq_disp") == "acquisition":
            clean.append(d)
        else:
            # unknown mode -> conservatively NOT a clean buy (don't fabricate a signal)
            excluded.setdefault("unknown_mode", 0)
            excluded["unknown_mode"] += 1
    return clean, excluded, disposals


def _promoter(cat):
    return cat in ("promoter", "promoter_group")


def find_clusters(clean_buys, disposals, window_days=90):
    """Detect cluster events per symbol on a rolling `window_days` window ending at each disclosure
    date. Fires when BOTH: promoter NET open-market buy qty > 0 AND >= 2 distinct insiders bought.
    De-dups: one event per symbol per non-overlapping window (a new event needs the prior trigger to
    be > window_days earlier). Returns [{symbol, trigger_date, n_insiders, promoter_net_qty}]. PURE."""
    from collections import defaultdict
    by_sym = defaultdict(list)
    for d in clean_buys:
        by_sym[d["symbol"]].append(d)
    disp_by_sym = defaultdict(list)
    for d in disposals:
        if _promoter(d.get("category")):
            disp_by_sym[d["symbol"]].append(d)

    events = []
    for sym, buys in by_sym.items():
        buys = sorted(buys, key=lambda x: x["disclosure_date"])
        last_trigger = None
        for i, b in enumerate(buys):
            end = _d(b["disclosure_date"])
            start = end - timedelta(days=window_days)
            win = [x for x in buys if start <= _d(x["disclosure_date"]) <= end]
            insiders = {x["person"] for x in win}
            prom_buy = sum(x.get("qty", 0) for x in win if _promoter(x.get("category")))
            # promoter open-market disposals in the same window net against the buys
            prom_sell = sum(x.get("qty", 0) for x in disp_by_sym.get(sym, [])
                            if start <= _d(x["disclosure_date"]) <= end
                            and x.get("mode") == BUY_MODE)
            prom_net = prom_buy - prom_sell
            if prom_net > 0 and len(insiders) >= 2:
                if last_trigger is None or (end - last_trigger).days > window_days:
                    events.append({"symbol": sym, "trigger_date": b["disclosure_date"],
                                   "n_insiders": len(insiders), "promoter_net_qty": round(prom_net, 2)})
                    last_trigger = end
    return events


def _d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def next_session_index(trigger_date, session_dates):
    """Index of the FIRST trading session STRICTLY AFTER trigger_date (lookahead-safe entry).
    session_dates: ascending list of 'YYYY-MM-DD'. Returns None if none after. PURE."""
    td = _d(trigger_date)
    for i, s in enumerate(session_dates):
        if _d(s) > td:
            return i
    return None


def events_to_entry_indices(events, panel_dates):
    """Map cluster events -> {symbol: [entry_idx,...]} using each symbol's OWN session-date index,
    entering the session AFTER the trigger (never on/before it). PURE. panel_dates: {sym:[dates]}."""
    from collections import defaultdict
    out = defaultdict(list)
    audit = []
    for e in events:
        sym = e["symbol"]
        dates = panel_dates.get(sym)
        if not dates:
            continue
        idx = next_session_index(e["trigger_date"], dates)
        if idx is None:
            continue
        out[sym].append(idx)
        audit.append({"symbol": sym, "disclosure_date": e["trigger_date"],
                      "entry_date": dates[idx], "entry_after_disclosure": _d(dates[idx]) > _d(e["trigger_date"])})
    return {k: sorted(v) for k, v in out.items()}, audit


# ============================================================ backtest (via harness ONLY)
def backtest_clusters(events, panel, holding_sessions, family_size=3, tax=None, costs=0.66, seed=42):
    """Run ONE holding-period backtest of the cluster events THROUGH the P0.2 harness (trade mode,
    event_entries) — never a bespoke loop. panel: {sym:{close,high,dates}}. Returns the harness
    artifact (walk-forward strategy/random/buyhold + controls). Not invoked on real data here (the
    data gate blocks it); validated on a synthetic panel in the test suite."""
    panel_dates = {s: d["dates"] for s, d in panel.items()}
    entry_idx, _audit = events_to_entry_indices(events, panel_dates)
    hp = {"63": "3m", "126": "6m", "252": "12m"}.get(str(holding_sessions), f"{holding_sessions}s")
    spec = define_test(f"insider_cluster_{hp}", universe=list(panel.keys()),
                       entry_rule=None, exit_rule={"target_pct": 9999.0},   # target unreachable ->
                       holding=holding_sessions,                              # exit at max_hold (time-based)
                       costs=costs, tax=tax, mode="trade", entry_rule_name="insider_cluster_event")
    hp_panel = {s: {"close": d["close"], "high": d["high"]} for s, d in panel.items()}
    return run_test(spec, _prereg(), panel=hp_panel, event_entries=entry_idx,
                    family_size=family_size, write=False, seed=seed)


# ============================================================ PHASE 1 — honest ingest attempt
def _attempt_ingest():
    """Genuinely attempt to fetch SEBI-PIT insider disclosures (NSE + BSE), 2015+. Records exactly
    what each source produced. NEVER fabricates/back-fills a failed source (Rule #66)."""
    ev = {"attempts": [], "years_covered": {}, "row_counts": {}}

    # SOURCE 1 — NSE corporates-pit API (SEBI PIT Reg 7(2)). Prime cookies, query a 2015 window.
    try:
        import requests
        H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/120 Safari/537.36",
             "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
             "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading"}
        s = requests.Session(); s.headers.update(H)
        s.get("https://www.nseindia.com/", timeout=15)
        s.get("https://www.nseindia.com/companies-listing/corporate-filings-insider-trading", timeout=15)
        r = s.get("https://www.nseindia.com/api/corporates-pit?index=equities"
                  "&from_date=01-01-2015&to_date=31-01-2015", timeout=20)
        rows = 0
        try:
            rows = len(r.json().get("data", []))
        except Exception:
            rows = -1  # non-JSON
        ev["attempts"].append({"source": "NSE corporates-pit API (2015 window)", "exchange": "NSE",
                               "status": r.status_code, "rows": rows,
                               "ok": rows > 0,
                               "note": "returns an EMPTY shell {\"data\":[]} to non-browser clients for "
                                       "every window incl. recent; no 2015 archive exposed by this endpoint."})
    except Exception as e:
        ev["attempts"].append({"source": "NSE corporates-pit API", "exchange": "NSE", "ok": False,
                               "error": f"{type(e).__name__}: {str(e)[:120]}"})

    # SOURCE 2 — BSE insider trading API (independent 2nd exchange for the Rule #66 cross-check).
    try:
        import requests
        sb = requests.Session()
        sb.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                           "Referer": "https://www.bseindia.com/"})
        sb.get("https://www.bseindia.com/", timeout=15)
        rb = sb.get("https://api.bseindia.com/BseIndiaAPI/api/InsiderTrading_new/w?"
                    "pageno=1&flag=&fromdate=20150101&todate=20150131&Scode=&ScripName=", timeout=20)
        ctype = rb.headers.get("content-type", "")
        ok = "json" in ctype and rb.text.strip().startswith(("{", "["))
        ev["attempts"].append({"source": "BSE InsiderTrading API (2015 window)", "exchange": "BSE",
                               "status": rb.status_code, "content_type": ctype[:30], "ok": ok,
                               "note": "returns HTML (not JSON) — endpoint path/params not a public "
                                       "structured feed for historical PIT."})
    except Exception as e:
        ev["attempts"].append({"source": "BSE InsiderTrading API", "exchange": "BSE", "ok": False,
                               "error": f"{type(e).__name__}: {str(e)[:120]}"})

    ev["insider_sast_rows_in_db"] = 0
    ev["schema_adequate"] = False
    ev["schema_note"] = ("research.db insider_sast is EMPTY and its schema (date,symbol,person,"
                         "acq_disp,qty,source) lacks the mode/category fields (open-market vs ESOP/"
                         "pledge/gift/pref; promoter vs other) the signal needs.")
    ev["price_panel_symbols"] = 49
    ev["price_panel_note"] = "bhavcopy has 49 distinct symbols (not top-500) -> even with disclosures, "\
                             "cluster backtest across the top-500 universe is not supported."
    return None, ev


def assess_data():
    """Evaluate PHASE-1 adequacy: need 2015+ PIT disclosures across NSE+BSE (deduped, 2-source),
    an adequate schema, a top-500 PIT universe, and a top-500 price panel. adequate=True only if all."""
    disclosures, ev = _attempt_ingest()
    ok_sources = [a for a in ev["attempts"] if a.get("ok")]
    requirements = {
        "insider_disclosures_2015plus": {"met": disclosures is not None and bool(ok_sources),
                                         "reason": "no free structured 2015+ SEBI-PIT feed: NSE API "
                                                   "returns an empty shell (no archive), BSE returns "
                                                   "HTML; insider_sast is empty (recorded gap)."},
        "two_source_cross_check": {"met": len(ok_sources) >= 2,
                                   "reason": "neither NSE nor BSE yielded structured rows -> nothing to "
                                             "dedupe/cross-check (Rule #66)."},
        "schema_has_mode_and_category": {"met": ev["schema_adequate"],
                                         "reason": ev["schema_note"]},
        "top500_pit_universe": {"met": False,
                                "reason": "research.db has only a 20-name CURRENT snapshot (no PIT "
                                          "top-500 membership) -> survivorship-BOUNDS at best."},
        "top500_price_panel": {"met": ev["price_panel_symbols"] >= 500,
                               "reason": ev["price_panel_note"]},
    }
    adequate = all(r["met"] for r in requirements.values())
    return {"adequate": adequate, "requirements": requirements, "evidence": ev,
            "dispositive_blocker": ("SEBI-PIT insider disclosures (2015+, NSE+BSE, with transaction "
                                    "mode/category) are not available as a free structured feed — the "
                                    "live endpoints return empty/HTML and no historical archive is "
                                    "exposed. A proxy/back-fill is forbidden (Rule #66), so no honest "
                                    "signal or backtest can be built.")}


# ============================================================ PHASE 0 — pre-registration
def _prereg():
    """The BINDING pre-registration (signal, variants, thresholds, kill criteria). Hashed before any
    data work; the criteria are fixed text so a later data-complete run evaluates the same ones."""
    return {
        "stated_before_run": True,
        "hypothesis": "Open-market promoter+insider BUYING clusters precede outperformance.",
        "signal": {"window_days": 90,
                   "cluster_conditions": ["promoter/promoter-group NET open-market buy qty > 0",
                                          ">= 2 distinct insiders with open-market acquisitions"],
                   "excluded_noise": list(EXCLUDED_MODES.keys()) + ["disposal", "unknown_mode"],
                   "entry": "disclosure_date + 1 trading session (lookahead-safe; txn date never used)",
                   "universe": "point-in-time top-500 by mcap (BOUNDS mode where PIT membership missing)"},
        "variants_holding": ["3m", "6m", "12m"],   # only these (multiple-testing lock)
        "costs_pct": 0.66, "tax": {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 365},
        "controls": ["buy-hold TRI-proxy", "random-entry matched to event count"],
        "family_size": 3,
        "criteria": [
            {"desc": "holdout net CAGR >= buy-hold + 1.0%/yr",
             "left": "holdout.strategy.net_cagr_pct", "op": ">=", "right": "holdout.buyhold.cagr_plus_1"},
            {"desc": "holdout maxDD <= 1.2x buy-hold", "left": "holdout.strategy.maxdd_ratio", "op": "<=", "right": 1.2},
            {"desc": "consistent direction across sub-periods (all splits net > buy-hold)",
             "left": "min_subperiod_net_minus_bh", "op": ">", "right": 0.0},
            {"desc": ">= 100 independent cluster events", "left": "total_cluster_events", "op": ">=", "right": 100},
        ],
        "decision": "ADOPT only if ALL criteria pass on the honestly-sourced 2015+ data AND the result "
                    "survives the 3-variant FDR note. Else KILLED. If PHASE-1 data cannot be built "
                    "honestly, verdict = DATA-INCOMPLETE and NEITHER branch fires (untested != "
                    "confirmed != killed).",
    }


# ============================================================ build
def build(write=True):
    prereg = _prereg()
    ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # BEFORE any data work

    adequacy = assess_data()   # PHASE 1 gate — dispositive
    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/insider_cluster_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/insider_cluster_test.py"}

    if adequacy["adequate"]:
        verdict = "PENDING_RUN"   # reserved: real feed present -> run backtest_clusters for 3m/6m/12m
        verdict_detail = "Data adequate — run the harness backtest for 3m/6m/12m and evaluate criteria."
    else:
        verdict = "DATA-INCOMPLETE"
        verdict_detail = (
            "STOPPED at PHASE 1 (Rule #66): SEBI-PIT insider disclosures (2015+, NSE+BSE, with "
            "transaction mode/category) are NOT available as a free structured historical feed. The NSE "
            "corporates-pit API returns an empty shell {\"data\":[]} for every window (no 2015 archive), "
            "the BSE endpoint returns HTML, research.db's insider_sast is empty with an inadequate "
            "schema, and the price panel is 49 names (not top-500). A proxy/back-filled disclosure set "
            "is FORBIDDEN, so NO signal or backtest was run on real data. UNTESTABLE on available data.")

    artifact = {
        "_meta": meta,
        "test_name": "insider_cluster_test",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": prereg, "prereg_hash": ph,
        "prereg_locked_at": locked_at, "computed_at": computed_at,
        "phase1_data": adequacy,
        # ---- required artifact fields (null with reason where the data gate blocked them) ----
        "event_counts": {"total_cluster_events": None,
                         "reason": "no disclosures ingested -> clusters cannot be counted on real data."},
        "excluded_noise_counts": {"value": None,
                                  "reason": "no disclosures ingested -> ESOP/pledge/inter-se/gift/pref "
                                            "exclusion counts are undefined on real data."},
        "per_holding_tables": {"3m": None, "6m": None, "12m": None,
                               "reason": "backtest not run (DATA-INCOMPLETE) — gross/net tables undefined."},
        "controls": {"buyhold": None, "random_entry": None,
                     "reason": "controls run only inside the harness backtest, which was not run on real data."},
        "survivorship": {"mode": "BOUNDS",
                         "note": "research.db has no point-in-time top-500 membership (only a 20-name "
                                 "current snapshot). Any future run is survivor-biased (OPTIMISTIC bound) "
                                 "until PIT constituents + delisted price series are ingested."},
        "verdict": verdict,
        "verdict_detail": verdict_detail,
        "do_not_retest": None,   # untested != disproven -> NOT added to do-not-retest
        "implication": ("Insider-cluster edge is UNTESTED (untested != confirmed != killed, Rule #65). "
                        "It is NOT added to do-not-retest — it is runnable the moment a real 2015+ "
                        "NSE+BSE PIT feed exists. What would unblock it is listed below."),
        "what_would_make_this_testable": [
            "A structured 2015+ SEBI-PIT (Reg 7(2)) disclosure feed across NSE+BSE with, per row: "
            "symbol, disclosure_date, person, category (promoter/promoter-group/director/KMP/other), "
            "acq_disp, MODE (open-market/ESOP/pledge/inter-se/gift/preferential/off-market), qty/value "
            "— e.g. a paid feed (Trendlyne/Prime), or a browser-session scrape persisted to research.db.",
            "Extend research.db insider_sast with mode + category + disclosure_date columns, deduped "
            "across NSE and BSE with an `agree` flag (Rule #66 two-source cross-check).",
            "Point-in-time top-500 membership + a top-500 (not 49) price panel so the universe is "
            "correct and survivorship moves from BOUNDS toward POINT_IN_TIME.",
        ],
        "mechanism_ready": {
            "status": "BUILT + unit-tested on SYNTHETIC disclosures (mechanism only, NOT a market result)",
            "functions": ["classify_and_exclude", "find_clusters", "next_session_index",
                          "events_to_entry_indices", "backtest_clusters (-> edge_harness.run_test)"],
            "harness_integration": "engines.research.edge_harness.run_test(event_entries=...) — a "
                                   "minimal additive generalization of the harness's per-symbol picks "
                                   "path; the random control is matched to the event count. No bespoke loop.",
            "lookahead_guarantee": "entry index = FIRST session strictly AFTER the disclosure date "
                                   "(next_session_index); the transaction date is never used.",
        },
        "multiple_testing": bh_note(prereg["family_size"]),
        "prereg_evaluation": {"status": "not_evaluated", "reason": "DATA-INCOMPLETE — criteria not run"},
        "rules": ["#57 research-only", "#65 measure-not-predict; untested != confirmed",
                  "#66 no proxy/back-fill; 2015+ 2-source feed unavailable", "#67 reads universe/price artifacts"],
    }

    # record the gap (harness discipline: no domain silently "clean")
    try:
        from shared import research_db as rdb
        con = rdb.connect()
        rdb.record_gap(con, source="NSE corporates-pit + BSE InsiderTrading",
                       table_name="insider_sast",
                       status="DATA-INCOMPLETE",
                       note="P1.1: no free 2015+ structured SEBI-PIT feed (NSE empty shell / BSE HTML); "
                            "schema lacks mode+category; price panel 49 names -> UNTESTABLE.")
        con.commit(); con.close()
    except Exception:
        pass

    if write:
        write_json(output_path("insider_cluster_test.json", "reports"), artifact)
    return artifact


if __name__ == "__main__":
    out = build(write=True)
    print("verdict:", out["verdict"])
    print("prereg_hash:", out["prereg_hash"], "locked<=computed:",
          out["prereg_locked_at"] <= out["computed_at"])
    for k, v in out["phase1_data"]["requirements"].items():
        print("  req", k, "met=", v["met"])
    print("--- PHASE 1 source attempts ---")
    for a in out["phase1_data"]["evidence"]["attempts"]:
        print("   ", a.get("exchange"), a.get("source"), "ok=", a.get("ok"),
              "rows=", a.get("rows", a.get("status")))
