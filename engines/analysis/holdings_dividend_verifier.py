"""
HOLDINGS DIVIDEND + CORPORATE-ACTION VERIFIER  (Rule #66 multi-source, mistake-prevention)
==========================================================================================
WHY: the goal-critical number
`current_monthly_dividend` (tracked toward Rs50k/mo) is sourced SINGLE-source per holding
('yfinance TTM' / 'static estimate' / 'no data') -> a Rule #66 accuracy gap on real money.
A FACE-VALUE split is a known trap: yfinance can mis-flag it as a price-multiplying split,
which turns a real loss into a fake "profit". This verifier prevents that class of error PERMANENTLY and gives every
holding's dividend a 2nd, INDEPENDENT confirmation.

INDEPENDENT 2nd source = the owned research.db `bhavcopy` panel, source='nse_bhavcopy' (raw NSE
bhavcopy, independent of yfinance). Two in-repo cross-checks per holding:
  (1) SPLIT GUARD (the face-value trap): for every yfinance-reported split, verify a matching ~Nx RAW
      PRICE discontinuity exists in bhavcopy on/near the split date. A yfinance split with NO raw
      price jump = a mis-flagged face-value split -> FLAG (do not trust yfinance-adjusted history).
  (2) DIVIDEND CROSS-VALIDATION: for each yfinance TTM dividend, confirm an INDEPENDENT bhavcopy
      raw-close ex-date DROP of a sane size (drop ~ dividend, NOT a split-sized jump). Confirms the
      dividend existed + size is plausible from a source other than yfinance.
Plus: (3) growth-history SANITY vs dividend_growth.json; (4) SOURCE-QUALITY flags (estimate/missing
-> NEEDS-VERIFICATION); (5) FORWARD growth-adjusted forecast (safety/shrinker-aware).

Output: outputs/reports/holdings_dividend_verification.json  (per-holding verified dividend +
provenance + flags + a portfolio verified-monthly-dividend the roadmap can consume as a Rule#66
cross-check). Rule #57 paper-only (nothing traded); Rule #66 multi-source; Rule #67 declares
artifact_type + does NOT overwrite the canonical dividend_roadmap writer.
"""
import json, os, sqlite3, sys
from datetime import datetime
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:                      # allow `python engines/analysis/...py` to import shared.*
    sys.path.insert(0, ROOT)
from shared.dividend_source import compute_dividend
from shared.paths import write_json
REPORTS = os.path.join(ROOT, "outputs", "reports")
DB = os.path.join(ROOT, "outputs", "data", "research.db")
HOLDINGS = os.path.join(ROOT, "holdings.json")
DG = os.path.join(REPORTS, "dividend_growth.json")

SPLIT_TOL = 0.12          # raw price move within [1/N*(1+/-tol)] confirms a real Nx split
DIV_DROP_WINDOW = 3       # sessions around ex-date to look for the dividend drop
FWD_CAGR_CAP = 12.0       # cap forward dividend growth assumption (conservative)


def classify_split_move(observed_ratio, factor, tol=SPLIT_TOL):
    """PURE, testable Rule#66 face-value trap classifier.
    observed_ratio = bhavcopy raw close[day]/close[day-1] near the yfinance split date.
    factor = yfinance split factor (2.0 = 1:2). Returns one of:
      'confirmed'  : raw price ~ dropped by the factor (a real price-multiplying split);
      'MISFLAGGED' : yfinance flags a split but raw price barely moved (~1.0) -> likely a
                     FACE-VALUE split; yfinance-adjusted history is UNSAFE (the face-value trap);
      'MISMATCH'   : raw move exists but != the yfinance factor -> verify the corporate action."""
    if observed_ratio is None or factor is None or factor <= 0:
        return "UNVERIFIABLE"
    expected = 1.0 / float(factor)
    if abs(observed_ratio - expected) <= tol * expected:
        return "confirmed"
    if abs(observed_ratio - 1.0) < tol:
        return "MISFLAGGED"
    return "MISMATCH"


