"""
Unit tests for the news-driven exit engine's PURE decision logic (Rule #60), plus the
live_price quote path (B2 — a NaN quote must never reach the stop guard).
No network: the quote tests monkeypatch a stub yfinance into sys.modules.

Run: pytest app/tests/test_news_exit.py -q
"""
import os
import sys
import types

os.environ.setdefault("AUTH_ENABLED", "false")
os.environ.setdefault("SCHEDULER_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./_test.db")

from app.news_exit import assess, live_price


def _pos(entry=100.0, stop=90.0, target=110.0):
    return {"symbol": "TEST", "entry": entry, "stop": stop, "target": target, "source": "unit"}


def _news(score=0, catastrophic=None):
    return {"score": score, "sentiment": "NEUTRAL", "catastrophic": catastrophic or [], "titles": []}


def test_catastrophic_news_forces_exit():
    d = assess(_pos(), price=95.0, news=_news(score=0, catastrophic=["fraud"]))
    assert d["action"] == "EXIT_NOW" and d["level"] == "RED"


def test_strong_negative_near_stop_exits():
    # price 91 within 1.5% of stop 90 (90*1.015=91.35)
    d = assess(_pos(stop=90.0), price=91.0, news=_news(score=-25))
    assert d["action"] == "EXIT_NOW" and d["level"] == "RED"


def test_strong_negative_in_profit_books():
    d = assess(_pos(entry=100.0, stop=90.0), price=110.0, news=_news(score=-25))
    assert d["action"] == "BOOK_PROFIT" and d["level"] == "RED"


def test_near_stop_without_news_is_red():
    d = assess(_pos(stop=90.0), price=91.0, news=_news(score=0))
    assert d["action"] == "NEAR_STOP" and d["level"] == "RED"


def test_mild_negative_is_watch():
    d = assess(_pos(entry=100.0, stop=80.0), price=100.0, news=_news(score=-12))
    assert d["action"] == "WATCH" and d["level"] == "YELLOW"


def test_clean_holds():
    d = assess(_pos(entry=100.0, stop=80.0), price=100.0, news=_news(score=5))
    assert d["action"] == "HOLD" and d["level"] == "GREEN"


def test_missing_price_no_crash():
    # price unavailable -> no near_stop/profit flags, only news drives it
    d = assess(_pos(), price=None, news=_news(score=0))
    assert d["action"] == "HOLD"
    d2 = assess(_pos(), price=None, news=_news(score=-25))
    assert d2["action"] == "EXIT_NOW"


# ---------------------------------------------------------------- live_price (B2)
def _fake_yf(monkeypatch, value):
    """Stub yfinance whose fast_info.last_price is `value` (no network)."""
    mod = types.ModuleType("yfinance")

    class _Ticker:
        def __init__(self, tkr):
            pass

        @property
        def fast_info(self):
            return types.SimpleNamespace(last_price=value)

    mod.Ticker = _Ticker
    monkeypatch.setitem(sys.modules, "yfinance", mod)


def test_live_price_rejects_nan_quote(monkeypatch):
    """The B2 bug: float('nan') is truthy, so a NaN quote used to be returned as a real
    price and fed the near-stop comparison. It must be None now."""
    _fake_yf(monkeypatch, float("nan"))
    assert live_price("COALINDIA") is None


def test_live_price_rejects_non_positive_quote(monkeypatch):
    _fake_yf(monkeypatch, 0.0)
    assert live_price("COALINDIA") is None
    _fake_yf(monkeypatch, -5.0)
    assert live_price("COALINDIA") is None


def test_live_price_passes_good_quote(monkeypatch):
    _fake_yf(monkeypatch, 470.25)
    assert live_price("COALINDIA") == 470.25


def test_nan_quote_cannot_trigger_a_stop_decision(monkeypatch):
    """End-to-end of the B2 fix: an untrustworthy quote leaves the position price-less,
    so no near-stop / profit / loss branch can fire off fabricated data."""
    _fake_yf(monkeypatch, float("nan"))
    price = live_price("COALINDIA")
    d = assess(_pos(entry=100.0, stop=90.0), price=price, news=_news(score=0))
    assert price is None
    assert d["action"] == "HOLD"
