# 🧊 FEATURE FREEZE — Evidence-Collection Mode

**Declared:** 24-Jun-2026 · **Authority:** this file + the target architecture.

## Why now
The high-ROI work is **done**:
- CFO Framework + Money Cockpit (24-Jun)
- Position Engine + Exit Framework + island connection (24-Jun)
- **Dividend Growth + Yield-on-Cost progression + Dividend CAGR + Goal Velocity (24-Jun) — the last high-ROI feature.**

Dividend Growth Tracking was the **only** remaining high-ROI *feature*.
Everything left is medium/low ROI (Portfolio Simulator, benchmark, Knowledge Graph), pure
*cleanup* (not a feature), or **un-codeable** (income growth = your career). Building more has
diminishing returns. The bottleneck is no longer code — it is **evidence + SIP + income**.

So: **feature development is FROZEN.** The project switches to evidence-collection mode.

## What "evidence-collection mode" means

### The goal of the mode
Stop building. USE the system daily. Collect real evidence so DATA — not more code — drives the
next decision. Specifically:
1. **Resolve the Rule #57 deploy gate** — does dip-hold reach 60%+ on 30+ resolved LIVE signals?
   (`forward_test_verdict.json`). Until it does: paper-only stays.
2. **Accumulate goal-velocity history** — more `dividend_roadmap_history` snapshots → a truer
   years-to-goal (a handful of snapshots is too small a base).
3. **Run the decision journal** (the highest-value *unused* habit).
4. **Log real dividends received** (`/dividends`) — the literal goal metric.

### ✅ ALLOWED during the freeze
- **Bug fixes** and data corrections.
- **Lean cleanup** (debt reduction, NOT features): trim cron 23→~15, merge pages 29→~10,
  rules 67→~12 → `HISTORY.md`, purge the ~2 MB dead artifacts, stamp the 2 drift docs SUPERSEDED.
- **Documentation** updates.
- **Evidence capture** (journal, dividend ledger, capital_store edits via UI).

### ❌ NOT allowed during the freeze
- New prediction systems.
- New AI agents.
- New dashboards / pages.
- Any new "feature."

### Duration
**6 months, OR until the forward-test gate resolves** (whichever first), then re-evaluate.

### How a frozen feature gets un-frozen
Only with **measured evidence from USING the system** that a specific feature would improve
**Dividend Income** OR **Capital Preservation** OR **Decision Quality** — and it passes the
12-month archive rule (anything not used in 12 months is archived). "It would be nice" is not enough.

### 🔓 Un-freeze log
- **25-Jun-2026 — Owner-approved correctness exception (now CLOSED).** Three fixes, *not* new
  features, completed then freeze resumed: (1) **Inflation-adjusted Goal Tracking** — `goal_velocity`
  now shows the real-terms target (₹25k today = ~₹88k in 20y @6.5%) + honest real-pace need + that a
  flat additive pace can't catch an inflating target (decision-correctness). (2) **Holdings Staleness
  Guard** — `holdings_store.staleness()` + a `/cockpit` banner when holdings.json is old/undated
  (Rule #66 safety). (3) **Passive Benchmark** — `engines/analysis/passive_benchmark.py` compares the
  portfolio's trailing-window total return vs NIFTYBEES to
  answer "is active selection justified?" — a measurement, no forecast (Rule #65). 612 tests green;
  all generated strings honesty-guard clean. **Freeze is back in force. Next phase = evidence collection.**

- **25-Jun-2026 — Market Intelligence Engine.** Justification meets the un-freeze bar:
  it closes a **Decision Quality + Capital Preservation** gap — a holder can miss public news
  about a stock because no surface ties "this public news → which of MY stocks, how
  relevant." Built `engines/
  intelligence/` (market_intelligence + portfolio_impact + sector_intelligence) as an
  **awareness layer** that REUSES existing engines (event_radar, dividend_safety,
  news_catalyst, fii_dii) — no new prediction system, no new fetchers, no auto-trade.
  Surfaced on the EXISTING `/cockpit` page + the daily brief (no new dashboard page).
  Fully Rule #65/#57/#66/#67-compliant with a regression test asserting zero direction
  claims. See `docs/MARKET_INTELLIGENCE.md`. Freeze otherwise remains in force.

## The evidence dashboard (what to watch — all already built)
| Signal | Where | Decides |
|--------|-------|---------|
| Current dividend ₹/mo | `/goal`, `dividend_roadmap.json` (canonical) | progress to ₹25k |
| **Goal velocity + years-to-goal** | `/goal`, `dividend_goal_velocity.json` | am I on track / accelerate? |
| **Dividend growth + shrinkers** | `/goal`, `dividend_growth.json` | is income compounding / any traps? |
| Forward-test gate | `/strategy`, `forward_test_verdict.json` | deploy real money? (Rule #57) |
| Position actions | `/risk`, `position_engine.json` | what to do with each holding |
| Dividend-cut radar | `/risk`, `dividend_safety.json` | capital preservation |
| Net worth + cockpit | `/cockpit`, `money_cockpit.json` | whole picture + daily action |

## The honest north star (unchanged, on every surface)
**The monthly dividend moves on the SIP and on income, not on these engines.**
The engines now keep that slow-compounding capital *safe, disciplined, and measured* — that is
their job, and it is complete. The owner's job is income and the SIP.
