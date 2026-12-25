"""
TEST LEARNING LOOP — regression tests for the 12 Jun 2026 learner extension
Built: 12 Jun 2026

BUG: learned_winrates.json showed stocks_learned 0 despite 3 resolved hold
outcomes + 80 backfilled outcomes (live_predictions.json: 12 per-TF outcomes,
mass_paper_trades.json: 68 closed 2D trades) — the learner only read the hold
ledger and demanded n>=5 per stock.

LOCKED BEHAVIOR TESTED HERE:
1. dip_hold and short_tf outcomes go in SEPARATE buckets (never pooled — a 2D
   quick trade and an 11-14-day dip-hold are different strategies).
2. Small samples get SHRUNK estimates (prior = strategy base rate) + Wilson LB,
   not raw 0%/100% noise; sample counts stored.
3. live_predictions per-TF outcomes dedupe to ONE sample per signal (4 TF
   outcomes of one entry are correlated — counting all 4 inflates n).
4. AMBIGUOUS_SAME_DAY excluded from win-rates.
5. Backward compatibility: load_learned() keeps the flat
   {sym: {realized_win_rate, trades, ...}} shape phased_conviction_engine
   gates on (trades >= 5), and reads the old flat file format too.

Run: python engines/testing/test_learning_loop.py (from repo root)
Also pytest-compatible.
"""

import os
import sys
import json
import shutil
import tempfile
from contextlib import contextmanager

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import engines.learning.hold_outcome_learner as hol

PATH_KEYS = ('HOLD_LEDGER', 'MASS_TRADES', 'LIVE_PREDICTIONS',
             'DIP_HOLD_OOS', 'LEARNED', 'LOG')


@contextmanager
def _patched_paths():
    """Point every learner path into a throwaway dir; restore after."""
    tmp = tempfile.mkdtemp(prefix='learn_test_')
    saved = {k: getattr(hol, k) for k in PATH_KEYS}
    try:
        for k in PATH_KEYS:
            setattr(hol, k, os.path.join(tmp, os.path.basename(saved[k])))
        yield tmp
    finally:
        for k, v in saved.items():
            setattr(hol, k, v)
        shutil.rmtree(tmp, ignore_errors=True)


def _write_fixtures():
    """Realistic mini versions of all 4 source files (shapes match production)."""
    ledger_rows = [
        {"plan_date": "2026-06-08", "symbol": "NESTLEIND", "entry": 1398.9,
         "status": "WIN3", "days_held": 2},
        {"plan_date": "2026-06-09", "symbol": "NESTLEIND", "entry": 1380.0,
         "status": "WIN3", "days_held": 1},
        {"plan_date": "2026-06-08", "symbol": "NAM-INDIA", "entry": 1055.2,
         "status": "WIN3", "days_held": 1},
        {"plan_date": "2026-06-08", "symbol": "NTPC", "entry": 362.4,
         "status": "OPEN", "days_held": 3},          # unresolved -> ignored
    ]
    with open(hol.HOLD_LEDGER, 'w', encoding='utf-8') as f:
        f.write('\n'.join(json.dumps(r) for r in ledger_rows) + '\n')
    json.dump({"trades": [
        {"symbol": "NESTLEIND", "tf": "2D", "outcome": "STOP_HIT", "pnl_pct": -0.96},
        {"symbol": "BARSTK", "tf": "2D", "outcome": "TARGET_HIT", "pnl_pct": 1.2},
        {"symbol": "BARSTK", "tf": "2D", "outcome": "STOP", "pnl_pct": -1.0},  # old label
        {"symbol": "BAZSTK", "tf": "2D", "outcome": "AMBIGUOUS_SAME_DAY", "pnl_pct": 0.0},
        {"symbol": "PENDSTK", "tf": "2D", "outcome": "PENDING"},   # unresolved
    ]}, open(hol.MASS_TRADES, 'w', encoding='utf-8'))
    json.dump([{"batch_id": "t1", "predictions": [
        {"symbol": "COALINDIA", "primary_tf": 3, "targets": {
            "3D": {"status": "TARGET_HIT", "days": 3, "actual_pnl_pct": 0.8},
            "7D": {"status": "TARGET_HIT", "days": 7, "actual_pnl_pct": 1.2},
            "15D": {"status": "TARGET_HIT", "days": 15, "actual_pnl_pct": 1.5},
            "30D": {"status": "PENDING", "days": 30}}},
        {"symbol": "NOPESTK", "primary_tf": 3, "targets": {
            "3D": {"status": "PENDING", "days": 3}}},
    ]}], open(hol.LIVE_PREDICTIONS, 'w', encoding='utf-8'))
    json.dump({"results": [{"target_pct": 3.0,
                            "second_half": {"win_rate_pct": 89.4}}]},
              open(hol.DIP_HOLD_OOS, 'w', encoding='utf-8'))


# ---- statistics: small samples must stay humble ----

def test_wilson_lb_known_value():
    """7 wins / 10 trades -> 95% Wilson lower bound ~39.7% (textbook value)."""
    lb = hol._wilson_lb(7, 10)
    assert abs(lb - 0.3968) < 0.001, lb


def test_wilson_lb_small_sample_humble():
    """1/1 = raw 100% but the data can only defend ~20.7%; 0/0 = 0."""
    assert hol._wilson_lb(0, 0) == 0.0
    assert hol._wilson_lb(1, 1) < 0.25, hol._wilson_lb(1, 1)
    assert hol._wilson_lb(9, 10) > hol._wilson_lb(5, 10)


