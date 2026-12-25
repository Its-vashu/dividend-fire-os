"""
BAND CALIBRATION TRACKER — 30-day live self-check: did reality stay inside our bands?

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

The probability-bands engine says "68% chance kal ka move is range mein rahega".
That claim is only honest if, measured LIVE over many days, the realized next-day
move actually lands inside the 68% band ~68% of the time (and the 95% band ~95%).
This module is that measurement.

  record -> snapshot today's applicable bands from outputs/reports/probability_bands.json
            into an append-only ledger outputs/trades/band_calibration_ledger.jsonl,
            deduped on (for_day, symbol). Re-running is a no-op for existing keys.
  check  -> resolve matured entries against ACTUAL closes (yfinance, one history
            fetch per needed symbol) and write
            outputs/reports/band_calibration_report.json with live coverage stats.

HONESTY (Rules #65 / #30 / #57):
  - Never predicts direction — checks band WIDTH honesty only. Direction UNKNOWN
    always; there is no direction field anywhere in this ledger.
  - self_report verdict stays null until >= 30 distinct resolved trading days.
  - Missing close (suspension / data gap / FETCH FAILURE) leaves the entry
    unresolved with an explicit attempt note — never fabricated, never graded.
  - Pure logic (record_entries / resolve_entries / build_calibration_report /
    should_resolve) is network-free and unit-tested offline
    (engines/testing/test_band_calibration.py); the network lives only in the thin
    make_price_lookup wrapper, which goes through the validated read boundary
    (shared.market_data.fetch_history). Ledger rewrites are atomic (tmp + os.replace).

CLI:
  python engines/validation/band_calibration_tracker.py            # check then record
  python engines/validation/band_calibration_tracker.py record
  python engines/validation/band_calibration_tracker.py check
"""
from __future__ import annotations

import os, sys
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path: sys.path.insert(0, _ROOT)

import json
from datetime import datetime, date, time

import numpy as np

from shared.paths import output_path, write_json
from shared.return_bands import coverage_pct

BANDS_FILE = output_path("probability_bands.json", "reports")
LEDGER_FILE = output_path("band_calibration_ledger.jsonl", "trades")
REPORT_FILE = output_path("band_calibration_report.json", "reports")

# A trading session's close exists once the session is over; NSE closes 15:30 IST,
# we wait until 15:35 before trusting "today's close" feeds.
RESOLVE_AFTER_IST = time(15, 35)

READY_DAYS = 30                 # distinct resolved trading days before any verdict
EXPECTED_68, EXPECTED_95 = 68, 95
WELL_CALIBRATED_TOL = 10.0      # +/- pts around 68 that still counts as honest

VERDICT_RULE = ("ready at >=30 resolved trading days; 68-band verdict: within "
                "+/-10pts of 68 = WELL_CALIBRATED, below 58 = OVERCONFIDENT "
                "(bands too narrow), above 78 = UNDERCONFIDENT (bands too wide)")
ARTIFACT_NOTE = "live calibration ledger: outputs/trades/band_calibration_ledger.jsonl"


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


def _first(d: dict, keys):
    for k in keys:
        v = d.get(k)
        if v is not None:
            return v
    return None


