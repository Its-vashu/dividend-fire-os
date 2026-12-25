"""
B2 — the live-QUOTE read boundary (shared/live_quote.py). Offline and deterministic: the
coercion is pure, and the fetch path is exercised with a monkeypatched yfinance module
(no network anywhere).

The headline case is the incident class this boundary exists for: `float("nan")` is TRUTHY,
so the old `float(px) if px else None` idiom returned a NaN quote as if it were a real price
— straight into a stop-loss comparison (app/news_exit.py) and into position sizing
(engines/allocation/position_sizing_policy.py).

Run: AUTH_ENABLED=false python -m pytest engines/testing/test_live_quote.py -q
"""
import os
import sys
import types
from decimal import Decimal

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import live_quote as lq


# --------------------------------------------------------------- fake yfinance
def _install_fake_yf(monkeypatch, value=None, exc=None, seen=None):
    """Put a stub `yfinance` in sys.modules whose fast_info.last_price is `value`
    (or raises `exc`). `seen` collects the ticker strings the code asked for."""
    mod = types.ModuleType("yfinance")

    class _Ticker:
        def __init__(self, tkr):
            if seen is not None:
                seen.append(tkr)

        @property
        def fast_info(self):
            if exc is not None:
                raise exc
            return types.SimpleNamespace(last_price=value)

    mod.Ticker = _Ticker
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    return mod


# --------------------------------------------------------------- coerce_price (pure)
@pytest.mark.parametrize("bad", [
    float("nan"),          # THE bug: NaN is truthy, so `if px` never caught it
    float("inf"),
    float("-inf"),
    0,
    0.0,
    -1.0,
    -0.01,
    None,
    "",
    "not-a-number",
    True,                  # bool is not a price even though float(True) == 1.0
    False,
    object(),
])
def test_coerce_price_rejects_untrustworthy(bad):
    assert lq.coerce_price(bad) is None


@pytest.mark.parametrize("good,expected", [
    (416.55, 416.55),
    (1, 1.0),
    (0.05, 0.05),
    (Decimal("325.45"), 325.45),
    ("290.00", 290.0),
])
def test_coerce_price_passes_good_values_unchanged(good, expected):
    out = lq.coerce_price(good)
    assert isinstance(out, float)
    assert out == expected


# --------------------------------------------------------------- last_price (fetch path)
def test_nan_quote_returns_none(monkeypatch):
    _install_fake_yf(monkeypatch, value=float("nan"))
    assert lq.last_price("COALINDIA") is None


def test_inf_quote_returns_none(monkeypatch):
    _install_fake_yf(monkeypatch, value=float("inf"))
    assert lq.last_price("COALINDIA") is None


def test_zero_quote_returns_none(monkeypatch):
    _install_fake_yf(monkeypatch, value=0.0)
    assert lq.last_price("COALINDIA") is None


def test_negative_quote_returns_none(monkeypatch):
    _install_fake_yf(monkeypatch, value=-12.5)
    assert lq.last_price("COALINDIA") is None


def test_missing_quote_returns_none(monkeypatch):
    _install_fake_yf(monkeypatch, value=None)
    assert lq.last_price("COALINDIA") is None


def test_vendor_exception_returns_none_and_never_raises(monkeypatch):
    _install_fake_yf(monkeypatch, exc=RuntimeError("HTTP 429 rate limited"))
    assert lq.last_price("COALINDIA") is None


def test_import_failure_returns_none(monkeypatch):
    """yfinance not installed at all (cloud engine env) -> None, not ImportError."""
    monkeypatch.setitem(sys.modules, "yfinance", None)   # `import yfinance` -> ImportError
    assert lq.last_price("COALINDIA") is None


def test_good_quote_returns_it_unchanged(monkeypatch):
    _install_fake_yf(monkeypatch, value=416.55)
    assert lq.last_price("BEL") == 416.55


def test_ticker_construction_and_overrides(monkeypatch):
    seen = []
    _install_fake_yf(monkeypatch, value=100.0, seen=seen)
    lq.last_price("COALINDIA")
    lq.last_price("IGNORED", ticker="^NSEI")
    lq.last_price("AAPL", suffix=None)
    lq.last_price("TATAMOTORS", suffix=".BO")
    assert seen == ["COALINDIA.NS", "^NSEI", "AAPL", "TATAMOTORS.BO"]


def test_no_fallback_to_a_previously_seen_price(monkeypatch):
    """A gap stays a gap: a good quote must not be cached and re-served when the next
    quote is untrustworthy."""
    _install_fake_yf(monkeypatch, value=470.0)
    assert lq.last_price("COALINDIA") == 470.0
    _install_fake_yf(monkeypatch, value=float("nan"))
    assert lq.last_price("COALINDIA") is None
    _install_fake_yf(monkeypatch, exc=RuntimeError("boom"))
    assert lq.last_price("COALINDIA") is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
