"""
Network-free unit tests for engines/prediction/deep_verify.py pure functions.
Mirrors test_deep_value_alert.py discipline: every decision fn is tested offline so
the multi-source verify logic is provable without hitting yfinance/NSE/news.

Also locks the M4 fetch-boundary migration for this engine: `_yf_history` goes through
shared.market_data.fetch_history but MUST keep auto_adjust=False and actions=True, and
the cleaned frame MUST still carry the 'Dividends' / 'Stock Splits' columns the split
discontinuity test (Rule #66 #3) reads.
"""
import os
import sys
import types

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import engines.prediction.deep_verify as DV
from engines.prediction.deep_verify import (
    price_reconcile, split_is_suspect, news_flags, fundamentals_flags,
    downside_markers, classify_verdict, reconcile_fundamentals,
    rsi14, rsi_info, reference_links, upcoming_dividend,
    HEADWIND_KEYWORDS, POSITIVE_CATALYST_KEYWORDS,
)
from engines.prediction.deep_value_alert import _assert_honest

CATASTROPHIC = ["fraud", "sebi probe", "default", "delisting"]


# ---- price_reconcile -----------------------------------------------------------
def test_price_reconcile_both_missing():
    r = price_reconcile(None, None)
    assert r["confidence"] == "NONE" and r["agree"] is False


def test_price_reconcile_one_source_is_claim():
    r = price_reconcile(245.0, None)
    assert r["label"].startswith("CLAIM") and r["confidence"] == "LOW"


def test_price_reconcile_agree_is_fact():
    r = price_reconcile(245.45, 245.30)        # ~0.06% apart
    assert r["confidence"] == "HIGH" and r["agree"] is True and r["label"].startswith("FACT")


def test_price_reconcile_small_disagreement_is_med():
    r = price_reconcile(245.0, 250.0)          # ~2% apart
    assert r["confidence"] == "MED" and r["agree"] is False


def test_price_reconcile_big_disagreement_is_low():
    r = price_reconcile(245.0, 300.0)          # ~20% apart
    assert r["confidence"] == "LOW" and "DISAGREE" in r["label"].upper()


# ---- split_is_suspect (Rule #66 #3 raw-price discontinuity) ---------------------
def test_real_split_not_suspect():
    # 5:1 split: 1000 -> ~200 (real Nx drop)
    assert split_is_suspect(5, 1000.0, 200.0) is False


def test_face_value_split_is_suspect():
    # 'split' recorded but price did NOT drop (~face-value mis-flag)
    assert split_is_suspect(5, 1000.0, 1000.0) is True


def test_ratio_one_is_not_suspect():
    assert split_is_suspect(1, 1000.0, 1000.0) is False


def test_split_bad_input_safe():
    assert split_is_suspect("x", None, 10) is False


# ---- news_flags ----------------------------------------------------------------
def test_news_flags_catches_catastrophic():
    news = {"sentiment": "STRONG_NEGATIVE", "score": -40, "news_count": 3,
            "recent_news": [{"title": "SEBI probe opened into company books"}]}
    f = news_flags(news, CATASTROPHIC, HEADWIND_KEYWORDS)
    assert "sebi probe" in f["catastrophic"]


def test_news_flags_catches_sector_headwind():
    news = {"sentiment": "NEGATIVE", "score": -12, "news_count": 2,
            "recent_news": [{"title": "OMC LPG under-recovery to hit Q1 weak margins"}]}
    f = news_flags(news, CATASTROPHIC, HEADWIND_KEYWORDS)
    assert "under-recovery" in f["sector_headwind"] and "lpg" in f["sector_headwind"]


def test_news_flags_clean():
    news = {"sentiment": "POSITIVE", "score": 15, "news_count": 4,
            "recent_news": [{"title": "Company reports record gas output growth"}]}
    f = news_flags(news, CATASTROPHIC, HEADWIND_KEYWORDS)
    assert not f["catastrophic"] and not f["sector_headwind"]


# ---- fundamentals_flags --------------------------------------------------------
def test_fundamentals_fraction_normalised():
    f = fundamentals_flags({"trailingPE": 7.4, "priceToBook": 0.83,
                            "returnOnEquity": 0.117, "dividendYield": 0.05, "payoutRatio": 0.41})
    assert f["pe"] == 7.4 and f["pb"] == 0.83
    assert f["roe_pct"] == 11.7 and f["div_yield_pct"] == 5.0 and f["payout_pct"] == 41
    assert any("below book" in x for x in f["flags"])


def test_fundamentals_payout_over_100_flagged():
    f = fundamentals_flags({"payoutRatio": 1.2})
    assert any("unsustainable" in x for x in f["flags"])


def test_fundamentals_empty_safe():
    f = fundamentals_flags({})
    assert f["pe"] is None and f["flags"] == []


