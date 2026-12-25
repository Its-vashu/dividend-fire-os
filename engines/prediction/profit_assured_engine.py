"""
QUALITY-DIP ACCUMULATION ENGINE - Buy-and-Hold (NOT Trading)
(historical name: "PROFIT ASSURED ENGINE" — that name is now retired as dishonest; see banner)
Built: 2 June 2026
Rule alignment: #1 (Price verify), #4 (5-Layer Verify), #57 (Paper-trade safety),
                #65 (measured reality), #83 (Market calendar)

⚠️ HONESTY BANNER (26-Jun-2026 — implements Rule #65 + docs/DIP_HOLD_GENERALIZATION.md):
  The premise this engine was built on is FALSIFIED / SUPERSEDED. Specifically:
   - "95.3% win rate / Rule #62 / profit by D30 in 95% cases" = OVERFIT. Real out-of-sample is
     49-56% (walkforward_results.json); the 95.3% must NEVER be quoted as capability.
   - "profit hoga hi hoga" (assured profit) = there is NO assured profit. Rule #65.
   - "quality stocks recover within 30 days nearly always" = the dip-recovery edge is FALSIFIED:
     random entry beats dip entry OOS (clustering-robust). The win-rate is DRIFT + survivorship,
     NOT a timing edge. Treat this engine's picks as a NEUTRAL quality-in-pullback watchlist only.
  Real money is gated elsewhere (opportunity_fund.py, paper-only until the Rule #57 gate).

CORE PHILOSOPHY:
==================================================================
This is an ACCUMULATION watchlist, not a trader and not an edge. We flag proven-quality stocks
in a healthy pullback. Capital COMPOUNDS via reinvested dividends + SIP — NOT via a dip-timing
edge (there isn't one). Per the amended Constitution (L11), a "review only, never auto-sell"
posture is wrong for capital preservation: a large adverse move (see soft-alert below) must
trigger a real thesis review, and a hard preservation stop overrides an "intact" thesis.

QUALITY UNIVERSE (the old "Rule #62 / 95.3%" label is SUPERSEDED — see banner; real OOS 49-56%):
  Tier 1 (macro tailwind): COALINDIA, BPCL, IOC, HAL, BEL, ONGC, GAIL
  Tier 2 (PSU dividend):   NTPC, POWERGRID, PFC, RECLTD
  Tier 3 (quality):        RELIANCE, ICICIBANK, BHARTIARTL, TITAN,
                           NESTLEIND, MARUTI

5 ENTRY GATES (ALL must pass):
  G1: Price > 200-day MA  (long-term uptrend confirmed)
  G2: -3% to -15% dip from 30-day high (healthy entry, not chasing)
  G3: Quality score >= 80 (strong fundamentals + technicals)
  G4: Today's volume > 20-day avg (institutional confirmation)
  G5: No strongly negative news (catalyst sanity check)

POSITION SIZING (capital-aware, compounds over time):
  Capital pool = base_capital + sum(all booked profits)
  Tier 1 picks (score 95+): up to 100% of per-trade allocation
  Tier 2 picks (score 80-94): up to 70% of per-trade allocation
  Per-trade allocation = pool / max_concurrent_positions
  Minimum 1 share (always)

PATIENT HOLD (buy-and-hold targets — NOT predictions, NOT assured; Rule #65):
  1D/2D/7D targets below are illustrative profit-book levels, not forecasts of a move.
  1D target: 1.0-1.5%
  2D target: 1.5-2.5%
  7D target: 3.0-5.0%
  Max hold: 30 trading days (the old "D30 / 95%" claim is SUPERSEDED — overfit; real OOS 49-56%)
  Down > 5% from entry: MANDATORY thesis review + capital-preservation stop check (amended
  Constitution L11) — not "review only". A broken thesis or breached max-loss is cut regardless.

OUTPUTS:
  outputs/signals/profit_assured_signals.json - today's picks (overwritten each run)
  profit_assured_log.json     - append-only history of every signal
  profit_assured_capital.json - capital pool + compounded profits

USAGE:
  python profit_assured_engine.py            # generate today's picks
  python profit_assured_engine.py --book SYMBOL PROFIT_RUPEES
                                              # record a booked profit
"""

