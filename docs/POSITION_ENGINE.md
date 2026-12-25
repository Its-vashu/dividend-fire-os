# Position Engine + Exit Framework

**Built:** 24-Jun-2026 · **Status:** live, covered by tests, information only

This is the **unifier**: ONE verdict per holding, combining every existing per-holding engine,
and the **bridge between two islands** that were otherwise disconnected.

## The problem it solves
Without it the system is two islands joined only by a human reading two pages:
the *signal island* flagged a stock as matching the price filter while the *steward island* had
its own status for the same stock.
**No engine reconciled signal-vs-position.** The Position Engine is that reconciliation.

## What it combines (reads artifacts, never recomputes — Rule #67)
| Input | Artifact | Used for |
|------|----------|----------|
| Holdings + action | `holding_actions.json` | weight, cmp, ex-date, base HOLD/TRIM/REVIEW |
| Drawdown lens | `drawdown_lens.json` | DIP vs **VALUE_TRAP** |
| Dividend safety + cut radar | `dividend_safety.json` | SAFE/MODERATE/**DANGER**, durability |
| Earnings quality | `earnings_quality.json` | **RED_FLAG** rot |
| Deep verify | `deep_verify_top.json` | CLEAN_LEAD / WAIT / AVOID |
| **Opportunity Fund (signal island)** | `opportunity_fund.json` | price-filter zone, **gated** |
| Capital / cash | `capital_store.json` | is there cash to deploy |
| Risk | `holding_actions` weight | concentration (>15%) |
| News guard | `news_driven_exit_alerts.json` | EXIT_NOW catastrophic |

## Output — one of six verdicts per holding
`ADD` · `HOLD` · `TRIM` · `REPLACE` · `EXIT` · `WATCH` — each with `reasons`, `evidence`,
`triggered_rules`, `paper_only`, `signal_influenced`, `ex_date_caveat`.

These six words are internal codes for sorting and counting. A user never sees them: pages, the
daily brief and the phone app show neutral text such as "No flags", "Outside your limits" or
"Needs a look" (`shared/plain_words.py`). A code is not an instruction to trade.

**Priority (capital-preservation first):** `EXIT > REPLACE > TRIM > ADD > WATCH > HOLD`.
If a name is *both* dividend-DANGER and deploy-eligible, **EXIT wins** (a tested invariant).

## The island connection
The signal island is **demoted to a sensor**. Its only influence on the portfolio is the **ADD**
verdict: a held name that is *also* in the price-filter zone **and** dividend-safe
**and** not AVOID-verified becomes `ADD` — **paper-gated** (`paper_only=True`) until the
forward-test gate passes (Rule #57). Controlled, verified, gated, explainable. `signal_influenced=true`
marks exactly the verdicts the signal island drove.

## The Exit Framework — 7 deterministic rules (`engines/position/exit_framework.py`)
Philosophy: **dividend-FIRE = default HOLD FOREVER. Exit = thesis break, never a profit-take.**
No price-target sell, no trailing stop.

| # | Rule | Trigger | Verdict |
|---|------|---------|---------|
| 1 | dividend_cut_risk | safety DANGER → EXIT; cut-radar → WATCH | EXIT / WATCH |
| 2 | valuation_excess | current yield ≤ 0.65 × yield-on-cost (price ran up vs dividend, real payer) | TRIM |
| 3 | better_replacement | **strongly** flagged (DANGER/value-trap/RED_FLAG) + other names match the filter | REPLACE |
| 4 | thesis_broken | catastrophic news / value-trap / earnings RED_FLAG | EXIT (REPLACE if value-trap) |
| 5 | capital_reallocation | tiny position (<0.7% weight, <₹50/yr dividend) | REPLACE / consolidate |
| 6 | risk_concentration | weight > 15% | TRIM |
| 7 | opportunity_cost | strongly-flagged + deployable cash + candidates | WATCH |

**valuation_excess is NOT a prediction** — it is a ratio of known facts (current yield vs your
own yield-on-cost), never "it will fall" (Rule #65).
A mere cut-radar (watch-level) **never** forces rotation — only strong flags do (so we don't
churn a 20-year compounder).

## What a run looks like
Every holding gets one verdict, and the summary counts them: `EXIT` (catastrophic news), `REPLACE`
(value traps, earnings rot, tiny or dead positions), `TRIM`, `WATCH` (cut radar), `HOLD` and `ADD`.
`ADD` stays empty while the opportunity bucket is Rs 0 or the live gate is closed.

## Rules intact (each tested)
- **#57:** ADD is the only verdict touching the deploy path; `paper_only=True` until the gate
  passes. **Nothing is ever auto-executed** (`no_auto_trade: true`, `advisory_only: true`).
- **#65:** no rule predicts price/direction; every reason passes `honesty_guard`.
- **#67:** every input is read from its canonical/owned artifact; nothing recomputed.

## Where it shows up (no new dashboard)
- Existing **`/risk`** page — a "status per holding" section at the top (builds live, network-free).
- Cron (`autonomous_daily.yml`, post-close): runs `dividend_safety` → cockpit/allocation/opportunity
  → CFO → `position_engine`; commits `position_engine.json`.
- `POST /api/run/position_engine` for manual trigger.
- The daily brief lists only holdings with a flag.

## CI
`test_exit_framework.py` (11) + `test_position_engine.py` (12) — network-free.

## What it does NOT do
No auto-trade. No profit-target sells. No price prediction. A status says
what a rule found; what to do about it is the user's own decision.
