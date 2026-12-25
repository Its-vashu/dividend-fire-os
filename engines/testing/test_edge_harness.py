"""
Network-free tests for the P0.2 edge-test harness + research DB. Uses a deterministic SYNTHETIC
price panel + a temp SQLite DB (no yfinance). Proves the machine's guarantees: walk-forward splits,
BOTH controls always run, matched random count, pre-registration lock + post-hoc-edit invalidation,
survivorship-bounds mode, cost/tax application, FDR note, and seed-determinism.
"""
import os
import sys
import math
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np
from shared import research_db as rdb
from engines.research import edge_harness as H


# ----------------------------------------------------------------- synthetic data
def _panel(n=600, seed=1):
    """Deterministic uptrend with ~5% oscillations -> produces dip entries (below 0.95x20d high,
    above 200MA) whose +3% targets get hit on the rebound. Same series for a few symbols."""
    t = np.arange(n)
    trend = 100.0 * (1.001 ** t)
    close = trend * (1 + 0.05 * np.sin(t / 9.0))
    high = close * 1.02
    return {f"SYM{k}": {"close": (close * (1 + 0.001 * k)).tolist(),
                        "high": (high * (1 + 0.001 * k)).tolist()} for k in range(4)}


def _uptrend_levels(n=240, seed=2):
    t = np.arange(n)
    return (100.0 * (1.008 ** t) * (1 + 0.02 * np.sin(t / 6.0))).tolist()


def _prereg_dip():
    return {"stated_before_run": True, "hypothesis": "random vs dip on holdout",
            "criteria": [{"desc": "random win >= dip win", "left": "holdout.random.win_rate_pct",
                          "op": ">=", "right": "holdout.strategy.win_rate_pct"}]}


# ----------------------------------------------------------------- research DB
def test_db_schema_gaps_and_panel():
    with tempfile.TemporaryDirectory() as d:
        con = rdb.connect(os.path.join(d, "r.db"))
        rdb.seed_unknown_gaps(con)
        gaps = {g["table_name"]: g["status"] for g in rdb.list_gaps(con)}
        for dom in rdb.DOMAINS:
            assert gaps.get(dom) == "MISSING"                     # nothing silently "clean"
        rdb.upsert_bhavcopy(con, [("2020-01-01", "AAA", 1, 2, 0.5, 1.5, 100, None, "t"),
                                  ("2020-01-02", "AAA", 1.5, 2.5, 1, 2.0, 120, None, "t")])
        panel = rdb.get_price_panel(con, symbols=["AAA"])
        assert panel["AAA"]["close"] == [1.5, 2.0] and panel["AAA"]["high"] == [2.0, 2.5]
        assert rdb.table_counts(con)["bhavcopy"] == 2
        con.close()


def test_constituents_and_survivorship_flag():
    with tempfile.TemporaryDirectory() as d:
        con = rdb.connect(os.path.join(d, "r.db"))
        assert rdb.has_pit_constituents(con) is False           # empty -> bounds mode required
        # a CURRENT-ONLY snapshot (to_date NULL) is survivor-biased and must NOT count as PIT
        rdb.upsert_constituent(con, "NIFTY50", "RELIANCE", "2010-01-01", None, "current_snapshot")
        assert rdb.has_pit_constituents(con) is False
        assert "RELIANCE" in rdb.constituents_asof(con, "NIFTY50", "2015-06-01")
        assert rdb.constituents_asof(con, "NIFTY50", "2009-01-01") == []   # before membership
        # a DROPPED name (to_date set) IS evidence of point-in-time history
        rdb.upsert_constituent(con, "NIFTY50", "OLDNAME", "2010-01-01", "2018-03-31", "history")
        assert rdb.has_pit_constituents(con) is True
        assert "OLDNAME" in rdb.constituents_asof(con, "NIFTY50", "2015-06-01")
        assert "OLDNAME" not in rdb.constituents_asof(con, "NIFTY50", "2020-01-01")  # after exit
        con.close()


# ----------------------------------------------------------------- pre-registration
def test_run_test_refuses_without_prereg():
    spec = H.define_test("x", universe=["SYM0"], entry_rule=H.dip_entry)
    for bad in ({}, {"stated_before_run": False, "criteria": [{}]}, {"stated_before_run": True, "criteria": []}):
        try:
            H.run_test(spec, bad, panel=_panel(), write=False)
            assert False, "should have refused"
        except ValueError:
            pass


def test_prereg_hash_locks_and_posthoc_edit_invalidates():
    spec = H.define_test("dip", universe=list(_panel().keys()), entry_rule=H.dip_entry)
    art = H.run_test(spec, _prereg_dip(), panel=_panel(), write=False)
    assert H.verify_prereg(art) is True
    assert art["prereg_locked_at"] <= art["computed_at"]         # locked BEFORE computed
    art["prereg"]["criteria"][0]["op"] = "<"                     # post-hoc tamper
    assert H.verify_prereg(art) is False                         # hash no longer matches


# ----------------------------------------------------------------- trade mode + controls
def test_trade_walkforward_and_both_controls_run():
    spec = H.define_test("dip", universe=list(_panel().keys()), entry_rule=H.dip_entry,
                         exit_rule={"target_pct": 3.0}, holding=120)
    art = H.run_test(spec, _prereg_dip(), panel=_panel(), family_size=3, write=False)
    for split in ("train", "validate", "holdout"):
        assert split in art["walk_forward"]
        conds = art["walk_forward"][split]
        assert "strategy" in conds and "random" in conds and "buyhold" in conds   # controls ALWAYS
    h = art["walk_forward"]["holdout"]
    assert h["strategy"]["n"] > 0
    # random control is matched to the strategy trade count
    assert h["random"]["n"] == h["strategy"]["n"]
    assert art["multiple_testing"]["family_size"] == 3
    assert art["survivorship"]["mode"] == "BOUNDS"              # no PIT constituents injected
    assert "OVERSTATES" in art["survivorship"]["bias_direction"]


