"""
DIVIDEND ROADMAP TRACKER - Daily Progress to Rs 25K/Month Goal
Built: 26 May 2026 | Rule #68

USER GOAL: Rs 25,000/month passive dividend income (real/inflation-adjusted)
Required corpus: ~Rs 1.6 crore (in today's value, 20-year horizon)

THIS TRACKER:
1. Daily snapshot of current state
2. Historical trajectory (am I on track?)
3. Gap analysis (how far from goal)
4. Multiple projection scenarios (conservative/realistic/aggressive)
5. ACTION items to close gap faster
6. Compounding visualization
7. Milestone celebration tracker

OUTPUT:
- Current monthly dividend rate
- Trajectory chart (years to goal)
- Required SIP/lumpsum to achieve in X years
- "What if" scenarios
- Today's actions to accelerate
"""

import json
import os
import sys
from datetime import datetime
import yfinance as yf

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import data_path, output_path, write_json
# Reuse the PROVEN symbol normalizer (strips broker suffixes, fixes split tickers)
from engines.analysis.portfolio_risk_engine import _normalize_symbol

OUTPUT_FILE = str(output_path('dividend_roadmap.json', 'reports'))
HISTORY_FILE = str(output_path('dividend_roadmap_history.json', 'reports'))

TARGET_MONTHLY = 25000  # Rs 25K/month
TARGET_ANNUAL = TARGET_MONTHLY * 12  # Rs 3 lakh/year


def load_holdings():
    """Read holdings from the lot store (shared.holdings_store).

    Returns (holdings_list, source_str). There is NO sample fallback: a hardcoded
    sample would not match the real holdings, so if the store is unreadable or empty
    this returns ([], reason) and the tracker fails loud (Rule #1).
    """
    # holdings.json is the SINGLE source of truth — the broker-backed lot store the
    # dashboard edits (Rule #66). Two live sources for "what do I own" can disagree,
    # which would silently change the headline dividend KPI.
    try:
        from shared import holdings_store as _hs
        lots = _hs.load_lots()
    except Exception as e:
        return [], f"holdings.json UNREADABLE ({type(e).__name__}) - cannot compute real dividend"
    if not lots:
        return [], "holdings.json EMPTY - cannot compute real dividend (no sample fallback)"
    return _hs.as_holdings(lots), f"holdings.json ({len(lots)} lots, editable store)"


# Dividend provenance labels. These are CONSTANTS, not literals repeated at each use site,
# because that is exactly how the 28-Aug-2026 counter defect happened: the counting code was
# pre-seeded with "yfinance TTM (actual paid)" while this function returned "yfinance TTM
# (split-adjusted, actual paid)". The dict lookup silently never matched, so the artifact
# published "0 live / 0 estimated" while almost every holding was live-sourced — a solid number
# advertised as though it rested on nothing. With one constant per source, that cannot recur.
SRC_LIVE = "yfinance TTM (split-adjusted, actual paid)"
SRC_TABLE = "static table (estimate)"
SRC_NONE = "no dividend paid (feed answered, zero TTM)"
SRC_UNVERIFIED = "UNVERIFIED — dividend source unavailable"


def fetch_annual_dividend_per_share(symbol):
    """Real SPLIT-ADJUSTED trailing-12-month dividend/share -> (value|None, source).

    Uses shared.dividend_source (the ONE Rule#66-correct dividend logic, shared with the
    holdings verifier): yfinance `dividends` are RAW (not split-adjusted), so pre-split events are
    restated to the current share basis before summing (fixes the HDFCBANK-type over-count).
    Fallback = the static DIVIDEND_TABLE, explicitly tagged 'estimate'.

    RETURNS None, NEVER 0.0, WHEN THE DIVIDEND COULD NOT BE VERIFIED (Rule #30/#65). Until
    28-Aug-2026 a failed fetch and a company that genuinely pays nothing BOTH returned
    0.0/"no dividend data" — indistinguishable, and that 0.0 was multiplied straight into the
    headline "% of the Rs 25,000 goal" the daily brief pushes to the owner's phone. A dividend
    nobody could verify is not evidence of no dividend; treating it as one silently understates
    the single metric this whole project is measured by. The two cases are now distinct:
      feed answered, no TTM dividend -> 0.0  , SRC_NONE        (a measured zero: evidence)
      fetch raised / feed unavailable -> None, SRC_UNVERIFIED  (absence of evidence)
    """
    feed_answered = False
    try:
        from shared.dividend_source import compute_dividend
        tk = yf.Ticker(f"{symbol}.NS")
        divs = tk.dividends
        splits = tk.splits
        feed_answered = divs is not None
        if divs is not None and len(divs) > 0:
            r = compute_dividend(list(divs.items()), list(splits.items()) if splits is not None else [])
            ttm = r["ttm_per_share"]
            if ttm > 0:
                return round(ttm, 2), SRC_LIVE
    except Exception:
        feed_answered = False
    if symbol in DIVIDEND_TABLE:
        return float(DIVIDEND_TABLE[symbol]), SRC_TABLE
    if feed_answered:
        return 0.0, SRC_NONE
    return None, SRC_UNVERIFIED