# ---- downside_markers ----------------------------------------------------------
def test_downside_markers_basic():
    close = np.linspace(300, 245, 260)          # declining series
    high = close * 1.01
    low = close * 0.99
    d = downside_markers(close, high, low)
    assert d["cmp"] == round(float(close[-1]), 2)
    assert d["low_52w"] <= d["cmp"]
    assert d["ma200"] > d["cmp"]                 # below the 200-DMA (declining)
    assert d["atr_band_1"] is not None and d["atr_band_1"] < d["cmp"]


# ---- classify_verdict ----------------------------------------------------------
def _p(conf="HIGH"):
    return {"confidence": conf, "agree": conf == "HIGH", "note": ""}


def test_verdict_catastrophic_is_avoid():
    v, why = classify_verdict(_p(), {"catastrophic": ["fraud"], "sentiment": "STRONG_NEGATIVE"},
                              {"flags": []}, above_200ma=True, in_whitelist=True, falling_knife=False)
    assert v == "AVOID"


def test_verdict_headwind_is_wait():
    v, why = classify_verdict(_p(), {"catastrophic": [], "sector_headwind": ["lpg"], "sentiment": "NEGATIVE"},
                              {"flags": []}, above_200ma=False, in_whitelist=True, falling_knife=False)
    assert v == "WAIT"


def test_verdict_clean_lead_needs_whitelist_and_above_200ma():
    v, why = classify_verdict(_p(), {"catastrophic": [], "sector_headwind": [], "sentiment": "POSITIVE"},
                              {"flags": []}, above_200ma=True, in_whitelist=True, falling_knife=False)
    assert v == "CLEAN_LEAD"


def test_verdict_whitelist_below_200ma_is_add_small():
    v, why = classify_verdict(_p(), {"catastrophic": [], "sector_headwind": [], "sentiment": "NEUTRAL"},
                              {"flags": []}, above_200ma=False, in_whitelist=True, falling_knife=False)
    assert v == "ADD_SMALL"


def test_verdict_price_disagree_is_wait():
    v, why = classify_verdict(_p("LOW"), {"catastrophic": [], "sector_headwind": [], "sentiment": "NEUTRAL"},
                              {"flags": []}, above_200ma=True, in_whitelist=True, falling_knife=False)
    assert v == "WAIT"


# ---- honesty guard reuse -------------------------------------------------------
def test_output_passes_honesty_guard():
    out = {
        "symbol": "ONGC", "verdict": "ADD_SMALL", "conviction_pct": 62.0,
        "why": ["quality whitelist but BELOW 200-DMA = value bet (unproven ~62%)"],
        "disclaimer": "NOT a guarantee — value bet ~62%, paper-only (Rule #57).",
        "buy_now": [], "watch": [],
    }
    _assert_honest(out)        # must not raise (no forbidden tokens, no >90% conviction)


# ---- reconcile_fundamentals (Rule #66 2-source fundamentals) -------------------
def test_reconcile_two_source_agree_is_fact():
    yf = {"pe": 7.4, "pb": 0.83, "roe_pct": 11.7, "div_yield_pct": None, "payout_pct": None, "flags": []}
    sc = {"pe": 7.41, "pb": 0.83, "roe_pct": 11.7, "div_yield_pct": 4.99, "roce_pct": 14.2, "_raw_count": 8}
    m = reconcile_fundamentals(yf, sc)
    assert m["two_source"] is True and m["label"].startswith("FACT")
    assert m["div_yield_pct"] == 4.99        # filled the yfinance None gap from Screener
    assert m["roce_pct"] == 14.2             # ROCE only from Screener
    assert any("2-source agree" in c for c in m["cross_check"])


def test_reconcile_disagreement_prefers_screener():
    yf = {"pe": 30.0, "pb": 1.2, "roe_pct": 5.0, "div_yield_pct": 1.0, "payout_pct": None, "flags": []}
    sc = {"pe": 7.4, "pb": 0.83, "roe_pct": 11.7, "div_yield_pct": 4.99, "_raw_count": 8}
    m = reconcile_fundamentals(yf, sc)
    assert m["pe"] == 7.4 and m["pb"] == 0.83        # Screener wins on disagreement
    assert any("DISAGREE" in c for c in m["cross_check"])
    assert any("below book" in f for f in m["flags"])  # recomputed from merged pb 0.83


def test_reconcile_carries_pledge_flag():
    yf = {"pe": 8.0, "pb": 0.9, "div_yield_pct": 4.0, "payout_pct": None, "flags": []}
    sc = {"pe": 8.0, "pb": 0.9, "_raw_count": 8, "pledge_flag": True,
          "pledge_note": "Screener: HIGH pledged promoter holding (~40%) — value-trap risk"}
    m = reconcile_fundamentals(yf, sc)
    assert m["pledge_flag"] is True
    assert any("pledg" in fl.lower() for fl in m["flags"])


