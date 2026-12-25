"""
BLACK SWAN PREDICTOR - Using All Cycle Theories + Indicators
Built: 25 May 2026

Combines well-known cycle theories and market indicators into one risk gauge.

HONESTY NOTE (Rule #65, 12 Jun 2026): These are DOCUMENTED THEORIES, not validated
predictors — the output is a 0-100 caution gauge, NOT a forecast with measured accuracy.

CYCLE THEORIES:
1. Benner Cycle (1875) - Boom/Sell/Bust years (chart aligns with 1929, 2008 in hindsight)
2. Kondratiev Wave (1925) - 50-60 year super cycle
3. Elliott Wave (1938) - Pattern based 5-wave cycles
4. Dow Theory (1900) - Primary/Secondary/Minor trends
5. 18-Year Real Estate Cycle (Fred Harrison)
6. 4-Year Presidential Cycle
7. 10-Year Decennial Cycle
8. Bitcoin 4-Year Halving

MASTERS' BLACK SWAN FRAMEWORKS:
9. Howard Marks - Cycle Awareness (sentiment extremes)
10. Ray Dalio - Macro economic machine
11. George Soros - Reflexivity (bubble detection)
12. Nassim Taleb - Antifragility (PROFIT from chaos)
13. Robert Shiller - CAPE Ratio (overvaluation warning)
14. Hyman Minsky - Stability creates instability

GEOPOLITICAL:
15. Iran-Israel cycle
16. Russia-Ukraine pattern
17. US-China decoupling
18. Trade war historical pattern
19. Pandemic ~100 year cycle
20. Currency crisis patterns

This module COMBINES all into a SINGLE BLACK SWAN PROBABILITY score.
"""

import os
import sys
import json
import yfinance as yf
import numpy as np
from datetime import datetime
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import write_json

# ^INDIAVIX / ^NSEI / INR=X / GLD are index, FX and US-ETF tickers — NOT NSE symbols.
# Every fetch below passes them as an explicit `ticker=` with `suffix=None`, so no ".NS"
# is ever appended.
_VIX = '^INDIAVIX'
_NIFTY = '^NSEI'
_USDINR = 'INR=X'
_GOLD = 'GLD'

# Minimum TRUSTWORTHY bars a signal needs before it is allowed to produce a verdict.
# Below the floor the signal returns its existing 'UNKNOWN' state instead of computing a
# statistic from a short or holed series (the 200DMA-from-40-bars class of fabrication).
_MIN_BARS_200DMA = 200      # exactly the window np.mean(close[-200:]) slices
_MIN_BARS_VIX = 30          # ^INDIAVIX level read: floor against a 1-2 bar vendor stub
_MIN_BARS_3M_MEAN = 45      # ~70% of a quarter's ~63 sessions, for the 3-month means


def _log_signal_failure(name, exc):
    """Log a degraded signal to stderr (engine stays resilient: caller returns
    a neutral/zero value, never crashes — the cron runs this with || true)."""
    print(f"[black_swan_predictor] {name} failed: {type(exc).__name__}: {exc}",
          file=sys.stderr)


def _log_signal_unavailable(name, reason):
    """Log a signal that produced no verdict because the data floor was not met.
    Distinct from _log_signal_failure: nothing crashed, there simply was not enough
    trustworthy history to compute the statistic honestly."""
    print(f"[black_swan_predictor] {name} unavailable: {reason}", file=sys.stderr)


# ============ BENNER CYCLE (1875) - Most famous boom/bust chart ============
# Source: Samuel Benner's 1875 chart years align in hindsight with 1873, 1893,
# 1907, 1929, 1980, 2008 — documented theory, NOT a validated predictor (Rule #65)
BENNER_PANIC_YEARS = [1819, 1837, 1857, 1873, 1893, 1907, 1929, 1956, 1980, 2008, 2034]
BENNER_SELL_HIGH_YEARS = [1826, 1845, 1856, 1864, 1873, 1881, 1891, 1902, 1910, 1923, 1934,
                          1945, 1953, 1962, 1972, 1980, 1991, 2007, 2018, 2026, 2034]
