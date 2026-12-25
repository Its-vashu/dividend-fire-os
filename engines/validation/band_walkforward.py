"""
BAND WALKFORWARD — the OOS artifact that legitimizes probability-band claims.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

Rule #65: NO accuracy/coverage claim is valid without an out-of-sample artifact
file. This module IS that artifact for the band system. For every universe stock
it replays the EXACT live estimator forward day by day over 3 years
(shared.return_bands.live_formula_walkforward — the same code path
probability_bands.py quotes from):
  * normal days -> band from the trailing 250 NORMAL-day returns (min 30)
  * event days  -> band from ALL prior EVENT-day returns (min 8, else skipped)
Each band is estimated ONLY from data strictly BEFORE the test day. A fixed
250-session UNCONDITIONAL window is also reported (unconditional_reference)
for comparison — it is NOT the live formula (12 Jun 2026 formula-match fix:
validating a cousin formula legitimizes nothing).

ALIGNMENT (locked): with prices p[0..m] on dates d[0..m], return r[k] =
p[k+1]/p[k]-1 REALIZES on d[k+1]. The big-move flag for r[t] uses ATR computed
through price index t (information available at d[t], i.e. BEFORE realization).

Also checks the big-move flag (ATR14/ATR50 >= 1.25): flagged days must show a
genuinely larger average |move| than unflagged days (lift >= 1.2) or the flag
is declared uninformative.

HONESTY:
  - Never predicts direction — checks band WIDTH + volatility flag only.
    Direction UNKNOWN always; there is no direction field in this artifact.
  - Every coverage block carries its n; failed symbols are listed with reasons,
    never silently dropped (Rule #30).
  - Earnings reaction sessions come from
    engines.data.event_radar.reaction_session_date (shared contract); a
    documented fallback implements the identical contract if that module is
    absent, so this artifact can still be produced.

Artifact: outputs/reports/band_walkforward_oos.json
Run:      python engines/validation/band_walkforward.py
"""
from __future__ import annotations

import os, sys
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path: sys.path.insert(0, _ROOT)

import json
from datetime import datetime, date, time

import numpy as np

from shared.event_universe import get_universe, yf_symbol
from shared.market_data import fetch_history
from shared.paths import output_path, write_json
from shared.return_bands import (ATR_EXPANSION_THRESHOLD, ATR_FAST, ATR_SLOW,
                                 MIN_EVENT_SAMPLE, MIN_SAMPLE,
                                 NORMAL_EST_WINDOW, atr, coverage_pct,
                                 daily_returns, live_formula_walkforward,
                                 walkforward_coverage)

EST_WINDOW = NORMAL_EST_WINDOW   # unconditional-reference window (= live window)
HISTORY_PERIOD = "3y"     # daily closes pulled per symbol
ARTIFACT = "band_walkforward_oos.json"
EVENT_BAND_MIN_N = 100    # pooled event-day tests needed before the event band
                          # may be called validated (small-n verdicts are noise)

VERDICT_NOTE = ("bands legitimate ONLY if coverage matches stated probability; "
                "flag legitimate ONLY if flagged days actually move more; "
                "event band validated ONLY at n>=100 pooled event-day tests")
HONESTY_RULE = ("Rule #65 — yeh file hi accuracy claim ka artifact hai; "
                "iske bina koi band/flag claim INVALID")


# ---------------------------------------------------------------- json helpers
def _jsonable(obj):
    """Recursively cast numpy types so json.dump never chokes (locked convention)."""
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return [_jsonable(v) for v in obj.tolist()]
    return obj


# ------------------------------------------------- event session date (contract)
def _fallback_reaction_session_date(event_ts):
    """Identical contract to engines.data.event_radar.reaction_session_date:
    time < 15:30 IST (incl. 00:00 date-only) -> the date itself if trading day
    else next trading day; time >= 15:30 -> next trading session strictly after.
    """
    from shared.market_calendar import is_trading_day, next_trading_day
    if isinstance(event_ts, datetime):
        d, t = event_ts.date(), event_ts.time()
    elif isinstance(event_ts, date):
        d, t = event_ts, time(0, 0)
    else:  # pandas Timestamp etc.
        d, t = event_ts.date(), event_ts.time()
    if t >= time(15, 30):
        return next_trading_day(d, 1).date()
    if is_trading_day(d):
        return d
    return next_trading_day(d, 1).date()


def _reaction_session_date(event_ts):
    """Prefer the shared-contract owner; fall back to the local twin if absent."""
    try:
        from engines.data.event_radar import reaction_session_date
        return reaction_session_date(event_ts)
    except ImportError:
        return _fallback_reaction_session_date(event_ts)


