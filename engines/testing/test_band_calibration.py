"""
TEST BAND CALIBRATION + WALKFORWARD - Rule #65 protection for the band system
Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

WHAT THIS PROTECTS:
  1. band_calibration_tracker pure core — the 30-day live self-check (does the
     next-day move really land in the 68% band about 68% of the time?):
       - record_entries dedupes on (for_day, symbol) and copies fields exactly
       - resolve_entries grades in68/in95 correctly (inside / edge / outside),
         gates today's session until 15:35 IST, and leaves missing-close entries
         unresolved with an explicit attempt note (Rule #30: never fabricate)
       - build_calibration_report verdict stays null until >= 30 resolved days,
         then OVERCONFIDENT (<58) / WELL_CALIBRATED (+/-10 of 68) /
         UNDERCONFIDENT (>78)
  2. band_walkforward pure core — the OOS artifact without which no band/flag
     claim is allowed (Rule #65):
       - return r[t] realizes on d[t+1]; event classification uses d[t+1]
       - estimation window strictly precedes the test day (no lookahead: an
         outlier the window never saw MUST land outside its band)
       - big-move flag lift detects a genuine volatility burst (lift > 1)
       - verdict booleans honest (None coverage/lift is never a free pass)

100% NETWORK-FREE: synthetic numpy arrays + injected fake price lookups only.

Run: python -m pytest engines/testing/test_band_calibration.py -q
"""

import os
import sys
from datetime import date, time, timedelta

import numpy as np

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engines.validation.band_calibration_tracker import (
    build_calibration_report, make_price_lookup, record_entries, resolve_entries,
    should_resolve)
from engines.validation.band_walkforward import (
    build_verdict, build_walkforward_report, oos_symbol_stats)
from shared.honesty_guard import assert_no_direction_claims


# ------------------------------------------------------------ synthetic fixtures
def _bands_data():
    """Canonical probability_bands.json shape (per-type blocks + applicable)."""
    return {
        "generated": "2026-06-12 16:00",
        "for_trading_day": "2026-06-15",
        "stocks": [
            {"symbol": "RECLTD", "last_close": 400.0,
             "last_close_date": "2026-06-12", "applicable": "normal",
             "bands": {"normal": {"n": 700, "band68": [-1.2, 1.3],
                                  "band95": [-2.8, 3.1], "median": 0.05},
                       "event": None}},
            {"symbol": "HAL", "last_close": 5000.0,
             "last_close_date": "2026-06-12", "applicable": "event",
             "bands": {"normal": {"n": 700, "band68": [-1.5, 1.6],
                                  "band95": [-3.0, 3.2]},
                       "event": {"n": 12, "band68": [-3.0, 3.2],
                                 "band95": [-6.0, 6.5]}}},
            # no applicable band -> must be skipped, never guessed (Rule #30)
            {"symbol": "NOBAND", "last_close": 100.0, "applicable": None,
             "bands": {"normal": None}},
        ],
    }


def _unresolved(symbol, for_day, base_close, band68, band95, band_type="normal"):
    return {"recorded_at": "2026-06-12 16:05", "for_day": for_day,
            "symbol": symbol, "base_close": base_close,
            "base_close_date": "2026-06-12", "band68": list(band68),
            "band95": list(band95), "band_type": band_type, "resolved": False}


def _resolved(symbol, for_day, in68, in95=True, band_type="normal"):
    e = _unresolved(symbol, for_day, 100.0, [-1, 1], [-2, 2], band_type)
    e.update({"resolved": True, "actual_close": 100.5, "actual_return_pct": 0.5,
              "in68": bool(in68), "in95": bool(in95),
              "resolved_at": "2026-06-16 16:00"})
    return e


def _day(i):
    return (date(2026, 4, 1) + timedelta(days=i)).isoformat()


# ------------------------------------------------------------------ record_entries
def test_record_entries_copies_fields_and_skips_bandless():
    new = record_entries(_bands_data(), [], recorded_at="2026-06-12 16:05")
    assert [e["symbol"] for e in new] == ["RECLTD", "HAL"]  # NOBAND skipped
    rec = new[0]
    assert rec["for_day"] == "2026-06-15"
    assert rec["base_close"] == 400.0
    assert rec["base_close_date"] == "2026-06-12"
    assert rec["band68"] == [-1.2, 1.3]
    assert rec["band95"] == [-2.8, 3.1]
    assert rec["band_type"] == "normal"
    assert rec["resolved"] is False
    # the event stock must snapshot the EVENT band (its applicable one)
    hal = new[1]
    assert hal["band_type"] == "event"
    assert hal["band68"] == [-3.0, 3.2]
    assert hal["band95"] == [-6.0, 6.5]