# Latest dividend per share (FY26)
DIVIDEND_TABLE = {
    'COALINDIA': 26.5, 'ONGC': 12.3, 'BPCL': 21.0, 'IOC': 7.0,
    'GAIL': 6.5, 'RELIANCE': 11.0, 'PETRONET': 7.0,
    'PFC': 16.4, 'RECLTD': 19.7, 'NTPC': 8.25, 'POWERGRID': 12.0,
    'HDFCBANK': 19.5, 'ICICIBANK': 11.0, 'AXISBANK': 1.0, 'SBIN': 13.7,
    'ITC': 14.0, 'HINDUNILVR': 53.0, 'NESTLEIND': 27.5, 'BRITANNIA': 73.5,
    'TATASTEEL': 3.6, 'JSWSTEEL': 2.7, 'HINDALCO': 5.0,
    'HAL': 95.0, 'BEL': 1.3,
    'BHARTIARTL': 16.0,
    'TCS': 76.0, 'INFY': 42.0, 'HCLTECH': 60.0, 'WIPRO': 6.0,
    'SUNPHARMA': 10.5, 'DRREDDY': 40.0,
    'TITAN': 11.0, 'MARUTI': 125.0, 'M&M': 21.1,
    'HINDZINC': 21.0, 'VEDL': 13.0,
}


