"""
PROBABILITY BANDS — per-stock NEXT-DAY return bands from the HISTORICAL distribution.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

For every symbol in the shared event universe this computes EMPIRICAL probability
bands of realized next-day returns (68% = [16th, 84th] percentile, 95% = [2.5th,
97.5th]) from 3y of yfinance daily closes:
  * NORMAL band  = trailing NORMAL_EST_WINDOW (250) normal-day returns (past
    earnings reaction sessions excluded) — the band quoted on ordinary days.
  * EVENT band   = ALL past event-day returns in the window (min 8) — shown as
    the separate event-day distribution when tomorrow is a known event day.
This is EXACTLY the formula engines/validation/band_walkforward.py replays
forward (shared.return_bands.live_formula_walkforward) — the OOS artifact
validates what ships, not a cousin formula (12 Jun 2026 fix).

HONESTY (Rule #65 — locked):
  * Point prediction is BANNED. A band says "how wide tomorrow usually is",
    NEVER which way it goes. Every Hinglish message carries "Direction UNKNOWN"
    and passes shared.honesty_guard.assert_no_direction_claims before storage.
  * Every band carries its sample size n; below MIN_SAMPLE / MIN_EVENT_SAMPLE
    the band is refused (None + explicit note — Rule #30, never fabricate).
  * "% chance" wording is used ONLY while outputs/reports/band_walkforward_oos.json
    exists; without the artifact the message downgrades itself to "historical
    range ... OOS validation pending" (claim-without-artifact is INVALID).
  * Event days carry an explicit caution — measured OOS shows normal bands
    undercover on event days (~50% vs 68 expected, see the artifact).

No network at import time. All fetching happens inside functions; the math and
message builders are pure functions (testable offline).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date as date_cls, datetime, time as time_cls

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.event_universe import get_universe, yf_symbol
from shared.honesty_guard import assert_no_direction_claims
from shared.market_calendar import is_trading_day, next_trading_day, now_ist
from shared.market_data import fetch_history
from shared.paths import output_path, write_json
from shared.return_bands import (MIN_EVENT_SAMPLE, MIN_SAMPLE,
                                 NORMAL_EST_WINDOW, band_summary,
                                 daily_returns, split_event_normal)

ARTIFACT_NAME = "probability_bands.json"
OOS_ARTIFACT = "outputs/reports/band_walkforward_oos.json"
EVENT_RADAR_ARTIFACT = "event_radar.json"
RADAR_MISSING_NOTE = "event_radar.json not found — run event_radar first"
HISTORY_PERIOD = "3y"
EARNINGS_LOOKBACK = 28  # quarters x ~7y cap on get_earnings_dates rows
# Shortest history that can produce a band at all: MIN_SAMPLE returns need
# MIN_SAMPLE + 1 closes. Below this no band is possible for any split of the
# window, so the symbol is reported as failed instead of carrying a band-less row.
MIN_BARS = MIN_SAMPLE + 1
# The SAME cleaning contract engines/validation/band_walkforward.py applies to the
# same 3y window. The OOS artifact must replay the identical cleaned series, not a
# cousin of it (Rule #65) — so the required-column set is shared, not per-engine.
REQUIRED_COLS = ("Close", "High", "Low")

# Keys tolerated when reading event_radar.json stock_events entries.
# "event_date" FIRST — it is the key event_radar.py actually writes
# (12 Jun 2026 fix: it was missing, which made the date filter inert).
_DATE_KEYS = ("event_date", "reaction_session", "session_date",
              "expected_session", "date", "reaction_date")
_TYPE_KEYS = ("event_type", "type", "event", "kind")


# ---------------------------------------------------------------------------
# reaction_session_date — LOCKED shared contract (owned by engines.data.event_radar)
# ---------------------------------------------------------------------------

def _fallback_reaction_session_date(event_ts):
    """Local implementation of the locked reaction-session contract.

    Used ONLY while engines/data/event_radar.py is absent — the real module is
    preferred (imported below). Contract: time == 00:00 (date-only/unknown) or
    00:00 < time < 15:30 IST -> the date itself if it is a trading day, else the
    next trading day; time >= 15:30 IST -> the next trading session strictly
    after that date. Returns datetime.date.
    """
    ts = event_ts
    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if isinstance(ts, datetime):
        if ts.tzinfo is not None:
            ts = ts.replace(tzinfo=None)  # keep wall-clock (IST) time
        d, t = ts.date(), ts.time()
    elif isinstance(ts, date_cls):
        d, t = ts, time_cls(0, 0)
    else:
        raise ValueError(f"cannot map {type(event_ts).__name__} to a session date")
    if t >= time_cls(15, 30):
        return next_trading_day(d, 1).date()
    if is_trading_day(d):
        return d
    return next_trading_day(d, 1).date()


try:  # the contract's PUBLIC owner — prefer it whenever it exists
    from engines.data.event_radar import reaction_session_date
except Exception:  # radar module not built/importable yet — same locked contract
    reaction_session_date = _fallback_reaction_session_date


def compute_for_trading_day(now=None):
    """The trading session these bands apply to (post-close run -> next session).

    Clock is IST-explicit: on a UTC GitHub runner the
    post-close cron reads 10:15 by naive datetime.now() — that mapped the bands
    to the ALREADY-CLOSED session and made the live calibration tautological
    (0% returns always inside every band). now_ist() is the correct clock.
    """
    return reaction_session_date(now or now_ist())


# ---------------------------------------------------------------------------
# event_radar.json reading (graceful — missing radar never crashes the bands)
# ---------------------------------------------------------------------------

def load_event_radar(path=None):
    """Parse outputs/reports/event_radar.json -> dict, or None if absent/corrupt."""
    p = str(path) if path is not None else str(output_path(EVENT_RADAR_ARTIFACT, "reports"))
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def usable_radar(radar, target_day_iso):
    """(radar_or_None, note) — discard a stale radar instead of trusting it.

    A radar whose for_trading_day is BEFORE the bands' target session is
    yesterday's leftover (the radar step failed under '|| true' and the old
    artifact survived). Trusting it marks the wrong day as an event day
    (12 Jun 2026 fix). PURE.
    """
    if not isinstance(radar, dict):
        return None, RADAR_MISSING_NOTE
    rd = str(radar.get("for_trading_day") or "")[:10]
    if rd and rd < str(target_day_iso):
        return None, (f"event_radar.json stale (for_trading_day {rd} < "
                      f"{target_day_iso}) — discarded, run event_radar first")
    return radar, None


def tomorrow_event_for(symbol, radar, target_day_iso):
    """(has_event_tomorrow, event_type) for *symbol* from a parsed radar dict.

    PURE — the radar dict (or None) is passed in. Tolerant to stock_events being
    a list of {"symbol": ...} rows or a dict keyed by symbol. An entry counts
    ONLY when its event_date (or alias) matches *target_day_iso*; an entry with
    no date field counts only when the radar's own for_trading_day matches
    (12 Jun 2026 fix — the old unconditional no-date fallback made the date
    filter inert against real radar artifacts).
    """
    if not isinstance(radar, dict):
        return False, None
    radar_day = str(radar.get("for_trading_day") or "")[:10]
    events = radar.get("stock_events")
    rows = []
    if isinstance(events, dict):
        val = events.get(symbol)
        if isinstance(val, list):
            rows = [r for r in val if isinstance(r, dict)]
        elif isinstance(val, dict):
            rows = [val]
    elif isinstance(events, list):
        rows = [r for r in events if isinstance(r, dict) and r.get("symbol") == symbol]
    for row in rows:
        row_date = None
        for key in _DATE_KEYS:
            v = row.get(key)
            if v:
                row_date = str(v)[:10]
                break
        matches = (row_date == str(target_day_iso)
                   or (row_date is None and radar_day == str(target_day_iso)))
        if matches:
            etype = None
            for key in _TYPE_KEYS:
                if row.get(key):
                    etype = str(row[key])
                    break
            return True, etype
    return False, None


# ---------------------------------------------------------------------------
# Pure math + message builders (network-free, unit-tested)
# ---------------------------------------------------------------------------

def _fmt(v):
    """Rule #23 number format: 2 decimals, explicit +/- sign on positives."""
    return f"{float(v):+.2f}"


