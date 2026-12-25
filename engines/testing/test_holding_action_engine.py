"""Network-free unit tests for engines/analysis/holding_action_engine."""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import holding_action_engine as hae
from engines.analysis.holding_action_engine import decide_action, summarize


def test_catastrophic_is_review():
    a, why = decide_action(weight_pct=5, below_200ma=False, pct_vs_200ma=2,
                           catastrophic=["sebi probe"], ex_date_days=None)
    assert a == "REVIEW" and "sebi probe" in why[0]


def test_falling_knife_is_review():
    a, why = decide_action(weight_pct=5, below_200ma=True, pct_vs_200ma=-30,
                           catastrophic=[], ex_date_days=None)
    assert a == "REVIEW" and "below its 200-day average" in why[0]


def test_ex_date_is_dividend_hold():
    a, why = decide_action(weight_pct=5, below_200ma=False, pct_vs_200ma=3,
                           catastrophic=[], ex_date_days=4)
    assert a == "DIVIDEND-HOLD" and "ex-date" in why[0].lower()


def test_ex_date_overweight_also_names_the_weight_limit():
    a, why = decide_action(weight_pct=20, below_200ma=False, pct_vs_200ma=3,
                           catastrophic=[], ex_date_days=2)
    assert a == "DIVIDEND-HOLD" and any("limit for one stock" in w for w in why)


def test_overweight_is_trim():
    a, why = decide_action(weight_pct=18, below_200ma=False, pct_vs_200ma=5,
                           catastrophic=[], ex_date_days=None)
    assert a == "TRIM" and "limit for one stock" in why[0]


def test_below_200ma_normal_is_hold():
    a, why = decide_action(weight_pct=5, below_200ma=True, pct_vs_200ma=-8,
                           catastrophic=[], ex_date_days=None)
    assert a == "HOLD"          # a normal dip below 200MA is NOT a sell (dip-hold thesis)


def test_clean_is_hold():
    a, why = decide_action(weight_pct=5, below_200ma=False, pct_vs_200ma=10,
                           catastrophic=[], ex_date_days=None)
    assert a == "HOLD" and "no flag" in why[0].lower()


def test_danger_beats_dividend_and_trim():
    # catastrophic must win even if also overweight + ex-date soon
    a, why = decide_action(weight_pct=25, below_200ma=True, pct_vs_200ma=-30,
                           catastrophic=["fraud"], ex_date_days=2)
    assert a == "REVIEW"


def test_summarize_orders_and_counts():
    rows = [{"action": "HOLD"}, {"action": "REVIEW"}, {"action": "TRIM"}, {"action": "HOLD"}]
    s = summarize(rows)
    assert s["rows"][0]["action"] == "REVIEW"          # actionable first
    assert s["counts"]["HOLD"] == 2 and s["n"] == 4
    assert s["n_actionable"] == 2                       # REVIEW + TRIM


# --------------------------------------------------------------------------------------
# Build()'s bars come from the validated read boundary, and a "200-DMA"
# means 200 bars — never a silent short mean over whatever history happened to load.
# --------------------------------------------------------------------------------------
def _frame(closes, start="2025-01-01"):
    return pd.DataFrame({"Close": [float(c) for c in closes]},
                        index=pd.date_range(start, periods=len(closes), freq="D"))


def _wire(monkeypatch, frames):
    """frames: {symbol: DataFrame|None}. Stubs holdings, ex-dates, news and the fetch."""
    from shared import holdings_store as hs
    holds = [{"symbol": s, "shares": 10, "avg_price": 100.0} for s in frames]
    monkeypatch.setattr(hs, "as_holdings", lambda *a, **k: holds)
    monkeypatch.setattr(hae, "_ex_days", lambda sym, today: None)
    monkeypatch.setattr(hae, "_catastrophic_for", lambda sym: [])
    calls = []

    def fake(symbol, period=None, required=None, min_rows=0):
        calls.append({"symbol": symbol, "period": period,
                      "required": required, "min_rows": min_rows})
        return frames[symbol]

    monkeypatch.setattr(hae, "fetch_history", fake)
    return calls


def test_build_declares_close_only_and_the_min_bars_floor(monkeypatch):
    calls = _wire(monkeypatch, {"AAA": _frame([100.0] * 250)})
    hae.build(write=False)
    assert calls[0]["required"] == ("Close",)      # the only column consumed
    assert calls[0]["min_rows"] == hae.MIN_BARS
    assert calls[0]["period"] == "1y"


def test_full_history_gives_a_real_200dma(monkeypatch):
    # 250 bars: first 50 @ 100, last 200 @ 200 -> ma200 = 200, cmp = 200 -> flat, HOLD
    _wire(monkeypatch, {"AAA": _frame([100.0] * 50 + [200.0] * 200)})
    out = hae.build(write=False)
    row = out["rows"][0]
    assert row["symbol"] == "AAA" and row["pct_vs_200ma"] == 0.0
    assert row["action"] == "TRIM"                 # sole holding = 100% weight
    assert out["portfolio_value"] == 2000.0        # 10 shares x 200


def test_short_history_gets_no_moving_average_and_no_short_mean(monkeypatch):
    # 120 bars only. The old code averaged ALL 120 and called it "ma200": the last price
    # (200) sits ABOVE that short mean (~150), so it would have printed a confident
    # "uptrend intact, koi flag nahi". A 200-DMA needs 200 bars — so: no MA, REVIEW.
    _wire(monkeypatch, {"AAA": _frame([100.0] * 60 + [200.0] * 60)})
    out = hae.build(write=False)
    row = out["rows"][0]
    assert row["action"] == "REVIEW"
    assert row["pct_vs_200ma"] is None             # never a number off a 120-bar mean
    assert "cannot be computed" in row["reasons"][0]
    assert row["cmp"] == 200.0
    # its market value is a real fact and still counts, so the other weights stay honest
    assert out["portfolio_value"] == 2000.0
    assert row["weight_pct"] == 100.0


def test_short_history_holding_does_not_distort_other_weights(monkeypatch):
    _wire(monkeypatch, {"AAA": _frame([100.0] * 250),        # priced + full history
                        "BBB": _frame([100.0] * 120)})       # priced, no 200-DMA
    out = hae.build(write=False)
    by = {r["symbol"]: r for r in out["rows"]}
    assert out["portfolio_value"] == 2000.0                  # both counted
    assert by["AAA"]["weight_pct"] == 50.0                   # not inflated to 100%
    assert by["BBB"]["action"] == "REVIEW" and by["BBB"]["pct_vs_200ma"] is None


def test_unfetchable_holding_is_reviewed_never_dropped(monkeypatch):
    _wire(monkeypatch, {"AAA": _frame([100.0] * 250), "DEAD": None})
    out = hae.build(write=False)
    by = {r["symbol"]: r for r in out["rows"]}
    assert set(by) == {"AAA", "DEAD"}
    assert by["DEAD"]["action"] == "REVIEW" and by["DEAD"]["cmp"] is None
    assert "no price data" in by["DEAD"]["reasons"][0]
    assert by["AAA"]["weight_pct"] == 100.0        # only the priced value is in the total
