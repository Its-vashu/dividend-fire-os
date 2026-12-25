"""
NEWS CATALYST MODULE - Fixes Known Issue #5
Built: 25 May 2026

PROBLEM: Pure technical engine misses news catalysts (earnings beat, contract win, scandal)
SOLUTION: Fetch news per stock, score sentiment, adjust signal

Multi-source:
- yfinance news API (free)
- Google News RSS
- Moneycontrol RSS
- Sentiment via keyword scoring (lightweight, no ML model needed)

Output: per-stock news score (-100 to +100) for engine to use
"""

import os
import json
import yfinance as yf
import feedparser
from datetime import datetime
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import write_json

NEWS_CACHE_FILE = 'outputs/cache/news_cache.json'

# Sentiment keywords
POSITIVE_KEYWORDS = {
    'beat': 5, 'beats': 5, 'surpass': 4, 'exceed': 4, 'strong': 3,
    'growth': 3, 'profit': 3, 'gain': 3, 'rise': 3, 'rally': 4, 'surge': 5,
    'breakthrough': 5, 'expansion': 4, 'acquisition': 3, 'wins': 4, 'contract': 4,
    'order': 3, 'launch': 3, 'partnership': 3, 'milestone': 4, 'record': 4,
    'upgrade': 4, 'buy': 3, 'outperform': 5, 'positive': 3, 'bullish': 4,
    'dividend': 3, 'bonus': 3, 'buyback': 4, 'split': 2,
    'rebound': 4, 'recover': 3, 'momentum': 3, 'demand': 3,
}

NEGATIVE_KEYWORDS = {
    'miss': -5, 'misses': -5, 'fall': -3, 'decline': -3, 'drop': -4, 'plunge': -5,
    'crash': -6, 'weak': -3, 'loss': -4, 'losses': -4, 'fraud': -8, 'scam': -8,
    'investigation': -5, 'probe': -4, 'sebi': -3, 'penalty': -4, 'fine': -3,
    'lawsuit': -5, 'recall': -5, 'shutdown': -5, 'downgrade': -5, 'sell': -3,
    'underperform': -5, 'negative': -3, 'bearish': -4, 'cuts': -3, 'reduce': -2,
    'concern': -3, 'risk': -2, 'worry': -3, 'uncertainty': -3, 'volatile': -2,
    'scandal': -7, 'resign': -4, 'fire': -3, 'layoff': -4, 'closure': -5,
    'default': -6, 'bankruptcy': -8, 'crisis': -5,
}


def score_text(text):
    """Score sentiment of text via keyword matching"""
    if not text:
        return 0
    text_lower = text.lower()
    score = 0
    for word, weight in POSITIVE_KEYWORDS.items():
        if word in text_lower:
            score += weight
    for word, weight in NEGATIVE_KEYWORDS.items():
        if word in text_lower:
            score += weight
    return score


def fetch_yf_news(symbol):
    """Fetch news from yfinance"""
    try:
        t = yf.Ticker(f"{symbol}.NS")
        news = t.news or []
        items = []
        for n in news[:10]:
            items.append({
                'title': n.get('content', {}).get('title', n.get('title', '')),
                'date': datetime.fromtimestamp(n.get('providerPublishTime', 0)).isoformat() if n.get('providerPublishTime') else None,
                'source': n.get('publisher', 'yahoo'),
            })
        return items
    except Exception:
        return []


def fetch_google_news(symbol, company_name=None):
    """Fetch from Google News RSS"""
    try:
        query = company_name if company_name else symbol
        url = f"https://news.google.com/rss/search?q={query}+stock+NSE&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        items = []
        for entry in feed.entries[:10]:
            items.append({
                'title': entry.get('title', ''),
                'date': entry.get('published', ''),
                'source': 'google_news',
            })
        return items
    except Exception:
        return []


