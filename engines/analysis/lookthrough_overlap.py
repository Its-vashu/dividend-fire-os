"""
LOOK-THROUGH OVERLAP - is "many mutual funds + many stocks" actually diversified, or one bet
wearing many hats?

Built: 28 Aug 2026.

WHY THIS EXISTS:
  Nothing in this repo ever checked WHAT is inside the fund sleeve, or whether the direct
  equity book duplicates it. Two funds in the same SEBI category are built from largely the
  same investable universe by construction - "many funds" can be a much smaller number of real,
  independent bets. This engine measures that structure. It is not a stock-picker's tool and
  it recommends nothing (Rule #65) - it is a diversification-honesty check.

THE FREE-DATA REALITY, ESTABLISHED BEFORE WRITING A LINE OF THIS FILE (Rule #1):
  * AMFI/mfapi.in publish NAV only. Probed directly against api.mfapi.in/mf/<scheme code>: the
    response is `{meta:{fund_house,scheme_type,scheme_category,scheme_code,scheme_name,
    isin_growth,isin_div_reinvestment}, data:[{date,nav}]}` - ZERO holdings fields. SEBI's
    monthly/half-yearly portfolio disclosure mandate is published PER-AMC, not aggregated
    anywhere machine-readable for free. So a fund's actual stock-level holdings are NOT
    obtainable here. Fund-to-fund overlap within a category is therefore computed as a
    PROXY (NAV return correlation) - never presented as a holdings-overlap percentage.
  * Index constituents ARE free and machine-readable: NSE publishes CSVs at
    niftyindices.com/IndexConstituent/<file>.csv (mirrored at
    nsearchives.nseindia.com/content/indices/<file>.csv) with columns
    "Company Name,Industry,Symbol,Series,ISIN Code" - verified directly (both hosts, byte-
    identical, no auth). This makes TWO things REAL rather than proxied:
      1. An index fund's overlap with the direct-equity book (constituents ARE the holdings,
         modulo minor cash drag / sampling - disclosed, not hidden).
      2. Which official market-cap tier (Nifty 50 / Next 50 / Midcap 150 / Smallcap 250 /
         Nifty 500 / Microcap 250) every DIRECT stock belongs to, from NSE's own membership
         list - no hand-maintained sector map, no guessing.

THREE SECTIONS, TWO DIFFERENT TRUST LEVELS (never presented as the same thing):
  REAL (from official membership lists):
    - category_concentration     which SEBI category each fund sits in, and whether two
                                  funds share one category (same-category funds are NOT
                                  two independent bets, regardless of what the correlation
                                  proxy says)
    - index_fund_overlap         exact stock intersection between an index fund and the
                                  direct-equity book
    - direct_equity_tier_exposure exact NSE tier membership of every direct holding
  PROXY, loudly labelled (from NAV return correlation - never holdings):
    - fund_pair_correlation      Pearson correlation of daily NAV returns between two
                                  funds in the SAME category. This is a proxy for
                                  "do these two funds tend to move together", NOT a
                                  measurement of shared holdings. Same-category funds
                                  share market-factor exposure almost by construction, so
                                  a HIGH correlation is EXPECTED even with disjoint stock
                                  picks - it is not evidence of overlap on its own. It
                                  CANNOT see: different stocks within the same sector,
                                  identical holdings at different weights, or a recent
                                  change to either fund's book. No overlap-percentage or
                                  "HIGH/LOW" verdict is derived from it - the number is
                                  shown with this disclaimer attached, nothing more.

WHERE DATA IS MISSING, THE ANSWER IS "UNKNOWN" (Rule #1/#30):
  A fund with no scheme_code has no NAV history and no
  known category - it is listed under "UNKNOWN CATEGORY" and excluded from correlation,
  never silently dropped and never guessed at.

RULE #66 (broker/official is authority): direct-equity VALUES are read from
outputs/reports/portfolio_risk.json (already live-priced, do not refetch); direct-equity
POSITIONS (share counts) are read from holdings.json via shared.holdings_store.as_holdings.
MF sleeve values read assets.json via shared.assets_store - never overwritten here.

NO WRITE ACCESS to holdings.json / assets.json - read-only.

Run:  python -m engines.analysis.lookthrough_overlap
"""
from __future__ import annotations

import csv
import io
import math
import os
import sys
from datetime import date, datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.http_fetch import get_text

