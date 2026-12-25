"""Market Intelligence Engine (built 25 Jun 2026).

An INFORMATION + decision-support subsystem — NOT a prediction engine.

It continuously normalizes important PUBLIC information (corporate actions, results,
dividends, board meetings, credit/pledge, macro/RBI/SEBI/budget, FII-DII, material
news) from EXISTING engines, then explains how each event may be RELEVANT to the
user's holdings / watchlist / sectors / dividend income / Opportunity Fund.

Hard constraints (enforced by tests):
  * Rule #65 — never claims direction or future price. Output verbs are limited to
    Review / Monitor / No Action / Verify / Needs Attention. shared.honesty_guard
    asserts every generated string.
  * Rule #57 — paper-first; never emits BUY/SELL or an order.
  * Rule #66 — holdings come from the broker-truth holdings_store.
  * Rule #67 — reads canonical artifacts; its own outputs are typed `derived`.

It REUSES (never duplicates): engines.data.event_radar, engines.data.news_catalyst_module,
engines.data.fii_dii_module, engines.analysis.dividend_safety, shared.honesty_guard,
engines.data.comprehensive_universe.
"""
