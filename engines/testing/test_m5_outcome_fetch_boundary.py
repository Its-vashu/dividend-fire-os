"""
M5 — the outcome-recording paths must fetch through the validated read boundary,
and must NEVER turn a fetch failure into an outcome.

WHY THIS FILE EXISTS
--------------------
band_calibration_tracker, hold_tracker, next_day_paper_tracker, profit_to_dividend_pipeline
and research_ingest are where a bar becomes a RECORD: a win, a loss, a booked profit, a row
in the point-in-time research panel. A corrupt bar here does not just produce a bad number
on a page — it writes a wrong win/loss into the evidence ledger that every Rule #65 claim is
later computed from, permanently.

So two invariants are locked here:
  1. every window walked for a target/stop touch declares the OHLC columns it reads as
     `required`, so a NaN High is DROPPED at the boundary and never read as "not touched";
  2. when fetch_history returns None (vendor down, IP block, delisted), the record stays
     UNRESOLVED / PENDING. Never LOSS. Never EXPIRED. Never TIMEOUT. Never a plan priced
     off a hardcoded number.

band_calibration_tracker + next_day_paper_tracker have their own suites
(test_band_calibration.py, test_next_day_paper_tracker.py); this file covers the other three.

100% offline: the boundary is monkeypatched, sqlite writes are stubbed.
Run: AUTH_ENABLED=false python -m pytest engines/testing/test_m5_outcome_fetch_boundary.py -q
"""
import os
import sys

import pandas as pd
import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import engines.execution.profit_to_dividend_pipeline as p2d
import engines.research.research_ingest as ing
import engines.validation.hold_tracker as ht


def _ohlc(n=3, high=100.0, low=95.0, close=99.0, start="2026-07-11"):
    idx = pd.date_range(start, periods=n)
    return pd.DataFrame({"High": [high] * n, "Low": [low] * n, "Close": [close] * n},
                        index=idx)


# ===========================================================  hold_tracker._resolve
def _patch_ht(monkeypatch, result, seen=None):
    def fake_fetch(symbol, **kw):
        if seen is not None:
            seen["symbol"] = symbol
            seen.update(kw)
        return result
    monkeypatch.setattr(ht, "fetch_history", fake_fetch)


def _hold(**over):
    r = {"plan_date": "2026-07-10", "symbol": "X", "entry": 100.0,
         "target_3pct": 103.0, "target_5pct": 105.0, "status": "OPEN",
         "days_held": 0, "progress_pct": 0.0, "cur_ret_pct": 0.0}
    r.update(over)
    return r


def test_hold_resolve_declares_ohlc_required(monkeypatch):
    """The window is walked for a TARGET TOUCH, so the bar's High/Low/Close must be
    declared required — a bar non-finite in any of them is corrupt for touch detection
    and must be dropped, not read as 'target not touched'."""
    seen = {}
    _patch_ht(monkeypatch, _ohlc(high=101.0, close=100.5), seen)
    ht._resolve(_hold())
    assert set(seen["required"]) == {"High", "Low", "Close"}
    assert seen["min_rows"] >= 1
    assert seen["symbol"] == "X"
    assert seen["period"] == "1y"


def test_hold_resolve_win_still_detected(monkeypatch):
    """Behaviour preserved: a real +3% touch still resolves to WIN3."""
    _patch_ht(monkeypatch, _ohlc(high=104.0, close=103.5))
    r = ht._resolve(_hold())
    assert r["status"] == "WIN3"
    assert r["days_held"] == 1
    assert r["progress_pct"] == 100.0


def test_hold_resolve_fetch_failure_leaves_hold_open_and_ungraded(monkeypatch):
    """M5 CORE HONESTY RULE: no trustworthy history => the hold stays OPEN with an
    explicit note. It must NOT become TIMEOUT, and it must not silently keep a stale
    progress number as if it had been checked."""
    _patch_ht(monkeypatch, None)
    r = ht._resolve(_hold(days_held=7, progress_pct=40.0))
    assert r["status"] == "OPEN"
    assert "exit_date" not in r
    assert "left OPEN" in r["last_check_note"]
    # a genuine outage does not invent progress: days_held/progress are untouched
    assert r["days_held"] == 7 and r["progress_pct"] == 40.0


def test_hold_resolve_clears_stale_note_once_data_returns(monkeypatch):
    """The pending note must not survive a successful later check (it would read as a
    live warning about data that is now fine)."""
    r = _hold()
    _patch_ht(monkeypatch, None)
    ht._resolve(r)
    assert "last_check_note" in r
    _patch_ht(monkeypatch, _ohlc(high=101.0, close=100.5))
    ht._resolve(r)
    assert "last_check_note" not in r
    assert r["status"] == "OPEN"          # still maturing, honestly


