"""
TEST EVENT RADAR - calendar math, move stats, Hinglish honesty guard, schema.
Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system.

WHAT IS PROTECTED:
  1. reaction_session_date — the SHARED CONTRACT other modules import: post-close
     (>=15:30 IST) events map to the NEXT trading session; intraday/date-only map
     to the same date (or next trading day if it's a weekend/holiday).
  2. monthly_fno_expiry — last <weekday> of month (weekday from the VERIFIED
     policy calendar — NSE moved to Tuesday on 1-Sep-2025; never hardcoded),
     rolled BACK on holidays (the Sat/Sun bug family that triggered Rule #83).
  3. compute_event_move_stats — exact avg|move|/min/max math and the n>=3
     honesty floor (no stats fabricated from tiny samples, Rule #30).
  4. build_event_message — every per-stock message carries "Direction UNKNOWN"
     and passes the Rule #65 honesty guard; doctored direction claims are caught.
  5. assemble_radar — artifact schema keys locked; direction is always "UNKNOWN".

100% NETWORK-FREE and deterministic: synthetic dates/returns only.

Run: python -m pytest engines/testing/test_event_radar.py -q (from repo root)
"""

import json
import os
import sys
from datetime import date, datetime

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import shared.market_calendar as mc
from shared.honesty_guard import (DirectionClaimError, assert_no_direction_claims,
                                  find_direction_claims, has_direction_unknown)

import engines.data.event_radar as er


# ------------------------------------------------------- monthly_fno_expiry
def test_fno_expiry_june_2026_tuesday_rule():
    """NSE moved expiry to TUESDAY (1-Sep-2025): June 2026 last Tuesday = 30th."""
    assert er.monthly_fno_expiry(2026, 6, weekday=1) == date(2026, 6, 30)


def test_fno_expiry_weekday_is_parameterized_not_hardcoded():
    """Same month, Thursday param -> 25th (BSE-style); rule must follow the param."""
    assert er.monthly_fno_expiry(2026, 6, weekday=3) == date(2026, 6, 25)


def test_fno_expiry_rolls_back_when_expiry_day_is_holiday(monkeypatch):
    """July 2026 last Tuesday = 28th; make it a holiday -> roll back to Mon 27th."""
    assert er.monthly_fno_expiry(2026, 7, weekday=1) == date(2026, 7, 28)  # baseline
    monkeypatch.setitem(mc.HOLIDAYS, '2026-07-28', 'Synthetic Test Holiday')
    assert er.monthly_fno_expiry(2026, 7, weekday=1) == date(2026, 7, 27)
    # monkeypatch auto-restores HOLIDAYS after the test


def test_market_events_fno_needs_verified_weekday():
    """FNO_EXPIRY fires only from policy_calendar's verified weekday; a missing
    block must SKIP the event (never a guessed weekday presented as KNOWN)."""
    cal_with = {"nse_monthly_expiry": {"weekday": 1, "weekday_name": "Tuesday",
                                       "last_verified": "2026-06-12"}}
    events = er.market_events_for_day(date(2026, 6, 30), cal_with)
    assert any(e["event_type"] == "FNO_EXPIRY" for e in events)
    fno = [e for e in events if e["event_type"] == "FNO_EXPIRY"][0]
    assert "policy_calendar" in fno["source"]
    # without the verified weekday block: no FNO event at all
    assert not any(e["event_type"] == "FNO_EXPIRY"
                   for e in er.market_events_for_day(date(2026, 6, 30), {}))
    # and a Tuesday-rule calendar must NOT fire on the old Thursday date
    assert not any(e["event_type"] == "FNO_EXPIRY"
                   for e in er.market_events_for_day(date(2026, 6, 25), cal_with))
    # bool is an int subclass — a "weekday": true/false typo must NOT be read as
    # weekday 1/0 (Rule #30: never a guessed weekday)
    bool_cfg = {"nse_monthly_expiry": {"weekday": True}}
    assert not any(e["event_type"] == "FNO_EXPIRY"
                   for e in er.market_events_for_day(date(2026, 6, 30), bool_cfg))


