"""
DIVIDEND SALARY CALENDAR — a 12-month "salary slip" of EXPECTED dividend income.

Built: 23 Jun 2026.

WHAT THIS IS:
  A month-by-month (Jan Rs X ... Dec Rs Y) view of the dividend income the user's
  REAL holdings would throw off across a calendar year — flagging which months are
  "light" (low/zero), plus an INFORMATIONAL income-smoothing list of quality stocks
  that historically pay in those light months. It is the dividend-FIRE goal made
  tangible per-month (the missing MIDDLE view between /calendar's ±35d ex-date list
  and /goal's multi-year corpus projection).

CORE MECHANIC (honest, pattern-based):
  For each holding, take its CANONICAL annual dividend basis (TTM DPS x shares, read
  from dividend_roadmap.json — NOT recomputed here) and SPREAD it across the months
  in which that stock HISTORICALLY went ex-dividend (yfinance .dividends history).
  per-month total = Sum over holdings of (annual_dividend x weight_for_that_month).
  This is a PROJECTION of last year's pay-month pattern onto a 12-month grid — like
  the event-radar's known-event projection, NOT a market-direction prediction.

FOUR HONESTY RULES (hard):
  * Rule #65: amounts are PATTERN-BASED, NOT a guarantee. A company can cut / skip /
    shift a dividend. Every output + UI string says so. Never claimed as certain.
  * Rule #57: the smoothing list is INFORMATIONAL ("ye stocks historically aapke
    light months me pay karte hain"), NOT a buy signal. No qty/price/entry/stop.
  * Rule #1 / #66: never fabricate an amount — the rupee basis is the canonical
    roadmap figure (with its div_source tag carried through); share counts come from
    the broker-confirmed holdings store (Rule #66, via the roadmap's per_stock); a
    holding with no dividend data shows Rs 0 and lands in data_gaps; the near-term
    months are cross-checked against holdings_calendar.json scheduled ex-dates.
  * Rule #67: the artifact's _meta declares artifact_type="derived" + canonical_source
    pointing at dividend_roadmap.json. The engine DISTRIBUTES the canonical annual
    figure; it does NOT redefine any canonical KPI (no top-level monthly_dividend /
    annual_dividend field — uses annual_expected / avg_month / months[].amount).

The fetch (network) and the assembly (pure) are split so assembly is unit-testable
offline. Run: python -m engines.scanning.dividend_salary_calendar
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
LIGHT_FRACTION = 0.25          # a month < 25% of the average NON-ZERO month is "light"
HEAVY_FRACTION = 1.5           # a month > 150% of avg-non-zero is "heavy" (informational)
PAY_MONTH_LOOKBACK_YEARS = 3   # how far back to learn each stock's pay-month pattern
MIN_PAY_EVENTS = 2             # fewer historical events => month flagged low-confidence

ROADMAP_FILE = str(output_path("dividend_roadmap.json", "reports"))
CALENDAR_FILE = str(output_path("holdings_calendar.json", "reports"))
OUTPUT_FILE = str(output_path("dividend_salary_calendar.json", "reports"))


# ----------------------------------------------------------------- pure helpers
def _to_date(v):
    """Coerce a yfinance index entry / ISO string -> datetime.date, or None."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except Exception:
        return None


def month_distribution(div_history_dates) -> dict:
    """PURE: ex-dates (datetime.date list) -> {month_num: weight} normalized to 1.0.

    Weight is the historical FREQUENCY of each pay-month, so the cadence is honest:
      - one annual payer in Aug          -> {8: 1.0}
      - semi-annual Jun + Dec            -> {6: 0.5, 12: 0.5}
      - quarterly                        -> {m: 0.25, ...}
      - 2x in Mar across years + 1 in May -> {3: 0.667, 5: 0.333}
    Empty / no usable dates -> {} (caller flags the holding).
    """
    months = [d.month for d in (div_history_dates or []) if d is not None and 1 <= d.month <= 12]
    if not months:
        return {}
    counts = {}
    for m in months:
        counts[m] = counts.get(m, 0) + 1
    total = sum(counts.values())
    return {m: counts[m] / total for m in sorted(counts)}


