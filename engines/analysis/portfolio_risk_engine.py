"""
PORTFOLIO RISK DASHBOARD - Real-Time Health Monitor
Built: 26 May 2026 | Rule #67

USER REQUIREMENT:
- Early warning system for portfolio risks
- Multi-metric dashboard (beta, Sharpe, drawdown, correlation)
- Sector concentration alerts
- Black swan exposure tracking

METRICS CALCULATED:
1. Portfolio Beta (vs Nifty)
2. Sharpe Ratio (risk-adjusted return)
3. Sortino Ratio (downside only)
4. Maximum Drawdown
5. Value at Risk (VaR 95%)
6. Correlation Matrix between holdings
7. Sector Concentration
8. Single-stock concentration
9. Currency exposure (INR/USD)
10. Crisis stress test (-30% scenario)

RED FLAGS DETECTED:
- Single stock > 15% of portfolio
- Sector > 35% concentration
- Beta > 1.3 (high vol)
- Avg correlation > 0.7 (no diversification)
- Drawdown > 25%
- Sharpe < 0.5 (poor risk-adjusted)
"""

import json
import os
from datetime import datetime
import numpy as np
import pandas as pd
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.canonical import meta_block
from shared.market_data import fetch_history
from shared.paths import write_json
# Permanently-unpriceable holdings (delisted / CIRP). SINGLE source — do not hand-copy.
# These must not be counted as a fetch OUTAGE: see the coverage gate below.
try:
    from shared.event_universe import EXCLUDED_HOLDINGS
except Exception:                                  # pragma: no cover - defensive
    EXCLUDED_HOLDINGS = {}

PORTFOLIO_FILE = 'portfolio_config.json'  # User's holdings (repo root)
OUTPUT_FILE = 'outputs/reports/portfolio_risk.json'

# A symbol needs MORE than 30 daily bars before its returns are allowed into the
# covariance / beta / correlation maths (the beta path itself demands >30 overlapping
# days). Expressed as a min_rows floor at the fetch boundary so a series that is only
# long enough AFTER counting corrupt rows can never sneak in.
MIN_BARS = 31


# Broker suffixes appended to symbols in portfolio_config.json (same stock held
# in multiple brokers). Strip them so they map to a real NSE ticker + aggregate.
_BROKER_SUFFIXES = ('_GROWW', '_PAYTM', '_DHAN', '_INDMONEY', '_ZERODHA')
# Messy / split tickers -> canonical NSE symbol.
_SYMBOL_FIX = {
    'REC': 'RECLTD',
    'TATAMOTORS_PV': 'TATAMOTORS', 'TATAMOTORS_CV': 'TATAMOTORS',
}


def _normalize_symbol(sym: str) -> str:
    s = (sym or "").upper().strip()
    for suf in _BROKER_SUFFIXES:
        if s.endswith(suf):
            s = s[: -len(suf)]
    return _SYMBOL_FIX.get(s, s)


def load_portfolio():
    """
    Load the owner's REAL holdings from the SINGLE source of truth: holdings.json
    (shared.holdings_store), the lot store the dashboard edits.

    There is deliberately no second path:

      * no fallback to the LEGACY portfolio_config.json. Two live sources for "what do I
        own" can disagree, so a momentarily-unreadable store would silently produce
        DIFFERENT risk metrics with no signal. Rule #66 says the broker-backed store is the
        authority — so it is the only source.
      * no sample/invented portfolio. It would flow into portfolio_risk.json, a CORE
        artifact. Inventing data is never an acceptable degradation (Rule #1/#30).

    Returns [] when the store is empty/unreadable — callers must treat that as "no data"
    and say so, never as "no risk".
    """
    try:
        from shared import holdings_store as _hs
        lots = _hs.load_lots()
    except Exception as e:
        print(f"holdings store unreadable: {type(e).__name__}: {e}")
        return []
    if not lots:
        print("No holdings in holdings.json — refusing to invent a sample portfolio.")
        return []
    return _hs.as_holdings(lots)