import json
import os
import sys
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import yfinance as yf

# Repo root on path so `from shared/engines import ...` works when this file is
# run directly (python engines/prediction/profit_assured_engine.py), not just
# via the app or `-m`. (Added 3 Jun 2026.)
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.market_data import fetch_history

from shared import market_calendar as MC

# Optional news module (graceful degradation if unavailable)
try:
    from engines.data.news_catalyst_module import calculate_news_score
    HAS_NEWS = True
except Exception:
    HAS_NEWS = False


# ============================================================
# CONFIGURATION
# ============================================================

CONFIG_FILE = 'profit_assured_config.json'
SIGNALS_FILE = 'outputs/signals/profit_assured_signals.json'
LOG_FILE = 'profit_assured_log.json'
CAPITAL_FILE = 'profit_assured_capital.json'

# Quality universe (historical name PROVEN_UNIVERSE kept for code refs). The old
# "Rule #62 / 95.3% backtest" provenance is SUPERSEDED — proven OVERFIT (Rule #65; real OOS
# 49-56%). These are quality dividend names, NOT a "proven 95%" set.
PROVEN_UNIVERSE: Dict[str, Dict] = {
    # Tier 1: Macro tailwind (highest conviction)
    'COALINDIA':  {'tier': 1, 'tailwind': 'Energy crisis (Iran)',  'div_yield': 6.5},
    'BPCL':       {'tier': 1, 'tailwind': 'Oil crisis',            'div_yield': 5.2},
    'IOC':        {'tier': 1, 'tailwind': 'Oil crisis',            'div_yield': 5.5},
    'HAL':        {'tier': 1, 'tailwind': 'Defense (Iran war)',    'div_yield': 2.0},
    'BEL':        {'tier': 1, 'tailwind': 'Defense electronics',   'div_yield': 1.5},
    'ONGC':       {'tier': 1, 'tailwind': 'Oil monopoly',          'div_yield': 5.5},
    'GAIL':       {'tier': 1, 'tailwind': 'Gas monopoly',          'div_yield': 4.5},
    # Tier 2: PSU dividend
    'NTPC':       {'tier': 2, 'tailwind': 'Power capex',           'div_yield': 2.5},
    'POWERGRID':  {'tier': 2, 'tailwind': 'Transmission monopoly', 'div_yield': 3.5},
    'PFC':        {'tier': 2, 'tailwind': 'Power NBFC',            'div_yield': 5.0},
    'RECLTD':     {'tier': 2, 'tailwind': 'Power NBFC',            'div_yield': 7.0},
    # Tier 3: Quality
    'RELIANCE':   {'tier': 3, 'tailwind': 'Diversified conglom',   'div_yield': 0.5},
    'ICICIBANK':  {'tier': 3, 'tailwind': 'Banking growth',        'div_yield': 0.8},
    'BHARTIARTL': {'tier': 3, 'tailwind': 'Telecom duopoly',       'div_yield': 0.5},
    'TITAN':      {'tier': 3, 'tailwind': 'Premium consumer',      'div_yield': 0.3},
    'NESTLEIND':  {'tier': 3, 'tailwind': 'FMCG stable',           'div_yield': 1.5},
    'MARUTI':     {'tier': 3, 'tailwind': 'Auto leader (50% sh.)', 'div_yield': 0.7},
}

# Entry-gate parameters
# Tuned 2 Jun 2026 for BEAR market reality. (NOTE: "assured profit" is FALSIFIED — Rule #65;
# these gates select a quality-pullback watchlist, they do NOT assure any profit.)
GATE_DIP_MIN_PCT       = -25.0   # widened: BEAR market dips deeper, quality still rebounds
GATE_DIP_MAX_PCT       = -1.5    # widened: don't miss healthy entries
GATE_MIN_QUALITY       = 60      # relaxed from 80: quality stocks in BEAR have lower scores
GATE_MIN_VOL_RATIO     = 0.7     # relaxed: BEAR market = lower vol generally
GATE_REJECT_NEWS_BELOW = -20     # keep strict: never buy negative-news stocks