def test_reconcile_no_pledge_is_false():
    m = reconcile_fundamentals({"pe": 8.0, "flags": []}, {"pe": 8.0, "_raw_count": 8})
    assert m["pledge_flag"] is False


def test_reconcile_screener_failed_is_claim():
    yf = {"pe": 7.4, "pb": 0.83, "div_yield_pct": None, "payout_pct": None, "flags": []}
    m = reconcile_fundamentals(yf, {})       # screener returned nothing
    assert m["two_source"] is False and m["label"].startswith("CLAIM")
    assert m["pe"] == 7.4                     # falls back to yfinance


# ---- RSI (info only) + reference links -----------------------------------------
def test_rsi14_rising_is_high():
    assert rsi14(np.arange(1, 40, dtype=float)) >= 70      # monotonic up -> overbought


def test_rsi14_falling_is_low():
    assert rsi14(np.arange(40, 1, -1, dtype=float)) <= 30  # monotonic down -> oversold


def test_rsi14_too_short_is_none():
    assert rsi14([1, 2, 3]) is None


def test_rsi_info_zones():
    assert rsi_info(np.arange(1, 40, dtype=float))["zone"] == "overbought"
    assert rsi_info(np.arange(40, 1, -1, dtype=float))["zone"] == "oversold"
    assert "information only" in rsi_info(np.arange(1, 40, dtype=float))["note"]   # honest framing


def test_reference_links_built():
    r = reference_links("ONGC")
    assert "NSE:ONGC" in r["tradingview"] and "ONGC" in r["screener"]


# ---- positive catalysts (buyback) + dividend ex-date ---------------------------
def test_news_flags_catches_buyback():
    news = {"sentiment": "POSITIVE", "score": 20, "news_count": 2,
            "recent_news": [{"title": "Company announces Rs 5000 cr share buyback at premium"}]}
    f = news_flags(news, CATASTROPHIC, HEADWIND_KEYWORDS, POSITIVE_CATALYST_KEYWORDS)
    assert "buyback" in f["positive_catalysts"]


def test_news_flags_catches_order_win():
    news = {"recent_news": [{"title": "BEL bags order worth Rs 2000 cr from defence ministry"}]}
    f = news_flags(news, CATASTROPHIC, HEADWIND_KEYWORDS)
    assert "bags order" in f["positive_catalysts"]


def test_upcoming_dividend_future():
    d = upcoming_dividend("2026-07-10", 6.0, "2026-06-22")
    assert d["status"] == "upcoming" and d["days_to"] == 18 and d["amount"] == 6.0
    assert "record-date se pehle" in d["note"].lower() or "record-date" in d["note"]


def test_upcoming_dividend_past():
    d = upcoming_dividend("2026-06-01", 6.0, "2026-06-22")
    assert d["status"] == "past" and d["days_to"] == -21


def test_upcoming_dividend_none():
    d = upcoming_dividend(None, None, "2026-06-22")
    assert d["status"] == "unknown" and d["ex_date"] is None


# ---- M4: fetch boundary (auto_adjust / actions semantics) -----------------------
def _actions_frame(n: int = 260, tz: str = "Asia/Kolkata"):
    """A yfinance-shaped `history(auto_adjust=False, actions=True)` frame."""
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz=tz)
    close = np.linspace(300.0, 245.0, n)
    return pd.DataFrame({
        "Open": close, "High": close * 1.01, "Low": close * 0.99,
        "Close": close, "Adj Close": close * 0.98,
        "Volume": np.full(n, 1_000_000.0),
        "Dividends": np.zeros(n),
        "Stock Splits": np.zeros(n),
    }, index=idx)


class _FakeTicker:
    def __init__(self, df, calls):
        self._df, self._calls = df, calls

    def history(self, **kwargs):
        self._calls.append(kwargs)
        return self._df


def _patch_yf(monkeypatch, df):
    """Patch the module fetch_history lazily imports. Returns (calls, tickers)."""
    calls, tickers = [], []
    fake = types.ModuleType("yfinance")

    def _mk(tkr):
        tickers.append(tkr)
        return _FakeTicker(df, calls)

    fake.Ticker = _mk
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    return calls, tickers


def test_yf_history_keeps_auto_adjust_false_and_actions(monkeypatch):
    """The two load-bearing flags. auto_adjust silently defaulting to True would
    dividend-back-adjust every close and re-price every number this engine shows."""
    calls, tickers = _patch_yf(monkeypatch, _actions_frame())
    h = DV._yf_history("TATAELXSI")

    assert tickers == ["TATAELXSI.NS"]
    assert calls[0]["auto_adjust"] is False
    assert calls[0]["actions"] is True
    assert calls[0]["period"] == "5y"
    assert h is not None