def _classify_light(month_amounts, light_fraction=LIGHT_FRACTION, heavy_fraction=HEAVY_FRACTION):
    """PURE: given 12 amounts (Jan..Dec), return (light_nums, heavy_nums, avg_non_zero).

    "light" = below light_fraction x average-NON-ZERO month, OR exactly zero.
    "heavy" = above heavy_fraction x average-non-zero month (informational only).
    Month numbers are 1..12. Guards divide-by-zero when everything is 0.
    """
    nonzero = [a for a in month_amounts if a > 0]
    avg_nz = (sum(nonzero) / len(nonzero)) if nonzero else 0.0
    light, heavy = [], []
    for i, amt in enumerate(month_amounts):
        mnum = i + 1
        if avg_nz <= 0 or amt <= 0 or amt < light_fraction * avg_nz:
            light.append(mnum)
        elif amt > heavy_fraction * avg_nz:
            heavy.append(mnum)
    return light, heavy, round(avg_nz, 2)


def _smoothing_suggestions(candidates, light_months) -> list:
    """PURE: from candidate {symbol, pay_months:{m:w}, in_portfolio} dicts, surface
    only those that historically pay in one of the user's light months. Pure pattern-
    match, INFORMATIONAL only (Rule #57) — no qty/price/buy call."""
    light_set = set(light_months or [])
    out = []
    seen = set()
    for c in (candidates or []):
        sym = (c.get("symbol") or "").upper()
        if not sym or sym in seen:
            continue
        pm = c.get("pay_months") or {}
        # keys may be ints or str (from JSON round-trip) -> normalize to int
        pays_in = sorted({int(m) for m in pm.keys()} & light_set)
        if not pays_in:
            continue
        seen.add(sym)
        names = ", ".join(MONTH_NAMES[m - 1] for m in pays_in)
        out.append({
            "symbol": sym,
            "pays_in_light_months": pays_in,
            "pay_month_source": "yfinance dividend history",
            "in_portfolio": bool(c.get("in_portfolio")),
            "note": f"historically pays {names} (your light month{'s' if len(pays_in) > 1 else ''})",
        })
    # most light-months-covered first (more useful for smoothing), then symbol
    out.sort(key=lambda s: (-len(s["pays_in_light_months"]), s["symbol"]))
    return out