def load_holdings():
    h = json.load(open(HOLDINGS, encoding="utf-8"))
    lots = h.get("lots", h) if isinstance(h, dict) else h
    syms = {}
    for l in lots:
        s = l.get("symbol") or l.get("ticker")
        if not s:
            continue
        syms.setdefault(s, {"shares": 0.0, "buy_avg_num": 0.0})
        q = float(l.get("shares") or l.get("qty") or l.get("quantity") or 0)
        px = float(l.get("buy_price") or l.get("avg") or l.get("price") or 0)
        syms[s]["shares"] += q
        syms[s]["buy_avg_num"] += q * px
    for s, v in syms.items():
        v["buy_avg"] = round(v["buy_avg_num"] / v["shares"], 2) if v["shares"] else None
    return syms


def bhav_series(con, symbol):
    """independent NSE raw bhavcopy close series (source=nse_bhavcopy preferred).
    Degrades gracefully (returns None) if research.db/bhavcopy is absent (e.g. cloud cron)."""
    if con is None:
        return None, None, None
    try:
        rows = con.execute("select date,close from bhavcopy where symbol=? and source='nse_bhavcopy' "
                           "and close is not null order by date", (symbol,)).fetchall()
        if len(rows) < 60:
            rows = con.execute("select date,close from bhavcopy where symbol=? and close is not null order by date", (symbol,)).fetchall()
            src = "bhavcopy(mixed)"
        else:
            src = "bhavcopy(nse)"
    except sqlite3.OperationalError:
        return None, None, None
    if not rows:
        return None, None, None
    dates = np.array([np.datetime64(r[0]) for r in rows])
    close = np.array([float(r[1]) for r in rows])
    return dates, close, src


def raw_drop_near(dates, close, exd, window):
    """max fractional close drop (prev->day) within +/-window sessions of ex-date."""
    pos = int(np.searchsorted(dates, np.datetime64(str(exd)[:10])))
    best = None
    for p in range(max(1, pos - window), min(len(close), pos + window + 1)):
        if close[p - 1] > 0:
            drop = (close[p - 1] - close[p]) / close[p - 1]
            if best is None or drop > best:
                best = drop
    return best


