"""
Network-free tests for P1.5 sector rotation (engines/research/sector_rotation_test.py): prereg
integrity, the coverage gate on an in-memory index_tri, month-start detection, and the rotation
equity (finite DD, top-2 momentum captures a clear winner) on SYNTHETIC sector series.
"""
import os
import sys
import sqlite3
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import sector_rotation_test as R
from engines.research.edge_harness import prereg_hash


def test_prereg_intact_and_hash():
    pr = R._prereg()
    assert pr["lookbacks_sessions"] == [126, 252] and pr["top_n"] == 2 and pr["family_size"] == 2
    assert prereg_hash(pr) == prereg_hash(R._prereg())


def _mkdb(sectors, years):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE index_tri(date TEXT,index_name TEXT,level REAL,is_tri INTEGER,source TEXT,"
                "PRIMARY KEY(date,index_name))")
    rows = []
    d0 = date(2026, 7, 1) - timedelta(days=int(years * 365))
    for s in sectors:
        for i in range(int(years * 250)):
            dt = (d0 + timedelta(days=int(i * 1.46))).isoformat()
            rows.append((dt, s, 100.0 + i * 0.1, 0, "syn"))
    con.executemany("INSERT OR REPLACE INTO index_tri VALUES(?,?,?,?,?)", rows)
    con.commit()
    return con


def test_coverage_gate_pass_and_fail():
    con = _mkdb(R.SECTORS[:9], years=12)                    # 9 sectors, 12yr -> pass
    cov = R.coverage_gate(con)
    assert cov["gate_8x10"] is True and cov["usable_sectors"] == 9
    con2 = _mkdb(R.SECTORS[:5], years=12)                   # only 5 sectors -> fail
    assert R.coverage_gate(con2)["gate_8x10"] is False


def test_month_starts():
    dates = [(date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(90)]
    ms = R._month_starts(dates)
    assert ms[0] == 0 and len(ms) >= 3                      # Jan, Feb, Mar starts
    assert all(dates[ms[k]][:7] != dates[ms[k] - 1][:7] for k in range(1, len(ms)))


def test_rotation_equity_finite_and_captures_winner():
    n = 900
    common = [(date(2018, 1, 1) + timedelta(days=i)).isoformat() for i in range(n)]
    # WINNER trends up 0.15%/day; others flat-ish
    series = {"WIN": {common[i]: 100.0 * (1.0015 ** i) for i in range(n)},
              "FLAT1": {common[i]: 100.0 + 0.01 * i for i in range(n)},
              "FLAT2": {common[i]: 100.0 - 0.005 * i for i in range(n)}}
    st = R.rotation_equity(series, common, lookback=126, cost=R.COST, tax=R.TAX)
    assert st["maxdd_pct"] is not None and st["maxdd_pct"] > -100.0     # FINITE
    assert st["cagr_pct"] is not None and st["cagr_pct"] > 0            # captured the uptrend
    # random-sector variant runs + finite
    rnd = R.rotation_equity(series, common, 126, R.COST, R.TAX, rng_seed=7)
    assert rnd["maxdd_pct"] is not None and rnd["maxdd_pct"] > -100.0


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