# ------------------------------------------------------------------ pure: record
def extract_band_record(stock, for_day, recorded_at):
    """One bands-file stock dict -> ledger entry, or None if no applicable band.

    Tolerant of sibling-schema variations (Rule #30: skip-and-count, never guess):
      band type   from "applicable" (string) or "band_type";
      band block  from stock["bands"][band_type], stock[band_type], an
                  "applicable" dict carrying band68/band95, or top-level keys.
    """
    if not isinstance(stock, dict):
        return None
    symbol = stock.get("symbol")
    band_type, band_block = None, None
    app = stock.get("applicable", stock.get("band_type"))
    if isinstance(app, str):
        band_type = app
    elif isinstance(app, dict):
        band_type = app.get("type") or app.get("band_type")
        if "band68" in app:
            band_block = app
    if band_block is None:
        bands = stock.get("bands")
        if isinstance(bands, dict) and band_type and isinstance(bands.get(band_type), dict):
            band_block = bands[band_type]
    if band_block is None and band_type and isinstance(stock.get(band_type), dict):
        band_block = stock[band_type]
    if band_block is None and "band68" in stock:
        band_block = stock
    if not symbol or not band_type or not isinstance(band_block, dict):
        return None
    band68 = band_block.get("band68")
    band95 = band_block.get("band95")
    if (not isinstance(band68, (list, tuple)) or len(band68) != 2
            or not isinstance(band95, (list, tuple)) or len(band95) != 2):
        return None
    base_close = _first(stock, ("last_close", "base_close", "close", "cmp"))
    try:
        base_close = float(base_close)
    except (TypeError, ValueError):
        return None
    if base_close <= 0:
        return None
    # Tautology guard (12 Jun 2026): base date == target day means a zero-length
    # return window — such a snapshot can never be honestly graded; refuse it.
    # A MISSING base date is equally un-gradeable (can't prove non-tautology), so
    # the date is as necessary as the close — refuse the entry without it
    # (sibling schemas may omit it; the primary writer never does).
    bcd = _first(stock, ("last_close_date", "base_close_date", "close_date", "as_of"))
    if not bcd or str(bcd)[:10] == str(for_day)[:10]:
        return None
    return {
        "recorded_at": recorded_at,
        "for_day": for_day,
        "symbol": symbol,
        "base_close": base_close,
        "base_close_date": _first(stock, ("last_close_date", "base_close_date",
                                          "close_date", "as_of")),
        "band68": [float(band68[0]), float(band68[1])],
        "band95": [float(band95[0]), float(band95[1])],
        "band_type": band_type,
        "resolved": False,
    }


def record_entries(bands_data, existing_entries, recorded_at=None):
    """PURE: bands-file dict + current ledger -> NEW ledger entries only.

    Dedupes on (for_day, symbol) against both the existing ledger and within the
    bands file itself. Stocks without an applicable band are skipped.
    """
    if not isinstance(bands_data, dict):
        return []
    for_day = _first(bands_data, ("for_trading_day", "for_day"))
    if not for_day:
        return []
    recorded_at = recorded_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    stocks = _first(bands_data, ("stocks", "per_stock", "bands"))
    if isinstance(stocks, dict):           # {"SYM": {...}} form
        rows = []
        for sym, blk in stocks.items():
            if isinstance(blk, dict):
                blk = dict(blk)
                blk.setdefault("symbol", sym)
                rows.append(blk)
        stocks = rows
    if not isinstance(stocks, list):
        return []
    seen = {(e.get("for_day"), e.get("symbol")) for e in existing_entries}
    new = []
    for stock in stocks:
        rec = extract_band_record(stock, for_day, recorded_at)
        if rec is None:
            continue
        key = (rec["for_day"], rec["symbol"])
        if key in seen:
            continue
        seen.add(key)
        new.append(rec)
    return new


