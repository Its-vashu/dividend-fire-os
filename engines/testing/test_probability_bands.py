"""
TEST PROBABILITY BANDS + BIG MOVE FLAG - Rule #65 honesty firewall tests.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system

Protects (100% network-free, deterministic):
  1. Band math: 68% band nested inside 95% band, sample sizes correct, the
     MIN_SAMPLE=30 / MIN_EVENT_SAMPLE=8 honesty floors refuse small samples.
  2. split_event_normal: event-day returns leave the normal-day distribution.
  3. Hinglish builders: every message carries "Direction UNKNOWN", carries its
     sample size n, uses Rule #23 two-decimal +/- formatting, and passes the
     shared.honesty_guard direction-claim firewall.
  4. Big-move flag logic: 0/1/2 reasons -> NORMAL/ELEVATED/HIGH, the 1.25 ATR
     expansion threshold edge, None-ratio handling.
  5. atr_expansion_ratio geometry: flat-vol series ~1.0, last-20-day vol burst
     expands above threshold, short history refuses (None).
  6. The guard itself catches doctored direction text ("NTPC bullish kal").
  7. The local reaction_session_date fallback honors the locked contract.
  8. (M2) Both fetch paths go through the shared.market_data READ boundary:
     untrustworthy bars are dropped BEFORE they reach a band or an ATR ratio,
     the band sample is counted off the CLEANED frame, and history too short to
     support the statistic is reported as a failed symbol instead of a number.

Run: python -m pytest engines/testing/test_probability_bands.py -q
Also runnable directly: python engines/testing/test_probability_bands.py
  (so no test here may take a pytest fixture — the yfinance fake below is a
   plain context manager for exactly that reason)
"""

import contextlib
import os
import sys
import types
from datetime import date, datetime

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import numpy as np
import pandas as pd

from shared.event_universe import yf_symbol
from shared.honesty_guard import find_direction_claims, has_direction_unknown
from shared.market_calendar import next_trading_day
from shared.return_bands import (ATR_EXPANSION_THRESHOLD, ATR_SLOW,
                                 MIN_EVENT_SAMPLE, MIN_SAMPLE,
                                 atr_expansion_ratio, band_summary,
                                 split_event_normal)
from engines.analysis import big_move_flag as bmf
from engines.analysis import probability_bands as pb
from engines.analysis.probability_bands import (_fallback_reaction_session_date,
                                                build_band_message,
                                                oos_is_usable,
                                                tomorrow_event_for,
                                                usable_radar)
from engines.analysis.big_move_flag import (build_flag_message, flag_level,
                                            flag_reasons)


# ------------------------------------------------------------- band_summary
def test_band68_nested_inside_band95_and_n_correct():
    rng = np.random.default_rng(42)
    r = rng.normal(0.0, 1.5, 500)
    b = band_summary(r, min_n=MIN_SAMPLE)
    assert b is not None
    assert b["n"] == 500, b
    lo68, hi68 = b["band68"]
    lo95, hi95 = b["band95"]
    assert lo95 <= lo68 <= hi68 <= hi95, b


def test_normal_min_sample_floor_29_refused_30_allowed():
    assert band_summary(np.linspace(-1, 1, 29), min_n=MIN_SAMPLE) is None
    b = band_summary(np.linspace(-1, 1, 30), min_n=MIN_SAMPLE)
    assert isinstance(b, dict) and b["n"] == 30, b


def test_event_min_sample_floor_7_refused_8_allowed():
    assert band_summary(np.linspace(-2, 2, 7), min_n=MIN_EVENT_SAMPLE) is None
    b = band_summary(np.linspace(-2, 2, 8), min_n=MIN_EVENT_SAMPLE)
    assert isinstance(b, dict) and b["n"] == 8, b


# ------------------------------------------------------- split_event_normal
def test_split_event_normal_separates_event_days():
    dates = [date(2026, 6, d) for d in range(1, 11)]
    returns = np.arange(10, dtype=float)        # 0..9, value i realized on dates[i]
    event_days = {date(2026, 6, 3), date(2026, 6, 7)}
    event_r, normal_r = split_event_normal(dates, returns, event_days)
    assert list(event_r) == [2.0, 6.0], event_r
    assert len(normal_r) == 8, normal_r
    assert 2.0 not in normal_r and 6.0 not in normal_r


