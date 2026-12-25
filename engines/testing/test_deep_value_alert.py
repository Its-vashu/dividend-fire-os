"""
TEST DEEP-VALUE ALERT ENGINE — 100% network-free, deterministic.

Protects the honest core of engines/prediction/deep_value_alert.py:
  - compute_metrics math (52w-high distance, 200MA position, day change)
  - the deep-value + not-at-peak filter (the whole point: don't buy at the top)
  - quality gate (validated whitelist vs unproven dividend payer)
  - yield-trap veto (Rule #5)
  - honest conviction: Wilson-LB anchored, capped at 90%, never 100% (Rule #65)
  - round-DOWN fund -> qty (Rule #23)
  - net-after-cost, ranking, universe (no speculative names), _assert_honest guard

Run: python -m pytest engines/testing/test_deep_value_alert.py -q
"""
import os
import sys
import json

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import numpy as np
import pytest

from engines.prediction import deep_value_alert as dva


# ----------------------------------------------------------------- compute_metrics
def _synthetic_deep():
    """260 bars at 100, last = 80 (cmp), one 52w high of 120 -> hand-verifiable."""
    close = np.array([100.0] * 259 + [80.0])
    high = close.copy()
    high[100] = 120.0
    return close, high


def test_compute_metrics_deterministic():
    close, high = _synthetic_deep()
    m = dva.compute_metrics(close, high)
    assert m["cmp"] == 80.0
    assert m["high_52w"] == 120.0
    assert m["pct_below_52w_high"] == -33.33      # 80/120-1
    assert m["dip_from_20d_high_pct"] == -20.0    # 80/100-1
    assert m["day_change_pct"] == -20.0           # 80/100-1 (prev close 100)
    assert m["above_200ma"] is False
    assert abs(m["pct_vs_200ma"] - (-19.92)) < 0.05


# ----------------------------------------------------------------- is_deep_value
def test_is_deep_value_true():
    assert dva.is_deep_value({"pct_below_52w_high": -22, "pct_vs_200ma": -3}) is True


def test_is_deep_value_rejects_at_peak():
    # deeply off the high but trading WELL above the 200MA = extended/at peak -> reject
    assert dva.is_deep_value({"pct_below_52w_high": -22, "pct_vs_200ma": 15}) is False


def test_is_deep_value_rejects_shallow_dip():
    assert dva.is_deep_value({"pct_below_52w_high": -8, "pct_vs_200ma": -2}) is False


# ----------------------------------------------------------------- quality_gate
def test_quality_gate_whitelist_passes():
    ok, validated, _ = dva.quality_gate("RECLTD", False)
    assert ok is True and validated is True


def test_quality_gate_dividend_payer_is_watch():
    ok, validated, _ = dva.quality_gate("SOMECO", True)
    assert ok is True and validated is False


def test_quality_gate_nonwhitelist_nondiv_fails():
    ok, validated, _ = dva.quality_gate("SOMECO", False)
    assert ok is False and validated is False


# ----------------------------------------------------------------- yield-trap veto
def test_yield_trap_veto_classic():
    assert dva.yield_trap_veto(12, -35)[0] is True
    assert dva.yield_trap_veto(12, -10)[0] is False    # price hasn't collapsed
    assert dva.yield_trap_veto(4, -50)[0] is False     # yield not extreme
    assert dva.yield_trap_veto(None, -50)[0] is False  # missing data never fires


# ----------------------------------------------------------------- qty / net
def test_qty_for_fund_round_down():
    assert dva.qty_for_fund(25000, 325.5) == (76, 24738.0)
    assert dva.qty_for_fund(25000, 30000) == (0, 0.0)   # one share > fund


def test_net_after_cost():
    assert dva.net_after_cost_pct(3.0) == 2.34
    assert dva.net_after_cost_pct(5.0) == 4.34