# ----------------------------------------------------------------- pure: resolve
def should_resolve(for_day, today, now_ist_time):
    """That session's close should exist: for_day strictly past, or today >= 15:35 IST."""
    try:
        d = datetime.strptime(str(for_day)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    if d < today:
        return True
    return d == today and now_ist_time >= RESOLVE_AFTER_IST


def resolve_entries(entries, price_lookup, today, now_ist_time):
    """PURE core: resolve matured entries via price_lookup(symbol, date)->close|None.

    Input entries are NOT mutated; returns (new_entries, n_newly_resolved).
    Missing close => entry stays unresolved with an explicit attempt_note.

    TAUTOLOGY GUARD: an entry whose base_close_date
    equals its for_day has a zero-length return window — resolving it would
    always yield 0.0% (inside every band) and fabricate the calibration metric.
    Such entries are REFUSED permanently with an explicit note.
    """
    out, n_resolved = [], 0
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    for e in entries:
        e = dict(e)
        bcd = str(e.get("base_close_date") or "")[:10]
        if not e.get("resolved") and (not bcd or bcd == str(e.get("for_day"))[:10]):
            why = ("base date unknown — cannot prove non-tautology" if not bcd
                   else "base_close_date == for_day — zero-window tautology "
                        "(0% return always in-band)")
            e["attempt_note"] = (f"{stamp}: {why}, REFUSED to resolve; "
                                 "recording-day config error")
            out.append(e)
            continue
        if not e.get("resolved") and should_resolve(e.get("for_day"), today, now_ist_time):
            d = datetime.strptime(str(e["for_day"])[:10], "%Y-%m-%d").date()
            try:
                close = price_lookup(e.get("symbol"), d)
            except Exception:
                close = None
            base = e.get("base_close")
            if close is not None and base:
                ret = (float(close) / float(base) - 1.0) * 100.0
                b68, b95 = e["band68"], e["band95"]
                e["actual_close"] = round(float(close), 4)
                e["actual_return_pct"] = round(ret, 4)
                e["in68"] = bool(b68[0] <= ret <= b68[1])
                e["in95"] = bool(b95[0] <= ret <= b95[1])
                e["resolved"] = True
                e["resolved_at"] = stamp
                n_resolved += 1
            else:
                e["attempt_note"] = (f"{stamp}: close for {e.get('for_day')} unavailable "
                                     "(suspension/holiday/data gap?) - left unresolved")
        out.append(e)
    return out, n_resolved


# ------------------------------------------------------------------ pure: report
def _cov_block(flags, expected):
    blk = coverage_pct(np.asarray(list(flags), dtype=bool))
    blk["expected"] = expected
    return blk


def build_calibration_report(entries, today=None):
    """PURE: full ledger -> calibration report dict (self_report verdict gated)."""
    resolved = [e for e in entries if e.get("resolved")]
    cov68 = _cov_block([bool(e.get("in68")) for e in resolved], EXPECTED_68)
    cov95 = _cov_block([bool(e.get("in95")) for e in resolved], EXPECTED_95)
    by_type = {}
    for bt in ("normal", "event"):
        sub = [e for e in resolved if e.get("band_type") == bt]
        by_type[bt] = {
            "band68": _cov_block([bool(e.get("in68")) for e in sub], EXPECTED_68),
            "band95": _cov_block([bool(e.get("in95")) for e in sub], EXPECTED_95),
        }
    all_days = sorted({e.get("for_day") for e in entries if e.get("for_day")})
    days_observed = len({e.get("for_day") for e in resolved})
    ready = days_observed >= READY_DAYS
    verdict = None
    if ready and cov68["coverage_pct"] is not None:
        c = cov68["coverage_pct"]
        if abs(c - EXPECTED_68) <= WELL_CALIBRATED_TOL:
            verdict = "WELL_CALIBRATED"
        elif c < EXPECTED_68 - WELL_CALIBRATED_TOL:
            verdict = "OVERCONFIDENT"
        else:
            verdict = "UNDERCONFIDENT"
    return {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "n_recorded": len(entries),
        "n_resolved": len(resolved),
        "n_unresolved": len(entries) - len(resolved),
        "coverage": {"band68": cov68, "band95": cov95},
        "by_band_type": by_type,
        "first_recorded_day": all_days[0] if all_days else None,
        "days_observed": days_observed,
        "self_report": {
            "ready": bool(ready),
            "needed_days": READY_DAYS,
            "days_observed": days_observed,
            "verdict": verdict,
        },
        "verdict_rule": VERDICT_RULE,
        "artifact_note": ARTIFACT_NOTE,
        "honesty": {
            "rule": ("Rule #65 — band-WIDTH audit only, direction UNKNOWN; "
                     "unresolved entries are disclosed (n_unresolved), never "
                     "silently dropped — suspensions correlate with big moves"),
        },
    }


# ----------------------------------------------------------------- I/O wrappers
def load_ledger(path=None):
    path = str(path or LEDGER_FILE)
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # corrupt line: skipped, never fatal
    return entries


def _append_jsonl(entries, path):
    with open(str(path), "a", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(_jsonable(e)) + "\n")


def _write_jsonl_atomic(entries, path):
    path = str(path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(_jsonable(e)) + "\n")
    os.replace(tmp, path)


def _write_json_atomic(obj, path):
    path = str(path)
    write_json(path, _jsonable(obj))


def make_price_lookup(period="1mo"):
    """Closure (symbol, date)->close|None; ONE validated history fetch per symbol.

    Bars come through shared.market_data.fetch_history — THE validated
    read boundary — instead of a raw yfinance history call. Two things that buys:
      * a NaN / inf / non-positive close is DROPPED at the boundary, so it can never
        be graded as a real move and land in the calibration ledger as evidence;
      * fetch_history never raises and returns None on any vendor/network failure,
        which surfaces here as "no close for that date" -> resolve_entries leaves the
        entry UNRESOLVED with an explicit attempt_note. An outage is therefore never
        silently recorded as an in-band 0% (which would flatter coverage).

    The ticker is built with shared.event_universe.yf_symbol (same mapping the bands
    engine uses), passed through `ticker=` so the boundary does not re-suffix it.

    1mo window covers the normal next-day check plus ~3 weeks of backlog if the
    cron missed runs; older-than-window entries simply stay unresolved with a note.
    """
    from shared.event_universe import yf_symbol
    from shared.market_data import fetch_history
    cache = {}

    def lookup(symbol, d):
        if symbol not in cache:
            closes = {}
            h = fetch_history(symbol, period=period, required=("Close",),
                              min_rows=1, ticker=yf_symbol(symbol))
            if h is not None:
                for ts, c in h["Close"].items():
                    closes[ts.date()] = float(c)
            cache[symbol] = closes
        return cache[symbol].get(d)

    return lookup


# ------------------------------------------------------------------ CLI commands
def cmd_record():
    """Snapshot today's bands into the ledger (deduped). Returns count appended."""
    if not os.path.exists(str(BANDS_FILE)):
        print(f"[record] bands file missing: {BANDS_FILE}")
        print("[record] nothing to record - run the probability_bands engine first")
        return 0
    try:
        with open(str(BANDS_FILE), encoding="utf-8") as f:
            bands_data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"[record] could not read bands file: {e}")
        return 0
    existing = load_ledger()
    new = record_entries(bands_data, existing)
    if new:
        _append_jsonl(new, LEDGER_FILE)
    print(f"[record] {len(new)} new band snapshot(s) appended "
          f"(ledger total {len(existing) + len(new)})")
    return len(new)


