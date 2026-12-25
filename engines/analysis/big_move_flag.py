"""
BIG MOVE FLAG — honest volatility-only "kal bada move ho sakta hai" flag.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

Flags symbols whose realized volatility regime is EXPANDING (ATR14/ATR50 >= 1.25,
shared.return_bands threshold) and/or that face a known event next session (from
outputs/reports/event_radar.json), and optionally decorates already-flagged names
with NSE ATM implied volatility (best effort — NSE blocks scripts routinely).

HONESTY (Rule #65 — locked):
  * This forecasts move WIDTH probability only. Direction is NEVER claimed —
    every message says "DIRECTION UNKNOWN" and passes shared.honesty_guard
    before being stored in the artifact.
  * IV is optional decoration; failure is recorded as "iv_source": "unavailable",
    never fabricated (Rule #30). Missing event_radar.json degrades gracefully.

No network at import time; all fetching inside functions. flag_reasons /
flag_level / build_flag_message are pure functions (unit-tested offline).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.event_universe import get_universe, yf_symbol
from shared.honesty_guard import assert_no_direction_claims
from shared.market_calendar import now_ist
from shared.market_data import fetch_history
from shared.paths import output_path
from shared.return_bands import (ATR_EXPANSION_THRESHOLD, ATR_SLOW,
                                 atr_expansion_ratio)
from engines.analysis.probability_bands import (compute_for_trading_day,
                                                load_event_radar,
                                                tomorrow_event_for,
                                                usable_radar,
                                                write_json_atomic)

ARTIFACT_NAME = "big_move_flags.json"
HISTORY_PERIOD = "1y"
MAX_IV_LOOKUPS = 8  # only for symbols already ELEVATED/HIGH — never required
# Shortest history the statistic can be computed from: atr_expansion_ratio needs
# ATR_SLOW + 1 bars (it refuses below that). Anything shorter is reported as a
# failed symbol, never silently counted as "no volatility expansion".
MIN_BARS = ATR_SLOW + 1

NSE_WARMUP_URL = "https://www.nseindia.com/option-chain"
NSE_OC_URL = "https://www.nseindia.com/api/option-chain-equities?symbol={sym}"
NSE_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/option-chain",
}


# ---------------------------------------------------------------------------
# Pure logic (network-free, unit-tested)
# ---------------------------------------------------------------------------

def flag_reasons(atr_ratio, has_event_tomorrow, event_type=None):
    """PURE: list of honest width-only reasons (may be empty)."""
    reasons = []
    if atr_ratio is not None and atr_ratio >= ATR_EXPANSION_THRESHOLD:
        reasons.append(f"vol expanding (ATR14/ATR50={atr_ratio:.2f})")
    if has_event_tomorrow:
        reasons.append(f"kal {event_type or 'event'} hai")
    return reasons


def flag_level(reasons):
    """PURE: 2+ reasons -> HIGH, 1 -> ELEVATED, 0 -> NORMAL."""
    if len(reasons) >= 2:
        return "HIGH"
    if len(reasons) == 1:
        return "ELEVATED"
    return "NORMAL"


def build_flag_message(symbol, level, reasons):
    """PURE Hinglish flag message — width forecast only, direction never."""
    detail = "; ".join(reasons) if reasons else "koi specific flag nahi"
    msg = (f"{symbol}: kal bade move ki sambhavna {level} ({detail}). "
           "DIRECTION UNKNOWN — yeh sirf volatility-width forecast hai.")
    return assert_no_direction_claims(msg)


# ---------------------------------------------------------------------------
# Fetch (network — inside functions only)
# ---------------------------------------------------------------------------

def fetch_atr_ratio(symbol):
    """Latest ATR(14)/ATR(50) ratio from 1y daily OHLC. Raises if unusable.

    A2/M2: bars come through the validated read boundary (shared.market_data)
    instead of a raw vendor pull. Wilder's true range subtracts High/Low/prev-Close
    directly, so a single NaN or zero bar propagates into the ATR ratio — and
    that ratio is what decides whether a symbol is flagged ELEVATED/HIGH, which
    then feeds the band/calibration chain. required= names exactly the three
    columns true_range reads; min_rows is the ATR(50) lookback.

    ticker= (rather than symbol + suffix) so index-style universe symbols keep
    resolving through shared.event_universe.yf_symbol, which owns that mapping.
    """
    h = fetch_history(symbol, ticker=yf_symbol(symbol), period=HISTORY_PERIOD,
                      required=("High", "Low", "Close"), min_rows=MIN_BARS)
    if h is None:
        raise ValueError(f"no usable {HISTORY_PERIOD} history from yfinance "
                         f"(need >= {MIN_BARS} clean sessions for ATR({ATR_SLOW}))")
    return atr_expansion_ratio(h["High"].values.astype(float),
                               h["Low"].values.astype(float),
                               h["Close"].values.astype(float))


def _make_nse_session():
    """Warmed-up requests session for NSE (cookie dance). None on failure."""
    try:
        import requests
        s = requests.Session()
        s.headers.update(NSE_HEADERS)
        s.get(NSE_WARMUP_URL, timeout=10)
        return s
    except Exception:
        return None


def fetch_atm_iv(symbol, session=None):
    """Best-effort ATM IV from the NSE option chain. Returns (iv|None, note).

    Total try/except — NSE blocks unauthenticated scripts often; this NEVER
    raises and is NEVER required for the flag itself.
    """
    try:
        import requests
        from urllib.parse import quote
        s = session
        if s is None:
            s = requests.Session()
            s.headers.update(NSE_HEADERS)
            s.get(NSE_WARMUP_URL, timeout=10)  # cookie warmup
        r = s.get(NSE_OC_URL.format(sym=quote(symbol)), timeout=10)
        r.raise_for_status()
        records = (r.json() or {}).get("records") or {}
        underlying = float(records.get("underlyingValue") or 0)
        rows = records.get("data") or []
        if underlying <= 0 or not rows:
            return None, "NSE option chain empty"
        best_iv, best_diff = None, None
        for row in rows:
            strike = row.get("strikePrice")
            if strike is None:
                continue
            ivs = []
            for leg in ("CE", "PE"):
                iv = (row.get(leg) or {}).get("impliedVolatility")
                if iv:
                    ivs.append(float(iv))
            if not ivs:
                continue
            diff = abs(float(strike) - underlying)
            if best_diff is None or diff < best_diff:
                best_diff, best_iv = diff, sum(ivs) / len(ivs)
        if best_iv is not None and best_iv > 0:
            return round(float(best_iv), 2), "NSE option-chain ATM CE/PE avg"
        return None, "no usable ATM IV in NSE chain"
    except Exception as e:
        return None, f"unavailable ({type(e).__name__})"


# ---------------------------------------------------------------------------
# Artifact
# ---------------------------------------------------------------------------

def generate(now=None, write=True):
    """Build the full big_move_flags.json artifact (network). IST clock;
    stale radar discarded instead of trusted (12 Jun 2026 fix)."""
    now = now or now_ist()
    universe = get_universe()
    target_iso = compute_for_trading_day(now).isoformat()
    radar, _radar_note = usable_radar(load_event_radar(), target_iso)
    counts = {"HIGH": 0, "ELEVATED": 0, "NORMAL": 0}
    flags, failed = [], []
    for symbol in universe["symbols"]:
        try:
            ratio = fetch_atr_ratio(symbol)
        except Exception as e:  # one bad symbol never kills the run
            failed.append({"symbol": symbol, "error": f"{type(e).__name__}: {e}"})
            continue
        has_event, etype = tomorrow_event_for(symbol, radar, target_iso)
        reasons = flag_reasons(ratio, has_event, etype)
        level = flag_level(reasons)
        counts[level] += 1
        if level == "NORMAL":
            continue
        flags.append({
            "symbol": symbol,
            "level": level,
            "atr_ratio": round(float(ratio), 3) if ratio is not None else None,
            "reasons": reasons,
            "direction": "UNKNOWN",
            "hinglish": build_flag_message(symbol, level, reasons),
        })

    iv_note = "not attempted (no flagged symbols)"
    if flags:
        session = _make_nse_session()
        attempted = found = 0
        for entry in flags:
            if attempted >= MAX_IV_LOOKUPS:
                break
            iv, src = fetch_atm_iv(entry["symbol"], session)
            attempted += 1
            if iv is not None:
                entry["atm_iv"] = float(iv)
                entry["iv_source"] = src
                found += 1
            else:
                entry["iv_source"] = "unavailable"
        iv_note = (f"NSE option-chain tried for {attempted} flagged symbols, "
                   f"ATM IV found for {found}")

    artifact = {
        "generated": now.strftime("%Y-%m-%d %H:%M"),
        "for_trading_day": target_iso,
        "method": (f"ATR(14)/ATR(50) expansion >= {ATR_EXPANSION_THRESHOLD} + "
                   "known pre-event flag (+ NSE IV when available)"),
        "flags": flags,
        "counts": counts,
        "symbols_failed": failed,
        "sources": {
            "prices": "yfinance 1y daily OHLC",
            "events": (_radar_note if radar is None
                       else "outputs/reports/event_radar.json"),
            "iv": iv_note,
        },
        "honesty": {
            "rule": "Rule #65",
            "note": "volatility forecast only — direction kabhi nahi",
        },
    }
    if write:
        write_json_atomic(artifact, output_path(ARTIFACT_NAME, "reports"))
    return artifact


def main():
    print("=" * 74)
    print("BIG MOVE FLAGS - volatility-width forecast only (Rule #65)")
    print("=" * 74)
    print(f"Run: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    art = generate()
    c = art["counts"]
    print(f"For trading day: {art['for_trading_day']}")
    print(f"Counts: HIGH={c['HIGH']}  ELEVATED={c['ELEVATED']}  NORMAL={c['NORMAL']}")
    if not art["flags"]:
        print("No ELEVATED/HIGH flags today.")
    for f in art["flags"]:
        ratio = f["atr_ratio"]
        ratio_s = f"{ratio:.2f}" if ratio is not None else "n/a"
        iv = f.get("atm_iv")
        iv_s = f"  IV={iv:.1f}%" if iv is not None else ""
        reasons = "; ".join(f["reasons"]).encode("ascii", "replace").decode()
        print(f"  {f['symbol']:<12} {f['level']:<9} ATRratio={ratio_s}{iv_s}  [{reasons}]")
    if art["symbols_failed"]:
        print(f"Failed: {[x['symbol'] for x in art['symbols_failed']]}")
    print("-" * 74)
    print("DIRECTION UNKNOWN for every flag - width only, never direction.")
    print(f"Artifact: outputs/reports/{ARTIFACT_NAME}")


if __name__ == "__main__":
    main()