def calculate_current_state(holdings):
    """Get current dividend income state from REAL holdings + REAL dividends.

    Each per-stock row carries its dividend source (yfinance TTM / table-estimate /
    no-data) and the state reports a dividend_data_quality breakdown so the owner
    knows exactly how much of the headline number is live vs estimated (Rule #65).
    """
    total_invested = 0
    total_value = 0
    annual_dividend = 0
    per_stock = []
    # Counted by the SAME constants the source function returns, so a counter can never
    # again disagree with the data it is counting (see SRC_* above).
    src_counts = {SRC_LIVE: 0, SRC_TABLE: 0, SRC_NONE: 0, SRC_UNVERIFIED: 0}

    for h in holdings:
        sym = h['symbol']
        shares = h.get('shares', 0)
        avg = h.get('avg_price', 0)
        if shares == 0:
            continue

        try:
            t = yf.Ticker(f'{sym}.NS')
            curr = float(t.fast_info.last_price)
            price_source = "yfinance live"
        except Exception:
            curr = avg
            price_source = "buy_avg (live price unavailable)"

        div_per_share, div_source = fetch_annual_dividend_per_share(sym)
        src_counts[div_source] = src_counts.get(div_source, 0) + 1
        verified = div_per_share is not None

        invested = shares * avg
        value = shares * curr
        # An UNVERIFIED dividend contributes nothing to the total — it cannot, nobody
        # measured it. That makes annual_dividend a FLOOR, which the quality block below
        # declares outright so no consumer can read it as complete (Rule #30).
        annual_div = shares * div_per_share if verified else 0.0

        total_invested += invested
        total_value += value
        annual_dividend += annual_div

        per_stock.append({
            'symbol': sym,
            'shares': shares,
            'invested': round(invested, 2),
            'current_value': round(value, 2),
            'price_source': price_source,
            # None (not 0.0) is what says "we do not know this" — the honest field.
            'div_per_share': div_per_share,
            'div_source': div_source,
            # Explicit flag so the numeric 0.0 below can never be mistaken for a measured
            # "pays nothing". It stays NUMERIC because app/templates/goal.html sorts on it
            # and pipes it through |round|int — None there would 500 the owner's /goal page.
            'dividend_verified': verified,
            'annual_dividend': round(annual_div, 2),
            'yield_on_cost': round((div_per_share / avg * 100), 2) if verified and avg > 0 else (0 if verified else None),
            'current_yield': round((div_per_share / curr * 100), 2) if verified and curr > 0 else (0 if verified else None),
        })

    live_n = src_counts[SRC_LIVE]
    est_n = src_counts[SRC_TABLE]
    none_n = src_counts[SRC_NONE]
    unver_n = src_counts[SRC_UNVERIFIED]
    n_stocks = len(per_stock)
    # "Covered" = the dividend was actually established, whether that turned out to be a
    # rupee figure or a verified zero. Unverified holdings are NOT coverage.
    covered = live_n + est_n + none_n
    return {
        'total_invested': round(total_invested, 2),
        'total_value': round(total_value, 2),
        'capital_gain': round(total_value - total_invested, 2),
        'capital_gain_pct': round((total_value/total_invested - 1) * 100, 2) if total_invested > 0 else 0,
        'annual_dividend': round(annual_dividend, 2),
        'monthly_dividend': round(annual_dividend / 12, 2),
        'yield_on_cost': round((annual_dividend / total_invested * 100) if total_invested > 0 else 0, 2),
        'per_stock': per_stock,
        # The artifact states its OWN evidence base, so nothing downstream (the daily
        # Telegram brief above all) can present the "% of Rs 25,000 goal" as solid when it
        # is not. These four counters PARTITION `stocks` — a breakdown that does not add up
        # to its own total is what let the old mislabel hide in plain sight.
        'dividend_data_quality': {
            'stocks': n_stocks,
            'live_yfinance': live_n,
            'table_estimate': est_n,
            'no_data': none_n,
            'unverified': unver_n,
            'covered': covered,
            'coverage_pct': round(covered / n_stocks * 100, 1) if n_stocks else 0.0,
            # True => at least one holding's dividend could not be established, so the
            # headline annual/monthly figure is a LOWER BOUND, not the whole number.
            'is_floor': unver_n > 0,
            'note': (f"Dividend established for {covered} of {n_stocks} holdings "
                     f"({live_n} live / {est_n} estimated / {none_n} verified nil)"
                     + (f"; {unver_n} UNVERIFIED and excluded — the headline figure is a "
                        "FLOOR, not the whole number" if unver_n else "")),
        },
    }


def project_scenarios(state):
    """Multiple growth scenarios"""
    current_annual = state['annual_dividend']
    # Corpus = the whole net worth (equity + funds + overseas), not only the equity total.
    # The per-stock dividend list stays equity-based.
    portfolio_value = state['total_value']
    try:
        from shared import networth as _nw
        _nw_total = _nw.total_networth()
        if _nw_total and _nw_total > portfolio_value:
            portfolio_value = _nw_total
    except Exception:
        pass

    scenarios = {
        'pessimistic': {
            'name': 'Pessimistic (No salary growth)',
            'monthly_sip': 3000,
            'avg_yield': 0.04,
            'capital_growth': 0.07,
            'div_growth': 0.06,
        },
        'realistic': {
            'name': 'Realistic (Modest income growth)',
            'monthly_sip': 5000,
            'avg_yield': 0.05,
            'capital_growth': 0.10,
            'div_growth': 0.08,
        },
        'aggressive': {
            'name': 'Aggressive (Skill upgrade success)',
            'monthly_sip': 10000,
            'avg_yield': 0.05,
            'capital_growth': 0.12,
            'div_growth': 0.10,
        },
        'compound_only': {
            'name': 'Compound Only (No new SIP)',
            'monthly_sip': 0,
            'avg_yield': 0.05,
            'capital_growth': 0.10,
            'div_growth': 0.08,
        },
    }

    results = {}
    for key, s in scenarios.items():
        annual_sip = s['monthly_sip'] * 12
        cum_value = portfolio_value
        annual_div = current_annual

        years_data = []
        years_to_goal = None

        for year in range(1, 41):  # Max 40 years
            # Capital appreciation
            cum_value = cum_value * (1 + s['capital_growth'])
            # Add SIP (invested across year)
            cum_value += annual_sip * (1 + s['capital_growth'] * 0.5)  # Mid-year avg
            # Dividend grows + new SIP shares generate dividend
            annual_div = annual_div * (1 + s['div_growth']) + annual_sip * s['avg_yield']
            # Reinvest dividend
            cum_value += annual_div * 0.7  # Assume 70% dividend reinvested

            years_data.append({
                'year': year,
                'portfolio_value': round(cum_value, 0),
                'annual_dividend': round(annual_div, 0),
                'monthly_dividend': round(annual_div / 12, 0),
            })

            if annual_div >= TARGET_ANNUAL and not years_to_goal:
                years_to_goal = year

            if year > 30 and annual_div < TARGET_ANNUAL:
                break

        results[key] = {
            'config': s,
            'years_to_goal': years_to_goal or '40+',
            'milestones': years_data,
        }

    return results


