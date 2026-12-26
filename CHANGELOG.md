# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> Internal milestone names (V1.0 → V1.1 → V2.0 "Personal CFO") predate public
> versioning. `0.1.0` is the approved V2.0 release candidate plus subsequent
> production hardening. `outputs/` and `archive/` are not part of this repository.

## [Unreleased]

### Changed

- **The dashboard is in English.** The portfolio page, its messages, and the reasons on the home,
  risk, lessons and verify pages were in Hinglish. Tests now check the pages for it. Event notes,
  the Telegram brief and the mobile app still mix in some Hinglish.

### Fixed

- The portfolio page shows the time of the last update in your own time zone, not as a raw UTC
  timestamp.
- The engine registry holds 68 engines; this file said 61.

## [0.1.0] - 2026-12-25

First tagged version: a local-first, paper-only "Dividend FIRE operating system"
for Indian equities. The system **measures, tracks and alerts** — it never places
trades and deliberately makes no return predictions. Every headline claim cites a
producible evidence artifact.

### Added

- **Demo.** `make demo` opens the dashboard with eight invented companies in a temporary
  folder, so you can look around before you enter any numbers of your own. It works
  offline.
- **Personal CFO (V2.0).** A deterministic 10-question daily answer sheet on
  `/cockpit` (`engines/advisor/cfo_questions.py`) — what to do, where money goes,
  goal progress, what's slowing the timeline, risks, expected dividends, tax due,
  allocation drift, valid opportunities. Every answer carries a source citation to
  its artifact (0 dangling citations verified at release). Plus a weekly + monthly
  CFO report (`engines/advisor/cfo_report.py`).
- **Income-at-risk engine** (`engines/analysis/income_risk.py`) — income
  concentration (HHI) and the share of monthly dividend riding on cut-radar
  holdings; a dividend-specific risk lens distinct from price-weight.
- **Allocation-drift engine** (`engines/allocation/allocation_drift.py`) — current
  vs target asset-class weights with rebalance direction.
- **Per-stock SIP allocator** (`engines/allocation/sip_allocator.py`) — a
  whole-share split of the monthly SIP built only from earned factors (yield / low-vol /
  low-drawdown; growth and momentum excluded per the factor-ablation study).
- **Drift-guarded engine registry.** 68 engines registered in
  `shared/engine_registry.py` — one JSON artifact each, core vs best-effort
  criticality, freshness thresholds — with guards that keep registry ↔ cron ↔
  health monitoring from silently diverging.
- **Dashboard.** FastAPI + HTMX server-rendered app (`app/`), ~28 auth-gated pages
  (cockpit, portfolio, goal, risk, income, net worth, opportunities, ranking,
  strategy scorecard, dividend calendars, market context, and more) plus a small
  JSON API (`/api/signals`, `/api/health`, `POST /api/run/{job}` — paper-only).
- **Workflow automation.** A single GitHub Actions runner
  (`.github/workflows/autonomous_daily.yml`): pre/post-close passes and a weekly
  re-validation pass, artifact auto-commit, and a fail-loud health gate on core
  engines. In this repository it has no schedule and starts only by hand.
- **Precomputed market context pages.** `/valuation`, `/seasonality` and
  `/scorecard` render from artifacts the engines wrote instead of computing live at
  request time.
- **Test suite.** 2,000+ tests across `engines/testing/` and `app/tests/`
  (pure-logic engine tests, route smoke tests, registry/cron drift guards,
  statistical-honesty checks).

### Changed

- **Production hardening.** Bare `except:` blocks in the network/data modules
  replaced with typed exceptions and logging.

### Removed

- **The overfit V8 signal lineage** (`daily_signal_system`,
  `master_daily_engine_v2`, `sector_specialist_engines`, and related modules)
  removed from the live engines; it never ran in production again.
