"""
PRECISION ENGINE V8 - Sector-Aware Calibration
Built: 25 May 2026

INSIGHT FROM V7:
- IT/Banking/Private have DIFFERENT dynamics than PSU/Energy/Metals
- Low-vol stocks need different target sizing
- Universal one-size-fits-all hurts accuracy

V8 STRATEGY:
- Classify stock into TYPE based on volatility + sector
- Apply TYPE-specific filters + targets
- Maintain 60%+ across ALL types
"""

import os
import sys

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# --- sys.path bootstrap: this file also runs as a script (`python engines/prediction/
# precision_engine_v8.py`), where sys.path[0] is the script's own directory, so the repo
# root must go on the path BEFORE any `shared.*` import. ---
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history  # noqa: E402  (must follow the bootstrap)


def get_volatility(history):
    if len(history) < 30:
        return 25
    returns = history['Close'].pct_change().dropna()
    return returns.std() * np.sqrt(252) * 100


def classify_stock(symbol, info, history):
    """Classify into trading type for sector-specific logic"""
    sector = info.get('sector', '')
    vol = get_volatility(history)

    # Defense + Energy (hot macro)
    if symbol in ['HAL', 'BEL', 'BDL', 'MAZDOCK', 'COCHINSHIP', 'GRSE', 'SOLARINDS',
                  'COALINDIA', 'ONGC', 'GAIL', 'IOC', 'BPCL', 'HINDPETRO']:
        return 'MACRO_TAILWIND'

    # Metals (cyclical, momentum-driven)
    if symbol in ['HINDZINC', 'TATASTEEL', 'JSWSTEEL', 'NMDC', 'HINDCOPPER', 'VEDL',
                  'HINDALCO', 'JINDALSTEL']:
        return 'CYCLICAL'

    # Power infra
    if symbol in ['PFC', 'RECLTD', 'NTPC', 'POWERGRID', 'TATAPOWER', 'NHPC', 'TORNTPOWER']:
        return 'INFRA'

    # FMCG (low vol, stable)
    if sector == 'Consumer Defensive' or vol < 18:
        return 'STABLE_LOWVOL'

    # IT
    if sector == 'Technology':
        return 'TECH'

    # Banking
    if sector == 'Financial Services':
        return 'FINANCIAL'

    # Mid/small cap industrials
    if sector in ['Industrials', 'Basic Materials']:
        return 'INDUSTRIAL'

    # High vol
    if vol > 35:
        return 'HIGH_VOL'

    return 'GENERAL'


def get_targets_by_type(stock_type, tf, vol):
    """Sector-type calibrated targets and stops - extended to 3D and 7D"""
    if stock_type == 'MACRO_TAILWIND':
        if tf == 3: return (0.8, 1.5)
        if tf == 7: return (1.2, 2.0)
        if tf == 15: return (1.5, 2.5)
        if tf == 30: return (2.5, 3.0)
        if tf == 60: return (3.5, 4.0)
        return (4.5, 4.5)

    if stock_type == 'CYCLICAL':
        if tf == 3: return (1.0, 2.0)
        if tf == 7: return (1.5, 2.5)
        if tf == 15: return (2.0, 3.0)
        if tf == 30: return (3.5, 3.5)
        if tf == 60: return (5.0, 4.5)
        return (7.0, 5.5)

    if stock_type == 'INFRA':
        if tf == 3: return (0.7, 1.2)
        if tf == 7: return (1.0, 1.8)
        if tf == 15: return (1.5, 2.0)
        if tf == 30: return (2.5, 2.8)
        if tf == 60: return (3.5, 3.5)
        return (4.5, 4.0)

    if stock_type == 'STABLE_LOWVOL':
        if tf == 3: return (0.5, 1.0)
        if tf == 7: return (0.8, 1.3)
        if tf == 15: return (1.0, 1.5)
        if tf == 30: return (1.5, 2.0)
        if tf == 60: return (2.5, 2.5)
        return (3.5, 3.0)

    if stock_type == 'TECH':
        if tf == 3: return (1.0, 1.8)
        if tf == 7: return (1.5, 2.2)
        if tf == 15: return (2.0, 2.5)
        if tf == 30: return (3.0, 3.0)
        if tf == 60: return (4.5, 4.0)
        return (6.0, 4.5)

    if stock_type == 'FINANCIAL':
        if tf == 3: return (0.8, 1.5)
        if tf == 7: return (1.2, 2.0)
        if tf == 15: return (1.5, 2.5)
        if tf == 30: return (2.5, 3.0)
        if tf == 60: return (3.5, 3.5)
        return (5.0, 4.0)

    if stock_type == 'INDUSTRIAL':
        if tf == 3: return (1.0, 1.8)
        if tf == 7: return (1.5, 2.2)
        if tf == 15: return (2.0, 2.5)
        if tf == 30: return (3.0, 3.0)
        if tf == 60: return (4.0, 4.0)
        return (5.5, 4.5)

    if stock_type == 'HIGH_VOL':
        if tf == 3: return (1.5, 2.5)
        if tf == 7: return (2.0, 3.0)
        if tf == 15: return (2.5, 3.5)
        if tf == 30: return (4.0, 4.0)
        if tf == 60: return (5.5, 5.0)
        return (7.5, 6.0)

    # GENERAL
    if tf == 3: return (0.8, 1.5)
    if tf == 7: return (1.2, 2.0)
    if tf == 15: return (1.5, 2.5)
    if tf == 30: return (2.5, 3.0)
    if tf == 60: return (3.5, 4.0)
    return (4.5, 4.5)


