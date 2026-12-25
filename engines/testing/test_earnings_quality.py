"""Offline tests for the earnings-quality / rot-detector (pure metrics + scorer)."""
from engines.analysis import earnings_quality as eq


# ----------------------------------------------------------------- metrics
def test_cash_conversion():
    assert eq.cash_conversion(80, 100) == 0.8
    assert eq.cash_conversion(40, 100) == 0.4
    assert eq.cash_conversion(50, 0) is None      # PAT<=0 -> no clean ratio
    assert eq.cash_conversion(None, 100) is None


def test_accrual_ratio():
    # PAT 100, OCF 40 -> (100-40)/100 = 0.6 (high accruals = low quality)
    assert eq.accrual_ratio(40, 100) == 0.6
    # OCF > PAT -> negative accruals (cash-backed, high quality)
    assert eq.accrual_ratio(120, 100) == -0.2
    assert eq.accrual_ratio(50, 0) is None


def test_interest_coverage():
    assert eq.interest_coverage(300, 100) == 3.0
    assert eq.interest_coverage(100, 100) == 1.0
    assert eq.interest_coverage(100, 0) is None   # debt-free -> undefined, not infinite
    assert eq.interest_coverage(None, 100) is None


def test_debt_change_pct():
    # newest-first: 150 now vs 100 then = +50%
    assert eq.debt_change_pct([150, 120, 100]) == 50.0
    # de-leveraging
    assert eq.debt_change_pct([80, 90, 100]) == -20.0
    assert eq.debt_change_pct([100]) is None
    assert eq.debt_change_pct([]) is None


# ----------------------------------------------------------------- scorer
def test_score_red_flag_two_concerns():
    # bad cash conversion + negative FCF = 2 concerns -> RED_FLAG
    sc = eq.score_quality(cash_conv=0.3, fcf_positive=False)
    assert sc["label"] == "RED_FLAG"
    assert len(sc["concerns"]) >= 2


def test_score_watch_single_concern():
    sc = eq.score_quality(cash_conv=0.4, fcf_positive=True, icr=5.0)
    assert sc["label"] == "WATCH"
    assert len(sc["concerns"]) == 1


def test_score_clean_two_greens_no_concern():
    sc = eq.score_quality(cash_conv=1.1, fcf_positive=True, icr=8.0, earn_trend="GROWING")
    assert sc["label"] == "CLEAN"
    assert sc["concerns"] == []
    assert len(sc["greens"]) >= 2


def test_score_declining_earnings_is_a_concern():
    sc = eq.score_quality(earn_trend="DECLINING", fcf_positive=False)
    assert "net profit falling" in sc["concerns"]
    assert sc["label"] == "RED_FLAG"


def test_confidence_scales_with_available_metrics():
    # 6/6 metrics present -> 100%; 1/6 -> ~17%
    full = eq.score_quality(cash_conv=1.0, accrual=-0.1, fcf_positive=True,
                            icr=5.0, debt_chg_pct=-5.0, earn_trend="GROWING")
    assert full["confidence_pct"] == 100
    sparse = eq.score_quality(cash_conv=1.0)
    assert sparse["confidence_pct"] == 17


def test_score_empty_is_watch_low_confidence():
    sc = eq.score_quality()
    assert sc["label"] == "WATCH"
    assert sc["confidence_pct"] == 0
    assert sc["concerns"] == [] and sc["greens"] == []
