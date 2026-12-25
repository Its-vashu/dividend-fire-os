"""
F2 guard — the realtime alert engine may only ever speak about REAL positions,
and only at a price it actually has.

WHAT THIS PROTECTS
------------------
Until 20-Jul-2026 this engine read `live_predictions.json`, the V8-era signal log whose
producers were archived on 11-Jul-2026. Nothing had written that file since 3-Jun-2026,
and every row in it still parsed as "unresolved" (the reader skipped only WIN/LOSS/FLAT,
while the backfill verifier had written TARGET_HIT/STOP_HIT). The engine therefore ran 13
times a market day and emitted stop/profit alerts about a dead signal from a retired
engine — output that looks live and is not.

The two properties that must never regress:
  1. an alert can only name a symbol that is in a CURRENT position source
     (holdings.json lots, or the profit_assured paper signals);
  2. no trustworthy price => NO alert, rather than an alert built on a fabricated one.

Offline: every network path (quote, bars, news, Telegram) is monkeypatched. Nothing here
touches yfinance or the real holdings file.
"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd
import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import engines.analysis.realtime_alert_engine as rae
from shared import holdings_store as hs


# ---------------------------------------------------------------------------
# fixtures — a fully synthetic universe
# ---------------------------------------------------------------------------
# AAA : owned, GTT trigger BELOW the live price (the protective side)
# BBB : owned, NO GTT  -> no level -> unwatchable, must never be fetched
# CCC : profit_assured paper pick with an engine-written stop + targets
# ZZZ : a ghost. It is in NO position source. It is the retired-source symbol.
FAKE_LOTS = [
    {"id": 1, "symbol": "AAA", "qty": 10, "buy_avg": 100.0, "gtt": 90.0},
    {"id": 2, "symbol": "BBB", "qty": 5, "buy_avg": 200.0, "gtt": None},
]

FAKE_PROFIT_ASSURED = {
    "generated_at": "2026-07-20T15:50:00",
    "signals": [
        {
            "symbol": "CCC",
            "entry_price": 400.0,
            "hard_stop_loss": 380.0,
            "targets": {"1D": {"target_low": 420.0, "target_high": 430.0}},
        }
    ],
}


@pytest.fixture
def universe(tmp_path, monkeypatch):
    """Point the engine at a synthetic holdings store + profit_assured file + alert file."""
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: [dict(l) for l in FAKE_LOTS])

    pa = tmp_path / "profit_assured_signals.json"
    pa.write_text(json.dumps(FAKE_PROFIT_ASSURED), encoding="utf-8")
    monkeypatch.setattr(rae, "PROFIT_ASSURED_FILE", pa)

    monkeypatch.setattr(rae, "ALERTS_FILE", tmp_path / "realtime_alerts.json")
    monkeypatch.setattr(rae, "send_telegram", lambda *a, **k: False)
    monkeypatch.setattr(rae, "check_news_for_stock", lambda sym: [])
    return tmp_path


def _price_stub(monkeypatch, prices: dict):
    """Serve prices from a dict; record which symbols were asked for."""
    asked: list[str] = []

    def _get(symbol):
        asked.append(symbol)
        px = prices.get(symbol)
        return (px, "quote") if px is not None else (None, None)

    monkeypatch.setattr(rae, "get_price", _get)
    return asked


# ---------------------------------------------------------------------------
# 1. the retired source is gone
# ---------------------------------------------------------------------------

def test_retired_v8_prediction_log_is_not_read():
    """`live_predictions.json` is a dead artifact; naming it at all would resurrect it."""
    src = open(rae.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
    code = "\n".join(
        line for line in src.splitlines()
        if not line.lstrip().startswith("#")
    )
    # it may only appear inside the module docstring that explains the removal
    body = code.split('"""', 2)[-1]
    assert "live_predictions" not in body, (
        "the retired V8 prediction log must not be read again")


# ---------------------------------------------------------------------------
# 2. an alert can only name a symbol in a current position source
# ---------------------------------------------------------------------------

def test_positions_come_only_from_holdings_and_profit_assured(universe):
    pos = rae.load_positions()
    assert set(pos) == {"AAA", "BBB", "CCC"}
    assert pos["AAA"]["source"] == "holding"
    assert pos["AAA"]["gtt"] == 90.0
    assert pos["BBB"]["gtt"] is None
    assert pos["CCC"]["source"] == "profit_assured"
    assert pos["CCC"]["stop"] == 380.0
    assert pos["CCC"]["target"] == 420.0      # nearest (LOW) target of the first timeframe
    assert pos["CCC"]["target_tf"] == "1D"


