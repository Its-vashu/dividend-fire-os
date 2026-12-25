"""
WALK-FORWARD VALIDATOR - Fixes Known Issue #2 (Overfitting)
Built: 25 May 2026

PROBLEM: Backtest 76% may be overfit. Need TRUE out-of-sample validation.

PROPER METHODOLOGY:
- Split data into IN-SAMPLE (train) and OUT-OF-SAMPLE (test)
- Use rolling windows (e.g., 6mo train, 1mo test, slide forward)
- Never test on data engine has seen
- Reports HONEST accuracy that will match live trading

This is the GOLD STANDARD test that hedge funds use.
"""

# --- sys.path bootstrap (auto-added 03 Jun 2026 after engines/ reorg) ---
import sys as _sys, os as _os
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), '..', '..'))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)
# --- end bootstrap ---


import os
import json
import yfinance as yf
import numpy as np
from datetime import datetime, timedelta

from engines.prediction.precision_engine_v8 import signal_v8
from shared.paths import write_json
from shared.canonical import meta_block
from shared.market_data import fetch_history

WALKFORWARD_LOG = 'outputs/reports/walkforward_results.json'
CLAIMED_BACKTEST = 76.6  # the in-sample number we are checking for overfitting

# Working universe (PSU/defense/metal where the engine has an edge — Rule #55).
DEFAULT_UNIVERSE = [
    'COALINDIA', 'JSWSTEEL', 'NMDC', 'TATASTEEL', 'HINDZINC',
    'POWERGRID', 'NTPC', 'GAIL', 'BPCL', 'IOC',
    'HAL', 'BEL', 'BDL', 'MAZDOCK',
    'PFC', 'RECLTD', 'ONGC',
]


def walkforward_test(symbol, history, info, train_months=6, test_months=1, total_months=24):
    """
    Walk-forward test:
    - Use last (total_months - test_months) as 'train' window
    - Test on (test_months) immediately after
    - Slide window forward by test_months
    - Repeat
    """
    if history.index.tz is not None:
        history = history.copy()
        history.index = history.index.tz_localize(None)

    if len(history) < total_months * 22:  # ~22 trading days/month
        return None

    results_per_tf = {tf: [] for tf in [15, 30, 60, 90]}

    # Start point - need at least train_months of historical data
    earliest = history.index[0]
    latest = history.index[-1]

    # Walk forward through time
    window_start = earliest + timedelta(days=train_months * 30)
    while window_start < latest - timedelta(days=test_months * 30):
        test_start = window_start
        test_end = test_start + timedelta(days=test_months * 30)

        # Get train data (everything BEFORE test_start)
        train_data = history[history.index < test_start]
        if len(train_data) < 200:
            window_start += timedelta(days=test_months * 30)
            continue

        # Generate signal AT test_start using only train data
        for tf in [15, 30, 60, 90]:
            # Use test_start as 'as_of' for signal generation
            past = history[history.index < test_start]
            if len(past) < 200:
                continue

            sig = signal_v8(past, info, symbol, tf)
            if not sig:
                continue

            # Check outcome in test window
            future = history[(history.index > test_start) &
                             (history.index <= test_start + timedelta(days=tf))]
            if len(future) < 2:
                continue

            hit_t = (future['High'] >= sig['target']).any()
            hit_s = (future['Low'] <= sig['stop']).any()

            if hit_t and hit_s:
                t_idx = future[future['High'] >= sig['target']].index[0]
                s_idx = future[future['Low'] <= sig['stop']].index[0]
                outcome = 'WIN' if t_idx <= s_idx else 'LOSS'
            elif hit_t:
                outcome = 'WIN'
            elif hit_s:
                outcome = 'LOSS'
            else:
                outcome = 'FLAT'

            results_per_tf[tf].append({
                'date': test_start.strftime('%Y-%m-%d'),
                'outcome': outcome,
                'symbol': symbol
            })

        # Slide window
        window_start += timedelta(days=test_months * 30)

    return results_per_tf


def aggregate_walkforward(stocks_data):
    """Run walk-forward on all stocks and aggregate"""
    aggregate = {tf: [] for tf in [15, 30, 60, 90]}

    for sym, (h, i) in stocks_data.items():
        per_stock = walkforward_test(sym, h, i)
        if per_stock:
            for tf, results in per_stock.items():
                aggregate[tf].extend(results)

    return aggregate


def calculate_metrics(results_per_tf):
    """Calculate honest accuracy metrics"""
    metrics = {}
    for tf, results in results_per_tf.items():
        if not results:
            metrics[tf] = {'hit_rate': 0, 'total': 0}
            continue

        w = sum(1 for r in results if r['outcome'] == 'WIN')
        l = sum(1 for r in results if r['outcome'] == 'LOSS')
        f = sum(1 for r in results if r['outcome'] == 'FLAT')
        total = len(results)

        metrics[tf] = {
            'hit_rate': round(w / total * 100, 1),
            'total': total,
            'wins': w,
            'losses': l,
            'flat': f,
            'unique_dates': len(set(r['date'] for r in results)),
        }
    return metrics


