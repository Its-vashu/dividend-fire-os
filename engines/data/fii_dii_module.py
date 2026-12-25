"""
FII/DII FLOWS - Fixes Known Issue #8
Built: 25 May 2026

PROBLEM: Heavy FII selling = stock decline regardless of fundamentals
SOLUTION: Track daily FII/DII activity, adjust signals based on flow direction

Data sources:
- NSE official: https://www.nseindia.com/api/fiidiiTradeReact
- Moneycontrol RSS for narrative
- Backup: yfinance institutional holding
"""

import os
import json
from datetime import datetime
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import write_json
from shared.http_fetch import get_json
from shared.market_data import fetch_history

FII_CACHE_FILE = 'outputs/cache/fii_dii_cache.json'

# NSE HTTP (D2 boundary). The homepage GET is the cookie handshake NSE requires before it
# will serve /api/* — keep it, and keep retries LOW: hammering NSE hardens the IP block.
NSE_HOME_URL = 'https://www.nseindia.com/'
NSE_FII_DII_URL = 'https://www.nseindia.com/api/fiidiiTradeReact'
NSE_TIMEOUT = 15
NSE_RETRIES = 1
NSE_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer': 'https://www.nseindia.com/',
}

# Flow thresholds (Rs Crore)
FLOW_STRONG = 1500       # net flow above this = strong
FLOW_MILD = 500          # net flow above this = mild
FII_DIVERGENCE = 1500    # opposite-direction FII/DII flow this heavy negates the net label
FII_TOLERANCE = 500      # mild opposite-direction FII flow downgrades STRONG to mild

# Rolling history (ADDED 12 Jun 2026 - trends were always 0 with 1-day cache)
HISTORY_MAX_DAYS = 30    # daily {date, fii_net, dii_net} entries kept in cache
TREND_DAYS = 5           # days summed for fii_trend_5d / dii_trend_5d
TREND_MIN_DAYS = 2       # below this, trends fall back to 0 (old behavior)


def classify_flow_sentiment(fii_net, dii_net):
    """Direction-aware flow sentiment (FIXED 12 Jun 2026).

    OLD BUG: classified on net = FII + DII alone. On 10 Jun 2026:
    FII -4,566 Cr (heavy FOREIGN SELLING) + DII +6,159 Cr = net +1,593
    => wrongly labeled STRONG_BUYING (multiplier 1.05) while
    black_swan_predictor treated the same FII selling as crash risk.

    FIX: FII heavy selling absorbed by DII is NOT a strong-buy tailwind.
    STRONG_BUYING now requires net > FLOW_STRONG AND FII > -FII_TOLERANCE.
    Heavy divergence gets its own labels (neutral-ish multipliers):
    - FII_SELLING_DII_ABSORBING (net positive, FII < -1500 Cr) -> 0.95
    - DII_SELLING_FII_ABSORBING (net negative, FII > +1500 Cr) -> 1.0

    Returns dict with: sentiment, signal_multiplier, recommendation.
    """
    total_flow = fii_net + dii_net

    if total_flow > FLOW_MILD:
        if fii_net < -FII_DIVERGENCE:
            return {
                'sentiment': 'FII_SELLING_DII_ABSORBING',
                'signal_multiplier': 0.95,
                'recommendation': 'FII sold, DII bought about as much (not a tailwind)',
            }
        if total_flow > FLOW_STRONG and fii_net > -FII_TOLERANCE:
            sentiment = 'STRONG_BUYING'
        else:
            sentiment = 'POSITIVE'  # net strong but FII mildly negative => downgrade
        return {
            'sentiment': sentiment,
            'signal_multiplier': 1.05,
            'recommendation': 'More buying than selling overall',
        }

    if total_flow < -FLOW_MILD:
        if fii_net > FII_DIVERGENCE:
            return {
                'sentiment': 'DII_SELLING_FII_ABSORBING',
                'signal_multiplier': 1.0,
                'recommendation': 'DII sold, FII bought about as much',
            }
        if total_flow < -FLOW_STRONG and fii_net < FII_TOLERANCE:
            sentiment = 'STRONG_SELLING'
        else:
            sentiment = 'NEGATIVE'  # net weak-negative OR FII mildly buying => downgrade
        return {
            'sentiment': sentiment,
            'signal_multiplier': 0.85,
            'recommendation': 'More selling than buying overall',
        }

    return {
        'sentiment': 'NEUTRAL',
        'signal_multiplier': 1.0,
        'recommendation': 'Buying and selling were about equal',
    }


