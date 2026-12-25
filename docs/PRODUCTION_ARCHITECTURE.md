# PRODUCTION ARCHITECTURE — Dividend FIRE Operating System (V1.0 target)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

> **Status authority note.** `docs/ARCHITECTURE.md` remains the authority for **how the system runs
> today**. This document is the authority for **what V1.0 should become** — the productization target,
> the consolidation map, the migration plan, and the release roadmap. Where this doc and ARCHITECTURE.md
> describe the *same current fact*, ARCHITECTURE.md wins; where this doc describes the *target*, this wins.
> Written 2026-07-11, when the project moved from research to product.

## V1.0 EXECUTION STATUS (updated 11-Jul-2026)

The migration plan in §2 has been **executed through M4** (all green, 861 tests):

| Step | What | Status |
|---|---|---|
| M0 | archive research one-shots + shared orphans + stale reports | ✅ done |
| launchers | 10 broken `.bat` → `archive/scripts/` | ✅ done |
| **M1** | decouple app from the V8 lineage; archive 5 modules (`master_daily_engine_v2`, `daily_signal_system`, `sector_specialist_engines`, `earnings_avoidance`, `transaction_cost_simulator`); keep `precision_engine_v8`+`expanded_universe` (live-validation/phased deps) | ✅ done |
| **M2 (registry unification)** | health + cron gate already derive from `engine_registry`; added `test_engine_registry_sync.py` (5 tests) so registry↔cron↔health can never drift; scheduler documented as default-off local mirror | ✅ done |
| **M3** | new `decision_journal` engine → committed JSON ledger (Rule #25, dedup, paper-only) wired into cron + registry + `/advisor`; `holdings_dividend_verification` surfaced on `/goal` (Rule #66); canonical registry Health OK; dead refs swept | ✅ done |
| **M4 (polish)** | app → V1.0.0 (informative registry-driven boot log); footer/version; nav already grouped; docs synced (this block + DEPENDENCY_GRAPH + ARCHITECTURE) | ✅ done |
| M5 | full suite green after every step (861 passed / 1 xfailed) | ✅ continuous |

**Remaining (needs owner approval — behavior/schema change):** drop the vestigial `TradeIntent`/`DecisionJournal` DB tables via an Alembic migration (superseded by the JSON ledger); optionally retire `realtime_alert_engine` (now idle — read the archived `live_predictions.json`); wire-or-archive `cfo_adapter`; add per-engine schema/smoke tests for the untested live signal engines (V1.5). None block V1.0.

## V2.0 — PERSONAL CFO (13-Jul-2026)

The Advisor domain was elevated into a **deterministic CFO** that continuously answers the owner's
10 standing questions, **each answer citing its validated artifact/policy** (no prediction, no market
timing, paper-only). Built on validated knowledge only — no new research reopened.

| Piece | What | Answers |
|---|---|---|
| `engines/advisor/cfo_questions.py` | the 10-question answer sheet (pure, each answer + `source` citation); wired into `cfo_core` + surfaced as a panel on `/cockpit` | Q1-Q10 |
| `engines/advisor/cfo_report.py` | weekly + monthly CFO report (deltas from history + outstanding items) | weekly review, monthly report |
| `engines/analysis/income_risk.py` | income concentration (HHI) + **income-at-risk** (dividend riding on DANGER/cut-radar holdings) — the dividend-investor's real risk, distinct from price-weight | "What risks require attention?" |
| `engines/allocation/allocation_drift.py` | current vs target asset-class allocation (sleeve→class crosswalk), drift flags + rebalance direction | "Which allocations drifted?" |
| `engines/allocation/sip_allocator.py` | whole-share split of the monthly SIP using **only earned factors** (yield/low-vol/low-dd; growth/momentum excluded per FACTOR_ABLATION). The dip bonus it had at first was removed after the dip idea was falsified (see §0). Excludes DANGER | "Where should this month's money go?" |

All 4 new engines are registry-tracked (best_effort), cron-wired (run before `cfo_core` so it cites
fresh artifacts; `cfo_report` after), committed by the auto-commit, and covered by 34 pure-logic tests.
Every answer degrades gracefully + still cites where the number would come from. The 5 existing CFO
functions (daily brief, tax, risk dashboard, goal dashboard, opportunity watchlist, timeline) are
reused as-is — the CFO is a **synthesis + gap-fill layer**, not a redesign.

## 0. What this system is (and is not)

It is an **honest, single-user, free-data investing operating system**: a mini-Aladdin for risk +
discipline + tracking + explainability. It is **not** an alpha engine. The research program is
**FROZEN** (0 deployable trading edges after the full research program; see
`docs/research/EVIDENCE_LEDGER.md`). ~~The single validated edge is *dip-buy-and-hold quality*
(paper, Rule #57).~~ **FALSIFIED 26-Jun-2026** — a matched random entry beats it
(`dip_steelman.json`, trade-level n=1382, p=0.0; `dip_clusterrobust.json`, stock-level
clustering-robust, random beat dip in 45 of 47 stocks, p=0.0). There is currently no validated
edge, consistent with the FROZEN line above. Value = **process, not prediction** (Rule #65). The
binding lever on the ₹50k/mo goal is **contribution/income** (Lever-2), not the code.

Governing rules carried into production: **#1** verify prices live · **#10** local/private · **#57**
paper-only until the live gate · **#65** measure-don't-predict · **#66** multi-source, broker = holdings
authority · **#67** one canonical writer per KPI.

---

## 1. FINAL PRODUCTION ARCHITECTURE

### 1.1 The layered model (survives into V1.0)

```
 ┌──────────────────────────────────────────────────────────────────────────┐
 │  PRESENTATION   app/ (FastAPI + HTMX, auth-gated, :8001)                   │
 │                 ~24 server-rendered pages + JSON API + Telegram brief      │
 ├──────────────────────────────────────────────────────────────────────────┤
 │  ORCHESTRATION  GitHub Actions autonomous_daily.yml  ← THE single runner   │
 │                 app/scheduler.py = dormant local mirror (default-off)      │
 │                 scripts/run_engine.py = per-engine exec + health log       │
 ├──────────────────────────────────────────────────────────────────────────┤
 │  LOGIC          engines/<domain>/*.py  (~46 live engines, pure functions)  │
 │                 each: read stores/artifacts → compute → write ONE artifact │
 ├──────────────────────────────────────────────────────────────────────────┤
 │  CONTRACT       shared/canonical.py  (one writer per KPI, Rule #67)        │
 │                 shared/engine_registry.py (core vs best-effort metadata)   │
 │                 shared/honesty_guard.py (Rule #65 direction-claim firewall)│
 ├──────────────────────────────────────────────────────────────────────────┤
 │  DATA           Tier-1 operational  = root JSON atomic stores (broker=auth)│
 │                 Tier-2 derived KPIs  = outputs/reports/*.json (registry)   │
 │                 Tier-3 ops/signal log= investment_ai.db (SQLite+Alembic)   │
 │                 Tier-4 research PIT   = outputs/data/research.db (gitignore)│
 └──────────────────────────────────────────────────────────────────────────┘
```

### 1.2 The 10 product domains (the 17 candidate modules, consolidated)

The requested 17 modules collapse onto **10 bounded domains**, each already built from an engine
cluster. Overlaps are merged; nothing new is invented.

| # | Product domain | Merges these candidate modules | Live engines (survive) | Pages |
|---|---|---|---|---|
| 1 | **Portfolio Cockpit** (home) | Portfolio Cockpit | `cockpit/money_cockpit` + `shared/holdings_store,networth,capital_store,live_prices` | `/cockpit` `/portfolio` `/networth` `/funds` |
| 2 | **Dividend OS** | Dividend OS + Dividend Calendar | `scanning/dividend_roadmap_tracker`(canonical) `dividend_growth` `goal_velocity` `holdings_calendar` `dividend_salary_calendar` · `analysis/dividend_safety` `holdings_dividend_verifier` · `shared/dividend_ledger,dividend_source` | `/goal` `/dividends` `/calendar` `/salary-calendar` |
| 3 | **Goal Timeline Engine** | Goal Timeline Engine | `analysis/goal_timeline`(canonical GTE) `fire_projection` · `strategy/income_lever_engine` | `/goal` `/income` |
| 4 | **Capital Allocation & Cash** | Capital Allocation Engine + Cash Management | `allocation/capital_allocation` `opportunity_fund` `allocation_policy` `position_sizing_policy` `profit_booking_policy` `cash_management_policy` · `shared/capital_store,tranche_store` | `/cockpit` `/tranches` |
| 5 | **Opportunity Scanner** | Opportunity Scanner | `prediction/dip_hold_scanner` `phased_conviction_engine` `deep_value_alert` `deep_verify` `profit_assured_engine` · `shared/watchlist_store` | `/opportunities` `/conviction` `/verify` `/watchlist` |
| 6 | **Holdings Health / Portfolio Doctor** | Holdings Health Monitor + Portfolio Doctor + Risk Engine | `position/position_engine`(unifier) `exit_framework` · `analysis/portfolio_risk_engine` `holding_action_engine` `drawdown_lens` `earnings_quality` · `scanning/black_swan_predictor` | `/risk` `/lessons` |
| 7 | **Market Intelligence & Corporate Actions** | Corporate Action Monitor + (news/events) | `intelligence/market_intelligence` `portfolio_impact` `sector_intelligence` · `data/event_radar` `news_catalyst_module` `fii_dii_module` `market_regime_detector` · `analysis/probability_bands` `big_move_flag` `move_attribution` `daily_movers_attribution` | `/buzz` `/cockpit` |
| 8 | **Tax Assistant** | Tax Assistant | `allocation/tax_checklist` · `shared/tax_helper` | `/tax` |
| 9 | **Advisor & Cadence** (AI orchestration + Explainable Decisions + Briefs) | CFO + Explainable Decision Engine + Daily/Weekly/Monthly Review | `advisor/cfo_core` `cfo_adapter` · `analysis/system_advisor` `system_health` · `scripts/autonomous_brief` | `/advisor` `/selfcheck` + Telegram |
| 10 | **Validation & Edge Honesty** (trust backbone) | (Rule #57 gate — the differentiator) | `validation/dip_hold_oos` `walkforward_validator` `edge_finder` `edge_health_monitor` `forward_test_verdict` `hold_tracker` `next_day_paper_tracker` `oneday_pop_probe` `band_walkforward` `band_calibration_tracker` · `shared/strategy_lab` | `/strategy` `/scorecard` `/valuation` `/seasonality` `/theories` |

Cross-cutting **Learning**: `learning/hold_outcome_learner` feeds Domain 5+10. **Execution**:
`execution/profit_to_dividend_pipeline` feeds Domain 4 (paper); `transaction_cost_simulator` is
**archived (V1.0 M1)**.

### 1.3 Final folder structure (keep — it is already clean)

```
app/            FastAPI: main, routes, engines(adapter), scheduler(dormant), security, db, telegram, news_exit, config
  templates/    Jinja pages (self-contained, no CDN)   static/   tests/
engines/        pure logic, ONE subdir per concern:
  advisor allocation analysis cockpit data execution intelligence
  learning position prediction scanning strategy validation
  research/     FROZEN — harness + ingest + coupled probes ONLY (57→20 after cleanup)
  testing/      the 852-test unit suite
shared/         stores + canonical + engine_registry + paths + guards (the contract/foundation)
outputs/        reports/ signals/ cache/ alerts/ trades/ data/ learning/   (generated)
docs/           ARCHITECTURE(how-today) · OPERATING_PRINCIPLES(law) · this file(target) · guides/ · research/(evidence)
scripts/        run_engine · cron helpers · ONE launcher (RUN_DASHBOARD.bat)
.github/workflows/  autonomous_daily.yml (runner) · ci.yml (gate)
alembic/        migrations for investment_ai.db
```

### 1.4 Final database design

**Decision: keep the two-tier JSON + canonical-registry model. A full RDBMS migration is NOT
justified** for a single-user local system — the atomic-JSON stores give durability (tmp+fsync+replace),
offline testability, git-diffable audit, and broker-as-authority (Rule #66) that a server DB would only
complicate.

| Tier | Store | Backing | Rule |
|---|---|---|---|
| 1 · operational state | `holdings.json` `assets.json` `capital_store.json` `income.json` `dividend_ledger.json` `tranches.json` `watchlist.json` | `shared/*_store.py` atomic JSON | #66 broker=authority |
| 2 · derived KPIs | `outputs/reports/*.json` | engines; **one writer per KPI** via `shared/canonical.py` (12 KPIs, 5 source files) | #67 |
| 3 · ops/signal log | `investment_ai.db` | SQLAlchemy 2 + Alembic (5 tables) | #25 journal |
| 4 · research PIT | `outputs/data/research.db` | sqlite3, gitignored, regenerable | anti-lookahead |

**Tier-3 V1.0 changes:** (a) **`decision_journal` is DONE** — the committed JSON ledger
(`engines/analysis/decision_journal.py` → `outputs/reports/decision_journal.json`) now records every
engine status (Rule #25, dedup, paper-only) and is wired into cron + registry +
`/advisor`. The vestigial `decision_journal` DB table is superseded and can be dropped via an Alembic
migration (owner-gated). (b) **retire `trade_intents`** (dormant, unused) or fold into the ledger. Keep
`signals/alerts/system_health`.

### 1.5 Final API surface

- **Pages** — server-rendered HTMX, auth-gated (session cookie, PBKDF2, lockout). ~24 live routes.
- **JSON** — `GET /api/signals`, `GET /api/health`, `POST /api/run/{job}` (auth-gated manual trigger).
- **V1.0 additions:** `GET /api/kpi/{name}` → resolves through `shared/canonical.py` `resolve_kpi()`
  (never fabricates; returns value+source or a reason). Make `POST /api/run/{job}`'s job list **derive
  from `engine_registry`** instead of the hand-kept `_JOBS` dict (23 entries) so it can't drift.
- **No public/external API. No auth-less endpoints** except `/login /logout /static /ping /favicon`
  (Rule #10 local-only).

### 1.6 Final scheduler + automation flow

**One runner: `autonomous_daily.yml`.** 4 cron lines (PRE-OPEN ×2, POST-CLOSE, WEEKLY-Sat), ~38 ordered
steps, `scripts/run_engine.py` wraps each critical engine (health log, always exit 0), then a
fail-loud health gate + auto-commit of artifacts back to `main`.

**Automation stages (target — driven by `engine_registry.cadence`):**

| Stage | When (IST) | Produces |
|---|---|---|
| PRE-OPEN | ~11:30 / 11:45 (queue-adjusted) | market_regime, mover_scan, dip_hold_candidates, phased_conviction, deep_value_alert, **Telegram brief** |
| POST-CLOSE | 15:45 | close-record, dividend_roadmap+verifier, portfolio_risk, holdings_calendar, holding_actions, networth, fire_projection, mf_leak, drawdown_lens, earnings_quality, goal_timeline, all allocation policies, tax_checklist, **canonical_registry**, forward_test_verdict, money_cockpit, capital_allocation, opportunity_fund, cfo_advice, position_engine, market_intelligence, system_advisor, system_health, **brief** |
| WEEKLY | Sat 10:00 | walkforward_results, edge_finder, **dip_hold_oos** (the dip test), oneday_pop_probe, edge_health, band_walkforward, black_swan_alert, nse_equity_master |
| FINALIZE | every run | system_health (authoritative), auto-commit, run-health gate + alert |

**V1.0 scheduler change — DONE.** `app/scheduler.py` is no longer coupled to the V8 lineage. It is now
a **registry-driven, default-off local mirror** (`SCHEDULER_ENABLED=false` by default) that runs the
*same* engine list as the cron (from `engine_registry`), so a laptop run can never diverge from cloud.
The V8 jobs were removed.

### 1.7 Final user workflow

| Cadence | Time | Do |
|---|---|---|
| Daily | 2 min | Read Telegram brief → open `/cockpit` → look at the ONE `TOP FOCUS` |
| Weekly (Sat) | 15 min | `/strategy` (test results) + `/risk` (any flags?) |
| Monthly | 1 hr | `/goal` (timeline) → `/income` (log income = the lever) → `/portfolio` (update lots) → `/dividends` (log credits) |
| Event-driven | — | `/opportunities` filter match → `/verify/{sym}` → `/tranches` (paper log) |

**Final tap is always the user. No auto-trade** (discipline; Rule #57).

### 1.8 Final dashboard (nav grouping)

Home = `/cockpit`. Group 31 pages into 6 nav sections:
**Money** (cockpit·portfolio·networth·funds·dividends·tax) · **Goal** (goal·income) · **Opportunities**
(opportunities·conviction·watchlist·verify·tranches) · **Health** (risk·advisor·selfcheck·lessons) ·
**Intelligence** (buzz·calendar·salary-calendar) · **Honesty** (strategy·scorecard·valuation·seasonality·theories).
Retire orphan `/today` (empty in cloud-only mode, not in nav). Surface `holdings_dividend_verification`
(currently produced but unread) as a panel on `/goal`.

### 1.9 Final AI orchestration

**Deterministic-first, LLM-optional, never-in-the-money-loop** (Rule #65):

1. `system_advisor` + `cfo_core` build the daily narrative **deterministically** from real signals
   (stale-edge, review/trim, ex-dates, opportunities, income lever, gate). No LLM decides money.
2. `cfo_adapter` = model-agnostic skin — V1.5 wire it so an optional LLM only **rephrases** the
   deterministic advice into Hinglish, hard-guarded by `honesty_guard.find_direction_claims` (any
   "will go up" style claim is stripped/rejected).
3. A **periodic deep review**, started by a person, checks integrity and brings new ideas,
   **outside** the daily loop.
4. Every user-facing string passes `honesty_guard`; every KPI resolves via `canonical.py`.

### 1.10 Final testing strategy

- **Keep** the 852-test deterministic core (stores, canonical registry+consistency, allocation/policy,
  validation science, migrations, auth, atomic writes).
- **Close the inverted-coverage gap:** live network signal engines (`profit_assured_engine`,
  `phased_conviction` path, `move_attribution`, `next_day_target_generator`, `news_catalyst_module`,
  `portfolio_risk_engine`) have **no unit test**. Add thin **"runs write=False + emits schema-valid
  artifact"** tests (network mocked) for every `engine_registry` `core` engine.
- **Contract test:** assert every `engine_registry` engine imports and that its declared artifact is a
  registry-consistent shape.
- **CI** stays: secret-guard → app tests → engine tests → import-smoke, with `AUTH_ENABLED=false`
  (required — else the 17 auth-gate smoke tests spuriously 401). ~2 min, no money touched.

---

## 2. MIGRATION PLAN (sequenced, reversible)

| Step | Action | Touches | Risk | Verify |
|---|---|---|---|---|
| **M0 ✅ done** | Archived 37 research one-shots → `archive/engines/research/`; 2 dead `shared/` orphans → `archive/shared/`; 8 stale reports → `archive/legacy_reports/`; tidied `shared/__init__.py` | working tree only | none | **852 passed / 1 xfailed (green)** |
| **M1** | **Decouple app from the overfit V8 lineage**, then archive `precision_engine_v8`, `master_daily_engine_v2`, `daily_signal_system`, `sector_specialist_engines`, `earnings_avoidance`, `transaction_cost_simulator`, `expanded_universe` (7). ⚠️ `daily_signal_system` writes `live_predictions.json` read by `news_exit` → repoint `news_exit` to a live source first. Update `app/engines.py`, `app/scheduler.py`, `app/db.py` comments, `ci.yml` import list. | app/, ci.yml | **med** | import-smoke + full suite green |
| **M2** | Remove/replace 10 broken `.bat` launchers (paths point at archived/streamlit_legacy). Keep `RUN_DASHBOARD.bat`; update `scripts/README.md`. | scripts/ | low | manual: RUN_DASHBOARD launches |
| **M3** | Wire `decision_journal` writes on every Advisor status; retire/fold `trade_intents`. Surface `holdings_dividend_verification` on `/goal`. Wire `cfo_adapter` into brief **or** archive it. Decide `dividend_salary_calendar`: keep (it is small) or merge into `/calendar`. | app/, engines/advisor | low-med | new tests + suite |
| **M4** | Single-source the cron engine list + `app/scheduler.py` + `system_health` from `engine_registry` (cadence/criticality fields) — kill YAML/registry drift. | .github, app/, shared | med | dry-run cron dispatch |
| **M5** | Add thin schema/smoke tests for every `core` live signal engine (network mocked). | engines/testing | low | CI green |

Each step is independently shippable and revertible. **Do not** reopen any FROZEN research (Evidence
Ledger: KILLED / NO-EDGE / COST-DOMINATED / PARKED / DATA-INCOMPLETE are permanent).

---

## 3. ARCHIVED COMPONENTS

**Done in M0:**
- `archive/engines/research/` ← 37 one-shot experiment modules (AF8d/e/f, AF9*, AF3 buyback, I1/I2/I2b/I3*/I5v2/v3, E1-E5, ensemble*, buyback_arb*, calendar probes: dividend_capture/expiry_week/turn_of_month/overnight_intraday/index_reconstitution/index_deletion, insider_cluster_retry). Evidence JSONs **kept in place** (they back `EVIDENCE_LEDGER.md`; "archive the experiment, preserve the evidence").
- `archive/shared/` ← `holiday_auto_updater.py`, `smart_data_fetcher.py` (0 references; superseded by `market_calendar` + `multi_source_data_engine`/`live_prices`).
- `archive/legacy_reports/` ← 4 dated session sweeps (`ev_inventory_final_sweep/ev_triage/os_change/deep_run_2026_07_11`) + 4 dead artifacts (`goal_velocity`(deprecated→`dividend_goal_velocity`), `portfolio_risk_dashboard`, `master_daily_log`(V1), `privacy_audit_report`).

**Kept (verified referenced — do NOT archive):** the 19 research harness/ingest/coupled modules named
in `ci.yml` + tests (`edge_harness`, `research_ingest`, `bhavcopy_ingest`, `delivery_ingest`,
`harness_acceptance`, `exit_framework_validation`, and the P/B probes `vol_targeting`/`risk_budget`/
`regime_guard`/`valuation_tilt`(+v2)/`insider_cluster`/`pead`/`delivery_micro`/`fii_flow`/`sector_rotation`/
`bulk_block`/`options_positioning`/`pledge_change`). Their cron-persisted evidence JSONs stay.

**Scheduled for archival (M1, needs app decoupling first):** the V8 sub-tree (7 modules above).

**Already archived (confirmed):** `archive/` (282 files) holds the entire ultra_/ultimate_/never_loss/
mega_top50/master_daily_engine-V1/mythos/precision_v2-v7 chain + `streamlit_legacy/`.

---

## 4. PRODUCTION ROADMAP

### V1.0 — "Honest Operating System" (consolidate + harden; NO new alpha)
Domains 1-10 formalized · M1-M5 complete · one runner · dead code archived · decision_journal wired ·
verifier surfaced · registry-single-sourced · nav grouped · all tests green · docs aligned.

### V1.5 — "Frictionless" (reduce user effort — the fatigue lever, Rule #12)
- Paytm read-only sync (`data/sync_paytm`) → holdings auto-refresh (Rule #66 broker=authority).
- `cfo_adapter` LLM-rephrase layer (Hinglish narration, honesty-guarded).
- Auto-assembled Monthly Review page; dividend-credit auto-suggest from ex-date calendar.
- Consolidate the 5 "Honesty" pages into one tabbed page; mobile polish.

### V2.0 — "Compounding co-pilot" (only if evidence earns it)
- **Real-money gate** (Rule #57): only if `forward_test_verdict` shows **60%+ on 30+ resolved live
  signals**; else the system stays paper-forever and says so.
- Income-lever integration: skill/freelance tracker feeding the GTE contribution input (the real lever).
- Optional broker-API execution **with mandatory human confirmation** (never silent).
- Multi-year evidence dashboard (YoC growth, dividend-received vs roadmap, drift-vs-benchmark).

---

## 5. REMAINING ENGINEERING WORK (post-M0)

1. M1 V8-lineage decouple + archive (biggest surface-area win; `news_exit`/`live_predictions` caveat).
2. M2 `.bat` cleanup.
3. M3 decision_journal wiring + verifier page + cfo_adapter decision.
4. M4 registry-single-sourcing (cron + scheduler + health).
5. M5 schema/smoke tests for core live engines.
6. V1.5/V2.0 items above.
**Not on the list:** any alpha/timing/factor research (permanently closed) or a relational-DB migration
(not justified). The ₹50k/mo timeline moves on **income + SIP**, not on any item here.

---

## 6. V1.0 DEFINITION OF DONE

- [ ] **One runner.** `autonomous_daily.yml` is the only scheduler that runs by default; `app/scheduler.py`
      is a registry-driven, default-off local mirror with **no V8 jobs**.
- [ ] **Dead code archived.** M0 done; V8 sub-tree archived after app decoupling; broken `.bat` removed.
- [ ] **One truth per number.** Every headline KPI resolves through `canonical.py`; `canonical_registry.json`
      Health = OK; no field exposes a projection under a real name (Rule #67).
- [ ] **Decisions are logged.** `decision_journal` is written on every status change (Rule #25).
- [ ] **Verifier visible.** `holdings_dividend_verification` surfaced in the UI (Rule #66 mistake-guard).
- [ ] **No drift.** Cron engine list + `system_health` + local scheduler all derive from `engine_registry`.
- [ ] **Green + honest.** 852+ tests pass in CI (`AUTH_ENABLED=false`); import-smoke covers every registry
      engine; `honesty_guard` on all user text; **Rule #57 paper-only intact, no new alpha claims.**
- [ ] **Navigable.** 31 pages grouped into 6 sections; `/today` retired or wired.
- [ ] **Recoverable + private.** Auth on; `scripts/backup_local.py` verified; nothing leaves the machine
      except the (opt-in, muted-by-default) Telegram brief.
- [ ] **Docs aligned.** `ARCHITECTURE.md` points here for the target; this file is the consolidation map.

**V1.0 is done when the system is a boring, honest, self-running, fully-tracked dividend OS that never
lies about an edge it does not have — and the only thing left to grow is the user's income.**