RISK_FILE = str(output_path("portfolio_risk.json", "reports"))
NAV_CACHE_DIR = os.path.join(_ROOT, "outputs", "cache", "mf_nav_history")
OUTPUT_FILE = str(output_path("lookthrough_overlap.json", "reports"))

# --- correlation window + minimum sample -------------------------------------------
CORR_WINDOW_SESSIONS = 252 * 3      # up to 3y of daily returns feeds the proxy
CORR_MIN_POINTS = 60                # below this a correlation number is noise

# --- NSE index constituent sources (verified free, no auth, 27-Aug-2026) -----------
# Both hosts served byte-identical CSVs when probed directly; the mirror is kept as a
# fallback because niftyindices.com is the canonical publisher and nsearchives.nseindia.com
# is NSE's own archive host - either going down independently is plausible.
INDEX_FILES = {
    "NIFTY_50": "ind_nifty50list.csv",
    "NIFTY_NEXT_50": "ind_niftynext50list.csv",
    "NIFTY_MIDCAP_150": "ind_niftymidcap150list.csv",
    "NIFTY_SMALLCAP_250": "ind_niftysmallcap250list.csv",
    "NIFTY_500": "ind_nifty500list.csv",
    "NIFTY_MICROCAP_250": "ind_niftymicrocap250_list.csv",
}
# Precedence for a stock's PRIMARY tier when it appears in more than one list at once
# (Next 50 is NOT a subset of Nifty 50, but every narrower cap-tier list is a subset of
# Nifty 500 - so 500 must lose to any narrower match, and MICROCAP_250 is checked before
# falling through to "in 500 only").
TIER_PRECEDENCE = ["NIFTY_50", "NIFTY_NEXT_50", "NIFTY_MIDCAP_150", "NIFTY_SMALLCAP_250",
                   "NIFTY_MICROCAP_250", "NIFTY_500"]

PROXY_LABEL = (
    "PROXY, not a holdings measurement: Pearson correlation of daily NAV returns. "
    "Same-category funds share market-factor exposure almost by construction, so a HIGH "
    "number here is EXPECTED even when the two funds hold completely different stocks - "
    "it is not evidence of shared holdings on its own. It cannot see differing stock "
    "picks within the same sector, identical holdings at different weights, or a recent "
    "change to either fund's portfolio. No holdings-overlap percentage is derived from it."
)
FRAMING = (
    "STRUCTURE MEASUREMENT ONLY (Rule #65). This shows how independent your funds "
    "and stocks actually are from each other - no trade action of any kind is implied "
    "by any number here. AMFI/mfapi publish NAV only, never portfolio holdings, so "
    "fund-to-fund overlap within a category can only be a labelled PROXY (return "
    "correlation), never a real holdings percentage. Index-fund overlap and "
    "direct-stock tier membership ARE real, sourced from NSE's own official "
    "constituent lists."
)


# ============================================================== pure: category
def category_key(raw) -> str:
    """AMFI emits the SAME SEBI category under both 'Equity Scheme -' and 'Equity Schemes -'
    (the plural/singular split first documented in mf_rot_monitor.py's normalise_category,
    reproduced here so this file has no import dependency on mf_rot_monitor). Minimal on
    purpose - only folds what actually needs folding."""
    s = (raw or "").strip()
    if not s:
        return "UNKNOWN"
    s = " ".join(s.split())
    s = s.replace("Schemes -", "Scheme -").replace("Schemes-", "Scheme -")
    return s


def category_label(key: str) -> str:
    return "UNKNOWN CATEGORY" if key == "UNKNOWN" else key


# ============================================================== pure: fund value
def merge_mf_valuation(mf_rows: list, valuation: dict) -> list:
    """Attach shared.assets_store.mf_valuation()'s per-row _value/_value_basis onto
    mf_rows, keyed by 'key'.

    Values come from shared.assets_store.mf_valuation(), which falls back honestly when units
    are missing and says so (basis: units_x_nav | broker_current | unknown) with an
    is_floor/unknown_funds disclosure. Per Rule #67, this reads that canonical helper instead
    of keeping a second, locally derived copy of the same logic.

    A row with no matching entry in `valuation` (mismatched key) gets _value=None,
    _value_basis='unknown' - never silently 0 (Rule #30).
    """
    by_key = {r.get("key"): r for r in (valuation or {}).get("rows") or []}
    out = []
    for m in mf_rows:
        vr = by_key.get(m.get("key"))
        out.append({**m, "_value": (vr or {}).get("value"),
                   "_value_basis": (vr or {}).get("basis") or "unknown"})
    return out


