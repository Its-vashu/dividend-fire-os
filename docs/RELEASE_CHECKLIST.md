# RELEASE CHECKLIST — Dividend FIRE Operating System V2.0 (RC1)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

Check date: 2026-07-13. Method: automated green-proof + 4-stream review (module completeness, scheduled
tasks/paths, CFO evidence + dashboard panels, code hygiene). One blocker found and **fixed**; the rest
are accepted non-blocking warnings.

## A. Green-proof (all PASS)
- [x] **Secret guard** — `git grep` finds no leaked Telegram token in the tree.
- [x] **Test suite** — `pytest engines/testing app/tests` → **924 passed, 1 xfailed** (`AUTH_ENABLED=false`).
- [x] **Import-smoke** — every production module named in `ci.yml` imports → **103/103**.
- [x] **Live server** — a real uvicorn serves **every** route 200 (`/`=307 redirect, `/logout`=303 correct;
      `/valuation` degrades to 200 on an external-API blip).
- [x] **System health** — `system_health` verdict not DEGRADED; registry ↔ cron ↔ health drift-guarded.

## B. RC review results
### 1. Every production module: documentation / tests / registry / citations
- [x] **Docstrings** — all 33 registry engines have a module docstring.
- [x] **Tests** — all **14 core** engines have a direct test (`test_core_engines_have_tests` passes); a
      meta-test fails loudly if a future core engine lacks one.
- [x] **Registry** — every engine that writes a committed artifact has a registry row; every registry
      artifact has a producer (verified — 0 without producer).
- [x] **Citations** — every recommendation/KPI engine emits a `_meta` + `sources`; measurement/data
      engines (validators, NAV, regime) are themselves the evidence and need no citation.
- ⚠️ **Warning** — 3 best_effort engines lack a direct unit test: `dip_hold_scanner`, `amfi_nav`,
      `market_regime` (network/data engines; import-smoked + integration-exercised). → V2.1.

### 2. Scheduled tasks — [x] every cron command in `autonomous_daily.yml` resolves to an existing
      (non-archived) module; V2.0 CFO chain ordered correctly (drift→income_risk→sip→cfo_core→…→cfo_report).
### 3. Artifact paths — [x] every registry artifact + every `git add -f` entry has a producing step
      (verified after the blocker fix).
### 4. Dashboard panels — [x] all ~28 routes render 200; the 3 required V2.0 panels are wired
      (`/cockpit`→CFO 10-Q, `/goal`→verifier, `/advisor`→decision journal); no route reads a dead artifact.
### 5. CFO answers — [x] all 10 answers cite a producible artifact/policy → **0 dangling citations**;
      Rule #65 confirmed (no direction/prediction language).
### 6. Code hygiene — [x] **no** TODO / FIXME / HACK / XXX / WIP / NotImplementedError in production code;
      "deprecated/legacy" markers are all documentation of history (OK).
- ⚠️ **Warning** — bare `except:` in `shared/multi_source_data_engine.py` (7) + `engines/analysis/
      realtime_alert_engine.py` (3); network-fetch code with fallbacks. Cosmetic. → V2.1.

## C. Blocker log
| # | Blocker | Fix | Status |
|---|---|---|---|
| 1 | CFO Q7 / `/salary-calendar` cited `dividend_salary_calendar.json`, which **no producer wrote** (permanently-stale evidence) | wired the engine into the cron + auto-commit + registry; Q7 also falls back to the produced `holdings_calendar.json` | **FIXED + verified** |

## D. Accepted warnings (non-blocking, tracked for V2.1)
1. 3 best_effort engines without a direct test (above).
2. Bare `except:` in 2 network modules (above).
3. Slow live pages (`/valuation` `/seasonality` `/scorecard`) compute at request time → degrade to 200 on
   an external-API blip (cron-warming deferred).
4. `realtime_alert_engine` idle (default-off; its `live_predictions` source was retired) — retire or repoint.
5. Vestigial DB tables (`TradeIntent`, `DecisionJournal`) + unwired `cfo_adapter` (owner-approval, schema).

## E. Sign-off
- [x] All green-proof gates PASS · [x] all 6 review tasks complete · [x] 1 blocker fixed · [x] 0 blockers open.
- [x] Docs: `RELEASE_NOTES_V2.0.md`, `USER_MANUAL.md`, `OPERATOR_MANUAL.md`, this checklist.

**VERDICT: VERSION 2.0 RELEASE CANDIDATE — APPROVED.**