# --------------------------------------------------- reaction_session_date
def test_post_close_event_maps_to_next_session():
    """Thu 11-Jun-2026 16:05 (after 15:30) -> Fri 12-Jun-2026."""
    assert er.reaction_session_date(datetime(2026, 6, 11, 16, 5)) == date(2026, 6, 12)


def test_intraday_event_maps_to_same_session():
    """Fri 12-Jun-2026 11:00 (during market) -> same day."""
    assert er.reaction_session_date(datetime(2026, 6, 12, 11, 0)) == date(2026, 6, 12)


def test_friday_post_close_maps_to_monday():
    """Fri 12-Jun-2026 16:00 -> Mon 15-Jun-2026 (skips weekend)."""
    assert er.reaction_session_date(datetime(2026, 6, 12, 16, 0)) == date(2026, 6, 15)


def test_date_only_saturday_maps_to_monday():
    """Sat 13-Jun-2026 midnight (date-only/unknown time) -> Mon 15-Jun-2026."""
    assert er.reaction_session_date(datetime(2026, 6, 13, 0, 0)) == date(2026, 6, 15)
    # pure date input follows the same rule
    assert er.reaction_session_date(date(2026, 6, 13)) == date(2026, 6, 15)


def test_date_only_trading_day_maps_to_itself():
    """Date-only on a trading day reacts that same session."""
    assert er.reaction_session_date(date(2026, 6, 12)) == date(2026, 6, 12)


# ----------------------------------------------- compute_event_move_stats
def test_move_stats_exact_values_on_synthetic_returns():
    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7),
            date(2026, 1, 8), date(2026, 1, 9)]
    rets = [2.0, -1.0, 4.0, 0.5, -0.25]
    events = {days[0], days[1], days[2]}          # matched returns: 2.0, -1.0, 4.0
    stats, note = er.compute_event_move_stats(events, days, rets)
    assert note is None
    assert stats["n_events"] == 3
    assert stats["avg_abs_move_pct"] == round((2.0 + 1.0 + 4.0) / 3, 2)  # 2.33
    assert stats["min_move_pct"] == -1.0
    assert stats["max_move_pct"] == 4.0


def test_move_stats_insufficient_below_three_events():
    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]
    rets = [1.0, -2.0, 3.0]
    stats, note = er.compute_event_move_stats({days[0], days[1]}, days, rets)
    assert stats is None
    assert note == "history insufficient (n=2)"


def test_move_stats_unmatched_event_dates_do_not_count():
    """Event dates outside the price window must not inflate n (honesty)."""
    days = [date(2026, 1, 5), date(2026, 1, 6)]
    rets = [1.0, -2.0]
    far_away = {date(2020, 1, 1), date(2020, 2, 1), date(2020, 3, 1)}
    stats, note = er.compute_event_move_stats(far_away, days, rets)
    assert stats is None
    assert note == "history insufficient (n=0)"


# ------------------------------------------------------ build_event_message
def test_message_with_history_has_numbers_and_disclaimer():
    history = {"n_events": 5, "avg_abs_move_pct": 2.3, "min_move_pct": -3.1,
               "max_move_pct": 4.2, "source": "synthetic"}
    msg = er.build_event_message("TITAN", "EARNINGS", date(2026, 6, 15), history)
    assert "Direction UNKNOWN" in msg
    assert has_direction_unknown(msg)
    assert "KAL TITAN ka EARNINGS hai (15-Jun)" in msg
    assert "pichle 5 same-events" in msg
    assert "2.30%" in msg
    assert "-3.10% se +4.20%" in msg
    assert "sample chhota hai" in msg              # n=5 < 8 -> explicit caveat
    assert find_direction_claims(msg) == []       # passes the Rule #65 guard