def update_flow_history(history, date, fii_net, dii_net):
    """Append/replace one day's entry in the rolling history (idempotent per date).

    Re-runs on the same date REPLACE the entry instead of duplicating it.
    Keeps the last HISTORY_MAX_DAYS entries sorted by date ascending.
    Returns a new list (input is not mutated).
    """
    entries = [e for e in (history or []) if e.get('date') != date]
    entries.append({'date': date, 'fii_net': fii_net, 'dii_net': dii_net})
    entries.sort(key=lambda e: e.get('date', ''))
    return entries[-HISTORY_MAX_DAYS:]


def compute_flow_trends(history):
    """(fii_trend_5d, dii_trend_5d) = SUM of last TREND_DAYS available days (Rs Cr).

    Sum (not average) keeps the same Rs-Crore scale as fii_net/dii_net -
    downstream (mega_top50_engine, master_daily_log) only logs these today.
    Falls back to (0, 0) when fewer than TREND_MIN_DAYS days exist
    (exact pre-history behavior).
    """
    entries = sorted(history or [], key=lambda e: e.get('date', ''))
    if len(entries) < TREND_MIN_DAYS:
        return 0, 0
    recent = entries[-TREND_DAYS:]
    fii_5d = round(sum(float(e.get('fii_net', 0) or 0) for e in recent), 2)
    dii_5d = round(sum(float(e.get('dii_net', 0) or 0) for e in recent), 2)
    return fii_5d, dii_5d


def parse_nse_date(raw):
    """NSE reports trade dates like '12-Jun-2026' -> ISO '2026-06-12'.

    Returns None if unparseable (caller falls back to calendar today).
    Using the NSE trade date keeps weekend/holiday re-runs from logging
    the same trading day's flows under two calendar dates.
    """
    try:
        return datetime.strptime(str(raw).strip(), '%d-%b-%Y').date().isoformat()
    except Exception:
        return None


def fetch_nse_fii_dii():
    """Official FII/DII rows from NSE, or None. Never raises (D2 boundary).

    The same UA/Referer handshake as before, with the homepage warm-up that hands out the
    cookies NSE checks. None means NO DATA — the caller must NOT invent zero flows from it.
    """
    data = get_json(NSE_FII_DII_URL, timeout=NSE_TIMEOUT, retries=NSE_RETRIES,
                    headers=NSE_HEADERS, warmup_urls=(NSE_HOME_URL,))
    if data is None:
        return None
    return parse_nse_data(data)


def parse_nse_data(data):
    """PURE. NSE /api/fiidiiTradeReact payload -> [{category, date, buy/sell/net_value}].

    Returns None for anything unusable (empty, wrong shape, non-numeric values) — the
    SAME whole-payload rejection the old try/except in fetch_nse_fii_dii produced, kept
    here now that the HTTP call lives behind the boundary. Never raises, never guesses a
    number: a payload we cannot read is no data, not zero flows.
    """
    if not data or not isinstance(data, list):
        return None

    parsed = []
    try:
        for item in data:
            parsed.append({
                'category': item.get('category', ''),
                'date': item.get('date', ''),
                'buy_value': float(item.get('buyValue', 0) or 0),
                'sell_value': float(item.get('sellValue', 0) or 0),
                'net_value': float(item.get('netValue', 0) or 0),
            })
    except (AttributeError, TypeError, ValueError):
        return None
    return parsed