# ----------------------------------------------------------------- base rate from artifact
def test_setup_base_rate_reads_artifact(tmp_path):
    p = tmp_path / "oos.json"
    p.write_text(json.dumps({"results": [
        {"target_pct": 3.0, "second_half": {"win_rate_pct": 89.4}}]}))
    assert dva._setup_base_rate(3.0, str(p)) == 0.894


def test_setup_base_rate_clamps_to_ceiling(tmp_path):
    p = tmp_path / "oos.json"
    p.write_text(json.dumps({"results": [
        {"target_pct": 3.0, "second_half": {"win_rate_pct": 99.0}}]}))
    assert dva._setup_base_rate(3.0, str(p)) == dva.HONEST_CEILING   # 0.90 cap


# ----------------------------------------------------------------- conviction (honest)
def test_conviction_capped_and_validated_for_whitelist():
    c = dva.conviction_for("RELIANCE", {"wins": 8, "trades": 8, "win_rate": 100.0}, 0.894)
    assert c["validated"] is True
    assert c["conviction_pct"] <= dva.HONEST_CEILING * 100      # never 100
    assert c["conviction_pct"] < 100.0


def test_conviction_nonwhitelist_is_unproven():
    c = dva.conviction_for("SOMECO", {"wins": 50, "trades": 50, "win_rate": 100.0}, 0.894)
    assert c["validated"] is False
    assert c["conviction_pct"] == 62.0


def test_conviction_ordering_tiny_perfect_below_big_honest():
    small = dva.conviction_for("RELIANCE", {"wins": 8, "trades": 8}, 0.894)["conviction_pct"]
    big = dva.conviction_for("RELIANCE", {"wins": 80, "trades": 88}, 0.894)["conviction_pct"]
    assert small < big      # Wilson LB stops 8/8 outranking 80/88


# ----------------------------------------------------------------- ranking
def test_rank_validated_before_deeper_unproven():
    rows = [
        {"symbol": "X", "validated": False, "pct_below_52w_high": -30, "conviction_pct": 62, "div_yield": 1},
        {"symbol": "RECLTD", "validated": True, "pct_below_52w_high": -21, "conviction_pct": 85, "div_yield": 5},
    ]
    ranked = dva.rank_opportunities(rows)
    assert ranked[0]["symbol"] == "RECLTD"   # validated beats deeper-but-unproven


# ----------------------------------------------------------------- honesty guard
def test_assert_honest_blocks_forbidden_token():
    with pytest.raises(AssertionError):
        dva._assert_honest({"buy_now": [{"conviction_pct": 80, "note": "100% sure"}], "watch": []})


def test_assert_honest_blocks_over_ceiling():
    with pytest.raises(AssertionError):
        dva._assert_honest({"buy_now": [{"conviction_pct": 92}], "watch": []})


def test_assert_honest_allows_clean_output():
    dva._assert_honest({"buy_now": [{"conviction_pct": 89.4}], "watch": [],
                        "disclaimer": "not a guarantee, never claims sure shot"})


# ----------------------------------------------------------------- universe
def test_load_universe_excludes_speculative():
    u = set(dva._load_universe())
    assert "RELIANCE" in u and "HAL" in u
    for junk in ("YESBANK", "IDEA", "JPPOWER", "IFCI", "UCO"):
        assert junk not in u


# ----------------------------------------------------------------- build_row
def _synthetic_deep_above_200ma():
    """Deep-value (-20% off a recent 52w high) but the price is still ABOVE its
    200-DMA -> the validated dip-hold setup. 70 for 200 bars (low base), spike to
    100 (52w high), settle at 80 (cmp) -> ma200~77, cmp 80 > 77 (above)."""
    close = np.array([70.0] * 200 + [100.0] * 40 + [80.0] * 20)
    high = close.copy()
    return close, high