# ---------------------------------------------------------------- pure OOS core
def oos_symbol_stats(dates, closes, highs, lows, event_dates,
                     est_window=EST_WINDOW, atr_fast=ATR_FAST, atr_slow=ATR_SLOW,
                     threshold=ATR_EXPANSION_THRESHOLD):
    """Walk-forward OOS stats for one symbol. PURE — fully testable offline.

    dates: list of datetime.date for prices p[0..m] (aligned with closes).
    event_dates: set of datetime.date expected to react (earnings sessions).
    Returns a dict carrying BOTH estimators, or None if nothing was testable:
      "live"      -> live_formula_walkforward result (THE formula that ships)
      unconditional-reference + ATR-flag arrays (empty when history < est_window)
    """
    closes = np.asarray(closes, dtype=float)
    r = daily_returns(closes)
    ev = set(event_dates or [])
    realize_all = dates[1:]                       # r[k] realizes on d[k+1]
    is_event_all = np.array([d in ev for d in realize_all], dtype=bool)

    live = live_formula_walkforward(r, is_event_all)
    wf = walkforward_coverage(r, est_window=est_window)
    if live is None and wf is None:
        return None

    if wf is not None:
        idx = wf["indices"]                       # return-space test indices t
        realize_dates = [dates[t + 1] for t in idx]
        event_mask = np.array([d in ev for d in realize_dates], dtype=bool)
        # Flag for r[t]: ATR ratio through price index t (known at d[t], pre-realization)
        a_fast = atr(highs, lows, closes, atr_fast)
        a_slow = atr(highs, lows, closes, atr_slow)
        ratios = np.full(idx.shape, np.nan)
        for i, t in enumerate(idx):
            if np.isfinite(a_fast[t]) and np.isfinite(a_slow[t]) and a_slow[t] > 0:
                ratios[i] = a_fast[t] / a_slow[t]
        flag_valid = np.isfinite(ratios)
        flag_mask = flag_valid & (ratios >= threshold)
        inside68, inside95 = wf["inside68"], wf["inside95"]
        abs_returns = np.abs(r[idx])
        oos_dates = realize_dates
    else:  # history shorter than the reference window — live formula only
        empty_b = np.zeros(0, dtype=bool)
        inside68 = inside95 = event_mask = flag_mask = flag_valid = empty_b
        abs_returns = np.zeros(0, dtype=float)
        oos_dates = []

    return {
        "n_oos": int(live["indices"].size) if live is not None else 0,
        "live": live,
        "inside68": inside68,
        "inside95": inside95,
        "event_mask": event_mask,
        "flag_mask": flag_mask,
        "flag_valid": flag_valid,
        "abs_returns": abs_returns,
        "oos_dates": oos_dates,
    }


def build_verdict(cov68_pct, cov95_pct, lift, event_cov68=None, event_n=0):
    """Honesty verdict booleans (None inputs => False, never a free pass).

    cov68/cov95 are the LIVE-formula pooled coverages (what ships). The event
    band gets its own verdict, gated on EVENT_BAND_MIN_N pooled tests.
    """
    return {
        "bands_honest_68": bool(cov68_pct is not None and abs(cov68_pct - 68.0) <= 5.0),
        "bands_honest_95": bool(cov95_pct is not None and abs(cov95_pct - 95.0) <= 3.0),
        "event_band_validated": bool(event_cov68 is not None
                                     and event_n >= EVENT_BAND_MIN_N
                                     and abs(event_cov68 - 68.0) <= 10.0),
        "flag_informative": bool(lift is not None and lift >= 1.2),
        "note": VERDICT_NOTE,
    }


def _cov_block(mask, expected):
    blk = coverage_pct(mask)
    blk["expected"] = expected
    return blk