SECTOR_MAP = {
    'COALINDIA': 'ENERGY', 'ONGC': 'ENERGY', 'BPCL': 'ENERGY', 'IOC': 'ENERGY',
    'GAIL': 'ENERGY', 'RELIANCE': 'ENERGY', 'PETRONET': 'ENERGY',
    'NTPC': 'POWER', 'POWERGRID': 'POWER', 'PFC': 'POWER', 'RECLTD': 'POWER',
    'TATAPOWER': 'POWER', 'ADANIPOWER': 'POWER',
    'HDFCBANK': 'BANKING', 'ICICIBANK': 'BANKING', 'AXISBANK': 'BANKING', 'SBIN': 'BANKING',
    'KOTAKBANK': 'BANKING', 'INDUSINDBK': 'BANKING',
    'ITC': 'FMCG', 'HINDUNILVR': 'FMCG', 'NESTLEIND': 'FMCG', 'BRITANNIA': 'FMCG',
    'TATAMOTORS': 'AUTO', 'MARUTI': 'AUTO', 'M&M': 'AUTO', 'BAJAJ-AUTO': 'AUTO',
    'TATASTEEL': 'METAL', 'JSWSTEEL': 'METAL', 'HINDALCO': 'METAL', 'VEDL': 'METAL',
    'HAL': 'DEFENSE', 'BEL': 'DEFENSE', 'BDL': 'DEFENSE', 'MAZDOCK': 'DEFENSE',
    'BHARTIARTL': 'TELECOM', 'IDEA': 'TELECOM',
    'TCS': 'IT', 'INFY': 'IT', 'HCLTECH': 'IT', 'WIPRO': 'IT', 'TECHM': 'IT',
    'SUNPHARMA': 'PHARMA', 'DRREDDY': 'PHARMA', 'CIPLA': 'PHARMA',
    'TITAN': 'CONSUMER', 'ASIANPAINT': 'CONSUMER', 'PIDILITIND': 'CHEMICAL',
    'HINDZINC': 'METAL', 'HINDUNILVR': 'FMCG',
    # mid and small caps, so that sector concentration is accurate for them too
    'COFORGE': 'IT', 'CYIENT': 'IT', 'KPITTECH': 'IT', 'MPHASIS': 'IT', 'PERSISTENT': 'IT',
    'AFFLE': 'IT', 'CARTRADE': 'IT', 'INDIAMART': 'IT', 'JUSTDIAL': 'IT', 'NAUKRI': 'IT',
    'AARTIIND': 'CHEMICAL', 'ATUL': 'CHEMICAL', 'DEEPAKNTR': 'CHEMICAL', 'SRF': 'CHEMICAL',
    'ASTRAL': 'INDUSTRIAL', 'FINPIPE': 'INDUSTRIAL', 'PRINCEPIPE': 'INDUSTRIAL',
    'SUPREMEIND': 'INDUSTRIAL',
    'BOSCHLTD': 'AUTO', 'EXIDEIND': 'AUTO', 'MRF': 'AUTO', 'TVSMOTOR': 'AUTO',
    'INDHOTEL': 'TRAVEL', 'INDIGO': 'TRAVEL', 'IRCTC': 'TRAVEL',
    'DMART': 'RETAIL', 'TRENT': 'RETAIL', 'VAIBHAVGBL': 'RETAIL',
    'AAVAS': 'FINANCE', 'APTUS': 'FINANCE', 'CANFINHOME': 'FINANCE', 'LICHSGFIN': 'FINANCE',
    'HDFCLIFE': 'INSURANCE', 'ICICIGI': 'INSURANCE', 'LICI': 'INSURANCE', 'SBILIFE': 'INSURANCE',
    'DABUR': 'FMCG', 'MARICO': 'FMCG', 'MCDOWELL-N': 'FMCG', 'VBL': 'FMCG',
    # invented companies of the demo (demo/market.py)
    'DEMOPOWER': 'POWER', 'DEMOGAS': 'ENERGY', 'DEMOBANK': 'BANKING', 'DEMOSOAP': 'FMCG',
    'DEMOSOFT': 'IT', 'DEMOPHARMA': 'PHARMA', 'DEMOSTEEL': 'METAL', 'DEMOTYRES': 'AUTO',
}