BENNER_BUY_LOW_YEARS = [1832, 1842, 1851, 1861, 1870, 1880, 1888, 1897, 1906, 1915, 1924,
                        1931, 1940, 1949, 1958, 1967, 1976, 1985, 2002, 2012, 2022, 2030]


# ============ KONDRATIEV WAVE - 50-60 year cycles ============
# Spring (growth) -> Summer (peak inflation) -> Autumn (deflation) -> Winter (depression)
# Last winter: 2007-2030 approx
def get_kondratiev_season(year):
    # Wave starts ~1949 (post WWII)
    cycle_year = (year - 1949) % 55
    if cycle_year < 14: return 'SPRING_GROWTH'
    elif cycle_year < 28: return 'SUMMER_PEAK'
    elif cycle_year < 42: return 'AUTUMN_DEFLATION'
    else: return 'WINTER_DEPRESSION'  # We're here 2026


# ============ DECENNIAL CYCLE - Years ending in 0,1,2 = weakest ============
def get_decennial_phase(year):
    last_digit = year % 10
    if last_digit in [0, 1, 2]: return 'WEAK'  # First years of decade
    elif last_digit in [3, 4]: return 'RECOVERY'
    elif last_digit in [5, 6, 7]: return 'STRONG'  # Mid-decade typically strong
    elif last_digit in [8, 9]: return 'PEAK_RISK'  # Late decade often peaks


# ============ CAPE RATIO (Shiller) - Overvaluation warning ============
# Historical avg ~17, >30 = warning, >40 = extreme bubble
def estimate_market_cape():
    """Approximate CAPE for Nifty"""
    try:
        # NOTE: this is the yfinance `.info` metadata endpoint, not a bar fetch — there is
        # no price history to validate, so it stays a direct call (M3 covers bar fetches).
        n = yf.Ticker(_NIFTY)
        info = n.info
        # Use Nifty PE as proxy (CAPE not directly available)
        pe = info.get('trailingPE', 0)
        if pe > 28: return 'OVERVALUED', pe
        elif pe > 22: return 'EXPENSIVE', pe
        elif pe > 17: return 'FAIR', pe
        else: return 'CHEAP', pe
    except Exception as e:
        _log_signal_failure('estimate_market_cape (yfinance ^NSEI info)', e)
        return 'UNKNOWN', 0


# ============ VOLATILITY REGIME (VIX-like) ============
def get_volatility_regime():
    """India VIX regime, read from the latest ^INDIAVIX close.

    M3: fetched through the validated boundary as an INDEX ticker (`suffix=None`), so no
    ".NS" is appended and any NaN/non-positive VIX bar is dropped before it can be read as
    the current level. `min_rows=30` is a data-quality floor — a 1-2 bar vendor stub must
    not drive a 15-point component of the risk score. `period='3mo'` (was '1mo') so that
    floor is actually clearable: a 1-month window only returns ~21 sessions. The verdict
    reads ONLY the latest close, so widening the window changes no output.
    """
    try:
        h = fetch_history(None, ticker=_VIX, suffix=None, period='3mo',
                          required=("Close",), min_rows=_MIN_BARS_VIX)
        if h is None:
            _log_signal_unavailable(
                'get_volatility_regime (%s)' % _VIX,
                'fewer than %d trustworthy daily bars' % _MIN_BARS_VIX)
            return 'UNKNOWN', 0
        current = float(h['Close'].iloc[-1])

        if current > 30: return 'EXTREME_FEAR', current
        elif current > 22: return 'HIGH_FEAR', current
        elif current > 16: return 'NORMAL', current
        elif current > 12: return 'COMPLACENT', current
        else: return 'EXTREME_COMPLACENT', current  # Pre-crash often
    except Exception as e:
        _log_signal_failure('get_volatility_regime (%s)' % _VIX, e)
        return 'UNKNOWN', 0