OOS_MAX_AGE_DAYS = 45   # weekly refresh -> 45d stale = 6+ missed runs


def oos_is_usable(oos, now=None):
    """(usable, reason) — the OOS artifact may license a '% chance' claim ONLY
    when it actually SUPPORTS one (Rule #65): verdict.bands_honest_68/95 True
    AND it is fresh (<45d). A 52%-coverage or month-stale artifact must NOT keep
    the '68% chance' wording alive.
    """
    if not isinstance(oos, dict):
        return False, "no artifact"
    agg = (oos.get("aggregate") or {}).get("band68") or {}
    if agg.get("coverage_pct") is None:
        return False, "artifact has no coverage"
    verdict = oos.get("verdict") or {}
    if not (verdict.get("bands_honest_68") is True
            and verdict.get("bands_honest_95") is True):
        return False, "verdict not honest (coverage below stated probability)"
    gen = str(oos.get("generated") or "")[:10]
    try:
        age = ((now or now_ist()).date()
               - datetime.strptime(gen, "%Y-%m-%d").date()).days
        if age > OOS_MAX_AGE_DAYS:
            return False, f"artifact stale ({age}d > {OOS_MAX_AGE_DAYS}d)"
    except Exception:
        return False, "artifact generated-date unreadable"
    return True, "fresh + honest"