def get_min_quality_by_type(stock_type):
    """Quality threshold per type - higher for risky types"""
    thresholds = {
        'MACRO_TAILWIND': 65,  # Lower bar (macro tailwind helps)
        'CYCLICAL': 70,
        'INFRA': 65,
        'STABLE_LOWVOL': 75,  # Higher bar (less volatility, need extra conviction)
        'TECH': 75,
        'FINANCIAL': 75,
        'INDUSTRIAL': 70,
        'HIGH_VOL': 80,  # Higher bar (risky)
        'GENERAL': 75,
    }
    return thresholds.get(stock_type, 75)


def signal_v8(history, info, symbol, tf):
    """V8 signal generator with type-aware logic"""
    if len(history) < 200:
        return None
    close = history['Close'].values
    price = close[-1]

    # MA alignment check
    ma_20 = np.mean(close[-20:])
    ma_50 = np.mean(close[-50:])
    ma_200 = np.mean(close[-200:])

    perfect = ma_20 > ma_50 > ma_200 and price > ma_20
    strong = price > ma_50 > ma_200 and price > ma_20 * 0.98
    if not (perfect or strong):
        return None

    extension = (price - ma_50) / ma_50 * 100
    if extension > 15:
        return None

    mom_30d = (price / close[-30] - 1) * 100
    if mom_30d < 0 or mom_30d > 35:
        return None

    avg_vol_30 = np.mean(history['Volume'].tail(30))
    avg_vol_90 = np.mean(history['Volume'].tail(90))
    if avg_vol_30 < avg_vol_90 * 0.85:
        return None

    # Classify and apply type-specific logic
    stock_type = classify_stock(symbol, info, history)
    min_quality = get_min_quality_by_type(stock_type)

    # Quality score
    score = 0
    if perfect: score += 30
    elif strong: score += 20

    if 3 < mom_30d < 20: score += 20
    elif 0 < mom_30d < 30: score += 12

    if avg_vol_30 > avg_vol_90 * 1.2: score += 15
    elif avg_vol_30 > avg_vol_90: score += 8

    pe = info.get('trailingPE', 0) or 0
    roe = (info.get('returnOnEquity', 0) or 0) * 100
    de = (info.get('debtToEquity', 0) or 0) / 100
    if 0 < pe < 35: score += 6
    if roe > 12: score += 5
    if de < 1.5: score += 4

    # Type-based bonus
    type_bonus = {
        'MACRO_TAILWIND': 20, 'CYCLICAL': 15, 'INFRA': 15,
        'INDUSTRIAL': 10, 'STABLE_LOWVOL': 5, 'TECH': 8,
        'FINANCIAL': 8, 'HIGH_VOL': 5, 'GENERAL': 5
    }
    score += type_bonus.get(stock_type, 5)

    if score < min_quality:
        return None

    vol = get_volatility(history)
    target_pct, stop_pct = get_targets_by_type(stock_type, tf, vol)

    return {
        'price': price,
        'target': price * (1 + target_pct/100),
        'stop': price * (1 - stop_pct/100),
        'stock_type': stock_type,
        'quality_score': score
    }