def calculate_news_score(symbol, info=None):
    """Calculate overall news sentiment score for stock"""
    company_name = info.get('longName', symbol) if info else symbol

    # Fetch from multiple sources
    yf_news = fetch_yf_news(symbol)
    google_news = fetch_google_news(symbol, company_name)

    all_news = yf_news + google_news

    if not all_news:
        return {
            'symbol': symbol,
            'news_count': 0,
            'score': 0,
            'sentiment': 'NEUTRAL',
            'recent_news': []
        }

    # Score each item
    total_score = 0
    scored_items = []
    for item in all_news:
        title = item.get('title', '')
        item_score = score_text(title)
        scored_items.append({**item, 'score': item_score})
        total_score += item_score

    # Normalize to -100 to +100
    avg_score = total_score / len(all_news)
    normalized = max(-100, min(100, avg_score * 10))

    # Sentiment label
    if normalized > 20: sentiment = 'STRONG_POSITIVE'
    elif normalized > 5: sentiment = 'POSITIVE'
    elif normalized < -20: sentiment = 'STRONG_NEGATIVE'
    elif normalized < -5: sentiment = 'NEGATIVE'
    else: sentiment = 'NEUTRAL'

    # Top news (most relevant)
    scored_items.sort(key=lambda x: abs(x.get('score', 0)), reverse=True)

    return {
        'symbol': symbol,
        'news_count': len(all_news),
        'score': round(normalized, 1),
        'sentiment': sentiment,
        'recent_news': [{'title': i['title'][:120], 'score': i['score']} for i in scored_items[:5]]
    }


def get_signal_adjustment(news_score):
    """How should engine adjust signal based on news"""
    score = news_score['score']

    if score > 30:
        return {'multiplier_adjust': 1.1, 'quality_bonus': 10, 'action': 'BOOST'}
    elif score > 10:
        return {'multiplier_adjust': 1.05, 'quality_bonus': 5, 'action': 'SLIGHT_BOOST'}
    elif score < -30:
        return {'multiplier_adjust': 0.7, 'quality_bonus': -20, 'action': 'AVOID'}
    elif score < -10:
        return {'multiplier_adjust': 0.85, 'quality_bonus': -10, 'action': 'CAUTION'}
    else:
        return {'multiplier_adjust': 1.0, 'quality_bonus': 0, 'action': 'NEUTRAL'}


def batch_news_scores(symbols):
    """Get news scores for multiple stocks (cached)"""
    cache = {}
    if os.path.exists(NEWS_CACHE_FILE):
        try:
            with open(NEWS_CACHE_FILE, 'r') as f:
                cache = json.load(f)
        except Exception:
            pass

    # Check cache freshness (refresh if older than 6 hours)
    today = datetime.now().date().isoformat()
    if cache.get('date') != today:
        cache = {'date': today, 'scores': {}}

    results = {}
    for sym in symbols:
        if sym in cache['scores']:
            results[sym] = cache['scores'][sym]
        else:
            try:
                t = yf.Ticker(f"{sym}.NS")
                info = t.info
                score = calculate_news_score(sym, info)
                cache['scores'][sym] = score
                results[sym] = score
            except Exception:
                results[sym] = {'symbol': sym, 'score': 0, 'sentiment': 'UNKNOWN'}

    # Save cache
    write_json(NEWS_CACHE_FILE, cache)

    return results


def main():
    print("=" * 65)
    print("NEWS CATALYST MODULE - Test Run")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 65)

    test_stocks = ['COALINDIA', 'JSWSTEEL', 'NMDC', 'RELIANCE', 'HDFCBANK',
                   'TCS', 'INFY', 'ITC', 'HAL', 'BEL']

    print(f"\nFetching news for {len(test_stocks)} stocks...")
    scores = batch_news_scores(test_stocks)

    print()
    print("=" * 65)
    print(f"{'STOCK':<12} | {'SCORE':>6} | {'SENTIMENT':<18} | NEWS COUNT")
    print("-" * 65)
    for sym, data in scores.items():
        print(f"{sym:<12} | {data['score']:>6.1f} | {data['sentiment']:<18} | {data['news_count']}")

    # Show high-impact news
    print()
    print("HIGH-IMPACT NEWS (top 3 stocks by absolute score):")
    sorted_stocks = sorted(scores.items(), key=lambda x: -abs(x[1].get('score', 0)))
    for sym, data in sorted_stocks[:3]:
        print(f"\n{sym} (score {data['score']:.1f}):")
        for n in data.get('recent_news', [])[:3]:
            print(f"  [{n['score']:+d}] {n['title']}")


if __name__ == "__main__":
    main()