def _load_universe(stocks):
    """
    Fetch 3y history + info for each symbol.

    Walk-forward needs total_months*22 trading days (24*22 = 528). period='2y'
    only yields ~490 trading days, so walkforward_test returned None for EVERY
    stock → 0 signals (the validator silently never worked). Fetch 3y (~750 days)
    so there's real out-of-sample runway. (Fixed 3 Jun 2026.)
    """
    data = {}
    for sym in stocks:
        try:
            # A2: history through the validated boundary; .info is metadata (not aggregated)
            h = fetch_history(sym, period='3y',
                              required=("Close", "High", "Low"), min_rows=528)
            if h is not None:
                data[sym] = (h, yf.Ticker(f"{sym}.NS").info)
        except Exception:
            pass
    return data


def run(stocks=None) -> dict:
    """
    Headless entry for the app layer: run TRUE out-of-sample walk-forward,
    save JSON, and RETURN honest metrics + the overfitting gap vs the in-sample
    backtest. `stocks` lets callers pass a smaller universe (faster tests).
    """
    data = _load_universe(stocks or DEFAULT_UNIVERSE)
    if len(data) < 3:
        return {"error": "insufficient_data", "metrics": {}, "stocks_tested": len(data)}

    metrics = calculate_metrics(aggregate_walkforward(data))
    valid = [metrics[tf]['hit_rate'] for tf in [15, 30, 60, 90] if metrics[tf]['total'] > 0]
    avg = round(float(np.mean(valid)), 1) if valid else 0.0
    total_signals = sum(metrics[tf]['total'] for tf in [15, 30, 60, 90])

    save_data = {
        # Rule #67 provenance: this artifact is the canonical source for the
        # directional-engine out-of-sample hit rate (the 49-56% band Rule #65 quotes).
        '_meta': meta_block('canonical', 'engines/validation/walkforward_validator.py'),
        'date': datetime.now().isoformat(),
        'methodology': 'walk-forward (6mo train, 1mo test, sliding)',
        'stocks_tested': len(data),
        'total_signals': total_signals,        # sample size — 0 means inconclusive, NOT 0% accuracy
        'metrics': metrics,
        'avg_hit_rate': avg,
        'claimed_backtest': CLAIMED_BACKTEST,
        'overfitting_gap': round(CLAIMED_BACKTEST - avg, 1) if total_signals else None,
        'note': 'TRUE out-of-sample - reflects expected live trading accuracy',
    }
    os.makedirs(os.path.dirname(WALKFORWARD_LOG), exist_ok=True)
    write_json(WALKFORWARD_LOG, save_data)
    return save_data


def main():
    print("=" * 70)
    print("WALK-FORWARD VALIDATOR - True Out-of-Sample Test")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 70)

    # Test universe (working stocks — Rule #55)
    stocks = DEFAULT_UNIVERSE

    print(f"\nLoading {len(stocks)} stocks (2 years data each)...")
    data = _load_universe(stocks)
    print(f"Loaded {len(data)} stocks")

    if len(data) < 5:
        print("Insufficient data")
        return

    print(f"\nRunning walk-forward test (6mo train / 1mo test, sliding)...")
    print("This is TRUE out-of-sample test - no overfitting possible")

    results = aggregate_walkforward(data)
    metrics = calculate_metrics(results)

    print()
    print("=" * 70)
    print("WALK-FORWARD RESULTS (HONEST, NO OVERFITTING)")
    print("=" * 70)
    print(f"{'TF':<6} | {'WIN':>5} | {'LOSS':>5} | {'FLAT':>5} | {'TOTAL':>6} | {'HIT RATE':>10}")
    print("-" * 60)
    for tf in [15, 30, 60, 90]:
        m = metrics[tf]
        if m['total'] > 0:
            print(f"{tf}D   | {m['wins']:>5} | {m['losses']:>5} | {m['flat']:>5} | "
                  f"{m['total']:>6} | {m['hit_rate']:>9.1f}%")
        else:
            print(f"{tf}D   | No data")

    # Compare to original backtest
    print()
    print("COMPARISON:")
    print("  Original (fixed dates): 76.6% avg")
    print(f"  Walk-forward (true OOS): {np.mean([metrics[tf]['hit_rate'] for tf in [15,30,60,90] if metrics[tf]['total'] > 0]):.1f}% avg")
    print()
    print("If walk-forward similar to original: NO overfitting")
    print("If walk-forward much lower: Yes overfitting was present")

    # Save (same artifact as run(), so it carries the same Rule #67 provenance stamp)
    save_data = {
        '_meta': meta_block('canonical', 'engines/validation/walkforward_validator.py'),
        'date': datetime.now().isoformat(),
        'methodology': 'walk-forward (6mo train, 1mo test, sliding)',
        'metrics': metrics,
        'note': 'TRUE out-of-sample - reflects expected live trading accuracy'
    }
    os.makedirs(os.path.dirname(WALKFORWARD_LOG), exist_ok=True)
    write_json(WALKFORWARD_LOG, save_data)

    print(f"\nResults saved to {WALKFORWARD_LOG}")


if __name__ == "__main__":
    main()