def fetch_price_history(symbols, period='1y'):
    """{symbol: clean Close series} for the symbols that returned trustworthy data.

    Index symbols (e.g. ^NSEI) must NOT get the .NS suffix — appending it gives
    '^NSEI.NS' which returns no data and silently zeroed the beta calc. (Fixed
    3 Jun 2026.)

    Routed through the validated read boundary (shared.market_data).
    Only `Close` is consumed here, so `required=("Close",)`; a NaN/inf/non-positive
    close is dropped at the boundary instead of poisoning the covariance matrix, and
    a series left with <= 30 usable bars comes back as None. A None is a SKIP — the
    symbol is simply absent from the result, exactly as before, and its holding is
    then skipped in calculate_metrics rather than contributing a zero.
    """
    data = {}
    for sym in symbols:
        h = fetch_history(sym, period=period,
                          ticker=sym if sym.startswith('^') else None,
                          required=("Close",), min_rows=MIN_BARS)
        if h is None:
            continue
        data[sym] = h['Close']
    return data


def calculate_metrics(portfolio):
    """Calculate all risk metrics"""
    symbols = [h['symbol'] for h in portfolio]
    if not symbols:
        return None

    # Fetch data
    print(f"Fetching price data for {len(symbols)} stocks...")
    price_data = fetch_price_history(symbols)
    nifty_data = fetch_price_history(['^NSEI'])

    if not price_data:
        return None

    # Build holdings with current prices
    enriched = []
    total_value = 0
    total_invested = 0
    for h in portfolio:
        sym = h['symbol']
        if sym not in price_data:
            continue
        curr = float(price_data[sym].iloc[-1])
        value = h['shares'] * curr
        invested = h['shares'] * h['avg_price']
        gain = value - invested
        h_enriched = {
            'symbol': sym,
            'sector': SECTOR_MAP.get(sym, 'OTHER'),
            'shares': h['shares'],
            'avg_price': h['avg_price'],
            'current_price': round(curr, 2),
            'current_value': round(value, 2),
            'invested': round(invested, 2),
            'gain': round(gain, 2),
            'gain_pct': round((gain/invested * 100) if invested > 0 else 0, 2),
        }
        enriched.append(h_enriched)
        total_value += value
        total_invested += invested

    # Concentration analysis
    for h in enriched:
        h['weight_pct'] = round(h['current_value'] / total_value * 100, 2) if total_value > 0 else 0

    # Sector concentration
    sector_concentration = {}
    for h in enriched:
        sec = h['sector']
        if sec not in sector_concentration:
            sector_concentration[sec] = {'value': 0, 'pct': 0, 'stocks': []}
        sector_concentration[sec]['value'] += h['current_value']
        sector_concentration[sec]['stocks'].append(h['symbol'])
    for sec, d in sector_concentration.items():
        d['pct'] = round(d['value'] / total_value * 100, 2) if total_value > 0 else 0
        d['value'] = round(d['value'], 2)

    # Returns matrix
    returns_data = pd.DataFrame({sym: data.pct_change().dropna()
                                 for sym, data in price_data.items()})

    # Portfolio weighted returns
    weights = np.array([h['weight_pct']/100 for h in enriched])
    valid_syms = [h['symbol'] for h in enriched]
    returns_subset = returns_data[valid_syms]
    portfolio_returns = (returns_subset * weights).sum(axis=1)

    # Annual return
    annual_return = portfolio_returns.mean() * 252 * 100
    annual_vol = portfolio_returns.std() * np.sqrt(252) * 100

    # Sharpe Ratio (risk-free 6%)
    rf = 0.06
    sharpe = (annual_return/100 - rf) / (annual_vol/100) if annual_vol > 0 else 0

    # Sortino Ratio (downside std only)
    downside_returns = portfolio_returns[portfolio_returns < 0]
    downside_std = downside_returns.std() * np.sqrt(252) if len(downside_returns) > 0 else 0.01
    sortino = (annual_return/100 - rf) / downside_std if downside_std > 0 else 0

    # Max Drawdown
    cum_returns = (1 + portfolio_returns).cumprod()
    running_max = cum_returns.cummax()
    drawdown = (cum_returns / running_max - 1) * 100
    max_drawdown = float(drawdown.min())

    # VaR (95% confidence) - daily loss not exceeded 95% of time
    var_95 = float(np.percentile(portfolio_returns, 5)) * 100

    # Beta (vs Nifty). M1: when the Nifty series is missing/too short there is NO beta —
    # it is reported as None, never as 0. A defaulted 0 reads as "this portfolio carries
    # zero market risk", which is fabricated data (Rule #1/#30) and also silences the
    # HIGH_BETA red flag on exactly the day the index feed broke.
    beta = None
    if '^NSEI' in nifty_data:
        nifty_returns = nifty_data['^NSEI'].pct_change().dropna()
        common = portfolio_returns.index.intersection(nifty_returns.index)
        if len(common) > 30:
            p_aligned = portfolio_returns.loc[common]
            n_aligned = nifty_returns.loc[common]
            cov = np.cov(p_aligned, n_aligned)[0, 1]
            var_nifty = np.var(n_aligned)
            if var_nifty > 0 and np.isfinite(cov):
                b = cov / var_nifty
                beta = float(b) if np.isfinite(b) else None

    # Correlation matrix. Average PAIRWISE correlation is undefined with fewer than two
    # priced holdings (the off-diagonal is empty -> 0/0), and a zero-variance series makes
    # the whole mean non-finite. Both cases report None ("cannot be computed") rather than
    # a filled-in number — and, post-A1, rather than a NaN that fails the write gate.
    corr_matrix = returns_subset.corr()
    n_corr = len(corr_matrix)
    avg_correlation = None
    if n_corr >= 2:
        _avg = (corr_matrix.values.sum() - n_corr) / (n_corr ** 2 - n_corr)
        if np.isfinite(_avg):
            avg_correlation = float(_avg)

    # Stress test
    crash_30 = -0.30 * beta if beta else -0.30
    crash_50 = -0.50 * beta if beta else -0.50

    # Split "could never be priced" (known + disclosed) from "did not price this run"
    # (an outage). Only the latter should gate the concentration alarms.
    excluded_present = sorted({h['symbol'] for h in portfolio
                               if h['symbol'] in EXCLUDED_HOLDINGS})
    expected_count = len(portfolio) - len(excluded_present)

    metrics = {
        'total_invested': round(total_invested, 2),
        'current_value': round(total_value, 2),
        'unrealized_gain': round(total_value - total_invested, 2),
        'unrealized_gain_pct': round((total_value/total_invested - 1) * 100, 2) if total_invested > 0 else 0,
        'num_holdings': len(enriched),
        # Coverage of THIS run: weights/concentration below are computed over the priced
        # subset only. On a partial vendor outage the denominator (total_value) shrinks, so
        # a surviving holding's weight_pct inflates -- an 8% position can read as ~20%.
        # detect_red_flags uses this to suppress the (now-false) over-concentration alarms
        # rather than serve a degraded snapshot as a normal one (Rule #1/#30).
        #
        # 'complete' does not compare against len(portfolio), which counts PERMANENTLY
        # unpriceable holdings too: a delisted holding can never price, so it would disable
        # the concentration checks (Rule #40) for good. A known, disclosed exclusion is not an
        # outage: it is subtracted from the denominator and reported separately, so a real
        # fetch outage still suppresses the alarms.
        'coverage': {'priced': len(enriched), 'total': len(portfolio),
                     'expected': expected_count,
                     'excluded_known': excluded_present,
                     'complete': len(enriched) >= expected_count},
        'annual_return_pct': round(annual_return, 2),
        'annual_volatility_pct': round(annual_vol, 2),
        'sharpe_ratio': round(sharpe, 2),
        'sortino_ratio': round(sortino, 2),
        'max_drawdown_pct': round(max_drawdown, 2),
        'var_95_daily_pct': round(var_95, 2),
        'beta_vs_nifty': round(beta, 2) if beta is not None else None,
        'avg_correlation': round(avg_correlation, 2) if avg_correlation is not None else None,
        'sector_concentration': sector_concentration,
        'holdings': enriched,
        'stress_test': {
            '30pct_crash_loss_pct': round(crash_30 * 100, 2),
            '30pct_crash_loss_inr': round(crash_30 * total_value, 2),
            '50pct_crash_loss_pct': round(crash_50 * 100, 2),
            '50pct_crash_loss_inr': round(crash_50 * total_value, 2),
        }
    }

    return metrics


