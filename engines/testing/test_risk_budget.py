"""
Network-free tests for B2 risk-budget calibration. Central pre-registered assertion: the crash
playbook contains NO market-timing clause. Plus: DD math, annual-max-dd, episode+recovery detection,
sleeve-weighted curve, band ordering (magnitudes), and every playbook clause is cited.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from engines.research import risk_budget_policy as B2


def test_drawdown_series():
    dd = B2.drawdown_series(np.array([100.0, 110, 88, 120]))
    assert abs(dd[0]) < 1e-9 and abs(dd[2] - (-0.2)) < 1e-9      # 88/110 - 1 = -0.20
    assert abs(dd[3]) < 1e-9                                     # new high -> 0


def test_annual_max_dd_intra_year():
    vals = np.array([100.0] * 30 + [80.0] + [100.0] * 30)       # 2010 has a -20% dip
    dates = [f"2010-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(len(vals))]
    a = B2.annual_max_dd(vals, dates)
    assert a["2010"] <= -19.0


def test_episode_and_recovery():
    # peak 100 -> trough 70 (-30%) -> back above 100 (recovered)
    vals = np.array([100.0] * 21 + list(np.linspace(100, 70, 42)) + list(np.linspace(70, 105, 63)))
    dates = [f"20{10 + i // 252:02d}-{1 + (i // 21) % 12:02d}-01" for i in range(len(vals))]
    eps = B2.episodes(vals, dates, threshold=-0.20)
    assert len(eps) >= 1
    e = min(eps, key=lambda x: x["trough_dd_pct"])
    assert e["trough_dd_pct"] <= -25.0 and e["recovery_date"] is not None


def test_sleeve_weighted_curve():
    d = ["2020-01-01", "2020-01-02", "2020-01-03"]
    dates, port = B2.sleeve_weighted_curve(d, [100, 110, 121], d, [100, 100, 100])
    # 0.75 index (+10%/+10%) + 0.25 global (flat) -> +7.5%/day-ish; ends > 1
    assert dates == d and port[-1] > port[0]


def test_bands_magnitudes_ordered():
    ann = {"a": -5.0, "b": -10.0, "c": -20.0, "d": -50.0}
    mags = [abs(v) for v in ann.values()]
    p50, p90, p95 = B2._pctile(mags, 50), B2._pctile(mags, 90), B2._pctile(mags, 95)
    assert p50 <= p90 <= p95                                     # deeper as percentile rises


def test_crash_playbook_has_NO_market_timing():
    pb = B2.crash_playbook()
    assert B2.timing_violations(pb) == []                        # THE required assertion
    # sanity: a timing prescription WOULD be caught
    bad = {"clauses": [{"action": "reduce equity and raise cash at -20%"}]}
    assert B2.timing_violations(bad)


def test_every_playbook_clause_cited():
    pb = B2.crash_playbook()
    for c in pb["clauses"]:
        assert c.get("cite"), "a playbook clause is un-cited (Rule #65)"
    assert pb["cite_what_would_justify"]
    assert pb["response_is_identical_at_all_depths"] == ["-20%", "-30%", "-40%"]   # identical response


def test_build_runs():
    out = B2.build(write=False)                                  # empty research.db in CI -> error dict, no crash
    assert isinstance(out, dict) and ("error" in out or out.get("policy_id") == "B2")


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