def fetch_alternate_source():
    """Backup: yfinance Nifty volume proxy, through the A2 bars boundary.

    fetch_history validates before we ever aggregate: rows with a non-finite Volume are
    dropped and <2 surviving rows returns None (the old `len(h) < 2` guard), so the mean
    below can no longer come out NaN. `suffix=None` because ^NSEI takes no .NS.
    Note this is only a VOLUME proxy — it never sets fii_net/dii_net.
    """
    h = fetch_history('^NSEI', period='5d', suffix=None,
                      required=('Volume',), min_rows=2)
    if h is None:
        return None

    recent_vol = h['Volume'].iloc[-1]
    avg_vol = h['Volume'].mean()

    return {
        'recent_nifty_volume': float(recent_vol),
        'avg_nifty_volume': float(avg_vol),
        'volume_signal': 'HIGH' if recent_vol > avg_vol * 1.3 else 'NORMAL'
    }


def get_flow_sentiment():
    """Overall FII/DII sentiment"""
    cache = {}
    if os.path.exists(FII_CACHE_FILE):
        try:
            with open(FII_CACHE_FILE, 'r') as f:
                cache = json.load(f)
        except Exception:
            pass

    history = cache.get('history') if isinstance(cache.get('history'), list) else []

    today = datetime.now().date().isoformat()
    if cache.get('date') == today and cache.get('data'):
        return cache['data']

    # Try NSE first
    nse_data = fetch_nse_fii_dii()

    flow_summary = {
        'date': today,
        'fii_net': 0,
        'dii_net': 0,
        'fii_trend_5d': 0,
        'dii_trend_5d': 0,
        'sentiment': 'NEUTRAL',
        'source': 'unknown',
        'recommendation': 'No flow data today'
    }

    if nse_data:
        flow_summary['source'] = 'NSE_OFFICIAL'
        entry_date = today

        # Latest FII
        fii = [d for d in nse_data if 'FII' in d['category'].upper() or 'FPI' in d['category'].upper()]
        if fii:
            flow_summary['fii_net'] = fii[0]['net_value']
            entry_date = parse_nse_date(fii[0].get('date')) or entry_date

        # Latest DII
        dii = [d for d in nse_data if 'DII' in d['category'].upper()]
        if dii:
            flow_summary['dii_net'] = dii[0]['net_value']

        # Rolling history append (idempotent per trade date, real data only)
        history = update_flow_history(
            history, entry_date, flow_summary['fii_net'], flow_summary['dii_net'])

        # Combined (direction-aware - see classify_flow_sentiment)
        flow_summary.update(classify_flow_sentiment(
            flow_summary['fii_net'], flow_summary['dii_net']))
    else:
        # Fallback
        alt = fetch_alternate_source()
        if alt:
            flow_summary['source'] = 'YFINANCE_PROXY'
            flow_summary['recommendation'] = f"Volume {alt['volume_signal']}"

    # No NSE data -> neutral defaults (NSE path already classified above)
    if 'signal_multiplier' not in flow_summary:
        flow_summary['recommendation'] = 'No official flow data today'
        flow_summary['signal_multiplier'] = 1.0

    # Trends from rolling history (0 fallback when <2 days, as before)
    flow_summary['fii_trend_5d'], flow_summary['dii_trend_5d'] = \
        compute_flow_trends(history)

    # Save cache (top-level keys 'date' + 'data' unchanged; 'history' added)
    write_json(FII_CACHE_FILE, {'date': today, 'data': flow_summary, 'history': history})

    return flow_summary


def main():
    print("=" * 60)
    print("FII/DII FLOW MODULE")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 60)

    flow = get_flow_sentiment()

    print(f"\nSource: {flow['source']}")
    print(f"Sentiment: {flow['sentiment']}")
    print(f"FII Net (today): Rs {flow['fii_net']:.0f} Cr")
    print(f"DII Net (today): Rs {flow['dii_net']:.0f} Cr")
    print(f"FII 5D trend (sum): Rs {flow.get('fii_trend_5d', 0):.0f} Cr")
    print(f"DII 5D trend (sum): Rs {flow.get('dii_trend_5d', 0):.0f} Cr")
    print(f"\nIn words: {flow['recommendation']}")
    if 'signal_multiplier' in flow:
        print(f"Signal multiplier: {flow['signal_multiplier']}")


if __name__ == "__main__":
    main()