# ============================================================== pure: category concentration
def category_concentration(mf_rows: list) -> dict:
    """Group the MF sleeve by SEBI category. Flags any REAL category held by 2+ funds -
    those are NOT independent bets regardless of what their correlation proxy later says.

    A fund with an UNKNOWN category gets its OWN singleton bucket, never merged with any
    other unknown-category fund. Grouping two funds we simply have no category for and
    then flagging "these share a category" would assert a fact we do not have - UNKNOWN
    is the opposite of "known to be the same", so it must never trigger the same-category
    concentration warning (Rule #1: never fabricate a shared identity from an absence).

    Reads `_value`/`_value_basis` already attached by merge_mf_valuation() - the canonical
    per-row valuation from shared.assets_store.mf_valuation() (Rule #67).
    """
    buckets: dict = {}
    gaps = []
    total = 0.0
    unk_i = 0
    for m in (mf_rows or []):
        raw_cat = m.get("_category_raw")
        key = category_key(raw_cat)
        val, src = m.get("_value"), m.get("_value_basis") or "unknown"
        if val is None:
            gaps.append(f"{m.get('name') or m.get('key')}: no usable value "
                        f"(units, nav and broker-current value all missing/zero)")
            val = 0.0
        if key == "UNKNOWN":
            reason = ("no scheme_code on record" if not m.get("scheme_code") else
                      "no cached NAV/category data locally for this scheme_code")
            gaps.append(f"{m.get('name') or m.get('key')}: category unknown ({reason})")
            unk_i += 1
            key = f"UNKNOWN::{unk_i}"          # own bucket - never merged with another unknown
        b = buckets.setdefault(key, {"category_key": key,
                                     "category_label": category_label(key.split("::")[0]),
                                     "funds": [], "total_value": 0.0})
        b["funds"].append({"key": m.get("key"), "name": m.get("name"), "value": val,
                           "value_source": src})
        b["total_value"] = round(b["total_value"] + val, 2)
        total += val
    total = round(total, 2)
    out = []
    for b in buckets.values():
        b["fund_count"] = len(b["funds"])
        b["is_multi_fund"] = b["fund_count"] > 1
        b["pct_of_mf_sleeve"] = round(b["total_value"] / total * 100, 1) if total > 0 else 0.0
        if b["is_multi_fund"]:
            names = ", ".join(f["name"] for f in b["funds"])
            b["concentration_note"] = (
                f"{b['fund_count']} funds share ONE SEBI category ({b['category_label']}): "
                f"{names} - built from largely the same investable universe by "
                f"construction, so this is closer to one bet than {b['fund_count']}.")
        out.append(b)
    out.sort(key=lambda b: -b["total_value"])
    return {"by_category": out, "total_mf_value": total, "data_gaps": gaps}


# ============================================================== pure: returns + correlation
def daily_returns(series: dict) -> dict:
    """{date: pct_return} from a {'dates':[...], 'navs':[...]} series. A pair spanning a
    missing/non-positive NAV on either side is skipped rather than interpolated - a gap
    stays a gap (mirrors mf_rot_monitor's nav_asof discipline)."""
    dates = series.get("dates") or []
    navs = series.get("navs") or []
    out = {}
    prev = None
    for d, v in zip(dates, navs):
        try:
            v = float(v) if v is not None else None
        except (TypeError, ValueError):
            v = None
        if v is not None and v > 0:
            if prev is not None and prev[1] > 0:
                out[d] = round((v - prev[1]) / prev[1], 8)
            prev = (d, v)
        else:
            prev = None            # a gap breaks the pair, does not carry forward
    return out


def align_series(a: dict, b: dict):
    """Shared dates only, in sorted order -> (xs, ys, dates)."""
    shared = sorted(set(a) & set(b))
    return [a[d] for d in shared], [b[d] for d in shared], shared


def pearson_correlation(xs: list, ys: list):
    """Standard Pearson r. None below 3 points or when either series has zero variance
    (a flat/constant series has no correlation to measure, not a correlation of 0)."""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = sum((x - mx) ** 2 for x in xs)
    sy = sum((y - my) ** 2 for y in ys)
    if sx <= 0 or sy <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    r = cov / math.sqrt(sx * sy)
    return round(max(-1.0, min(1.0, r)), 4)