def test_never_alerts_a_symbol_outside_the_position_sources(universe, monkeypatch):
    """A ghost symbol is priced generously; it must still never produce an alert."""
    asked = _price_stub(monkeypatch, {
        "AAA": 90.5,     # right on top of the GTT trigger
        "BBB": 200.0,
        "CCC": 425.0,    # above the 420 target
        "ZZZ": 999.0,    # the ghost: priced, but in no position source
    })

    result = rae.run()

    alerted = {a["symbol"] for a in result["alerts"]}
    assert alerted <= {"AAA", "CCC"}, f"alerted a symbol with no position: {alerted}"
    assert "ZZZ" not in alerted
    assert "ZZZ" not in asked, "a symbol outside the position sources was even fetched"
    assert alerted == {"AAA", "CCC"}, "the two real, in-range positions should alert"


def test_a_position_without_any_level_is_never_fetched(universe, monkeypatch):
    """BBB is owned but carries no stop/target/GTT, so no alert is possible for it.

    Not fetching it is what keeps the intraday cost proportional to the levels the owner
    actually set instead of to the whole portfolio.
    """
    asked = _price_stub(monkeypatch, {"AAA": 90.5, "CCC": 400.0})

    result = rae.run()

    assert "BBB" not in asked
    assert result["positions_total"] == 3
    assert result["positions_watched"] == 2
    assert all(a["symbol"] != "BBB" for a in result["alerts"])


# ---------------------------------------------------------------------------
# 3. no price => no alert (never a fabricated one)
# ---------------------------------------------------------------------------

def test_evaluate_returns_nothing_without_a_price():
    pos = {"symbol": "AAA", "entry": 100.0, "stop": 95.0, "target": 110.0, "gtt": None}
    for missing in (None, float("nan"), float("inf"), 0, -5, "n/a"):
        assert rae.evaluate(pos, missing) is None, f"{missing!r} must not produce an alert"


def test_run_emits_no_alert_when_the_price_is_unavailable(universe, monkeypatch):
    """A vendor outage must look like an outage, not like a quiet market."""
    _price_stub(monkeypatch, {})           # every symbol unavailable

    result = rae.run()

    assert result["alerts"] == []
    assert sorted(result["prices_unavailable"]) == ["AAA", "CCC"]
    # and the honest record is persisted rather than crashing on an empty payload
    saved = json.loads(rae.ALERTS_FILE.read_text(encoding="utf-8"))
    assert saved["alerts"] == []
    assert saved["prices_unavailable"] == ["AAA", "CCC"]
    assert saved["_meta"]["generated_by"].endswith("realtime_alert_engine.py")


def test_a_partial_outage_alerts_only_on_the_priced_symbol(universe, monkeypatch):
    _price_stub(monkeypatch, {"CCC": 425.0})      # AAA has no price

    result = rae.run()

    assert [a["symbol"] for a in result["alerts"]] == ["CCC"]
    assert result["prices_unavailable"] == ["AAA"]


# ---------------------------------------------------------------------------
# 4. price acquisition goes through the validated boundaries
# ---------------------------------------------------------------------------

def _bars(closes, end="2026-07-20"):
    idx = pd.date_range(end=pd.Timestamp(end), periods=len(closes), freq="D")
    return pd.DataFrame({"Close": closes}, index=idx)


def test_quote_is_preferred_and_bars_are_the_fallback(monkeypatch):
    monkeypatch.setattr(rae, "_last_price", lambda s: 123.5)
    monkeypatch.setattr(rae, "fetch_history", lambda *a, **k: pytest.fail("quote was ignored"))
    assert rae.get_price("AAA") == (123.5, "quote")

    monkeypatch.setattr(rae, "_last_price", lambda s: None)
    monkeypatch.setattr(rae, "fetch_history", lambda *a, **k: _bars([10.0, 11.0]))
    monkeypatch.setattr(rae, "is_stale", lambda df, days: False)
    assert rae.get_price("AAA") == (11.0, "last_bar")


def test_an_untrustworthy_bar_close_yields_no_price(monkeypatch):
    """clean_ohlcv already drops these; the engine must not trust that alone (defence in depth)."""
    monkeypatch.setattr(rae, "_last_price", lambda s: None)
    monkeypatch.setattr(rae, "is_stale", lambda df, days: False)
    for bad in (float("nan"), 0.0, -3.0):
        monkeypatch.setattr(rae, "fetch_history", lambda *a, **k: _bars([10.0, bad]))
        assert rae.get_price("AAA") == (None, None), f"close {bad!r} was accepted"


def test_a_stale_bar_is_refused_rather_than_passed_off_as_current(monkeypatch):
    monkeypatch.setattr(rae, "_last_price", lambda s: None)
    monkeypatch.setattr(rae, "fetch_history", lambda *a, **k: _bars([10.0, 11.0]))
    monkeypatch.setattr(rae, "is_stale", lambda df, days: True)
    assert rae.get_price("AAA") == (None, None)