def load_oos_info(path=None, now=None):
    """Walk-forward OOS artifact summary for message wording, or None.

    None => the '% chance' phrasing is NOT allowed (claim-without-artifact is
    invalid under Rule #65); messages downgrade to 'historical range ...
    OOS validation pending'. None is also returned when the artifact exists but
    its own verdict says coverage is NOT honest, or it is stale
    (the claim must die when the artifact stops supporting it). PURE given a path.
    """
    p = str(path) if path is not None else os.path.join(_ROOT, OOS_ARTIFACT)
    try:
        with open(p, encoding="utf-8") as f:
            oos = json.load(f)
    except Exception:
        return None
    usable, _reason = oos_is_usable(oos, now=now)
    if not usable:
        return None
    agg = (oos.get("aggregate") or {}).get("band68") or {}
    evb = (oos.get("event_band") or {}).get("band68") or {}
    ev_validated = (oos.get("verdict") or {}).get("event_band_validated") is True
    return {
        "generated": oos.get("generated"),
        "agg68": agg.get("coverage_pct"),
        "agg_n": agg.get("n"),
        # only surface the event-band coverage as a validation when it earned it
        "event68": evb.get("coverage_pct") if ev_validated else None,
        "event_n": evb.get("n") if ev_validated else None,
    }


def build_band_message(symbol, normal, event, tomorrow_is_event_day, event_type=None,
                       n_normal=None, n_event=None, oos_info=None):
    """PURE Hinglish band message. Always ends with 'Direction UNKNOWN.'

    normal/event are band_summary dicts ({'n','band68','band95','median'}) or
    None when the sample floor refused a band. oos_info (load_oos_info) gates
    the '% chance' wording: no artifact => 'historical range ... pending'.
    """
    if normal is None:
        n_txt = f"n={int(n_normal)}" if n_normal is not None else "n unknown"
        msg = (f"{symbol}: normal-day sample insufficient ({n_txt}, "
               f"need {MIN_SAMPLE}) — band nahi banaya (yfinance {HISTORY_PERIOD}). "
               "Direction UNKNOWN.")
        return assert_no_direction_claims(msg)
    lo, hi = normal["band68"]
    lo2, hi2 = normal["band95"]
    if oos_info is not None:
        msg = (f"{symbol}: 68% chance kal {_fmt(lo)}% se {_fmt(hi)}% ke beech, "
               f"95% chance {_fmt(lo2)}% se {_fmt(hi2)}% "
               f"(n={normal['n']} normal days, yfinance {HISTORY_PERIOD}; "
               f"OOS-validated {oos_info['agg68']}% @ n={oos_info['agg_n']}).")
    else:
        msg = (f"{symbol}: historical 68% range kal {_fmt(lo)}% se {_fmt(hi)}%, "
               f"95% range {_fmt(lo2)}% se {_fmt(hi2)}% "
               f"(n={normal['n']} normal days, yfinance {HISTORY_PERIOD}; "
               f"OOS validation pending — '% chance' claim nahi).")
    if tomorrow_is_event_day:
        shown_type = str(event_type or "event").replace("_", "-")
        if event is not None:
            elo, ehi = event["band68"]
            if oos_info is not None and oos_info.get("event68") is not None:
                ev_src = (f"event-band OOS coverage {oos_info['event68']}% "
                          f"@ n={oos_info['event_n']}")
            else:
                ev_src = "event-band OOS pending"
            msg += (f" Kal {shown_type} hai — event-day distribution "
                    f"(pichle {event['n']} events): 68% range {_fmt(elo)}% se "
                    f"{_fmt(ehi)}% ({ev_src}). Event-days pe normal band kam "
                    f"reliable hai.")
        else:
            ne_txt = f"n={int(n_event)}" if n_event is not None else "n unknown"
            msg += (f" Kal {shown_type} hai — event-day sample chhota ({ne_txt}, "
                    f"need {MIN_EVENT_SAMPLE}); dhyan: event-days pe normal band "
                    f"kam reliable hai (measured OOS ~50% vs 68 expected).")
    msg += " Direction UNKNOWN."
    return assert_no_direction_claims(msg)


