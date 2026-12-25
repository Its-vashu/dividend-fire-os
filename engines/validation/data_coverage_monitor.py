"""
DATA COVERAGE MONITOR — the universe-wide fetch-outage alarm.

WHY THIS EXISTS
---------------
A TOTAL yfinance outage currently looks like a small, CLEAN daily run. Every engine
calls `shared.market_data.fetch_history`, which returns None per symbol on any vendor
failure; every caller then treats None as "skip this symbol"; the scanners write an
EMPTY candidate list, the aggregates quietly recompute over the handful of survivors,
`write_json` accepts all of it, and `system_health` stays green because every artifact
is FRESH. Nothing in the system distinguishes

    "no stock is in the dip zone today"          (a real, honest, quiet market day)
from
    "we could not fetch a single price today"    (the entire day's output is meaningless)

This engine is the ONE place that measures the difference. It fetches a FIXED canary
basket through the same validated read boundary every other engine uses, and publishes
the coverage ratio as a first-class fact. It makes no market claim of any kind — it only
answers "did the data arrive?" (Rule #65: measurement, never prediction.)

IT RUNS FIRST, BY DESIGN
------------------------
The coverage step is the FIRST fetching step in autonomous_daily.yml. Two reasons:
  1. an outage found up front explains every downstream empty artifact in the same run;
  2. a later bar cache (if one exists) would let the canary pass on cached data and hide
     a live outage — the canary must go to the vendor cold.
`engines/testing/test_engine_registry_sync.py::test_data_coverage_runs_before_other_fetching_engines`
enforces the ordering so it cannot silently regress.

THE BASKET (fixed, so the denominator is stable day to day)
-----------------------------------------------------------
  * every symbol in holdings.json (the ONLY holdings source, Rule #66/A4), plus
  * PINNED_CANARIES — a hardcoded large-cap + index list, including the ^NSEI and
    ^NSEBANK index tickers. Index tickers are the strongest canaries: if ^NSEI cannot
    be fetched, nothing about the day's data can be trusted.
The pinned half means the alarm keeps working even if holdings.json is emptied, and the
holdings half means the alarm covers exactly what the user actually owns.

NO FABRICATION: a symbol that does not return trustworthy data is counted as MISSING and
named in `missing_symbols`. Nothing is filled, defaulted or interpolated (Rule #1/#30).

THRESHOLDS — and the evidence behind them (Rule #65)
----------------------------------------------------
Observed coverage of the production cloud cron, taken from the committed history of
`outputs/signals/deep_value_alert.json` (`counts.scanned` vs `counts.fetched`) across the
39 committed runs from 22-Jun-2026 to 15-Jul-2026:

    93-94 fetched of 95 scanned  =>  97.9% - 98.9% coverage
    worst observed miss rate     =>  2.1%

(That is an UPPER bound on the true vendor-failure rate: deep_value_alert also requires
min_rows=230, so some of its misses are legitimately-short series rather than fetch
failures. This monitor asks only for min_rows=1 over a 5-day window, so short history
cannot be confused with an outage here.)

    OK       ok_ratio >= 0.90   normal operation (>= 8 points of headroom below the
                                worst run ever observed, so ordinary vendor flakiness
                                — or a couple of permanently dead/delisted holdings —
                                can never trip it)
    DEGRADED 0.50 <= ok_ratio < 0.90   a real partial block; recorded, does NOT page
    OUTAGE   ok_ratio < 0.50    catastrophic — half the universe or more is gone; the
                                day's downstream artifacts are not trustworthy
    UNKNOWN  attempted == 0 (or inconsistent counts) — we could not even attempt, so we
                                say UNKNOWN. Never, ever "OK".

HOW THE ALARM IS HEARD
----------------------
The artifact is always written first (an honest record survives even when we then fail).
`main()` then exits NON-ZERO on OUTAGE/UNKNOWN. In the cron this engine runs wrapped by
`scripts/run_engine.py`, so that non-zero exit lands in outputs/run_status.json as
status=failed; `system_health` classifies this CORE engine FAILED; and
`scripts/cron_health_alert.py` fails the job (red run + GitHub email + one Telegram).
DEGRADED deliberately exits 0 — it is recorded in the artifact, not paged (anti-fatigue,
Rule #12).

Output: outputs/reports/data_coverage.json
        {attempted, ok, missing, missing_symbols, ok_ratio, verdict, ...}
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.canonical import meta_block
from shared.market_data import fetch_history
from shared.paths import write_json

OUTPUT = os.path.join(_ROOT, "outputs", "reports", "data_coverage.json")

# ---- thresholds (see module docstring for the observed-coverage evidence) ----
OK_RATIO = 0.90        # >= this  -> OK
OUTAGE_RATIO = 0.50    # <  this  -> OUTAGE (catastrophic only)

THRESHOLD_EVIDENCE = (
    "observed cloud-cron coverage 97.9%-98.9% (93-94 of 95) across 39 committed runs "
    "22-Jun-2026..15-Jul-2026, source outputs/signals/deep_value_alert.json counts."
)

# ---- the probe itself: deliberately the CHEAPEST honest question we can ask ----
PROBE_PERIOD = "5d"    # a few recent bars is all we need; short history != outage
PROBE_MIN_ROWS = 1     # one trustworthy bar means the vendor answered

# ---- PINNED canary basket: fixed large caps + index tickers. Never derived, never
# reordered by data — a canary needs a stable denominator. ----
PINNED_CANARIES: tuple[str, ...] = (
    "^NSEI",        # Nifty 50 index — if this fails, nothing today is trustworthy
    "^NSEBANK",     # Bank Nifty index
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "HINDUNILVR",
    "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK", "LT", "AXISBANK",
    "BAJFINANCE", "ASIANPAINT", "MARUTI", "TITAN", "SUNPHARMA",
    "ULTRACEMCO", "NESTLEIND", "WIPRO", "ONGC", "NTPC",
    "POWERGRID", "COALINDIA", "TATASTEEL", "JSWSTEEL", "HCLTECH", "GRASIM",
)


# ----------------------------------------------------------------- PURE helpers
def coverage_ratio(attempted: int, ok: int) -> float | None:
    """PURE. ok/attempted, or None when the counts cannot support a ratio.

    None (never 0.0, never 1.0) for attempted <= 0 or inconsistent counts: an
    unmeasurable ratio must not masquerade as a measured one.
    """
    try:
        attempted, ok = int(attempted), int(ok)
    except (TypeError, ValueError):
        return None
    if attempted <= 0 or ok < 0 or ok > attempted:
        return None
    return ok / attempted


def coverage_verdict(attempted: int, ok: int, *,
                     ok_ratio_floor: float = OK_RATIO,
                     outage_ratio_floor: float = OUTAGE_RATIO) -> str:
    """PURE. 'OK' | 'DEGRADED' | 'OUTAGE' | 'UNKNOWN'.

    This function can NEVER return 'OK' when it does not
    have the evidence for it:
      * attempted == 0 (or counts that don't make sense) -> 'UNKNOWN', not 'OK';
      * ratio below `outage_ratio_floor`                 -> 'OUTAGE', not 'OK';
      * ratio in [outage_floor, ok_floor)                -> 'DEGRADED', not 'OK'.
    Boundaries are inclusive at the floor: exactly 0.50 is DEGRADED, exactly 0.90 is OK.
    """
    ratio = coverage_ratio(attempted, ok)
    if ratio is None:
        return "UNKNOWN"
    if ratio < outage_ratio_floor:
        return "OUTAGE"
    if ratio < ok_ratio_floor:
        return "DEGRADED"
    return "OK"


def build_basket(holdings_symbols) -> list[str]:
    """PURE. The canary basket: pinned canaries + holdings symbols, de-duplicated.

    Sorted so the basket (and therefore the artifact) is stable and diffable.
    """
    out = {str(s).upper().strip() for s in (holdings_symbols or []) if s and str(s).strip()}
    out.update(PINNED_CANARIES)
    return sorted(out)


# ----------------------------------------------------------------- I/O
def _holdings_symbols() -> tuple[list[str], str | None]:
    """(symbols, error). holdings.json is the ONLY holdings source (Rule #66/A4).

    An unreadable store is reported as an error and shrinks the basket to the pinned
    canaries — it is NEVER substituted with a remembered/hardcoded holdings list.
    """
    try:
        from shared import holdings_store as hs
        syms = sorted({hs.normalize_symbol(l.get("symbol"))
                       for l in hs.load_lots() if l.get("symbol")})
        return syms, None
    except Exception as e:  # noqa: BLE001 — the monitor must never crash on this
        return [], f"{type(e).__name__}: {e}"


def probe(symbol: str) -> bool:
    """True when the boundary returned at least one trustworthy bar for `symbol`.

    Index tickers ('^NSEI') carry no exchange suffix; everything else is an NSE symbol.
    fetch_history never raises and never fills — absence here is a real absence.

    The belt-and-braces try/except is not defensive noise: if the boundary ever DID raise,
    one bad symbol would abort the whole canary and the alarm itself would go dark. An
    exception IS a failed fetch, so it is counted as missing (and named in the artifact)
    while the rest of the basket still gets measured.
    """
    suffix = None if symbol.startswith("^") else ".NS"
    try:
        df = fetch_history(symbol, period=PROBE_PERIOD, required=("Close",),
                           min_rows=PROBE_MIN_ROWS, suffix=suffix)
    except Exception as e:  # noqa: BLE001
        print(f"  probe {symbol}: {type(e).__name__}: {e}", file=sys.stderr)
        return False
    return df is not None


def run(write: bool = True, symbols: list[str] | None = None) -> dict:
    """Probe the canary basket and publish outputs/reports/data_coverage.json."""
    t0 = time.monotonic()
    held, holdings_error = _holdings_symbols()
    basket = list(symbols) if symbols is not None else build_basket(held)

    ok_syms, missing_syms = [], []
    for sym in basket:
        (ok_syms if probe(sym) else missing_syms).append(sym)

    attempted, ok = len(basket), len(ok_syms)
    ratio = coverage_ratio(attempted, ok)
    verdict = coverage_verdict(attempted, ok)

    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "attempted": attempted,
        "ok": ok,
        "missing": len(missing_syms),
        "missing_symbols": missing_syms,
        "ok_ratio": None if ratio is None else round(ratio, 4),
        "verdict": verdict,
        "basket": {
            "pinned": len(PINNED_CANARIES),
            "holdings": len(held),
            "holdings_source": "holdings.json",
            "holdings_error": holdings_error,
            "probe": {"period": PROBE_PERIOD, "min_rows": PROBE_MIN_ROWS,
                      "boundary": "shared.market_data.fetch_history"},
        },
        "thresholds": {
            "ok_ratio_floor": OK_RATIO,
            "outage_ratio_floor": OUTAGE_RATIO,
            "evidence": THRESHOLD_EVIDENCE,
            "semantics": ("OK >= ok_ratio_floor; DEGRADED in [outage_floor, ok_floor); "
                          "OUTAGE < outage_floor; UNKNOWN when attempted == 0"),
        },
        "duration_s": round(time.monotonic() - t0, 1),
        "honest_statement": (
            f"{ok}/{attempted} canary symbols returned trustworthy data -> {verdict}. "
            "This measures DATA ARRIVAL only — it makes no claim about the market."),
        "_meta": meta_block("canonical", "engines/validation/data_coverage_monitor.py"),
    }
    if write:
        write_json(OUTPUT, out, required=["attempted", "ok", "verdict"])
    return out


def _print(out: dict) -> None:
    print("=" * 78)
    print(f"DATA COVERAGE — {out['verdict']} "
          f"({out['ok']}/{out['attempted']} canary symbols, "
          f"ratio {out['ok_ratio']}, {out['duration_s']}s)")
    print("=" * 78)
    if out["missing_symbols"]:
        shown = ", ".join(out["missing_symbols"][:25])
        more = "" if out["missing"] <= 25 else f" (+{out['missing'] - 25} more)"
        print(f"  MISSING ({out['missing']}): {shown}{more}")
    if out["basket"]["holdings_error"]:
        print(f"  holdings.json unreadable: {out['basket']['holdings_error']} "
              "-> basket fell back to the pinned canaries only")
    if out["verdict"] == "OUTAGE":
        print("  ::error:: universe-wide fetch OUTAGE — today's downstream artifacts "
              "(scans, aggregates, empty candidate lists) are NOT trustworthy.")
    elif out["verdict"] == "UNKNOWN":
        print("  ::error:: coverage UNKNOWN — nothing could be attempted.")
    elif out["verdict"] == "DEGRADED":
        print("  partial data loss recorded (below the OK floor, above the OUTAGE floor) "
              "— not paged, but downstream breadth/aggregates are thinner than usual.")
    print(f"\nSaved -> {OUTPUT}")


def main() -> int:
    out = run()
    _print(out)
    # Non-zero ONLY for the two states that mean "today's data cannot be trusted".
    # run_engine.py turns this into status=failed -> system_health FAILED (core) ->
    # cron_health_alert fails the job. DEGRADED stays quiet on purpose.
    return 1 if out["verdict"] in ("OUTAGE", "UNKNOWN") else 0


if __name__ == "__main__":
    sys.exit(main())
