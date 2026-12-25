"""
Network-free tests for P1.3 delivery/volume microstructure (engines/research/delivery_micro_test.py):
prereg integrity, the coverage-gate math on an in-memory DB, the two signal definitions + PIT
lookahead-safe entry on a synthetic panel, non-overlap dedup, and the harness event wiring. Mechanism
only (SYNTHETIC) — never a market result.
"""
import os
import sys
import sqlite3

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
import pandas as pd
from engines.research import delivery_micro_test as P13
from engines.research.edge_harness import prereg_hash, _explicit_counts


def test_prereg_intact_hash_and_fdr():
    pr = P13._prereg()
    assert pr["family_size"] == 4 and pr["holdings_sessions"] == [21, 63] and pr["z_threshold"] == 2.0
    assert prereg_hash(pr) == prereg_hash(P13._prereg())


def _mkdb(n_syms_with_deliv, days=300, with_null_syms=0):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE bhavcopy(date TEXT,symbol TEXT,open REAL,high REAL,low REAL,close REAL,"
                "volume REAL,delivery_pct REAL,source TEXT,PRIMARY KEY(date,symbol))")
    rows = []
    for s in range(n_syms_with_deliv):
        for d in range(days):
            rows.append((f"20{16+d//250:02d}-{1+d%12:02d}-{1+d%27:02d}", f"S{s}", 1, 1, 1, 100.0,
                         1000.0, 42.0, "nse_bhavcopy"))
    for s in range(with_null_syms):
        for d in range(days):
            rows.append((f"20{16+d//250:02d}-{1+d%12:02d}-{1+d%27:02d}", f"N{s}", 1, 1, 1, 100.0,
                         1000.0, None, "nse_bhavcopy"))
    # unique (date,symbol): make dates unique per row via index
    rows = [(f"{r[0]}-{i}", *r[1:]) for i, r in enumerate(rows)]
    con.executemany("INSERT INTO bhavcopy VALUES(?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    return con


def test_coverage_gate_pass_and_fail():
    con = _mkdb(350, days=300)                       # 350 usable symbols, all delivery present
    cov = P13.coverage_gate(con, since="2015-01-01")
    assert cov["gate_70pct_and_300syms"] is True and cov["usable_symbols"] == 350
    assert cov["overall_coverage_pct"] == 100.0
    con2 = _mkdb(100, days=300, with_null_syms=100)  # only 100 usable syms, 50% coverage
    cov2 = P13.coverage_gate(con2, since="2015-01-01")
    assert cov2["gate_70pct_and_300syms"] is False   # <300 symbols AND <70%
    assert cov2["usable_symbols"] == 100


def _panel(n=220):
    dates = [f"2020-{1+i//25:02d}-{1+i%25:02d}" for i in range(n)]
    dates = sorted(set(dates))[:n] if False else [f"20{20+i//250}-{(i%250):03d}" for i in range(n)]
    # use clean sortable ISO-ish dates
    import datetime as dt
    dates = [(dt.date(2020, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(n)]
    close = [100.0 + 0.1 * i for i in range(n)]        # slowly rising -> up days
    vol = [200000.0] * n                                # turnover 100*200000 = 2e7 > 1 Cr
    deliv = [40.0 + (i % 3) for i in range(n)]          # ~40 baseline
    deliv[150] = 75.0                                   # delivery spike on an up day -> Signal A
    vol[160] = 4_000_000.0                              # volume spike -> Signal B (deliv[160]~41>median)
    return pd.DataFrame({"date": dates, "close": close, "high": [c * 1.01 for c in close],
                         "volume": vol, "deliv": deliv})


def test_signal_A_and_B_fire_and_entry_is_next_session():
    panel = {"X": _panel(220)}
    evA, evB, funnel, entA, entB = P13.compute_events(panel)
    # Signal A fires at the delivery spike (t=150) -> entry at 151
    a = [e for e in evA if e["symbol"] == "X"]
    assert any(e["entry_idx"] == 151 for e in a)
    assert all(e["entry_date"] > e["signal_date"] for e in evA + evB)   # lookahead-safe
    # Signal B fires at the volume spike (t=160), high-delivery arm -> entry 161
    b = [e for e in evB if e["symbol"] == "X"]
    assert any(e["entry_idx"] == 161 for e in b)
    assert funnel["A"]["valid_entry"] >= 1 and funnel["B"]["valid_entry"] >= 1


def test_low_delivery_arm_excluded():
    # a volume spike on a LOW-delivery day must go to the low arm (not longed)
    df = _panel(220)
    df.loc[170, "volume"] = 4_000_000.0
    df.loc[170, "deliv"] = 5.0                          # well below the ~40 median -> low arm
    evA, evB, funnel, entA, entB = P13.compute_events({"X": df})
    assert not any(e["entry_idx"] == 171 for e in evB)  # low-delivery spike NOT longed
    assert funnel["B"]["low_delivery_arm"] >= 1


def test_dedup_nonoverlap():
    ent = {"X": [10, 15, 40, 45, 200]}
    out, n = P13.dedup_nonoverlap(ent, gap=21)
    assert out["X"] == [10, 40, 200] and n == 3        # 15 & 45 dropped (within 21 of prior)


def test_backtest_through_harness_count_matched():
    dates = [f"20{20+i//250}-x" for i in range(600)]
    import datetime as dt
    dates = [(dt.date(2020, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(600)]
    close = [100.0 * (1.0005) ** i for i in range(600)]
    pch = {"A": {"close": close, "high": [c * 1.01 for c in close], "dates": dates}}
    entries = {"A": [250, 350, 470]}
    r = P13.backtest(entries, pch, holding=21)
    assert "holdout" in r["net"] and "buyhold" in r["net"]["holdout"]
    arrays = {"A": {"c": np.asarray(close, float), "hi": np.asarray([c * 1.01 for c in close], float)}}
    tgt = sum(sum(_explicit_counts(arrays, entries, lo, hi).values())
              for lo, hi in ((0.0, 0.5), (0.5, 0.75), (0.75, 1.0)))
    assert tgt == 3                                     # random control matched to the 3 in-range events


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
