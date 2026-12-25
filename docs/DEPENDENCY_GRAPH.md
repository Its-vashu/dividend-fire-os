# DEPENDENCY GRAPH — Dividend FIRE Operating System (2026-07-11)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

Machine-verified map of what depends on what, used to design the V1.0 architecture and to prove the
archival was safe. Companion to `docs/PRODUCTION_ARCHITECTURE.md` (target) and `docs/ARCHITECTURE.md`
(current-state authority). **Liveness** was computed by grepping references across `app/ engines/
shared/ scripts/ .github/` (dotted `engines.x.y` AND package `from engines.x import y` forms) and
excluding `engines/testing/` + `ci.yml`-only mentions.

Legend: **PROD-CRON** = run by `autonomous_daily.yml` · **APP** = imported by `app/` runtime ·
**IMPORTED-LIVE** = imported by a PROD-CRON/APP module · **DORMANT** = only ci-smoke + tests ·
**ORPHAN** = referenced nowhere live (archival candidate).

---

## 1. Foundational spine (highest fan-in — change these last, test hardest)

```
paths.py (49)  ──►  every engine + app (root-anchored atomic IO)
canonical.py (22) ─►  one writer per KPI (Rule #67); 12 KPIs → 5 source files
honesty_guard (12) ►  Rule #65 direction-claim firewall on all user text
holdings_store (5) ─►  equity lots = source of truth (Rule #66 broker=authority)
market_calendar (8) ►  trading-day / holiday SoT
networth (6) · event_universe (6) · engine_registry (2)
```
These are the load-bearing base; nearly everything transits `paths` → `canonical` → a store.

## 2. shared/ core (3 orphans archived to date; live module list below)

| Module | Ref-by | Liveness | Role |
|---|---|---|---|
| paths, canonical, honesty_guard, holdings_store, market_calendar, live_prices, local_auth | high | FOUNDATIONAL | contract + IO + auth |
| networth, event_universe, notify_gate, return_bands, engine_registry, dividend_source | 2–6 | core | derived/shared logic |
| income_store, capital_store, assets_store, dividend_ledger, tranche_store, watchlist_store | 1–4 | core store | Tier-1 operational state |
| research_db | 1 | foundational-research | PIT panel |
| valuation, seasonality, theory_scorecard, theory_report, strategy_lab, tax_helper | 1* | APP peripheral | honesty/analysis pages |
| ~~holiday_auto_updater~~, ~~smart_data_fetcher~~, ~~multi_source_data_engine~~ | 0 | **ARCHIVED** → `archive/shared/` | superseded |

`*` = live via lazy `from shared import X` in `app/routes.py`.

## 3. Engine adjacency by domain (live tree, ~46 engines)

Format: `module` — liveness — key deps.