def test_matched_random_count_exact():
    panel = _panel()
    arrays = {s: {"c": np.asarray(d["close"], float), "hi": np.asarray(d["high"], float)}
              for s, d in panel.items()}
    counts = H._strategy_counts(arrays, H.dip_entry, 3.0, 120, 0.66, None, 0.75, 1.0)
    strat = H._run_trades(arrays, H.dip_entry, 3.0, 120, 0.66, None, 0.75, 1.0)
    rnd = H._run_trades(arrays, H.dip_entry, 3.0, 120, 0.66, None, 0.75, 1.0,
                        random_counts=counts, seed=7)
    assert strat["n"] == sum(counts.values()) == rnd["n"]


def test_determinism_same_seed():
    spec = H.define_test("dip", universe=list(_panel().keys()), entry_rule=H.dip_entry)
    a = H.run_test(spec, _prereg_dip(), panel=_panel(), seed=42, write=False)
    b = H.run_test(spec, _prereg_dip(), panel=_panel(), seed=42, write=False)
    assert a["walk_forward"]["holdout"]["random"] == b["walk_forward"]["holdout"]["random"]


# ----------------------------------------------------------------- timing mode
def test_timing_mode_buyhold_control():
    spec = H.define_test("mom", universe="IDX", mode="timing", signal=H.mom12_signal)
    prereg = {"stated_before_run": True, "hypothesis": "timing vs buy-hold",
              "criteria": [{"desc": "timing <= buy-hold on an uptrend",
                            "left": "holdout.strategy.cagr_pct", "op": "<=", "right": "holdout.buyhold.cagr_pct"}]}
    art = H.run_test(spec, prereg, index_levels=_uptrend_levels(), splits=(0.0, 0.0, 1.0), write=False)
    h = art["walk_forward"]["holdout"]
    assert h["strategy"]["cagr_pct"] is not None and h["buyhold"]["cagr_pct"] is not None
    # on a pure uptrend, always-in buy-hold cannot be beaten by an in/out rule
    assert h["strategy"]["cagr_pct"] <= h["buyhold"]["cagr_pct"] + 1e-6


# ----------------------------------------------------------------- cost/tax + stats
def test_tax_reduces_positive_net_only():
    tax = {"stcg_pct": 20.0, "ltcg_pct": 12.5, "ltcg_days": 365}
    assert abs(H._apply_tax(10.0, 30, tax) - 8.0) < 1e-9        # short-term 20%
    assert abs(H._apply_tax(10.0, 400, tax) - 8.75) < 1e-9      # long-term 12.5%
    assert H._apply_tax(-5.0, 30, tax) == -5.0                  # losses untaxed
    assert H._apply_tax(10.0, 30, None) == 10.0                 # no tax -> unchanged


def test_stats_helpers():
    lo, hi = H.wilson_ci(90, 100)
    assert 0 <= lo < 90 < hi <= 100
    z, p = H.prop_z(97, 100, 90, 100)
    assert z is not None and 0 <= p <= 1
    note = H.bh_note(5)
    assert note["family_size"] == 5 and note["procedure"] == "Benjamini-Hochberg"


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


# ----------------------------------------------------------------- 0.5a finite drawdown / 0.5b exact random-control count
def _ts(n):
    import datetime as _d
    return [(_d.date(2020, 1, 1) + _d.timedelta(days=i)).isoformat() for i in range(n)]


def test_slot_portfolio_dd_is_finite_never_minus_100():
    # a steadily DECLINING series -> every trade loses; sequential full-capital compounding would
    # cascade toward -100%. The slot sim must bound DD (each bet <= 1/N_slots).
    dates = _ts(400)
    close = [100.0 * (0.999 ** i) for i in range(400)]
    panel = {"A": {"close": close, "dates": dates}}
    entries = {"A": list(range(210, 360, 3))}
    st = H.slot_portfolio_stats(entries, panel, holding=21, cost=0.66, tax={"stcg_pct": 20.0}, n_slots=20)
    assert st["maxdd_pct"] is not None and st["maxdd_pct"] > -100.0     # FINITE, not the -100 artifact
    assert st["peak_concurrent"] <= st["n_slots"]                       # slot cap respected
    assert st["n_taken"] <= st["n_trades"]


def test_event_random_control_exact_count_match():
    # feasible-window contract (0.5b): every reported split has strat n == random n EXACTLY.
    dates = _ts(700)
    close = [100.0 * (1.0004 ** i) for i in range(700)]
    panel = {"A": {"close": close, "high": [c * 1.01 for c in close]},
             "B": {"close": close, "high": [c * 1.01 for c in close]}}
    entries = {"A": [260, 360, 470, 560], "B": [300, 500]}   # all feasible (well before end - holding)
    prereg = {"stated_before_run": True, "criteria": [{"desc": "x", "left": "a", "op": ">", "right": 0}]}
    out = H.run_test(H.define_test("evt", ["A", "B"], entry_rule=None, exit_rule={"target_pct": 99999.0},
                                   holding=21, mode="trade"), prereg, panel=panel,
                     event_entries=entries, write=False)
    for sp in ("train", "validate", "holdout"):
        w = out["walk_forward"][sp]
        assert w["strategy"]["n"] == w["random"]["n"], f"{sp}: {w['strategy']['n']} != {w['random']['n']}"