def past_reaction_dates(earnings_ts, now=None):
    """Map PAST earnings timestamps to reaction-session dates (set of date)."""
    now = now or datetime.now()
    out = set()
    for ts in earnings_ts:
        try:
            if ts >= now:
                continue  # future earnings cannot be in the realized history
            out.add(reaction_session_date(ts))
        except Exception:
            continue  # one bad timestamp never kills the symbol
    return out


def build_stock_entry(symbol, closes, close_dates, event_reaction_dates,
                      tomorrow_is_event_day, event_type=None, radar_note=None,
                      oos_info=None):
    """PURE per-stock entry: split event/normal returns, band both, message.

    closes: list of float closes; close_dates: aligned list of datetime.date;
    event_reaction_dates: set of datetime.date (past earnings reaction sessions).

    FORMULA (must stay identical to shared.return_bands.live_formula_walkforward,
    which the OOS artifact replays — Rule #65):
      normal band = trailing NORMAL_EST_WINDOW normal-day returns (min MIN_SAMPLE)
      event band  = ALL past event-day returns in window (min MIN_EVENT_SAMPLE)
    """
    returns = daily_returns(closes)
    return_dates = close_dates[1:]  # the date each return REALIZED on
    event_r, normal_r = split_event_normal(return_dates, returns, event_reaction_dates)
    normal = band_summary(normal_r[-NORMAL_EST_WINDOW:], min_n=MIN_SAMPLE)
    event = band_summary(event_r, min_n=MIN_EVENT_SAMPLE)
    notes = []
    if event is None:
        notes.append(f"event-day sample insufficient (n={int(event_r.size)}, "
                     f"need {MIN_EVENT_SAMPLE})")
    if radar_note:
        notes.append(radar_note)
    applicable = "event" if (tomorrow_is_event_day and event is not None) else "normal"
    hinglish = build_band_message(symbol, normal, event, tomorrow_is_event_day,
                                  event_type=event_type,
                                  n_normal=int(normal_r.size),
                                  n_event=int(event_r.size),
                                  oos_info=oos_info)
    return {
        "symbol": symbol,
        "last_close": round(float(closes[-1]), 2),
        "last_close_date": close_dates[-1].isoformat(),
        "n_normal": int(normal_r.size),
        "n_event": int(event_r.size),
        "normal": normal,
        "event": event,
        "event_note": "; ".join(notes) if notes else None,
        "tomorrow_is_event_day": bool(tomorrow_is_event_day),
        "applicable": applicable,
        "hinglish": hinglish,
    }


# ---------------------------------------------------------------------------
# Fetch (network — inside functions only) + artifact
# ---------------------------------------------------------------------------

def fetch_stock_history(symbol):
    """(closes, close_dates, earnings_ts) for one symbol.

    A2/M2: the bars come through the validated read boundary (shared.market_data)
    instead of a raw vendor pull. A published band is a percentile of THESE returns,
    and band_calibration_tracker later grades the published number against a real
    close — so one NaN/zero bar would widen (or narrow) a width band and then be
    permanently written into the calibration record.

    Both `closes` and `close_dates` are read off the CLEANED frame, so every
    downstream count (n_normal / n_event) and every band width is computed over
    exactly the rows that survived validation — never a stale raw row count.

    ticker= (rather than symbol + suffix) keeps the shared.event_universe.yf_symbol
    mapping the single owner of symbol -> yfinance ticker.
    """
    h = fetch_history(symbol, ticker=yf_symbol(symbol), period=HISTORY_PERIOD,
                      required=REQUIRED_COLS, min_rows=MIN_BARS)
    if h is None:
        raise ValueError(f"no usable {HISTORY_PERIOD} history from yfinance "
                         f"(need >= {MIN_BARS} clean sessions)")
    closes = [float(c) for c in h["Close"].values]
    close_dates = [ts.date() for ts in h.index.to_pydatetime()]
    earnings_ts = []
    try:
        import yfinance as yf  # lazy: keeps this module cheap to import (CI smoke)
        ed = yf.Ticker(yf_symbol(symbol)).get_earnings_dates(limit=EARNINGS_LOOKBACK)
        if ed is not None:
            for ts in ed.index:
                pdt = ts.to_pydatetime()
                if pdt.tzinfo is not None:
                    pdt = pdt.replace(tzinfo=None)  # keep wall-clock time
                earnings_ts.append(pdt)
    except Exception:
        earnings_ts = []  # honest degradation: all days treated as normal
    return closes, close_dates, earnings_ts


