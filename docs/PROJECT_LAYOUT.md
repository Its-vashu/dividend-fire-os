# Project layout

How the parts fit together and where to find them. The [README](../README.md) explains how to start.

## Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│  .github/workflows/autonomous_daily.yml — runs the engines in      │
│  order; started by hand (no schedule in this repository)           │
└──────────────────────────────┬─────────────────────────────────────┘
                               ▼
┌──────────────┐    ┌──────────────────────┐    ┌───────────────────┐
│   engines/   │───▶│  outputs/reports/    │◀───│      app/         │
│ 68 registered│    │  typed JSON artifacts│    │ FastAPI + HTMX    │
│ engines in 16│    │  (made on your       │    │ dashboard shows   │
│ subpackages  │    │  machine, ignored)   │    │ the artifacts     │
└──────┬───────┘    └──────────────────────┘    │                   │
       │                                        └───────────────────┘
       ▼
┌────────────────────────────────────────────────────────────────────┐
│  shared/ — engine registry, canonical KPI registry, data stores,   │
│  honesty guard, auth, validated market-data boundaries             │
└────────────────────────────────────────────────────────────────────┘
```

The flow is deliberately one-directional: the workflow (or you) runs engines, engines write typed JSON artifacts, the app and the daily brief *read* those artifacts. A few pages, such as the cockpit and net worth, add up your files when you open them. A registry-driven self-check watches freshness end-to-end, so a silently broken engine cannot present stale numbers as current.

Deep dives: [docs/PRODUCTION_ARCHITECTURE.md](PRODUCTION_ARCHITECTURE.md) · [docs/DEPENDENCY_GRAPH.md](DEPENDENCY_GRAPH.md)

## Repository layout

```
.
├── app/                    # FastAPI + HTMX dashboard (routes, templates, app-level tests)
├── engines/                # 68 registered engines across 16 subpackages:
│                           #   advisor/ allocation/ analysis/ cockpit/ data/ execution/
│                           #   intelligence/ learning/ orchestration/ position/ prediction/
│                           #   research/ scanning/ strategy/ testing/ validation/
├── shared/                 # Core libraries: engine_registry, canonical KPI registry,
│                           #   holdings/income/assets stores, honesty_guard, local_auth,
│                           #   validated bar/quote/HTTP data boundaries, market calendar
├── scripts/                # demo.py, run_engine.py wrapper, daily brief, backups, RUN_DASHBOARD.bat
├── demo/                   # Made-up market and money files for the demo
├── docs/                   # Architecture, operating principles, operator manual, screenshots
├── alembic/                # Database migrations for the app layer
├── mobile/                 # Flutter app that shows a bundled, read-only snapshot
├── .github/workflows/      # autonomous_daily.yml (engine run, by hand) + ci.yml (tests on push)
├── Dockerfile              # Optional containerized dashboard (data mounted, never baked in)
├── docker-compose.yml      # One-command local container run
└── Makefile                # make demo / make run / make test shortcuts
```

`outputs/` (reports, signals, caches) fills up when engines run. Git ignores it, because it holds your own numbers and downloaded market data. Only six research result files in `outputs/reports/` are tracked: `dip_steelman.json`, `dip_clusterrobust.json`, `dip_hold_oos.json`, `oneday_pop_probe.json`, `walkforward_results.json` and `forward_test_verdict.json`. They hold statistics and no personal data. If you run the engines that write them, git will show them as changed.