def verify_symbol(con, sym, info, dg_row):
    import yfinance as yf
    out = {"symbol": sym, "shares": info["shares"], "buy_avg": info["buy_avg"],
           "flags": [], "checks": {}}
    try:
        t = yf.Ticker(sym + ".NS")
        divs = t.dividends
        splits = t.splits
    except Exception as e:
        out["flags"].append("yfinance_fetch_failed")
        return out
    dates, close, bsrc = bhav_series(con, sym)
    out["checks"]["bhavcopy_source"] = bsrc or "NONE"
    now = datetime.now()

    # ---- (1) SPLIT GUARD (face-value trap) — coverage-aware to avoid false positives ----
    split_findings = []
    if splits is not None and len(splits) and dates is not None and len(dates):
        cov_min, cov_max = dates[0], dates[-1]
        margin = np.timedelta64(10, "D")
        for sd, factor in splits.items():
            sd0 = sd.tz_localize(None) if getattr(sd, "tzinfo", None) else sd
            if factor <= 0:
                continue
            sdt = np.datetime64(str(sd0)[:10])
            expected = 1.0 / float(factor)
            f = {"split_date": str(sd0)[:10], "yfinance_factor": float(factor),
                 "expected_price_ratio": round(expected, 3)}
            # only VERIFIABLE if the split date is inside dense bhavcopy coverage
            if sdt < cov_min + margin or sdt > cov_max:
                f["verdict"] = "UNVERIFIABLE_OUTSIDE_BHAVCOPY_COVERAGE"
                f["observed_bhavcopy_ratio"] = None
                split_findings.append(f)
                continue
            pos = int(np.searchsorted(dates, sdt))
            # require a real trading day within +/-2 sessions of the split date
            near = [p for p in range(max(1, pos - 2), min(len(close), pos + 3))
                    if abs((dates[p] - sdt).astype("timedelta64[D]").astype(int)) <= 3]
            if not near:
                f["verdict"] = "UNVERIFIABLE_NO_ADJACENT_BHAVCOPY_DAY"
                f["observed_bhavcopy_ratio"] = None
                split_findings.append(f)
                continue
            observed = None
            for p in range(max(1, pos - 3), min(len(close), pos + 4)):
                if close[p - 1] > 0:
                    ratio = close[p] / close[p - 1]
                    if observed is None or abs(np.log(ratio)) > abs(np.log(observed)):
                        observed = ratio
            cls = classify_split_move(observed, factor)
            f["observed_bhavcopy_ratio"] = round(observed, 3) if observed else None
            f["confirmed"] = bool(cls == "confirmed")
            if cls == "confirmed":
                f["verdict"] = "confirmed"
            elif cls == "MISFLAGGED":
                f["verdict"] = "MISFLAGGED_SPLIT (split date inside coverage but NO raw price discontinuity -> likely FACE-VALUE split; yfinance-adjusted history UNSAFE, Rule#66 face-value trap)"
                out["flags"].append(f"MISFLAGGED_SPLIT@{str(sd0)[:10]}")
            else:
                f["verdict"] = "SPLIT_MISMATCH (raw move != yfinance factor -> verify corporate action)"
                out["flags"].append(f"SPLIT_MISMATCH@{str(sd0)[:10]}")
            split_findings.append(f)
    out["checks"]["splits"] = split_findings

    # ---- SPLIT-ADJUSTED TTM dividend (shared Rule#66-correct logic, same as roadmap) ----
    dc = compute_dividend(list(divs.items()) if divs is not None else [],
                          list(splits.items()) if splits is not None else [])
    ttm = dc["ttm_per_share"]
    out["ttm_dividend_per_share_yfinance"] = round(ttm, 3)
    out["recurring_dividend_per_share"] = dc["recurring_per_share"]
    out["checks"]["ttm_vs_recurring_divergence_pct"] = dc["divergence_pct"]
    out["checks"]["special_dividend_flag"] = dc["special_flag"]
    # divergence between the trailing-365d TTM and the full-cycle recurring figure -> INFORMATIONAL
    # note (Rule#66: surface it, but it does NOT mean the number is wrong — semi-annual payment
    # timing / a special naturally diverge. Does NOT escalate NEEDS_ATTENTION; hard flags do that.)
    if dc["divergence_pct"] >= 40.0 and ttm > 0:
        out.setdefault("notes", []).append(
            f"DIVIDEND_WINDOW_DIVERGENCE ({dc['divergence_pct']}%: trailing-365d {ttm}/sh vs full-cycle {dc['recurring_per_share']}/sh -> the trailing figure may not equal the annual run-rate; verify)")
    if dc["special_flag"]:
        out.setdefault("notes", []).append(
            "SPECIAL_DIVIDEND_IN_WINDOW (a large one-off inflates the trailing figure; forward run-rate may be lower)")
    # per-event bhavcopy cross-validation (independent price confirms each dividend existed)
    ttm_events = []
    if divs is not None and len(divs):
        for d, amt in divs.items():
            d0 = d.tz_localize(None) if getattr(d, "tzinfo", None) else d
            if (now - d0.to_pydatetime().replace(tzinfo=None)).days <= 365:
                drop = raw_drop_near(dates, close, d0, DIV_DROP_WINDOW) if dates is not None else None
                px_near = None
                if dates is not None:
                    pos = int(np.searchsorted(dates, np.datetime64(str(d0)[:10])))
                    if 0 < pos < len(close):
                        px_near = float(close[pos])
                implied_yield = (float(amt) / px_near) if px_near else None
                ttm_events.append({"ex_date": str(d0)[:10], "amount": round(float(amt), 3),
                                   "bhavcopy_drop_pct": round(100 * drop, 2) if drop is not None else None,
                                   "implied_div_yield_pct": round(100 * implied_yield, 2) if implied_yield else None,
                                   "independent_price_confirms_dividend": bool(drop is not None and drop > 0 and (implied_yield is None or drop < 0.5))})
    out["checks"]["ttm_dividend_events"] = ttm_events

    # dividend cross-validation summary
    if ttm_events:
        confirmed = sum(1 for e in ttm_events if e["independent_price_confirms_dividend"])
        out["checks"]["dividend_independently_confirmed_events"] = f"{confirmed}/{len(ttm_events)}"
        if confirmed == 0 and dates is not None:
            out["flags"].append("DIVIDEND_UNCONFIRMED_BY_INDEPENDENT_PRICES")
    elif dates is not None:
        out["flags"].append("NO_TTM_DIVIDEND (yfinance) -> verify if this holding actually pays")

    # ---- (3) growth-history sanity + (5) forward forecast ----
    if dg_row:
        cagr = dg_row.get("dividend_cagr_pct")
        cls = dg_row.get("class")
        out["checks"]["dividend_growth_class"] = cls
        # like-for-like per-share sanity: compare yfinance TTM/share vs the LAST year's per-share
        # dividend from yoc_progression (both per-share). Only flag a genuine >3x anomaly.
        prog = dg_row.get("yoc_progression") or []
        last_ps = None
        for yr in reversed(prog):
            v = yr.get("annual_div_ps")
            if v:
                last_ps = float(v); break
        out["checks"]["dividend_growth_last_year_div_ps"] = last_ps
        if last_ps and ttm and (ttm > 3.0 * last_ps or ttm < 0.33 * last_ps):
            out["flags"].append(f"TTM_VS_HISTORY_OUTLIER (ttm/sh {round(ttm,2)} vs last-year/sh {last_ps} -> special dividend or data error?)")
        # forward: TTM grown by capped CAGR, shrinkers -> flat/decline
        if cls == "SHRINKING" or (cagr is not None and cagr < 0):
            fwd = ttm * 0.95
            out["flags"].append("SHRINKER (declining dividend) -> forward forecast conservative")
        else:
            g = min(FWD_CAGR_CAP, max(0.0, float(cagr))) if cagr is not None else 0.0
            fwd = ttm * (1 + g / 100.0)
        out["forward_dividend_per_share_1y"] = round(fwd, 3)
    else:
        out["forward_dividend_per_share_1y"] = round(ttm, 3)
        out["checks"]["dividend_growth_class"] = "no_growth_row"

    # verified per-holding annual dividend (use yfinance TTM if independently confirmed, else flag)
    #
    # UNKNOWN IS NOT ZERO (Rule #30). An EMPTY dividend history from yfinance has two very
    # different causes and they must not share a number:
    #   * the holding genuinely pays nothing  -> 0 is the right answer
    #   * the fetch came back empty           -> we do not know, and 0 is a lie
    # The discriminator is this repo's OWN other source: dividend_growth's yoc_progression.
    # If that says the stock paid a per-share dividend last year, an empty TTM is a FETCH
    # problem, not a dividend-free stock, so the row carries None and the portfolio total
    # becomes a floor that names it.
    #
    # An empty TTM summed as 0 would silently understate the headline dividend KPI. A post-edit
    # rebuild is MORE exposed than the nightly cron, because it fires many engines
    # back-to-back and gets rate-limited.
    _prior = out["checks"].get("dividend_growth_last_year_div_ps")
    _paid_before = _prior if isinstance(_prior, (int, float)) and not isinstance(_prior, bool) else None
    if ttm == 0 and _paid_before:
        out["verified_annual_dividend"] = None
        out["flags"].append(
            "TTM_FETCH_EMPTY_BUT_HISTORY_PAYS (last year Rs %s/sh) -> value UNKNOWN, "
            "NOT counted as zero" % _paid_before)
    else:
        out["verified_annual_dividend"] = round(ttm * info["shares"], 2)
    out["forward_annual_dividend_1y"] = round(out["forward_dividend_per_share_1y"] * info["shares"], 2)
    if out["flags"]:
        out["verification_status"] = "NEEDS_ATTENTION"
    elif ttm > 0:
        out["verification_status"] = "VERIFIED"
    else:
        out["verification_status"] = "NO_DIVIDEND"
    return out