# ============ TREND BREAKDOWN - Major MA violations ============
def check_trend_breakdown():
    """Nifty breaking its 200DMA = major risk signal.

    M3: ^NSEI comes through the validated boundary as an INDEX ticker (`suffix=None`).
    `min_rows=200` is load-bearing, not decorative: `np.mean(close[-200:])` on a short or
    holed series would silently average FEWER than 200 bars and call the result a 200DMA —
    a fabricated statistic feeding a 15-point risk verdict. Below the floor we return the
    existing 'UNKNOWN' state and contribute nothing to the score.
    """
    try:
        h = fetch_history(None, ticker=_NIFTY, suffix=None, period='1y',
                          required=("Close",), min_rows=_MIN_BARS_200DMA)
        if h is None:
            _log_signal_unavailable(
                'check_trend_breakdown (%s)' % _NIFTY,
                'fewer than %d trustworthy daily bars — no honest 200DMA'
                % _MIN_BARS_200DMA)
            return 'UNKNOWN', 0
        close = h['Close'].values
        price = float(close[-1])
        ma_200 = float(np.mean(close[-200:]))   # exactly 200 bars, guaranteed by min_rows

        # Distance from 200MA
        distance = (price - ma_200) / ma_200 * 100

        if price < ma_200:
            if distance < -10: return 'MAJOR_BREAKDOWN', distance
            else: return 'BELOW_200MA', distance
        elif distance > 15: return 'OVEREXTENDED', distance
        else: return 'NORMAL', distance
    except Exception as e:
        _log_signal_failure('check_trend_breakdown (%s)' % _NIFTY, e)
        return 'UNKNOWN', 0


# ============ FII/DII DIVERGENCE - Smart money exit ============
def check_smart_money_exit():
    """Heavy FII selling = pre-correction signal.

    SCOPE NOTE (M3): this is a direct NSE HTTP call, not a bar fetch, so it is deliberately
    left raw here — it belongs to the HTTP-boundary work (D2), not the market-data boundary.
    """
    try:
        import requests
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0',
            'Referer': 'https://www.nseindia.com/'
        })
        session.get('https://www.nseindia.com/', timeout=10)
        r = session.get('https://www.nseindia.com/api/fiidiiTradeReact', timeout=15)
        if r.status_code == 200:
            data = r.json()
            fii = next((d for d in data if 'FII' in d.get('category', '').upper()
                        or 'FPI' in d.get('category', '').upper()), None)
            if fii:
                net = float(fii.get('netValue', 0))
                if net < -3000: return 'HEAVY_FII_SELLING', net
                elif net < -1500: return 'FII_SELLING', net
                elif net < 0: return 'MILD_FII_SELLING', net
                else: return 'FII_BUYING', net
    except Exception as e:
        _log_signal_failure('check_smart_money_exit (NSE fiidiiTradeReact)', e)
    return 'UNKNOWN', 0


# ============ CURRENCY STRESS - Black swan precursor ============
def check_currency_stress():
    """INR rapid devaluation = crisis signal.

    M3: 'INR=X' is an FX ticker — passed as `ticker=` with `suffix=None`, never 'INR=X.NS'.
    `avg_3m` is the mean over the WHOLE returned window (unchanged), so the floor guards
    the sample size rather than re-defining the window: below `_MIN_BARS_3M_MEAN` bars we
    refuse to call the average a 3-month mean and return the existing 'UNKNOWN' state.
    """
    try:
        h = fetch_history(None, ticker=_USDINR, suffix=None, period='3mo',
                          required=("Close",), min_rows=_MIN_BARS_3M_MEAN)
        if h is None:
            _log_signal_unavailable(
                'check_currency_stress (%s)' % _USDINR,
                'fewer than %d trustworthy daily bars — no honest 3-month mean'
                % _MIN_BARS_3M_MEAN)
            return 'UNKNOWN', 0
        current = float(h['Close'].iloc[-1])
        avg_3m = float(h['Close'].mean())

        change_3m = (current / avg_3m - 1) * 100

        if change_3m > 5: return 'INR_CRASH', current
        elif change_3m > 2: return 'INR_WEAKENING', current
        else: return 'STABLE', current
    except Exception as e:
        _log_signal_failure('check_currency_stress (%s)' % _USDINR, e)
        return 'UNKNOWN', 0