def build_walkforward_report(per_symbol, symbols_failed, est_window=EST_WINDOW,
                             threshold=ATR_EXPANSION_THRESHOLD):
    """PURE: {symbol: oos_symbol_stats(...)} -> full artifact dict.

    Headline blocks (aggregate / normal_band / event_band) come from the LIVE
    formula replay; the fixed-window unconditional test is kept under
    unconditional_reference for comparison only (12 Jun 2026 formula-match fix).
    """
    in68_l, in95_l, ev_l, flag_l, valid_l, abs_l = [], [], [], [], [], []
    lv68_l, lv95_l, lvev_l = [], [], []
    lv_skipped = 0
    per_stock = []
    for sym in sorted(per_symbol):
        st = per_symbol[sym]
        in68_l.append(st["inside68"])
        in95_l.append(st["inside95"])
        ev_l.append(st["event_mask"])
        flag_l.append(st["flag_mask"])
        valid_l.append(st["flag_valid"])
        abs_l.append(st["abs_returns"])
        lv = st.get("live")
        if lv is not None:
            lv68_l.append(lv["inside68"])
            lv95_l.append(lv["inside95"])
            lvev_l.append(lv["is_event"])
            lv_skipped += int(lv["skipped_event_days"])
            per_stock.append({
                "symbol": sym,
                "n_oos_days": int(lv["indices"].size),
                "cov68_pct": coverage_pct(lv["inside68"])["coverage_pct"],
                "cov95_pct": coverage_pct(lv["inside95"])["coverage_pct"],
            })
        else:
            per_stock.append({"symbol": sym, "n_oos_days": 0,
                              "cov68_pct": None, "cov95_pct": None})

    def _cat(arrs, dtype):
        return np.concatenate(arrs) if arrs else np.zeros(0, dtype=dtype)

    # ---- LIVE formula (headline — this is what probability_bands ships)
    lv68 = _cat(lv68_l, bool)
    lv95 = _cat(lv95_l, bool)
    lvev = _cat(lvev_l, bool)
    agg68, agg95 = _cov_block(lv68, 68), _cov_block(lv95, 95)
    ev_band68 = _cov_block(lv68[lvev], 68)

    # ---- Unconditional fixed-window reference (NOT the live formula)
    in68 = _cat(in68_l, bool)
    in95 = _cat(in95_l, bool)
    event = _cat(ev_l, bool)
    flags = _cat(flag_l, bool)
    valid = _cat(valid_l, bool)
    absr = _cat(abs_l, float)

    # Big-move flag: compare |move| on flagged vs unflagged days (valid ratio only)
    v_abs, v_flag = absr[valid], flags[valid]
    n_flag, n_norm = int(v_flag.sum()), int((~v_flag).sum())
    flag_avg = round(float(np.mean(v_abs[v_flag])), 3) if n_flag else None
    norm_avg = round(float(np.mean(v_abs[~v_flag])), 3) if n_norm else None
    lift = (round(flag_avg / norm_avg, 3)
            if flag_avg is not None and norm_avg not in (None, 0) else None)

    return {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "method": {
            "formula": ("LIVE formula replay (shared.return_bands."
                        "live_formula_walkforward): normal band = trailing "
                        f"{NORMAL_EST_WINDOW} normal-day returns (min {MIN_SAMPLE}); "
                        f"event band = all prior event-day returns (min {MIN_EVENT_SAMPLE})"),
            "normal_window_sessions": int(NORMAL_EST_WINDOW),
            "history": "3y daily closes (yfinance)",
            "oos_definition": ("bands estimated ONLY from data strictly before "
                               "each test day; rolled forward daily"),
        },
        "aggregate": {"band68": agg68, "band95": agg95},
        "normal_band": {"band68": _cov_block(lv68[~lvev], 68),
                        "band95": _cov_block(lv95[~lvev], 95)},
        "event_band": {"band68": ev_band68,
                       "band95": _cov_block(lv95[lvev], 95),
                       "skipped_event_days": int(lv_skipped),
                       "note": ("event days with < min prior events get NO event "
                                "band live — those are 'skipped', never guessed")},
        "unconditional_reference": {
            "note": (f"fixed {int(est_window)}-session window, event days "
                     "included in estimation — comparison only, NOT the live formula"),
            "aggregate": {"band68": _cov_block(in68, 68),
                          "band95": _cov_block(in95, 95)},
            "event_days": {"band68": _cov_block(in68[event], 68),
                           "band95": _cov_block(in95[event], 95)},
            "normal_days": {"band68": _cov_block(in68[~event], 68),
                            "band95": _cov_block(in95[~event], 95)},
        },
        "big_move_flag": {
            "flag_days": {"n": n_flag, "avg_abs_move_pct": flag_avg},
            "normal_days": {"n": n_norm, "avg_abs_move_pct": norm_avg},
            "lift": lift,
            "threshold": float(threshold),
        },
        "per_stock": per_stock,
        "n_stocks": len(per_symbol),
        "oos_days_total": int(sum(st["n_oos"] for st in per_symbol.values())),
        "symbols_failed": list(symbols_failed),
        "verdict": build_verdict(agg68["coverage_pct"], agg95["coverage_pct"], lift,
                                 event_cov68=ev_band68["coverage_pct"],
                                 event_n=ev_band68["n"]),
        "honesty": {"rule": HONESTY_RULE},
    }