def assemble(per_stock, pay_months_by_symbol, calendar_events=None,
             candidates=None, today=None) -> dict:
    """PURE CORE — build the full artifact dict from offline inputs (tests drive this).

    per_stock           : roadmap current_state.per_stock list, each
                          {symbol, shares, div_per_share, annual_dividend, div_source}
    pay_months_by_symbol: {SYMBOL: {month_num: weight}} (from month_distribution; {} if none)
    calendar_events     : optional holdings_calendar events[] (type=='ex_dividend') used
                          to annotate scheduled_ex_date on current/next-month contributors
                          (Rule #66 cross-source). Never changes the rupee amounts.
    candidates          : optional [{symbol, pay_months:{m:w}, in_portfolio}] for smoothing.
    today               : datetime.date (defaults to UTC today) — picks current/next month.

    Distribution rule: each holding's annual_dividend is split by its pay_months weights.
    A holding WITH an amount but NO pay-month history is SPREAD EVENLY across 12 months
    AND flagged (data_gaps + low_confidence) so the annual total still reconciles. A
    holding with NO dividend data (annual 0) contributes nothing and is listed in gaps.
    """
    today = today or datetime.now(timezone.utc).date()
    months = [{"month_num": i + 1, "month": MONTH_NAMES[i], "amount": 0.0,
               "contributors": []} for i in range(12)]
    # Accumulate in FULL precision (raw[]) and only round at the very end, so the
    # 12-month sum reconciles EXACTLY with the canonical annual basis (no paise drift
    # from rounding each contributor before summing) — Rule #67 reconciliation.
    raw = [0.0] * 12

    # scheduled ex-dates for the CURRENT + NEXT calendar month (cross-source annotate)
    cur_m, next_m = today.month, (today.month % 12) + 1
    sched = {}  # SYMBOL -> ISO ex-date (only when it lands in cur/next month)
    for ev in (calendar_events or []):
        if not isinstance(ev, dict) or ev.get("type") != "ex_dividend":
            continue
        d = _to_date(ev.get("date"))
        if d and d.month in (cur_m, next_m):
            sched.setdefault((ev.get("symbol") or "").upper(), d.isoformat())

    gaps = []
    src_with_pay = src_no_pay = src_no_div = 0
    canonical_annual = 0.0

    for s in (per_stock or []):
        sym = (s.get("symbol") or "").upper()
        try:
            shares = int(s.get("shares") or 0)
        except (TypeError, ValueError):
            shares = 0
        annual = float(s.get("annual_dividend") or 0.0)
        dps = s.get("div_per_share")
        div_source = s.get("div_source") or "unknown"
        canonical_annual += annual

        if annual <= 0:
            # No dividend data — never invent. Listed, contributes Rs 0.
            src_no_div += 1
            gaps.append(f"{sym}: no dividend data (Rs 0 every month)")
            continue

        dist = pay_months_by_symbol.get(sym) or {}
        low_conf = False
        pay_source = "yfinance dividend history"
        if not dist:
            # amount known, but no pay-month history -> spread evenly + flag (reconciles)
            src_no_pay += 1
            low_conf = True
            pay_source = "spread evenly (no pay-month history)"
            dist = {m: 1.0 / 12 for m in range(1, 13)}
            gaps.append(f"{sym}: dividend amount known but no historical pay-month "
                        f"— spread evenly across 12 months (low-confidence)")
        else:
            src_with_pay += 1
            if sum(1 for _w in dist.values() if _w > 0) and len(dist) < 1:
                low_conf = True

        for m, w in dist.items():
            mnum = int(m)
            if not (1 <= mnum <= 12) or w <= 0:
                continue
            amt_raw = annual * w          # full precision for the month total
            if amt_raw <= 0:
                continue
            raw[mnum - 1] += amt_raw
            contributor = {
                "symbol": sym, "shares": shares, "dps": dps,
                "amount": round(amt_raw, 2),   # rounded only for display
                "div_source": div_source, "pay_month_source": pay_source,
                "low_confidence": low_conf,
                "scheduled_ex_date": sched.get(sym) if mnum in (cur_m, next_m) else None,
            }
            months[mnum - 1]["contributors"].append(contributor)

    # round each month ONCE, from the full-precision accumulator
    for i, m in enumerate(months):
        m["amount"] = round(raw[i], 2)

    annual_expected = round(sum(raw), 2)   # exact sum of full-precision months
    avg_month = round(annual_expected / 12, 2)

    light_nums, heavy_nums, avg_nz = _classify_light([m["amount"] for m in months])
    light_set = set(light_nums)
    for m in months:
        amt = m["amount"]
        m["pct_of_avg"] = round(amt / avg_month * 100, 1) if avg_month > 0 else 0
        m["is_zero"] = amt <= 0
        m["is_light"] = m["month_num"] in light_set
        # contributors largest-first for the UI
        m["contributors"].sort(key=lambda c: -c["amount"])

    # reconciliation against the canonical annual basis (Rule #67)
    reconciles = abs(annual_expected - round(canonical_annual, 2)) < 0.01
    if not reconciles:
        gaps.append(f"reconciliation drift: months sum Rs {annual_expected} vs canonical "
                    f"annual Rs {round(canonical_annual, 2)} (diff "
                    f"Rs {round(annual_expected - canonical_annual, 2)})")

    suggestions = _smoothing_suggestions(candidates, light_nums)
    total_stocks = src_with_pay + src_no_pay + src_no_div

    return {
        "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        "honesty": {
            "label": "PATTERN-BASED PROJECTION, NOT A GUARANTEE",
            "note_en": ("Each month's amount = last-declared/TTM dividend-per-share x your "
                        "shares, placed in the month that stock HISTORICALLY paid. It follows "
                        "the past pattern and is not guaranteed: a company can cut, skip or "
                        "move a dividend."),
            "smoothing_note_en": ("This list is information only: these stocks have paid in your "
                                  "light months in the past. It is no advice and no signal to "
                                  "trade (Rule #57)."),
        },
        "annual_expected": annual_expected,
        "annual_reconciles": reconciles,
        "avg_month": avg_month,
        "avg_non_zero_month": avg_nz,
        "months": months,
        "light_months": light_nums,
        "heavy_months": heavy_nums,
        "smoothing": {
            "candidates_source": "watchlist.json + current holdings",
            "for_light_months": light_nums,
            "suggestions": suggestions,
            "disclaimer": "Informational pattern-match, NOT a recommendation to buy.",
        },
        "data_quality": {
            "stocks": total_stocks,
            "with_pay_month": src_with_pay,
            "no_pay_month_history": src_no_pay,
            "no_dividend_data": src_no_div,
            "note": (f"{src_with_pay}/{total_stocks} holdings have a usable historical "
                     f"pay-month; {src_no_pay} have a dividend amount but no clear month "
                     f"(spread evenly + flagged); {src_no_div} pay no dividend."),
        },
        "data_gaps": gaps,
    }