def load_history():
    if os.path.exists(HISTORY_FILE):
        return json.load(open(HISTORY_FILE))
    return {'snapshots': []}


def save_history_snapshot(state):
    """Append today's snapshot"""
    history = load_history()
    snapshot = {
        'date': datetime.now().strftime('%Y-%m-%d'),
        'monthly_dividend': state['monthly_dividend'],
        'annual_dividend': state['annual_dividend'],
        'portfolio_value': state['total_value'],
        'yield_on_cost': state['yield_on_cost'],
    }
    # Don't duplicate same day
    if not history['snapshots'] or history['snapshots'][-1]['date'] != snapshot['date']:
        history['snapshots'].append(snapshot)
        write_json(HISTORY_FILE, history)
    return history


def calculate_trajectory(history):
    """Are we on track based on history?"""
    snaps = history.get('snapshots', [])
    if len(snaps) < 2:
        return None

    first = snaps[0]
    latest = snaps[-1]
    days = (datetime.fromisoformat(latest['date']) - datetime.fromisoformat(first['date'])).days
    if days == 0:
        return None

    div_growth = (latest['monthly_dividend'] - first['monthly_dividend']) / max(1, first['monthly_dividend']) * 100
    monthly_div_growth_rate = div_growth / max(1, days / 30)  # % per month

    return {
        'days_tracked': days,
        'snapshots_count': len(snaps),
        'first_monthly_div': first['monthly_dividend'],
        'latest_monthly_div': latest['monthly_dividend'],
        'growth_pct': round(div_growth, 2),
        'monthly_growth_pct': round(monthly_div_growth_rate, 3),
    }


def milestone_check(state):
    """Check which milestones achieved"""
    monthly = state['monthly_dividend']
    milestones = [
        (100, 'First Rs 100/month'),
        (500, 'First Rs 500/month'),
        (1000, 'First Rs 1K/month'),
        (2500, 'Rs 2.5K/month'),
        (5000, 'Rs 5K/month (20% of goal)'),
        (10000, 'Rs 10K/month (40% of goal)'),
        (15000, 'Rs 15K/month (60% of goal)'),
        (20000, 'Rs 20K/month (80% of goal)'),
        (25000, 'GOAL ACHIEVED - Rs 25K/month'),
    ]
    achieved = [m for amount, m in milestones if monthly >= amount]
    next_milestone = next((amount, m) for amount, m in milestones if monthly < amount)
    return achieved, next_milestone


def _fmt_num(value, width, decimals=2, suffix=''):
    """Right-align a number for the console, or the literal 'UNKNOWN' when it is None.

    A None in a per-stock row means "nobody could verify this dividend". It must READ as
    unknown — never as 0.00 (Rule #30: an unknown is never fabricated into a zero), and
    never as a crash.

    Until 11-Sep-2026 the Div/sh column was a bare `:>9.2f` and the YoC column a bare
    `:>6.2f`. Both are None whenever `fetch_annual_dividend_per_share` could not establish
    a figure (a delisted ticker, a network blip), so ONE such holding raised
    `TypeError: unsupported format string passed to NoneType.__format__` inside the display
    loop — and that loop sat UPSTREAM of the canonical `write_json`. The result: the single
    KPI this whole project is measured on (monthly dividend vs the Rs 25,000 goal) silently
    froze at its last good value while the cron went red run after run. A cosmetic print
    must never be able to destroy an artifact.
    """
    if value is None:
        return f"{'UNKNOWN':>{width}}"
    return f"{value:>{width - len(suffix)}.{decimals}f}{suffix}"