def test_record_entries_dedupes_on_for_day_symbol():
    existing = [{"for_day": "2026-06-15", "symbol": "RECLTD"}]
    new = record_entries(_bands_data(), existing)
    assert [e["symbol"] for e in new] == ["HAL"]
    # same file recorded twice -> second run adds nothing
    again = record_entries(_bands_data(), existing + new)
    assert again == []


def test_record_entries_accepts_dict_form_stocks():
    data = {"for_trading_day": "2026-06-15",
            "stocks": {"ITC": {"last_close": 450.0, "last_close_date": "2026-06-12",
                               "applicable": "normal",
                               "bands": {"normal": {"band68": [-1, 1],
                                                    "band95": [-2, 2]}}}}}
    new = record_entries(data, [])
    assert len(new) == 1 and new[0]["symbol"] == "ITC"
    assert new[0]["base_close_date"] == "2026-06-12"


# ----------------------------------------------------------------- resolve_entries
def test_resolve_inside_edge_outside():
    today = date(2026, 6, 16)   # for_day strictly past -> resolvable any time
    entries = [
        _unresolved("A", "2026-06-15", 100.0, [-1.0, 2.0], [-5.0, 5.0]),  # +1.0
        _unresolved("B", "2026-06-15", 100.0, [-1.0, 2.0], [-5.0, 5.0]),  # +3.0
        _unresolved("C", "2026-06-15", 100.0, [-1.0, 2.0], [-5.0, 5.0]),  # +6.0
        # exact-edge: 150/100 -> +50.0 exactly (binary-exact), hi == 50.0
        _unresolved("D", "2026-06-15", 100.0, [-1.0, 50.0], [-60.0, 60.0]),
    ]
    prices = {"A": 101.0, "B": 103.0, "C": 106.0, "D": 150.0}
    out, n = resolve_entries(entries, lambda s, d: prices.get(s), today, time(10, 0))
    assert n == 4
    a, b, c, d = out
    assert a["resolved"] and a["in68"] and a["in95"]
    assert b["resolved"] and not b["in68"] and b["in95"]
    assert c["resolved"] and not c["in68"] and not c["in95"]
    assert d["in68"] and d["in95"]                  # boundary value counts inside
    assert d["actual_return_pct"] == 50.0
    assert abs(a["actual_return_pct"] - 1.0) < 1e-6
    # originals never mutated (pure core)
    assert entries[0]["resolved"] is False


def test_resolve_today_session_gating():
    today = date(2026, 6, 15)
    entries = [_unresolved("A", "2026-06-15", 100.0, [-1, 1], [-2, 2])]
    lookup = lambda s, d: 100.5
    out, n = resolve_entries(entries, lookup, today, time(15, 34))
    assert n == 0 and out[0]["resolved"] is False    # before 15:35 -> wait
    out, n = resolve_entries(entries, lookup, today, time(15, 35))
    assert n == 1 and out[0]["resolved"] is True     # at/after 15:35 -> grade
    # future for_day never resolves regardless of clock
    fut = [_unresolved("A", "2026-06-16", 100.0, [-1, 1], [-2, 2])]
    out, n = resolve_entries(fut, lookup, today, time(16, 0))
    assert n == 0 and out[0]["resolved"] is False
    assert not should_resolve("2026-06-16", today, time(16, 0))


def test_resolve_missing_close_stays_unresolved_with_note():
    entries = [_unresolved("A", "2026-06-15", 100.0, [-1, 1], [-2, 2])]
    out, n = resolve_entries(entries, lambda s, d: None, date(2026, 6, 16), time(10, 0))
    assert n == 0
    assert out[0]["resolved"] is False
    assert "attempt_note" in out[0] and "unavailable" in out[0]["attempt_note"]
    assert "actual_return_pct" not in out[0]         # nothing fabricated