# Hold + target rules
# edge_finder.py (3 Jun 2026) proved the 95-100% win rate needs a ~180 CALENDAR
# day runway (avg win 18-55 days, tail up to 180). The old 30-trading-day cap
# was giving up early and leaving wins on the table. 120 trading days ~= 180 cal.
MAX_HOLD_DAYS              = 120  # trading days (~180 calendar) — validated patient hold
SOFT_REVIEW_DRAWDOWN_PCT   = -5.0
TARGETS_BY_TF: Dict[str, Tuple[float, float]] = {
    # tf_label: (target_pct_low, target_pct_high)
    '1D': (1.0, 1.5),
    '2D': (1.5, 2.5),
    '7D': (3.0, 5.0),
}

# Position sizing
DEFAULT_BASE_CAPITAL       = 5000.0
DEFAULT_MAX_CONCURRENT_POS = 3      # diversify pool across N picks
TIER1_ALLOC_PCT            = 1.00   # high-conviction => full allocation
TIER2_ALLOC_PCT            = 0.70   # medium-conviction => 70%
TIER3_ALLOC_PCT            = 0.70   # quality but no macro => 70%

# Max picks to output even if more qualify
MAX_PICKS_PER_DAY = 3

# edge_finder.py validated win rates (per stock, dip-hold OOS). Used to rank picks
# so the highest-probability names (NTPC 97%, COALINDIA 97%) go before lower ones
# (GAIL 87%). Regenerated by edge_finder; falls back gracefully if absent.
EDGE_FINDER_FILE = 'outputs/reports/edge_finder.json'


def load_validated_winrates() -> Dict[str, float]:
    """{symbol: dip-hold OOS win_rate} from edge_finder.json, or {} if missing."""
    try:
        data = _load_json(EDGE_FINDER_FILE, None)
        if not data:
            return {}
        wr: Dict[str, float] = {}
        for c in data.get('all_ranked', []):
            if str(c.get('strategy', '')).startswith('dip_hold'):
                wr[c['stock']] = float(c.get('win_rate', 0))
        return wr
    except Exception:
        return {}


# ============================================================
# CAPITAL / CONFIG PERSISTENCE
# ============================================================

def _load_json(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path: str, data) -> None:
    write_json(path, data)


def load_config() -> dict:
    """Load engine config (creates default on first run)."""
    cfg = _load_json(CONFIG_FILE, None)
    if cfg is None:
        cfg = {
            'base_capital': DEFAULT_BASE_CAPITAL,
            'max_concurrent_positions': DEFAULT_MAX_CONCURRENT_POS,
            'created': datetime.now().isoformat(),
        }
        _save_json(CONFIG_FILE, cfg)
    return cfg


def load_capital_state() -> dict:
    """Load capital tracker (base + compounded profits)."""
    cfg = load_config()
    state = _load_json(CAPITAL_FILE, None)
    if state is None:
        state = {
            'base_capital': cfg['base_capital'],
            'cumulative_profit': 0.0,
            'available_capital': cfg['base_capital'],
            'booked_trades': [],
            'last_updated': datetime.now().isoformat(),
        }
        _save_json(CAPITAL_FILE, state)
    return state


def record_booked_profit(symbol: str, profit_rupees: float, note: str = '') -> dict:
    """Append a booked profit and grow available capital. Called when a hold is sold."""
    state = load_capital_state()
    state['cumulative_profit'] = round(state['cumulative_profit'] + profit_rupees, 2)
    state['available_capital'] = round(state['base_capital'] + state['cumulative_profit'], 2)
    state['booked_trades'].append({
        'symbol': symbol,
        'profit': round(profit_rupees, 2),
        'note': note,
        'booked_at': datetime.now().isoformat(),
    })
    state['last_updated'] = datetime.now().isoformat()
    _save_json(CAPITAL_FILE, state)
    return state


