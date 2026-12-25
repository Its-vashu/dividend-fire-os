"""
Task #4 — deterministic OFFLINE coverage for the move-attribution engines (best_effort, registry).
The pure math helpers (_beta, _rsi14, _bar) are tested directly; the network paths are exercised
via a monkeypatched _hist (no live call, no real artifact written — scan_setups writes into a tmp cwd).

M2 adds coverage for the shared.market_data READ boundary in BOTH attribution engines
(move_attribution + daily_movers_attribution): a NaN/zero bar must be dropped before it
turns a factor contribution into NaN, the clean-row floor must be enforced on CLEAN rows,
and index symbols ("^NSEI") must keep resolving without the .NS suffix.
"""
import sys
import types

import numpy as np
import pandas as pd
import pytest

import engines.analysis.daily_movers_attribution as dma
import engines.analysis.move_attribution as ma


def test_beta_scales_linearly():
    idx = pd.date_range("2024-01-01", periods=200)
    s = pd.Series(np.linspace(0.0, 1.0, 200), index=idx)
    b1 = ma._beta(s, s)
    assert 0.99 < b1 < 1.06                    # identical series -> ~1 (tiny ddof offset)
    assert abs(ma._beta(2 * s, s) - 2 * b1) < 1e-6   # doubling the stock doubles beta exactly


def test_beta_too_few_points_defaults_to_one():
    idx = pd.date_range("2024-01-01", periods=2)
    short = pd.Series([0.1, 0.2], index=idx)
    assert ma._beta(short, short) == 1.0


def test_rsi14_high_for_uptrend_low_for_downtrend():
    up = pd.Series(np.cumsum([100.0] + [1.0, 1.0, -0.5, 1.0, 1.0, -0.5] * 12))
    down = pd.Series(np.cumsum([160.0] + [-1.0, -1.0, 0.5, -1.0, -1.0, 0.5] * 12))
    assert ma._rsi14(up) > 60
    assert ma._rsi14(down) < 40


def test_bar_and_no_data_guard(monkeypatch):
    assert ma._bar(40) == "#" * 10
    monkeypatch.setattr(ma, "_hist", lambda *a, **k: None)
    r = ma.attribute_move("FOO")
    assert r["error"] == "no_data" and r["symbol"] == "FOO"


def test_scan_setups_empty_universe_no_crash(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)                 # mover_scan.json writes into tmp, not the repo
    monkeypatch.setattr(ma, "_hist", lambda *a, **k: None)
    out = ma.scan_setups(["AAA", "BBB"])
    assert out["universe"] == 0 and out["candidates"] == []


# ==========================================================================
# M2 — shared.market_data READ boundary (offline; fake yfinance module)
# ==========================================================================

class _FakeTicker:
    def __init__(self, frame):
        self._frame = frame

    def history(self, **kwargs):
        if isinstance(self._frame, Exception):
            raise self._frame
        return self._frame


def _patch_yf(monkeypatch, frames, seen=None):
    """shared.market_data imports yfinance lazily inside fetch_history, so
    swapping sys.modules is all that is needed to stay fully offline."""
    mod = types.ModuleType("yfinance")

    def _ticker(t):
        if seen is not None:
            seen.append(t)
        return _FakeTicker(frames.get(t))

    mod.Ticker = _ticker
    monkeypatch.setitem(sys.modules, "yfinance", mod)


def _bars(closes, vols=None, start="2026-01-01"):
    n = len(closes)
    closes = list(closes)
    return pd.DataFrame(
        {"Open": closes,
         "High": [c * 1.01 if np.isfinite(c) else c for c in closes],
         "Low": [c * 0.99 if np.isfinite(c) else c for c in closes],
         "Close": closes,
         "Volume": list(vols) if vols is not None else [1000.0] * n},
        index=pd.date_range(start, periods=n),
    )


@pytest.mark.parametrize("mod", [ma, dma])
def test_hist_never_raises_and_returns_none_on_vendor_error(monkeypatch, mod):
    _patch_yf(monkeypatch, {"FOO.NS": RuntimeError("IP blocked")})
    assert mod._hist("FOO") is None                 # same contract as the old try/except


@pytest.mark.parametrize("mod", [ma, dma])
def test_hist_min_rows_counts_clean_rows_not_raw_rows(monkeypatch, mod):
    """The old gate (`len(h) > 25`) counted whatever the vendor returned. A frame
    of 30 rows of which 6 are corrupt has only 24 usable bars and must be refused."""
    closes = [100.0 + i for i in range(30)]
    for i in range(6):
        closes[i] = float("nan")
    _patch_yf(monkeypatch, {"FOO.NS": _bars(closes)})
    assert mod.MIN_BARS == 26
    assert mod._hist("FOO") is None
    _patch_yf(monkeypatch, {"FOO.NS": _bars([100.0 + i for i in range(30)])})
    assert len(mod._hist("FOO")) == 30