def correlation_proxy(series_a: dict, series_b: dict, min_points: int = CORR_MIN_POINTS,
                      window: int = CORR_WINDOW_SESSIONS) -> dict:
    """PROXY block for one fund pair. Always carries is_proxy=True + PROXY_LABEL so no
    caller can accidentally present this as a holdings measurement."""
    ra = daily_returns(series_a)
    rb = daily_returns(series_b)
    if window:
        # keep only the most recent `window` sessions of each side before aligning, so a
        # fund with far more history than its peer doesn't get an unfairly long overlap
        da = sorted(ra)[-window:]
        db = sorted(rb)[-window:]
        ra = {d: ra[d] for d in da}
        rb = {d: rb[d] for d in db}
    xs, ys, dates = align_series(ra, rb)
    out = {"is_proxy": True, "proxy_label": PROXY_LABEL, "data_points": len(dates)}
    if len(dates) < min_points:
        out.update(correlation=None, r_squared=None, start_date=None, end_date=None,
                   reason=f"insufficient overlapping history ({len(dates)} sessions, "
                          f"need {min_points})")
        return out
    r = pearson_correlation(xs, ys)
    out.update(correlation=r, r_squared=(round(r * r, 4) if r is not None else None),
              start_date=dates[0], end_date=dates[-1],
              reason=None if r is not None else "one series had zero variance in this window")
    return out


# ============================================================== pure: index-fund overlap
def index_fund_overlap(fund_key: str, index_name: str, direct_positions: dict,
                       constituents) -> dict:
    """REAL overlap (not a proxy) between an index fund's tracked index and the direct
    equity book - constituents ARE (modulo minor cash drag/sampling) the fund's holdings."""
    if not constituents:
        return {"fund_key": fund_key, "index_name": index_name, "is_proxy": False,
                "status": "UNKNOWN", "overlap_count": None, "overlapping_symbols": [],
                "overlap_value": None,
                "reason": "index constituent list unavailable (could not fetch/parse)"}
    overlap = sorted(sym for sym in direct_positions if sym in constituents)
    value = round(sum(direct_positions[s] for s in overlap), 2)
    return {"fund_key": fund_key, "index_name": index_name, "is_proxy": False,
            "status": "OK", "overlap_count": len(overlap), "overlapping_symbols": overlap,
            "overlap_value": value,
            "note": ("Constituents ARE the fund's target holdings for a passive index "
                     "fund, modulo minor cash drag/sampling around rebalances - this is "
                     "a real overlap, not a proxy.")}


# ============================================================== pure: direct-equity tiers
def classify_tier(symbol: str, membership) -> tuple:
    """(primary_tier, all_tiers_containing_this_symbol). Precedence order breaks ties when
    a stock legitimately sits in more than one list at once (e.g. every narrower cap-tier
    list is also inside NIFTY_500)."""
    if not membership:
        return "UNKNOWN", []
    present = [t for t in TIER_PRECEDENCE if symbol in (membership.get(t) or set())]
    if not present:
        return "UNCLASSIFIED", []
    # report ALL memberships in a stable, precedence order, primary = first
    return present[0], present


def direct_equity_tier_exposure(positions: dict, membership) -> dict:
    """Groups direct-equity rupee value by OFFICIAL NSE tier membership. Real data, not a
    proxy - a stock is either on the list or it is not."""
    if not membership:
        return {"by_tier": [], "unclassified": sorted(positions), "status": "UNKNOWN",
                "reason": "index constituent lists unavailable"}
    buckets: dict = {}
    unclassified = []
    for sym, val in positions.items():
        tier, _all = classify_tier(sym, membership)
        if tier in ("UNKNOWN", "UNCLASSIFIED"):
            unclassified.append(sym)
            continue
        b = buckets.setdefault(tier, {"tier": tier, "symbols": [], "value": 0.0})
        b["symbols"].append(sym)
        b["value"] = round(b["value"] + val, 2)
    total = round(sum(v for v in positions.values() if v), 2)
    out = []
    for t in TIER_PRECEDENCE:
        if t in buckets:
            b = buckets[t]
            b["symbols"].sort()
            b["pct_of_direct_equity"] = round(b["value"] / total * 100, 1) if total > 0 else 0.0
            out.append(b)
    return {"by_tier": out, "unclassified": sorted(unclassified), "status": "OK",
            "total_direct_equity_value": total}


