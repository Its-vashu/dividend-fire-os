"""
HOLDINGS CALENDAR — dividends/ex-dates/results for YOUR holdings (received + upcoming).

Built: 19 Jun 2026.

WHY THIS EXISTS:
  During a portfolio cleanup it is easy to sell a "loser" stock that has a dividend
  landing within the next week. Selling before the record date FORFEITS that dividend.
  The existing event_radar only looks ONE day ahead (D+1), so it misses dividends due
  later in the week. This module closes that gap with a window of recent + upcoming
  dividend ex-dates (+ the rupee amount on YOUR share count), a per-dividend STATUS
  (upcoming / locked-entitled / paid) so you can see "aa gaya ya nahi", and next
  results dates — all from the editable holdings store (the real source of truth,
  Rule #66).

HONESTY (Rule #1 / #30 / #65 / #66):
  * Dates/amounts come from yfinance (.calendar + .info); each event carries a
    `source`. Missing data is disclosed (data_gaps), never fabricated.
  * STATUS is DATE-BASED only: "paid" means the pay-date has passed, NOT that the
    cash is confirmed in your bank. Actual credit can only be confirmed by the
    BROKER (Rule #66) — that arrives once the read-only Paytm API is wired.
  * Awareness only — it says WHAT is scheduled, never a buy/sell or price call.

The fetch (network) and the assembly (pure) are split so assembly is unit-testable
offline. Run: python -m engines.scanning.holdings_calendar
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path

HORIZON_DAYS = 35          # how far ahead to surface scheduled events
SOON_DAYS = 7              # upcoming events within this many days are flagged "soon"
DIV_LOOKBACK_DAYS = 35     # also show dividends whose ex-date was in the last N days
                           # (so "received / locked" ones stay visible)


# ----------------------------------------------------------------- pure helpers
def _to_date(v):
    """Coerce yfinance date shapes -> datetime.date, or None.

    Handles datetime.date/datetime, pandas.Timestamp, ISO strings, and epoch
    seconds (yfinance .info['exDividendDate'] is a Unix timestamp).
    """
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        if isinstance(v, (int, float)) and v > 10_000_000:
            return datetime.fromtimestamp(float(v), tz=timezone.utc).date()
    except Exception:
        pass
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except Exception:
        return None


def _dividend_status(ex_date, pay_date, today):
    """upcoming (not yet ex) / entitled (ex passed, cash pending) / paid (pay-date
    passed). Date-based only — actual bank credit is broker-confirmed (Rule #66)."""
    if today < ex_date:
        return "upcoming"
    if pay_date and today >= pay_date:
        return "paid"
    return "entitled"


def assemble(records, today=None, horizon_days=HORIZON_DAYS):
    """PURE: turn raw per-symbol records into a sorted, page-ready calendar.

    records: [{symbol, qty, ex_dividend_date, dividend_amount, pay_date,
               next_results_date, source, error}]
    Returns {generated, horizon_days, events[], data_gaps[], totals{}}.
    Dividends within [today-DIV_LOOKBACK_DAYS, today+horizon] are kept (so recently
    received ones stay visible); results within [today, today+horizon].
    """
    today = today or datetime.now(timezone.utc).date()
    hi = today.toordinal() + horizon_days
    div_lo = today.toordinal() - DIV_LOOKBACK_DAYS
    events, gaps = [], []
    upcoming_val = locked_val = paid_val = 0.0

    for r in records:
        sym = r.get("symbol")
        if r.get("error"):
            gaps.append(f"{sym}: {r['error']}")
            continue
        qty = int(r.get("qty") or 0)
        found_any = False

        exd = _to_date(r.get("ex_dividend_date"))
        pay = _to_date(r.get("pay_date"))
        amt = r.get("dividend_amount")
        if exd and div_lo <= exd.toordinal() <= hi:
            status = _dividend_status(exd, pay, today)
            value = round(float(amt) * qty, 2) if (amt not in (None, "") and qty) else None
            if value:
                if status == "upcoming":
                    upcoming_val += value
                elif status == "paid":
                    paid_val += value
                else:
                    locked_val += value
            days = exd.toordinal() - today.toordinal()
            events.append({
                "symbol": sym, "qty": qty, "type": "ex_dividend",
                "date": exd.isoformat(),
                "pay_date": pay.isoformat() if pay else None,
                "amount": round(float(amt), 2) if amt not in (None, "") else None,
                "value": value, "status": status, "days": days,
                "soon": 0 <= days <= SOON_DAYS,
                "source": r.get("source") or "yfinance",
            })
            found_any = True

        res = _to_date(r.get("next_results_date"))
        if res and today.toordinal() <= res.toordinal() <= hi:
            events.append({
                "symbol": sym, "qty": qty, "type": "results",
                "date": res.isoformat(), "pay_date": None, "amount": None,
                "value": None, "status": "scheduled",
                "days": res.toordinal() - today.toordinal(),
                "soon": (res.toordinal() - today.toordinal()) <= SOON_DAYS,
                "source": r.get("source") or "yfinance",
            })
            found_any = True

        if not found_any and not (exd or res):
            gaps.append(f"{sym}: no scheduled dividend/results found in window")

    events.sort(key=lambda e: (e["date"], e["type"]))
    return {
        "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        "horizon_days": horizon_days,
        "events": events,
        "data_gaps": gaps,
        "totals": {
            "upcoming_value": round(upcoming_val, 2),       # not yet ex — hold to get
            "locked_value": round(locked_val, 2),           # ex passed, payment pending
            "paid_value": round(paid_val, 2),               # pay-date passed (confirm in bank)
            "received_or_locked": round(locked_val + paid_val, 2),
            "dividend_value": round(upcoming_val + locked_val + paid_val, 2),
            "dividend_events": sum(1 for e in events if e["type"] == "ex_dividend"),
            "results_events": sum(1 for e in events if e["type"] == "results"),
        },
    }


# ----------------------------------------------------------------- network fetch
def fetch_symbol(symbol, qty):
    """Fetch upcoming ex-dividend (+ pay date) and results date for ONE NSE symbol.

    Returns a record dict; on any failure returns {symbol, qty, error}. Combines
    yfinance .calendar (Ex-Dividend Date / Dividend Date = pay date / Earnings Date)
    and .info fallbacks. Never raises.
    """
    rec = {"symbol": symbol, "qty": qty, "ex_dividend_date": None, "pay_date": None,
           "dividend_amount": None, "next_results_date": None, "source": "yfinance"}
    try:
        import yfinance as yf
        t = yf.Ticker(f"{symbol}.NS")

        cal = None
        try:
            cal = t.calendar
        except Exception:
            cal = None
        if isinstance(cal, dict):
            rec["ex_dividend_date"] = cal.get("Ex-Dividend Date")
            rec["pay_date"] = cal.get("Dividend Date")
            ed = cal.get("Earnings Date")
            if isinstance(ed, (list, tuple)) and ed:
                rec["next_results_date"] = ed[0]
            elif ed:
                rec["next_results_date"] = ed

        info = {}
        try:
            info = t.get_info() or {}
        except Exception:
            info = {}
        if not rec["ex_dividend_date"]:
            rec["ex_dividend_date"] = info.get("exDividendDate")
        if rec["dividend_amount"] in (None, ""):
            rec["dividend_amount"] = info.get("lastDividendValue") or info.get("dividendRate")
        if not rec["next_results_date"]:
            rec["next_results_date"] = (info.get("earningsTimestampStart")
                                        or info.get("earningsTimestamp"))
        return rec
    except Exception as e:  # pragma: no cover - network
        return {"symbol": symbol, "qty": qty, "error": f"fetch failed ({type(e).__name__})"}


def _holdings_with_qty():
    """[(symbol, qty)] from the editable holdings store (real source of truth)."""
    from shared import holdings_store as hs
    return [(h["symbol"], int(h["shares"])) for h in hs.as_holdings() if h.get("shares")]


def build(write=True):
    """Fetch every holding and assemble the calendar; optionally persist JSON."""
    records = [fetch_symbol(sym, qty) for sym, qty in _holdings_with_qty()]
    data = assemble(records)
    if write:
        path = output_path("holdings_calendar.json", "reports")
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


if __name__ == "__main__":
    d = build(write=True)
    t = d["totals"]
    print(f"Holdings calendar — upcoming Rs {t['upcoming_value']:.0f} | "
          f"locked/received Rs {t['received_or_locked']:.0f} | "
          f"{t['results_events']} results, window {d['horizon_days']}d ahead")
    for e in d["events"]:
        if e["type"] == "ex_dividend":
            extra = (f"  Rs {e['amount']}/sh -> Rs {e['value']} on {e['qty']}sh "
                     f"[{e['status'].upper()}]" if e["value"] else f" [{e['status'].upper()}]")
        else:
            extra = "  RESULTS"
        soon = "  <== SOON" if e["soon"] and e["status"] == "upcoming" else ""
        print(f"  {e['date']}  {e['symbol']}{extra}{soon}")
    if d["data_gaps"]:
        print(f"({len(d['data_gaps'])} symbols: no scheduled event found / data gap)")