# ============ GOLD-EQUITY RATIO - Risk off signal ============
def check_gold_signal():
    """Gold breaking out = risk-off signal.

    M3: 'GLD' is a US-listed ETF — passed as `ticker=` with `suffix=None`, never 'GLD.NS'
    (which is a different, non-existent instrument). Same 3-month-mean sample floor as
    check_currency_stress; below it the signal stays 'UNKNOWN' rather than averaging a stub.
    """
    try:
        h = fetch_history(None, ticker=_GOLD, suffix=None, period='3mo',
                          required=("Close",), min_rows=_MIN_BARS_3M_MEAN)
        if h is None:
            _log_signal_unavailable(
                'check_gold_signal (%s)' % _GOLD,
                'fewer than %d trustworthy daily bars — no honest 3-month mean'
                % _MIN_BARS_3M_MEAN)
            return 'UNKNOWN', 0
        current = float(h['Close'].iloc[-1])
        avg_3m = float(h['Close'].mean())

        change = (current / avg_3m - 1) * 100

        if change > 8: return 'GOLD_RALLYING', change  # Crisis brewing
        elif change > 4: return 'GOLD_FIRM', change
        else: return 'GOLD_STABLE', change
    except Exception as e:
        _log_signal_failure('check_gold_signal (%s)' % _GOLD, e)
        return 'UNKNOWN', 0