def detect_red_flags(metrics):
    """Find risk red flags"""
    flags = []

    # Coverage gate: weight_pct / sector pct are shares of the PRICED subset. When some
    # holdings were unpriced this run the denominator is short, so those weights are
    # inflated and the concentration alarms below would be false. Disclose the gap and
    # skip the concentration checks rather than fire a spurious HIGH "trim" signal.
    coverage = metrics.get('coverage') or {'complete': True}
    coverage_complete = coverage.get('complete', True)
    expected = coverage.get('expected', coverage.get('total'))
    if not coverage_complete:
        flags.append({
            'severity': 'HIGH',
            'type': 'DATA_COVERAGE',
            'msg': (f"Only {coverage.get('priced')} of {expected} priceable holdings "
                    f"priced this run — weights/concentration are over the priced subset "
                    f"only and NOT assessed (fetch outage; re-run when data is back).")
        })

    # A permanently-dead holding is excluded from the denominator above, but it is never
    # hidden: state it every run so "concentration assessed" can't quietly mean
    # "assessed over all but one of your positions" (Rule #30 — a gap must be stated).
    known_excluded = coverage.get('excluded_known') or []
    if known_excluded:
        flags.append({
            'severity': 'LOW',
            'type': 'HOLDING_EXCLUDED',
            'msg': (f"{', '.join(known_excluded)} excluded from all weight/concentration "
                    f"maths — delisted/CIRP, no live quote. Value treated as unknown, "
                    f"not zero.")
        })

    if coverage_complete:
        # Single stock concentration
        for h in metrics['holdings']:
            if h['weight_pct'] > 15:
                flags.append({
                    'severity': 'HIGH',
                    'type': 'STOCK_CONCENTRATION',
                    'msg': f"{h['symbol']} is {h['weight_pct']}% of portfolio (>15% risky)"
                })

        # Sector concentration
        for sec, d in metrics['sector_concentration'].items():
            if d['pct'] > 35:
                flags.append({
                    'severity': 'HIGH',
                    'type': 'SECTOR_CONCENTRATION',
                    'msg': f"{sec} sector is {d['pct']}% (>35% over-exposed)"
                })

    # Beta (None = not measurable this run; say nothing rather than clear it)
    beta = metrics.get('beta_vs_nifty')
    if beta is None:
        flags.append({
            'severity': 'LOW',
            'type': 'BETA_UNAVAILABLE',
            'msg': "Beta vs Nifty not measurable this run (index history missing/too short) "
                   "— market-risk check skipped, NOT passed"
        })
    elif beta > 1.3:
        flags.append({
            'severity': 'MEDIUM',
            'type': 'HIGH_BETA',
            'msg': f"Portfolio beta {beta} (>1.3 = high market risk)"
        })

    # Correlation
    corr = metrics.get('avg_correlation')
    if corr is not None and corr > 0.7:
        flags.append({
            'severity': 'MEDIUM',
            'type': 'HIGH_CORRELATION',
            'msg': f"Avg correlation {corr} (>0.7 = poor diversification)"
        })

    # Drawdown
    if metrics['max_drawdown_pct'] < -25:
        flags.append({
            'severity': 'MEDIUM',
            'type': 'HIGH_DRAWDOWN',
            'msg': f"Max drawdown {metrics['max_drawdown_pct']}% (>25% drop seen)"
        })

    # Sharpe
    if metrics['sharpe_ratio'] < 0.5:
        flags.append({
            'severity': 'LOW',
            'type': 'POOR_SHARPE',
            'msg': f"Sharpe {metrics['sharpe_ratio']} (<0.5 = poor risk-adjusted return)"
        })

    # Holdings count
    if metrics['num_holdings'] < 5:
        flags.append({
            'severity': 'MEDIUM',
            'type': 'UNDER_DIVERSIFIED',
            'msg': f"Only {metrics['num_holdings']} holdings, a small number for spreading risk"
        })

    return flags


