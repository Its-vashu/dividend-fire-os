"""
Network-free tests for B4v2 (engines/research/valuation_tilt_v2.py) — the resumed valuation-tilt
under the owner-approved amended evidence standard.

Guards:
  1. HONEST verdict path — the amended data gate returns DATA-INCOMPLETE (RBI publishes no Nifty P/E,
     leg ii structural; NSE daily P/E un-scrapable, leg i), prereg intact + locked-before-computed,
     NO fabricated series (band_history / walk_forward / cash_idle stay null), family_size == 2.
  2. The two NEW break-treatment band builders on SYNTHETIC data (mechanism validation ONLY):
       - regime_aware_pit_band: post-break warmup -> NORMAL; percentile windows NEVER straddle the
         break (post months judged from post-only history == v1 rolling on the post subseries; pre
         from pre-only), so the 2021 standalone->consolidated drop is NOT read as 'cheap'.
       - mechanical_splice: rebase_factor = (PE_post/PE_pre)/(PRICE_post/PRICE_pre) — correct AND net
         of a coincident price move; continuous across the break; not tuned.
  3. The reused v1 flow-steering machine still conserves cash + never sells with a v2 band.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import valuation_tilt_v2 as B4v2
from engines.research.valuation_tilt_test import rolling_pit_band, flow_steer_program, FLAT_MULT
from engines.research.edge_harness import prereg_hash, verify_prereg


# ---------------------------------------------------------------- helpers (synthetic monthly dates)
def _months(start_year, start_month, n):
    out = []
    y, m = start_year, start_month
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}-01")
        m += 1
        if m > 12:
            m = 1; y += 1
    return out


# ---------------------------------------------------------------- verdict / data-gate (honest)
def test_data_incomplete_and_prereg_intact():
    out = B4v2.build(write=False)
    assert out["verdict"] == "DATA-INCOMPLETE"
    assert prereg_hash(out["prereg"]) == out["prereg_hash"]          # prereg not tampered
    assert verify_prereg(out) is True                                # harness re-hash passes
    assert out["ordering_proof"]["locked_before_computed"] is True   # locked BEFORE compute
    assert out["prereg"]["family_size"] == 2                         # only TILT + MILD


def test_no_fabricated_series():
    out = B4v2.build(write=False)
    assert out["data_gate"]["adequate"] is False
    assert out["band_history"] is None
    assert out["walk_forward"] is None
    assert out["cash_idle_stats"] is None
    # both variants x both treatments carry the DATA-INCOMPLETE verdict (no cherry-picked arm)
    for v in ("TILT", "MILD"):
        for t in ("PRIMARY_regime_aware", "ROBUSTNESS_mechanical_splice"):
            assert out["per_variant_break_treatment_verdict"][v][t] == "DATA-INCOMPLETE"


def test_dispositive_leg_is_rbi_independent():
    out = B4v2.build(write=False)
    g = out["data_gate"]
    assert g["dispositive_leg"] == "ii_rbi_independent_crosscheck"
    assert "ii_rbi_independent_crosscheck" in g["failed_legs"]
    # RBI checked authoritatively via TWO channels and found to lack the series
    rbi = g["per_source_logs"]["independent_rbi_nifty_pe"]
    assert rbi["exists"] is False
    assert any("DBIE" in a["method"] for a in rbi["attempts"])
    assert any("Handbook" in a["method"] for a in rbi["attempts"])


def test_a5_not_confirmed_when_untested():
    out = B4v2.build(write=False)
    assert out["do_not_retest"] is None
    imp = out["a5_implication"].lower()
    assert "neither confirmed nor refuted" in imp and "untested" in imp


def test_both_break_treatments_declared_and_only_two():
    out = B4v2.build(write=False)
    bt = out["break_treatments"]
    assert set(bt.keys()) == {"PRIMARY_regime_aware", "ROBUSTNESS_mechanical_splice", "fdr_note"}
    assert "expanding" in bt["PRIMARY_regime_aware"]["method"].lower()
    assert "not_tuned" in bt["ROBUSTNESS_mechanical_splice"]


# ---------------------------------------------------------------- (2) regime-aware band (SYNTHETIC)
def test_regime_aware_warmup_is_normal_and_never_straddles():
    # pre-break P/E HIGH and rising (25->30); post-break P/E LOW and rising (10->18).
    n_pre, n_post = 90, 46                     # both >= 36; n_pre <= 120 so pre rolling == expanding
    dates = _months(2013, 9, n_pre + n_post)   # ...runs through the 2021-03 break
    # locate break split inside the generated dates
    import numpy as np
    pe_pre = list(np.linspace(25, 30, n_pre))
    pe_post = list(np.linspace(10, 18, n_post))
    pe = pe_pre + pe_post
    # align the split to the actual break date the builder uses
    first_post = next(i for i, d in enumerate(dates) if d >= B4v2.BREAK_DATE)
    # rebuild pe so the high/low split matches the builder's break boundary exactly
    pe = list(np.linspace(25, 30, first_post)) + list(np.linspace(10, 18, len(dates) - first_post))
    bands = B4v2.regime_aware_pit_band(pe, dates, pre_min=36, post_min=36)

    # (a) warmup: the very first post-break month has 1 post obs -> NORMAL
    assert bands[first_post] == "NORMAL"

    # (b) NO STRADDLE: the LAST post-break month (18 = top of the post regime) must be EXPENSIVE
    # because it is judged vs POST history only. A naive straddling window would call it CHEAP
    # (18 sits below the whole 25-30 pre-break mass) -> the two MUST differ.
    naive = rolling_pit_band(pe, lookback=120, min_obs=36)
    assert bands[-1] == "EXPENSIVE"
    assert naive[-1] in ("CHEAP", "NORMAL") and naive[-1] != bands[-1]

    # (c) post-break bands equal v1 rolling on the POST-ONLY subseries (expanding == rolling here) ->
    # proves post months use only post history.
    post_only = rolling_pit_band(pe[first_post:], lookback=120, min_obs=36)
    assert bands[first_post:] == post_only


def test_regime_aware_prebreak_uses_prebreak_only():
    import numpy as np
    n = 130
    dates = _months(2010, 1, n)
    first_post = next((i for i, d in enumerate(dates) if d >= B4v2.BREAK_DATE), n)
    # rising pre-break series; make it long enough (>=36) before the break
    pe = list(np.linspace(12, 40, n))
    bands = B4v2.regime_aware_pit_band(pe, dates, pre_lookback=1000, pre_min=36, post_min=36)
    # a pre-break month that is the richest SO FAR must be EXPENSIVE within the pre window
    assert bands[first_post - 1] == "EXPENSIVE"
    # equals v1 rolling on the pre-only subseries (big lookback -> expanding)
    pre_only = rolling_pit_band(pe[:first_post], lookback=1000, min_obs=36)
    assert bands[:first_post] == pre_only


# ---------------------------------------------------------------- (2) mechanical splice (SYNTHETIC)
def test_mechanical_splice_rebase_no_price_move():
    dates = _months(2020, 10, 12)              # spans 2021-03 break
    # clean 30% P/E drop at the break, NO price move
    pe = [20.0 if d < B4v2.BREAK_DATE else 14.0 for d in dates]
    px = [100.0] * len(dates)
    spliced, info = B4v2.mechanical_splice(pe, px, dates)
    assert abs(info["rebase_factor"] - 0.7) < 1e-6                    # (14/20)/(100/100)
    # pre-break rebased onto post basis -> continuity (14 == 14), post untouched
    ip, iq = info["idx_pre"], info["idx_post"]
    assert abs(spliced[ip] - spliced[iq]) < 1e-6
    assert all(abs(spliced[i] - pe[i]) < 1e-9 for i, d in enumerate(dates) if d >= B4v2.BREAK_DATE)


def test_mechanical_splice_is_net_of_price_move():
    dates = _months(2020, 10, 12)
    # P/E steps 20->14 (0.7) but PRICE also fell 100->90 (0.9) at the break; rebase must divide it out
    pe = [20.0 if d < B4v2.BREAK_DATE else 14.0 for d in dates]
    px = [100.0 if d < B4v2.BREAK_DATE else 90.0 for d in dates]
    spliced, info = B4v2.mechanical_splice(pe, px, dates)
    assert abs(info["rebase_factor"] - (0.7 / 0.9)) < 1e-6            # net of the price move
    assert info["rebase_factor"] != 0.7                              # NOT the raw P/E step


def test_spliced_pit_band_runs_end_to_end():
    import numpy as np
    n = 140
    dates = _months(2011, 1, n)
    pe = list(np.linspace(30, 22, n))          # gently falling
    px = list(np.linspace(5000, 22000, n))     # rising price
    bands, info = B4v2.spliced_pit_band(pe, px, dates, lookback=120, min_obs=36)
    assert len(bands) == n and "rebase_factor" in info
    assert set(bands) <= {"CHEAP", "NORMAL", "EXPENSIVE"}


# ---------------------------------------------------------------- (3) reused machine still honest
def test_reused_flow_steer_conserves_cash_and_never_sells_with_v2_band():
    import numpy as np
    n = 120
    dates = _months(2014, 1, n)
    pe = list(np.linspace(28, 12, n))          # falling -> late months CHEAP
    bands = B4v2.regime_aware_pit_band(pe, dates)
    ir = [0.01] * n
    lr = [0.004] * n
    for mult in (B4v2.TILT_MULT, B4v2.MILD_MULT, FLAT_MULT):
        r = flow_steer_program(ir, lr, bands, mult)
        assert abs(r["contributed"] - n * 1.0) < 1e-9                # total cash == constant SIP
        assert r["leftover_pool"] >= -1e-9                           # never negative (no selling/borrow)


if __name__ == "__main__":
    import traceback
    passed = total = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            total += 1
            try:
                fn(); passed += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)