def test_resolve_refuses_zero_window_tautology():
    """REGRESSION: base_close_date == for_day means the
    'return' is close(D)/close(D)-1 = 0% — always inside every band. Resolving
    that would FABRICATE the calibration metric; it must be refused forever."""
    e = _unresolved("A", "2026-06-15", 100.0, [-1, 1], [-2, 2])
    e["base_close_date"] = "2026-06-15"              # same day as for_day
    out, n = resolve_entries([e], lambda s, d: 100.0, date(2026, 6, 16), time(16, 0))
    assert n == 0
    assert out[0]["resolved"] is False
    assert "tautology" in out[0]["attempt_note"]
    assert "in68" not in out[0]


def test_record_refuses_zero_window_snapshot():
    """Record-side defense for the same case: a bands file whose stock
    last_close_date equals for_trading_day must not enter the ledger."""
    data = {"for_trading_day": "2026-06-15",
            "stocks": [{"symbol": "ITC", "last_close": 450.0,
                        "last_close_date": "2026-06-15",   # == for_day -> refuse
                        "applicable": "normal",
                        "normal": {"n": 250, "band68": [-1, 1], "band95": [-2, 2]}}]}
    assert record_entries(data, []) == []


def test_record_refuses_missing_base_date():
    """A snapshot with NO base date is un-gradeable (can't prove
    non-tautology) and must be refused, not recorded."""
    data = {"for_trading_day": "2026-06-15",
            "stocks": [{"symbol": "ITC", "last_close": 450.0,   # no last_close_date
                        "applicable": "normal",
                        "normal": {"n": 250, "band68": [-1, 1], "band95": [-2, 2]}}]}
    assert record_entries(data, []) == []


def test_resolve_refuses_missing_base_date():
    """Resolve-side twin: an entry with no base date stays unresolved with a note,
    never graded against a fabricated zero window."""
    e = _unresolved("A", "2026-06-15", 100.0, [-1, 1], [-2, 2])
    e["base_close_date"] = ""                        # missing
    out, n = resolve_entries([e], lambda s, d: 105.0, date(2026, 6, 16), time(16, 0))
    assert n == 0
    assert out[0]["resolved"] is False
    assert "base date unknown" in out[0]["attempt_note"]


# ------------------------------------------------- M5: the price lookup boundary
def _patch_market_data(monkeypatch, result, seen=None):
    """Patch shared.market_data.fetch_history. make_price_lookup imports it lazily
    (inside the function), so patching the module attribute is what the closure sees."""
    import shared.market_data as md

    def fake_fetch(symbol, **kw):
        if seen is not None:
            seen["symbol"] = symbol
            seen.update(kw)
        return result
    monkeypatch.setattr(md, "fetch_history", fake_fetch)


def test_price_lookup_goes_through_the_validated_boundary(monkeypatch):
    """M5: closes come from shared.market_data.fetch_history (which drops NaN/inf/
    non-positive rows), with the ticker built by shared.event_universe.yf_symbol."""
    import pandas as pd
    from shared.event_universe import yf_symbol
    idx = pd.DatetimeIndex([pd.Timestamp("2026-06-15"), pd.Timestamp("2026-06-16")])
    df = pd.DataFrame({"Close": [101.0, 102.0]}, index=idx)
    seen = {}
    _patch_market_data(monkeypatch, df, seen)

    lookup = make_price_lookup(period="1mo")
    assert lookup("RECLTD", date(2026, 6, 15)) == 101.0
    assert seen["ticker"] == yf_symbol("RECLTD") == "RECLTD.NS"
    assert tuple(seen["required"]) == ("Close",)
    assert seen["min_rows"] >= 1
    assert seen["period"] == "1mo"
    # one fetch per symbol: the second date is served from the cache
    seen.clear()
    assert lookup("RECLTD", date(2026, 6, 16)) == 102.0
    assert seen == {}
    # a date the (clean) frame does not carry is simply absent, never interpolated
    assert lookup("RECLTD", date(2026, 6, 17)) is None


