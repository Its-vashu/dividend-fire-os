# 📡 Market Intelligence Engine

**Built:** 25-Jun-2026 · **Type:** information + decision-support subsystem (NOT prediction).

## Why it exists
A holder can miss public news about a stock they own. The system watches holdings for
*catastrophic* news (`news_exit`) and *tomorrow's known events* (`event_radar`), but
nothing else **ties every public event to "which of MY stocks does this touch, and how
relevant is it?"** in one daily, explainable view. This engine is that awareness layer.

It is **not** a price predictor or an inside-news feed (Rule #65, Rule #5). It surfaces
PUBLIC information fast and maps it to personal exposure.

## What it does
Every run it:
1. **Collects + normalizes** public events from EXISTING engines (no new fetchers):
   - `event_radar` → earnings, ex-dividend, board meetings, corporate actions, FNO
     expiry, RBI/Fed policy, index rebalance (exchange/known events, HIGH confidence)
   - `dividend_safety` → **dividend cut-radar** flags (capital preservation)
   - `news_catalyst_module` → per-**holding** material news (sentiment label, our own
     neutral descriptor; raw third-party titles kept only as attributed evidence)
   - `fii_dii_module` → market FII/DII flow (factual rupee in/outflow — no direction)
2. **News quality:** source allow-list (drops twitter/reddit/telegram/whatsapp/rumour/
   anonymous/tipster…), dedupes identical stories, flags single-source items uncertain.
3. **Maps each event** to affected **holdings / watchlist / sector**, with:
   - **Impact level:** `LOW | MEDIUM | HIGH | UNKNOWN` (relevance/severity — *not* a
     price forecast)
   - **Action (the ONLY allowed verbs):** `No Action · Monitor · Review · Verify ·
     Needs Attention` — never BUY/SELL, never "price will rise/fall"
   - **Why:** a plain Hinglish reason, guard-checked
4. **Per-sector intelligence:** developments + watchlist + portfolio exposure + weight.
5. **Daily brief:** today's events · portfolio impact · watchlist impact · sector summary
   · dividend events · corporate actions · government actions · **risk alerts** · items
   requiring review · Opportunity-Fund watch.

## Honesty contract (enforced by tests)
| Rule | How |
|------|-----|
| **#65** no direction/price claim | every generated string passes `shared.honesty_guard.assert_no_direction_claims`; a third-party direction headline is **neutralized**, never emitted as our claim; regression test feeds direction-claim inputs and asserts zero leak |
| **#57** paper-first | action vocabulary cannot contain a trade verb (test asserts); no orders, ever |
| **#66** broker truth | holdings come from `holdings_store` (broker-confirmed lots) |
| **#67** canonical | reads `event_radar.json`/`dividend_safety.json`/`position_engine.json`; own output typed `derived` with `_meta.canonical_source` |
| **#5** manipulation | rumour/social/anonymous sources dropped |
| **#30** no fabrication | missing source → empty, never invented; a holding that matches no sector is listed verbatim in `unmapped_holdings` (with its weight %), never given a fabricated sector |

## Files
| File | Role |
|------|------|
| `engines/intelligence/portfolio_impact.py` | PURE: event → exposure + impact level + action + why |
| `engines/intelligence/sector_intelligence.py` | PURE: sector taxonomy (from `comprehensive_universe`) + exposure + developments |
| `engines/intelligence/market_intelligence.py` | collectors + normalize/dedup/source-filter + brief + `build()`/`_meta` |
| `outputs/reports/market_intelligence.json` | the artifact (events, impacts, sectors, brief) |
| tests | `test_portfolio_impact` · `test_sector_intelligence` · `test_market_intelligence` · `test_market_intel_no_prediction` (Rule #65 regression) |

## Where it shows up
- **`/cockpit`** — a "📡 Market Intelligence" panel (risk alerts + review items + sector
  chips). Reads the cron artifact (fast); falls back to a network-free build.
- **Daily brief** (`scripts/autonomous_brief.py`) — a "Market Intelligence" section
  relaying only *Needs Attention* + *Review/Verify* rows.
- **Cron** (`autonomous_daily.yml`) — runs post-close after `event_radar` + `dividend_safety`.
- **Manual:** `POST /api/run/market_intelligence` or `python engines/intelligence/market_intelligence.py`.

## Limitations / known gaps (honest)
- **Credit-rating, promoter-pledge, SEBI/RBI text, budget, commodity/currency, govt
  notifications** are **not wired to live feeds** — there is no free, reliable source in
  this repo. The category vocabulary + impact logic are ready, but those collectors are
  intentionally absent rather than fabricated (Rule #30). They can be added later as
  source adapters if a trustworthy public feed appears.
- **News** is fetched per-**holding** only (bounded; the whole universe would be slow and
  noisy). Watchlist/sector news is covered indirectly via `event_radar` events.
- Sentiment is keyword-based (from `news_catalyst`), not ML — good enough to flag
  *material* (non-neutral) news for review, not to grade nuance.
- It tells you **what to look at**, never what the price will do.