def cmd_check():
    """Resolve matured entries against actual closes, then write the report.

    Clock is IST-explicit (12 Jun 2026 fix): GitHub runners are UTC, so naive
    datetime.now().time() there is always < 15:35 at the post-close cron and
    same-day resolution would never fire in the cloud.
    """
    from shared.market_calendar import now_ist
    entries = load_ledger()
    now = now_ist()
    if entries:
        entries, n_resolved = resolve_entries(entries, make_price_lookup(),
                                              now.date(), now.time())
        _write_jsonl_atomic(entries, LEDGER_FILE)
    else:
        n_resolved = 0
        print("[check] ledger empty - nothing to resolve yet")
    report = build_calibration_report(entries, now.date())
    _write_json_atomic(report, REPORT_FILE)
    cov = report["coverage"]["band68"]
    sr = report["self_report"]
    print(f"[check] newly resolved: {n_resolved} | total resolved "
          f"{report['n_resolved']}/{report['n_recorded']}")
    print(f"[check] 68-band live coverage: {cov['inside']}/{cov['n']} = "
          f"{cov['coverage_pct']}% (expected 68)")
    print(f"[check] days observed {sr['days_observed']}/{sr['needed_days']} - "
          f"verdict: {sr['verdict'] or 'PENDING (need 30 resolved days)'}")
    print(f"[check] report: {REPORT_FILE}")
    return report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0].lower() if argv else None
    print("=" * 70)
    print("BAND CALIBRATION TRACKER -", datetime.now().strftime("%Y-%m-%d %H:%M"))
    print("=" * 70)
    if mode == "record":
        cmd_record()
    elif mode == "check":
        cmd_check()
    else:  # daily cycle: first grade yesterday's bands, then snapshot today's
        cmd_check()
        cmd_record()


if __name__ == "__main__":
    main()
