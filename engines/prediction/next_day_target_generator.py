"""
NEXT DAY TARGET GENERATOR - Pre-Market Prep BEFORE 3 PM
Built: 26 May 2026 | Rule #73

THIS GENERATOR (runs daily 2:30 PM IST):
1. Analyzes market conditions TODAY
2. Generates targets for the next day across ALL timeframes
3. Prefers shortest possible TF (1D > 2D > 3D > 7D)
4. Each stock gets multiple TF targets (waterfall structure)
5. Saves complete plan to next_day_plan.json
6. Sends Telegram brief

A PAPER TEST. The levels are logged so later runs can measure how often they are reached.
In walk-forward tests this kind of signal was right about half the time, so the list is a
record for the test and not something to trade on.

PRIORITY: Smallest TF first (results come in sooner)
"""

import json
import os
import sys
from datetime import datetime
import pandas as pd

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from shared import market_calendar as MC
from shared.market_data import fetch_history
from shared.paths import write_json

OUTPUT_FILE = 'next_day_plan.json'
HISTORY_FILE = 'next_day_plans_history.json'

# Ordered shortest to longest (user prefers shorter)
TIMEFRAMES_ORDERED = ['1D', '2D', '3D', '7D', '15D', '30D']

TIMEFRAME_CONFIG = {
    '1D': {'target_pct': 1.0, 'stop_pct': 0.7, 'min_vol_daily': 1.2, 'min_quality': 75, 'hold_days': 1},
    '2D': {'target_pct': 1.5, 'stop_pct': 1.0, 'min_vol_daily': 1.0, 'min_quality': 72, 'hold_days': 2},
    '3D': {'target_pct': 2.0, 'stop_pct': 1.3, 'min_vol_daily': 0.9, 'min_quality': 70, 'hold_days': 3},
    '7D': {'target_pct': 3.0, 'stop_pct': 2.0, 'min_vol_daily': 0.7, 'min_quality': 65, 'hold_days': 7},
    '15D': {'target_pct': 5.0, 'stop_pct': 3.0, 'min_vol_daily': 0.5, 'min_quality': 60, 'hold_days': 15},
    '30D': {'target_pct': 7.0, 'stop_pct': 4.5, 'min_vol_daily': 0.4, 'min_quality': 55, 'hold_days': 30},
}

# Universe to scan
UNIVERSE = [
    'COALINDIA', 'ONGC', 'GAIL', 'BPCL', 'IOC', 'PETRONET',
    'NTPC', 'PFC', 'RECLTD', 'POWERGRID', 'TATAPOWER',
    'HAL', 'BEL', 'BDL',
    'RELIANCE', 'ICICIBANK', 'HDFCBANK', 'AXISBANK', 'SBIN',
    'BHARTIARTL', 'TITAN', 'MARUTI', 'M&M',
    'TATASTEEL', 'JSWSTEEL', 'HINDALCO', 'VEDL',
    'ITC', 'HINDUNILVR', 'NESTLEIND',
    'NMDC', 'BAJAJ-AUTO', 'DRREDDY', 'SUNPHARMA',
]


def analyze_stock(symbol):
    """Get all metrics needed for TF assignment.

    Every OHLCV column this function aggregates is `required`, so an incomplete bar is
    dropped once at the boundary instead of being silently skipped by pandas' NaN-tolerant
    .mean()/.max() at each use site. min_rows=60 matches the longest fixed lookback here
    (the 50-bar MA + the 30-bar high/low/volume windows); the 200-bar MA is deliberately
    self-limiting via min(200, len(hist)).
    """
    hist = fetch_history(symbol, period='6mo',
                         required=('Open', 'High', 'Low', 'Close', 'Volume'), min_rows=60)
    if hist is None:
        return None
    try:
        curr = float(hist['Close'].iloc[-1])
        ma20 = float(hist['Close'].rolling(20).mean().iloc[-1])
        ma50 = float(hist['Close'].rolling(50).mean().iloc[-1])
        ma200 = float(hist['Close'].rolling(min(200, len(hist))).mean().iloc[-1])

        daily_returns = hist['Close'].pct_change().dropna()
        avg_daily_move = float(daily_returns.abs().mean() * 100)

        # Last 30D
        high_30d = float(hist['High'].tail(30).max())
        low_30d = float(hist['Low'].tail(30).min())
        dip_30d = (curr / high_30d - 1) * 100

        # Volume
        vol_5d = float(hist['Volume'].tail(5).mean())
        vol_30d = float(hist['Volume'].tail(30).mean())
        vol_ratio = vol_5d / vol_30d if vol_30d > 0 else 1.0

        # RSI
        delta = hist['Close'].diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss
        rsi_s = 100 - (100 / (1 + rs))
        rsi = float(rsi_s.iloc[-1]) if not pd.isna(rsi_s.iloc[-1]) else 50

        # Today's momentum (intraday)
        today_open = float(hist['Open'].iloc[-1])
        today_move = (curr / today_open - 1) * 100

        return {
            'current_price': curr,
            'avg_daily_move_pct': avg_daily_move,
            'above_ma200': curr > ma200,
            'above_ma50': curr > ma50,
            'ma_aligned': ma20 > ma50 > ma200,
            'dip_from_30d_high_pct': dip_30d,
            'vol_ratio': vol_ratio,
            'rsi': rsi,
            'today_move_pct': today_move,
        }
    except Exception:
        return None