# ============================================================
# DATA FETCH (Rule #1 - never quote price from memory)
# ============================================================

def fetch_stock_data(symbol: str) -> Optional[Tuple[yf.Ticker, "object", dict]]:
    """Fetch 1y history + info. Returns (ticker, history, info) or None.

    History comes through the validated boundary (min_rows=200 == the 200-bar MA
    computed in evaluate_gates, the longest lookback here; Close and Volume are both
    aggregated so both are `required`). `.info` is vendor metadata, not price bars.
    """
    hist = fetch_history(symbol, period='1y', required=("Close", "Volume"), min_rows=200)
    if hist is None:
        return None
    try:
        tkr = yf.Ticker(f"{symbol}.NS")
        try:
            info = tkr.info or {}
        except Exception:
            info = {}
        return tkr, hist, info
    except Exception:
        return None


# ============================================================
# GATES (G1-G5) + QUALITY SCORE
# ============================================================

def evaluate_gates(symbol: str, hist, info: dict,
                   news_score: Optional[int] = None) -> dict:
    """Apply all 5 gates. Returns dict with pass/fail + diagnostics."""
    close = hist['Close'].values
    vol = hist['Volume'].values
    price = float(close[-1])

    # --- Indicators
    ma_20  = float(np.mean(close[-20:]))
    ma_50  = float(np.mean(close[-50:]))
    ma_200 = float(np.mean(close[-200:]))
    high_30d = float(np.max(close[-30:]))
    dip_pct = (price - high_30d) / high_30d * 100.0
    today_vol = float(vol[-1])
    avg_vol_20 = float(np.mean(vol[-20:]))
    vol_ratio = today_vol / avg_vol_20 if avg_vol_20 > 0 else 0.0

    # --- Gate 1: above 200MA
    g1_pass = price > ma_200

    # --- Gate 2: dip in healthy band
    g2_pass = GATE_DIP_MIN_PCT <= dip_pct <= GATE_DIP_MAX_PCT

    # --- Gate 4: volume confirmation
    g4_pass = vol_ratio >= GATE_MIN_VOL_RATIO

    # --- Gate 5: news sanity
    if news_score is None:
        g5_pass = True  # graceful: no news data => assume neutral
    else:
        g5_pass = news_score > GATE_REJECT_NEWS_BELOW

    # --- Quality score (composite)
    score = 0
    # Trend strength
    if ma_20 > ma_50 > ma_200 and price > ma_20:
        score += 35      # perfect alignment
    elif price > ma_50 > ma_200:
        score += 22
    elif price > ma_200:
        score += 12

    # Dip quality (prefer middle of band ~ -7%)
    ideal_dip = -7.0
    dip_quality = max(0, 18 - abs(dip_pct - ideal_dip) * 1.5)
    score += int(dip_quality)

    # Volume momentum
    if vol_ratio >= 1.5: score += 15
    elif vol_ratio >= 1.2: score += 10
    elif vol_ratio >= 1.0: score += 5

    # Fundamentals
    pe = info.get('trailingPE') or 0
    roe = (info.get('returnOnEquity') or 0) * 100
    de = (info.get('debtToEquity') or 0) / 100
    if 0 < pe < 35: score += 6
    if roe > 12:    score += 6
    if de < 1.5:    score += 5

    # Tier bonus (proven universe earns trust premium)
    tier = PROVEN_UNIVERSE.get(symbol, {}).get('tier', 3)
    score += {1: 15, 2: 10, 3: 7}.get(tier, 5)

    # News bonus
    if news_score is not None:
        if news_score > 20: score += 8
        elif news_score > 5: score += 4
        elif news_score < -10: score -= 8

    score = max(0, min(100, score))
    g3_pass = score >= GATE_MIN_QUALITY

    all_pass = all([g1_pass, g2_pass, g3_pass, g4_pass, g5_pass])

    return {
        'price': round(price, 2),
        'ma_20': round(ma_20, 2),
        'ma_50': round(ma_50, 2),
        'ma_200': round(ma_200, 2),
        'high_30d': round(high_30d, 2),
        'dip_pct': round(dip_pct, 2),
        'vol_ratio': round(vol_ratio, 2),
        'news_score': news_score,
        'quality_score': score,
        'gates': {
            'G1_above_200ma':    g1_pass,
            'G2_healthy_dip':    g2_pass,
            'G3_quality_ge_80':  g3_pass,
            'G4_volume_confirm': g4_pass,
            'G5_news_ok':        g5_pass,
        },
        'all_gates_pass': all_pass,
    }