**advisor/** `cfo_core` PROD-CRON+APP (honesty_guard,paths) · `cfo_adapter` DORMANT (unwired skin)
**allocation/** `capital_allocation` `opportunity_fund` PROD-CRON+APP · `allocation_policy`
`position_sizing_policy` `profit_booking_policy` `cash_management_policy` `tax_checklist` PROD-CRON
(all thin policy-writers reading measured JSON)
**analysis/** `dividend_safety` `fire_projection` `goal_timeline`(GTE) `portfolio_risk_engine`
`system_health` `system_advisor` `holding_action_engine` `earnings_quality` `drawdown_lens`
`passive_benchmark` `probability_bands` `big_move_flag` `move_attribution` `daily_movers_attribution`
`holdings_dividend_verifier` PROD-CRON · `framework_consensus_engine` IMPORTED-LIVE (phased) ·
`realtime_alert_engine` APP-scheduler-only
**cockpit/** `money_cockpit` PROD-CRON+APP
**data/** `event_radar` `market_regime_detector` `amfi_nav` `nse_universe` PROD-CRON ·
`news_catalyst_module` APP(news_exit)+6 engines · `fii_dii_module` `comprehensive_universe`
IMPORTED-LIVE · `expanded_universe` IMPORTED-LIVE(V8-retained) · `earnings_avoidance` **ARCHIVED (V1.0 M1)** · `sync_paytm` DORMANT(manual)
**execution/** `profit_to_dividend_pipeline` PROD-CRON · `transaction_cost_simulator` **ARCHIVED (V1.0 M1)**
**intelligence/** `market_intelligence` PROD-CRON+APP → `portfolio_impact` `sector_intelligence` (IMPORTED-LIVE)
**learning/** `hold_outcome_learner` PROD-CRON
**position/** `position_engine` PROD-CRON+APP → `exit_framework` (IMPORTED-LIVE)
**prediction/** `phased_conviction_engine` `dip_hold_scanner` `deep_value_alert` `deep_verify`
`profit_assured_engine` `next_day_target_generator` PROD-CRON · **V8 lineage: `precision_engine_v8`
IMPORTED-LIVE (retained — walkforward/edge_finder/phased deps); `master_daily_engine_v2`,
`daily_signal_system`, `sector_specialist_engines` ARCHIVED (V1.0 M1)**
**scanning/** `dividend_roadmap_tracker`(canonical) `goal_velocity` `dividend_growth`
`holdings_calendar` `black_swan_predictor` PROD-CRON · `dividend_salary_calendar` DORMANT
**strategy/** `mf_leak` PROD-CRON · `income_lever_engine` APP(/income) · `sector_specialist_engines` **ARCHIVED (V1.0 M1)**
**validation/** `walkforward_validator` `dip_hold_oos`(the dip test) `edge_finder` `edge_health_monitor`
`forward_test_verdict` `band_walkforward` `band_calibration_tracker` `hold_tracker`
`next_day_paper_tracker` `oneday_pop_probe` PROD-CRON · `backfill_outcome_verifier` DORMANT

## 4. Duplicate / overlap clusters (consolidation targets)

| Cluster | Members | Canonical (keep) | Action |
|---|---|---|---|
| **A · daily signal orchestrators** ⭐ | phased_conviction, dip_hold_scanner, deep_value_alert, profit_assured (LIVE) · **~~master_daily_engine_v2, daily_signal_system, sector_specialist_engines, earnings_avoidance, transaction_cost_simulator~~ ARCHIVED (M1, 11-Jul-2026)** · `precision_engine_v8`+`expanded_universe` KEPT (live-validation/phased deps) | phased_conviction + dip_hold_scanner | ✅ **M1 DONE** — 5 app-only V8 modules archived; `precision_engine_v8` retained (walkforward/edge_finder/phased still import it) |
| B · universe providers | nse_universe, comprehensive_universe, expanded_universe | nse_universe | fold expanded_universe into comprehensive |
| C · years-to-goal | goal_timeline(GTE), fire_projection, goal_velocity | goal_timeline | goal_velocity → thin reader of canonical KPI |
| D · dividend calendars | dividend_roadmap_tracker, holdings_calendar, dividend_growth, dividend_salary_calendar | roadmap_tracker | dividend_salary_calendar (DORMANT) → merge/keep-small |
| E · probability-band family | probability_bands, big_move_flag, event_radar, band_walkforward, band_calibration | (cohesive) | KEEP as a unit |
| F · CFO pair | cfo_core(live), cfo_adapter(dormant) | cfo_core | wire cfo_adapter (V1.5 LLM skin) or archive |
| G · attribution pair | move_attribution, daily_movers_attribution | both | complementary, keep |

## 5. Orphans / dormancy status

- **True orphans — ARCHIVED (M0):** `holiday_auto_updater`, `smart_data_fetcher`.
- **True orphan — ARCHIVED (19-Jul-2026):** `multi_source_data_engine` → `archive/shared/`.
  The earlier "Ref-by 2" was an artefact of the grep: both hits were `shared/__init__.py`'s own
  docstring (module list + import-convention example), never a runtime import. Zero importers in
  `app/ engines/ scripts/ .github/`, absent from `engine_registry`, `ci.yml`'s import smoke and
  `autonomous_daily.yml`. Its 2 raw `yf.Ticker` fetches (index + sector momentum) bypassed the
  `shared/market_data` boundary and kept surfacing in every raw-fetch search.
- **Dormant (ci-smoke+test only) — decision pending, NOT safe to move (would break CI/tests):**
  `cfo_adapter`, `dividend_salary_calendar`, `backfill_outcome_verifier`, `sync_paytm`(manual tool).
- **Superseded but app-tethered — needs M1 decouple before archival:** `master_daily_engine_v2`,
  `daily_signal_system`, `precision_engine_v8` (+ the V8 sub-stack). ⚠️ `daily_signal_system` writes
  `live_predictions.json` consumed by `app/news_exit.py` — repoint before archiving.
- **Research one-shots — ARCHIVED (M0):** 37 modules → `archive/engines/research/` (`engines/research`
  57→20; kept the 19 harness/ingest/coupled modules named in `ci.yml` + tests).

## 6. Data-flow (one holding → every number)

```
holdings.json (broker=authority, Rule #66)
   │  shared/holdings_store.as_holdings()
   ├─► dividend_roadmap_tracker ─► dividend_roadmap.json ─(canonical KPI)─► /goal, cockpit, brief
   │        └─ shared/dividend_source (split-adjusted) ◄─ holdings_dividend_verifier (Rule #66 cross-check)
   ├─► networth (+assets.json) ─► networth.json ─► /networth, cockpit
   ├─► goal_timeline (GTE, +income.json SIP) ─► goal_timeline.json ─(years_to_goal.p50)─► /goal
   ├─► position_engine (+exit_framework) ─► position_engine.json ─► /risk
   ├─► portfolio_risk_engine ─► portfolio_risk.json ─► /risk
   └─► money_cockpit + cfo_core + system_advisor ─► /cockpit + Telegram brief
              (all KPIs resolved through shared/canonical.py — one writer each)
```

**Invariant (Rule #67):** every headline number has exactly one writer + one canonical file+field;
`canonical_registry.json` is the index read first. **Invariant (Rule #57):** no engine trades; the
final action is always the user.