def test_yf_history_frame_still_carries_dividends_and_splits(monkeypatch):
    """clean_ohlcv drops ROWS, never COLUMNS — and 'Dividends'/'Stock Splits' are NOT
    in `required`, so an ordinary 0.0-dividend day must not cost us a bar."""
    _patch_yf(monkeypatch, _actions_frame(n=260))
    h = DV._yf_history("ONGC")

    assert "Dividends" in h.columns and "Stock Splits" in h.columns
    assert len(h) == 260                     # zero dividends/splits dropped nothing
    assert h.index.tz is None                # the boundary tz-strips for date math


def test_yf_history_drops_corrupt_bars_but_keeps_action_columns(monkeypatch):
    df = _actions_frame(n=260)
    df.iloc[5, df.columns.get_loc("Close")] = float("nan")   # unusable required col
    df.iloc[9, df.columns.get_loc("Low")] = 0.0              # non-positive price
    _patch_yf(monkeypatch, df)
    h = DV._yf_history("ONGC")

    assert len(h) == 258
    assert {"Dividends", "Stock Splits"}.issubset(h.columns)
    assert np.isfinite(h["Close"].values).all()


def test_split_check_reads_the_boundary_frame(monkeypatch):
    """End-to-end: the Rule #66 #3 face-value trap is still detectable after migration."""
    df = _actions_frame(n=260)
    df.iloc[200, df.columns.get_loc("Stock Splits")] = 5.0
    df.iloc[200, df.columns.get_loc("Close")] = float(df["Close"].iloc[199])  # no ~5x drop
    _patch_yf(monkeypatch, df)

    chk = DV._split_check(DV._yf_history("TATAELXSI"))
    assert chk["suspect"] is True
    assert chk["splits"][0]["ratio"] == 5.0


def test_yf_history_below_min_rows_is_none(monkeypatch):
    """<200 bars means no MA200 / 52W low / RSI / 1y return can be computed at all."""
    _patch_yf(monkeypatch, _actions_frame(n=150))
    assert DV._yf_history("NEWLISTING") is None


def test_yf_history_never_raises_on_vendor_error(monkeypatch):
    fake = types.ModuleType("yfinance")

    def _boom(_tkr):
        raise RuntimeError("IP blocked")

    fake.Ticker = _boom
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    assert DV._yf_history("ONGC") is None


# ---- SAFE_SYMBOL_RE / deep_verify() input validation (security, 28-Aug-2026) ---------
# Pure regex checks, network-free, fast. The network-hitting end-to-end proof (that a
# rejected symbol never reaches write_json) lives in
# app/tests/test_verify_path_traversal.py, which mocks the network boundary; this file's
# own discipline is offline-only, so it tests the regex directly instead.

def test_safe_symbol_accepts_real_ticker_shapes():
    for sym in ("ONGC", "M&M", "L&T", "BAJAJ-AUTO", "TATASTEEL", "M&MFIN", "3MINDIA"):
        assert DV.SAFE_SYMBOL_RE.fullmatch(sym), f"{sym!r} should be accepted"


def test_safe_symbol_rejects_traversal_and_injection_shapes():
    rejects = [
        "..\\..\\..\\..\\HOLDINGS",   # the exact incident payload (already uppercased)
        "../../../../HOLDINGS",
        "ONGC/../../../../HOLDINGS",
        "",
        "A" * 21,                     # over the 20-char cap
        "DROP TABLE SIGNALS",         # space is not allowed
        "ONGC;RM -RF",
        "ONGC\nHOLDINGS",
    ]
    for sym in rejects:
        assert not DV.SAFE_SYMBOL_RE.fullmatch(sym), f"{sym!r} should be rejected"


def test_deep_verify_rejects_bad_symbol_before_any_network_call(monkeypatch):
    """The actual defence: deep_verify() must return an error dict WITHOUT calling any
    of the network/write functions for an invalid symbol. Every one is monkeypatched to
    raise, so a call reaching any of them fails the test loudly rather than silently
    hitting the network."""
    def _must_not_be_called(*_a, **_k):
        raise AssertionError("deep_verify reached a network/write call for a bad symbol")

    monkeypatch.setattr(DV, "_yf_live_price", _must_not_be_called)
    monkeypatch.setattr(DV, "_nse_eod_close", _must_not_be_called)
    monkeypatch.setattr(DV, "_yf_history", _must_not_be_called)
    monkeypatch.setattr(DV, "write_json", _must_not_be_called)

    result = DV.deep_verify("..\\..\\..\\..\\HOLDINGS")
    assert "error" in result
    assert result["symbol"] == "..\\..\\..\\..\\HOLDINGS"