def test_split_event_normal_no_events_all_normal():
    dates = [date(2026, 6, d) for d in range(1, 6)]
    returns = np.ones(5)
    event_r, normal_r = split_event_normal(dates, returns, set())
    assert event_r.size == 0 and normal_r.size == 5


# --------------------------------------------------------- band message text
def _normal_band():
    return {"n": 250, "band68": [-1.21, 1.34], "band95": [-2.95, 3.1], "median": 0.05}


def _event_band():
    return {"n": 9, "band68": [-3.5, 4.0], "band95": [-6.0, 7.25], "median": 0.2}


def _oos_info():
    return {"generated": "2026-06-12 20:00", "agg68": 68.1, "agg_n": 20661,
            "event68": 64.0, "event_n": 210}


def test_band_message_without_oos_artifact_downgrades_to_historical_range():
    """Rule #65: no artifact => NO '% chance' claim, wording self-downgrades."""
    msg = build_band_message("COALINDIA", _normal_band(), None, False)
    assert has_direction_unknown(msg), msg
    assert "n=250" in msg, msg
    assert "historical 68% range" in msg, msg
    assert "OOS validation pending" in msg, msg
    assert "68% chance" not in msg, msg
    assert find_direction_claims(msg) == [], msg


def test_band_message_with_oos_artifact_uses_chance_and_cites_it():
    msg = build_band_message("COALINDIA", _normal_band(), None, False,
                             oos_info=_oos_info())
    assert "68% chance" in msg, msg
    assert "OOS-validated 68.1% @ n=20661" in msg, msg
    assert has_direction_unknown(msg), msg
    assert find_direction_claims(msg) == [], msg


def test_band_message_two_decimal_plus_minus_formatting():
    msg = build_band_message("COALINDIA", _normal_band(), None, False,
                             oos_info=_oos_info())
    assert "-1.21% se +1.34%" in msg, msg          # explicit + on positives
    assert "-2.95% se +3.10%" in msg, msg          # 3.1 rendered as +3.10


def test_band_message_event_variant_cites_event_band_oos():
    msg = build_band_message("NTPC", _normal_band(), _event_band(), True, "earnings",
                             oos_info=_oos_info())
    assert "Kal earnings hai" in msg, msg
    assert "pichle 9 events" in msg, msg
    assert "event-band OOS coverage 64.0% @ n=210" in msg, msg
    assert "kam reliable" in msg, msg              # event-day caution always present
    assert has_direction_unknown(msg), msg
    assert find_direction_claims(msg) == [], msg


def test_band_message_event_day_without_event_band_warns_small_sample():
    msg = build_band_message("NTPC", _normal_band(), None, True, "earnings",
                             n_event=3, oos_info=_oos_info())
    assert "past events" not in msg, msg
    assert "sample chhota" in msg, msg
    assert "n=3" in msg, msg
    assert "kam reliable" in msg, msg
    assert has_direction_unknown(msg), msg
    assert find_direction_claims(msg) == [], msg


def test_band_message_insufficient_normal_sample_still_honest():
    msg = build_band_message("XYZ", None, None, False, n_normal=12)
    assert "insufficient" in msg, msg
    assert "n=12" in msg, msg
    assert has_direction_unknown(msg), msg
    assert find_direction_claims(msg) == [], msg


# -------------------------------------------------------- big move flag logic
def test_flag_level_0_1_2_reasons():
    assert flag_level([]) == "NORMAL"
    assert flag_level(["a"]) == "ELEVATED"
    assert flag_level(["a", "b"]) == "HIGH"
    assert flag_level(["a", "b", "c"]) == "HIGH"


def test_flag_reasons_threshold_edge_124_no_125_yes():
    assert flag_reasons(1.24, False) == []
    r = flag_reasons(1.25, False)
    assert len(r) == 1 and "1.25" in r[0], r
    assert ATR_EXPANSION_THRESHOLD == 1.25  # test assumes the locked threshold


def test_flag_reasons_none_ratio_handled():
    assert flag_reasons(None, False) == []
    r = flag_reasons(None, True, "earnings")
    assert r == ["kal earnings hai"], r


def test_flag_reasons_both_gives_high():
    r = flag_reasons(1.40, True, "dividend ex-date")
    assert len(r) == 2, r
    assert flag_level(r) == "HIGH"


# ------------------------------------------------------ atr_expansion_ratio
def _flat_series(n=120, base=100.0, width=1.0):
    close = np.full(n, base)
    return close + width, close - width, close  # high, low, close