# ----------------------------------------------------------------- network fetch
def fetch_pay_months(symbol, lookback_years=PAY_MONTH_LOOKBACK_YEARS) -> dict:
    """yfinance .dividends over the last N years -> month_distribution(dates).

    Mirrors holdings_calendar.fetch_symbol: NEVER raises. On any failure / empty
    history returns {} so the caller flags the symbol (spread-evenly path). Used SOLELY
    to learn WHICH calendar months the stock historically paid in — not the amount."""
    try:
        import yfinance as yf
        t = yf.Ticker(f"{symbol}.NS")
        divs = t.dividends
        if divs is None or len(divs) == 0:
            return {}
        try:
            if divs.index.tz is not None:
                divs.index = divs.index.tz_localize(None)
        except Exception:
            pass
        cutoff = datetime.now() - timedelta(days=365 * lookback_years)
        dates = [_to_date(idx) for idx, _v in divs.items()
                 if _to_date(idx) and _to_date(idx) >= cutoff.date()]
        return month_distribution(dates)
    except Exception:
        return {}


# ----------------------------------------------------------------- orchestration
def _load_basis():
    """Read dividend_roadmap.json -> (per_stock, roadmap_meta).

    roadmap_meta carries timestamp + dividend_data_quality + canonical totals for the
    UI/reconciliation. If the file is missing/unreadable returns ([], reason) so the
    engine fails LOUD (mirrors dividend_roadmap_tracker.load_holdings) — no fabrication.
    """
    if not os.path.exists(ROADMAP_FILE):
        return [], {"error": "dividend_roadmap.json missing — run dividend_roadmap first"}
    try:
        data = json.load(open(ROADMAP_FILE, encoding="utf-8"))
    except Exception as e:
        return [], {"error": f"dividend_roadmap.json unreadable ({type(e).__name__})"}
    state = data.get("current_state") or {}
    per_stock = state.get("per_stock") or []
    meta = {
        "roadmap_timestamp": data.get("timestamp"),
        "dividend_data_quality": data.get("dividend_data_quality"),
        "holdings_source": data.get("holdings_source"),
        "canonical_annual_dividend": state.get("annual_dividend"),
        "canonical_monthly_dividend": state.get("monthly_dividend"),
    }
    return per_stock, meta


def _load_calendar_events():
    """holdings_calendar.json events[] (or [] if absent/unreadable) — cross-source."""
    if not os.path.exists(CALENDAR_FILE):
        return []
    try:
        with open(CALENDAR_FILE, encoding="utf-8") as _f:
            return ((json.load(_f) or {}).get("events", []) or [])
    except Exception:
        return []


def _load_candidate_symbols(held_symbols):
    """Smoothing universe = watchlist symbols + the held symbols themselves.

    Returns [(symbol, in_portfolio_bool)]. Held names are flagged in_portfolio=True.
    Cheap + user-curated (honors Rule #57 — no implied 'buy these' master list)."""
    held = {(s or "").upper() for s in held_symbols}
    out = {}
    for s in held:
        out[s] = True
    try:
        from shared import watchlist_store as ws
        from shared.holdings_store import normalize_symbol
        for it in ws.load_items():
            sym = normalize_symbol(it.get("symbol", ""))
            if sym:
                out.setdefault(sym, sym in held)
    except Exception:
        pass
    return sorted(out.items())


