"""Regression guards for shared/dividend_source.py — the ONE Rule#66-correct dividend logic used by
BOTH the canonical roadmap and the holdings verifier. These pin the two real bugs found 2026-07-11
so they can NEVER silently return:
  (1) split-basis mixing (yfinance dividends are RAW) -> must split-adjust to current basis;
  (2) rigid trailing-365d window edge-loss -> must also compute a full-cycle recurring figure."""
from datetime import datetime

from shared.dividend_source import compute_dividend, cumulative_split_after, split_adjusted_events


def test_split_adjustment_current_basis():
    # HDFCBANK-type: pre-split Rs2.5 (ex 2025-07-25) + post-split Rs13.0 (ex 2026-06-19),
    # 1:2 split on 2025-08-26. On the CURRENT basis the Rs2.5 becomes Rs1.25 -> TTM = 14.25 (not 15.5).
    div = [(datetime(2025, 7, 25), 2.5), (datetime(2026, 6, 19), 13.0)]
    sp = [(datetime(2025, 8, 26), 2.0)]
    r = compute_dividend(div, sp, asof=datetime(2026, 7, 11))
    assert abs(r["ttm_per_share"] - 14.25) < 1e-6, r
    # the raw (unadjusted) sum would have been 15.5 -> guard against regressing to that
    assert r["ttm_per_share"] < 15.0


def test_cumulative_split_after():
    sp = [(datetime(2025, 8, 26), 2.0)]
    assert cumulative_split_after(datetime(2025, 7, 1), sp) == 2.0   # split is AFTER -> restated
    assert cumulative_split_after(datetime(2026, 1, 1), sp) == 1.0   # split is BEFORE -> no change


def test_no_split_is_identity():
    div = [(datetime(2025, 9, 4), 3.35), (datetime(2025, 11, 7), 2.75), (datetime(2026, 2, 6), 2.75)]
    r = compute_dividend(div, [], asof=datetime(2026, 7, 11))
    assert abs(r["ttm_per_share"] - 8.85) < 1e-6            # NTPC-like, no split, exact sum


def test_special_dividend_flagged():
    div = [(datetime(2025, 8, 1), 2.0), (datetime(2025, 11, 1), 2.0),
           (datetime(2026, 2, 1), 2.0), (datetime(2026, 5, 1), 20.0)]   # one 10x outlier
    r = compute_dividend(div, [], asof=datetime(2026, 7, 11))
    assert r["special_flag"] is True


def test_window_divergence_surfaced_for_missed_interim():
    # A semi-annual where the trailing-365d window misses an interim just outside it
    # -> ttm < recurring, and divergence is surfaced (not silently under-counted).
    div = [(datetime(2025, 6, 20), 14.0), (datetime(2025, 12, 20), 16.0)]  # interim just before asof-365
    r = compute_dividend(div, [], asof=datetime(2026, 7, 11))
    # trailing 365d (2025-07-11..2026-07-11) catches only the Dec Rs16; full cycle catches both
    assert r["ttm_per_share"] <= r["recurring_per_share"]
    assert r["divergence_pct"] > 0


def test_empty_is_zero():
    r = compute_dividend([], [])
    assert r["ttm_per_share"] == 0.0 and r["recurring_per_share"] == 0.0 and r["last_ex"] is None


def test_split_adjusted_events_sorted_and_restated():
    div = [(datetime(2026, 6, 19), 13.0), (datetime(2025, 7, 25), 2.5)]   # out of order
    ev = split_adjusted_events(div, [(datetime(2025, 8, 26), 2.0)])
    assert ev[0][0] < ev[1][0]                              # sorted ascending
    assert abs(ev[0][1] - 1.25) < 1e-6                      # pre-split restated to current basis