def backtest(history, info, symbol, as_of, tf):
    if history.index.tz is not None:
        history = history.copy()
        history.index = history.index.tz_localize(None)
    past = history[history.index < as_of]
    if len(past) < 200:
        return None
    sig = signal_v8(past, info, symbol, tf)
    if not sig:
        return None
    future = history[(history.index > as_of) & (history.index <= as_of + timedelta(days=tf))]
    if len(future) < 2:
        return None

    hit_t = (future['High'] >= sig['target']).any()
    hit_s = (future['Low'] <= sig['stop']).any()

    if hit_t and hit_s:
        t_idx = future[future['High'] >= sig['target']].index[0]
        s_idx = future[future['Low'] <= sig['stop']].index[0]
        return 'WIN' if t_idx <= s_idx else 'LOSS'
    return 'WIN' if hit_t else ('LOSS' if hit_s else 'FLAT')


SCENARIOS = {
    'LARGE_CAP': ['RELIANCE', 'TCS', 'HDFCBANK', 'INFY', 'ICICIBANK', 'HINDUNILVR',
                  'SBIN', 'BHARTIARTL', 'ITC', 'KOTAKBANK', 'LT', 'AXISBANK',
                  'BAJFINANCE', 'ASIANPAINT', 'MARUTI'],
    'MID_CAP': ['VEDL', 'IDFCFIRSTB', 'GODREJPROP', 'PERSISTENT', 'AUROPHARMA',
                'BALKRISIND', 'COROMANDEL', 'CUMMINSIND', 'JINDALSTEL', 'LICHSGFIN',
                'MFSL', 'PIIND', 'SHRIRAMFIN', 'TATACOMM', 'TORNTPOWER'],
    'SMALL_CAP': ['IRCON', 'RAILTEL', 'IDEA', 'YESBANK',
                  'SUZLON', 'JPPOWER', 'RPOWER', 'IFCI', 'IRB',
                  'BHEL', 'NHPC', 'IOB', 'HFCL', 'NBCC', 'JKCEMENT'],
    'PSU_HEAVY': ['COALINDIA', 'ONGC', 'NTPC', 'POWERGRID', 'GAIL', 'IOC', 'BPCL',
                  'HINDPETRO', 'PFC', 'RECLTD', 'SBIN', 'BHEL', 'NMDC', 'OIL', 'NHPC'],
    'PRIVATE_QUALITY': ['HDFCBANK', 'KOTAKBANK', 'BAJFINANCE', 'ASIANPAINT', 'PIDILITIND',
                        'TITAN', 'NESTLEIND', 'HINDUNILVR', 'BRITANNIA', 'DABUR',
                        'MARICO', 'COLPAL', 'BAJAJFINSV', 'HAVELLS', 'DIVISLAB'],
    'HIGH_VOL': ['VEDL', 'TATASTEEL', 'JSWSTEEL', 'HINDALCO',
                 'IDFCFIRSTB', 'PNB', 'BANKBARODA', 'CANBK', 'IDEA',
                 'YESBANK', 'BHEL', 'JINDALSTEL', 'NMDC', 'COALINDIA', 'SUZLON'],
    'LOW_VOL': ['HINDUNILVR', 'NESTLEIND', 'BRITANNIA', 'COLPAL', 'DABUR',
                'MARICO', 'ITC', 'POWERGRID', 'NTPC', 'TCS',
                'INFY', 'HDFCBANK', 'KOTAKBANK', 'TITAN', 'ASIANPAINT'],
    'BANKING': ['HDFCBANK', 'ICICIBANK', 'KOTAKBANK', 'AXISBANK', 'SBIN',
                'INDUSINDBK', 'PNB', 'BANKBARODA', 'CANBK', 'IDFCFIRSTB',
                'FEDERALBNK', 'BANDHANBNK', 'AUBANK', 'YESBANK', 'BAJFINANCE'],
    'IT_HEAVY': ['TCS', 'INFY', 'HCLTECH', 'WIPRO', 'TECHM',
                 'PERSISTENT', 'COFORGE', 'MPHASIS', 'LTTS',
                 'OFSS', 'CYIENT', 'ZENSARTECH', 'KPITTECH', 'TATAELXSI', 'BSOFT'],
    'DEFENSE_IRAN': ['HAL', 'BEL', 'BDL', 'MAZDOCK', 'COCHINSHIP', 'GRSE',
                     'SOLARINDS', 'COALINDIA', 'ONGC', 'GAIL', 'IOC', 'BPCL',
                     'HINDPETRO', 'NTPC', 'POWERGRID'],
}


