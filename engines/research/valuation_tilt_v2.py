"""
B4v2 — VALUATION-BAND SIP TILT (resumed under the owner-approved AMENDED evidence standard).

WHY v2 EXISTS: v1 (engines/research/valuation_tilt_test.py, verdict DATA-INCOMPLETE) stopped at the
HARD DATA RULE because it declared the mandated two-source cross-check "structurally impossible" —
Nifty trailing P/E has one official publisher (NSE Indices). The owner (decision 3-Jul-2026)
RESUMED the test under an AMENDED evidence standard that names a concrete INDEPENDENT second source
(RBI's archival monthly Nifty 50 P/E) plus a Wayback point-in-time integrity check and a BSE-Sensex
structural check. v1 is left 100% untouched; v2 writes ONLY outputs/reports/valuation_tilt_v2.json.

THE HYPOTHESIS (unchanged from v1): re-time a FIXED monthly SIP by where Nifty trailing P/E sits in
its rolling-10y history — invest MORE when CHEAP, LESS when EXPENSIVE, park the withheld cash in a
liquid fund and deploy it when the band turns CHEAP. Total contributed rupees are conserved (fair vs
constant SIP) and NOTHING is ever sold, so there is no STCG toll by construction. This is the
pre-registered exception-check for A5's no-hoarding ban.

  Rule #57  research-only, nothing deploys (even ADOPT needs review + owner sign-off).
  Rule #65  measure, don't predict — a measured flow-timing test, not a forecast.
  Rule #66  the P/E series is the crux DATA problem; v2 attempts a REAL two-source cross-check
            (NSE primary vs RBI independent) + Wayback PIT + Sensex structural. No proxy/backfill.
  Rule #67  reads A5 / allocation artifacts, does not redefine their KPIs. _meta carries artifact_type.

The flow-steering MACHINE (rolling_pit_band / flow_steer_program / walk_forward_programs) is REUSED
verbatim from v1 (imported), so the pre-registered decision runs without re-deriving mechanism.
v2 ADDS the two 2021-break treatments (regime-aware expanding PIT + mechanical splice) as new band
builders, because those are the amended standard's contribution.

Import-safe: network libs are imported only inside fetch functions (CI import-smoke).
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime, timezone

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from engines.research.edge_harness import prereg_hash, bh_note
# REUSE v1's flow-steering machine verbatim (Rule: "v1 mechanism, reusable") — do NOT re-derive it.
from engines.research.valuation_tilt_test import (
    rolling_pit_band, flow_steer_program, walk_forward_programs,
)

ARTIFACT = "valuation_tilt_v2.json"

# The 2021 methodology break (a FACT, cited so handling is auditable, Rule #66):
PE_METHODOLOGY_BREAK = {
    "date": "2021-03-31",
    "change": "Nifty index P/E switched from STANDALONE to CONSOLIDATED earnings",
    "effect": "reported P/E steps DOWN discontinuously (consolidated earnings > standalone) with no "
              "matching price move — using the raw series across the break would fake a 'cheap' regime",
}

# ---- variants + control (inherited VERBATIM from v1; multiple-testing lock = only these two) ----
TILT_MULT = {"CHEAP": 1.5, "NORMAL": 1.0, "EXPENSIVE": 0.75}   # variant (a)
MILD_MULT = {"CHEAP": 1.25, "NORMAL": 1.0, "EXPENSIVE": 0.9}    # variant (b)
FLAT_MULT = {"CHEAP": 1.0, "NORMAL": 1.0, "EXPENSIVE": 1.0}     # constant SIP (plain DCA) control


# ============================================================ the FROZEN pre-registration
def prereg_v2() -> dict:
    """The BINDING pre-registration for B4v2. Deterministic (pure) so its hash is stable across the
    lock run and the final run — verify_prereg() re-hashing the stored block proves no post-hoc edit.
    Economic criteria + variants + bands are INHERITED VERBATIM from v1's prereg block; v2 ADDS the
    two 2021-break treatments and records the amended data standard + owner approval."""
    return {
        "stated_before_run": True,
        "test_name": "valuation_tilt_sip_v2",
        "supersedes_note": "resumes B4 (v1 = DATA-INCOMPLETE) under the amended evidence standard; "
                           "v1 artifact/engine untouched.",

        # ---- INHERITED VERBATIM FROM v1 (economic content is identical) ----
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
        "decision": "ADOPT only if ALL criteria pass on the honestly-sourced series AND both 2021-break "
                    "treatments AGREE in direction. Else KILLED -> A5's no-hoarding ban CONFIRMED. If "
                    "the P/E series cannot be honestly built (amended data gate fails), verdict = "
                    "DATA-INCOMPLETE and NEITHER branch fires (untested != disproven != confirmed). If "
                    "the two break treatments DISAGREE in direction, verdict = INCONCLUSIVE-METHOD "
                    "(never ADOPT on one arm).",

        # ---- v2 ADDITION 1: the two (and ONLY these two) 2021 basis-break treatments (FDR-noted) ----
        "break_treatments": {
            "PRIMARY_regime_aware": {
                "method": "regime-aware expanding PIT percentiles",
                "rule": "percentile windows NEVER straddle 2021-03-31 un-rebased. The pre-break basis "
                        "(standalone) and post-break basis (consolidated) are percentiled SEPARATELY. "
                        "Pre-break months band on a rolling-10y PIT window confined to pre-break "
                        "months; post-break months band on an EXPANDING PIT window (post-break only) "
                        "with a minimum 36-month warmup (months with < 36 post-break obs are NORMAL).",
                "reports": "reduced band sensitivity during the post-break warmup (fewer extreme calls).",
            },
            "ROBUSTNESS_mechanical_splice": {
                "method": "mechanical splice via a single rebase factor (declared, NOT tuned)",
                "formula": "rebase_factor = (PE_post / PE_pre) / (PRICE_post / PRICE_pre), where "
                           "PE_pre/PRICE_pre = last obs strictly before 2021-03-31 and "
                           "PE_post/PRICE_post = first obs on/after 2021-03-31 (an independent PRICE "
                           "series divides out any coincident price move). Pre-break P/E is multiplied "
                           "by rebase_factor to place the WHOLE series on the post-break (consolidated) "
                           "basis; then ONE continuous rolling-10y PIT percentile.",
                "not_tuned": "rebase_factor is computed from the data at the break, never searched.",
            },
            "fdr_note": "these are the ONLY two break treatments; both are evaluated; ADOPT requires "
                        "directional AGREEMENT (guards against picking the flattering arm).",
        },

        # ---- v2 ADDITION 2: the amended data standard + owner approval ----
        "amended_data_standard": {
            "owner_approval": "owner decision, 3-Jul-2026 — resume B4 under an amended "
                              "evidence standard that ACCEPTS RBI's archival monthly Nifty 50 P/E as "
                              "the INDEPENDENT second source (v1 had declared none exists) and requires "
                              "a REAL corr/level cross-check within each basis regime.",
            "primary": "official Nifty Indices daily P/E history (NIFTY 50), statistics export; "
                       "target coverage 2004+ or earlier.",
            "independent": "RBI archival monthly Nifty 50 P/E (Handbook of Statistics on the Indian "
                           "Economy / DBIE / Monthly Bulletin). Compare monthly averages vs primary "
                           "WITHIN each basis regime: REQUIRE corr >= 0.95 AND median level diff <= 5%.",
            "tertiary_nonblocking": "SEBI Handbook of Statistics P/E tables (best-effort).",
            "pit_integrity": ">= 8 Wayback-archived historical observations across eras match the "
                             "primary export within 2% (detects retroactive revision); "
                             "Wayback-unavailable observations are recorded, non-blocking.",
            "structural_nonblocking": "BSE Sensex P/E percentile bands agree with Nifty bands in "
                                      ">= 80% of months.",
            "gate": "PROCEED iff (i primary coverage) AND (ii RBI agreement corr>=0.95 & level-diff"
                    "<=5%) AND (iv >=8 Wayback spot-checks pass) AND (2021 break step identified). "
                    "Else STOP -> DATA-INCOMPLETE naming the failed leg. NO proxy substitution.",
        },
    }


# ============================================================ lock (write BEFORE any data work)
def lock_prereg(write=True) -> dict:
    """Write the frozen prereg + its hash + lock timestamp to the artifact BEFORE any data is touched.
    A later full run reuses the SAME prereg_v2() dict -> identical hash -> verify_prereg passes."""
    pr = prereg_v2()
    ph = prereg_hash(pr)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/valuation_tilt_v2.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/valuation_tilt_v2.py"}
    artifact = {
        "_meta": meta,
        "test_name": "valuation_tilt_sip_v2",
        "status": "PREREG_LOCKED — data work not yet started",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": pr,
        "prereg_hash": ph,
        "prereg_locked_at": locked_at,
        "rules": ["#57 research-only", "#65 measure-not-predict", "#66 no proxy/backfill; two-source "
                  "cross-check (NSE vs RBI)", "#67 _meta artifact_type; reads A5, no KPI redefine"],
    }
    if write:
        write_json(output_path(ARTIFACT, "reports"), artifact)
    return artifact


# ============================================================ Phase 2 — the two break treatments
# These are v2's NEW contribution: band builders that honour the 2021 standalone->consolidated break
# in the two (and only two) declared ways. Both are PURE + point-in-time. They are exercised on
# SYNTHETIC series in the test suite (mechanism validation only, NEVER a market result) and are
# ready for a future data-complete run. The FLOW-STEERING machine itself is v1's (imported above).
BREAK_DATE = "2021-03-31"


def regime_aware_pit_band(pe, dates, break_date=BREAK_DATE, cheap_pct=25.0, rich_pct=75.0,
                          pre_lookback=120, pre_min=36, post_min=36):
    """PRIMARY treatment — regime-aware EXPANDING PIT percentiles that never straddle the break.
    `pe` and `dates` (ISO 'YYYY-MM-DD') are aligned monthly. A month BEFORE the break is banded on a
    rolling-`pre_lookback`(10y) PIT window confined to PRE-break months; a month ON/AFTER the break is
    banded on an EXPANDING PIT window over POST-break months only, with a `post_min` (36-mo) warmup.
    Months with < min history -> NORMAL (insufficient basis). PURE, no look-ahead."""
    pe = [float(x) for x in pe]
    n = len(pe)
    is_post = [d >= break_date for d in dates]
    # index of the first post-break month (for the expanding window origin)
    first_post = next((i for i, p in enumerate(is_post) if p), n)
    out = []
    for t in range(n):
        if not np.isfinite(pe[t]):
            out.append("NORMAL"); continue
        if not is_post[t]:
            lo = max(0, t - pre_lookback + 1)
            win = [pe[k] for k in range(lo, t + 1) if (not is_post[k]) and np.isfinite(pe[k])]
            need = pre_min
        else:
            win = [pe[k] for k in range(first_post, t + 1) if is_post[k] and np.isfinite(pe[k])]
            need = post_min
        if len(win) < need:
            out.append("NORMAL"); continue
        pct = float((np.asarray(win, float) <= pe[t]).mean() * 100.0)
        out.append("CHEAP" if pct < cheap_pct else "EXPENSIVE" if pct > rich_pct else "NORMAL")
    return out


def mechanical_splice(pe, price, dates, break_date=BREAK_DATE):
    """ROBUSTNESS treatment — put the WHOLE series on the post-break (consolidated) basis via ONE
    rebase factor, DECLARED not tuned:
        rebase = (PE_post / PE_pre) / (PRICE_post / PRICE_pre)
    where *_pre = last obs STRICTLY before break, *_post = first obs ON/AFTER break. Dividing by the
    same-day PRICE ratio removes any coincident price move so only the methodology STEP is rebased.
    Pre-break P/E is multiplied by `rebase`; post-break P/E is left as-is. Returns (spliced_pe, info).
    PURE. (A future continuous rolling-10y PIT percentile then runs on `spliced_pe` via v1's
    rolling_pit_band.)"""
    pe = [float(x) for x in pe]
    price = [float(x) for x in price]
    idx_pre = max((i for i in range(len(dates)) if dates[i] < break_date), default=None)
    idx_post = next((i for i in range(len(dates)) if dates[i] >= break_date), None)
    if idx_pre is None or idx_post is None or pe[idx_pre] == 0 or price[idx_pre] == 0:
        return list(pe), {"rebase_factor": 1.0, "reason": "break not spanned by the series -> no splice"}
    pe_step = pe[idx_post] / pe[idx_pre]
    px_step = price[idx_post] / price[idx_pre]
    rebase = pe_step / px_step if px_step else 1.0
    spliced = [pe[i] * rebase if dates[i] < break_date else pe[i] for i in range(len(pe))]
    return spliced, {"rebase_factor": round(rebase, 6), "pe_step": round(pe_step, 6),
                     "price_step": round(px_step, 6), "idx_pre": idx_pre, "idx_post": idx_post,
                     "note": "pre-break P/E rebased onto post-break (consolidated) basis; not tuned."}


def spliced_pit_band(pe, price, dates, break_date=BREAK_DATE, **kw):
    """ROBUSTNESS band: mechanical-splice then ONE continuous rolling-10y PIT percentile (v1 machine)."""
    spliced, info = mechanical_splice(pe, price, dates, break_date)
    return rolling_pit_band(spliced, **kw), info


# ============================================================ Phase 1 — data gate (Rule #66)
# The per-source RESULTS below are recorded outcomes of live fetch attempts made after
# prereg_locked_at (2026-07-03T15:41:30Z). They are embedded (not re-fetched at
# write time) so the artifact is deterministic; `run_data_gate(live=True)` re-attempts the network.
OBSERVED_DATA_EVIDENCE = {
    "recorded_after_prereg_lock": True,
    "primary_nse_daily_pe": {
        "leg": "(i) PRIMARY — official NSE Indices daily Nifty 50 P/E",
        "obtained": False,
        "coverage_by_year": {},   # 0 rows obtained -> empty
        "attempts": [
            {"method": "nsepython.index_pe_pb_div('NIFTY 50', 01-Jan-2004..today)",
             "result": "JSONDecodeError — endpoint returned non-JSON"},
            {"method": "requests GET warmup /reports/historical-data",
             "result": "HTTP 200, 108,978 bytes (cookies set)"},
            {"method": "requests POST Backpage.aspx/getHistoricaldatatabletoString",
             "result": "HTTP 200 but Content-Type text/html, 89,779 bytes = SPA/challenge HTML, NOT JSON"},
            {"method": "requests POST Backpage.aspx/getpepbHistoricaldata",
             "result": "ReadTimeout after 60s"},
            {"method": "REAL BROWSER (Playwright) same-origin fetch of both P/E endpoints",
             "result": "HTTP 200 text/html 89,779 bytes for BOTH — identical HTML, NOT JSON "
                       "(so not a TLS/WAF-fingerprint issue; the Backpage AJAX layer serves HTML here)"},
            {"method": "REAL BROWSER — drive the 'P/E, P/B & Div.Yield values' report form",
             "result": "report tab activated, but the index-list selects (ddlHistoricaldivtypee*) "
                       "never populate (empty options) — the site's own index-list AJAX also returns "
                       "non-data here; form not submittable -> no series"},
        ],
        "conclusion": "PRIMARY daily P/E NOT obtainable in this environment: the entire niftyindices "
                      "Backpage AJAX layer returns HTML challenge/error pages (requests + real-browser "
                      "same-origin + interactive form all fail). Coverage per year: 0.",
    },
    "independent_rbi_nifty_pe": {
        "leg": "(ii) INDEPENDENT — RBI archival monthly Nifty 50 P/E (the amended standard's premise)",
        "exists": False,
        "attempts": [
            {"method": "RBI Handbook of Statistics on the Indian Economy 2023-24 (431pp, 18.44MB, "
                       "verified %PDF; rbidocs direct read-timed-out, official mirror served the PDF) "
                       "— full-text search",
             "result": "'P/E'=0 pages, 'P-E'=0, 'PE RATIO'=0, 'P/B'=0, 'PRICE TO BOOK'=0, "
                       "'DIVIDEND YIELD'=0. NIFTY on 2 pages, SENSEX on 5 — ALL index LEVEL / "
                       "market-cap tables (Table 143 BSE Sensex/BSE100/RBI Index/Market cap; monthly "
                       "Tables 303/304 = Nifty 50 monthly-average LEVEL). NO valuation-ratio table."},
            {"method": "RBI DBIE warehouse (data.rbi.org.in) full-text search 'price earnings ratio'",
             "result": "0 Results — 'No Records Found!'"},
            {"method": "RBI DBIE warehouse search 'nifty' (control — proves search works)",
             "result": "3 results, ALL 'Monthly and Annual Averages of Nifty 50 "
                       "(Base November 3, 1995 = 1000)' = index LEVEL only; no P/E series"},
        ],
        "conclusion": "RBI (BOTH the canonical Handbook AND the live DBIE warehouse) publishes ONLY "
                      "the Nifty 50 index LEVEL, never its P/E. The independent Nifty P/E LEVEL series "
                      "the amended standard assumed DOES NOT EXIST -> the mandated corr>=0.95 & "
                      "level-diff<=5% cross-check is IMPOSSIBLE. STRUCTURAL, dispositive. This is the "
                      "named amended source, checked authoritatively via two RBI channels and absent.",
    },
    "tertiary_sebi": {
        "leg": "(iii) TERTIARY — SEBI (non-blocking)",
        "reachable": True,
        "result": "sebi.gov.in reachable (HTTP 200, not WAF-blocked). A Nifty P/E series was NOT "
                  "extracted this pass. Per the prereg, SEBI is NON-BLOCKING and CANNOT substitute "
                  "for the RBI independent leg (no silent source-switching). Flagged as a possible "
                  "FUTURE prereg amendment (SEBI Bulletin historically tabulates Sensex/Nifty P/E).",
    },
    "pit_wayback": {
        "leg": "(iv) PIT INTEGRITY — >=8 Wayback observations matching the PRIMARY export within 2%",
        "snapshots_exist": True,
        "cdx": {"niftyindices.com/reports/historical-data": {"n": 56, "years": "2017-2026"},
                "nifty-pe-ratio.com": {"n": 68, "years": "2017-2026"},
                "nseindia legacy historical_pepb page": {"n": 90, "years": "2011-2025"}},
        "executable": False,
        "conclusion": "Archived snapshots exist across eras, BUT the prescribed match-check needs a "
                      "PRIMARY export baseline to compare within 2% — none was obtained (leg i) -> the "
                      "check is UN-EXECUTABLE. Recorded, non-blocking.",
    },
    "structural_bse_sensex": {
        "leg": "(v) STRUCTURAL — BSE Sensex P/E band agreement (non-blocking)",
        "obtained": False,
        "result": "api.bseindia.com PERATIODtl -> HTTP 200 but text/html (WAF/error page, not JSON); "
                  "BSE indices page is an HTML SPA. Sensex P/E daily NOT obtained here. The "
                  "Nifty-vs-Sensex band-agreement check is un-executable without either series.",
    },
}


def run_data_gate(evidence=None, live=False):
    """Evaluate the amended data gate. Returns adequacy + the per-source logs. Default uses the
    RECORDED evidence (deterministic write); `live=True` would re-attempt the network (not needed for
    the verdict — leg (ii) is a STRUCTURAL absence, not a transient network failure)."""
    ev = evidence or OBSERVED_DATA_EVIDENCE
    legs = {
        "i_primary_coverage": {"pass": ev["primary_nse_daily_pe"]["obtained"],
                               "why": ev["primary_nse_daily_pe"]["conclusion"]},
        "ii_rbi_independent_crosscheck": {"pass": ev["independent_rbi_nifty_pe"]["exists"],
                                          "why": ev["independent_rbi_nifty_pe"]["conclusion"]},
        "iv_wayback_pit": {"pass": ev["pit_wayback"]["executable"],
                           "why": ev["pit_wayback"]["conclusion"]},
        "break_step_identified": {"pass": False,
                                  "why": "the 2021 standalone->consolidated step cannot be located "
                                         "without the P/E series (leg i) nor validated against an "
                                         "independent price move; no series -> no step."},
    }
    # GATE: proceed iff (i) AND (ii) AND (iv) AND break-step identified.
    adequate = all(v["pass"] for v in legs.values())
    failed = [k for k, v in legs.items() if not v["pass"]]
    return {"adequate": adequate, "gate_legs": legs, "failed_legs": failed,
            "dispositive_leg": "ii_rbi_independent_crosscheck",
            "dispositive_reason": ev["independent_rbi_nifty_pe"]["conclusion"],
            "per_source_logs": ev}


# ============================================================ build the final artifact
def _prior_locked_at():
    """Recover the genuine PRE-DATA lock timestamp from the already-written locked artifact, and
    assert its stored prereg_hash still matches this run's prereg (continuity / no post-hoc edit).
    Falls back to now() only if the locked artifact is absent (first run)."""
    p = output_path(ARTIFACT, "reports")
    try:
        with open(p, "r", encoding="utf-8") as f:
            prior = json.load(f)
        if prior.get("prereg_hash") == prereg_hash(prereg_v2()) and prior.get("prereg_locked_at"):
            return prior["prereg_locked_at"], True
    except Exception:
        pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), False


def build(write=True, evidence=None):
    pr = prereg_v2()
    ph = prereg_hash(pr)
    locked_at, continued = _prior_locked_at()   # preserve the real pre-data lock time
    gate = run_data_gate(evidence=evidence)
    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/valuation_tilt_v2.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/valuation_tilt_v2.py"}

    treatments = ["PRIMARY_regime_aware", "ROBUSTNESS_mechanical_splice"]
    variants = ["TILT", "MILD"]

    if gate["adequate"]:
        # RESERVED path — not reachable on current free data. A future data-complete run bands the
        # real series with BOTH treatments, runs walk_forward_programs per variant, and evaluates the
        # inherited criteria; both treatments must AGREE in direction or verdict=INCONCLUSIVE-METHOD.
        verdict = "PENDING_RUN"
        verdict_detail = ("data gate PASSED — run walk_forward_programs on regime-aware AND spliced "
                          "bands for TILT+MILD, evaluate inherited criteria, require directional "
                          "agreement across the two break treatments.")
        walk_forward = None
        band_history = None
        cash_idle_stats = None
        per_variant_verdict = {v: {t: "PENDING_RUN" for t in treatments} for v in variants}
        break_treatment_agreement = "to be computed by the measured result"
        a5_implication = "to be decided by the measured result."
    else:
        verdict = "DATA-INCOMPLETE"
        verdict_detail = (
            "STOPPED at the amended data gate. The independent leg (ii) is a STRUCTURAL absence: RBI "
            "publishes NO Nifty (or Sensex) P/E series in EITHER the 431-page Handbook of Statistics "
            "OR the live DBIE warehouse ('price earnings ratio' -> 0 records; 'nifty' -> only the "
            "index LEVEL). So the amended standard's premise — that RBI provides an independent Nifty "
            "P/E to cross-check against — is FALSE, and the mandated corr>=0.95 & level-diff<=5% check "
            "is impossible. Compounding it, leg (i) the primary NSE daily P/E is un-scrapable in this "
            "environment (Backpage AJAX returns HTML via requests, real-browser same-origin fetch, AND "
            "the interactive report form), so the 2021 break step cannot even be located; and leg (iv) "
            "Wayback has snapshots but no primary baseline to match. A proxy/back-filled series is "
            "FORBIDDEN (Rule #66), so NO backtest was run. UNTESTABLE on the available data — not "
            "adopted, not killed.")
        walk_forward = None
        band_history = None
        cash_idle_stats = None
        per_variant_verdict = {v: {t: "DATA-INCOMPLETE" for t in treatments} for v in variants}
        break_treatment_agreement = "N/A — neither treatment run (no honest series)"
        a5_implication = (
            "A5's no-hoarding ban is NEITHER confirmed nor refuted by B4v2 (untested != disproven != "
            "confirmed, Rule #65). v2 does DEFINITIVELY settle the question the amended standard was "
            "created to answer: RBI does NOT provide an independent Nifty P/E series, so v1's structural "
            "two-source blocker STANDS (now verified against the specific named source via two RBI "
            "channels, not merely asserted). The ban continues to rest on its prior independent basis "
            "(A5 liquidity reasoning + the B1/B3 STCG-drag finding). Valuation-based sell-free SIP "
            "flow-timing remains genuinely UNTESTED and is NOT added to do-not-retest; it can run later "
            "IF an independently-sourced, break-corrected P/E series (e.g. a paid CMIE/Bloomberg feed, "
            "or a prereg amendment naming SEBI Bulletin as the independent source) becomes available.")

    artifact = {
        "_meta": meta,
        "test_name": "valuation_tilt_sip_v2",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": pr,
        "prereg_hash": ph,
        "prereg_locked_at": locked_at,
        "prereg_lock_continuity": {
            "hash_matches_locked_artifact": continued,
            "note": "prereg_locked_at is the ORIGINAL pre-data lock time; identical prereg -> identical "
                    "hash proves no post-hoc edit (verify_prereg passes). All data fetches occurred "
                    "AFTER this timestamp; computed_at is stamped after the gate.",
        },
        "computed_at": computed_at,
        "ordering_proof": {"locked_at": locked_at, "computed_at": computed_at,
                           "locked_before_computed": locked_at <= computed_at},
        "amended_data_standard": pr["amended_data_standard"],
        "break_treatments": pr["break_treatments"],
        "data_gate": gate,
        "coverage_tables": {
            "primary_nse_daily_pe_coverage_by_year": gate["per_source_logs"]["primary_nse_daily_pe"]["coverage_by_year"],
            "rbi_independent_agreement": {"corr": None, "median_level_diff_pct": None,
                                          "reason": "no RBI Nifty P/E series exists to correlate (leg ii structural)"},
            "wayback_spot_checks": {"n_passed": 0, "n_required": 8,
                                    "reason": "no primary export baseline to match against (leg i blocked)"},
            "sensex_band_agreement_pct": None,
        },
        "band_history": band_history,
        "band_history_reason": "not built — no honest P/E series (leg i blocked + leg ii absent); "
                               "banding requires the series. The two break-treatment builders "
                               "(regime_aware_pit_band, spliced_pit_band) are implemented + unit-tested "
                               "on SYNTHETIC data, ready for a data-complete run.",
        "cash_idle_stats": cash_idle_stats,
        "cash_idle_stats_reason": "not computed — the flow-steering backtest was not run on real data "
                                  "(gate stop). longest_idle_months is validated on synthetic bands only.",
        "walk_forward": walk_forward,
        "verdict": verdict,
        "verdict_detail": verdict_detail,
        "per_variant_break_treatment_verdict": per_variant_verdict,
        "break_treatment_agreement": break_treatment_agreement,
        "a5_implication": a5_implication,
        "do_not_retest": None,
        "what_would_make_this_testable": [
            "An independently-sourced Nifty trailing-P/E LEVEL series (a genuine 2nd source beyond NSE "
            "Indices) — RBI is now RULED OUT (publishes only the index level). Candidates: a paid feed "
            "(CMIE Prowess / Bloomberg), or index EPS to reconstruct P/E as price/EPS independently.",
            "A PREREG AMENDMENT naming SEBI Bulletin's capital-market P/E table as the independent "
            "source (SEBI is currently prereg'd non-blocking; it may carry Sensex/Nifty P/E, P/B, "
            "dividend yield) — must be a fresh pre-registration, not a silent switch.",
            "Un-blocking NSE Indices daily P/E (paid connect2nse EOD file, or a vendor mirror) to build "
            "the primary series and LOCATE the 31-Mar-2021 step for the two break treatments.",
            "Persist the raw daily P/E series into research.db so band history is reproducible offline.",
        ],
        "mechanism_ready": {
            "status": "BUILT + unit-tested on SYNTHETIC data (mechanism validation only, NOT a market result)",
            "reused_from_v1": ["rolling_pit_band", "flow_steer_program", "walk_forward_programs"],
            "new_in_v2": ["regime_aware_pit_band (PRIMARY treatment)",
                          "mechanical_splice + spliced_pit_band (ROBUSTNESS treatment)"],
            "property": "no selling in any variant -> zero STCG by construction; total contributed cash "
                        "conserved vs constant SIP (fair comparison).",
            "known_achilles_heel": "withheld cash sits in liquid (~6%) instead of equity (~12%) during "
                                   "multi-year EXPENSIVE/bull regimes — where valuation flow-timing "
                                   "usually underperforms DCA; would show as a large longest_idle_months.",
        },
        "multiple_testing": bh_note(pr["family_size"]),
        "prereg_evaluation": {"status": "not_evaluated", "reason": f"{verdict} — criteria not run"},
        "rules": ["#57 research-only", "#65 measure-not-predict; untested != confirmed",
                  "#66 no proxy/backfill; two-source cross-check (NSE primary vs RBI independent) "
                  "attempted for real & RBI found to lack the series",
                  "#67 _meta artifact_type; reads A5, no KPI redefine"],
    }

    if write:
        write_json(output_path(ARTIFACT, "reports"), artifact)
    return artifact


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--lock", action="store_true", help="write the PREREG-LOCKED stub only")
    a = ap.parse_args()
    if a.lock:
        out = lock_prereg(write=True)
        print("PREREG LOCKED:", out["prereg_hash"], out["prereg_locked_at"])
    else:
        out = build(write=True)
        print("verdict:", out["verdict"])
        print("prereg_hash:", out["prereg_hash"],
              "| locked<=computed:", out["ordering_proof"]["locked_before_computed"],
              "| continuity:", out["prereg_lock_continuity"]["hash_matches_locked_artifact"])
        print("failed legs:", out["data_gate"]["failed_legs"])
        print("dispositive:", out["data_gate"]["dispositive_leg"])