def test_message_with_big_sample_has_no_caveat():
    history = {"n_events": 12, "avg_abs_move_pct": 2.3, "min_move_pct": -3.1,
               "max_move_pct": 4.2, "source": "synthetic"}
    msg = er.build_event_message("TITAN", "EARNINGS", date(2026, 6, 15), history)
    assert "sample chhota hai" not in msg
    assert "pichle 12 same-events" in msg


def test_message_without_history_uses_insufficient_variant():
    msg = er.build_event_message("ITC", "EX_DIVIDEND", date(2026, 6, 15), None)
    assert "Direction UNKNOWN" in msg
    assert "move-history insufficient" in msg
    # shown hyphenated (EX-DIVIDEND) so a relayed '_' can never unbalance
    # Telegram Markdown italics (12 Jun 2026 fix)
    assert "KAL ITC ka EX-DIVIDEND hai (15-Jun)" in msg
    assert "EX_DIVIDEND" not in msg
    assert find_direction_claims(msg) == []


# ------------------------------------------------------- guard integration
def test_guard_flags_doctored_direction_claim():
    doctored = "TITAN kal upar jayega"
    assert find_direction_claims(doctored) != []
    try:
        assert_no_direction_claims(doctored)
        assert False, "doctored direction claim must raise DirectionClaimError"
    except DirectionClaimError:
        pass


def test_guard_flags_english_direction_claim_too():
    assert find_direction_claims("ITC will rally after results tomorrow") != []


# ------------------------------------------------------------ radar schema
def _synthetic_radar():
    history = {"n_events": 5, "avg_abs_move_pct": 2.3, "min_move_pct": -3.1,
               "max_move_pct": 4.2, "source": "synthetic"}
    stock_ev = er.make_stock_event("TITAN", "EARNINGS", date(2026, 6, 15),
                                   "quarterly results expected", history, None)
    stock_ev2 = er.make_stock_event("ITC", "BOARD_MEETING", date(2026, 6, 15),
                                    "Fund Raising", None,
                                    "board-meeting move history not tracked")
    market_ev = er.make_market_event(
        "FNO_EXPIRY", date(2026, 6, 25),
        "NSE monthly derivatives expiry (last-Thursday rule, holiday-adjusted)",
        "computed: shared.market_calendar last-Thursday rule",
        "KAL monthly F&O expiry hai (25-Jun) — expiry session pe volume aur "
        "volatility aam taur pe zyada rehti hai. Direction UNKNOWN.")
    universe = {"symbols": ["ITC", "TITAN"], "holdings": ["ITC"],
                "watchlist_only": ["TITAN"], "excluded": {"XYZ": "delisted"}}
    sources = {"yfinance_calendar": "ok", "nse_corporate_actions": "failed: timeout",
               "policy_calendar": "loaded (6 RBI + 8 FOMC dates)", "history": "synthetic"}
    return er.assemble_radar(date(2026, 6, 15), universe, sources,
                             [stock_ev, stock_ev2], [market_ev], 2, [],
                             generated="2026-06-12 18:00")


def test_radar_assembly_has_all_schema_keys():
    radar = _synthetic_radar()
    for key in ("generated", "for_trading_day", "universe_size", "excluded",
                "sources", "stock_events", "market_events", "symbols_scanned",
                "symbols_failed", "honesty"):
        assert key in radar, key
    assert radar["for_trading_day"] == "2026-06-15"
    assert radar["universe_size"] == 2
    assert radar["excluded"] == {"XYZ": "delisted"}
    assert radar["symbols_scanned"] == 2
    assert radar["symbols_failed"] == []
    assert "Rule #65" in radar["honesty"]["rule"]