def test_scenario(stocks):
    """Scenario harness for `main()` only — it PRINTS, it writes no artifact.

    NOTE (M4): this is the only fetch in this module. `signal_v8`/`backtest` take a
    DataFrame from their caller and are untouched, so the CORE walkforward_validator
    (which does its own `fetch_history` load and imports only `signal_v8`) is not
    affected by anything here. min_rows=300 keeps the old inline `len(h) >= 300` guard,
    comfortably above the 200-bar MA and 90-bar volume windows signal_v8 computes.
    """
    data = {}
    for sym in stocks:
        try:
            h = fetch_history(sym, period='2y',
                              required=("Close", "High", "Low", "Volume"), min_rows=300)
            if h is not None:
                data[sym] = (h, yf.Ticker(f"{sym}.NS").info)
        except Exception:
            pass

    out = {}
    for tf in [15, 30, 60, 90]:
        results = []
        for sym, (h, i) in data.items():
            for days_ago in [40, 60, 80, 100, 120, 150, 180, 210, 240, 270, 300]:
                if days_ago < tf:
                    continue
                test_date = pd.Timestamp(datetime.now() - timedelta(days=days_ago))
                r = backtest(h, i, sym, test_date, tf)
                if r:
                    results.append(r)
        if results:
            w = results.count('WIN')
            out[tf] = {'wins': w, 'total': len(results), 'hit_rate': w/len(results)*100}
        else:
            out[tf] = {'wins': 0, 'total': 0, 'hit_rate': 0}
    return out


def main():
    print("=" * 80)
    print("PRECISION ENGINE V8 - SECTOR-AWARE CALIBRATION")
    print("=" * 80)

    all_results = {}
    for name, stocks in SCENARIOS.items():
        print(f"Testing {name}...")
        all_results[name] = test_scenario(stocks)

    print()
    print("=" * 80)
    print(f"{'SCENARIO':<18} | {'15D':>13} | {'30D':>13} | {'60D':>13} | {'90D':>13} | {'AVG':>5}")
    print("-" * 80)

    pass_counts = {15: 0, 30: 0, 60: 0, 90: 0}
    total_sig = {15: 0, 30: 0, 60: 0, 90: 0}
    avgs = []

    for name, results in all_results.items():
        row = f"{name:<18} |"
        valid = []
        for tf in [15, 30, 60, 90]:
            r = results[tf]
            if r['total'] > 0:
                hr = r['hit_rate']
                marker = "*" if hr >= 60 else " "
                row += f" {hr:5.1f}%{marker}({r['total']:3d}) |"
                valid.append(hr)
                total_sig[tf] += 1
                if hr >= 60: pass_counts[tf] += 1
            else:
                row += f" {'NoSig':>12} |"
        if valid:
            avg = sum(valid) / len(valid)
            avgs.append((name, avg))
            row += f" {avg:5.1f}%"
        print(row)

    print("=" * 80)
    print()
    print("PASS RATE PER TIMEFRAME (60%+ threshold):")
    for tf in [15, 30, 60, 90]:
        if total_sig[tf] > 0:
            pct = pass_counts[tf] / total_sig[tf] * 100
            status = "STRONG" if pct >= 80 else ("OK" if pct >= 60 else "WEAK")
            print(f"  {tf:2d}D: {pass_counts[tf]}/{total_sig[tf]} scenarios pass ({pct:.0f}%) [{status}]")

    if avgs:
        overall = sum(a for _, a in avgs) / len(avgs)
        print(f"\nOVERALL AVG: {overall:.1f}% across {len(avgs)}/10 scenarios")
        avgs.sort(key=lambda x: -x[1])
        print("\nBest:", ", ".join(f"{n}={a:.1f}%" for n, a in avgs[:3]))
        print("Worst:", ", ".join(f"{n}={a:.1f}%" for n, a in avgs[-3:]))


if __name__ == "__main__":
    main()