def test_fetch_failure_leaves_entry_unresolved_never_graded(monkeypatch):
    """M5 CORE HONESTY RULE: fetch_history returns None on any vendor/network failure.
    The band entry must then stay UNRESOLVED with an explicit note — it must NEVER be
    graded (a fabricated in-band day would flatter live coverage, which is exactly the
    Rule #65 evidence this ledger exists to produce)."""
    _patch_market_data(monkeypatch, None)
    lookup = make_price_lookup()
    assert lookup("RECLTD", date(2026, 6, 15)) is None

    entries = [_unresolved("RECLTD", "2026-06-15", 100.0, [-1, 1], [-2, 2])]
    out, n = resolve_entries(entries, lookup, date(2026, 6, 16), time(16, 0))
    assert n == 0
    assert out[0]["resolved"] is False
    assert "unavailable" in out[0]["attempt_note"]
    # nothing fabricated: no return, no in-band verdict
    for k in ("actual_close", "actual_return_pct", "in68", "in95"):
        assert k not in out[0]
    # and the unresolved entry is DISCLOSED in the report, not dropped
    rep = build_calibration_report(out, date(2026, 6, 16))
    assert rep["n_recorded"] == 1 and rep["n_resolved"] == 0 and rep["n_unresolved"] == 1
    assert rep["coverage"]["band68"]["coverage_pct"] is None


def test_record_entries_real_probability_bands_schema():
    """Lock the REAL build_stock_entry shape (top-level normal/event blocks)."""
    data = {"for_trading_day": "2026-06-15",
            "stocks": [{"symbol": "ITC", "last_close": 450.0,
                        "last_close_date": "2026-06-12",
                        "n_normal": 700, "n_event": 9,
                        "normal": {"n": 250, "band68": [-1.2, 1.3],
                                   "band95": [-2.8, 3.1], "median": 0.0},
                        "event": None, "tomorrow_is_event_day": False,
                        "applicable": "normal"}]}
    new = record_entries(data, [])
    assert len(new) == 1
    assert new[0]["band68"] == [-1.2, 1.3]
    assert new[0]["band_type"] == "normal"


# ---------------------------------------------------------- build_calibration_report
def _report_with_coverage(n_days, n_in68):
    entries = [_resolved(f"S{i}", _day(i), in68=(i < n_in68),
                         band_type=("normal" if i % 2 == 0 else "event"))
               for i in range(n_days)]
    return build_calibration_report(entries, date(2026, 6, 16))


def test_report_well_calibrated_at_70pct():
    rep = _report_with_coverage(40, 28)              # 28/40 = 70%
    assert rep["n_recorded"] == 40 and rep["n_resolved"] == 40
    assert rep["coverage"]["band68"]["coverage_pct"] == 70.0
    assert rep["coverage"]["band68"]["expected"] == 68
    assert rep["coverage"]["band95"]["coverage_pct"] == 100.0
    assert rep["days_observed"] == 40
    assert rep["self_report"]["ready"] is True
    assert rep["self_report"]["verdict"] == "WELL_CALIBRATED"
    assert rep["first_recorded_day"] == _day(0)
    # band-type split present and adds up
    bt = rep["by_band_type"]
    assert bt["normal"]["band68"]["n"] + bt["event"]["band68"]["n"] == 40


def test_report_overconfident_at_50pct():
    rep = _report_with_coverage(40, 20)              # 50% < 58 -> bands too narrow
    assert rep["self_report"]["verdict"] == "OVERCONFIDENT"


def test_report_underconfident_at_90pct():
    rep = _report_with_coverage(40, 36)              # 90% > 78 -> bands too wide
    assert rep["self_report"]["verdict"] == "UNDERCONFIDENT"


def test_report_not_ready_below_30_days():
    rep = _report_with_coverage(10, 5)
    assert rep["self_report"]["ready"] is False
    assert rep["self_report"]["verdict"] is None     # no verdict from small sample
    assert rep["self_report"]["needed_days"] == 30


def test_report_empty_ledger_safe():
    rep = build_calibration_report([], date(2026, 6, 16))
    assert rep["n_recorded"] == 0
    assert rep["coverage"]["band68"]["coverage_pct"] is None
    assert rep["self_report"]["verdict"] is None
    assert rep["n_unresolved"] == 0
    assert "honesty" in rep                          # sibling-artifact key parity


def test_report_discloses_unresolved_count():
    """Survivorship honesty: unresolved entries (suspensions correlate with big
    moves) must be COUNTED in the report, never silently dropped."""
    entries = [_resolved(f"S{i}", _day(i), in68=True) for i in range(5)]
    entries.append(_unresolved("STUCK", "2026-06-15", 100.0, [-1, 1], [-2, 2]))
    rep = build_calibration_report(entries, date(2026, 6, 16))
    assert rep["n_recorded"] == 6
    assert rep["n_resolved"] == 5
    assert rep["n_unresolved"] == 1


