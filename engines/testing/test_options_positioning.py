"""
Network-free tests for P1.6 (engines/research/options_positioning_test.py).

Guards:
  1. PIT signal math on SYNTHETIC chains (mechanism only): PCR(OI) incl. zero-denominator; max-pain =
     argmin writer-payout from the CONTEMPORANEOUS chain only (no future/expiry outcome).
  2. The fresh prereg locks (deterministic hash) and correctly records that the roadmap froze NO
     binding thresholds (stub -> fresh prereg justified).
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import options_positioning_test as P16
from engines.research.edge_harness import prereg_hash


# ---------------------------------------------------------------- PCR (OI-based)
def test_pcr_oi_basic():
    chain = [{"option_type": "CE", "open_interest": 100}, {"option_type": "CE", "open_interest": 100},
             {"option_type": "PE", "open_interest": 150}]
    assert abs(P16.compute_pcr_oi(chain) - (150 / 200)) < 1e-9


def test_pcr_zero_call_oi_is_none():
    chain = [{"option_type": "PE", "open_interest": 150}]     # no CE OI -> undefined
    assert P16.compute_pcr_oi(chain) is None


# ---------------------------------------------------------------- max-pain (PIT)
def test_max_pain_known_min():
    # Heavy CE OI at 100 + heavy PE OI at 100 -> writer payout minimised AT 100 (the pin).
    chain = [
        {"strike": 90, "option_type": "CE", "open_interest": 10}, {"strike": 90, "option_type": "PE", "open_interest": 10},
        {"strike": 100, "option_type": "CE", "open_interest": 500}, {"strike": 100, "option_type": "PE", "open_interest": 500},
        {"strike": 110, "option_type": "CE", "open_interest": 10}, {"strike": 110, "option_type": "PE", "open_interest": 10},
    ]
    mp, nk = P16.compute_max_pain(chain)
    assert mp == 100 and nk == 3


def test_max_pain_shifts_with_oi_only():
    # Concentrating heavy CALL OI at the LOW strike pulls max-pain DOWN to that strike — proves it uses
    # ONLY the given chain's OI (no future outcome). Heavy CE@90 -> huge writer pain at any S>90 ->
    # the minimum-pain settlement is 90.
    chain = [
        {"strike": 90, "option_type": "CE", "open_interest": 100000}, {"strike": 90, "option_type": "PE", "open_interest": 1},
        {"strike": 100, "option_type": "CE", "open_interest": 1}, {"strike": 100, "option_type": "PE", "open_interest": 1},
        {"strike": 110, "option_type": "CE", "open_interest": 1}, {"strike": 110, "option_type": "PE", "open_interest": 1},
    ]
    mp, _ = P16.compute_max_pain(chain)
    assert mp == 90


def test_max_pain_needs_three_strikes():
    chain = [{"strike": 100, "option_type": "CE", "open_interest": 5},
             {"strike": 110, "option_type": "PE", "open_interest": 5}]
    assert P16.compute_max_pain(chain) == (None, 2)


# ---------------------------------------------------------------- prereg / reconstruction
def test_prereg_hash_stable_and_roadmap_was_stub():
    a = P16.lock_prereg(write=False)
    assert prereg_hash(a["prereg"]) == a["prereg_hash"]                       # deterministic
    assert a["roadmap_reconstruction"]["frozen_thresholds_holdings_criteria"] is False  # stub
    assert a["prereg"]["signals"]["family_size"] == 2                          # only 2 signals
    # no-max-pain-hindsight clause is present in the binding prereg
    assert "no_max_pain_hindsight" in a["prereg"]
    assert "never from expiry outcome" in a["prereg"]["no_max_pain_hindsight"].lower()
    assert a["prereg"]["min_independent_events"] == 100


if __name__ == "__main__":
    import traceback
    p = t = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            t += 1
            try:
                fn(); p += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{p}/{t} passed")
    sys.exit(0 if p == t else 1)