def main():
    print("=" * 85)
    print("DIVIDEND ROADMAP TRACKER - Path to Rs 25,000/Month")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print(f"Target: Rs {TARGET_MONTHLY}/month (Rs {TARGET_ANNUAL}/year)")
    print("=" * 85)

    # Current state
    print(f"\nLoading holdings + fetching live prices...")
    holdings, holdings_source = load_holdings()
    if not holdings:
        print(f"\n[ABORT] {holdings_source}")
        print("  Refusing to show goal progress on missing/fake data (Rule #1/#65).")
        print("  Fix holdings.json, then re-run.")
        return
    print(f"  Source: {holdings_source}")
    state = calculate_current_state(holdings)
    dq = state['dividend_data_quality']
    print(f"  Dividend data: {dq['live_yfinance']} live / {dq['table_estimate']} estimated "
          f"/ {dq['no_data']} unknown (of {dq['stocks']} stocks)")

    # ================================================================== COMPUTE
    progress_pct = (state['monthly_dividend'] / TARGET_MONTHLY) * 100
    gap = TARGET_MONTHLY - state['monthly_dividend']
    achieved, next_m = milestone_check(state)
    scenarios = project_scenarios(state)
    history = save_history_snapshot(state)
    trajectory = calculate_trajectory(history)

    # ================================================================== PERSIST
    # THE CANONICAL WRITE HAPPENS HERE — BEFORE ONE CHARACTER OF DISPLAY FORMATTING.
    # It used to be the LAST thing main() did, sitting downstream of ~90 lines of console
    # f-strings, so any formatting fault in that cosmetic tail (see `_fmt_num`) aborted the
    # run with the artifact never written: the KPI froze, undetected, for 8 days. Ordering
    # is the real fix — the null-guard only closes the one hole we already know about.
    # Rule #67: this file is the CANONICAL writer of the monthly-dividend KPI.
    try:
        from shared.canonical import meta_block
        _meta = meta_block('canonical', 'engines/scanning/dividend_roadmap_tracker.py')
    except Exception:
        _meta = {'artifact_type': 'canonical', 'generated_by': 'dividend_roadmap_tracker.py'}
    output = {
        '_meta': _meta,
        'timestamp': datetime.now().isoformat(),
        'holdings_source': holdings_source,
        'dividend_data_quality': state['dividend_data_quality'],
        'target_monthly': TARGET_MONTHLY,
        'current_state': state,
        'progress_pct': round(progress_pct, 2),
        'gap_remaining': round(gap, 2),
        'achieved_milestones': achieved,
        'next_milestone': {'amount': next_m[0], 'name': next_m[1]},
        'scenarios': scenarios,
        'trajectory': trajectory,
    }
    write_json(OUTPUT_FILE, output)
    print(f"\n[SAVED] {OUTPUT_FILE}")
    print(f"[SAVED] {HISTORY_FILE} ({len(history['snapshots'])} snapshots)")

    # ================================================================== DISPLAY
    # Everything below is console cosmetics ONLY. The artifact is already on disk, so a
    # fault here is reported loudly but never fails the run and never costs us the KPI —
    # which is exactly the failure this restructure exists to make impossible.
    try:
        _display(state, progress_pct, gap, achieved, next_m, scenarios, trajectory)
    except Exception as e:
        import traceback
        print(f"\n[DISPLAY ERROR] {type(e).__name__}: {e}")
        print("  The canonical artifact above was written correctly; only the console")
        print("  rendering failed. Fix the formatting, the KPI is NOT affected.")
        traceback.print_exc()