# ------------------------------------------------------- walk-forward alignment
def _outlier_series():
    """60 mild random returns with one +25% outlier at return index 45."""
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0, 0.5, 60)                  # percent
    rets[45] = 25.0
    closes = 100.0 * np.cumprod(np.concatenate(([1.0], 1.0 + rets / 100.0)))
    highs, lows = closes * 1.002, closes * 0.998
    dates = [date(2025, 1, 1) + timedelta(days=i) for i in range(len(closes))]
    return dates, closes, highs, lows


def test_walkforward_alignment_and_no_lookahead():
    dates, closes, highs, lows = _outlier_series()
    event_dates = {dates[46]}    # r[45] realizes on d[46] -> that's the event day
    stats = oos_symbol_stats(dates, closes, highs, lows, event_dates, est_window=30)
    assert stats is not None
    pos = 45 - 30                # outlier's position in the UNCONDITIONAL arrays
    # realization-date alignment: OOS day for r[45] is d[46]
    assert stats["oos_dates"][pos] == dates[46]
    # event classification keys off d[t+1]
    assert stats["event_mask"][pos]
    assert int(stats["event_mask"].sum()) == 1
    # NO LOOKAHEAD: estimation window never saw the +25% day -> outside both bands
    assert not stats["inside68"][pos]
    assert not stats["inside95"][pos]
    # band math is sane on ordinary days (mostly inside)
    assert float(np.mean(stats["inside68"])) > 0.4
    # LIVE formula: the lone event day has 0 prior events (< min 8) -> SKIPPED,
    # never guessed; normal days tested once 30 normal returns accumulated
    lv = stats["live"]
    assert lv is not None
    assert lv["skipped_event_days"] == 1
    assert int(lv["is_event"].sum()) == 0            # no event band was quotable
    assert lv["indices"].size == 29                  # k=30..59 minus the event day
    assert stats["n_oos"] == 29                      # headline n = live-formula n
    # report structure: live formula is the headline, unconditional is reference
    rep = build_walkforward_report({"TEST": stats}, [], est_window=30)
    assert rep["aggregate"]["band68"]["n"] == 29
    assert rep["event_band"]["skipped_event_days"] == 1
    assert rep["event_band"]["band68"]["n"] == 0
    ur = rep["unconditional_reference"]
    assert ur["aggregate"]["band68"]["n"] == 30
    assert ur["event_days"]["band68"]["n"] == 1
    assert ur["event_days"]["band68"]["inside"] == 0
    assert ur["normal_days"]["band68"]["n"] == 29
    assert rep["n_stocks"] == 1 and rep["oos_days_total"] == 29
    assert rep["per_stock"][0]["symbol"] == "TEST"
    assert rep["per_stock"][0]["n_oos_days"] == 29
    assert rep["aggregate"]["band68"]["expected"] == 68
    assert rep["aggregate"]["band95"]["expected"] == 95


def test_live_formula_walkforward_event_band_no_lookahead():
    """The LIVE event-band estimator: first min_event events are skipped; later
    event days are graded against PRIOR events only (an outlier the prior
    events never saw must land outside)."""
    from shared.return_bands import live_formula_walkforward
    n = 120
    returns = np.full(n, 0.1)
    is_event = np.zeros(n, dtype=bool)
    event_idx = list(range(5, 105, 10))              # 10 event days
    for k in event_idx:
        is_event[k] = True
        returns[k] = 0.2                             # events: steady 0.2%
    returns[event_idx[-1]] = 50.0                    # last event: wild outlier
    res = live_formula_walkforward(returns, is_event,
                                   normal_window=50, min_normal=10, min_event=8)
    assert res is not None
    assert res["skipped_event_days"] == 8            # first 8 events un-bandable
    ev_tested = res["is_event"]
    assert int(ev_tested.sum()) == 2                 # events 9 and 10 tested
    ev_in68 = res["inside68"][ev_tested]
    assert bool(ev_in68[0]) is True                  # 0.2 vs prior-0.2 band: inside
    assert bool(ev_in68[1]) is False                 # 50.0 outlier: outside (no lookahead)
    # constant normal returns -> normal band always contains 0.1
    norm_in68 = res["inside68"][~ev_tested]
    assert norm_in68.all()


