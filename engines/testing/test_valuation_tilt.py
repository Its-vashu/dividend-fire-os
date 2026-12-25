"""
Network-free tests for B4 valuation-tilt (engines/research/valuation_tilt_test.py).

Two things are guarded:
  1. The HONEST verdict path — in CI (no network) the NSE P/E endpoint is unreachable, so the HARD
     DATA RULE gate must return DATA-INCOMPLETE with the prereg intact and NO fabricated series
     (band_history / walk_forward stay null). A5 is neither confirmed nor refuted (untested).
  2. The flow-steering MECHANISM on SYNTHETIC bands (mechanism validation ONLY — never a market
     result): cash conservation, no-selling, idle accounting, the tilt-helps-when-cheap sanity,
     and the KNOWN Achilles heel (hoarding underperforms DCA in a long expensive/bull regime).
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import valuation_tilt_test as B4
from engines.research.edge_harness import prereg_hash


# ---------------------------------------------------------------- verdict / data-gate (honest)
def test_data_incomplete_in_ci_and_prereg_intact():
    out = B4.build(write=False)
    assert out["verdict"] == "DATA-INCOMPLETE"                 # no honest 20y 2-source P/E series
    assert prereg_hash(out["prereg"]) == out["prereg_hash"]    # prereg not tampered
    assert out["prereg_locked_at"] <= out["computed_at"]       # locked BEFORE compute
    assert out["prereg"]["family_size"] == 2                   # only TILT + MILD (multiple-testing lock)


def test_no_fabricated_series():
    out = B4.build(write=False)
    a = out["data_adequacy"]
    assert a["adequate"] is False
    assert a["requirements"]["two_source_cross_check"]["met"] is False   # structural blocker
    # forbidden to proxy/backfill -> these MUST stay null
    assert out["band_history"] is None
    assert out["walk_forward"] is None
    assert out["cash_idle_stats"] is None


def test_a5_not_confirmed_when_untested():
    out = B4.build(write=False)
    # DATA-INCOMPLETE must NOT claim A5 confirmed and must NOT add do-not-retest (untested != disproven)
    assert out["do_not_retest"] is None
    imp = out["a5_implication"].lower()
    assert "neither confirmed nor refuted" in imp
    assert "untested" in imp


def test_break_and_two_source_are_documented():
    out = B4.build(write=False)
    brk = out["hard_data_rule"]["methodology_break"]
    assert brk["date"] == "2021-03-31" and "CONSOLIDATED" in brk["change"].upper()
    # every source attempt is recorded honestly (incl. the failed independent one)
    srcs = out["data_adequacy"]["evidence"]["attempts"]
    assert any("independent" in s.get("source", "").lower() for s in srcs)


# ---------------------------------------------------------------- mechanism (SYNTHETIC only)
def test_cash_conserved_and_never_sold():
    n = 24
    ir = [0.01] * n
    lr = [0.004] * n
    bands = (["EXPENSIVE"] * 12) + (["CHEAP"] * 12)
    for mult in (B4.TILT_MULT, B4.MILD_MULT, B4.FLAT_MULT):
        r = B4.flow_steer_program(ir, lr, bands, mult)
        assert abs(r["contributed"] - n * 1.0) < 1e-9       # total cash identical to constant SIP
        assert r["leftover_pool"] >= -1e-9                  # pool never negative (no borrowing/selling)


def test_constant_sip_has_no_idle_cash():
    n = 36
    r = B4.flow_steer_program([0.01] * n, [0.004] * n, ["NORMAL"] * n, B4.FLAT_MULT)
    assert r["longest_idle_months"] == 0 and r["months_pool_positive"] == 0
    assert r["leftover_pool"] < 1e-9


def test_tilt_helps_when_cheap_dip_follows_expensive():
    # EXPENSIVE flat (park a pool) -> a CRASH month labelled CHEAP (deploy pool at low price) -> recover
    ir = [0.0] * 6 + [-0.5] + [0.15] * 5
    lr = [0.003] * len(ir)
    bands = ["EXPENSIVE"] * 6 + ["CHEAP"] + ["CHEAP"] * 5
    tilt = B4.flow_steer_program(ir, lr, bands, B4.TILT_MULT)
    base = B4.flow_steer_program(ir, lr, bands, B4.FLAT_MULT)
    assert tilt["terminal"] > base["terminal"]              # buying the dip harder helped (synthetic)
    assert tilt["longest_idle_months"] >= 1                 # cash was parked before the dip


def test_hoarding_hurts_in_long_expensive_bull_the_achilles_heel():
    # a steadily RISING market that stays EXPENSIVE for years: withholding 25%/mo into liquid (~0.5%)
    # instead of equity (~2%) must UNDERPERFORM constant SIP — the documented failure mode.
    n = 60
    ir = [0.02] * n
    lr = [0.005] * n
    bands = ["EXPENSIVE"] * n
    tilt = B4.flow_steer_program(ir, lr, bands, B4.TILT_MULT)
    base = B4.flow_steer_program(ir, lr, bands, B4.FLAT_MULT)
    assert tilt["terminal"] < base["terminal"]             # hoarding lost to DCA
    assert tilt["longest_idle_months"] >= 55               # cash sat idle almost the whole stretch


def test_rolling_pit_band_uses_only_past():
    up = list(range(1, 201))          # monotonically RISING P/E
    b_up = B4.rolling_pit_band(up, lookback=120, min_obs=36)
    assert b_up[10] == "NORMAL"       # < min_obs history -> cannot judge
    assert b_up[-1] == "EXPENSIVE"    # today is the richest in its trailing window
    down = list(range(200, 0, -1))    # monotonically FALLING P/E
    b_dn = B4.rolling_pit_band(down, lookback=120, min_obs=36)
    assert b_dn[-1] == "CHEAP"        # today is the cheapest in its trailing window


def test_walk_forward_ratio_shape_on_synthetic():
    # mechanism plumbing only: ratios computed per split, constant-vs-constant == 1.0 exactly
    n = 200
    ir = [0.01] * n
    lr = [0.004] * n
    bands = ["NORMAL"] * n
    res = B4.walk_forward_programs(ir, lr, bands, B4.FLAT_MULT, prog_months=60)
    assert set(res.keys()) == {"train", "validate", "holdout"}
    for split in res.values():
        if split.get("n"):
            assert abs(split["median_ratio"] - 1.0) < 1e-6   # FLAT vs FLAT control == identical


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