# -------------------------------------------------------------- fetch wrappers
def fetch_event_dates(ticker):
    """Past+future earnings reaction sessions for a yf.Ticker.

    Returns (set_of_dates, source_note). Failure is honest: empty set + note —
    those symbols then contribute only normal-day coverage (Rule #30).
    """
    try:
        df = ticker.get_earnings_dates(limit=24)
    except Exception as e:
        return set(), f"get_earnings_dates failed: {type(e).__name__}"
    if df is None or getattr(df, "empty", True):
        return set(), "no earnings dates returned"
    out = set()
    for ts in df.index:
        try:
            t = ts
            if getattr(t, "tzinfo", None) is not None:
                t = t.replace(tzinfo=None)   # keep IST wall time
            out.add(_reaction_session_date(t))
        except Exception:
            continue
    return out, "yfinance get_earnings_dates"


def run():
    """Fetch universe, compute per-symbol OOS stats, write the artifact."""
    import yfinance as yf
    uni = get_universe()
    per_symbol, failed = {}, []
    n_with_events = 0
    for s in uni["symbols"]:
        try:
            tk = yf.Ticker(yf_symbol(s))
            # A2: bars come through the validated boundary (drops non-finite / non-positive
            # rows) instead of raw .history(). A single NaN close otherwise survives into
            # np.mean() and lands in the artifact as `lift: NaN` -- which is exactly what
            # band_walkforward_oos.json carried from the 11-Jul run.
            # We keep our own Ticker so the earnings-date call below reuses one session.
            h = fetch_history(s, period=HISTORY_PERIOD,
                              required=("Close", "High", "Low"),
                              min_rows=MIN_SAMPLE + 2)
            if h is None:
                failed.append(f"{s}: no usable history (>= {MIN_SAMPLE + 2} clean sessions)")
                continue
            dates = [ts.date() for ts in h.index]
            event_dates, _note = fetch_event_dates(tk)
            if event_dates:
                n_with_events += 1
            stats = oos_symbol_stats(dates,
                                     h["Close"].values.astype(float),
                                     h["High"].values.astype(float),
                                     h["Low"].values.astype(float),
                                     event_dates)
            if stats is None:
                failed.append(f"{s}: insufficient returns for est_window={EST_WINDOW}")
                continue
            per_symbol[s] = stats
        except Exception as e:
            failed.append(f"{s}: {type(e).__name__}: {e}")
    report = build_walkforward_report(per_symbol, failed)
    report["event_data_note"] = (
        f"{n_with_events}/{len(per_symbol)} covered symbols had earnings dates; "
        "symbols without earnings data contribute only normal-day coverage")
    path = str(output_path(ARTIFACT, "reports"))
    write_json(path, _jsonable(report))
    report["_artifact_path"] = path
    return report


def main():
    print("=" * 70)
    print("BAND WALKFORWARD OOS -", datetime.now().strftime("%Y-%m-%d %H:%M"))
    print("=" * 70)
    report = run()
    agg = report["aggregate"]
    print(f"stocks: {report['n_stocks']}  oos days: {report['oos_days_total']}  "
          f"failed: {len(report['symbols_failed'])}")
    print(f"LIVE-formula 68-band OOS coverage: {agg['band68']['coverage_pct']}% "
          f"(expected 68, n={agg['band68']['n']})")
    print(f"LIVE-formula 95-band OOS coverage: {agg['band95']['coverage_pct']}% "
          f"(expected 95, n={agg['band95']['n']})")
    ev = report["event_band"]
    print(f"event-band 68 coverage: {ev['band68']['coverage_pct']}% "
          f"(n={ev['band68']['n']}, skipped {ev['skipped_event_days']} low-history "
          f"event days)")
    ur = report["unconditional_reference"]["aggregate"]
    print(f"(reference unconditional 68-band: {ur['band68']['coverage_pct']}% "
          f"n={ur['band68']['n']})")
    bm = report["big_move_flag"]
    print(f"big-move flag lift: {bm['lift']} (flag days n={bm['flag_days']['n']} "
          f"avg {bm['flag_days']['avg_abs_move_pct']}% vs normal "
          f"{bm['normal_days']['avg_abs_move_pct']}%)")
    v = report["verdict"]
    print(f"verdict: bands_honest_68={v['bands_honest_68']} "
          f"bands_honest_95={v['bands_honest_95']} "
          f"event_band_validated={v['event_band_validated']} "
          f"flag_informative={v['flag_informative']}")
    if report["symbols_failed"]:
        print("failed symbols:")
        for x in report["symbols_failed"]:
            print(f"  - {x}")
    print(f"artifact: {report['_artifact_path']}")


if __name__ == "__main__":
    main()