def test_build_row_below_200ma_is_value_bet():
    # _synthetic_deep: cmp 80 < 200-DMA ~99.9 => BELOW trend => deep-VALUE bet, NOT
    # the validated above-200MA dip-hold setup (Rule #65 honesty fix from review).
    close, high = _synthetic_deep()
    row = dva.build_row("RELIANCE", close, high, None, 0.0, 25000, 0.894)
    assert row is not None and row.get("_vetoed") is None
    assert row["tier"] == "BUY"                      # quality whitelist => actionable
    assert row["validated"] is False                # below 200-DMA => NOT the proven setup
    assert row["conviction_pct"] == 62.0            # conservative unproven anchor, not 89%
    assert row["quality_name"] is True and row["below_200ma"] is True
    assert row["shares_for_fund"] == 312 and row["cost_for_fund"] <= 25000


def test_build_row_validated_when_above_200ma():
    close, high = _synthetic_deep_above_200ma()
    row = dva.build_row("RELIANCE", close, high, None, 0.0, 25000, 0.894)
    assert row is not None
    assert row["above_200ma"] is True and row["validated"] is True
    assert row["conviction_pct"] <= dva.HONEST_CEILING * 100
    assert "above its 200-day average" in row["setup"]


def test_build_row_unaffordable_flags_not_silent():
    # whitelist deep-value name whose single share costs MORE than the fund:
    # must flag high_price + affordable False, not 0sh/Rs0 silent.
    close = np.array([40000.0] * 259 + [30000.0])
    high = close.copy()
    row = dva.build_row("MARUTI", close, high, None, 0.0, 25000, 0.894)
    assert row is not None and row["tier"] == "BUY"
    assert row["shares_for_fund"] == 0
    assert row["affordable"] is False and row["high_price"] is True
    assert row["min_cost_one_share"] == 30000.0


# ----------------------------------------------------------------- review-fix guards
def test_conviction_below_200ma_is_value_bet():
    c = dva.conviction_for("RELIANCE", {"wins": 50, "trades": 50, "win_rate": 100.0},
                           0.894, above_200ma=False)
    assert c["validated"] is False and c["conviction_pct"] == 62.0


def test_conviction_wilson_lb_none_when_no_trades():
    c = dva.conviction_for("RELIANCE", {"wins": 0, "trades": 0}, 0.894, above_200ma=True)
    assert c["wilson_lb"] is None and c["conviction_pct"] == 89.4   # falls back to base rate


def test_assert_honest_allows_uncertain_word():
    # 'uncertain' must NOT trip the 'certain' forbidden token (word-boundary fix)
    dva._assert_honest({"buy_now": [{"conviction_pct": 80, "note": "outcome uncertain"}],
                        "watch": [], "regime": {"note": "regime uncertain hai"}})


def test_build_row_none_for_shallow():
    close = np.array([100.0] * 260)                 # no dip at all
    row = dva.build_row("RELIANCE", close, close.copy(), None, 0.0, 25000, 0.894)
    assert row is None


def test_build_row_none_below_penny_floor():
    close = np.array([40.0] * 259 + [30.0])         # deep dip but penny (<50)
    high = close.copy(); high[100] = 60.0
    row = dva.build_row("SOMECO", close, high, None, 0.0, 25000, 0.894)
    assert row is None


# ----------------------------------------------------------------- backtest sanity
def test_backtest_structure_and_bounds():
    rng = [100 + 10 * np.sin(i / 7.0) for i in range(320)]
    close = np.array(rng, dtype=float)
    r = dva.backtest_dip_hold(close, close.copy())
    assert set(r) >= {"trades", "wins", "win_rate"}
    assert 0 <= r["win_rate"] <= 100 and r["trades"] >= 0


def test_backtest_too_short_returns_zero():
    assert dva.backtest_dip_hold(np.array([100.0] * 50), np.array([100.0] * 50))["trades"] == 0