def test_atr_ratio_flat_vol_near_one():
    high, low, close = _flat_series()
    ratio = atr_expansion_ratio(high, low, close)
    assert ratio is not None
    assert abs(ratio - 1.0) < 1e-9, ratio


def test_atr_ratio_recent_vol_burst_expands_past_threshold():
    high, low, close = _flat_series()
    high, low = high.copy(), low.copy()
    high[-20:] = close[-20:] + 4.0              # last 20 sessions: 4x range
    low[-20:] = close[-20:] - 4.0
    burst = atr_expansion_ratio(high, low, close)
    flat = atr_expansion_ratio(*_flat_series())
    assert burst is not None
    assert burst > ATR_EXPANSION_THRESHOLD, burst
    assert burst > flat, (burst, flat)


def test_atr_ratio_short_history_refuses():
    high, low, close = _flat_series(n=40)        # < ATR_SLOW + 1
    assert atr_expansion_ratio(high, low, close) is None


# --------------------------------------------------------- big move message
def test_big_move_message_has_disclaimer_and_passes_guard():
    reasons = flag_reasons(1.42, True, "earnings")
    msg = build_flag_message("BEL", flag_level(reasons), reasons)
    assert "DIRECTION UNKNOWN" in msg, msg
    assert has_direction_unknown(msg), msg
    assert find_direction_claims(msg) == [], msg
    assert "1.42" in msg, msg                    # reason carries the number


# ----------------------------------------------------------- guard firewall
def test_doctored_direction_text_is_flagged():
    assert find_direction_claims("NTPC bullish kal") != []
    assert find_direction_claims("COALINDIA kal upar jayega") != []
    assert find_direction_claims("pakka target hit hoga") != []


def test_guard_blocks_phrasings_that_once_slipped_through():
    """Phrasings that slipped through earlier blocklists must stay caught."""
    slipped = [
        # direct phrasings
        "TITAN will surge tomorrow after earnings. Direction UNKNOWN.",
        "BEL kal skyrocket karega. Direction UNKNOWN.",
        "COALINDIA kal girne wala hai, bech do. Direction UNKNOWN.",
        "REC ka target hit karega kal. Direction UNKNOWN.",
        "ONGC me kal tezi aayegi. Direction UNKNOWN.",
        "HAL expected to soar 4% tomorrow. Direction UNKNOWN.",
        "NTPC kal uchalega. Direction UNKNOWN.",
        "SBIN kal 3% badh jayega. Direction UNKNOWN.",
        # harder phrasings (romanization / interposed words / spellings / modals)
        "ONGC me kal teji aayegi. Direction UNKNOWN.",
        "COALINDIA me tezi pakki hai. Direction UNKNOWN.",
        "SBIN kal upar hi jayega. Direction UNKNOWN.",
        "RELIANCE kal upper jayega. Direction UNKNOWN.",
        "TATASTEEL kal bhaag jayega. Direction UNKNOWN.",
        "NTPC kal uthega, le lo. Direction UNKNOWN.",
        "IOC kal neeche aayega. Direction UNKNOWN.",
        "BEL kal 5% jump karega. Direction UNKNOWN.",
        "TITAN will trade higher tomorrow. Direction UNKNOWN.",
        "HAL should rise tomorrow after the order win. Direction UNKNOWN.",
    ]
    for s in slipped:
        assert find_direction_claims(s) != [], f"guard regressed, slipped: {s}"


def test_guard_no_false_positives_on_real_templates():
    """The hardened patterns must NOT flag the system's own legit messages."""
    legit = [
        "KAL TITAN ka EARNINGS hai (15-Jun) — pichle 12 same-events pe avg "
        "|move| 2.30%, range -5.10% se +6.20% tha. Direction UNKNOWN.",
        "ITC: 68% chance kal -1.20% se +1.40% ke beech, 95% chance -2.80% se "
        "+3.10% (n=250 normal days, yfinance 3y; OOS-validated 68.1% @ "
        "n=20661). Direction UNKNOWN.",
        "NAUKRI: kal bade move ki sambhavna ELEVATED (vol expanding "
        "(ATR14/ATR50=1.26)). DIRECTION UNKNOWN — yeh sirf volatility-width "
        "forecast hai.",
        "KAL RBI MPC ka policy decision hai (05-Aug) — rate-sensitive stocks "
        "me wide moves ho sakte hain, direction kisi ko nahi pata. "
        "Direction UNKNOWN.",
    ]
    for s in legit:
        assert find_direction_claims(s) == [], (s, find_direction_claims(s))


