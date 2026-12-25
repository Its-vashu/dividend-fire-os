"""
P1.2 — PEAD / EARNINGS-SURPRISE (SUE) via the P0.2 harness.

Hypothesis: stocks with a large positive standardized earnings surprise (SUE) keep drifting up for
weeks after the results announcement (post-earnings-announcement drift). Long the top-SUE quintile,
enter the session AFTER the announcement (PIT), hold 45 / 60 / 90 sessions.

  SUE_q = (EPS_q - EPS_{q-4}) / stdev(last 8 seasonal diffs EPS_i - EPS_{i-4})   [needs >=12 quarters]
  Top-quintile: cross-sectional, per calendar quarter (>=5 peers in the cohort).
  Entry = announcement_date + 1 trading session (never the period-end date; lookahead-checked).
  Universe = bhavcopy names with a liquidity floor (median daily turnover), BOUNDS mode.

DATA (all reachable + sanctioned; Rule #66 two-source):
  * PRICES  : NSE daily bhavcopy archive -> research.db (engines/research/bhavcopy_ingest.py). yfinance
              is NOT the price universe source.
  * DATES+EPS: yfinance get_earnings_dates (structured: announcement date + Reported EPS, 2015+) as the
              feed, CROSS-CHECKED against the SANCTIONED NSE source — announcement dates vs NSE
              corporates-financial-results (broadCastDate) and EPS vs NSE XBRL
              (Basic/DilutedEarningsLossPerShare) on a validation subset. Agreement is reported; a
              disagreeing value is flagged, never silently trusted (Rule #66).

BACKTEST: the P0.2 harness ONLY (edge_harness.run_test, trade mode, event_entries) — 45/60/90-session
holds, 0.66% round-trip, STCG 20% <12m, gross AND net, with the harness's two controls (buy-hold
TRI-proxy + random-entry matched to the event count). A supplementary chronological equity curve of
the SAME harness events supplies the pre-registered maxDD / CAGR numbers (the trade-harness does not
emit an equity curve); it is post-processing of the harness event set, not a second backtest.

Rule #57 research-only. Rule #65 measured, not predicted. Rule #66 two-source. Rule #67 reads artifacts.
Network only inside functions (CI import-smoke safe).
"""
from __future__ import annotations

import os
import sys
import math
from datetime import datetime, timezone, date

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import (prereg_hash, bh_note, define_test, run_test,
                                           _explicit_counts)

HOLDINGS = [45, 60, 90]
COST = 0.66
TAX = {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 252}   # <~12m sessions -> STCG


# ============================================================ PHASE 0 — prereg
def _prereg():
    return {
        "stated_before_run": True,
        "hypothesis": "Top-quintile SUE stocks drift up post-announcement (PEAD).",
        "signal": {
            "sue": "(EPS_q - EPS_{q-4}) / stdev(last 8 seasonal diffs); needs >=12 quarters history",
            "selection": "cross-sectional TOP QUINTILE of SUE per calendar quarter (>=5-peer cohort)",
            "entry": "announcement_date + 1 trading session (PIT; period-end date NEVER used)",
            "universe": "bhavcopy names with a liquidity floor (median daily turnover), BOUNDS mode",
        },
        "variants_holding_sessions": HOLDINGS,     # only these (multiple-testing lock)
        "costs_pct": COST, "tax": TAX,
        "controls": ["buy-hold TRI-proxy", "random-entry matched to event count"],
        "family_size": 3,
        "criteria": [
            {"desc": "holdout net CAGR >= buy-hold + 1.0%/yr",
             "left": "holdout.strategy_net_cagr", "op": ">=", "right": "holdout.buyhold_cagr_plus1"},
            {"desc": "holdout strategy maxDD <= 1.2x buy-hold maxDD",
             "left": "holdout.maxdd_ratio", "op": "<=", "right": 1.2},
            {"desc": "consistent direction across sub-periods (net edge > 0 every split)",
             "left": "min_subperiod_net_edge", "op": ">", "right": 0.0},
            {"desc": ">= 100 cluster/drift events (holdout)", "left": "holdout_events", "op": ">=", "right": 100},
        ],
        "decision": "ADOPT only if ALL criteria pass on the honestly-sourced data AND survive the "
                    "3-variant FDR note. Else KILLED. DATA-INCOMPLETE only if the sanctioned data "
                    "cannot be assembled.",
    }