# ----------------------------------------------------------------- fund readiness
def test_fund_readiness_covers_all():
    buys = [{"symbol": "IOC", "cmp": 144, "shares_for_fund": 173, "cost_for_fund": 24912},
            {"symbol": "ONGC", "cmp": 245, "shares_for_fund": 101, "cost_for_fund": 24745}]
    fr = dva.fund_readiness(buys, 25000)
    assert fr["opportunities"] == 2
    assert fr["one_each_total"] == 389           # 144 + 245
    assert fr["covers_all"] is True and fr["topup_suggested"] == 0.0
    assert fr["top_pick"] == "IOC"


def test_fund_readiness_topup_needed():
    buys = [{"symbol": "MARUTI", "cmp": 13474, "shares_for_fund": 1, "cost_for_fund": 13474},
            {"symbol": "PAGEIND", "cmp": 40000, "shares_for_fund": 0, "cost_for_fund": 0}]
    fr = dva.fund_readiness(buys, 25000)
    assert fr["covers_all"] is False            # 13474 + 40000 > 25000
    assert fr["topup_suggested"] == round(53474 - 25000, 2)


def test_fund_readiness_empty():
    fr = dva.fund_readiness([], 25000)
    assert fr["opportunities"] == 0 and fr["covers_all"] is True
    assert "no stock on the list matches" in fr["note"].lower()


def test_regime_readiness_structure():
    r = dva.regime_readiness()
    assert set(r) >= {"regime", "keep_ready", "note"}
    assert isinstance(r["note"], str) and r["note"]


# ----------------------------------------------------------------- row extras
def test_build_row_has_checks_and_fund_use():
    close, high = _synthetic_deep()
    row = dva.build_row("RELIANCE", close, high, None, 0.0, 25000, 0.894)
    assert isinstance(row["checks"], list) and len(row["checks"]) == 6
    assert 0 < row["fund_use_pct"] <= 100
    assert row["high_price"] is False           # 312 shares of an Rs 80 stock


def test_build_row_high_price_flag():
    close = np.array([16000.0] * 259 + [13000.0])
    high = close.copy(); high[100] = 20000.0
    row = dva.build_row("MARUTI", close, high, None, 0.0, 25000, 0.894)
    assert row is not None and row["tier"] == "BUY"
    assert row["shares_for_fund"] == 1 and row["high_price"] is True


# ----------------------------------------------------------------- accumulation window
def test_accumulation_favorable_in_weak_market():
    """Correction / below-200MA + not-rich valuation = FAVORABLE, keep 100% ready."""
    aw = dva.accumulation_verdict(
        {"regime": "CORRECTION", "above_200ma": False},
        {"pe": 20.7, "reading": {"zone": "Fair", "percentile": 27.1}},
        {}, 25000)
    assert aw["verdict"] == "FAVORABLE" and aw["keep_ready_pct"] == 100
    assert aw["fund_keep_ready"] == 25000
    assert "calendar" in aw["calendar_truth"].lower()        # always states no-date truth


def test_accumulation_cautious_when_rich_and_strong():
    aw = dva.accumulation_verdict(
        {"regime": "BULL", "above_200ma": True},
        {"pe": 26.0, "reading": {"zone": "Rich", "percentile": 82.0}},
        {}, 25000)
    assert aw["verdict"] == "CAUTIOUS" and aw["keep_ready_pct"] == 60


def test_accumulation_neutral_mixed():
    aw = dva.accumulation_verdict(
        {"regime": "BULL", "above_200ma": True},
        {"pe": 22.3, "reading": {"zone": "Fair", "percentile": 50.0}},
        {}, 25000)
    assert aw["verdict"] == "NEUTRAL" and aw["keep_ready_pct"] == 80


def test_accumulation_passes_honesty_guard():
    aw = dva.accumulation_verdict({"regime": "CORRECTION", "above_200ma": False},
                                  {"reading": {"zone": "Cheap", "percentile": 20.0}}, {}, 25000)
    dva._assert_honest({"accumulation_window": aw, "buy_now": [], "watch": []})
