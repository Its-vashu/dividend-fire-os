# CFO Framework + Money Cockpit

**Built:** 24-Jun-2026 · **Status:** live, CI-green, paper-only (Rule #57) · **AI:** optional (works with zero AI)

This is the subsystem layer from the final target architecture (sections 7.1, 7.3, 7.4, 7.5).
It is a **dividend-compounding cash layer**: it models the money that *feeds* the portfolio
(emergency fund, opportunity bucket, SIP), routes each rupee, and gives a single CFO brief —
all reading the canonical KPIs, never predicting the market.

## The one design principle
The deterministic core (layers below) runs with **zero AI**. The CFO "voice" is an optional,
swappable skin. If access to an LLM ends, the system loses eloquence, **not function**.

## Components

| File | Role | Output | AI? |
|------|------|--------|-----|
| `shared/capital_store.py` | 3-bucket cash state: emergency `{current, floor}`, opportunity `{balance, target}` (SIP stays in `income_store`, Rule #67) | `capital_store.json` | no |
| `engines/cockpit/money_cockpit.py` | Unified view: net worth + dividend + emergency + opportunity + SIP + investable cash + rule-based flags | `outputs/reports/money_cockpit.json` | no |
| `engines/allocation/capital_allocation.py` | Rupee router: SIP → emergency floor → opportunity → reinvest | `outputs/reports/capital_allocation.json` | no |
| `engines/allocation/opportunity_fund.py` | 3-bucket deploy framework — the ONLY place the dip filter touches the opportunity bucket, **paper-gated** | `outputs/reports/opportunity_fund.json` | no |
| `engines/advisor/cfo_core.py` | Deterministic CFO brief synthesized from the four above | `outputs/reports/cfo_advice.json` | no |
| `engines/advisor/cfo_adapter.py` | Model-agnostic skin: `advise(state, det_text, provider)` — cloud model/local model/none | (in-process) | optional |

## Key numbers (canonical, Rule #67)
- `emergency_fund_current`, `emergency_fund_floor`, `opportunity_fund_balance` → `capital_store.json`
- `monthly_sip` → `income.json` (owned by `income_store`, not duplicated)
- `net_worth_total`, `current_monthly_dividend`, … → unchanged canonical sources
- **Investable cash** (derived) = `opportunity.balance + max(0, emergency.current − emergency.floor)` — deploy bucket plus emergency surplus over the floor; never dips into the floor.

## Rule bindings (enforced in code + tested)
- **#57 paper-only:** `opportunity_fund.deploy_plan` reads the dip-hold forward-test gate;
  if `gate_met` is False (or unknown — safe default), **every** deploy rec is `PAPER_DEPLOY`
  / non-deploy with `paper_only=True`. A hard `assert` forbids any real `DEPLOY` while the
  gate is closed. The engine never emits an order. (`test_opportunity_fund.py`)
- **#65 no prediction:** every cockpit/CFO string passes `honesty_guard.assert_no_direction_claims`.
  The CFO **adapter rejects any model output containing a direction claim** and falls back to
  the deterministic brief. (`test_money_cockpit.py`, `test_cfo_core.py`, `test_cfo_adapter.py`)
- **#10 privacy:** the adapter blocks cloud providers (openai/gemini/anthropic) unless
  `CFO_ALLOW_CLOUD=1`; default provider `none` sends nothing anywhere; `local` is privacy-OK.
- **#66 broker truth:** holdings/positions come from `holdings_store`; the deploy path uses
  multi-source `deep_verify` (CLEAN_LEAD) before any name is eligible.
- **#67 one canonical KPI:** cockpit *reads* headline numbers via `resolve_kpi`, never recomputes.

## How the islands connect
The old "signal island" is demoted to a **sensor**: a name is deploy-eligible only if it is in a
dip-filter zone (or on the deep-value list) **and** not on the dividend-cut DANGER list
**and** CLEAN_LEAD-verified **and** the opportunity bucket has cash **and** the gate is met.
While the gate is closed or the bucket is empty, every candidate routes to `WAIT_FUND_BUCKET`.

## Model-agnostic operation
| Provider | Behaviour |
|----------|-----------|
| `none` (default) | deterministic CFO core text (no AI) |
| `local` (Ollama) | private; reasons over the structured state |
| `openai`/`gemini`/`anthropic` | blocked unless `CFO_ALLOW_CLOUD=1` (Rule #10) |
| any model output with a direction claim | **rejected** → deterministic fallback (Rule #65) |
| no model / failure / empty | graceful fallback to deterministic |

Env: `CFO_PROVIDER` (default `none`), `CFO_ALLOW_CLOUD` (`1` to permit cloud), `CFO_LOCAL_URL`,
`CFO_LOCAL_MODEL`.

## Where it shows up
- **`/cockpit`** (new home page): cards + CFO brief + this-month allocation + opportunity-fund
  deploy state. Builds live (network-free), fresh even with the laptop scheduler off.
- Cron (`autonomous_daily.yml`, post-close): runs cockpit → allocation → opportunity → CFO after
  the canonical registry + forward-test verdict, commits the 4 artifacts + `capital_store.json`.
- CI (`ci.yml`): 6 new test suites (+ `test_canonical_registry`, previously un-wired) + 6 import smokes.

## Tests
`test_capital_store` (7) · `test_money_cockpit` (10) · `test_capital_allocation` (7) ·
`test_opportunity_fund` (7) · `test_cfo_core` (8) · `test_cfo_adapter` (10) — all network-free.
Full suite: **470 passed**.

## What this does NOT do
No price/direction prediction. No auto-trading. No real-money deploy until the forward-test
gate passes (Rule #57). It does not do accounting or file ITR — that is a CA's job.
It only reminds you to keep business money, if you have any, apart from personal money.