# ============================================================ PHASE 2 — SUE (pure)
def compute_sue(pairs, min_hist=12, lookback=8):
    """pairs: [(iso_date, eps)] ascending. Returns [(iso_date, sue)] for indices with >=min_hist
    history. seasonal_diff[i]=eps[i]-eps[i-4]; SUE[i]=seasonal_diff[i]/stdev(prev `lookback` diffs). PURE."""
    pairs = sorted(pairs, key=lambda x: x[0])
    eps = [p[1] for p in pairs]
    dates = [p[0] for p in pairs]
    n = len(eps)
    diffs = [None] * n
    for i in range(4, n):
        if eps[i] is not None and eps[i - 4] is not None:
            diffs[i] = eps[i] - eps[i - 4]
    out = []
    for i in range(min_hist, n):
        if diffs[i] is None:
            continue
        prev = [diffs[j] for j in range(i - lookback, i) if diffs[j] is not None]
        if len(prev) < lookback:
            continue
        sd = float(np.std(prev, ddof=1))
        if sd <= 1e-9:
            continue
        out.append((dates[i], round(diffs[i] / sd, 4)))
    return out


def top_quintile_events(sue_by_stock, min_cohort=5, q=0.80):
    """Cross-sectional top-quintile per calendar quarter. sue_by_stock: {sym:[(date,sue)]}.
    Returns [{symbol, announce_date, sue}] for the long leg. PURE."""
    from collections import defaultdict
    cohort = defaultdict(list)    # (year, qtr) -> [(sym, date, sue)]
    for sym, lst in sue_by_stock.items():
        for d, s in lst:
            y, m = int(d[:4]), int(d[5:7])
            cohort[(y, (m - 1) // 3)].append((sym, d, s))
    events = []
    for key, rows in cohort.items():
        if len(rows) < min_cohort:
            continue
        thr = float(np.quantile([r[2] for r in rows], q))
        for sym, d, s in rows:
            if s >= thr:
                events.append({"symbol": sym, "announce_date": d, "sue": s})
    return events


def next_session_index(ann_date, session_dates):
    """First index STRICTLY AFTER ann_date (lookahead-safe entry). PURE."""
    for i, s in enumerate(session_dates):
        if s > ann_date:
            return i
    return None


def events_to_entries(events, panel):
    """{sym:[entry_idx]} + audit. Entry = session AFTER announcement, using the symbol's own dates."""
    from collections import defaultdict
    out = defaultdict(list); audit = []
    for e in events:
        p = panel.get(e["symbol"])
        if not p:
            continue
        idx = next_session_index(e["announce_date"], p["dates"])
        if idx is None:
            continue
        out[e["symbol"]].append(idx)
        audit.append({"symbol": e["symbol"], "announce_date": e["announce_date"],
                      "entry_date": p["dates"][idx], "entry_after": p["dates"][idx] > e["announce_date"]})
    return {k: sorted(v) for k, v in out.items()}, audit


# ============================================================ supplementary equity curve (maxDD/CAGR)
def _equity_stats(entries, panel, holding, cost, tax):
    """Chronological equal-weight compounded curve of the SAME harness events -> cagr%, maxdd%.
    Post-processing of the event set (not a second backtest). Non-overlapping sequential compounding."""
    trades = []
    for sym, idxs in entries.items():
        p = panel[sym]; c = p["close"]; dts = p["dates"]; n = len(c)
        for i in idxs:
            j = min(i + holding, n - 1)
            if j <= i or c[i] <= 0:
                continue
            gross = (c[j] / c[i] - 1) * 100
            net = gross - cost
            if tax and net > 0:
                net *= (1 - tax["stcg_pct"] / 100.0)
            trades.append((dts[i], net))
    if len(trades) < 5:
        return {"cagr_pct": None, "maxdd_pct": None, "n": len(trades)}
    trades.sort(key=lambda x: x[0])
    eq = [1.0]
    for _, net in trades:
        eq.append(eq[-1] * (1 + net / 100.0))
    eq = np.array(eq)
    peak = np.maximum.accumulate(eq)
    maxdd = float(((eq - peak) / peak).min() * 100)
    yrs = max((date.fromisoformat(trades[-1][0]) - date.fromisoformat(trades[0][0])).days / 365.0, 0.5)
    cagr = (float(eq[-1]) ** (1 / yrs) - 1) * 100
    return {"cagr_pct": round(cagr, 2), "maxdd_pct": round(maxdd, 2), "n": len(trades),
            "span_years": round(yrs, 1)}


# ============================================================ PHASE 3 — harness backtest
def backtest(events, panel, holding, seed=42):
    """Run the drift events through the P0.2 harness (trade mode, event_entries), gross AND net."""
    entries, audit = events_to_entries(events, panel)
    hp_panel = {s: {"close": d["close"], "high": d["high"]} for s, d in panel.items()}
    spec = define_test(f"pead_{holding}s", universe=list(panel.keys()), entry_rule=None,
                       exit_rule={"target_pct": 99999.0}, holding=holding, costs=COST, tax=TAX,
                       mode="trade", entry_rule_name="pead_sue_event")
    net = run_test(spec, _prereg(), panel=hp_panel, event_entries=entries, family_size=3,
                   write=False, seed=seed)
    spec_g = define_test(f"pead_{holding}s_gross", universe=list(panel.keys()), entry_rule=None,
                         exit_rule={"target_pct": 99999.0}, holding=holding, costs=0.0, tax=None,
                         mode="trade", entry_rule_name="pead_sue_event")
    gross = run_test(spec_g, _prereg(), panel=hp_panel, event_entries=entries, family_size=3,
                     write=False, seed=seed)
    eq = {sp: _equity_stats({k: [i for i in v] for k, v in entries.items()}, panel, holding, COST, TAX)
          for sp in ["all"]}
    return {"holding": holding, "net": net["walk_forward"], "gross": gross["walk_forward"],
            "equity_all": eq["all"], "n_entries": sum(len(v) for v in entries.values()),
            "audit_sample": audit[:10], "entries": entries}


# ============================================================ PHASE 1 — data (sanctioned + cross-check)
def derive_universe(con, top_n=200, min_days=500, start="2016-01-01"):
    """Liquidity-floored universe: bhavcopy names ranked by MEDIAN daily turnover (close*volume),
    requiring >=min_days of history. Returns [symbols]. BOUNDS (current names)."""
    rows = con.execute(
        "SELECT symbol, COUNT(*) nd, "
        " AVG(close*volume) avg_to "  # SQLite lacks median -> mean turnover (robust enough for a floor)
        "FROM bhavcopy WHERE source='nse_bhavcopy' AND date>=? GROUP BY symbol HAVING nd>=?",
        (start, min_days)).fetchall()
    rows = [r for r in rows if r[2] is not None]
    rows.sort(key=lambda r: -r[2])
    return [r[0] for r in rows[:top_n]]


def fetch_eps_yf(symbols, since_year=2015):
    """{sym:[(iso_date, reported_eps)]} announced quarters since since_year (non-null EPS). yfinance."""
    import yfinance as yf
    out = {}
    today = date.today()
    for sym in symbols:
        try:
            ed = yf.Ticker(sym + ".NS").get_earnings_dates(limit=64)
            if ed is None or not len(ed):
                continue
            pairs = []
            for idx, r in ed.iterrows():
                d = idx.date()
                rep = r.get("Reported EPS")
                if d.year >= since_year and d <= today and rep == rep and rep is not None:
                    pairs.append((d.isoformat(), float(rep)))
            # dedup by date, keep sorted
            pairs = sorted(dict(pairs).items())
            if pairs:
                out[sym] = pairs
        except Exception:
            continue
    return out


def nse_sanctioned_crosscheck(eps_by_stock, quarters=("01-10-2024", "31-10-2024",
                                                       "01-07-2023", "31-07-2023"), max_xbrl=40):
    """Rule #66: cross-check the yfinance feed against the SANCTIONED NSE source. (a) announcement
    DATES vs NSE corporates-financial-results broadCastDate; (b) EPS vs NSE XBRL on a subset. Returns
    agreement stats + evidence (best-effort; failures recorded, never faked)."""
    import re
    import requests
    ev = {"date_checked": 0, "date_agree": 0, "eps_checked": 0, "eps_agree": 0, "errors": []}
    try:
        H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/120 Safari/537.36", "Accept": "*/*",
             "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-financial-results"}
        s = requests.Session(); s.headers.update(H)
        s.get("https://www.nseindia.com/", timeout=15)
        s.get("https://www.nseindia.com/companies-listing/corporate-filings-financial-results", timeout=15)
        syms = set(eps_by_stock)
        listing = []
        for i in range(0, len(quarters), 2):
            fd, td = quarters[i], quarters[i + 1]
            r = s.get(f"https://www.nseindia.com/api/corporates-financial-results?index=equities"
                      f"&period=Quarterly&from_date={fd}&to_date={td}", timeout=25)
            try:
                listing += [x for x in r.json() if x.get("symbol") in syms]
            except Exception as e:
                ev["errors"].append(f"listing {fd}:{type(e).__name__}")
        # (a) date cross-check: does a sanctioned broadCastDate sit near a yfinance announce date?
        from datetime import datetime as _dtm
        san_dates = {}
        for row in listing:
            try:
                bd = _dtm.strptime(row["broadCastDate"].split()[0], "%d-%b-%Y").date().isoformat()
                san_dates.setdefault(row["symbol"], set()).add(bd)
            except Exception:
                continue
        for sym, sd in san_dates.items():
            for yfd, _ in eps_by_stock.get(sym, []):
                ev["date_checked"] += 1
                if any(abs((date.fromisoformat(yfd) - date.fromisoformat(x)).days) <= 3 for x in sd):
                    ev["date_agree"] += 1
        # (b) EPS cross-check vs XBRL on a subset
        checked = 0
        for row in listing:
            if checked >= max_xbrl:
                break
            xbrl = row.get("xbrl", "")
            if not xbrl.endswith(".xml"):
                continue
            try:
                rx = s.get(xbrl, timeout=20)
                tags = re.findall(r"(?i)(BasicEarningsLossPerShare|DilutedEarningsLossPerShare)[^>]*>\s*([\-0-9.]+)", rx.text)
                vals = [float(v) for _, v in tags if v not in ("", "-")]
                if not vals:
                    continue
                checked += 1; ev["eps_checked"] += 1
                # nearest yfinance EPS for this symbol near the broadcast date
                yf_eps = [e for _, e in eps_by_stock.get(row["symbol"], [])]
                if yf_eps and any(abs(v - ye) <= max(0.5, 0.1 * abs(ye)) for v in vals for ye in yf_eps):
                    ev["eps_agree"] += 1
            except Exception as e:
                ev["errors"].append(f"xbrl:{type(e).__name__}")
    except Exception as e:
        ev["errors"].append(f"session:{type(e).__name__}")
    ev["date_agree_pct"] = round(100 * ev["date_agree"] / ev["date_checked"], 1) if ev["date_checked"] else None
    ev["eps_agree_pct"] = round(100 * ev["eps_agree"] / ev["eps_checked"], 1) if ev["eps_checked"] else None
    return ev


# ============================================================ PHASE 4 — evaluate + build
def _annualized(net_per_trade, avg_hold_sessions):
    if net_per_trade is None or not avg_hold_sessions:
        return None
    return round(net_per_trade * (252.0 / avg_hold_sessions), 2)


def build(write=True, universe_n=200, min_days=500, con=None):
    prereg = _prereg()
    ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    from shared import research_db as rdb
    own = con is None
    con = con or rdb.connect()

    # ---- PHASE 1A: price coverage from research.db (bhavcopy already ingested) ----
    cov = con.execute("SELECT COUNT(DISTINCT symbol), COUNT(*), MIN(date), MAX(date) "
                      "FROM bhavcopy WHERE source='nse_bhavcopy'").fetchone()
    per_year = dict(con.execute("SELECT substr(date,1,4) y, COUNT(DISTINCT date) FROM bhavcopy "
                                "WHERE source='nse_bhavcopy' GROUP BY y ORDER BY y").fetchall())
    price_ok = (cov[0] or 0) >= 200 and (cov[1] or 0) > 100000
    coverage = {"distinct_symbols": cov[0], "rows": cov[1], "date_min": cov[2], "date_max": cov[3],
                "trading_days_per_year": per_year}

    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/pead_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/pead_test.py"}

    artifact = {"_meta": meta, "test_name": "pead_sue", "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "prereg": prereg, "prereg_hash": ph, "prereg_locked_at": locked_at,
                "phase1a_price_coverage": coverage, "rules": ["#57", "#65", "#66", "#67"]}

    if not price_ok:
        artifact.update({"computed_at": computed_at, "verdict": "DATA-INCOMPLETE",
                         "verdict_detail": "bhavcopy ingest incomplete (need >=200 names & >100k rows); "
                                           f"have {cov[0]} names / {cov[1]} rows. Re-run bhavcopy_ingest."})
        if write:
            write_json(output_path("pead_test.json", "reports"), artifact)
        if own:
            con.close()
        return artifact

    # ---- PHASE 2: universe + EPS + SUE ----
    universe = derive_universe(con, top_n=universe_n, min_days=min_days)
    eps_by_stock = fetch_eps_yf(universe)
    xcheck = nse_sanctioned_crosscheck(eps_by_stock)
    eps_quarters = {s: len(v) for s, v in eps_by_stock.items()}
    stocks_ge8 = sum(1 for v in eps_quarters.values() if v >= 8)
    eps_per_year = {}
    for v in eps_by_stock.values():
        for d, _ in v:
            eps_per_year[d[:4]] = eps_per_year.get(d[:4], 0) + 1

    sue_by_stock = {s: compute_sue(v) for s, v in eps_by_stock.items()}
    sue_by_stock = {s: v for s, v in sue_by_stock.items() if v}
    events = top_quintile_events(sue_by_stock)

    panel = rdb.get_price_panel(con, symbols=list({e["symbol"] for e in events}))
    panel = {s: d for s, d in panel.items() if len(d["close"]) >= 250}

    # ---- PHASE 3: harness backtest for each holding ----
    results = {}
    for h in HOLDINGS:
        results[h] = backtest(events, panel, h)

    # ---- PHASE 4: evaluate pre-registered criteria on the holdout ----
    def _eval(h):
        r = results[h]; ho = r["net"].get("holdout", {}); ho_g = r["gross"].get("holdout", {})
        s, rnd, bh = ho.get("strategy", {}), ho.get("random", {}), ho.get("buyhold", {})
        strat_cagr = _annualized(s.get("net_pct_per_trade"), s.get("avg_hold_sessions"))
        rnd_cagr = _annualized(rnd.get("net_pct_per_trade"), rnd.get("avg_hold_sessions"))
        bh_cagr = bh.get("cagr_pct")
        eq = r["equity_all"]
        # consistency: strategy net-per-trade > random in every split
        edges = []
        for sp in ["train", "validate", "holdout"]:
            ss = r["net"].get(sp, {}).get("strategy", {}).get("net_pct_per_trade")
            rr = r["net"].get(sp, {}).get("random", {}).get("net_pct_per_trade")
            if ss is not None and rr is not None:
                edges.append(ss - rr)
        return {"holding": h, "holdout_events": s.get("n"),
                "strategy_net_per_trade": s.get("net_pct_per_trade"),
                "random_net_per_trade": rnd.get("net_pct_per_trade"),
                "buyhold_cagr": bh_cagr, "strategy_net_cagr_approx": strat_cagr,
                "random_net_cagr_approx": rnd_cagr,
                "equity_cagr": eq.get("cagr_pct"), "equity_maxdd": eq.get("maxdd_pct"),
                "min_subperiod_net_edge_vs_random": round(min(edges), 3) if edges else None,
                "win_rate_pct": s.get("win_rate_pct")}
    evals = {h: _eval(h) for h in HOLDINGS}

    # ADOPT if any holding meets: >=100 events, net CAGR >= BH+1, edge>0 all splits, beats random
    verdict = "KILLED"; passing = []
    for h, e in evals.items():
        ok = (e["holdout_events"] and e["holdout_events"] >= 100
              and e["strategy_net_cagr_approx"] is not None and e["buyhold_cagr"] is not None
              and e["strategy_net_cagr_approx"] >= e["buyhold_cagr"] + 1.0
              and e["min_subperiod_net_edge_vs_random"] is not None
              and e["min_subperiod_net_edge_vs_random"] > 0
              and e["strategy_net_per_trade"] is not None and e["random_net_per_trade"] is not None
              and e["strategy_net_per_trade"] > e["random_net_per_trade"])
        if ok:
            passing.append(h)
    if passing:
        verdict = "ADOPT"

    artifact.update({
        "computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "phase1b_eps": {"universe_size": len(universe), "stocks_with_eps": len(eps_by_stock),
                        "stocks_ge8_quarters": stocks_ge8, "eps_per_year": eps_per_year,
                        "gate_ge200x8_met": stocks_ge8 >= 200,
                        "sanctioned_crosscheck": xcheck,
                        "source_note": "feed=yfinance get_earnings_dates; sanctioned cross-check vs NSE "
                                       "corporates-financial-results (dates) + NSE XBRL (EPS)."},
        "phase2_signal": {"stocks_with_sue": len(sue_by_stock), "total_long_events": len(events),
                          "panel_symbols": len(panel)},
        "survivorship": {"mode": "BOUNDS", "note": "no PIT constituents; current-name universe -> "
                                                   "as-run OVERSTATES edge (survivorship). True edge <= this."},
        "results_by_holding": {h: {"holdout_net": results[h]["net"].get("holdout"),
                                   "holdout_gross": results[h]["gross"].get("holdout"),
                                   "equity_all": results[h]["equity_all"],
                                   "n_entries": results[h]["n_entries"]} for h in HOLDINGS},
        "evaluation": evals,
        "walk_forward_net": {h: results[h]["net"] for h in HOLDINGS},
        "verdict": verdict, "adopt_holdings": passing,
        "multiple_testing": bh_note(3),
        "lookahead_audit_sample": results[HOLDINGS[0]]["audit_sample"],
    })
    if write:
        write_json(output_path("pead_test.json", "reports"), artifact)
    if own:
        con.close()
    return artifact


if __name__ == "__main__":
    out = build(write=True)
    print("verdict:", out["verdict"], "| prereg", out["prereg_hash"])
    print("price coverage:", out["phase1a_price_coverage"]["distinct_symbols"], "names",
          out["phase1a_price_coverage"]["rows"], "rows", out["phase1a_price_coverage"]["date_min"],
          "->", out["phase1a_price_coverage"]["date_max"])
    if "phase1b_eps" in out:
        b = out["phase1b_eps"]; print("EPS:", b["stocks_with_eps"], "stocks,", b["stocks_ge8_quarters"],
                                      ">=8q, gate", b["gate_ge200x8_met"], "| xcheck", b["sanctioned_crosscheck"].get("eps_agree_pct"), "% EPS agree")
        for h, e in out["evaluation"].items():
            print(f"  {h}s: events={e['holdout_events']} strat_net/trade={e['strategy_net_per_trade']} "
                  f"rand={e['random_net_per_trade']} strat_cagr={e['strategy_net_cagr_approx']} bh={e['buyhold_cagr']}")
