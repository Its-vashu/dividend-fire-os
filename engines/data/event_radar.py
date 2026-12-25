"""
EVENT RADAR — one-day-ahead KNOWN-event scanner for the holdings+watchlist universe.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system.

Purpose: every evening, list what is ALREADY KNOWN to happen on the next trading
session (D+1) for every stock in shared.event_universe.get_universe() — earnings,
ex-dividend dates, NSE board meetings / corporate actions — plus market-wide events
(monthly F&O expiry, RBI MPC / FOMC decision days, approximate Nifty rebalance
effective days). For each event it attaches the HISTORICAL |move| size context
("pichle N same-events pe avg |move| X%").

Honesty notes (Rule #65 + Rule #30):
  * This module NEVER predicts direction. Every per-stock Hinglish message carries
    "Direction UNKNOWN" and is passed through shared.honesty_guard before storage.
  * Every numeric claim carries its sample size n and a source string.
  * Missing data is disclosed explicitly (history=null + history_note), never
    fabricated. NSE-direct failure degrades gracefully into the sources dict.
  * No network calls at import time (CI import-smoke safe). All fetching happens
    inside functions; the statistics/assembly core is pure and unit-testable.

Shared contract: reaction_session_date(event_ts) is PUBLIC — other modules in the
EVENT RADAR + PROBABILITY BANDS system import it from here.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import calendar as _calendar
import json
from datetime import date, datetime, time, timedelta

import numpy as np
import yfinance as yf

from shared.event_universe import get_universe, yf_symbol
from shared.honesty_guard import assert_no_direction_claims, has_direction_unknown
from shared.market_calendar import (is_trading_day, next_trading_day, now_ist,
                                    previous_trading_day)
from shared.market_data import fetch_history
from shared.paths import ROOT_DIR, output_path, write_json
from shared.return_bands import daily_returns

# ----------------------------------------------------------------- constants
MARKET_CLOSE_TIME = time(15, 30)          # NSE equity close (IST)
MIN_EVENT_HISTORY = 3                     # below this, history=null + note
HISTORY_PERIOD = "3y"                     # daily-closes window for move stats
EARNINGS_LOOKBACK_LIMIT = 28              # quarters fetched from yfinance

POLICY_CALENDAR_PATH = ROOT_DIR / "shared" / "policy_calendar.json"

NSE_BASE = "https://www.nseindia.com"
NSE_BOARD_MEETINGS_URL = NSE_BASE + "/api/corporate-board-meetings?index=equities"
NSE_CORPORATE_ACTIONS_URL = NSE_BASE + "/api/corporates-corporateActions?index=equities"
NSE_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
NSE_TIMEOUT = 10


# ============================================================ shared contract
def reaction_session_date(event_ts):
    """Map an event timestamp to the trading session expected to react.

    SHARED CONTRACT (other modules import this):
      * time == 00:00 (date-only / time unknown) -> the date itself if it is a
        trading day, else the next trading day.
      * 00:00 < time < 15:30 IST (intraday)      -> same rule.
      * time >= 15:30 IST (post-close)           -> the next trading session
        STRICTLY AFTER that date.

    Accepts datetime / pandas.Timestamp (wall-clock time is used as IST),
    datetime.date, or ISO string. Returns datetime.date.
    """
    if isinstance(event_ts, datetime):          # pd.Timestamp is a datetime too
        d, t = event_ts.date(), event_ts.time()
    elif isinstance(event_ts, date):
        d, t = event_ts, time(0, 0)
    else:
        parsed = datetime.fromisoformat(str(event_ts))
        d, t = parsed.date(), parsed.time()

    if t >= MARKET_CLOSE_TIME:
        return next_trading_day(d).date()
    if is_trading_day(d):
        return d
    return next_trading_day(d).date()


# ====================================================== pure calendar helpers
def monthly_fno_expiry(year: int, month: int, weekday: int):
    """NSE monthly F&O expiry: last <weekday> of the month, rolled BACK to the
    previous trading day if it is a holiday/weekend.

    weekday is NOT hardcoded (12 Jun 2026 fix): NSE moved expiries from Thursday
    to TUESDAY effective 1-Sep-2025 (SEBI expiry-day rationalization), so the
    weekday comes from shared/policy_calendar.json -> nse_monthly_expiry, which
    carries its own source + last_verified. weekday: 0=Mon .. 6=Sun.
    """
    last_day = date(year, month, _calendar.monthrange(year, month)[1])
    target = last_day - timedelta(days=(last_day.weekday() - weekday) % 7)
    if is_trading_day(target):
        return target
    return previous_trading_day(target).date()


def nifty_rebalance_effective_dates(year: int):
    """Approximate Nifty rebalance effective days: last trading day of March
    and of September (NSE announces exact effective dates)."""
    out = []
    for month in (3, 9):
        last_day = date(year, month, _calendar.monthrange(year, month)[1])
        if is_trading_day(last_day):
            out.append(last_day)
        else:
            out.append(previous_trading_day(last_day).date())
    return out


# ===================================================== pure stats + messaging
def compute_event_move_stats(event_dates, price_index_dates, returns,
                             min_n: int = MIN_EVENT_HISTORY):
    """Move-size stats for returns that realized on known event dates. PURE.

    event_dates       : iterable of datetime.date (past reaction sessions)
    price_index_dates : sequence of datetime.date aligned with `returns`
                        (the date each return REALIZED on)
    returns           : close-to-close % returns aligned with price_index_dates

    Returns (stats_dict, None) with keys n_events / avg_abs_move_pct /
    min_move_pct / max_move_pct, or (None, "history insufficient (n=X)") when
    fewer than min_n event returns matched. Caller attaches the source string.
    """
    r = np.asarray(returns, dtype=float)
    ev = set(event_dates)
    mask = np.array([d in ev for d in price_index_dates], dtype=bool)
    moves = r[mask] if r.size else np.empty(0)
    moves = moves[np.isfinite(moves)]
    n = int(moves.size)
    if n < min_n:
        return None, f"history insufficient (n={n})"
    return {
        "n_events": n,
        "avg_abs_move_pct": round(float(np.mean(np.abs(moves))), 2),
        "min_move_pct": round(float(np.min(moves)), 2),
        "max_move_pct": round(float(np.max(moves)), 2),
    }, None


def _fmt_dd_mon(d) -> str:
    """date -> '15-Jun' (DD-Mon)."""
    return d.strftime("%d-%b")


SMALL_SAMPLE_FLOOR = 8   # below this, the |move| stats get a "sample chhota" caveat


def build_event_message(symbol, event_type, event_date, history):
    """Hinglish one-liner for a stock event. PURE; guard-checked (Rule #65).

    Event type is shown hyphenated (EX-DIVIDEND not EX_DIVIDEND) so relayed text
    can never unbalance Telegram Markdown italics (12 Jun 2026 fix). Histories
    with n < 8 carry an explicit small-sample caveat (Rule #24 honesty).
    """
    dd_mon = _fmt_dd_mon(event_date)
    shown_type = str(event_type).replace("_", "-")
    if history:
        n = int(history["n_events"])
        caveat = " (sample chhota hai)" if n < SMALL_SAMPLE_FLOOR else ""
        msg = ("KAL {s} ka {e} hai ({d}) — pichle {n} same-events pe avg |move| "
               "{a:.2f}%, range {mn:.2f}% se {mx:+.2f}% tha{c}. Direction UNKNOWN.").format(
            s=symbol, e=shown_type, d=dd_mon, n=n,
            a=float(history["avg_abs_move_pct"]),
            mn=float(history["min_move_pct"]),
            mx=float(history["max_move_pct"]),
            c=caveat)
    else:
        msg = (f"KAL {symbol} ka {shown_type} hai ({dd_mon}) — iss event ki "
               f"move-history insufficient. Direction UNKNOWN.")
    assert_no_direction_claims(msg)
    if not has_direction_unknown(msg):
        raise ValueError(f"event message missing 'Direction UNKNOWN': {msg!r}")
    return msg


def make_stock_event(symbol, event_type, event_date, details, history, history_note):
    """Schema-complete stock-event dict (direction is ALWAYS 'UNKNOWN'). PURE."""
    return {
        "symbol": symbol,
        "event_type": event_type,
        "event_date": event_date.isoformat(),
        "details": details,
        "direction": "UNKNOWN",
        "history": history,
        "history_note": history_note,
        "hinglish": build_event_message(symbol, event_type, event_date, history),
    }


def make_market_event(event_type, event_date, details, source, hinglish):
    """Schema-complete market-event dict; hinglish is guard-checked. PURE."""
    assert_no_direction_claims(hinglish)
    if not has_direction_unknown(hinglish):
        raise ValueError(f"market event message missing 'Direction UNKNOWN': {hinglish!r}")
    return {
        "event_type": event_type,
        "event_date": event_date.isoformat(),
        "details": details,
        "source": source,
        "hinglish": hinglish,
    }


def assemble_radar(target_day, universe, sources, stock_events, market_events,
                   symbols_scanned, symbols_failed, generated=None):
    """Final artifact dict (schema-locked). PURE — fully testable offline."""
    return {
        "generated": generated or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "for_trading_day": target_day.isoformat(),
        "universe_size": len(universe.get("symbols", [])),
        "excluded": universe.get("excluded", {}),
        "sources": sources,
        "stock_events": stock_events,
        "market_events": market_events,
        "symbols_scanned": int(symbols_scanned),
        "symbols_failed": list(symbols_failed),
        "honesty": {
            "rule": "Rule #65 — direction kabhi predict nahi hota",
            "note": "sirf KNOWN events + historical |move| size",
        },
    }


# =============================================================== small utils
def _as_list(v):
    """Normalize calendar values (None / scalar / list) to a list."""
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        return list(v)
    return [v]


def _to_date_safe(v):
    """Best-effort conversion to datetime.date; None on failure (Rule #30:
    unknown stays unknown, never guessed)."""
    try:
        if isinstance(v, datetime):            # covers pd.Timestamp
            return v.date()
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            return datetime.strptime(v[:10], "%Y-%m-%d").date()
        if hasattr(v, "date"):                 # exotic timestamp types
            return v.date()
    except Exception:
        return None
    return None


def _parse_nse_date(s):
    """NSE date string ('26-Jun-2026' etc.) -> date, or None."""
    if s is None:
        return None
    txt = str(s).strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def _first_key(row, keys):
    """First non-empty value among candidate keys in an NSE API row."""
    for k in keys:
        v = row.get(k)
        if v not in (None, "", "-"):
            return v
    return None


def _rows_from_payload(payload):
    """NSE API payloads are either a bare list or {'data': [...]}."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        rows = payload.get("data")
        if isinstance(rows, list):
            return rows
    return []


# ================================================== NSE bulk parsers (PURE)
def parse_nse_board_meetings(payload, universe_symbols, target_day):
    """Board meetings on target_day for universe symbols -> stock events."""
    uni = {str(s).upper() for s in universe_symbols}
    events = []
    for row in _rows_from_payload(payload):
        if not isinstance(row, dict):
            continue
        sym = _first_key(row, ("bm_symbol", "symbol"))
        if sym is None or str(sym).upper() not in uni:
            continue
        d = _parse_nse_date(_first_key(row, ("bm_date", "meetingDate", "date")))
        if d != target_day:
            continue
        purpose = _first_key(row, ("bm_purpose", "purpose", "bm_desc", "desc"))
        events.append(make_stock_event(
            str(sym).upper(), "BOARD_MEETING", d,
            str(purpose)[:200] if purpose else "purpose not stated",
            None, "board-meeting move history not tracked"))
    return events


def parse_nse_corporate_actions(payload, universe_symbols, target_day):
    """Corporate actions with ex-date == target_day -> stock events."""
    uni = {str(s).upper() for s in universe_symbols}
    events = []
    for row in _rows_from_payload(payload):
        if not isinstance(row, dict):
            continue
        sym = _first_key(row, ("symbol", "bm_symbol"))
        if sym is None or str(sym).upper() not in uni:
            continue
        d = _parse_nse_date(_first_key(row, ("exDate", "exdate", "ex_date")))
        if d != target_day:
            continue
        subject = _first_key(row, ("subject", "purpose"))
        events.append(make_stock_event(
            str(sym).upper(), "CORPORATE_ACTION", d,
            str(subject)[:200] if subject else "subject not stated",
            None, "corporate-action move history not tracked"))
    return events


def fetch_nse_events(universe_symbols, target_day):
    """ONE bulk fetch each for board meetings + corporate actions.

    Cookie warmup first (NSE blocks cookie-less API hits). TOTAL graceful
    failure -> ([], 'failed: <err>') so yfinance coverage still stands.
    """
    import requests
    try:
        sess = requests.Session()
        sess.headers.update(NSE_HEADERS)
        sess.get(NSE_BASE, timeout=NSE_TIMEOUT)   # cookie warmup
        events, notes = [], []
        try:
            r = sess.get(NSE_BOARD_MEETINGS_URL, timeout=NSE_TIMEOUT)
            r.raise_for_status()
            events.extend(parse_nse_board_meetings(r.json(), universe_symbols, target_day))
            notes.append("board-meetings ok")
        except Exception as e:                    # noqa: BLE001 — record, don't crash
            notes.append(f"board-meetings failed: {e}")
        try:
            r = sess.get(NSE_CORPORATE_ACTIONS_URL, timeout=NSE_TIMEOUT)
            r.raise_for_status()
            events.extend(parse_nse_corporate_actions(r.json(), universe_symbols, target_day))
            notes.append("corporate-actions ok")
        except Exception as e:                    # noqa: BLE001
            notes.append(f"corporate-actions failed: {e}")
        return events, "; ".join(notes)
    except Exception as e:                        # noqa: BLE001
        return [], f"failed: {e}"


# ================================================ history stats (yfinance fed)
def earnings_history_stats(earn_timestamps, hist_df, today_date):
    """Past earnings reaction-day move stats from a 3y daily history frame."""
    past_reaction = set()
    for ts in earn_timestamps:
        d = _to_date_safe(ts)
        if d is None or d >= today_date:
            continue
        past_reaction.add(reaction_session_date(ts))
    closes = hist_df["Close"].values.astype(float)
    rets = daily_returns(closes)
    ret_dates = [idx.date() for idx in hist_df.index[1:]]
    stats, note = compute_event_move_stats(past_reaction, ret_dates, rets)
    if stats is not None:
        stats["source"] = "yfinance earnings history x 3y daily closes"
    return stats, note


def dividend_history_stats(dividends, hist_df, today_date):
    """Past ex-dividend same-day move stats from a 3y daily history frame."""
    past_ex = set()
    for ts in getattr(dividends, "index", []):
        d = _to_date_safe(ts)
        if d is None or d >= today_date:
            continue
        # ex-date itself is the reaction session (date-only contract rule)
        past_ex.add(reaction_session_date(datetime.combine(d, time(0, 0))))
    closes = hist_df["Close"].values.astype(float)
    rets = daily_returns(closes)
    ret_dates = [idx.date() for idx in hist_df.index[1:]]
    stats, note = compute_event_move_stats(past_ex, ret_dates, rets)
    if stats is not None:
        stats["source"] = "yfinance dividend history x 3y daily closes"
    return stats, note


# ===================================================== per-symbol scan (yf)
def _exc_note(exc, limit=140):
    """Exception type PLUS its trimmed message, for a data_gap string.

    Recording only type(exc).__name__ made a real outage undiagnosable: on
    17-Aug-2026 all 45 symbols reported "earnings-dates fetch failed
    (ImportError)" with no way to see WHICH import failed, so the earnings feed
    sat dead for days while system_health still scored 96/HEALTHY. The message
    is the part that says whether it is a missing dep, a version skew or a
    network block (Rule #30 -- a stated gap has to be actionable, and Rule #35
    -- you cannot pick the right fallback if you cannot see the failure).
    Trimmed + newline-collapsed so one bad symbol can't bloat the artifact.
    """
    msg = " ".join(str(exc).split())
    if not msg:
        return type(exc).__name__
    if len(msg) > limit:
        msg = msg[: limit - 3] + "..."
    return f"{type(exc).__name__}: {msg}"


def scan_symbol_events(symbol, target_day, today_date):
    """All yfinance-known D+1 events for one symbol -> (events, data_gaps).

    One Ticker per symbol; inner sub-calls individually wrapped so one bad
    field never kills the symbol, and the caller wraps the whole thing so one
    bad symbol never kills the run. Sub-fetch failures are RETURNED as
    data_gaps strings, never swallowed (12 Jun 2026 fix — a symbol with a
    failed earnings fetch must not look 'scanned clean', Rule #30)."""
    tkr = yf.Ticker(yf_symbol(symbol))
    events = []
    gaps = []

    # ---- earnings timestamps: get_earnings_dates + calendar, deduped by reaction day
    earn_ts = []
    try:
        ed = tkr.get_earnings_dates(limit=EARNINGS_LOOKBACK_LIMIT)
        if ed is not None and len(ed) > 0:
            earn_ts.extend(list(ed.index))
    except Exception as e:                         # noqa: BLE001
        gaps.append(f"{symbol}: earnings-dates fetch failed ({_exc_note(e)})")
    cal = {}
    try:
        c = tkr.calendar
        if isinstance(c, dict):
            cal = c
    except Exception as e:                         # noqa: BLE001
        gaps.append(f"{symbol}: calendar fetch failed ({_exc_note(e)})")
    earn_ts.extend(_as_list(cal.get("Earnings Date")))

    hist_cache = {}

    def _hist():
        """Cleaned 3y daily frame, or None when the bars aren't trustworthy.

        A2 boundary: both consumers below read only Close, so an untrustworthy
        Close must remove the bar rather than reach daily_returns() -- a single
        NaN there silently poisons the mean/percentile move stats published for
        this event. min_rows keeps a stub frame from being described as "3y
        daily closes". Returns None (not an empty frame) so callers treat a data
        gap as a stated gap instead of an exception.
        """
        if "df" not in hist_cache:
            hist_cache["df"] = fetch_history(symbol, period=HISTORY_PERIOD,
                                             ticker=yf_symbol(symbol),
                                             required=("Close",), min_rows=60)
        return hist_cache["df"]

    earnings_tomorrow = False
    for ts in earn_ts:
        try:
            if ts is not None and reaction_session_date(ts) == target_day:
                earnings_tomorrow = True
                break
        except Exception:                          # noqa: BLE001
            continue
    if earnings_tomorrow:
        stats, note = None, None
        _h = _hist()
        if _h is None:
            note = "no trustworthy price history for move stats"
        else:
            try:
                stats, note = earnings_history_stats(earn_ts, _h, today_date)
            except Exception as e:                 # noqa: BLE001
                note = f"history fetch failed: {e}"
        events.append(make_stock_event(
            symbol, "EARNINGS", target_day, "quarterly results expected",
            stats, note))

    # ---- ex-dividend from calendar (the ex-date itself is the reaction session)
    ex_dates = [_to_date_safe(v) for v in _as_list(cal.get("Ex-Dividend Date"))]
    if any(d == target_day for d in ex_dates if d is not None):
        details = "ex-dividend date; amount not available via yfinance calendar"
        divs = None
        try:
            divs = tkr.dividends
            if divs is not None and len(divs) > 0:
                amounts = [float(v) for ts, v in divs.items()
                           if _to_date_safe(ts) == target_day]
                if amounts:
                    details = f"ex-dividend date; dividend Rs {amounts[0]:.2f}/share"
        except Exception:                          # noqa: BLE001
            divs = None
        stats, note = None, None
        _h = _hist()
        if _h is None:
            note = "no trustworthy price history for move stats"
        else:
            try:
                if divs is None:
                    divs = tkr.dividends
                stats, note = dividend_history_stats(divs, _h, today_date)
            except Exception as e:                 # noqa: BLE001
                note = f"history fetch failed: {e}"
        events.append(make_stock_event(
            symbol, "EX_DIVIDEND", target_day, details, stats, note))

    return events, gaps


# ================================================== policy + market events
def load_policy_calendar(path=None):
    """-> (calendar_dict, source_note). Missing/empty file is disclosed,
    never fabricated (Rule #30)."""
    p = path or POLICY_CALENDAR_PATH
    try:
        with open(p, encoding="utf-8") as f:
            cal = json.load(f)
    except Exception as e:                         # noqa: BLE001
        return {}, f"failed: {e}"
    rbi = cal.get("rbi_mpc_decision_dates") or []
    fomc = cal.get("fomc_decision_dates") or []
    if not rbi and not fomc:
        return cal, "empty/not verified"
    return cal, (f"loaded ({len(rbi)} RBI + {len(fomc)} FOMC dates, "
                 f"last_verified {cal.get('last_verified', '?')})")


def market_events_for_day(target_day, policy_cal):
    """Market-wide KNOWN events landing on target_day. PURE given policy_cal.

    FNO expiry weekday comes from policy_cal['nse_monthly_expiry'] (verified +
    sourced there); when that block is absent the FNO event is SKIPPED rather
    than computed from a guessed weekday (Rule #30: never present a guess as a
    KNOWN event). NSE moved to Tuesday expiry on 1-Sep-2025.
    """
    events = []
    iso = target_day.isoformat()
    dd_mon = _fmt_dd_mon(target_day)

    exp_cfg = policy_cal.get("nse_monthly_expiry") or {}
    exp_weekday = exp_cfg.get("weekday")
    # bool is a subclass of int in Python — a "weekday": true/false typo must NOT
    # be silently read as weekday 1/0 (Rule #30: never a guessed weekday).
    if (isinstance(exp_weekday, int) and not isinstance(exp_weekday, bool)
            and 0 <= exp_weekday <= 6
            and monthly_fno_expiry(target_day.year, target_day.month,
                                   exp_weekday) == target_day):
        wd_name = exp_cfg.get("weekday_name", "?")
        events.append(make_market_event(
            "FNO_EXPIRY", target_day,
            f"NSE monthly derivatives expiry (last-{wd_name} rule, holiday-adjusted)",
            "shared/policy_calendar.json nse_monthly_expiry "
            f"(last_verified {exp_cfg.get('last_verified', '?')})",
            f"KAL monthly F&O expiry hai ({dd_mon}) — expiry session pe volume aur "
            f"volatility aam taur pe zyada rehti hai. Direction UNKNOWN."))

    if iso in (policy_cal.get("rbi_mpc_decision_dates") or []):
        events.append(make_market_event(
            "RBI_POLICY", target_day,
            "RBI MPC policy decision day (last day of 3-day meeting)",
            "shared/policy_calendar.json "
            f"(last_verified {policy_cal.get('last_verified', '?')})",
            f"KAL RBI MPC ka policy decision hai ({dd_mon}) — rate-sensitive stocks "
            f"me wide moves ho sakte hain, direction kisi ko nahi pata. "
            f"Direction UNKNOWN."))

    if iso in (policy_cal.get("fomc_decision_dates") or []):
        events.append(make_market_event(
            "FED_POLICY", target_day,
            "US FOMC decision day (~2 PM ET = ~11:30 PM IST; Indian market "
            "reaction lands on the NEXT IST session)",
            "shared/policy_calendar.json "
            f"(last_verified {policy_cal.get('last_verified', '?')})",
            f"KAL (US time) FOMC decision hai ({dd_mon}) — decision raat ~11:30 PM "
            f"IST aata hai, asar uske agle session pe dikhta hai. Direction UNKNOWN."))

    if target_day in nifty_rebalance_effective_dates(target_day.year):
        events.append(make_market_event(
            "INDEX_REBALANCE", target_day,
            "approximate — NSE announces exact effective dates "
            "(last trading day of Mar/Sep)",
            "computed: last trading day of March/September",
            f"KAL Nifty index rebalance ka approximate effective day hai ({dd_mon}) "
            f"— index funds ke flows se volume spike ho sakta hai. "
            f"Direction UNKNOWN."))

    return events


# ============================================================== orchestration
def scan(today=None):
    """Full radar scan -> radar dict (does the network work; main() writes it).

    Clock is IST-explicit (now_ist): GitHub runners are UTC and the post-close
    cron lands 15:45 IST = 10:15 UTC — naive datetime.now() there is the wrong
    clock."""
    now = today or now_ist()
    today_date = now.date() if isinstance(now, datetime) else now
    target_day = next_trading_day(now).date()

    universe = get_universe()
    symbols = universe["symbols"]

    stock_events = []
    scanned = 0
    failed = []
    data_gaps = []
    for sym in symbols:
        try:
            events, gaps = scan_symbol_events(sym, target_day, today_date)
            stock_events.extend(events)
            data_gaps.extend(gaps)
            scanned += 1
        except Exception as e:                     # noqa: BLE001 — one bad symbol never kills the run
            failed.append(f"{sym}: {e}")

    nse_events, nse_note = fetch_nse_events(symbols, target_day)
    # dedupe: yfinance events win; skip NSE dividend rows already covered
    seen = {(e["symbol"], e["event_type"]) for e in stock_events}
    for e in nse_events:
        if (e["event_type"] == "CORPORATE_ACTION"
                and "dividend" in (e["details"] or "").lower()
                and (e["symbol"], "EX_DIVIDEND") in seen):
            continue
        key = (e["symbol"], e["event_type"])
        if key in seen:
            continue
        seen.add(key)
        stock_events.append(e)

    policy_cal, policy_note = load_policy_calendar()
    market_events = market_events_for_day(target_day, policy_cal)

    yf_note = "ok (get_earnings_dates + calendar + dividends)"
    if data_gaps:
        yf_note = (f"partial — {len(data_gaps)} sub-fetch failure(s), "
                   "see data_gaps (affected symbols may have unseen events)")
    if (policy_cal.get("nse_monthly_expiry") or {}).get("weekday") is None:
        policy_note += "; FNO expiry weekday missing -> FNO_EXPIRY events skipped"
    sources = {
        "yfinance_calendar": yf_note,
        "nse_corporate_actions": nse_note,
        "policy_calendar": policy_note,
        "history": f"yfinance {HISTORY_PERIOD} daily closes",
    }
    radar = assemble_radar(target_day, universe, sources, stock_events,
                           market_events, scanned, failed)
    radar["data_gaps"] = data_gaps
    return radar


def write_radar(radar):
    """Atomic rewrite of outputs/reports/event_radar.json."""
    path = output_path("event_radar.json", subdir="reports")
    write_json(str(path), radar)
    return path


def main():
    print("=" * 72)
    print("EVENT RADAR - known events for the NEXT trading session")
    print("(no direction prediction - Rule #65; |move| size context only)")
    print("=" * 72)

    radar = scan()
    path = write_radar(radar)

    print(f"Generated      : {radar['generated']}")
    print(f"For trading day: {radar['for_trading_day']}")
    print(f"Universe       : {radar['universe_size']} symbols "
          f"(scanned {radar['symbols_scanned']}, failed {len(radar['symbols_failed'])})")
    for s in radar["symbols_failed"]:
        print(f"  FAILED: {s}")
    print("-" * 72)

    print(f"STOCK EVENTS ({len(radar['stock_events'])}):")
    if not radar["stock_events"]:
        print("  (none known for tomorrow)")
    for e in radar["stock_events"]:
        h = e.get("history")
        ctx = (f"n={h['n_events']} avg|move| {h['avg_abs_move_pct']:.2f}%"
               if h else (e.get("history_note") or "no history"))
        print(f"  {e['symbol']:<12} {e['event_type']:<16} {e['event_date']}  {ctx}")

    print(f"MARKET EVENTS ({len(radar['market_events'])}):")
    if not radar["market_events"]:
        print("  (none known for tomorrow)")
    for e in radar["market_events"]:
        print(f"  {e['event_type']:<16} {e['event_date']}  {e['details'][:60]}")

    print("-" * 72)
    print("Sources:")
    for k, v in radar["sources"].items():
        print(f"  {k}: {v}")
    print(f"Artifact: {path}")
    print(f"Done {datetime.now().strftime('%Y-%m-%d %H:%M')}")


if __name__ == "__main__":
    main()