def _display(state, progress_pct, gap, achieved, next_m, scenarios, trajectory):
    """Console rendering only. Must never be called before the canonical write."""
    print(f"\n[CURRENT POSITION]")
    print(f"  Total Invested:      Rs {state['total_invested']:.0f}")
    print(f"  Current Value:       Rs {state['total_value']:.0f} ({state['capital_gain_pct']:+.2f}%)")
    print(f"  Annual Dividend:     Rs {state['annual_dividend']:.0f}")
    print(f"  Monthly Dividend:    Rs {state['monthly_dividend']:.0f}")
    print(f"  Yield on Cost:       {state['yield_on_cost']:.2f}%")

    # Progress bar
    bar_len = 50
    filled = int(bar_len * min(progress_pct, 100) / 100)
    bar = '#' * filled + '.' * (bar_len - filled)
    print(f"\n[PROGRESS TO GOAL]")
    print(f"  [{bar}] {progress_pct:.2f}%")
    print(f"  Rs {state['monthly_dividend']:.0f} / Rs {TARGET_MONTHLY} = {progress_pct:.2f}% complete")
    print(f"  Gap remaining: Rs {gap:.0f}/month")

    # Per-stock contribution
    print(f"\n[DIVIDEND BY STOCK]")
    print(f"{'Symbol':<11}{'Shares':>7}{'Div/sh':>9}{'Annual':>10}{'Monthly':>10}{'YoC':>7}")
    print("-" * 60)
    for s in sorted(state['per_stock'], key=lambda x: -x['annual_dividend']):
        # div_per_share / yield_on_cost are None for any holding whose dividend could not be
        # established. 'UNKNOWN' is the honest rendering; 0.00 would be a fabricated fact.
        print(f"{s['symbol']:<11}{s['shares']:>7}{_fmt_num(s['div_per_share'], 9)}"
              f"{s['annual_dividend']:>10.0f}{s['annual_dividend']/12:>10.0f}"
              f"{_fmt_num(s['yield_on_cost'], 7, suffix='%')}")

    # Milestones
    print(f"\n[MILESTONES]")
    print(f"  Achieved: {len(achieved)}/9")
    for m in achieved:
        print(f"    [OK] {m}")
    print(f"  Next: Rs {next_m[0]} - {next_m[1]}")

    # Scenarios
    print(f"\n[PROJECTION SCENARIOS]")
    for key, s in scenarios.items():
        print(f"\n  {s['config']['name']}:")
        print(f"    SIP: Rs {s['config']['monthly_sip']}/mo | Yield: {s['config']['avg_yield']*100:.1f}%")
        print(f"    YEARS TO GOAL: {s['years_to_goal']}")
        if isinstance(s['years_to_goal'], int):
            # Show key milestones
            milestones_to_show = [3, 5, 10, s['years_to_goal']]
            for y in milestones_to_show:
                if y <= len(s['milestones']):
                    m = s['milestones'][y-1]
                    print(f"    Year {y:>2}: Portfolio Rs {m['portfolio_value']:>12,.0f}, Monthly div Rs {m['monthly_dividend']:>7,.0f}")

    # Trajectory (if history exists)
    if trajectory:
        print(f"\n[YOUR TRAJECTORY] ({trajectory['days_tracked']} days tracked)")
        print(f"  Starting monthly div: Rs {trajectory['first_monthly_div']:.0f}")
        print(f"  Current monthly div:  Rs {trajectory['latest_monthly_div']:.0f}")
        print(f"  Growth: {trajectory['growth_pct']:.1f}% total, {trajectory['monthly_growth_pct']:.2f}%/month")

        # Project forward at current rate
        if trajectory['monthly_growth_pct'] > 0:
            months_to_goal = ((TARGET_MONTHLY / state['monthly_dividend']) - 1) / (trajectory['monthly_growth_pct']/100) if state['monthly_dividend'] > 0 else float('inf')
            print(f"  At current rate: {months_to_goal:.0f} months to goal ({months_to_goal/12:.1f} years)")

    # Action items
    print(f"\n[ACCELERATION ACTIONS - Do TODAY]")
    print(f"  1. Set up an automatic monthly SIP")
    print(f"  2. Submit Form 15G if you are eligible (no TDS on dividends)")
    print(f"  3. Focus on income growth (Lever 2) - skills upgrade = bigger SIP")

    # What would it take to halve time?
    print(f"\n[REVERSE MATH - To accelerate]")
    if state['monthly_dividend'] > 0:
        for target_years in [15, 20, 25]:
            # Solve for needed monthly SIP
            # Using simplified: SIP needed = (Target - current contribution) / (12 * target_years * yield)
            needed_annual_div = TARGET_ANNUAL - state['annual_dividend']
            # Rough: monthly SIP * 12 * years * yield (with growth)
            growth_factor = ((1.12)**target_years - 1) / 0.12 if target_years > 0 else 1
            sip_needed = needed_annual_div / (0.05 * growth_factor) / 12 if growth_factor > 0 else 0
            print(f"    Achieve in {target_years} years: ~Rs {sip_needed:.0f}/month SIP needed")


if __name__ == "__main__":
    main()
