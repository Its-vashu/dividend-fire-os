# RELEASE NOTES — Dividend FIRE Operating System V2.0

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

Release: 2026-07-13 · Status: **Release Candidate APPROVED** · Prior: V1.1 (product hardening).

## Headline
V2.0 turns the system into a deterministic **Personal CFO** that answers the owner's 10 standing
questions every day — **and cites its evidence artifact for every answer**. Built entirely on validated
knowledge: no new research, no predictions, no market timing, paper-only.

## What's new in V2.0
- **10-question answer sheet** (`engines/advisor/cfo_questions.py`, panel on `/cockpit`) — answers
  what-to-do / where-money-goes / goal-progress / what's-slowing-timeline / highest-improvement / risks /
  dividends-expected / tax-due / allocation-drift / valid-opportunities. Every answer carries a `📄 source`.
- **Weekly + Monthly CFO report** (`engines/advisor/cfo_report.py`) — what changed (dividend run-rate,
  years-to-goal) + what's outstanding.
- **Income-at-risk engine** (`engines/analysis/income_risk.py`) — income concentration (HHI) + the share of
  monthly dividend riding on cut-radar holdings. A dividend-specific risk lens (distinct from price-weight).
- **Allocation drift engine** (`engines/allocation/allocation_drift.py`) — current vs target asset-class
  weights + rebalance direction.
- **Per-stock SIP allocator** (`engines/allocation/sip_allocator.py`) — a whole-share split of the monthly SIP using
  only earned factors (yield / low-vol / low-drawdown; growth & momentum excluded per FACTOR_ABLATION)
  ~~plus the validated dip-hold edge~~ (a dip-hold scoring bonus at V2.0 launch — REMOVED 28-Aug-2026 after
  FALSIFICATION 26-Jun-2026: random beats it, `dip_steelman.json` p=0.0 / `dip_clusterrobust.json` p=0.0;
  no replacement factor was substituted), excluding DANGER holdings.
- **34 new pure-logic tests**; all 4 engines registry-tracked, cron-wired, auto-committed, drift-guarded.

## The road here (V1.0 → V2.0)
- **V1.0** — decoupled + archived the overfit V8 signal lineage; registry-unified health/monitoring;
  committed decision journal (Rule #25); Rule #66 dividend verifier surfaced.
- **V1.1** — reliability (removed a stale-position bug, file-handle leaks, dead code), UX (retired the
  empty `/today`, better empty states), automation drift-guards, observability, docs, full core-engine test
  coverage.
- **V2.0** — the CFO layer above.

## Design guarantees (unchanged, enforced)
- **Rule #57** paper-only — nothing is ever traded. **Rule #65** measure-not-predict — no
  direction/market-timing. **Rule #66** broker is holdings authority. **Rule #67** one canonical writer per
  KPI. **Rule #10** local/private. Every CFO answer cites a producible artifact (0 dangling — verified).

## Verified at release
924 tests pass / 1 xfailed · import-smoke 103/103 · every route renders · every CFO answer cited ·
registry↔cron↔health drift-guarded · no leaked secrets · no TODO/FIXME/HACK in production.

## Known limitations (see RELEASE_CHECKLIST.md §D)
- Income/allocation concentration is stock-level (holdings carry no sector field).
- 3 best_effort engines lack a direct test; 2 network modules use bare `except:`.
- `/valuation` `/seasonality` `/scorecard` compute live at request time (degrade gracefully).
- `realtime_alert_engine` idle; `cfo_adapter` (optional LLM narration) unwired; vestigial DB tables remain.
None block release.

## The one honest truth this release keeps
The ₹50k/month dividend goal moves on **income + SIP**, not on trading — research found no reliable trading
edge on free data. The CFO now says this explicitly, every day, in Q4 and Q5.