def test_no_bars_and_no_quote_yields_no_price(monkeypatch):
    monkeypatch.setattr(rae, "_last_price", lambda s: None)
    monkeypatch.setattr(rae, "fetch_history", lambda *a, **k: None)
    assert rae.get_price("AAA") == (None, None)


# ---------------------------------------------------------------------------
# 5. the decision function
# ---------------------------------------------------------------------------

def _pa_pos(**over):
    pos = {"symbol": "CCC", "source": "profit_assured", "entry": 400.0,
           "stop": 380.0, "target": 420.0, "target_tf": "1D", "gtt": None}
    pos.update(over)
    return pos


@pytest.mark.parametrize("price,expected", [
    (425.0, "TARGET_HIT"),
    (419.0, "TARGET_NEAR"),          # 95% of the 400->420 move
    (415.0, "PROFIT_BOOK_OPPORTUNITY"),  # 75%
    (405.0, None),                   # 25% — nothing to say yet
    (383.0, "PRE_STOP_WARNING"),     # 15% of the cushion left
    (379.0, "STOP_HIT"),
])
def test_engine_written_levels_map_to_the_expected_alert(price, expected):
    alert = rae.evaluate(_pa_pos(), price)
    assert (alert or {}).get("type") == expected


def test_gtt_side_is_stated_from_the_live_price_not_guessed():
    """The store records a trigger PRICE, never a direction. The engine may only say which
    side of the live price it is on — calling every GTT a 'stop loss' would be a
    fabricated fact about the owner's own broker orders."""
    holding = {"symbol": "AAA", "source": "holding", "entry": 100.0,
               "stop": None, "target": None, "target_tf": None, "gtt": 90.0}

    below = rae.evaluate(holding, 90.5)          # trigger sits below the price
    assert below["type"] == "GTT_TRIGGER_NEAR"
    assert below["level"] == "RED"
    assert "below the price" in below["message"]

    above = rae.evaluate({**holding, "gtt": 110.0}, 109.5)
    assert above["level"] == "GREEN"
    assert "above the price" in above["message"]

    exact = rae.evaluate(holding, 90.0)          # trigger AT the price
    assert exact["level"] == "RED"
    assert "exactly at the price" in exact["message"]

    assert "stop loss" not in below["message"].lower()


def test_gtt_far_from_the_price_says_nothing():
    holding = {"symbol": "AAA", "source": "holding", "entry": 100.0,
               "stop": None, "target": None, "target_tf": None, "gtt": 90.0}
    assert rae.evaluate(holding, 120.0) is None
    assert rae.evaluate(holding, 60.0) is None


def test_progress_is_none_not_zero_when_it_cannot_be_computed():
    """0 would read as a real measurement ('no cushion left') and fire a RED alert."""
    progress, cushion, status = rae.calculate_progress(None, 100.0, None, None)
    assert (progress, cushion, status) == (None, None, "UNKNOWN")

    # an inverted level set (stop above entry) is degenerate, not 'at the stop'
    progress, cushion, status = rae.calculate_progress(100.0, 99.0, 110.0, 105.0)
    assert cushion is None
    assert status != "NEAR_STOP_DANGER"


def test_a_holding_with_no_level_can_never_alert():
    bare = {"symbol": "BBB", "source": "holding", "entry": 200.0,
            "stop": None, "target": None, "target_tf": None, "gtt": None}
    assert rae.has_level(bare) is False
    assert rae.evaluate(bare, 200.0) is None


# ---------------------------------------------------------------------------
# 6. persistence
# ---------------------------------------------------------------------------

def test_a_quiet_run_is_writable_and_carries_history_forward(universe, monkeypatch):
    """The old artifact was a bare list; `write_json([])` is rejected by the A1 gate, so a
    run that found nothing could not persist its own honest result."""
    _price_stub(monkeypatch, {"AAA": 90.5, "CCC": 400.0})
    first = rae.run()
    assert len(first["alerts"]) == 1                      # AAA is on its trigger

    _price_stub(monkeypatch, {"AAA": 120.0, "CCC": 400.0})
    second = rae.run()
    assert second["alerts"] == []

    saved = json.loads(rae.ALERTS_FILE.read_text(encoding="utf-8"))
    assert saved["alerts"] == []
    assert [a["symbol"] for a in saved["history"]] == ["AAA"]


def test_a_legacy_bare_list_artifact_is_migrated_not_lost(universe, monkeypatch):
    rae.ALERTS_FILE.write_text(
        json.dumps([{"symbol": "OLD", "level": "RED", "type": "STOP_HIT"}]),
        encoding="utf-8")
    _price_stub(monkeypatch, {"AAA": 120.0, "CCC": 400.0})

    rae.run()

    saved = json.loads(rae.ALERTS_FILE.read_text(encoding="utf-8"))
    assert [a["symbol"] for a in saved["history"]] == ["OLD"]