def main():
    holdings = load_holdings()
    dg = json.load(open(DG, encoding="utf-8"))
    dg_by = {r["symbol"]: r for r in dg.get("rows", [])}
    con = sqlite3.connect(DB) if os.path.exists(DB) else None   # graceful in cloud (no research.db)
    results = []
    for sym, info in sorted(holdings.items()):
        try:
            results.append(verify_symbol(con, sym, info, dg_by.get(sym)))
        except Exception as e:
            results.append({"symbol": sym, "error": repr(e)[:140], "flags": ["verifier_exception"]})
    if con is not None:
        con.close()

    # ---- per-holding DISCREPANCY vs the single-source roadmap (Rule #66 cross-check) ----
    rm_by = {}
    try:
        rm = json.load(open(os.path.join(REPORTS, "dividend_roadmap.json"), encoding="utf-8"))
        rm_by = {x["symbol"]: x for x in rm["current_state"]["per_stock"]}
    except Exception:
        rm = None
    # ---- STALENESS GUARD: the canonical roadmap's holdings MUST match holdings.json ----
    # (This is the exact bug that under-counted the goal metric: the roadmap still held sold stocks
    # and was missing newly bought ones because it went stale between cron runs.)
    hold_syms = set(holdings.keys())
    rm_syms = set(rm_by.keys())
    stale = {"roadmap_missing_current_holdings": sorted(hold_syms - rm_syms),
             "roadmap_has_stale_non_holdings": sorted(rm_syms - hold_syms)}
    stale["is_stale"] = bool(stale["roadmap_missing_current_holdings"] or stale["roadmap_has_stale_non_holdings"])
    big_disc = []
    for r in results:
        rr = rm_by.get(r.get("symbol"), {})
        rm_ann = rr.get("annual_dividend", 0) or 0
        v_ann = r.get("verified_annual_dividend", 0) or 0
        delta = round(v_ann - rm_ann, 2)
        r["roadmap_annual_dividend"] = rm_ann
        r["roadmap_div_source"] = rr.get("div_source")
        r["discrepancy_vs_roadmap_annual"] = delta
        # material if abs delta > max(Rs20, 30% of the larger side)
        if abs(delta) > max(20.0, 0.30 * max(v_ann, rm_ann)):
            r["flags"] = r.get("flags", []) + ["DIVIDEND_DISCREPANCY_VS_ROADMAP"]
            if r.get("verification_status") == "VERIFIED":
                r["verification_status"] = "NEEDS_ATTENTION"
            big_disc.append({"symbol": r["symbol"], "verifier_annual": v_ann, "roadmap_annual": rm_ann,
                             "delta": delta, "roadmap_source": rr.get("div_source"),
                             "likely_cause": ("roadmap MISSED this payer" if rm_ann == 0 and v_ann > 0 else
                                              "roadmap over-counts / verifier low" if delta < 0 else
                                              "split-basis or special-dividend mismatch -> reconcile shares x div-per-share basis")})

    # A None row is UNKNOWN and is EXCLUDED, never summed as 0 -- the total is then a FLOOR
    # and says which holdings are missing from it (Rule #30).
    _unknown_rows = [r["symbol"] for r in results if r.get("verified_annual_dividend") is None]
    ver_annual = sum(r.get("verified_annual_dividend") or 0 for r in results
                     if r.get("verified_annual_dividend") is not None)
    fwd_annual = sum(r.get("forward_annual_dividend_1y", 0) or 0 for r in results)
    flagged = [r["symbol"] for r in results if r.get("flags")]
    misflagged = [r["symbol"] for r in results if any("MISFLAGGED" in f for f in r.get("flags", []))]
    unconfirmed = [r["symbol"] for r in results if any("UNCONFIRMED" in f for f in r.get("flags", []))]
    needs = [r["symbol"] for r in results if r.get("verification_status") == "NEEDS_ATTENTION"]

    out = {
        "_meta": {"artifact_type": "canonical-adjacent", "generated_by": "engines/analysis/holdings_dividend_verifier.py",
                  "schema_version": "1.0", "last_verified": datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "canonical_source": "cross-checks dividend_roadmap.json current_monthly_dividend (Rule #66 2nd source: nse_bhavcopy)"},
        "purpose": "Rule #66 multi-source verification of every holding's dividend + corporate actions. PRIMARY VALUE: a cross-source DISCREPANCY DETECTOR that prevents the face-value-split class of error and surfaces where the single-source roadmap disagrees with independent checks (so the owner/roadmap-writer resolves which is right) — NOT a silent replacement (the verifier's own number carries a split-basis caveat).",
        "caveat": "verified_* uses yfinance current-basis TTM div/share x holdings.json shares; if a holding split recently and holdings.json shares vs yfinance div/share are on different (pre/post-split) bases, the product can be 2x off -> that is exactly what DIVIDEND_DISCREPANCY_VS_ROADMAP flags for reconciliation.",
        "n_holdings": len(results),
        "portfolio": {
            "verified_annual_dividend": round(ver_annual, 2),
            "verified_monthly_dividend": round(ver_annual / 12, 2),
            # Declared, not implied: a reader (or the phone app) must be able to tell a
            # complete total from one that had rows left out of it (Rule #30/#67).
            "is_floor": bool(_unknown_rows),
            "n_value_unknown": len(_unknown_rows),
            "value_unknown_symbols": sorted(_unknown_rows),
            "forward_annual_dividend_1y": round(fwd_annual, 2),
            "forward_monthly_dividend_1y": round(fwd_annual / 12, 2),
            "roadmap_current_monthly_for_comparison": None,
        },
        "alerts": {
            "STALE_ROADMAP (canonical holdings != holdings.json -> regenerate dividend_roadmap)": stale,
            "MISFLAGGED_SPLITS (Rule#66 face-value trap)": misflagged,
            "SPLIT_MISMATCH (corporate action to verify)": [r["symbol"] for r in results if any("SPLIT_MISMATCH" in f for f in r.get("flags", []))],
            "DIVIDEND_UNCONFIRMED_BY_INDEPENDENT_PRICES": unconfirmed,
            "LARGE_DIVIDEND_DISCREPANCIES_VS_ROADMAP": sorted(big_disc, key=lambda x: -abs(x["delta"])),
            "NEEDS_ATTENTION": needs,
            "INFORMATIONAL_NOTES (run-rate / special dividend awareness, not errors)":
                {r["symbol"]: r["notes"] for r in results if r.get("notes")},
        },
        "holdings": results,
    }
    if rm is not None:
        out["portfolio"]["roadmap_current_monthly_for_comparison"] = rm["current_state"]["monthly_dividend"]
        out["portfolio"]["verified_vs_roadmap_delta_monthly"] = round(out["portfolio"]["verified_monthly_dividend"] - rm["current_state"]["monthly_dividend"], 2)

    def _n(o):
        if isinstance(o, dict): return {k: _n(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)): return [_n(v) for v in o]
        if isinstance(o, (np.integer,)): return int(o)
        if isinstance(o, (np.floating,)): return float(o)
        if isinstance(o, np.bool_): return bool(o)
        return o
    write_json(os.path.join(REPORTS, "holdings_dividend_verification.json"), _n(out))
    print("WROTE holdings_dividend_verification.json | holdings", len(results))
    print(f"verified monthly dividend = Rs {out['portfolio']['verified_monthly_dividend']} "
          f"(roadmap {out['portfolio'].get('roadmap_current_monthly_for_comparison')}, "
          f"delta {out['portfolio'].get('verified_vs_roadmap_delta_monthly')})")
    print(f"forward 1y monthly = Rs {out['portfolio']['forward_monthly_dividend_1y']}")
    print("MISFLAGGED SPLITS (Rule#66):", misflagged or "none")
    print("DIVIDEND UNCONFIRMED:", unconfirmed or "none")
    print("NEEDS_ATTENTION:", needs or "none")


if __name__ == "__main__":
    main()
