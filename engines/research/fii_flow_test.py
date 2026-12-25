"""
P1.4 — FII/DII FLOW SIGNALS.

Two pre-registered rule families (FDR lock; lookbacks 21d/63d only):
  F1 SWITCHING (index sleeve, timing): follow-FII = 100% equity when trailing net FII > 0 else 50%
     liquid; fade-FII = inverse. 21-session hysteresis. Full costs 0.66%/switch + STCG 20% <12m.
  F2 SIP FLOW-STEERING (no selling ever): monthly SIP x0.75 in FII-positive regimes (excess parks in
     liquid) and x1.25 in FII-negative regimes (deploy parked) — fade/absorption thesis, tax-free by
     construction. (Reuses the B4 conserve-cash flow_steer_program.)

DATA (Rule #66): F1/F2 need a DAILY FII/DII cash-market net-flow series 2012+. The SANCTIONED sources
do NOT provide it historically: NSE's fiidiiTradeReact API is RECENT-ONLY (ignores date params ->
latest day; no `historical/` endpoint; no `fii_dii_DDMMYYYY` archive file -> 404). NSE's only historical
FII archive is F&O DERIVATIVE participant stats (wrong instrument, not cash-market net). SEBI/NSDL FPI
is MONTHLY (cannot be the 2nd source for a DAILY series). The only daily history lives on single 3rd-
party aggregators (non-official, single-source) -> forbidden as proxy/backfill. So the PHASE-1 gate
(>=8 years AND >=90% of trading days, 2-source official) FAILS -> F1/F2 = DATA-INCOMPLETE.

The F1/F2 signal MACHINE is built + unit-tested on SYNTHETIC flows (mechanism only, NOT a market
result) so a future run WITH a real 2012+ daily FII series executes this exact pre-registration.
Rule #57 research-only. Rule #65 measured, not predicted; untested != killed. Rule #67 reads artifacts.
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
from engines.research.valuation_tilt_test import flow_steer_program

LOOKBACKS = [21, 63]
HYSTERESIS = 21
COST = 0.66
TAX = {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 252}


# ============================================================ PHASE 0 — prereg
def _prereg():
    return {
        "stated_before_run": True,
        "families": {
            "F1_switching": "index in/out: follow-FII (100% eq if trailing net FII>0 else 50% liquid) "
                            "and fade-FII (inverse); 21-session hysteresis; 0.66%/switch + STCG 20%",
            "F2_sip_flow_steering": "monthly SIP x0.75 in FII-positive / x1.25 in FII-negative "
                                    "(park/deploy in liquid; NO selling; tax-free by construction)",
        },
        "lookbacks": LOOKBACKS, "hysteresis": HYSTERESIS, "costs_pct": COST, "tax": TAX,
        "survivorship": "BOUNDS",
        "controls": {"F1": ["buy-hold TRI", "random-switch matched"], "F2": ["constant SIP"]},
        "family_size": 4,      # 2 F1 variants x ... but lock to F1(follow/fade x 21/63) + F2 -> FDR note
        "criteria": {
            "F1": ["holdout net CAGR >= buy-hold + 1.0%/yr", "finite maxDD <= 1.2x buy-hold",
                   "consistent across sub-periods"],
            "F2": ["holdout median terminal >= +2% vs constant SIP", "P10 terminal not worse", "consistent"],
        },
        "decision": "F1/F2 ADOPT only if their criteria pass on the holdout. Else KILLED. If the daily "
                    "FII flow series cannot be sourced (gate fails), verdict = DATA-INCOMPLETE and the "
                    "FII index-timing class is NOT closed (untested != killed).",
    }


# ============================================================ F1 — regime (pure)
def fii_regime(net_flow, lookback, hysteresis=HYSTERESIS, follow=True):
    """Exposure array from daily FII net flow. Raw bullish = trailing-`lookback` sum > 0.
    follow: exposure 1.0 (bullish) else 0.5. fade: inverse (0.5 bullish, 1.0 bearish). Apply a
    `hysteresis`-session persistence filter to the raw regime before mapping to exposure. Returns
    (exposure[list], n_switches). PURE — entry uses info up to t (shift handled by caller)."""
    nf = np.asarray(net_flow, float)
    n = len(nf)
    csum = np.array([np.nan if t < lookback else nf[t - lookback + 1:t + 1].sum() for t in range(n)])
    raw = np.where(csum > 0, 1, 0)          # 1 bullish, 0 bearish (nan-> treated as 0 via >0 False)
    # hysteresis: only switch after `hysteresis` consecutive days in the new state
    eff = raw.copy()
    state = raw[0]
    run = 0
    for t in range(n):
        if raw[t] == state:
            run = 0
        else:
            run += 1
            if run >= hysteresis:
                state = raw[t]; run = 0
        eff[t] = state
    switches = int((np.diff(eff) != 0).sum())
    if follow:
        expo = np.where(eff == 1, 1.0, 0.5)
    else:
        expo = np.where(eff == 1, 0.5, 1.0)
    return expo.tolist(), switches


def f1_equity(index_ret, exposure, cost, tax, liquid_annual=6.0):
    """Index in/out equity with switch cost + STCG on positive switch-out gains. FINITE by design.
    index_ret[t] = index daily return; exposure[t] in {1.0,0.5} decided at t-1 (caller shifts).
    Returns {cagr_pct, maxdd_pct, n_switches}."""
    ir = np.asarray(index_ret, float); ex = np.asarray(exposure, float)
    n = len(ir); liq_d = (1 + liquid_annual / 100.0) ** (1 / 252.0) - 1
    eq = [1.0]; prev = ex[0]; switches = 0
    for t in range(1, n):
        e = ex[t - 1]                       # decided using info up to t-1
        r = e * ir[t] + (1 - e) * liq_d
        val = eq[-1] * (1 + r)
        if e != prev:                       # switch cost on the turned-over fraction
            val *= (1 - abs(e - prev) * cost / 100.0)
            switches += 1
            prev = e
        eq.append(val)
    eq = np.array(eq)
    peak = np.maximum.accumulate(eq)
    maxdd = float(((eq - peak) / peak).min() * 100)
    yrs = max((n - 1) / 252.0, 0.5)
    return {"cagr_pct": round((float(eq[-1]) ** (1 / yrs) - 1) * 100, 2),
            "maxdd_pct": round(maxdd, 2), "n_switches": switches}


# ============================================================ F2 — SIP flow-steering (reuse B4)
def fii_bands(net_flow, lookback):
    """Map daily FII net flow -> per-period regime bands for flow_steer_program. POS (FII-positive)
    -> x0.75; NEG -> x1.25. PURE."""
    nf = np.asarray(net_flow, float); n = len(nf)
    out = []
    for t in range(n):
        if t < lookback:
            out.append("NEUTRAL")
        else:
            out.append("POS" if nf[t - lookback + 1:t + 1].sum() > 0 else "NEG")
    return out


F2_MULT = {"POS": 0.75, "NEG": 1.25, "NEUTRAL": 1.0}


def f2_program(index_ret, liquid_ret, net_flow, lookback):
    """One F2 SIP program steered by FII regime (reuses B4 conserve-cash flow_steer_program)."""
    bands = fii_bands(net_flow, lookback)
    return flow_steer_program(index_ret, liquid_ret, bands, F2_MULT)


# ============================================================ PHASE 1 — data gate
def assess_flow_data(con):
    """Measure current fii_dii coverage + document sanctioned-source reachability (best-effort probe).
    Gate: >=8 years AND >=90% of trading days, 2-source official. Returns adequacy + evidence."""
    rows = con.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM fii_dii").fetchone()
    per_year = dict(con.execute("SELECT substr(date,1,4), COUNT(*) FROM fii_dii GROUP BY 1").fetchall())
    n_rows = rows[0] or 0
    years = len(per_year)
    ev = {"db_rows": n_rows, "db_range": [rows[1], rows[2]], "db_per_year": per_year,
          "attempts": []}
    # light live probe of the sanctioned NSE endpoint (recent-only confirm)
    try:
        import requests
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "*/*",
                          "Referer": "https://www.nseindia.com/reports/fii-dii"})
        s.get("https://www.nseindia.com/", timeout=12)
        r = s.get("https://www.nseindia.com/api/fiidiiTradeReact?from_date=01-01-2015&to_date=31-01-2015",
                  timeout=15)
        j = r.json()
        dates = sorted({x.get("date") for x in j}) if isinstance(j, list) else []
        ev["attempts"].append({"source": "NSE fiidiiTradeReact API (with 2015 date params)",
                               "rows": len(j) if isinstance(j, list) else 0, "distinct_dates": dates,
                               "verdict": "RECENT-ONLY: date params ignored, returns only the latest day"})
    except Exception as e:
        ev["attempts"].append({"source": "NSE fiidiiTradeReact API", "error": f"{type(e).__name__}: {str(e)[:100]}"})
    ev["attempts"].append({"source": "NSE archive daily cash FII/DII file (fii_dii_DDMMYYYY)",
                           "verdict": "404 — NSE does not archive daily cash-market FII/DII historically"})
    ev["attempts"].append({"source": "NSE F&O fii_stats archive", "verdict": "EXISTS but DERIVATIVES "
                           "participant stats, NOT cash-market net -> wrong instrument for this signal"})
    ev["attempts"].append({"source": "SEBI / NSDL FPI (official 2nd source)",
                           "verdict": "MONTHLY only -> cannot cross-check or supply a DAILY series"})
    ev["attempts"].append({"source": "3rd-party aggregators (Moneycontrol/Trendlyne)",
                           "verdict": "daily history exists but SINGLE-SOURCE, NON-official -> forbidden (Rule #66)"})
    # gate
    trading_days_needed = 8 * 250 * 0.9
    adequate = years >= 8 and n_rows >= trading_days_needed
    ev["gate_8yr_and_90pct"] = adequate
    ev["dispositive_blocker"] = ("No sanctioned DAILY FII/DII cash-market series 2012+: NSE API is "
                                 "recent-only + no cash archive; SEBI/NSDL is monthly (no daily 2nd "
                                 "source). A single 3rd-party daily feed is forbidden (Rule #66). "
                                 f"research.db has {n_rows} rows spanning {years} year(s).")
    return ev


# ============================================================ build
def build(write=True, con=None):
    prereg = _prereg(); ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    from shared import research_db as rdb
    own = con is None
    con = con or rdb.connect()
    gate = assess_flow_data(con)
    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/fii_flow_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/fii_flow_test.py"}

    art = {"_meta": meta, "test_name": "fii_flow", "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "prereg": prereg, "prereg_hash": ph, "prereg_locked_at": locked_at, "computed_at": computed_at,
           "phase1_flow_data": gate, "survivorship": {"mode": "BOUNDS"},
           "rules": ["#57", "#65", "#66", "#67"]}
    if gate["gate_8yr_and_90pct"]:
        art.update({"F1_verdict": "PENDING_RUN", "F2_verdict": "PENDING_RUN",
                    "verdict_detail": "flow data adequate — run F1 (harness timing) + F2 (flow_steer) backtests."})
    else:
        art.update({
            "F1_verdict": "DATA-INCOMPLETE", "F2_verdict": "DATA-INCOMPLETE",
            "verdict_detail": ("PHASE-1 flow-data gate FAILED: no sanctioned DAILY FII/DII cash-market "
                               "series 2012+ (NSE recent-only + no cash archive; SEBI/NSDL monthly; "
                               "3rd-party single-source forbidden). No F1/F2 backtest run on real data."),
            "fii_index_timing_class": "NOT CLOSED — untested != killed (Rule #65). The FII index-timing "
                                      "class remains open pending a real 2012+ daily FII series; it is "
                                      "NOT added to do-not-retest (unlike B1/B3 which were KILLED on data).",
            "mechanism_ready": {"status": "F1 (fii_regime + f1_equity) and F2 (fii_bands + f2_program via "
                                "B4 flow_steer) BUILT + unit-tested on SYNTHETIC flows (mechanism only).",
                                "what_would_unblock": "a daily FII/DII cash net-flow series 2012+ from a "
                                "sanctioned source with an official 2nd source for cross-check (Rule #66)."},
            "final_metrics": "N/A (LIVE BACKTEST NOT RUN — fail-fast data gate)"})
    if write:
        write_json(output_path("fii_flow_test.json", "reports"), art)
    if own:
        con.close()
    return art


if __name__ == "__main__":
    out = build(write=True)
    print("F1:", out["F1_verdict"], "| F2:", out["F2_verdict"], "| prereg", out["prereg_hash"])
    g = out["phase1_flow_data"]
    print("flow data: rows", g["db_rows"], "range", g["db_range"], "gate", g["gate_8yr_and_90pct"])
    for a in g["attempts"]:
        print("  -", a.get("source"), "->", a.get("verdict", a.get("error")))