def test_hold_check_does_not_grade_unfetchable_holds(monkeypatch, tmp_path):
    """End-to-end: an outage during check() leaves the ledger OPEN and contributes no
    win/loss to the honest_view denominator."""
    led = tmp_path / "hold_ledger.jsonl"
    monkeypatch.setattr(ht, "LEDGER", str(led))
    monkeypatch.setattr(ht, "REPORT", str(tmp_path / "hold_report.json"))
    ht._write_ledger([_hold()])
    _patch_ht(monkeypatch, None)

    out = ht.check()
    assert out["total_holds"] == 1
    assert out["hit_3pct"] == 0 and out["timed_out"] == 0
    assert out["still_maturing"] == 1
    assert out["win_rate_resolved_pct"] is None       # nothing resolved => no claim
    assert out["honest_view"]["honest_win_rate_pct"] is None


# ==============================================  profit_to_dividend_pipeline pricing
@pytest.fixture(autouse=True)
def _clear_price_cache():
    p2d._price_cache.clear()
    yield
    p2d._price_cache.clear()


def test_price_rejects_non_finite_and_non_positive():
    assert p2d._valid_price(float("nan")) is None
    assert p2d._valid_price(float("inf")) is None      # `x > 0` alone would let inf pass
    assert p2d._valid_price(0) is None
    assert p2d._valid_price(-5) is None
    assert p2d._valid_price("abc") is None
    assert p2d._valid_price(None) is None
    assert p2d._valid_price("325.45") == 325.45


def test_get_live_price_returns_none_instead_of_stale_fallback(monkeypatch):
    """M5: the hardcoded May-2026 `fallback_price` is gone. A vendor outage must yield
    None (=> no plan), never a months-old price dressed up as today's."""
    monkeypatch.setattr(p2d, "YF_AVAILABLE", True)
    monkeypatch.setattr(p2d, "yf", type("YF", (), {
        "Ticker": staticmethod(lambda t: (_ for _ in ()).throw(RuntimeError("vendor down")))
    }))
    monkeypatch.setattr(p2d, "fetch_history", lambda *a, **k: None)
    assert p2d.get_live_price("RECLTD.NS") is None
    # and no dividend-universe entry carries a fallback price any more
    assert all("fallback_price" not in d for d in p2d.DIVIDEND_UNIVERSE)


def test_get_live_price_uses_the_validated_two_day_lookup(monkeypatch):
    """When fast_info is unusable, the 2-day close comes through fetch_history with
    suffix=None (the ticker already carries .NS) and required=("Close",)."""
    monkeypatch.setattr(p2d, "YF_AVAILABLE", True)

    class _FI:
        last_price = float("nan")          # unusable -> must fall through, not be used

    monkeypatch.setattr(p2d, "yf", type("YF", (), {
        "Ticker": staticmethod(lambda t: type("T", (), {"fast_info": _FI})())
    }))
    seen = {}

    def fake_fetch(symbol, **kw):
        seen["symbol"] = symbol
        seen.update(kw)
        return pd.DataFrame({"Close": [300.0, 325.45]},
                            index=pd.date_range("2026-07-17", periods=2))
    monkeypatch.setattr(p2d, "fetch_history", fake_fetch)

    assert p2d.get_live_price("RECLTD.NS") == 325.45
    assert seen["symbol"] == "RECLTD.NS"
    assert seen["suffix"] is None
    assert tuple(seen["required"]) == ("Close",)
    assert seen["period"] == "2d"


def test_no_plan_is_emitted_when_no_price_can_be_verified(monkeypatch):
    """The whole point: an unpriceable run produces NO recycle plan, so no wrong share
    count / 'dividend locked forever' figure enters the append-only audit log."""
    monkeypatch.setattr(p2d, "get_live_price", lambda ticker: None)
    target, options = p2d.pick_recycle_target(5000.0)
    assert target is None
    assert len(options) == len(p2d.DIVIDEND_UNIVERSE)
    assert all(o["current_price"] is None and o["price_source"] == "unavailable"
               for o in options)

    trade = {"symbol": "COALINDIA", "tf": "1D", "date_placed": "2026-07-10",
             "source_file": "mass_paper_trades.json", "entry_price": 400.0,
             "target_price": 412.0, "shares": 10}
    assert p2d.build_recycle_plan(trade, 120.0) is None


def test_partial_pricing_only_ranks_verified_options(monkeypatch):
    """An unverifiable candidate must not compete on price — 'unknown' is not 'cheap'.
    The plan is built from the cheapest VERIFIED option, and the unpriced one is
    disclosed as null rather than as a stale number."""
    prices = {"RECLTD.NS": None, "COALINDIA.NS": 468.25, "PFC.NS": None, "NTPC.NS": 365.0}
    monkeypatch.setattr(p2d, "get_live_price", lambda ticker: prices[ticker])
    target, _ = p2d.pick_recycle_target(5000.0)
    assert target["symbol"] == "NTPC"                 # cheapest among the priced ones

    trade = {"symbol": "COALINDIA", "tf": "1D", "date_placed": "2026-07-10",
             "source_file": "mass_paper_trades.json", "entry_price": 400.0,
             "target_price": 412.0, "shares": 10}
    plan = p2d.build_recycle_plan(trade, 5000.0)
    assert plan["recycle_into"] == "NTPC"
    assert plan["recycle_shares"] == 13                # floor(5000 / 365)
    by_sym = {o["symbol"]: o for o in plan["options_considered"]}
    assert by_sym["RECLTD"]["price"] is None
    assert by_sym["RECLTD"]["price_source"] == "unavailable"
    assert by_sym["NTPC"]["price"] == 365.0
    assert by_sym["NTPC"]["price_source"] == "live_verified"