def calculate_tf_quality(metrics, tf_name, tf_config):
    """Quality score 0-100 for a stock-TF combo"""
    score = 0
    reasons = []

    # Volatility match (critical)
    if metrics['avg_daily_move_pct'] >= tf_config['min_vol_daily']:
        score += 30
        reasons.append(f"Vol {metrics['avg_daily_move_pct']:.2f}% suits {tf_name}")
    else:
        return 0, ['Vol too low for this TF'], False

    # Trend (200MA)
    if metrics['above_ma200']:
        score += 20
        reasons.append('Above 200MA')
    if metrics['ma_aligned']:
        score += 10
        reasons.append('MA aligned')

    # RSI healthy
    if 40 <= metrics['rsi'] <= 65:
        score += 15
        reasons.append(f'RSI {metrics["rsi"]:.0f}')

    # Volume surge
    if metrics['vol_ratio'] >= 1.2:
        score += 10
        reasons.append(f'Vol surge {metrics["vol_ratio"]:.2f}x')

    # Good dip entry
    if -10 <= metrics['dip_from_30d_high_pct'] <= -2:
        score += 10
        reasons.append(f'Dip {metrics["dip_from_30d_high_pct"]:.1f}%')

    # Today's momentum
    if metrics['today_move_pct'] > 0:
        score += 5

    qualifies = score >= tf_config['min_quality']
    return score, reasons, qualifies


def generate_targets_for_stock(symbol):
    """For each stock, find ALL qualifying TFs and recommend shortest"""
    metrics = analyze_stock(symbol)
    if not metrics:
        return None

    curr = metrics['current_price']

    targets = []
    for tf_name in TIMEFRAMES_ORDERED:
        tf_cfg = TIMEFRAME_CONFIG[tf_name]
        score, reasons, qualifies = calculate_tf_quality(metrics, tf_name, tf_cfg)
        if qualifies:
            target_price = round(curr * (1 + tf_cfg['target_pct'] / 100), 2)
            stop_price = round(curr * (1 - tf_cfg['stop_pct'] / 100), 2)
            check_date = MC.next_trading_day(datetime.now(), tf_cfg['hold_days']).strftime('%Y-%m-%d')

            targets.append({
                'tf': tf_name,
                'target_price': target_price,
                'target_pct': tf_cfg['target_pct'],
                'stop_price': stop_price,
                'stop_pct': tf_cfg['stop_pct'],
                'check_by': check_date,
                'quality_score': score,
                'reasons': reasons[:3],
                'hold_days': tf_cfg['hold_days'],
            })

    if not targets:
        return None

    # Recommended TF = shortest that qualifies (user preference)
    recommended = targets[0]

    return {
        'symbol': symbol,
        'entry_price': curr,
        'metrics': {
            'daily_vol_pct': metrics['avg_daily_move_pct'],
            'dip_30d_pct': metrics['dip_from_30d_high_pct'],
            'vol_ratio': metrics['vol_ratio'],
            'rsi': metrics['rsi'],
        },
        'all_qualifying_tfs': targets,
        'recommended_tf': recommended['tf'],
        'best_target': recommended['target_price'],
        'best_stop': recommended['stop_price'],
        'best_hold_days': recommended['hold_days'],
        'qualifying_tf_count': len(targets),
    }


def calculate_priority_score(stock_plan):
    """Score for ranking — shortest TF preference + quality"""
    if not stock_plan:
        return 0

    # TF priority bonus (shorter = better)
    tf_priority = {
        '1D': 100, '2D': 80, '3D': 60, '7D': 40, '15D': 25, '30D': 15
    }
    tf_bonus = tf_priority.get(stock_plan['recommended_tf'], 0)

    # Multiple TFs qualifying = higher confidence
    tf_count_bonus = stock_plan['qualifying_tf_count'] * 10

    # Quality of recommended TF
    rec_tf = stock_plan['recommended_tf']
    rec_quality = next((t['quality_score'] for t in stock_plan['all_qualifying_tfs']
                        if t['tf'] == rec_tf), 0)

    return tf_bonus + tf_count_bonus + rec_quality


def load_history():
    if os.path.exists(HISTORY_FILE):
        return json.load(open(HISTORY_FILE))
    return {'plans': []}


