"""
Network-free tests for P1.4 FII/DII flow (engines/research/fii_flow_test.py): prereg integrity, the
data gate (DATA-INCOMPLETE on the real 7-row db, PENDING on a synthetic 8y db), and the F1/F2 signal
MACHINE on SYNTHETIC flows (mechanism only — never a market result).
"""
import os
import sys
import sqlite3

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from engines.research import fii_flow_test as F
from engines.research.edge_harness import prereg_hash


def test_prereg_intact_and_hash():
    pr = F._prereg()
    assert pr["lookbacks"] == [21, 63] and pr["hysteresis"] == 21
    assert "F1_switching" in pr["families"] and "F2_sip_flow_steering" in pr["families"]
    assert prereg_hash(pr) == prereg_hash(F._prereg())


def _db(rows):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE fii_dii(date TEXT PRIMARY KEY, fii_cash_cr REAL, dii_cash_cr REAL, source TEXT)")
    con.executemany("INSERT INTO fii_dii VALUES(?,?,?,?)", rows)
    con.commit()
    return con


def test_gate_data_incomplete_on_sparse_db():
    con = _db([(f"2026-06-{1+i:02d}", 100.0, 50.0, "x") for i in range(7)])
    out = F.build(write=False, con=con)
    assert out["F1_verdict"] == "DATA-INCOMPLETE" and out["F2_verdict"] == "DATA-INCOMPLETE"
    assert out["phase1_flow_data"]["gate_8yr_and_90pct"] is False
    # FII index-timing class must NOT be closed (untested != killed)
    assert "NOT CLOSED" in out["fii_index_timing_class"]


def test_gate_pass_on_synthetic_8year_db():
    rows = []
    for y in range(2015, 2024):
        for d in range(250):
            rows.append((f"{y}-{1+d//30:02d}-{1+d%28:02d}-{d}", 10.0, 5.0, "syn"))
    # unique dates
    rows = [(f"{y}", *r[1:]) for y, r in [(f"{i}", r) for i, r in enumerate(rows)]]
    con = _db(rows)
    out = F.build(write=False, con=con)
    assert out["phase1_flow_data"]["gate_8yr_and_90pct"] is True     # >=8 "years" of rows
    assert out["F1_verdict"] == "PENDING_RUN"                        # reserved path when data present


# ---------------------------------------------------------------- F1 machine (SYNTHETIC)
def test_f1_regime_hysteresis_and_follow_fade():
    # sustained positive then negative flow (hysteresis correctly DELAYS the switch ~21 sessions)
    flow = [50.0] * 90 + [-50.0] * 90
    expo, sw = F.fii_regime(flow, lookback=21, hysteresis=21, follow=True)
    assert expo[70] == 1.0 and expo[-1] == 0.5                       # bullish->1.0 (settled), bearish->0.5
    ef, swf = F.fii_regime(flow, lookback=21, hysteresis=21, follow=False)
    assert ef[70] == 0.5 and ef[-1] == 1.0                           # fade = inverse
    # a brief 5-day flip (< hysteresis, and too short to flip the 21d trailing sum) must NOT switch
    flip = [50.0] * 90 + [-50.0] * 5 + [50.0] * 90
    e2, s2 = F.fii_regime(flip, lookback=21, hysteresis=21, follow=True)
    assert all(x == 1.0 for x in e2[70:])                            # stayed bullish (blip ignored)


def test_f1_equity_finite_maxdd():
    rng = np.random.RandomState(0)
    ir = (rng.normal(0.0003, 0.012, 500)).tolist()
    expo = ([1.0] * 250 + [0.5] * 250)
    st = F.f1_equity(ir, expo, cost=F.COST, tax=F.TAX)
    assert st["maxdd_pct"] is not None and st["maxdd_pct"] > -100.0   # finite
    assert st["n_switches"] >= 1


# ---------------------------------------------------------------- F2 machine (SYNTHETIC, reuse B4)
def test_f2_conserves_cash_and_never_sells():
    n = 60
    ir = [0.01] * n; lr = [0.004] * n
    flow = [50.0] * 30 + [-50.0] * 30
    r = F.f2_program(ir, lr, flow, lookback=21)
    assert abs(r["contributed"] - n * 1.0) < 1e-9                    # total cash == constant SIP
    assert r["leftover_pool"] >= -1e-9                               # no borrowing/selling


def test_f2_bands_map_flow_sign():
    flow = [100.0] * 40 + [-100.0] * 40
    bands = F.fii_bands(flow, lookback=21)
    assert bands[30] == "POS" and bands[-1] == "NEG" and bands[5] == "NEUTRAL"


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
