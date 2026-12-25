"""
FRAMEWORK CONSENSUS ENGINE — Apply 27 Frameworks Automatically
Built: 22 May 2026 | Phase 4 Tool #26
Purpose: Auto-apply all 27 frameworks + return consensus
Source: yfinance + framework logic
Replicates: Multi-factor analysis tools
"""

import yfinance as yf
import json
import os
from datetime import datetime
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import write_json

def apply_27_frameworks(symbol):
    """Apply all 27 frameworks automatically"""
    try:
        t = yf.Ticker(f"{symbol}.NS")
        info = t.info

        if not info:
            return None

        scores = {}

        # 1. Warren Buffett (Moat + Owner Earnings)
        roe = (info.get('returnOnEquity', 0) or 0) * 100
        de = (info.get('debtToEquity', 0) or 0) / 100
        promoter = 1 if info.get('marketCap', 0) > 100000000000 else 0
        buffett_score = (roe / 25 * 10 if roe > 0 else 0) + (10 if de < 0.5 else 5)
        scores['Warren Buffett'] = min(10, max(0, buffett_score / 2))

        # 2. Charlie Munger (Inversion)
        scores['Charlie Munger'] = 7 if de < 1 and roe > 10 else 4

        # 3. Peter Lynch (PEG)
        pe = info.get('trailingPE', 50) or 50
        growth = (info.get('earningsGrowth', 0) or 0) * 100
        peg = pe / max(growth, 1) if growth > 0 else 99
        scores['Peter Lynch'] = 9 if peg < 1 else (7 if peg < 1.5 else 4)

        # 4. Howard Marks (Cycle)
        scores['Howard Marks'] = 6  # Mid-cycle assumption

        # 5. Ray Dalio (Macro)
        scores['Ray Dalio'] = 7 if info.get('beta', 1) and info['beta'] < 1.2 else 5

        # 6. Damodaran (DCF)
        scores['Damodaran'] = 7 if pe < 25 else 4

        # 7. Mukherjea (Coffee Can)
        scores['Mukherjea'] = 9 if roe > 15 else (6 if roe > 10 else 3)

        # 8. Greenblatt (Magic Formula)
        ey = (100 / pe) if pe > 0 else 0
        scores['Greenblatt'] = 9 if ey > 7 and roe > 15 else 5

        # 9. Pat Dorsey (Moats)
        scores['Pat Dorsey'] = 7 if info.get('marketCap', 0) > 50000000000 else 5

        # 10. Benner Cycle (2026)
        scores['Benner'] = 6  # Neutral year

        # 11. Wyckoff
        scores['Wyckoff'] = 6  # Manual analysis needed

        # 12. Pabrai (Asymmetric)
        scores['Pabrai'] = 8 if pe < 15 and roe > 15 else 5

        # 13. Phil Fisher
        scores['Phil Fisher'] = 7 if roe > 15 and (info.get('profitMargins', 0) or 0) > 0.1 else 5

        # 14. Agrawal (QGLP)
        scores['Agrawal'] = 8 if roe > 15 and growth > 15 and pe < 25 else 5

        # 15. Jhunjhunwala (India Story)
        sector = info.get('sector', '').lower()
        scores['Jhunjhunwala'] = 9 if any(s in sector for s in ['consumer', 'financial', 'industrial']) else 6

        # 16. Cathie Wood (Disruption)
        scores['Cathie Wood'] = 8 if 'tech' in sector.lower() else 3

        # 17. Thiel (Monopoly)
        scores['Thiel'] = 8 if info.get('marketCap', 0) > 500000000000 else 5

        # 18. Andreessen (Software)
        scores['Andreessen'] = 8 if 'tech' in sector.lower() else 4

        # 19. Naval (Leverage)
        scores['Naval'] = 7 if info.get('marketCap', 0) > 50000000000 else 5

        # 20. Hoffman (Blitzscaling)
        scores['Hoffman'] = 7 if growth > 20 else 4

        # 21. Gurley (Marketplace)
        scores['Gurley'] = 6  # Sector specific

        # 22. Simons (Quant)
        scores['Simons'] = 6  # Statistical

        # 23. Asness (Factor)
        scores['Asness'] = 7 if pe < 20 and (info.get('beta', 2) or 2) < 1.2 else 5

        # 24. Taleb (Antifragile)
        scores['Taleb'] = 8 if (info.get('beta', 2) or 2) < 0.8 and de < 0.5 else 5

        # 25. Housel (Psychology)
        scores['Housel'] = 7

        # 26. Tetlock (Probability)
        scores['Tetlock'] = 7

        # 27. Annie Duke (Decision)
        scores['Annie Duke'] = 7

        # Calculate overall
        total_score = sum(scores.values())
        avg_score = total_score / len(scores)
        final_score_out_of_100 = (avg_score / 10) * 100

        # Verdict
        if final_score_out_of_100 >= 80:
            verdict = "🟢🟢 Very high score"
        elif final_score_out_of_100 >= 65:
            verdict = "🟢 High score"
        elif final_score_out_of_100 >= 50:
            verdict = "⚪ Middle score"
        elif final_score_out_of_100 >= 35:
            verdict = "🔴 Low score"
        else:
            verdict = "🔴🔴 Very low score"

        return {
            'symbol': symbol,
            'scores_per_framework': scores,
            'average_score_per_framework': round(avg_score, 2),
            'final_score_100': round(final_score_out_of_100, 2),
            'verdict': verdict,
            'data_used': {
                'pe': pe,
                'roe': roe,
                'growth': growth,
                'debt_equity': de,
                'beta': info.get('beta'),
                'market_cap_cr': info.get('marketCap', 0)/10000000
            }
        }
    except Exception as e:
        return {'error': str(e)}