# ============================================================== pure: constituent CSV
def parse_constituent_csv(text) -> set:
    """NSE constituent CSV -> {symbols}. Header is 'Company Name,Industry,Symbol,Series,
    ISIN Code' (verified live, 27-Aug-2026). Returns empty set on any malformed input -
    never partial/guessed data."""
    if not text or not isinstance(text, str):
        return set()
    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "Symbol" not in reader.fieldnames:
            return set()
        return {row["Symbol"].strip() for row in reader
               if row.get("Symbol") and row["Symbol"].strip()}
    except Exception:
        return set()


# ============================================================== impure: fetch
def fetch_index_constituents(tier_key: str) -> set:
    """One tier's constituent set, or empty set on total failure (never raises). Tries the
    canonical publisher first, then NSE's own archive host as a fallback - both were
    verified byte-identical when probed directly."""
    fname = INDEX_FILES.get(tier_key)
    if not fname:
        return set()
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) portfoliosync/1.0"}
    for base in ("https://niftyindices.com/IndexConstituent/{}",
                 "https://nsearchives.nseindia.com/content/indices/{}"):
        text = get_text(base.format(fname), timeout=20, retries=1, headers=ua)
        syms = parse_constituent_csv(text)
        if syms:
            return syms
    return set()


def fetch_all_tier_membership() -> dict:
    return {t: fetch_index_constituents(t) for t in INDEX_FILES}


def _load_nav_series(scheme_code) -> dict:
    if not scheme_code:
        return {}
    p = os.path.join(NAV_CACHE_DIR, f"{scheme_code}.json")
    if not os.path.exists(p):
        return {}
    try:
        import json
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("dates") and d.get("navs"):
            return {"dates": d["dates"], "navs": d["navs"]}
    except Exception:
        pass
    return {}


def _load_assets():
    from shared import assets_store as a
    return a.load()


def _load_direct_positions():
    """{SYMBOL: current_value} from the already-live-priced portfolio_risk.json, falling
    back to holdings.json share counts (value None) if that artifact is stale/missing -
    Rule #67: read the artifact, do not refetch prices here."""
    import json
    if os.path.exists(RISK_FILE):
        try:
            with open(RISK_FILE, encoding="utf-8") as f:
                d = json.load(f)
            rows = ((d.get("metrics") or {}).get("holdings")) or []
            if rows:
                return ({r["symbol"]: float(r.get("current_value") or 0.0) for r in rows
                        if r.get("symbol")},
                       d.get("timestamp"))
        except Exception:
            pass
    from shared import holdings_store as hs
    rows = hs.as_holdings()
    return ({r["symbol"]: 0.0 for r in rows}, None)   # value unknown, still worth listing


def _index_fund_targets(mf_rows):
    """Which held funds are index funds, and which NSE tier key they track (only what we
    can identify from the fund name - never guessed for a fund whose name is ambiguous)."""
    out = []
    for m in mf_rows:
        name = (m.get("name") or "").lower()
        if "index" not in name and "nifty next 50" not in name:
            continue
        if "next 50" in name or "next50" in name:
            out.append((m.get("key"), "Nifty Next 50", "NIFTY_NEXT_50"))
        elif "nifty 50" in name or "nifty50" in name:
            out.append((m.get("key"), "Nifty 50", "NIFTY_50"))
        # other index trackers (Sensex, sectoral) are not in TIER_PRECEDENCE's free-CSV
        # set fetched here - left out rather than guessed at.
    return out