def build_output(metrics: dict, flags: list) -> dict:
    """The portfolio_risk.json payload, with Rule #67 provenance.

    portfolio_risk.json is a CORE artifact and this module is its ONE writer, so it
    is stamped `canonical`; `canonical_source` records that every holding/quantity in
    it comes from the broker-truth store holdings.json (Rule #66), not from this file.
    """
    return {
        "_meta": meta_block("canonical", "engines/analysis/portfolio_risk_engine.py",
                            canonical_source="holdings.json"),
        "timestamp": datetime.now().isoformat(),
        "metrics": metrics,
        "red_flags": flags,
    }


def run() -> dict:
    """
    Headless entry for the app layer: compute metrics + red flags, save JSON,
    and RETURN the output dict so callers can fire alerts on HIGH red flags.
    """
    portfolio = load_portfolio()
    metrics = calculate_metrics(portfolio) if portfolio else None
    if not metrics:
        return {"error": "no_data", "metrics": None, "red_flags": []}
    flags = detect_red_flags(metrics)
    output = build_output(metrics, flags)
    try:
        os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
        write_json(OUTPUT_FILE, output)
    except Exception as e:
        print(f"save failed: {e}")
    return output


def main():
    print("=" * 80)
    print("PORTFOLIO RISK DASHBOARD - Real-Time Health Monitor")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 80)

    portfolio = load_portfolio()
    if not portfolio:
        print("\nNo portfolio data. Add holdings to holdings.json")
        return

    print(f"\nAnalyzing {len(portfolio)} holdings...")
    metrics = calculate_metrics(portfolio)
    if not metrics:
        print("Failed to fetch price data")
        return

    # Show holdings
    print(f"\n[HOLDINGS]")
    print(f"{'Symbol':<11}{'Sector':<11}{'Shares':>7}{'Avg':>9}{'Curr':>9}{'Value':>10}{'Gain%':>8}{'Wt%':>6}")
    print("-" * 80)
    for h in sorted(metrics['holdings'], key=lambda x: -x['current_value']):
        sign = '+' if h['gain_pct'] >= 0 else ''
        print(f"{h['symbol']:<11}{h['sector']:<11}{h['shares']:>7}{h['avg_price']:>9.2f}"
              f"{h['current_price']:>9.2f}{h['current_value']:>10.0f}{sign}{h['gain_pct']:>6.2f}%{h['weight_pct']:>6.1f}")
    print("-" * 80)

    # Summary
    print(f"\n[PORTFOLIO SUMMARY]")
    print(f"  Total Invested: Rs {metrics['total_invested']:.0f}")
    print(f"  Current Value:  Rs {metrics['current_value']:.0f}")
    print(f"  Unrealized:     Rs {metrics['unrealized_gain']:+.0f} ({metrics['unrealized_gain_pct']:+.2f}%)")
    print(f"  Holdings: {metrics['num_holdings']}")

    # Risk metrics
    print(f"\n[RISK METRICS]")
    print(f"  Annual Return:     {metrics['annual_return_pct']:.2f}%")
    print(f"  Annual Volatility: {metrics['annual_volatility_pct']:.2f}%")
    print(f"  Sharpe Ratio:      {metrics['sharpe_ratio']:.2f} (>1 good, >2 excellent)")
    print(f"  Sortino Ratio:     {metrics['sortino_ratio']:.2f} (downside only)")
    print(f"  Max Drawdown:      {metrics['max_drawdown_pct']:.2f}% (worst loss)")
    print(f"  VaR (95%):         {metrics['var_95_daily_pct']:.2f}% (daily max loss 95% of time)")
    _beta, _corr = metrics['beta_vs_nifty'], metrics['avg_correlation']
    print(f"  Beta vs Nifty:     {f'{_beta:.2f}' if _beta is not None else 'n/a (index data missing)'}"
          f" (<1 defensive, >1 aggressive)")
    print(f"  Avg Correlation:   {f'{_corr:.2f}' if _corr is not None else 'n/a (needs 2+ priced holdings)'}"
          f" (<0.5 diversified)")

    # Sector concentration
    print(f"\n[SECTOR CONCENTRATION]")
    sorted_secs = sorted(metrics['sector_concentration'].items(), key=lambda x: -x[1]['pct'])
    for sec, d in sorted_secs:
        bar = '#' * int(d['pct'] / 2)
        print(f"  {sec:<10}: {d['pct']:>5.1f}% {bar} (Rs {d['value']:.0f})")

    # Stress test
    print(f"\n[STRESS TEST]")
    s = metrics['stress_test']
    print(f"  If market crashes -30%: Lose Rs {abs(s['30pct_crash_loss_inr']):.0f} ({s['30pct_crash_loss_pct']:.1f}%)")
    print(f"  If market crashes -50%: Lose Rs {abs(s['50pct_crash_loss_inr']):.0f} ({s['50pct_crash_loss_pct']:.1f}%)")

    # Red flags
    flags = detect_red_flags(metrics)
    print(f"\n[RED FLAGS DETECTED: {len(flags)}]")
    if flags:
        for f in flags:
            marker = '!!' if f['severity'] == 'HIGH' else ('!' if f['severity'] == 'MEDIUM' else '.')
            print(f"  {marker} [{f['severity']}] {f['msg']}")
    else:
        print(f"  No red flags. Portfolio healthy.")

    # What each flag means
    print(f"\n[WHAT THE FLAGS MEAN]")
    if any(f['type'] == 'SECTOR_CONCENTRATION' for f in flags):
        print(f"  - One sector is above the sector limit")
    if any(f['type'] == 'STOCK_CONCENTRATION' for f in flags):
        print(f"  - One stock is above the single-stock limit")
    if metrics['beta_vs_nifty'] is not None and metrics['beta_vs_nifty'] > 1.3:
        print(f"  - The portfolio moves more than the Nifty (beta above 1.3)")
    if metrics['avg_correlation'] is not None and metrics['avg_correlation'] > 0.7:
        print(f"  - The holdings mostly move together")
    if metrics['num_holdings'] < 8:
        print(f"  - Fewer than 8 holdings, so each one weighs a lot")
    if metrics['sharpe_ratio'] < 0.5:
        print(f"  - The return was low for the risk taken (Sharpe below 0.5)")

    # Save
    output = build_output(metrics, flags)
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    write_json(OUTPUT_FILE, output)
    print(f"\nSaved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