def test_shrunk_pulls_to_prior():
    """n=1 raw 100% must land near the strategy base rate, not near 100%."""
    assert hol._shrunk(1, 1, 0.21) < 0.35, hol._shrunk(1, 1, 0.21)      # ~0.28
    assert abs(hol._shrunk(1, 1, 0.894) - 0.9036) < 0.001
    # large n: shrinkage washes out, converges to raw rate (902.1/1010 = 0.893)
    assert abs(hol._shrunk(900, 1000, 0.21) - 0.9) < 0.01


# ---- end-to-end: per-strategy buckets, dedupe, exclusions ----

def test_end_to_end_per_strategy_buckets():
    with _patched_paths():
        _write_fixtures()
        out = hol.learn()
        learned = out['learned']

        # non-zero learning from small real samples (old code: forever 0)
        assert out['stocks_learned'] == 4, sorted(learned)
        assert sorted(learned) == ['BARSTK', 'COALINDIA', 'NAM-INDIA', 'NESTLEIND']

        # NESTLEIND has BOTH strategies, kept separate (2 hold wins vs 1 2D stop)
        n = learned['NESTLEIND']
        assert n['dip_hold']['trades'] == 2 and n['dip_hold']['wins'] == 2, n
        assert n['dip_hold']['realized_win_rate'] == 100.0
        assert n['short_tf']['trades'] == 1 and n['short_tf']['wins'] == 0, n
        assert n['short_tf']['realized_win_rate'] == 0.0
        # legacy mirror keys = dip_hold bucket (backward compat for direct readers)
        assert n['trades'] == 2 and n['realized_win_rate'] == 100.0, n

        # shrunk rates are sane: pulled toward strategy base rates
        assert abs(n['dip_hold']['shrunk_win_rate'] - 91.2) < 0.15   # (2+8.94)/12
        assert abs(n['short_tf']['shrunk_win_rate'] - 27.3) < 0.15   # (0+3.0)/11
        assert n['dip_hold']['wilson_lb_95'] < 50    # 2/2 cannot claim high confidence

        # live_predictions: 3 resolved TF outcomes -> ONE sample (primary 3D)
        c = learned['COALINDIA']
        assert 'dip_hold' not in c
        assert c['short_tf']['trades'] == 1, c
        assert c['short_tf']['by_tf'] == {'3D': {'n': 1, 'wins': 1}}, c
        assert out['sources']['live_predictions']['tf_outcomes_seen'] == 3
        assert out['sources']['live_predictions']['signals_used'] == 1

        # old 'STOP'/'HIT' labels handled; ambiguous + pending + open excluded
        assert learned['BARSTK']['short_tf']['trades'] == 2
        assert learned['BARSTK']['short_tf']['wins'] == 1
        for absent in ('BAZSTK', 'PENDSTK', 'NTPC', 'NOPESTK'):
            assert absent not in learned, absent
        assert out['sources']['mass_paper_trades']['ambiguous_excluded'] == 1
        assert out['total_resolved_outcomes'] == 7   # 3 hold + 3 mass + 1 signal

        # file on disk parses and matches
        on_disk = json.load(open(hol.LEARNED, encoding='utf-8'))
        assert on_disk['stocks_learned'] == 4
        assert on_disk['strategy_base_rates']['dip_hold']['win_rate_pct'] == 89.4


def test_load_learned_consumer_contract():
    """phased_conviction_engine does learned.get(sym) -> e.get('trades',0) and
    e['realized_win_rate'] — must keep working, dip_hold semantics only."""
    with _patched_paths():
        _write_fixtures()
        hol.learn()
        flat = hol.load_learned()
        assert set(flat) == {'NESTLEIND', 'NAM-INDIA'}, sorted(flat)  # dip_hold only
        for sym, e in flat.items():
            assert isinstance(e.get('trades', 0), int), (sym, e)
            assert 0.0 <= e['realized_win_rate'] <= 100.0, (sym, e)
            assert 'avg_days_to_win' in e, (sym, e)
        # short_tf bucket available explicitly, never blended into the default
        st = hol.load_learned('short_tf')
        assert set(st) == {'NESTLEIND', 'BARSTK', 'COALINDIA'}, sorted(st)
        assert st['BARSTK']['trades'] == 2


def test_load_learned_old_flat_format():
    """Pre-12-Jun flat files must still load (rollback safety)."""
    with _patched_paths():
        json.dump({"learned": {"OLDSYM": {
            "realized_win_rate": 80.0, "trades": 6,
            "avg_days_to_win": 3.0, "updated": "2026-06-01"}}},
            open(hol.LEARNED, 'w', encoding='utf-8'))
        flat = hol.load_learned()
        assert flat == {"OLDSYM": {"realized_win_rate": 80.0, "trades": 6,
                                   "avg_days_to_win": 3.0, "updated": "2026-06-01"}}
        assert hol.load_learned('short_tf') == {}


def test_no_sources_graceful():
    """All source files missing -> no crash, nothing learned, nothing written."""
    with _patched_paths():
        out = hol.learn()
        assert out['learned'] == {}, out
        assert not os.path.exists(hol.LEARNED)
        assert hol.load_learned() == {}


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith('test_') and callable(fn)]
    failed = 0
    print("=" * 60)
    print("LEARNING LOOP TESTS (per-strategy buckets + shrinkage)")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
    print("-" * 60)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