# ----------------------------------------------- radar parsing (pure helper)
def test_tomorrow_event_for_real_radar_schema_event_date_key():
    """REGRESSION (12 Jun 2026): event_radar.py writes 'event_date' — the date
    filter must actually fire on the real key (it was missing -> filter inert)."""
    target = "2026-06-15"
    radar = {"for_trading_day": "2026-06-15", "stock_events": [
        {"symbol": "NTPC", "event_type": "EARNINGS", "event_date": "2026-06-15"},
        {"symbol": "BEL", "event_type": "EARNINGS", "event_date": "2026-06-20"},
    ]}
    assert tomorrow_event_for("NTPC", radar, target) == (True, "EARNINGS")
    assert tomorrow_event_for("BEL", radar, target) == (False, None)   # wrong date
    assert tomorrow_event_for("ITC", radar, target) == (False, None)
    # a different-target query must NOT match a 15-Jun event
    assert tomorrow_event_for("NTPC", radar, "2026-06-20") == (False, None)


def test_tomorrow_event_for_no_date_fallback_gated_on_radar_day():
    """An entry with NO date field counts ONLY when the radar's own
    for_trading_day equals the target (the old unconditional fallback let a
    stale radar mark any day as an event day)."""
    row = {"symbol": "GAIL", "event_type": "EX_DIVIDEND"}        # no date field
    fresh = {"for_trading_day": "2026-06-15", "stock_events": [row]}
    stale = {"for_trading_day": "2026-06-09", "stock_events": [row]}
    assert tomorrow_event_for("GAIL", fresh, "2026-06-15") == (True, "EX_DIVIDEND")
    assert tomorrow_event_for("GAIL", stale, "2026-06-15") == (False, None)


def test_oos_is_usable_gates_on_verdict_and_freshness():
    """The '% chance' claim survives only while the artifact
    SUPPORTS it — honest verdict AND fresh. 52%-coverage or month-stale = no."""
    from datetime import datetime
    now = datetime(2026, 6, 12)
    good = {"generated": "2026-06-10",
            "aggregate": {"band68": {"coverage_pct": 66.0, "n": 30000}},
            "verdict": {"bands_honest_68": True, "bands_honest_95": True}}
    assert oos_is_usable(good, now=now)[0] is True
    # verdict says coverage is NOT honest -> not usable
    bad_verdict = dict(good, verdict={"bands_honest_68": False, "bands_honest_95": True})
    assert oos_is_usable(bad_verdict, now=now)[0] is False
    # stale (>45 days) -> not usable even if verdict honest
    stale = dict(good, generated="2026-04-01")
    assert oos_is_usable(stale, now=now)[0] is False
    # no coverage at all -> not usable
    assert oos_is_usable({"aggregate": {"band68": {}}}, now=now)[0] is False
    assert oos_is_usable(None, now=now)[0] is False


def test_usable_radar_discards_stale_keeps_fresh():
    fresh = {"for_trading_day": "2026-06-15"}
    stale = {"for_trading_day": "2026-06-09"}
    r, note = usable_radar(fresh, "2026-06-15")
    assert r is fresh and note is None
    r, note = usable_radar(stale, "2026-06-15")
    assert r is None and "stale" in note
    r, note = usable_radar(None, "2026-06-15")
    assert r is None and note is not None


def test_tomorrow_event_for_dict_shape_still_supported():
    radar_dict = {"for_trading_day": "2026-06-15",
                  "stock_events": {"GAIL": {"type": "dividend ex-date",
                                            "event_date": "2026-06-15"}}}
    assert tomorrow_event_for("GAIL", radar_dict, "2026-06-15") == (True, "dividend ex-date")
    assert tomorrow_event_for("GAIL", None, "2026-06-15") == (False, None)


# ------------------------------------- reaction_session_date local fallback
def test_fallback_reaction_session_pre_close_trading_day_is_same_day():
    d = datetime(2026, 6, 12, 10, 0)             # Friday, trading day, pre-close
    assert _fallback_reaction_session_date(d) == d.date()


def test_fallback_reaction_session_post_close_rolls_strictly_forward():
    d = datetime(2026, 6, 12, 15, 30)            # at/after close -> next session
    expected = next_trading_day(d, 1).date()
    got = _fallback_reaction_session_date(d)
    assert got == expected and got > d.date(), (got, expected)


