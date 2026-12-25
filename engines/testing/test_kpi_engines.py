"""
Behavioral tests for the KPI engines' PURE money-math (Backlog Item: T5).

Follows the repo's established engine-test pattern: test the deterministic pure functions
(network-free), NOT the full build() orchestration (which hits yfinance). Covers:
  - dividend_safety.payout_ratio          (sustainability ratio)
  - dividend_safety.dividend_history_stats (years-paid + CUT detection + CAGR — capital-preservation)
  - position_engine.decide                 (the per-holding verdict precedence: EXIT>REPLACE>TRIM>ADD>WATCH>HOLD)
"""
import os
import sys
from datetime import date

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.analysis import dividend_safety as ds
from engines.position import position_engine as pe


# ----------------------------------------------------------------- payout_ratio
def test_payout_ratio_basic():
    assert ds.payout_ratio(10, 40) == 0.25
    assert ds.payout_ratio(30, 40) == 0.75


def test_payout_ratio_unusable():
    assert ds.payout_ratio(10, 0) is None       # EPS<=0 -> no clean ratio
    assert ds.payout_ratio(10, -5) is None
    assert ds.payout_ratio(None, 40) is None
    assert ds.payout_ratio(10, None) is None


# ----------------------------------------------------------------- dividend_history_stats
def test_history_empty_is_all_none():
    assert ds.dividend_history_stats([]) == {
        "years_paid": None, "cut_in_last_2y": None, "cagr_5y_pct": None}


def test_history_rising_no_cut():
    today = date(2026, 6, 1)
    hist = [(date(2021, 3, 1), 5.0), (date(2022, 3, 1), 6.0), (date(2023, 3, 1), 7.0),
            (date(2024, 3, 1), 8.0), (date(2025, 3, 1), 9.0)]
    s = ds.dividend_history_stats(hist, today=today)
    assert s["years_paid"] == 5
    assert s["cut_in_last_2y"] is False
    assert s["cagr_5y_pct"] is not None and s["cagr_5y_pct"] > 0


def test_history_detects_material_cut():
    today = date(2026, 6, 1)
    hist = [(date(2023, 3, 1), 10.0), (date(2024, 3, 1), 10.0), (date(2025, 3, 1), 4.0)]  # -60%
    assert ds.dividend_history_stats(hist, today=today)["cut_in_last_2y"] is True


def test_history_tiny_wobble_is_not_a_cut():
    today = date(2026, 6, 1)
    hist = [(date(2023, 3, 1), 10.0), (date(2024, 3, 1), 10.0), (date(2025, 3, 1), 9.8)]  # -2% noise
    assert ds.dividend_history_stats(hist, today=today)["cut_in_last_2y"] is False


# ----------------------------------------------------------------- position_engine.decide
def test_decide_hold_is_default(monkeypatch):
    monkeypatch.setattr(pe.xf, "evaluate", lambda ctx, disabled=None: [])
    out = pe.decide({"symbol": "ABC", "dividend_label": "SAFE"})
    assert out["verdict"] == "HOLD"
    assert out["signal_influenced"] is False


def test_decide_add_when_deploy_eligible_and_safe(monkeypatch):
    monkeypatch.setattr(pe.xf, "evaluate", lambda ctx, disabled=None: [])
    out = pe.decide({"symbol": "ABC", "dividend_label": "SAFE",
                     "deploy_eligible": True, "verify_verdict": "BUY"})
    assert out["verdict"] == "ADD"
    assert out["paper_only"] is True            # Rule #57: ADD stays paper-gated
    assert out["signal_influenced"] is True


def test_decide_avoid_blocks_add(monkeypatch):
    monkeypatch.setattr(pe.xf, "evaluate", lambda ctx, disabled=None: [])
    out = pe.decide({"symbol": "ABC", "dividend_label": "SAFE",
                     "deploy_eligible": True, "verify_verdict": "AVOID"})
    assert out["verdict"] == "HOLD"             # AVOID verdict blocks the ADD island


def test_decide_exit_overrides_add(monkeypatch):
    monkeypatch.setattr(pe.xf, "evaluate",
                        lambda ctx, disabled=None: [{"code": "EXIT", "reason": "thesis broke", "rule": "thesis"}])
    out = pe.decide({"symbol": "ABC", "dividend_label": "SAFE", "deploy_eligible": True})
    assert out["verdict"] == "EXIT"             # preservation precedence over ADD


def test_decide_trim_sets_ex_date_caveat(monkeypatch):
    monkeypatch.setattr(pe.xf, "evaluate",
                        lambda ctx, disabled=None: [{"code": "TRIM", "reason": "overweight", "rule": "concentration"}])
    out = pe.decide({"symbol": "ABC", "dividend_label": "SAFE", "ex_date_days": 3})
    assert out["verdict"] == "TRIM"
    assert out["ex_date_caveat"] is not None    # warns not to sell before the record date