def display_results(result):
    """Display analysis"""
    if not result or 'error' in result:
        print(f"❌ Could not analyze")
        return

    symbol = result['symbol']
    print(f"\n{'='*70}")
    print(f"🧠 27-FRAMEWORK CONSENSUS: {symbol}")
    print(f"   Date: {datetime.now().strftime('%d %b %Y %H:%M IST')}")
    print(f"{'='*70}\n")

    print(f"📊 LIVE DATA:")
    data = result['data_used']
    print(f"   P/E: {data['pe']:.2f}")
    print(f"   ROE: {data['roe']:.2f}%")
    print(f"   Growth: {data['growth']:.2f}%")
    print(f"   D/E: {data['debt_equity']:.2f}")
    print(f"   Beta: {data['beta']}")
    print(f"   Market Cap: ₹{data['market_cap_cr']:.0f} Cr")

    print(f"\n🏛️ FRAMEWORK SCORES (Out of 10):")
    print("-" * 70)

    # Display in 2 columns
    items = list(result['scores_per_framework'].items())
    half = len(items) // 2 + 1
    for i in range(half):
        left = items[i] if i < half else ('', '')
        right = items[i + half] if i + half < len(items) else ('', '')
        emoji_l = "🟢" if left[1] >= 7 else ("🟡" if left[1] >= 5 else "🔴")
        emoji_r = "🟢" if right[1] >= 7 else ("🟡" if right[1] >= 5 else "🔴") if right[0] else ""
        print(f"   {emoji_l} {left[0]:20s} {left[1]:4.1f}    {emoji_r} {right[0]:20s} {right[1] if right[0] else ''}")

    print(f"\n📊 OVERALL CONSENSUS:")
    print(f"   Average Framework Score: {result['average_score_per_framework']}/10")
    print(f"   Final Score: {result['final_score_100']}/100")
    print(f"   In words: {result['verdict']}")
    print("   A score, not investment advice.")

def main():
    import sys
    symbol = sys.argv[1].upper() if len(sys.argv) > 1 else 'RELIANCE'
    result = apply_27_frameworks(symbol)
    display_results(result)

    # Save
    if result:
        filepath = os.path.join(os.path.dirname(__file__), f'framework_analysis_{symbol}.json')
        write_json(filepath, result)
        print(f"\n✅ Saved: {filepath}")

    print(f"\n{'='*70}")
    print(f"✅ FRAMEWORK CONSENSUS ENGINE COMPLETE")
    print(f"   Usage: python framework_consensus_engine.py SYMBOL")
    print(f"{'='*70}\n")

if __name__ == "__main__":
    main()
