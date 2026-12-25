"""
Network-free tests for P1.2 PEAD/SUE (engines/research/pead_test.py) — pure signal math + the
harness event wiring on SYNTHETIC data (mechanism only, NEVER a market result). The live build()
(bhavcopy + yfinance EPS + NSE cross-check) is run out-of-band; these guard the logic CI can check.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import pead_test as P12
from engines.research.edge_harness import prereg_hash, _explicit_counts
import numpy as np


def test_prereg_intact_and_hash():
    pr = P12._prereg()
    art_hash = prereg_hash(pr)
    assert pr["family_size"] == 3 and pr["variants_holding_sessions"] == [45, 60, 90]
    assert art_hash == prereg_hash(P12._prereg())          # deterministic


def test_compute_sue_needs_history_and_scales_by_stdev():
    # 16 quarters with varying YoY diffs so stdev>0; a big jump -> large positive SUE
    eps = [10, 11, 10, 12, 11, 13, 11, 14, 12, 15, 12, 16, 25, 17, 13, 18]
    pairs = [((date(2016, 1, 1) + timedelta(days=90 * i)).isoformat(), e) for i, e in enumerate(eps)]
    sue = P12.compute_sue(pairs)
    assert len(sue) >= 1                                    # needs >=12 quarters -> a few points
    # the quarter where eps jumps to 25 (index 12) should carry a clearly positive SUE
    jump_date = pairs[12][0]
    sj = dict(sue).get(jump_date)
    assert sj is not None and sj > 1.0


def test_compute_sue_too_short_returns_empty():
    pairs = [((date(2020, 1, 1) + timedelta(days=90 * i)).isoformat(), 10 + i) for i in range(8)]
    assert P12.compute_sue(pairs) == []                    # <12 quarters -> nothing


def test_top_quintile_cross_sectional():
    # one calendar quarter, 10 stocks; only the top ~20% by SUE are selected
    sbs = {f"S{i}": [("2022-05-10", float(i))] for i in range(10)}   # SUE 0..9
    ev = P12.top_quintile_events(sbs, min_cohort=5, q=0.80)
    picked = sorted(e["symbol"] for e in ev)
    assert "S9" in picked and "S8" in picked                # top quintile
    assert "S0" not in picked and "S3" not in picked        # bottom excluded
    # thin cohort (<5) -> skipped
    assert P12.top_quintile_events({"A": [("2022-05-10", 5.0)]}, min_cohort=5) == []


def test_entry_strictly_after_announcement_lookahead():
    dates = [(date(2021, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(300)]
    panel = {"X": {"dates": dates, "close": [100.0] * 300, "high": [101.0] * 300}}
    events = [{"symbol": "X", "announce_date": dates[100 + i * 10], "sue": 2.0} for i in range(10)]
    entries, audit = P12.events_to_entries(events, panel)
    assert len(audit) == 10
    for a in audit:
        assert a["entry_after"] is True and a["entry_date"] > a["announce_date"]


def _panel(n=600, drift=0.0006):
    dates = [(date(2020, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]
    close = [100.0 * (1 + drift) ** i for i in range(n)]
    high = [c * 1.01 for c in close]
    return {"dates": dates, "close": close, "high": high}


def test_backtest_runs_through_harness_and_controls_run():
    pA, pB = _panel(600), _panel(600)
    panel = {"A": pA, "B": pB}
    # events past the 200-session warmup, spread across validate+holdout
    ev = [{"symbol": "A", "announce_date": pA["dates"][i], "sue": 3.0} for i in (250, 350, 470)]
    ev += [{"symbol": "B", "announce_date": pB["dates"][i], "sue": 3.0} for i in (300, 480)]
    r = P12.backtest(ev, panel, holding=45)
    assert r["holding"] == 45
    net = r["net"]
    assert "holdout" in net and net["holdout"]["strategy"] is not None
    ran_s = ran_r = False
    for sp in ("train", "validate", "holdout"):
        w = net.get(sp, {})
        assert "buyhold" in w
        if w.get("strategy", {}).get("n", 0) > 0:
            ran_s = True
        if w.get("random", {}).get("n", 0) > 0:
            ran_r = True
    assert ran_s and ran_r                                  # both controls executed via the harness


def test_random_control_count_matched_by_construction():
    pA = _panel(600)
    panel = {"A": pA}
    ev = [{"symbol": "A", "announce_date": pA["dates"][i], "sue": 3.0} for i in (250, 350, 470)]
    entries, _ = P12.events_to_entries(ev, panel)
    arrays = {"A": {"c": np.asarray(pA["close"], float), "hi": np.asarray(pA["high"], float)}}
    tgt = sum(sum(_explicit_counts(arrays, entries, lo, hi).values())
              for lo, hi in ((0.0, 0.5), (0.5, 0.75), (0.75, 1.0)))
    assert tgt == 3                                          # all 3 in-range events matched by random


def test_equity_stats_produces_maxdd_and_cagr():
    pA = _panel(600, drift=0.001)
    entries = {"A": [250, 300, 350, 400, 450, 500]}
    st = P12._equity_stats(entries, {"A": pA}, holding=45, cost=P12.COST, tax=P12.TAX)
    assert st["n"] == 6 and st["cagr_pct"] is not None and st["maxdd_pct"] is not None
    assert st["maxdd_pct"] <= 0.0                            # drawdown is negative-or-zero


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