@pytest.mark.parametrize("mod", [ma, dma])
def test_hist_drops_untrustworthy_bars(monkeypatch, mod):
    closes = [100.0 + i for i in range(40)]
    closes[5] = float("nan")
    closes[9] = 0.0                                 # a price is never <= 0
    _patch_yf(monkeypatch, {"FOO.NS": _bars(closes)})
    h = mod._hist("FOO")
    assert len(h) == 38
    assert np.isfinite(h["Close"].values).all() and (h["Close"].values > 0).all()


@pytest.mark.parametrize("mod", [ma, dma])
def test_hist_index_symbols_keep_working_without_ns_suffix(monkeypatch, mod):
    seen = []
    frame = _bars([100.0 + i for i in range(40)])
    _patch_yf(monkeypatch, {"^NSEI": frame, "FOO.NS": frame}, seen)
    assert mod._hist("^NSEI", required=mod.CLOSE_ONLY) is not None
    assert mod._hist("FOO") is not None
    assert seen == ["^NSEI", "FOO.NS"], seen


@pytest.mark.parametrize("mod", [ma, dma])
def test_hist_nan_volume_row_is_dropped(monkeypatch, mod):
    """Volume is a required column for the stock path: vol/vol20 is a factor
    strength, and a NaN volume silently poisons the whole contribution table."""
    n = 40
    vols = [1000.0] * n
    vols[7] = float("nan")
    _patch_yf(monkeypatch, {"FOO.NS": _bars([100.0 + i for i in range(n)], vols)})
    h = mod._hist("FOO")
    assert len(h) == n - 1
    assert np.isfinite(h["Volume"].values).all()
    # ...but a close-only fetch (index / peer series) keeps that row: Volume is
    # not part of that contract and dropping honest closes would be data loss.
    assert len(mod._hist("FOO", required=mod.CLOSE_ONLY)) == n


def _no_news(monkeypatch):
    """Neutralize the optional news catalyst (it would hit the network)."""
    fake = types.ModuleType("engines.data.news_catalyst_module")
    fake.calculate_news_score = lambda *a, **k: {"score": 0.0, "recent_news": []}
    monkeypatch.setitem(sys.modules, "engines.data.news_catalyst_module", fake)


def test_attribute_move_nan_volume_no_longer_poisons_the_contribution_table(monkeypatch):
    """END-TO-END: the incident class, at the attribution engine.

    A NaN volume inside the 20-day window makes the raw rolling mean NaN, which
    makes vol_ratio NaN — and that NaN is what would be published as
    context.volume_vs_20d (and would silence the LOW-volume conviction note).
    """
    n = 60
    closes = [100.0 * (1.001 ** i) for i in range(n)]
    closes[55] = closes[54] * 1.05                 # the move day to be explained
    for i in range(56, n):
        closes[i] = closes[i - 1] * 1.001
    vols = [1000.0] * n
    vols[45] = float("nan")                        # inside the move day's vol20 window

    # the raw mechanism this migration removes
    assert not np.isfinite(pd.Series(vols).rolling(20).mean().iloc[55])

    frame = _bars(closes, vols)
    nifty = _bars([200.0 * (1.0005 ** i) for i in range(n)])
    _patch_yf(monkeypatch, {"FOO.NS": frame, "^NSEI": nifty})
    _no_news(monkeypatch)

    r = ma.attribute_move("FOO")
    assert "error" not in r, r
    assert abs(r["move_pct"] - 5.0) < 0.01, r["move_pct"]
    assert np.isfinite(r["context"]["volume_vs_20d"]), r["context"]
    assert all(np.isfinite(a["contribution_pct"]) for a in r["attribution"]), r["attribution"]
    assert abs(sum(a["contribution_pct"] for a in r["attribution"]) - 100.0) < 0.5


def test_light_attribution_contributions_finite_after_boundary(monkeypatch):
    """daily_movers appends every row PERMANENTLY to move_history.jsonl — a NaN
    contribution would be baked into the training store forever."""
    n = 60
    closes = [100.0 * (1.001 ** i) for i in range(n)]
    vols = [1000.0] * n
    vols[45] = float("nan")
    _patch_yf(monkeypatch, {"FOO.NS": _bars(closes, vols)})
    h = dma._hist("FOO")
    assert h is not None and np.isfinite(h["Volume"].values).all()
    attr = dma._light_attribution(h, len(h) - 1, nifty_move=0.5, beta=1.0)
    assert attr, attr
    assert np.isfinite(attr["vol_vs_20d"])
    assert all(np.isfinite(v) for v in attr["contributions"].values())