def compute_daily_improvement(history):
    """Calculate improvement metrics over time"""
    plans = history.get('plans', [])
    if len(plans) < 2:
        return None

    latest = plans[-1]
    yesterday = plans[-2]

    return {
        'today_qualifying_stocks': latest.get('qualifying_count', 0),
        'yesterday_qualifying_stocks': yesterday.get('qualifying_count', 0),
        'change_qualifying': latest.get('qualifying_count', 0) - yesterday.get('qualifying_count', 0),
        'today_avg_quality': latest.get('avg_quality', 0),
        'yesterday_avg_quality': yesterday.get('avg_quality', 0),
        'change_avg_quality': latest.get('avg_quality', 0) - yesterday.get('avg_quality', 0),
        'days_run': len(plans),
    }


def main():
    print("=" * 90)
    print("NEXT DAY PAPER TEST - levels to measure, not trades")
    print(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print(f"For the session of: {MC.next_trading_day(datetime.now(), 1).strftime('%Y-%m-%d')}")
    print("=" * 90)

    print(f"\nAnalyzing {len(UNIVERSE)} stocks across {len(TIMEFRAMES_ORDERED)} timeframes...")
    print(f"Shorter timeframes come first (results come in sooner)\n")

    plans = []
    for sym in UNIVERSE:
        print(f"  {sym}...", end=' ', flush=True)
        p = generate_targets_for_stock(sym)
        if p:
            plans.append(p)
            print(f"{p['qualifying_tf_count']} TFs | shortest {p['recommended_tf']}")
        else:
            print(f"No qualifying TF")

    # Rank by priority (short TF + quality)
    plans.sort(key=lambda x: -calculate_priority_score(x))

    print(f"\n" + "=" * 90)
    print(f"PAPER TEST FOR THE NEXT SESSION")
    print(f"=" * 90)

    # By TF group
    by_tf = {}
    for p in plans:
        tf = p['recommended_tf']
        if tf not in by_tf:
            by_tf[tf] = []
        by_tf[tf].append(p)

    print(f"\n[TF DISTRIBUTION]")
    for tf in TIMEFRAMES_ORDERED:
        count = len(by_tf.get(tf, []))
        bar = '#' * count
        print(f"  {tf:4}: {count:>3} stocks {bar}")

    # Top picks
    print(f"\n[FIRST 10 NAMES IN THE TEST - shortest timeframe first]")
    print(f"{'#':>2} {'Stock':<11}{'TF':>4}{'Entry':>9}{'Target':>9}{'Stop':>9}{'Hold':>6}{'Qual':>5}{'#TFs':>5}")
    print("-" * 70)
    for i, p in enumerate(plans[:10], 1):
        rec_data = next(t for t in p['all_qualifying_tfs'] if t['tf'] == p['recommended_tf'])
        print(f"{i:>2} {p['symbol']:<11}{p['recommended_tf']:>4}{p['entry_price']:>9.2f}"
              f"{p['best_target']:>9.2f}{p['best_stop']:>9.2f}{p['best_hold_days']:>6}"
              f"{rec_data['quality_score']:>5}{p['qualifying_tf_count']:>5}")

    # Save to file
    output = {
        'generated': datetime.now().isoformat(),
        'trade_date': MC.next_trading_day(datetime.now(), 1).strftime('%Y-%m-%d'),
        'total_analyzed': len(UNIVERSE),
        'qualifying_count': len(plans),
        'avg_quality': round(sum(next(t['quality_score'] for t in p['all_qualifying_tfs']
                                       if t['tf'] == p['recommended_tf']) for p in plans) / len(plans), 1) if plans else 0,
        'tf_distribution': {tf: len(by_tf.get(tf, [])) for tf in TIMEFRAMES_ORDERED},
        'top_10_picks': plans[:10],
        'all_plans': plans,
    }

    write_json(OUTPUT_FILE, output)
    print(f"\nSaved to {OUTPUT_FILE}")

    # Update history
    history = load_history()
    history['plans'].append({
        'date': datetime.now().strftime('%Y-%m-%d'),
        'qualifying_count': output['qualifying_count'],
        'avg_quality': output['avg_quality'],
        'tf_distribution': output['tf_distribution'],
    })
    write_json(HISTORY_FILE, history)

    # Improvement summary
    improvement = compute_daily_improvement(history)
    if improvement:
        print(f"\n[DAILY IMPROVEMENT]")
        print(f"  Days running: {improvement['days_run']}")
        print(f"  Qualifying stocks: {improvement['yesterday_qualifying_stocks']} -> {improvement['today_qualifying_stocks']} ({improvement['change_qualifying']:+d})")
        print(f"  Avg quality score: {improvement['yesterday_avg_quality']:.1f} -> {improvement['today_avg_quality']:.1f} ({improvement['change_avg_quality']:+.1f})")

    print(f"\n" + "=" * 90)
    print(f"HOW TO READ THIS")
    print(f"=" * 90)
    print(f"""
The list is saved so the next runs can check which levels were reached.
No order is placed, and nothing here is a suggestion to trade.
In walk-forward tests this kind of signal was right about half the time.
See outputs/reports/walkforward_results.json for the measured rates.
""")


if __name__ == "__main__":
    main()
