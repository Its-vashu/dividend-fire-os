"""
MARKET CONTEXT (cron pre-compute) — Task #3, 13-Jul-2026.

The /valuation, /seasonality and /scorecard dashboard pages used to compute their data LIVE at
request time on a cache miss (slow yfinance + nsepython network calls, 2-8s page loads, and a
degrade-to-500-risk when NSE is flaky). This engine moves that EXACT computation into the daily
cron so the pages become pure readers of a pre-built cache artifact (outputs/cache/*.json).

NOTHING about the CALCULATION changes: the three build_* bodies are the verbatim compute paths
that previously lived in app/routes.py (`_valuation_data` / `_seasonality_data` / `_scorecard_data`
+ `_monthly_series` / `_CRASHES` / `_BENNER_PANIC_YEARS`) — only the request-time cache-age
short-circuit is dropped (the cron is the cadence controller now). Each build writes the SAME
outputs/cache/<name>.json the route already read, in the SAME dict shape, so the rendered page is
byte-for-byte identical. On any failure a build returns None WITHOUT overwriting the cache, so the
last-good artifact persists (graceful fallback, Rule #65 — measurement, no prediction).

PER-SECTION HONESTY (11-Sep-2026). One module, three registry artifacts, one cron log line —
so a dead section used to hide behind its healthy siblings: build_valuation returned None for
71 days (NSE P/E feed) while the run was recorded `ok` because seasonality and scorecard built
fine. The CLI now reports the outcome PER SECTION: it names the failed section(s) on stderr
(captured by scripts/run_engine.py into the run record's `exception`) and exits non-zero —
EXIT_DEGRADED(1) when some built, EXIT_FAILED(2) when none did. run_engine.py still exits 0
itself, so the best-effort cron is never aborted; the failure just stops being invisible.
Persistence is unchanged: a failed section never overwrites its cache.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone

# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import output_path, write_json

log = logging.getLogger(__name__)

# Index tickers are NOT NSE symbols: they carry no ".NS" suffix, so every fetch below
# passes them as an explicit `ticker=` with `suffix=None`.
_NIFTY = "^NSEI"
_SP500 = "^GSPC"


def _write_cache(name: str, d: dict) -> None:
    """Persist a built artifact to outputs/cache/<name> (atomic; same path the route reads)."""
    write_json(output_path(name, "cache"), d)


# ------------------------------------------------------------------ valuation
def build_valuation(write: bool = True):
    """Nifty valuation context (P/E vs its own ~16y history). Real data only (Rule #1):
    P/E history from NSE (nsepython index_pe_pb_div), price for the forward-return honesty
    check from ^NSEI via the validated market-data boundary. Returns the dict or None."""
    import bisect
    from collections import OrderedDict

    try:
        from nsepython import index_pe_pb_div
        from shared import valuation as val

        today = datetime.now(timezone.utc).replace(tzinfo=None).date()
        df = index_pe_pb_div("NIFTY 50", "01-Jan-2010", today.strftime("%d-%b-%Y"))
        recs = []
        for _i, row in df.iterrows():
            try:
                dt = datetime.strptime(str(row["DATE"]).strip(), "%d %b %Y").date()
                recs.append((dt, float(row["pe"]), float(row["pb"]), float(row["divYield"])))
            except Exception:
                continue
        recs.sort()
        if len(recs) < 250:
            return None
        dates = [r[0] for r in recs]
        pes = [r[1] for r in recs]
        cur_d, cur_pe, cur_pb, cur_dy = recs[-1]
        read = val.reading(cur_pe, pes)

        # forward-return honesty check: align monthly P/E with ^NSEI price
        fwd = {"n": 0, "corr": None, "buckets": [], "cheap_minus_rich": None, "horizon_years": 3.0}
        try:
            # M3: the ^NSEI price series comes through the validated read boundary. It
            # tz-strips the index and drops any bar that is NaN/inf or non-positive in
            # Close, so the P/E-vs-forward-return alignment can never be built on a
            # fabricated price. min_rows=251 == the old `len(h) > 250` floor, now applied
            # AFTER cleaning (strictly safer: 251 TRUSTWORTHY bars, not 251 raw ones).
            h = fetch_history(None, ticker=_NIFTY, suffix=None, period="max",
                              required=("Close",), min_rows=251)
            if h is not None:
                # Close is guaranteed finite and > 0 by the boundary — no re-filtering here.
                price_by_date = {ts.date(): float(c) for ts, c in zip(h.index, h["Close"].values)}
                all_pd = sorted(price_by_date)
                mlast = OrderedDict()
                for dt, pe, _pb, _dy in recs:
                    mlast[(dt.year, dt.month)] = (dt, pe)
                sd, sp, spr = [], [], []
                for (_y, _m), (dt, pe) in mlast.items():
                    k = bisect.bisect_right(all_pd, dt) - 1
                    if k >= 0:
                        sd.append(dt); sp.append(pe); spr.append(price_by_date[all_pd[k]])
                fwd = val.pe_forward_analysis(sd, sp, spr, horizon_days=365 * 3)
        except Exception:
            log.exception("valuation forward analysis failed (non-fatal)")

        d = {
            "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "index": "Nifty 50",
            "as_of": cur_d.isoformat(),
            "pe": round(cur_pe, 2), "pb": round(cur_pb, 2), "div_yield": round(cur_dy, 2),
            "reading": read,
            "forward": fwd,
            "year_range": f"{dates[0].year}-{dates[-1].year}",
        }
        if write:
            _write_cache("valuation.json", d)
        return d
    except Exception:
        log.exception("valuation compute failed")
        return None


# ------------------------------------------------------------------ seasonality
def build_seasonality(write: bool = True):
    """Nifty monthly seasonality over max history. One boundary fetch. Returns dict or None."""
    try:
        from shared import seasonality as sz
        # M3: monthly ^NSEI bars through the validated boundary (index ticker, no .NS
        # suffix). min_rows=24 == the old `len(h) < 24` floor; tz-stripping and the
        # NaN/non-positive-close drop now happen inside clean_ohlcv.
        h = fetch_history(None, ticker=_NIFTY, suffix=None, period="max", interval="1mo",
                          required=("Close",), min_rows=24)
        if h is None:
            return None
        dates = [ts.date() for ts in h.index]
        closes = [float(c) for c in h["Close"].values]
        mr = sz.monthly_returns(dates, closes)
        season = sz.seasonality(mr)
        rows = [{"month_num": m, "month": sz.MONTH_NAMES[m], **season[m]} for m in range(1, 13)]
        years = sorted({y for y, _m, _r in mr})
        d = {
            "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "index": "Nifty 50 (^NSEI)", "rows": rows, "summary": sz.summary(season),
            "year_range": f"{years[0]}-{years[-1]}" if years else "?",
        }
        if write:
            _write_cache("seasonality.json", d)
        return d
    except Exception:
        log.exception("seasonality compute failed")
        return None


# ------------------------------------------------------------------ scorecard
# Real, well-documented major equity crashes (facts, not fabricated). 1907 is
# INCLUDED on purpose — it's an exact Benner hit, so keeping it proves the audit
# isn't stacked against Benner.
_CRASHES = [
    {"year": 1907, "name": "Panic of 1907", "region": "Global"},
    {"year": 1929, "name": "Great Crash", "region": "Global"},
    {"year": 1937, "name": "1937 bear", "region": "Global"},
    {"year": 1973, "name": "Oil-crisis bear (73-74)", "region": "Global"},
    {"year": 1987, "name": "Black Monday", "region": "Global"},
    {"year": 1992, "name": "Harshad Mehta scam", "region": "India"},
    {"year": 2000, "name": "Dot-com bust", "region": "Global"},
    {"year": 2008, "name": "Global Financial Crisis", "region": "Both"},
    {"year": 2020, "name": "COVID crash", "region": "Both"},
]
# Benner's classic 1875 panic-year sequence (18-16-20 repeating).
_BENNER_PANIC_YEARS = [1873, 1891, 1907, 1927, 1945, 1965, 1981, 1999, 2019, 2035]


def _monthly_series(sym):
    """(dates, closes) monthly through the validated read boundary, tz-stripped.

    `sym` is an INDEX ticker ("^NSEI" / "^GSPC"), so it is passed as `ticker=` with
    `suffix=None` — never `sym + '.NS'`. The boundary tz-strips, drops NaN/inf closes and
    drops non-positive closes (the old `h[h["Close"] > 0]` filter), then enforces the
    60-bar floor on what SURVIVED. Raises on failure; the caller degrades that section.
    """
    h = fetch_history(None, ticker=sym, suffix=None, period="max", interval="1mo",
                      required=("Close",), min_rows=60)
    if h is None:
        raise ValueError(f"too little trustworthy history for {sym}")
    return [ts.date() for ts in h.index], [float(c) for c in h["Close"].values]


def build_scorecard(write: bool = True):
    """Theory report-card: do timing theories actually work? Measured on real data.
    Momentum (Nifty + S&P), US presidential cycle (S&P), and a Benner panic-year audit
    vs real crashes. Returns dict or None on failure (graceful)."""
    try:
        from shared import theory_scorecard as tsc

        momentum = {}
        for sym, key in ((_NIFTY, "india"), (_SP500, "global")):
            try:
                dts, px = _monthly_series(sym)
                momentum[key] = tsc.momentum_backtest(dts, px, lookback=12)
                momentum[key]["years"] = f"{dts[0].year}-{dts[-1].year}"
            except Exception:
                log.exception("momentum %s failed", sym)
                momentum[key] = None

        presidential = None
        try:
            dts, px = _monthly_series(_SP500)
            ar = tsc.annual_returns(dts, px)
            presidential = tsc.cycle_position_returns(ar, period=4, anchor=1984)
            # string keys so fresh-compute and JSON-cache render identically
            presidential["by_pos"] = {str(k): v for k, v in presidential["by_pos"].items()}
            presidential["years"] = f"{min(ar)}-{max(ar)}" if ar else "?"
        except Exception:
            log.exception("presidential cycle failed")

        benner = tsc.named_year_audit(_BENNER_PANIC_YEARS, _CRASHES,
                                      tolerance=2, data_from=1985, data_to=2030)

        d = {
            "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "momentum": momentum,
            "presidential": presidential,
            "benner": benner,
        }
        if write:
            _write_cache("scorecard.json", d)
        return d
    except Exception:
        log.exception("scorecard compute failed")
        return None


# ------------------------------------------------------------------ orchestration
_SECTIONS = {
    "valuation": build_valuation,
    "seasonality": build_seasonality,
    "scorecard": build_scorecard,
}

# CLI exit codes. scripts/run_engine.py records the child's `returncode` verbatim and marks
# the run `failed` for ANY non-zero code, so these are what make a dead section visible in
# outputs/run_status.json instead of being averaged away by its healthy siblings.
EXIT_OK = 0          # every requested section built
EXIT_DEGRADED = 1    # at least one section built AND at least one failed
EXIT_FAILED = 2      # every requested section failed
EXIT_USAGE = 64      # unknown section name on the command line (sysexits.h EX_USAGE)


def build(sections=None, write: bool = True) -> dict:
    """Build the requested sections (default all). Each is independent — one failing (e.g. an
    NSE block) never blocks the others, and never overwrites a good cache. Returns {section: ok}."""
    # None => build all (the cron default); an explicit [] => build nothing (no accidental fetch).
    todo = list(_SECTIONS) if sections is None else list(sections)
    status = {}
    for name in todo:
        fn = _SECTIONS.get(name)
        if fn is None:
            log.warning("unknown market-context section: %s", name)
            continue
        status[name] = build_section_ok(fn, write)
    return status


def build_section_ok(fn, write: bool) -> bool:
    try:
        return fn(write=write) is not None
    except Exception:
        log.exception("market-context section crashed")
        return False


def cli_report(status: dict) -> tuple[int, str]:
    """Turn a {section: ok} map into (exit_code, one-line marker) — PER-SECTION honesty.

    Why this exists (11-Sep-2026): this ONE module writes THREE registry artifacts, and the
    old CLI printed the dict and always exited 0. So when build_valuation returned None for
    71 straight days (NSE P/E feed dead), the cron still recorded the run as `ok` because
    seasonality and scorecard had succeeded — the AMFI-freeze failure class, where a frozen
    artifact reports healthy. All three rows are `best_effort`, so the gate never tripped
    either; only the artifact-age check eventually noticed, 71 days late.

    The marker NAMES the failed section(s) and goes to stderr, which run_engine.py captures
    into the run record's `exception` field. Not-built is reported as failed, never as a
    silent success (Rule #30). The cache itself is untouched on failure — the last-good
    artifact persists, and the marker is what says it is last-good rather than fresh.
    """
    if not status:
        return EXIT_OK, "market_context: no sections requested (nothing built, nothing failed)"
    built = sorted(k for k, v in status.items() if v)
    failed = sorted(k for k, v in status.items() if not v)
    if not failed:
        return EXIT_OK, "market_context: ok built=" + ",".join(built)
    word, code = (("FAILED", EXIT_FAILED) if not built else ("DEGRADED", EXIT_DEGRADED))
    # ASCII only: run_engine.py captures this stderr line with the platform locale codec,
    # so a non-ASCII dash comes back as mojibake in the run record's `exception` field.
    return code, (
        f"market_context: {word} failed={','.join(failed)} built={','.join(built) or 'none'}"
        f" | cache NOT overwritten for failed section(s); outputs/cache/"
        f"{failed[0]}.json is now LAST-GOOD (stale), not fresh"
    )


def main(argv=None) -> int:
    """CLI entry point. Returns the exit code instead of calling sys.exit, so the per-section
    outcome is testable in-process (and so `python -c` callers can assert on it)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    unknown = [a for a in argv if a not in _SECTIONS]
    if unknown:
        # A typo used to be silently dropped, which turned `market_context.py valution` into
        # "build everything and report ok" — the same silent-success trap, one level up.
        sys.stderr.write(
            "market_context: unknown section(s) %s | known: %s\n"
            % (",".join(unknown), ",".join(sorted(_SECTIONS)))
        )
        return EXIT_USAGE
    status = build(argv or None, write=True)
    code, line = cli_report(status)
    print(line)
    if code != EXIT_OK:
        sys.stderr.write(line + "\n")   # run_engine.py records stderr as `exception`
    return code


if __name__ == "__main__":
    # optional CLI args select sections (default = all): market_context.py valuation scorecard
    sys.exit(main())