# ==================================================================  research_ingest
class _FakeRdb:
    """Records what would have been written, so no sqlite file is touched."""

    def __init__(self):
        self.bhav, self.index_rows, self.gaps = [], [], []

    def upsert_bhavcopy(self, con, rows):
        self.bhav.extend(rows)

    def upsert_index_tri(self, con, rows):
        self.index_rows.extend(rows)

    def record_gap(self, con, *a, **k):
        self.gaps.append((a, k))


def test_research_ingest_prices_keeps_auto_adjust_false(monkeypatch):
    """PIT PANEL INTEGRITY: auto_adjust MUST stay False. Corp actions live in their own
    table and are applied at USE time; baking yfinance's dividend back-adjustment into
    the stored bars would silently rewrite every historical price in the panel."""
    fake = _FakeRdb()
    monkeypatch.setattr(ing, "rdb", fake)
    seen = []

    def fake_fetch(symbol, **kw):
        seen.append((symbol, kw))
        return pd.DataFrame({"Open": [10.0], "High": [11.0], "Low": [9.0],
                             "Close": [10.5], "Volume": [1234.0]},
                            index=pd.DatetimeIndex([pd.Timestamp("2026-07-17")]))
    monkeypatch.setattr(ing, "fetch_history", fake_fetch)

    out = ing.ingest_prices(None, symbols=["COALINDIA"], period="10y")
    assert out["loaded"] == ["COALINDIA"] and out["rows"] == 1
    sym, kw = seen[0]
    assert sym == "COALINDIA"
    assert kw["auto_adjust"] is False
    assert set(kw["required"]) == {"Open", "High", "Low", "Close"}
    assert kw["min_rows"] == 200          # preserves the old `len(h) < 200 -> failed` rule
    assert fake.bhav[0][:2] == ("2026-07-17", "COALINDIA")
    assert fake.bhav[0][6] == 1234.0      # volume
    assert fake.bhav[0][7] is None        # delivery% stays an explicit GAP


def test_research_ingest_prices_records_failure_not_a_partial_row(monkeypatch):
    """fetch_history returns None for both 'vendor failed' and 'too short'. Either way
    the symbol is recorded as FAILED — never a truncated/patched series."""
    fake = _FakeRdb()
    monkeypatch.setattr(ing, "rdb", fake)
    monkeypatch.setattr(ing, "fetch_history", lambda *a, **k: None)
    out = ing.ingest_prices(None, symbols=["COALINDIA", "NTPC"], period="10y")
    assert out["loaded"] == [] and sorted(out["failed"]) == ["COALINDIA", "NTPC"]
    assert out["rows"] == 0
    assert fake.bhav == []


def test_research_ingest_indices_keeps_auto_adjust_false_and_raw_ticker(monkeypatch):
    """Index tickers ("^NSEI") are NOT NSE equity symbols -> suffix=None, and
    auto_adjust stays explicitly False so the intent is auditable."""
    fake = _FakeRdb()
    monkeypatch.setattr(ing, "rdb", fake)
    seen = []

    def fake_fetch(symbol, **kw):
        seen.append((symbol, kw))
        return pd.DataFrame({"Close": [24000.0]},
                            index=pd.DatetimeIndex([pd.Timestamp("2026-07-17")]))
    monkeypatch.setattr(ing, "fetch_history", fake_fetch)

    out = ing.ingest_indices(None, index_map={"^NSEI": "NIFTY50"}, period="max")
    assert out["loaded"] == ["NIFTY50"]
    sym, kw = seen[0]
    assert sym == "^NSEI"
    assert kw["suffix"] is None
    assert kw["auto_adjust"] is False
    assert kw["min_rows"] == 100          # preserves the old `len(h) < 100 -> skip` rule
    assert fake.index_rows[0] == ("2026-07-17", "NIFTY50", 24000.0, 0, "yfinance:^NSEI")


def test_volume_gap_stays_a_gap():
    """Missing/non-finite volume must be NULL, not 0 — zero volume is a real and
    DIFFERENT fact (a session with no trades)."""
    assert ing._volume(None) is None
    assert ing._volume(float("nan")) is None
    assert ing._volume(float("inf")) is None
    assert ing._volume("") is None
    assert ing._volume(0) == 0.0          # a genuine zero is preserved as zero
    assert ing._volume(1234) == 1234.0