# ------------------------------------------------------------- big-move flag lift
def _burst_series(n_calm=150, n_burst=60):
    """Calm +/-0.2% regime then a +/-3% volatility burst (ranges widen too)."""
    closes = [100.0]
    for i in range(n_calm + n_burst - 1):
        amp = 0.002 if i < n_calm - 1 else 0.03
        closes.append(closes[-1] * (1.0 + (amp if i % 2 == 0 else -amp)))
    closes = np.asarray(closes)
    spread = np.where(np.arange(len(closes)) < n_calm, 0.004, 0.06)
    highs, lows = closes * (1.0 + spread / 2.0), closes * (1.0 - spread / 2.0)
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(len(closes))]
    return dates, closes, highs, lows


def test_flag_lift_detects_volatility_burst():
    dates, closes, highs, lows = _burst_series()
    stats = oos_symbol_stats(dates, closes, highs, lows, set(), est_window=100)
    assert stats is not None
    rep = build_walkforward_report({"TEST": stats}, [], est_window=100)
    bm = rep["big_move_flag"]
    assert bm["flag_days"]["n"] > 0 and bm["normal_days"]["n"] > 0
    assert bm["lift"] is not None and bm["lift"] > 1.0   # flagged days move more
    assert bm["threshold"] == 1.25


# ------------------------------------------------------------------ verdict logic
def test_verdict_booleans():
    v = build_verdict(68.0, 95.0, 1.5)
    assert v["bands_honest_68"] and v["bands_honest_95"] and v["flag_informative"]
    v = build_verdict(73.0, 98.0, 1.2)               # boundary tolerances inclusive
    assert v["bands_honest_68"] and v["bands_honest_95"] and v["flag_informative"]
    v = build_verdict(62.9, 91.9, 1.19)              # just outside tolerances
    assert not v["bands_honest_68"] and not v["bands_honest_95"]
    assert not v["flag_informative"]
    v = build_verdict(None, None, None)              # no data is never a pass
    assert not v["bands_honest_68"] and not v["bands_honest_95"]
    assert not v["flag_informative"]


def test_verdict_event_band_gated_on_pooled_n():
    """Event band may be called validated ONLY at n>=100 pooled tests AND
    coverage within +/-10 of 68 — small perfect samples are noise, not proof."""
    assert build_verdict(68, 95, 1.5, event_cov68=66.0, event_n=150)["event_band_validated"]
    assert not build_verdict(68, 95, 1.5, event_cov68=66.0, event_n=50)["event_band_validated"]
    assert not build_verdict(68, 95, 1.5, event_cov68=50.0, event_n=300)["event_band_validated"]
    assert not build_verdict(68, 95, 1.5)["event_band_validated"]


def test_empty_walkforward_report_fails_verdict():
    rep = build_walkforward_report({}, ["X: no history"])
    assert rep["aggregate"]["band68"]["coverage_pct"] is None
    assert rep["verdict"]["bands_honest_68"] is False
    assert rep["verdict"]["event_band_validated"] is False
    assert rep["big_move_flag"]["lift"] is None
    assert rep["symbols_failed"] == ["X: no history"]


# -------------------------------------------------------------- honesty firewall
def test_report_language_contains_no_direction_claims():
    """Rule #65: nothing these modules emit may smell like a direction prediction."""
    rep = build_walkforward_report({}, [])
    assert_no_direction_claims(rep["verdict"]["note"])
    assert_no_direction_claims(rep["honesty"]["rule"])
    cal = build_calibration_report([], date(2026, 6, 16))
    assert_no_direction_claims(cal["verdict_rule"])
    assert_no_direction_claims(cal["artifact_note"])


if __name__ == "__main__":
    # plain-python runner (pytest not required). Tests that need a pytest fixture
    # (monkeypatch) are listed as SKIPPED here rather than silently omitted — run
    # `python -m pytest engines/testing/test_band_calibration.py -q` for the full set.
    import inspect

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ran = skipped = 0
    for fn in fns:
        if inspect.signature(fn).parameters:
            print(f"SKIP {fn.__name__} (needs pytest fixtures)")
            skipped += 1
            continue
        fn()
        ran += 1
        print(f"PASS {fn.__name__}")
    print(f"{ran} tests passed, {skipped} skipped (run under pytest for those)")