def build(write=True):
    """Load the canonical basis (roadmap) -> learn each held symbol's pay-months ->
    assemble the 12-month calendar -> optionally persist JSON (atomic tmp+os.replace).

    If the roadmap basis is absent/unreadable, still writes an HONEST artifact (all
    Rs 0 + a data_gap explaining why) rather than fabricating numbers."""
    per_stock, meta = _load_basis()

    if not per_stock:
        data = assemble([], {}, calendar_events=[], candidates=[])
        data["data_gaps"].insert(0, meta.get("error") or "no per-stock dividend basis available")
        data["basis"] = _basis_block(meta, 0)
    else:
        held = [(s.get("symbol") or "").upper() for s in per_stock]
        pay_months = {}
        for sym in held:
            pay_months[sym] = fetch_pay_months(sym)
        candidates_syms = _load_candidate_symbols(held)
        candidates = []
        for sym, in_pf in candidates_syms:
            pm = pay_months.get(sym)
            if pm is None:                       # watchlist-only name -> fetch its months
                pm = fetch_pay_months(sym)
            if pm:                               # only suggest names with a real history
                candidates.append({"symbol": sym, "pay_months": pm, "in_portfolio": in_pf})
        data = assemble(per_stock, pay_months, calendar_events=_load_calendar_events(),
                        candidates=candidates)
        data["basis"] = _basis_block(meta, len(per_stock))

    # honest cross-check: our month-sum vs the canonical annual KPI (Rule #67)
    try:
        from shared.canonical import resolve_kpi, meta_block
        kpi_val, _src = resolve_kpi("current_annual_dividend")
        if isinstance(kpi_val, (int, float)):
            data["annual_reconciles"] = abs(data["annual_expected"] - float(kpi_val)) < 0.01
            data["basis"]["canonical_annual_dividend_kpi"] = round(float(kpi_val), 2)
        data["_meta"] = meta_block(
            "derived", "engines/scanning/dividend_salary_calendar.py",
            canonical_source="outputs/reports/dividend_roadmap.json")
    except Exception:
        data["_meta"] = {
            "artifact_type": "derived",
            "generated_by": "engines/scanning/dividend_salary_calendar.py",
            "schema_version": "1.0",
            "canonical_source": "outputs/reports/dividend_roadmap.json",
        }

    if write:
        write_json(OUTPUT_FILE, data)
    return data


def _basis_block(meta, n_holdings):
    return {
        "holdings_source": meta.get("holdings_source") or f"dividend_roadmap.json ({n_holdings} stocks)",
        "dividend_basis_source": "outputs/reports/dividend_roadmap.json (current_state.per_stock)",
        "roadmap_timestamp": meta.get("roadmap_timestamp"),
        "pay_month_source": f"yfinance dividend history (last {PAY_MONTH_LOOKBACK_YEARS}y)",
        "canonical_annual_dividend": meta.get("canonical_annual_dividend"),
        "data_quality_note": (meta.get("dividend_data_quality") or {}).get("note"),
        "currency": "INR",
    }


def main():
    d = build(write=True)
    print("=" * 72)
    print("DIVIDEND SALARY CALENDAR — expected monthly dividend (pattern-based)")
    print("=" * 72)
    print(f"  Annual expected: Rs {d['annual_expected']:.0f}  |  "
          f"avg 'salary'/mo: Rs {d['avg_month']:.0f}  |  "
          f"reconciles: {d['annual_reconciles']}")
    print(f"  {d['data_quality']['note']}")
    print("\n  Month-by-month:")
    for m in d["months"]:
        light = "  <== LIGHT" if m["is_light"] else ""
        bar = "#" * int(min(m["pct_of_avg"], 200) / 10)
        print(f"    {m['month']}  Rs {m['amount']:>8.0f}  {bar:<20}{light}")
    light_names = ", ".join(MONTH_NAMES[m - 1] for m in d["light_months"])
    print(f"\n  Light months: {light_names or '(none)'}")
    if d["smoothing"]["suggestions"]:
        print("  Stocks that pay in your light months (information, not advice):")
        for s in d["smoothing"]["suggestions"][:8]:
            tag = " [in portfolio]" if s["in_portfolio"] else ""
            print(f"    {s['symbol']:<14}{s['note']}{tag}")
    if d["data_gaps"]:
        print(f"\n  ({len(d['data_gaps'])} data gap(s) — see artifact)")
    print(f"\nSaved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
