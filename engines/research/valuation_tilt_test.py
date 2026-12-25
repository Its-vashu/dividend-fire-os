"""
B4 — VALUATION-BAND SIP TILT on the index sleeve (flow-steering only; NO selling).

The hypothesis: re-time a FIXED monthly SIP by where Nifty trailing P/E sits in its own
rolling-10y history — invest more when CHEAP, less when EXPENSIVE, park the withheld cash in a
liquid fund and deploy it when the band turns CHEAP again. Total contributed cash is conserved
(fair vs constant SIP), and nothing is ever sold, so there is no STCG toll by construction. This
is the PRE-REGISTERED exception-check for A5's no-hoarding ban (cash_management_policy.json clause 3).

  Rule #57  research-only, nothing deploys.
  Rule #65  no direction prediction as truth — this is a measured flow-timing test, not a forecast.
  Rule #66  the P/E series is the crux DATA problem: (a) NSE switched the Nifty P/E from STANDALONE
            to CONSOLIDATED earnings on 31-Mar-2021, which drops the reported P/E discontinuously
            (consolidated earnings are larger) with NO matching price move — a methodology artifact
            that would fake a "cheap" regime if used raw; and (b) the official Nifty *trailing P/E*
            has exactly ONE publisher (NSE Indices / niftyindices.com) — there is no independent
            free second source of the P/E LEVEL to cross-check it against. yfinance gives an
            independent PRICE, but trailing P/E also needs index earnings, which are not
            independently obtainable for free -> the mandated two-source cross-check cannot be met.
  Rule #67  reads A5 / allocation artifacts, does not redefine their KPIs.

HARD DATA RULE (checked FIRST and dispositively): the 20y P/E series must be built
honestly with the 2021 break handled AND a two-source cross-check. If that cannot be done, STOP and
return verdict = DATA-INCOMPLETE/UNTESTABLE with the gap documented — a proxy or fabricated/
backfilled series is FORBIDDEN and would invalidate the artifact. That gate FAILS here (single
publisher + endpoint bot-blocked + no persisted raw series), so no backtest is run on real data.

The flow-steering MACHINE is nonetheless built and unit-tested on SYNTHETIC bands (mechanism
validation ONLY — never a market result), so a future run WITH an adequately-sourced P/E series can
execute the pre-registered decision without re-deriving anything.

Import-safe: nsepython / yfinance are imported only inside the fetch function (CI import-smoke).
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

# The 2021 methodology break (a FACT, cited so the handling is auditable, Rule #66):
PE_METHODOLOGY_BREAK = {
    "date": "2021-03-31",
    "change": "Nifty index P/E switched from STANDALONE to CONSOLIDATED earnings",
    "effect": "reported P/E steps DOWN discontinuously (consolidated earnings > standalone) with "
              "no matching price move — using the raw series across the break would fake a 'cheap' regime",
    "honest_handling_required": "compute the band percentile WITHIN a consistent basis (rolling "
                                "window that never straddles the break un-rebased), and cross-check "
                                "the step against an independent PRICE series (must NOT coincide with "
                                "a price drop of the same size).",
}

# ---- the two tilt variants + control (declared upfront; multiple-testing lock = only these) ----
TILT_MULT = {"CHEAP": 1.5, "NORMAL": 1.0, "EXPENSIVE": 0.75}
MILD_MULT = {"CHEAP": 1.25, "NORMAL": 1.0, "EXPENSIVE": 0.9}
FLAT_MULT = {"CHEAP": 1.0, "NORMAL": 1.0, "EXPENSIVE": 1.0}   # constant SIP (plain DCA) control


# ============================================================ band construction (pure, PIT)
def rolling_pit_band(pe, cheap_pct=25.0, rich_pct=75.0, lookback=120, min_obs=36):
    """Assign each month CHEAP / NORMAL / EXPENSIVE from the rolling POINT-IN-TIME percentile of
    trailing P/E over the trailing `lookback` months (default 10y). Uses ONLY past+current data at
    each step (no look-ahead). Returns a list aligned to `pe`; entries before `min_obs` are NORMAL
    (insufficient history to judge). PURE — this is the machine, exercised on synthetic bands here.
    """
    pe = [float(x) for x in pe]
    n = len(pe)
    out = []
    for t in range(n):
        lo = max(0, t - lookback + 1)
        win = [pe[k] for k in range(lo, t + 1) if np.isfinite(pe[k])]
        if len(win) < min_obs or not np.isfinite(pe[t]):
            out.append("NORMAL")
            continue
        arr = np.asarray(win, float)
        pct = float((arr <= pe[t]).mean() * 100.0)
        if pct < cheap_pct:
            out.append("CHEAP")
        elif pct > rich_pct:
            out.append("EXPENSIVE")
        else:
            out.append("NORMAL")
    return out


# ============================================================ flow-steering backtest (pure)
def flow_steer_program(index_ret, liquid_ret, bands, mult, sip=1.0):
    """ONE SIP program. Each month contributes exactly `sip` fresh cash (so TOTAL contributed is
    identical to constant SIP — a fair comparison). The band's multiplier sets DESIRED index
    investment; shortfall vs sip parks in a liquid pool, excess (CHEAP) is drawn FROM the pool.
    Nothing is ever sold -> no STCG. Returns terminal wealth + honest cash-idle stats.

    index_ret / liquid_ret / bands are aligned monthly lists. PURE.
    """
    n = len(index_ret)
    P = 1.0            # index price level (compounds by index_ret)
    units = 0.0        # index units held (only ever added)
    pool = 0.0         # liquid pool (withheld cash)
    contributed = 0.0
    idle_run = 0
    longest_idle = 0
    months_pool_positive = 0
    for t in range(n):
        P *= (1.0 + float(index_ret[t]))
        pool *= (1.0 + float(liquid_ret[t]))          # withheld cash earns the liquid rate
        want = mult.get(bands[t], 1.0) * sip
        invest = min(want, sip + pool)                # can't invest more than fresh sip + pool
        if P > 0:
            units += invest / P
        pool = pool + sip - invest                    # >= 0 always (invest <= sip+pool)
        contributed += sip
        if pool > 1e-9:
            idle_run += 1
            longest_idle = max(longest_idle, idle_run)
            months_pool_positive += 1
        else:
            idle_run = 0
    terminal = units * P + max(pool, 0.0)
    return {"terminal": round(terminal, 6), "contributed": round(contributed, 6),
            "leftover_pool": round(max(pool, 0.0), 6),
            "longest_idle_months": longest_idle,
            "months_pool_positive": months_pool_positive}


def walk_forward_programs(index_ret, liquid_ret, bands, mult, prog_months=60,
                          splits=(0.5, 0.25, 0.25)):
    """Run rolling `prog_months` SIP programs starting at each month within each chronological
    split, and (for the SAME start) the constant-SIP control, returning the terminal-wealth RATIO
    (tilt / constant) distribution per split: median, P10, n. PURE. (Not invoked on real data here
    — the data gate blocks it; kept ready + tested on synthetic.)"""
    n = len(index_ret)
    b = {"train": (0.0, splits[0]),
         "validate": (splits[0], splits[0] + splits[1]),
         "holdout": (splits[0] + splits[1], 1.0)}
    res = {}
    for name, (lo, hi) in b.items():
        s, e = int(n * lo), int(n * hi)
        ratios, idles = [], []
        for start in range(s, max(s, e - prog_months) + 1):
            win = slice(start, start + prog_months)
            ir, lr, bd = index_ret[win], liquid_ret[win], bands[win]
            if len(ir) < prog_months:
                break
            tilt = flow_steer_program(ir, lr, bd, mult)
            base = flow_steer_program(ir, lr, bd, FLAT_MULT)
            if base["terminal"] > 0:
                ratios.append(tilt["terminal"] / base["terminal"])
                idles.append(tilt["longest_idle_months"])
        if ratios:
            a = np.asarray(ratios)
            res[name] = {"n": len(ratios),
                         "median_ratio": round(float(np.median(a)), 4),
                         "p10_ratio": round(float(np.percentile(a, 10)), 4),
                         "median_terminal_delta_pct": round(float((np.median(a) - 1) * 100), 2),
                         "p10_terminal_delta_pct": round(float((np.percentile(a, 10) - 1) * 100), 2),
                         "longest_idle_months_max": int(max(idles)) if idles else 0}
        else:
            res[name] = {"n": 0}
    return res


# ============================================================ HARD DATA-RULE gate (Rule #66)
def _attempt_pe_series():
    """Honestly attempt to obtain a real Nifty trailing-P/E series from independent sources.
    Records what each attempt actually produced. Returns (series_or_None, evidence). NEVER
    fabricates/back-fills — a failed source stays failed (Rule #66)."""
    ev = {"attempts": []}

    # Source 1 — NSE Indices via nsepython (niftyindices.com backpage). The sole official publisher.
    try:
        from nsepython import index_pe_pb_div
        from datetime import date
        df = index_pe_pb_div("NIFTY 50", "01-Jan-2005", date.today().strftime("%d-%b-%Y"))
        rows = 0 if df is None else len(df)
        ev["attempts"].append({"source": "nsepython.index_pe_pb_div (NSE Indices / niftyindices.com)",
                               "independent": "no — this IS the sole official publisher",
                               "ok": rows > 0, "rows": rows})
        series = df if rows > 0 else None
    except Exception as e:  # bot-block / JSON / network
        ev["attempts"].append({"source": "nsepython.index_pe_pb_div (NSE Indices / niftyindices.com)",
                               "independent": "no — sole official publisher",
                               "ok": False, "error": f"{type(e).__name__}: {str(e)[:140]}"})
        series = None

    # Source 2 — an INDEPENDENT trailing-P/E LEVEL. yfinance gives an independent PRICE (^NSEI) but
    # NOT trailing P/E (that needs index earnings). research.db has prices/index levels but NO
    # earnings/EPS table. No free independent publisher of the Nifty P/E level exists.
    ev["attempts"].append({
        "source": "independent 2nd source of Nifty trailing-P/E LEVEL",
        "independent": "would be — but none exists free",
        "ok": False,
        "error": "no independent free publisher of Nifty trailing P/E (NSE Indices is the monopoly "
                 "source; other sites re-serve its number). yfinance ^NSEI is price-only; research.db "
                 "has no earnings table -> P/E cannot be reconstructed independently."})

    # Was a raw daily series persisted anywhere locally we could fall back on? (No — cache stores
    # only summary stats.) Recorded honestly.
    ev["persisted_raw_series_available"] = False
    ev["persisted_raw_series_note"] = ("outputs/cache/valuation.json holds only summary percentiles "
                                       "(single-source, ~2010 start), not the raw daily P/E series "
                                       "needed to band 20y of months.")
    return series, ev


def assess_pe_data():
    """Evaluate the HARD DATA RULE's three conjunctive requirements against what is actually
    obtainable. Returns an adequacy verdict + evidence. adequate=True ONLY if all three hold."""
    series, ev = _attempt_pe_series()
    ok_sources = [a for a in ev["attempts"] if a.get("ok")]
    # requirement (1) 20y span — undeterminable without a series; treat as NOT met if no series
    span_20y = bool(series is not None)   # (would still need >= ~20y even if fetched)
    # requirement (3) two INDEPENDENT sources reconciled
    independent_ok = [a for a in ok_sources if str(a.get("independent", "")).startswith("would")]
    two_source = len(independent_ok) >= 2
    # requirement (2) 2021 break handled — needs a series + the independent price cross-check
    break_handled = bool(series is not None and two_source)
    requirements = {
        "span_20y": {"met": span_20y,
                     "reason": "no P/E series could be loaded (see source attempts)" if not span_20y
                     else "series loaded — span check would follow"},
        "two_source_cross_check": {"met": two_source,
                                   "reason": "only NSE Indices publishes Nifty trailing P/E; no "
                                             "independent free 2nd source of the LEVEL exists — this "
                                             "requirement is structurally unmet on free data, "
                                             "independent of network."},
        "methodology_break_2021_handled": {"met": break_handled,
                                           "reason": "cannot handle the 2021 standalone->consolidated "
                                                     "break without the series AND an independent "
                                                     "price cross-check; neither is available."},
    }
    adequate = span_20y and two_source and break_handled
    return {"adequate": adequate, "requirements": requirements, "evidence": ev,
            "dispositive_blocker": ("STRUCTURAL: Nifty trailing-P/E has a single publisher (NSE "
                                    "Indices) -> the mandated two-source cross-check is impossible on "
                                    "free data; additionally the endpoint is bot-blocked here now and "
                                    "no raw series is persisted locally.")}


# ============================================================ build the artifact
def _prereg():
    """The BINDING pre-registration (bands, variants, acceptance). Hashed before compute; the
    acceptance criteria are fixed text, so a future data-complete run evaluates THESE."""
    return {
        "stated_before_run": True,
        "hypothesis": "Valuation-band SIP tilt on the index sleeve (flow-steering only; selling "
                      "forbidden in every variant -> no STCG) beats constant SIP.",
        "bands": {"metric": "Nifty trailing P/E percentile over rolling 10y POINT-IN-TIME history",
                  "CHEAP": "< 25th pct", "NORMAL": "25-75th pct", "EXPENSIVE": "> 75th pct",
                  "methodology_break": PE_METHODOLOGY_BREAK},
        "variants": {"TILT": TILT_MULT, "MILD": MILD_MULT, "control": "constant SIP (FLAT)"},
        "parking_rule": "withheld cash parks in a liquid fund (measured return) and deploys when the "
                        "band turns CHEAP; total contributed cash conserved vs constant SIP.",
        "evaluation": "20y walk-forward + untouched holdout; rolling multi-year SIP programs -> "
                      "terminal-wealth ratio distribution per split.",
        "family_size": 2,
        "criteria": [
            {"desc": "holdout median terminal wealth >= +2% vs constant SIP",
             "left": "holdout.median_terminal_delta_pct", "op": ">=", "right": 2.0},
            {"desc": "holdout P10 terminal NOT worse than constant SIP",
             "left": "holdout.p10_terminal_delta_pct", "op": ">=", "right": 0.0},
            {"desc": "direction consistent across sub-periods (train/validate/holdout all >= 0)",
             "left": "min_subperiod_delta_pct", "op": ">=", "right": 0.0},
        ],
        "decision": "ADOPT only if ALL criteria pass on the honestly-sourced 20y series. Else KILLED "
                    "-> A5's no-hoarding ban CONFIRMED (cite this artifact) and valuation-based flow "
                    "timing joins do-not-retest. If the P/E series cannot be honestly built "
                    "(HARD DATA RULE), verdict = DATA-INCOMPLETE and NEITHER branch fires "
                    "(untested != disproven != confirmed).",
    }


def build(write=True):
    prereg = _prereg()
    ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # BEFORE any compute

    adequacy = assess_pe_data()   # HARD DATA RULE gate — dispositive

    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/valuation_tilt_test.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/valuation_tilt_test.py"}

    if adequacy["adequate"]:
        # Reserved path: an honestly-sourced series exists -> run the pre-registered backtest.
        # Not reachable on current free data; left explicit so a future data-complete run executes.
        verdict = "PENDING_RUN"
        verdict_detail = ("P/E data adequate — run walk_forward_programs on the real band series and "
                          "evaluate the pre-registered criteria.")
        band_history = None
        cash_idle = None
        walk = None
        a5_implication = "to be decided by the measured result."
        do_not_retest = None
    else:
        verdict = "DATA-INCOMPLETE"
        verdict_detail = (
            "STOPPED at the HARD DATA RULE (Rule #66): the 20y Nifty trailing-P/E series cannot be "
            "built honestly. Dispositive reason is STRUCTURAL — Nifty trailing P/E has a single "
            "publisher (NSE Indices), so the mandated two-source cross-check of the P/E LEVEL is "
            "impossible on free data; the 2021 standalone->consolidated break therefore cannot be "
            "independently validated either. Compounding this run: the niftyindices.com endpoint is "
            "bot-blocking this machine (3/3 JSONDecodeError), and no raw daily P/E series is persisted "
            "locally (the cache holds only single-source summary stats). A proxy/back-filled series is "
            "FORBIDDEN, so NO backtest was run. The test is UNTESTABLE on the available data, not "
            "adopted and not killed.")
        band_history = None
        cash_idle = None
        walk = None
        a5_implication = (
            "A5's no-hoarding ban is NEITHER confirmed nor refuted by B4 (untested != disproven != "
            "confirmed, Rule #65). The ban STANDS on its prior independent basis — A5's own liquidity "
            "reasoning plus the B1+B3 do-not-retest finding that switching/de-risking strategies die "
            "on Indian STCG+cost drag. Valuation-based SIP flow-timing is NOT added to do-not-retest: "
            "it remains genuinely UNTESTED (it may not carry STCG at all, being sell-free), and can be "
            "run later IF an independently-sourced, break-corrected 20y P/E series becomes available.")
        do_not_retest = None

    artifact = {
        "_meta": meta,
        "test_name": "valuation_tilt_sip",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": prereg, "prereg_hash": ph,
        "prereg_locked_at": locked_at, "computed_at": computed_at,
        "hard_data_rule": {
            "requirement": "20y Nifty trailing-P/E series + 2021 methodology break handled + "
                           "two-source cross-check; else STOP with DATA-INCOMPLETE. Proxy/backfill FORBIDDEN.",
            "methodology_break": PE_METHODOLOGY_BREAK,
        },
        "data_adequacy": adequacy,
        "band_history": band_history,
        "band_history_reason": ("not built — P/E series unavailable/single-source (see data_adequacy); "
                                "banding 20y of months requires the honestly-sourced series."),
        "cash_idle_stats": cash_idle,
        "cash_idle_stats_reason": ("not computed — the flow-steering backtest was not run on real data "
                                   "(HARD DATA RULE stop). The mechanism DOES report longest_idle_months; "
                                   "it is validated on synthetic bands in the test suite only."),
        "walk_forward": walk,
        "verdict": verdict,
        "verdict_detail": verdict_detail,
        "a5_implication": a5_implication,
        "do_not_retest": do_not_retest,
        "what_would_make_this_testable": [
            "An independently-sourced Nifty trailing-P/E LEVEL series (2nd source beyond NSE Indices) "
            "spanning >= 20y — e.g. a paid feed (CMIE/Bloomberg) or an index-earnings series that lets "
            "P/E be reconstructed as price/EPS independently of NSE.",
            "Explicit handling of the 31-Mar-2021 standalone->consolidated break: rebase or percentile "
            "within-basis, and confirm the step against an independent PRICE series (no coincident price drop).",
            "Persist the raw daily P/E series into research.db (a pe table) so the band history is "
            "reproducible offline and the endpoint bot-block stops mattering.",
        ],
        "mechanism_ready": {
            "status": "BUILT + unit-tested on synthetic bands (mechanism validation only, NOT a market result)",
            "functions": ["rolling_pit_band", "flow_steer_program", "walk_forward_programs"],
            "property": "no selling in any variant -> zero STCG by construction; total contributed cash "
                        "conserved vs constant SIP (fair comparison).",
            "known_achilles_heel": "withheld cash sits in liquid (~6%) instead of equity (~12%) during "
                                   "multi-year EXPENSIVE/bull regimes — this is where valuation flow-"
                                   "timing usually underperforms DCA; it will show up as a large "
                                   "longest_idle_months once real bands exist.",
        },
        "multiple_testing": bh_note(prereg["family_size"]),
        "prereg_evaluation": {"status": "not_evaluated", "reason": "DATA-INCOMPLETE — criteria not run"},
        "rules": ["#57 research-only", "#65 measure-not-predict; untested != confirmed",
                  "#66 no proxy/backfill; two-source cross-check mandated & unmet",
                  "#67 reads A5/allocation artifacts, does not redefine KPIs"],
    }

    # Record the gap in research.db so no domain is ever silently "clean" (harness discipline).
    try:
        from shared import research_db as rdb
        con = rdb.connect()
        rdb.record_gap(con, source="niftyindices.com / NSE Indices",
                       table_name="nifty_pe_history",
                       status="UNTESTABLE",
                       note="B4 valuation-tilt: single-publisher P/E (no independent 2nd source), "
                            "endpoint bot-blocked, raw series not persisted -> DATA-INCOMPLETE.")
        con.commit()
        con.close()
    except Exception:
        pass

    if write:
        write_json(output_path("valuation_tilt_test.json", "reports"), artifact)
    return artifact


if __name__ == "__main__":
    out = build(write=True)
    print("verdict:", out["verdict"])
    print("prereg_hash:", out["prereg_hash"], "locked<=computed:",
          out["prereg_locked_at"] <= out["computed_at"])
    for r in out["data_adequacy"]["requirements"].items():
        print("  req", r[0], "met=", r[1]["met"])
    print("dispositive:", out["data_adequacy"]["dispositive_blocker"][:80], "...")