def test_fallback_reaction_session_weekend_date_only_rolls_forward():
    d = datetime(2026, 6, 13)                    # Saturday 00:00 (date-only)
    assert _fallback_reaction_session_date(d) == next_trading_day(d, 1).date()


# ==========================================================================
# M2 — the shared.market_data READ boundary (100% offline, fake yfinance)
# ==========================================================================

class _FakeTicker:
    """Minimal yfinance.Ticker stand-in: serves one frame, no earnings API.

    get_earnings_dates is deliberately absent so probability_bands takes its
    documented honest-degradation path (all days treated as normal).
    """

    def __init__(self, frame):
        self._frame = frame

    def history(self, **kwargs):
        if isinstance(self._frame, Exception):
            raise self._frame
        return self._frame


@contextlib.contextmanager
def _fake_yfinance(frames, seen=None):
    """Install a fake `yfinance` module serving `frames[ticker]`; restore after.

    shared.market_data imports yfinance lazily INSIDE fetch_history, so swapping
    sys.modules is enough — no network, no monkeypatch fixture (this file is also
    runnable as a plain script).
    """
    mod = types.ModuleType("yfinance")

    def _ticker(t):
        if seen is not None:
            seen.append(t)
        return _FakeTicker(frames.get(t))

    mod.Ticker = _ticker
    prev = sys.modules.get("yfinance")
    sys.modules["yfinance"] = mod
    try:
        yield
    finally:
        if prev is None:
            sys.modules.pop("yfinance", None)
        else:
            sys.modules["yfinance"] = prev


def _ohlc(closes, highs=None, lows=None, start="2024-01-01"):
    """Daily OHLCV frame; High/Low default to Close (flat bars)."""
    n = len(closes)
    return pd.DataFrame(
        {"Open": closes,
         "High": list(closes) if highs is None else highs,
         "Low": list(closes) if lows is None else lows,
         "Close": list(closes),
         "Volume": [1000] * n},
        index=pd.date_range(start, periods=n),
    )


# ------------------------------------------- probability_bands.fetch_stock_history
def test_fetch_stock_history_drops_untrustworthy_bars():
    """A NaN close and a zero-price bar must never reach the band sample."""
    closes = [100.0 + i * 0.1 for i in range(40)]
    closes[10] = float("nan")     # NaN close
    closes[20] = 0.0              # corrupt vendor row (a price is never <= 0)
    with _fake_yfinance({"COALINDIA.NS": _ohlc(closes)}):
        got_closes, got_dates, earnings = pb.fetch_stock_history("COALINDIA")
    assert len(got_closes) == 38, len(got_closes)
    assert len(got_dates) == len(got_closes)      # dates come off the SAME frame
    assert all(np.isfinite(c) and c > 0 for c in got_closes)
    assert earnings == []                         # no earnings API -> honest empty


def test_band_sample_is_counted_off_the_cleaned_frame():
    """KNOWN RISK check: n and the band width are recomputed from the cleaned
    rows, never from a stale raw row count."""
    closes = [100.0 + i * 0.1 for i in range(40)]
    closes[10] = float("nan")
    closes[20] = 0.0
    with _fake_yfinance({"COALINDIA.NS": _ohlc(closes)}):
        got_closes, got_dates, _ = pb.fetch_stock_history("COALINDIA")
    entry = pb.build_stock_entry("COALINDIA", got_closes, got_dates, set(), False)
    assert entry["n_normal"] == len(got_closes) - 1 == 37   # 38 clean closes -> 37 returns
    assert entry["normal"]["n"] == 37
    assert entry["last_close"] == round(got_closes[-1], 2)
    assert entry["last_close_date"] == got_dates[-1].isoformat()
    lo, hi = entry["normal"]["band68"]
    assert np.isfinite(lo) and np.isfinite(hi) and lo <= hi


def test_fetch_stock_history_refuses_history_too_short_for_a_band():
    """Below MIN_SAMPLE+1 closes no band is possible for ANY split of the window
    -> the symbol is reported failed, never carried as a band-less row."""
    assert pb.MIN_BARS == MIN_SAMPLE + 1
    with _fake_yfinance({"NEWCO.NS": _ohlc([100.0] * (pb.MIN_BARS - 1))}):
        try:
            pb.fetch_stock_history("NEWCO")
            raise AssertionError("expected ValueError for sub-MIN_BARS history")
        except ValueError as e:
            assert str(pb.MIN_BARS) in str(e), str(e)


