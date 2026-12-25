"""
shared/ — Common utility modules used across the investment tooling.

Modules:
  - market_calendar       : NSE trading-day / holiday source-of-truth (Rule #83)
  - market_data           : validated read boundary for all price history
  - live_prices           : Cached CMP layer for the dashboard

Import convention (per migration on 03 Jun 2026):

    from shared import market_calendar as MC
    from shared.market_data import fetch_history
    from shared import live_prices
"""