def write_json_atomic(obj, path):
    """Crash-safe artifact write: tmp file + os.replace (atomic on Windows)."""
    path = str(path)
    write_json(path, obj)


def generate(now=None, write=True):
    """Build the full probability_bands.json artifact (network). IST clock."""
    now = now or now_ist()
    universe = get_universe()
    target_iso = compute_for_trading_day(now).isoformat()
    radar, radar_note = usable_radar(load_event_radar(), target_iso)
    oos_info = load_oos_info()
    stocks, failed = [], []
    for symbol in universe["symbols"]:
        try:
            closes, close_dates, earnings_ts = fetch_stock_history(symbol)
            reaction_dates = past_reaction_dates(earnings_ts, now)
            has_event, etype = tomorrow_event_for(symbol, radar, target_iso)
            stocks.append(build_stock_entry(
                symbol, closes, close_dates, reaction_dates,
                has_event, event_type=etype, radar_note=radar_note,
                oos_info=oos_info))
        except Exception as e:  # one bad symbol never kills the run
            failed.append({"symbol": symbol, "error": f"{type(e).__name__}: {e}"})
    artifact = {
        "generated": now.strftime("%Y-%m-%d %H:%M"),
        "for_trading_day": target_iso,
        "window": f"{HISTORY_PERIOD} daily closes (yfinance)",
        "method": ("empirical percentiles [16,84]=68% / [2.5,97.5]=95% of realized "
                   "next-day returns — no model, no direction"),
        "estimation_formula": {
            "normal_band": (f"trailing {NORMAL_EST_WINDOW} normal-day returns "
                            f"(min {MIN_SAMPLE}; event reaction days excluded)"),
            "event_band": (f"all past event-day returns in {HISTORY_PERIOD} window "
                           f"(min {MIN_EVENT_SAMPLE})"),
            "oos_replay": "shared.return_bands.live_formula_walkforward (same code path)",
        },
        "radar_status": radar_note or "event_radar.json fresh",
        "oos_status": ("artifact loaded" if oos_info is not None
                       else "MISSING — '% chance' wording disabled (Rule #65)"),
        "stocks": stocks,
        "symbols_failed": failed,
        "oos_artifact": OOS_ARTIFACT,
        "honesty": {
            "rule": "Rule #65",
            "note": ("bands = historical distribution, NOT prediction; "
                     "har number ke saath n + source"),
        },
    }
    if write:
        write_json_atomic(artifact, output_path(ARTIFACT_NAME, "reports"))
    return artifact


def main():
    print("=" * 90)
    print("PROBABILITY BANDS - next-day return bands (historical distribution, NOT prediction)")
    print("=" * 90)
    print(f"Run: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    art = generate()
    print(f"For trading day: {art['for_trading_day']}   stocks: {len(art['stocks'])}")
    print("-" * 90)
    print(f"{'Symbol':<12}{'Close':>10}{'n':>6}  {'68% band':>20}  {'95% band':>20}"
          f"  {'Evt?':>5}  {'Use':>6}")
    print("-" * 90)
    for s in art["stocks"]:
        nb = s["normal"]
        if nb:
            b68 = f"{nb['band68'][0]:+.2f}% .. {nb['band68'][1]:+.2f}%"
            b95 = f"{nb['band95'][0]:+.2f}% .. {nb['band95'][1]:+.2f}%"
        else:
            b68 = b95 = "insufficient n"
        ev = "yes" if s["tomorrow_is_event_day"] else "no"
        print(f"{s['symbol']:<12}{s['last_close']:>10.2f}{s['n_normal']:>6}  "
              f"{b68:>20}  {b95:>20}  {ev:>5}  {s['applicable']:>6}")
    if art["symbols_failed"]:
        print(f"Failed: {[f['symbol'] for f in art['symbols_failed']]}")
    print("-" * 90)
    print("Direction UNKNOWN for every stock - bands describe width only, never direction.")
    print(f"Artifact: outputs/reports/{ARTIFACT_NAME}")


if __name__ == "__main__":
    main()