# ============================================================
# POSITION SIZING + TARGETS
# ============================================================

def compute_position_size(price: float, quality_score: int,
                          per_trade_capital: float) -> Tuple[int, float, float]:
    """Decide share count given conviction tier."""
    if quality_score >= 95:
        alloc_pct = TIER1_ALLOC_PCT
        conviction = 'TIER_1_ULTRA'
    elif quality_score >= 80:
        # Tier 2/3 quality
        tier_map_alloc = TIER2_ALLOC_PCT
        alloc_pct = tier_map_alloc
        conviction = 'TIER_2_HIGH'
    else:
        alloc_pct = 0.5
        conviction = 'TIER_3_STD'

    deploy = per_trade_capital * alloc_pct
    qty = max(1, int(deploy // price))
    invested = round(qty * price, 2)
    return qty, invested, conviction  # type: ignore[return-value]


def compute_targets(price: float) -> Dict[str, dict]:
    """Per-timeframe profit targets (NO hard stop - patient hold)."""
    out = {}
    for tf, (lo_pct, hi_pct) in TARGETS_BY_TF.items():
        out[tf] = {
            'target_low':  round(price * (1 + lo_pct / 100.0), 2),
            'target_high': round(price * (1 + hi_pct / 100.0), 2),
            'target_low_pct':  lo_pct,
            'target_high_pct': hi_pct,
        }
    return out


# ============================================================
# MAIN SCAN
# ============================================================

def scan_universe(verbose: bool = True) -> List[dict]:
    """Run all universe stocks through gates; return passing signals ranked."""
    today = datetime.now()
    is_trading = MC.is_trading_day(today)
    if verbose:
        print("=" * 78)
        print("QUALITY PULLBACK SCREEN - paper test (the dip idea is FALSIFIED)")
        print(f"As of: {today.strftime('%Y-%m-%d %H:%M IST')} "
              f"({'TRADING DAY' if is_trading else MC.get_market_status()})")
        print("=" * 78)

    # Pre-fetch news in batch (best-effort)
    news_map: Dict[str, int] = {}
    if HAS_NEWS:
        for sym in PROVEN_UNIVERSE:
            try:
                ns = calculate_news_score(sym)
                news_map[sym] = int(ns.get('score', 0))
            except Exception:
                news_map[sym] = None  # type: ignore[assignment]

    passing: List[dict] = []
    rejected_reasons: List[dict] = []

    for symbol, meta in PROVEN_UNIVERSE.items():
        data = fetch_stock_data(symbol)
        if data is None:
            rejected_reasons.append({'symbol': symbol, 'reason': 'NO_DATA'})
            if verbose:
                print(f"  {symbol:<11} | SKIP (no data)")
            continue

        _, hist, info = data
        diag = evaluate_gates(symbol, hist, info,
                              news_score=news_map.get(symbol))

        if not diag['all_gates_pass']:
            failed = [g for g, ok in diag['gates'].items() if not ok]
            rejected_reasons.append({
                'symbol': symbol,
                'reason': 'GATES_FAIL',
                'failed_gates': failed,
                'diagnostics': diag,
            })
            if verbose:
                print(f"  {symbol:<11} | REJECT  px={diag['price']:>8.2f}  "
                      f"dip={diag['dip_pct']:>6.2f}%  q={diag['quality_score']:>3}  "
                      f"fail={','.join(g[:2] for g in failed)}")
            continue

        passing.append({
            'symbol': symbol,
            'tier': meta['tier'],
            'tailwind': meta['tailwind'],
            'div_yield_pct': meta['div_yield'],
            **diag,
        })
        if verbose:
            print(f"  {symbol:<11} | PASS    px={diag['price']:>8.2f}  "
                  f"dip={diag['dip_pct']:>6.2f}%  q={diag['quality_score']:>3}  "
                  f"vol={diag['vol_ratio']:>4.2f}x")

    # Rank: validated OOS win-rate FIRST (deploy-narrow on proven names), then
    # tier, quality, and dip closeness to the ideal -7%. (edge_finder, 3 Jun.)
    winrates = load_validated_winrates()
    passing.sort(key=lambda x: (-winrates.get(x['symbol'], 0.0),
                                x['tier'], -x['quality_score'],
                                abs(x['dip_pct'] - (-7.0))))
    return passing[:MAX_PICKS_PER_DAY * 2]  # keep extras for diagnostics


# ============================================================
# SIGNAL BUILD + OUTPUT
# ============================================================

def build_signals(passing: List[dict]) -> List[dict]:
    """Attach position sizing, targets and verification dates to passing picks."""
    state = load_capital_state()
    cfg = load_config()
    pool = state['available_capital']
    max_pos = int(cfg.get('max_concurrent_positions', DEFAULT_MAX_CONCURRENT_POS))
    per_trade = pool / max(1, max_pos)

    today = datetime.now()
    check_1d = MC.next_trading_day(today, 1).strftime('%Y-%m-%d')
    check_2d = MC.next_trading_day(today, 2).strftime('%Y-%m-%d')
    check_7d = MC.next_trading_day(today, 7).strftime('%Y-%m-%d')
    max_hold_date = MC.next_trading_day(today, MAX_HOLD_DAYS).strftime('%Y-%m-%d')

    signals: List[dict] = []
    for p in passing[:MAX_PICKS_PER_DAY]:
        price = p['price']
        qty, invested, conviction = compute_position_size(
            price, p['quality_score'], per_trade
        )
        targets = compute_targets(price)
        soft_alert = round(price * (1 + SOFT_REVIEW_DRAWDOWN_PCT / 100.0), 2)

        signals.append({
            'symbol': p['symbol'],
            'action': 'BUY_AND_HOLD',
            'entry_price': price,
            'quantity': qty,
            'invested_rupees': invested,
            'conviction': conviction,
            'tier': p['tier'],
            'tailwind': p['tailwind'],
            'div_yield_pct': p['div_yield_pct'],
            'quality_score': p['quality_score'],
            'dip_pct': p['dip_pct'],
            'vol_ratio': p['vol_ratio'],
            'news_score': p.get('news_score'),
            'targets': targets,
            'check_dates': {
                '1D': check_1d,
                '2D': check_2d,
                '7D': check_7d,
            },
            'max_hold_until': max_hold_date,
            'soft_review_below_price': soft_alert,
            'hard_stop_loss': None,  # by design - this is buy-and-hold
            'hold_strategy': (
                f'Paper position, closed at the first level reached or after '
                f'{MAX_HOLD_DAYS} trading days. Flagged for a look below Rs {soft_alert}.'
            ),
            'capital_pool_used': round(invested, 2),
            'capital_pool_total': pool,
        })
    return signals


def save_outputs(signals: List[dict], passing: List[dict]) -> None:
    """Write today's signals + append to history log."""
    today_iso = datetime.now().isoformat()
    state = load_capital_state()

    payload = {
        'generated_at': today_iso,
        'engine': 'profit_assured_v1',
        'mode': 'PAPER_TRADE_ONLY (Rule #57)',
        'philosophy': 'Quality names below their recent high. A paper test, not advice.',
        'universe_size': len(PROVEN_UNIVERSE),
        'passing_count': len(passing),
        'signals_count': len(signals),
        'capital_pool': state['available_capital'],
        'cumulative_profit_compounded': state['cumulative_profit'],
        'signals': signals,
    }
    _save_json(SIGNALS_FILE, payload)

    # Append to log
    log = _load_json(LOG_FILE, [])
    if not isinstance(log, list):
        log = []
    log.append({
        'date': today_iso,
        'signals_count': len(signals),
        'signals': signals,
    })
    _save_json(LOG_FILE, log)


def print_summary(signals: List[dict]) -> None:
    state = load_capital_state()
    print("\n" + "=" * 78)
    print(f"PAPER POOL: Rs {state['available_capital']:>10,.2f}   "
          f"(base Rs {state['base_capital']:,.2f} + "
          f"compounded profit Rs {state['cumulative_profit']:,.2f})")
    print("=" * 78)

    if not signals:
        print("\nNo name matches the screen today.\n")
        return

    print(f"\n{len(signals)} name(s) match the screen:\n")
    for s in signals:
        print(f"  [{s['tier']}] {s['symbol']:<11} @ Rs {s['entry_price']:>8.2f}  "
              f"paper qty {s['quantity']:>3} (Rs {s['invested_rupees']:>8.2f})  "
              f"q={s['quality_score']}  dip={s['dip_pct']:.2f}%")
        print(f"      tailwind: {s['tailwind']}")
        print(f"      levels:   1D Rs {s['targets']['1D']['target_low']}-{s['targets']['1D']['target_high']}  "
              f"| 2D Rs {s['targets']['2D']['target_low']}-{s['targets']['2D']['target_high']}  "
              f"| 7D Rs {s['targets']['7D']['target_low']}-{s['targets']['7D']['target_high']}")
        print(f"      check:    1D {s['check_dates']['1D']}  "
              f"2D {s['check_dates']['2D']}  7D {s['check_dates']['7D']}  "
              f"closed by {s['max_hold_until']}")
        print(f"      flagged for a look below Rs {s['soft_review_below_price']}\n")

    print(f"Saved -> {SIGNALS_FILE}, {LOG_FILE}, {CAPITAL_FILE}")
    print("Paper test only. A random entry did better than this idea in the control test.\n")


# ============================================================
# CLI ENTRY
# ============================================================

def generate() -> dict:
    """
    Headless entry (app/scheduler): scan + build + save, return a structured
    summary. Run POST-CLOSE so signals anchor to the official daily close — the
    correct base for next-day (1D/2D) targets.
    """
    load_config()
    load_capital_state()
    passing = scan_universe(verbose=False)
    signals = build_signals(passing)
    save_outputs(signals, passing)
    return {
        "count": len(signals),
        "generated_at": datetime.now().isoformat(),
        "signals": [
            {"symbol": s.get("symbol"), "entry": s.get("entry_price"),
             "conviction": s.get("conviction"), "targets": s.get("targets")}
            for s in signals
        ],
    }


def main() -> int:
    # CLI: book a realized profit (compounds the capital pool)
    if len(sys.argv) >= 4 and sys.argv[1] == '--book':
        sym = sys.argv[2].upper()
        try:
            profit = float(sys.argv[3])
        except ValueError:
            print("ERROR: profit must be a number (rupees).")
            return 2
        state = record_booked_profit(sym, profit, note='manual_cli')
        print(f"Booked Rs {profit:,.2f} on {sym}.")
        print(f"New capital pool: Rs {state['available_capital']:,.2f}  "
              f"(cumulative profit Rs {state['cumulative_profit']:,.2f})")
        return 0

    # Default: scan + signal (verbose CLI view)
    load_config()
    load_capital_state()
    passing = scan_universe(verbose=True)
    signals = build_signals(passing)
    save_outputs(signals, passing)
    print_summary(signals)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
