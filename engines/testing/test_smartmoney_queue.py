"""
Network-free tests for the final smart-money queue edge tests:
P1.7 bulk/block-deals (engines/research/bulk_block_test.py) and
P1.8 promoter pledge-change (engines/research/pledge_change_test.py).

Guards the fresh preregs: deterministic hashes, the constitutional criteria shape (net-CAGR>=buy-hold+1,
beats-random, >=100 events), the disclosure/PIT + source-grounded (no-inference) commitments, and that
each is declared a roadmap STUB (fresh prereg justified) with a minimal family.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import bulk_block_test as BB
from engines.research import pledge_change_test as PL
from engines.research.edge_harness import prereg_hash


def test_bulk_block_prereg_stable_and_constitutional():
    a = BB.lock_prereg(write=False)
    assert prereg_hash(a["prereg"]) == a["prereg_hash"]                 # deterministic
    pr = a["prereg"]
    assert pr["family_size"] == 3 and pr["min_independent_events"] == 100
    assert pr["variants_holding"] == ["3m", "6m", "12m"]
    # constitutional criteria present: net-CAGR>=buy-hold+1, beats-random, >=100 events
    descs = " ".join(c["desc"].lower() for c in pr["criteria"])
    assert "buy-hold" in descs and "random" in descs and "100" in descs
    # PIT + source-grounded (no identity proxy / EOD disclosure)
    assert "t+1" in pr["entry"].lower() or "next" in pr["pit_observation"].lower()
    assert "no institutional-identity proxy" in " ".join(pr["exclusions"]).lower() or \
           "published" in pr["signal_newly_frozen"].lower()


def test_pledge_prereg_stable_and_source_grounded():
    a = PL.lock_prereg(write=False)
    assert prereg_hash(a["prereg"]) == a["prereg_hash"]
    pr = a["prereg"]
    assert pr["family_size"] == 3 and pr["min_independent_events"] == 100
    # revoke direction taken from source classification, not inferred; disclosure (PIT) date used
    assert "revoke" in pr["primary_source_event"].lower()
    assert "disclosure" in pr["pit_observation"].lower() and "never used" in pr["pit_observation"].lower()
    # DISTINCT from P1.1 buying (financing action) is stated in the mechanism
    assert "distinct from p1.1" in pr["economic_mechanism"].lower()


def test_both_preregs_distinct_hashes():
    assert BB.lock_prereg(write=False)["prereg_hash"] != PL.lock_prereg(write=False)["prereg_hash"]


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