# ============================================================== assembly
def assemble(mf_rows, direct_positions, nav_history_by_code, index_constituents_by_fund,
            tier_membership, today=None) -> dict:
    """PURE CORE - everything computable from already-fetched inputs. Network/disk IO is
    entirely in build(); this is what the tests drive.

    mf_rows                    : assets.json 'mf' rows, each carrying '_category_raw'
    direct_positions           : {SYMBOL: current_value}
    nav_history_by_code        : {scheme_code: {'dates':[...], 'navs':[...]}}
    index_constituents_by_fund : {mf_key: {'index': name, 'symbols': {..}}}
    tier_membership             : {TIER_KEY: {symbols}} or None/empty if unfetchable
    """
    today = today or date.today().isoformat()
    gaps = []

    cat = category_concentration(mf_rows)
    gaps += cat["data_gaps"]

    # fund-pair correlation: every SAME-category pair that both have usable NAV history
    pairs_out = []
    by_cat: dict = {}
    for m in mf_rows:
        code = m.get("scheme_code")
        if code and nav_history_by_code.get(str(code)):
            by_cat.setdefault(category_key(m.get("_category_raw")), []).append(m)
    if not any(nav_history_by_code.values()):
        gaps.append("no NAV history available - fund-to-fund correlation proxy skipped")
    for key, funds in by_cat.items():
        for i in range(len(funds)):
            for j in range(i + 1, len(funds)):
                a, b = funds[i], funds[j]
                sa = nav_history_by_code.get(str(a.get("scheme_code"))) or {}
                sb = nav_history_by_code.get(str(b.get("scheme_code"))) or {}
                r = correlation_proxy(sa, sb)
                pairs_out.append({"fund_a": a.get("key"), "fund_b": b.get("key"),
                                  "fund_a_name": a.get("name"), "fund_b_name": b.get("name"),
                                  "category": category_label(key), **r})

    # index-fund overlap (real)
    idx_out = []
    if not index_constituents_by_fund:
        gaps.append("index constituent lists unavailable - index-fund overlap skipped")
    for m in mf_rows:
        key = m.get("key")
        if key in (index_constituents_by_fund or {}):
            entry = index_constituents_by_fund[key]
            idx_out.append(index_fund_overlap(key, entry.get("index"), direct_positions,
                                              entry.get("symbols")))

    # direct-equity tier exposure (real)
    tier_out = direct_equity_tier_exposure(direct_positions, tier_membership)
    if tier_out["status"] == "UNKNOWN":
        gaps.append("NSE index constituent lists unavailable - direct-equity tier "
                    "classification skipped")

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/analysis/lookthrough_overlap.py",
                          canonical_source="outputs/reports/portfolio_risk.json")
    except Exception:
        meta = {"artifact_type": "derived",
                "generated_by": "engines/analysis/lookthrough_overlap.py",
                "schema_version": "1.0",
                "canonical_source": "outputs/reports/portfolio_risk.json"}

    return {
        "generated": today,
        "framing": FRAMING,
        "category_concentration": cat,
        "fund_pair_correlation": pairs_out,
        "index_fund_overlap": idx_out,
        "direct_equity_tier_exposure": tier_out,
        "data_gaps": gaps,
        "known_limitations": [
            "Actively-managed fund holdings are NOT available free or machine-readable - AMFI/mfapi "
            "publish NAV only. fund_pair_correlation is a labelled PROXY (NAV return "
            "correlation), never a holdings-overlap measurement.",
            "Same-category correlation is inflated by shared market-factor exposure almost "
            "by construction - a high number does not by itself mean similar stock picks, "
            "and a low number does not rule out heavy overlap in a volatile sub-period.",
            "Index-fund overlap and direct-equity tier exposure ARE real (official NSE "
            "constituent lists), but constituents can differ slightly from a fund's actual "
            "book around index rebalances or due to cash drag.",
            "A fund with no scheme_code on record has no "
            "known category and is excluded from correlation - reported as a gap, not "
            "guessed at.",
            "Sectoral/thematic index-tracking funds outside the six broad NSE cap-tier "
            "lists fetched here (Sensex trackers, sectoral index funds) are not classified.",
        ],
        "_meta": meta,
    }