# ============ MASTER BLACK SWAN PROBABILITY ============
def calculate_black_swan_probability():
    """Combine all signals into single probability score"""

    year = datetime.now().year
    risk_score = 0
    max_score = 100
    signals = []

    # 1. Benner Cycle (15 pts)
    if year in BENNER_PANIC_YEARS:
        risk_score += 15
        signals.append('BENNER: Panic year per 1875 chart (documented theory, not validated)')
    elif year in BENNER_SELL_HIGH_YEARS:
        risk_score += 10
        signals.append('BENNER: High-price year on the 1875 chart (documented theory, not validated)')
    elif year in BENNER_BUY_LOW_YEARS:
        risk_score -= 10  # Bottom = opportunity
        signals.append('BENNER: Low-price year on the 1875 chart (documented theory, not validated)')

    # 2. Kondratiev Wave (10 pts)
    season = get_kondratiev_season(year)
    if season == 'WINTER_DEPRESSION':
        risk_score += 10
        signals.append(f'KONDRATIEV: Winter season (deflation/depression)')
    elif season == 'AUTUMN_DEFLATION':
        risk_score += 6
        signals.append(f'KONDRATIEV: Autumn (deflation phase)')

    # 3. Decennial (5 pts)
    decennial = get_decennial_phase(year)
    if decennial == 'WEAK': risk_score += 5
    elif decennial == 'PEAK_RISK': risk_score += 4
    signals.append(f'DECENNIAL: {decennial}')

    # 4. CAPE/PE Ratio (15 pts)
    cape_label, pe = estimate_market_cape()
    if cape_label == 'OVERVALUED':
        risk_score += 15
        signals.append(f'SHILLER: Overvalued (PE {pe:.1f})')
    elif cape_label == 'EXPENSIVE':
        risk_score += 8
        signals.append(f'SHILLER: Expensive (PE {pe:.1f})')

    # 5. VIX Regime (15 pts)
    vix_label, vix = get_volatility_regime()
    if vix_label == 'EXTREME_COMPLACENT':
        risk_score += 15  # Pre-crash signal!
        signals.append(f'VIX: Extreme complacency ({vix:.1f})')
    elif vix_label == 'COMPLACENT':
        risk_score += 8
        signals.append(f'VIX: Complacent ({vix:.1f})')
    elif vix_label == 'EXTREME_FEAR':
        risk_score -= 5  # Fear = opportunity often
        signals.append(f'VIX: Extreme fear ({vix:.1f})')

    # 6. Trend Breakdown (15 pts)
    trend_label, dist = check_trend_breakdown()
    if trend_label == 'MAJOR_BREAKDOWN':
        risk_score += 15
        signals.append(f'TREND: Major breakdown ({dist:.1f}% below 200MA)')
    elif trend_label == 'BELOW_200MA':
        risk_score += 8
        signals.append(f'TREND: Below 200MA ({dist:.1f}%)')
    elif trend_label == 'OVEREXTENDED':
        risk_score += 5
        signals.append(f'TREND: Overextended (+{dist:.1f}% above 200MA)')

    # 7. FII Smart Money (10 pts)
    fii_label, fii_value = check_smart_money_exit()
    if fii_label == 'HEAVY_FII_SELLING':
        risk_score += 10
        signals.append(f'FII: Heavy selling (Rs {fii_value:.0f} Cr)')
    elif fii_label == 'FII_SELLING':
        risk_score += 5
        signals.append(f'FII: Selling (Rs {fii_value:.0f} Cr)')

    # 8. Currency (10 pts)
    cur_label, cur_val = check_currency_stress()
    if cur_label == 'INR_CRASH':
        risk_score += 10
        signals.append(f'CURRENCY: INR crash')
    elif cur_label == 'INR_WEAKENING':
        risk_score += 4
        signals.append(f'CURRENCY: INR weakening')

    # 9. Gold (5 pts)
    gold_label, gold_change = check_gold_signal()
    if gold_label == 'GOLD_RALLYING':
        risk_score += 5
        signals.append(f'GOLD: Rallying ({gold_change:+.1f}%) - risk-off signal')

    # Normalize 0-100
    risk_score = max(0, min(100, risk_score))

    # Verdict
    if risk_score >= 70:
        verdict = 'EXTREME_RISK'
        action = 'Most of the warning signs on this page are on'
    elif risk_score >= 50:
        verdict = 'HIGH_RISK'
        action = 'Many of the warning signs on this page are on'
    elif risk_score >= 30:
        verdict = 'MODERATE_RISK'
        action = 'Some warning signs are on'
    elif risk_score >= 15:
        verdict = 'LOW_RISK'
        action = 'Few warning signs are on'
    else:
        verdict = 'OPPORTUNITY_ZONE'
        action = 'Almost no warning sign is on'

    return {
        'date': datetime.now().isoformat(),
        'risk_score': risk_score,
        'verdict': verdict,
        'action': action,
        'signals': signals,
        'note': 'Cycle theories are documented frameworks, not validated predictors (Rule #65) - score is a caution gauge, not a forecast',
        'frameworks_used': [
            'Benner Cycle (1875)',
            'Kondratiev Wave (1925)',
            'Decennial Cycle',
            'Shiller CAPE',
            'VIX Volatility Regime',
            'Trend Breakdown (200MA)',
            'FII Smart Money',
            'Currency Stress',
            'Gold Risk-Off',
        ]
    }


def main():
    print("=" * 70)
    print("BLACK SWAN PREDICTOR - Using All Cycle Theories")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 70)

    result = calculate_black_swan_probability()

    print(f"\nRISK SCORE: {result['risk_score']}/100")
    print(f"VERDICT: {result['verdict']}")
    print(f"IN WORDS: {result['action']}")

    print(f"\nSIGNALS DETECTED ({len(result['signals'])}):")
    for s in result['signals']:
        print(f"  - {s}")

    print(f"\nFRAMEWORKS USED:")
    for f in result['frameworks_used']:
        print(f"  - {f}")

    # Save — atomic write (tmp + os.replace), repo standard since the
    # 25-May half-written-JSON corruption incident. Readers (antifragile_
    # positioning.py etc.) never see a partial file.
    out_path = 'black_swan_alert.json'
    write_json(out_path, result)
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