def test_radar_stock_events_direction_always_unknown():
    radar = _synthetic_radar()
    assert len(radar["stock_events"]) == 2
    for ev in radar["stock_events"]:
        assert ev["direction"] == "UNKNOWN"
        assert has_direction_unknown(ev["hinglish"])
        assert find_direction_claims(ev["hinglish"]) == []
        for key in ("symbol", "event_type", "event_date", "details",
                    "direction", "history", "history_note", "hinglish"):
            assert key in ev, key


def test_radar_is_json_serializable():
    """np.float64 / np.bool_ leaks would crash json.dumps — lock it."""
    json.dumps(_synthetic_radar())


def test_make_stock_event_history_note_preserved():
    ev = er.make_stock_event("ITC", "BOARD_MEETING", date(2026, 6, 15),
                             "Results", None,
                             "board-meeting move history not tracked")
    assert ev["history"] is None
    assert ev["history_note"] == "board-meeting move history not tracked"
    assert "move-history insufficient" in ev["hinglish"]


# --------------------------------------------------- NSE parsers (offline)
def test_parse_nse_board_meetings_filters_universe_and_date():
    payload = [
        {"bm_symbol": "ITC", "bm_date": "15-Jun-2026", "bm_purpose": "Dividend"},
        {"bm_symbol": "ITC", "bm_date": "20-Jun-2026", "bm_purpose": "Results"},
        {"bm_symbol": "ZOMATO", "bm_date": "15-Jun-2026", "bm_purpose": "Results"},
    ]
    events = er.parse_nse_board_meetings(payload, ["ITC", "TITAN"], date(2026, 6, 15))
    assert len(events) == 1
    assert events[0]["symbol"] == "ITC"
    assert events[0]["event_type"] == "BOARD_MEETING"
    assert events[0]["details"] == "Dividend"
    assert events[0]["direction"] == "UNKNOWN"


def test_parse_nse_corporate_actions_handles_data_wrapper_and_bad_rows():
    payload = {"data": [
        {"symbol": "TITAN", "exDate": "15-Jun-2026", "subject": "Bonus 1:1"},
        {"symbol": "TITAN", "exDate": "bad-date", "subject": "Junk"},
        "not-a-dict",
    ]}
    events = er.parse_nse_corporate_actions(payload, ["TITAN"], date(2026, 6, 15))
    assert len(events) == 1
    assert events[0]["event_type"] == "CORPORATE_ACTION"
    assert events[0]["details"] == "Bonus 1:1"


def test_event_universe_sources_from_holdings_store(monkeypatch, tmp_path):
    """load_holdings() reads the editable holdings store (Rule #66), not the stale
    portfolio_config — so every reconciled holding lands in the radar universe and
    the no-live-data exclusions never leak in."""
    from shared import holdings_store as hs
    from shared.event_universe import EXCLUDED_HOLDINGS, get_universe, load_holdings
    store = tmp_path / "holdings.json"                 # its own store, no local files
    names = ["ITC", "TCS", *EXCLUDED_HOLDINGS]
    store.write_text(json.dumps({"lots": [
        {"id": i, "symbol": name, "qty": 10, "buy_avg": 100.0, "broker": "Demo"}
        for i, name in enumerate(names, 1)]}), encoding="utf-8")
    monkeypatch.setattr(hs, "HOLDINGS_FILE", str(store))
    store_syms = {h["symbol"] for h in hs.as_holdings()
                  if h["symbol"] not in EXCLUDED_HOLDINGS}
    uni = set(load_holdings())
    assert store_syms == {"ITC", "TCS"}
    assert store_syms <= uni                           # every store holding covered
    assert not (set(EXCLUDED_HOLDINGS) & uni)          # excluded never leak in
    assert set(get_universe()["holdings"]) == uni      # get_universe mirrors it


if __name__ == "__main__":
    # Plain-python runner (pytest preferred)
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                if fn.__code__.co_argcount:
                    continue  # monkeypatch tests need pytest
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failures += 1
                print(f"FAIL {name}: {e}")
    print(f"Done. failures={failures}")
    sys.exit(1 if failures else 0)