# ============================================================== orchestration
def build(write=True, fetch_index_data=True) -> dict:
    assets = _load_assets()
    mf_rows = []
    for m in assets.get("mf", []):
        code = m.get("scheme_code")
        cat_raw = None
        if code:
            series_path = os.path.join(NAV_CACHE_DIR, f"{code}.json")
            if os.path.exists(series_path):
                try:
                    import json
                    with open(series_path, encoding="utf-8") as f:
                        cat_raw = (json.load(f).get("meta") or {}).get("scheme_category")
                except Exception:
                    cat_raw = None
        mf_rows.append({**m, "_category_raw": cat_raw})

    from shared.assets_store import mf_valuation
    valuation = mf_valuation(assets)
    mf_rows = merge_mf_valuation(mf_rows, valuation)

    direct_positions, risk_ts = _load_direct_positions()

    nav_history = {}
    for m in mf_rows:
        code = m.get("scheme_code")
        if code:
            s = _load_nav_series(str(code))
            if s:
                nav_history[str(code)] = s

    index_targets = _index_fund_targets(mf_rows)
    tier_membership = fetch_all_tier_membership() if fetch_index_data else {}
    tier_membership = tier_membership if any(tier_membership.values()) else None

    index_constituents_by_fund = {}
    for key, index_name, tier_key in index_targets:
        syms = (tier_membership or {}).get(tier_key)
        index_constituents_by_fund[key] = {"index": index_name, "symbols": syms}

    out = assemble(mf_rows, direct_positions, nav_history, index_constituents_by_fund,
                   tier_membership)
    out["basis"] = {
        "mf_source": "assets.json (shared.assets_store.mf_valuation, canonical - Rule #67)",
        "mf_value_is_floor": valuation["is_floor"],
        "mf_unknown_funds": valuation["unknown_funds"],
        "direct_equity_source": ("outputs/reports/portfolio_risk.json"
                                 if risk_ts else "holdings.json (portfolio_risk.json "
                                                  "unavailable, values unpriced)"),
        "direct_equity_source_generated": risk_ts,
        "nav_history_source": "outputs/cache/mf_nav_history/*.json (local cache)",
        "index_constituent_source": "niftyindices.com / nsearchives.nseindia.com",
        "currency": "INR",
    }
    if valuation["is_floor"]:
        out["data_gaps"].insert(0, f"MF sleeve total is a FLOOR (Rule #30): "
                                   f"{valuation['n_unknown']} fund(s) could not be valued - "
                                   f"{', '.join(valuation['unknown_funds'])}")
    if write:
        write_json(OUTPUT_FILE, out)
    return out


def _print(d):
    print("=" * 78)
    print("LOOK-THROUGH OVERLAP - is your diversification real?")
    print("=" * 78)
    print(f"  {d['framing']}")
    cat = d["category_concentration"]
    print(f"\n  MF sleeve: Rs {cat['total_mf_value']:.2f} across "
          f"{sum(c['fund_count'] for c in cat['by_category'])} funds, "
          f"{len(cat['by_category'])} distinct categories")
    for c in cat["by_category"]:
        flag = "  <== SAME CATEGORY, NOT INDEPENDENT BETS" if c["is_multi_fund"] else ""
        print(f"    {c['category_label']:<32} Rs {c['total_value']:>10.2f} "
              f"({c['pct_of_mf_sleeve']:>5.1f}%)  {c['fund_count']} fund(s){flag}")
        for f in c["funds"]:
            print(f"        - {f['name']:<28} Rs {f['value']:>10.2f} [{f['value_source']}]")
    if d["fund_pair_correlation"]:
        print(f"\n  Fund-pair correlation (PROXY, see disclaimer - NOT holdings overlap):")
        for p in d["fund_pair_correlation"]:
            if p["correlation"] is None:
                print(f"    {p['fund_a_name']} vs {p['fund_b_name']}: "
                      f"n/a ({p.get('reason')})")
            else:
                print(f"    {p['fund_a_name']} vs {p['fund_b_name']} [{p['category']}]: "
                      f"r={p['correlation']:+.2f} (R^2={p['r_squared']:.2f}, "
                      f"{p['data_points']}d, {p['start_date']}..{p['end_date']})")
    if d["index_fund_overlap"]:
        print(f"\n  Index-fund overlap (REAL, official constituents):")
        for i in d["index_fund_overlap"]:
            if i["status"] == "UNKNOWN":
                print(f"    {i['fund_key']}: UNKNOWN ({i['reason']})")
            else:
                print(f"    {i['fund_key']} tracks {i['index_name']}: "
                      f"{i['overlap_count']} direct stock(s) overlap "
                      f"(Rs {i['overlap_value']:.2f}) -> {', '.join(i['overlapping_symbols']) or '(none)'}")
    tier = d["direct_equity_tier_exposure"]
    print(f"\n  Direct-equity tier exposure (REAL, NSE membership):")
    if tier["status"] == "UNKNOWN":
        print(f"    UNKNOWN - {tier['reason']}")
    else:
        for t in tier["by_tier"]:
            print(f"    {t['tier']:<20} Rs {t['value']:>10.2f} ({t['pct_of_direct_equity']:>5.1f}%)  "
                  f"{', '.join(t['symbols'])}")
        if tier["unclassified"]:
            print(f"    UNCLASSIFIED: {', '.join(tier['unclassified'])}")
    if d["data_gaps"]:
        print(f"\n  Data gaps ({len(d['data_gaps'])}):")
        for g in d["data_gaps"]:
            print(f"    - {g}")
    print(f"\nSaved to {OUTPUT_FILE}")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    _print(build(write=True))


if __name__ == "__main__":
    main()