def test_fetch_stock_history_vendor_outage_is_a_failed_symbol():
    """An outage must surface in symbols_failed, never as a quietly narrow band."""
    with _fake_yfinance({}):                       # unknown ticker -> no frame
        try:
            pb.fetch_stock_history("COALINDIA")
            raise AssertionError("expected ValueError when the vendor returns nothing")
        except ValueError:
            pass
    with _fake_yfinance({"COALINDIA.NS": RuntimeError("IP blocked")}):
        try:
            pb.fetch_stock_history("COALINDIA")
            raise AssertionError("expected ValueError when the vendor raises")
        except ValueError:
            pass


def test_fetch_stock_history_uses_event_universe_ticker():
    """ticker= (not symbol+suffix): shared.event_universe.yf_symbol stays the
    single owner of the symbol -> yfinance ticker mapping."""
    seen = []
    with _fake_yfinance({"COALINDIA.NS": _ohlc([100.0 + i for i in range(40)])}, seen):
        pb.fetch_stock_history("COALINDIA")
    assert seen[0] == yf_symbol("COALINDIA") == "COALINDIA.NS", seen


def test_probability_bands_required_columns_match_the_oos_replay():
    """Rule #65: band_walkforward must replay the SAME cleaned series, so the
    required-column contract is shared, not per-engine."""
    from engines.validation import band_walkforward as bw
    assert pb.REQUIRED_COLS == ("Close", "High", "Low")
    assert pb.HISTORY_PERIOD == bw.HISTORY_PERIOD


# ---------------------------------------------- big_move_flag.fetch_atr_ratio
def _flat_bars(n, close=100.0, half_range=1.0):
    closes = [close] * n
    highs = [close + half_range] * n
    lows = [close - half_range] * n
    return closes, highs, lows


def test_atr_ratio_corrupt_bar_no_longer_fabricates_a_volatility_flag():
    """A single zero-price bar makes true_range explode (|0 - prev_close|), which
    on the raw frame flags a fake ELEVATED/HIGH move probability. Through the
    boundary the row is dropped and the ratio stays honest."""
    n = 80
    closes, highs, lows = _flat_bars(n)
    bad = n - 5                                   # inside the ATR(14) window
    closes[bad] = highs[bad] = lows[bad] = 0.0

    raw_ratio = atr_expansion_ratio(np.array(highs), np.array(lows), np.array(closes))
    assert raw_ratio is not None and raw_ratio > ATR_EXPANSION_THRESHOLD, raw_ratio

    with _fake_yfinance({"BEL.NS": _ohlc(closes, highs, lows)}):
        ratio = bmf.fetch_atr_ratio("BEL")
    assert abs(ratio - 1.0) < 1e-9, ratio         # flat vol, as it really was
    assert flag_reasons(ratio, False) == []       # and therefore no vol reason


def test_atr_ratio_uses_event_universe_ticker():
    seen = []
    closes, highs, lows = _flat_bars(80)
    with _fake_yfinance({"BEL.NS": _ohlc(closes, highs, lows)}, seen):
        bmf.fetch_atr_ratio("BEL")
    assert seen == [yf_symbol("BEL")] == ["BEL.NS"], seen


def test_atr_ratio_refuses_history_shorter_than_the_atr_lookback():
    """atr_expansion_ratio needs ATR_SLOW+1 bars; below that the symbol is
    reported failed rather than silently counted as 'no vol expansion'."""
    assert bmf.MIN_BARS == ATR_SLOW + 1
    closes, highs, lows = _flat_bars(bmf.MIN_BARS - 1)
    with _fake_yfinance({"BEL.NS": _ohlc(closes, highs, lows)}):
        try:
            bmf.fetch_atr_ratio("BEL")
            raise AssertionError("expected ValueError for sub-ATR(50) history")
        except ValueError as e:
            assert str(bmf.MIN_BARS) in str(e), str(e)


def test_atr_ratio_vendor_outage_raises_instead_of_returning_none():
    """An outage must not look like a calm market (None ratio -> NORMAL)."""
    with _fake_yfinance({"BEL.NS": RuntimeError("IP blocked")}):
        try:
            bmf.fetch_atr_ratio("BEL")
            raise AssertionError("expected ValueError when the vendor raises")
        except ValueError:
            pass


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith('test_') and callable(fn)]
    failed = 0
    print("=" * 60)
    print("PROBABILITY BANDS + BIG MOVE FLAG TESTS (Rule #65)")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
    print("-" * 60)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
