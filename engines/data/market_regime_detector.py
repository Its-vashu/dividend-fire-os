"""
MARKET REGIME DETECTOR - Fixes Known Issue #3
Built: 25 May 2026

PROBLEM: Engine assumes BULL market always. Fails in bear/sideways.

SOLUTION: Detect current regime via:
1. Nifty 50 200MA position (above = bull, below = bear)
2. Nifty 50 momentum (3M / 6M)
3. VIX level (low = bull, high = bear)
4. Breadth (% stocks above 50MA)

OUTPUT: Regime tag that engine can use to adjust strategy
"""

import pandas as pd
import numpy as np
from datetime import datetime
import json
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.market_data import fetch_history

REGIME_FILE = 'outputs/cache/market_regime.json'


def detect_nifty_regime():
    """Analyze Nifty 50 for regime"""
    try:
        # A2: validated boundary — a NaN/zero Nifty bar must never skew MA/momentum
        h = fetch_history(None, ticker='^NSEI', period='1y',
                          required=("Close",), min_rows=1)
        if h is None:
            return {'regime': 'UNKNOWN', 'error': 'no trustworthy Nifty history'}

        close = h['Close'].values
        price = close[-1]

        # 200MA position
        ma_200 = np.mean(close[-200:]) if len(close) >= 200 else np.mean(close)
        ma_50 = np.mean(close[-50:]) if len(close) >= 50 else np.mean(close)
        above_200 = price > ma_200
        above_50 = price > ma_50

        # Momentum
        mom_3m = (price / close[-63] - 1) * 100 if len(close) >= 63 else 0
        mom_6m = (price / close[-126] - 1) * 100 if len(close) >= 126 else 0

        # Trend angle
        if len(close) >= 30:
            recent_slope = np.polyfit(range(30), close[-30:], 1)[0] / price * 100
        else:
            recent_slope = 0

        # Volatility
        returns = pd.Series(close).pct_change().dropna()
        vol_30d = returns.tail(30).std() * np.sqrt(252) * 100

        # Determine regime
        if above_200 and above_50 and mom_3m > 5:
            regime = 'BULL'
        elif not above_200 and mom_3m < -5:
            regime = 'BEAR'
        elif above_200 and mom_3m < -3:
            regime = 'CORRECTION'
        elif abs(mom_3m) < 3 and abs(mom_6m) < 5:
            regime = 'SIDEWAYS'
        else:
            regime = 'MIXED'

        return {
            'regime': regime,
            'nifty_price': float(round(price, 2)),
            'ma_200': float(round(ma_200, 2)),
            'ma_50': float(round(ma_50, 2)),
            'above_200ma': bool(above_200),
            'above_50ma': bool(above_50),
            'mom_3m_pct': float(round(mom_3m, 2)),
            'mom_6m_pct': float(round(mom_6m, 2)),
            'trend_slope': float(round(recent_slope, 3)),
            'volatility_30d': float(round(vol_30d, 2)),
            'detected_at': datetime.now().isoformat()
        }
    except Exception as e:
        return {'regime': 'UNKNOWN', 'error': str(e)[:100]}


def get_breadth():
    """% of Nifty stocks above 50MA - market breadth"""
    nifty50 = [
        'RELIANCE', 'TCS', 'HDFCBANK', 'INFY', 'ICICIBANK', 'HINDUNILVR',
        'ITC', 'SBIN', 'BHARTIARTL', 'KOTAKBANK', 'LT', 'AXISBANK',
        'BAJFINANCE', 'ASIANPAINT', 'MARUTI', 'HCLTECH', 'WIPRO',
        'SUNPHARMA', 'NESTLEIND', 'TITAN', 'ULTRACEMCO', 'NTPC',
        'POWERGRID', 'TATASTEEL', 'JSWSTEEL', 'COALINDIA', 'ONGC',
        'IOC', 'BPCL', 'TECHM'
    ]

    above_count = 0
    total = 0
    for sym in nifty50:
        try:
            h = fetch_history(sym, period='3mo', required=("Close",), min_rows=50)
            if h is None:          # A2: skip untrustworthy/short series
                continue
            price = h['Close'].iloc[-1]
            ma_50 = h['Close'].tail(50).mean()
            if price > ma_50:
                above_count += 1
            total += 1
        except Exception:
            continue

    pct = above_count / total * 100 if total > 0 else 0
    return {
        'above_50ma_count': above_count,
        'total': total,
        'breadth_pct': round(pct, 1)
    }


def get_regime_strategy_adjustment(regime):
    """How the paper test engines adjust per regime, plus one plain line about it."""
    if regime == 'BULL':
        return {
            'quality_adjustment': 0,  # Normal quality threshold
            'target_multiplier': 1.0,
            'stop_multiplier': 1.0,
            'recommendation': 'Nifty is above its long average and rising'
        }
    elif regime == 'BEAR':
        return {
            'quality_adjustment': +15,  # Much higher quality required
            'target_multiplier': 0.7,  # Smaller targets (harder to achieve in bear)
            'stop_multiplier': 0.8,  # Tighter stops
            'recommendation': 'Nifty is well below its long average; the paper test only logs its strictest names'
        }
    elif regime == 'CORRECTION':
        return {
            'quality_adjustment': +5,
            'target_multiplier': 0.85,
            'stop_multiplier': 0.9,
            'recommendation': 'Nifty has come down from its high'
        }
    elif regime == 'SIDEWAYS':
        return {
            'quality_adjustment': +10,
            'target_multiplier': 0.75,
            'stop_multiplier': 0.85,
            'recommendation': 'Nifty is moving sideways'
        }
    else:  # MIXED or UNKNOWN
        return {
            'quality_adjustment': +5,
            'target_multiplier': 0.9,
            'stop_multiplier': 0.95,
            'recommendation': 'The indicators disagree with each other'
        }


def main():
    print("=" * 60)
    print("MARKET REGIME DETECTOR")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 60)

    print("\n[1/3] Analyzing Nifty 50...")
    regime_data = detect_nifty_regime()

    print(f"   Regime: {regime_data['regime']}")
    print(f"   Nifty: {regime_data.get('nifty_price')}")
    print(f"   Above 200MA: {regime_data.get('above_200ma')}")
    print(f"   3M momentum: {regime_data.get('mom_3m_pct')}%")
    print(f"   6M momentum: {regime_data.get('mom_6m_pct')}%")

    print("\n[2/3] Checking market breadth...")
    breadth = get_breadth()
    print(f"   {breadth['above_50ma_count']}/{breadth['total']} stocks above 50MA ({breadth['breadth_pct']}%)")

    # Breadth refinement
    if breadth['breadth_pct'] < 30 and regime_data['regime'] in ['BULL', 'MIXED']:
        print("   WARNING: Bull regime but weak breadth - downgrading")
        regime_data['regime'] = 'CORRECTION'

    print("\n[3/3] Paper test settings for this regime...")
    adjustment = get_regime_strategy_adjustment(regime_data['regime'])
    print(f"   Quality adjustment: {adjustment['quality_adjustment']:+d}")
    print(f"   Target multiplier: {adjustment['target_multiplier']}")
    print(f"   Stop multiplier: {adjustment['stop_multiplier']}")
    print(f"   In words: {adjustment['recommendation']}")

    # Save
    full_data = {**regime_data, 'breadth': breadth, 'strategy_adjustment': adjustment}
    write_json(REGIME_FILE, full_data)
    print(f"\nSaved to {REGIME_FILE}")

    return full_data


if __name__ == "__main__":
    main()
