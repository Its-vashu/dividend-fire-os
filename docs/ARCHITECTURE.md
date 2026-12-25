# ARCHITECTURE — The ONE System (12-Jun-2026)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

> Single source of truth for how this project fits together. If a doc contradicts this file,
> this file wins (and fix the other doc).
>
> **For the V1.0 productization TARGET** (the 10-domain consolidation map, migration plan, roadmap,
> and Definition of Done), see `docs/PRODUCTION_ARCHITECTURE.md`; the dependency graph is in
> `docs/DEPENDENCY_GRAPH.md`. This file = how it runs *today*; that file = what V1.0 should *become*.
>
> **V1.0 changelog (11-Jul-2026):** the overfit V8 signal lineage (`master_daily_engine_v2`,
> `daily_signal_system` + 3 private deps) was decoupled from the app and archived — the production
> signal path is `phased_conviction` + `dip_hold_scanner` + `profit_assured` (Rule #62/#65). Added a
> committed **decision journal** (Rule #25), surfaced the **Rule #66 dividend verifier** on `/goal`,
> and made health + the cron gate provably derive from `shared/engine_registry` (drift-guarded by a
> test). Single runner remains the GitHub Actions cron; `app/scheduler.py` is a default-off local mirror.
>
> **V2.0 changelog (13-Jul-2026):** elevated the Advisor domain into a deterministic **CFO** that
> answers the owner's 10 standing questions with an artifact citation on every answer
> (`engines/advisor/cfo_questions.py`, surfaced on `/cockpit`), plus a weekly/monthly `cfo_report`, and
> 3 new decision engines — `income_risk` (income concentration + income-at-risk),
> `allocation_drift` (vs target), `sip_allocator` (whole-share SIP split, earned factors only).
> No new alpha research, no prediction, paper-only. See `docs/PRODUCTION_ARCHITECTURE.md` §V2.0.

## The system in one picture

```
                    ┌─────────────────────────────────────────────┐
                    │  BRAIN: engines/  (12 subpackages, Python)  │
                    │  prediction · validation · learning · data   │
                    │  scanning · analysis · strategy · execution  │
                    │  ranking · ml · monitoring · testing         │
                    └──────────────────┬──────────────────────────┘
                                       │ writes JSON
                                       ▼
   ┌────────────────────────────────────────────────────────────────┐
   │  DATA: outputs/ (signals/reports/trades/learning/cache)        │
   │        + root runtime JSONs (next_day_plan, profit_assured_*,  │
   │          live_predictions — written by engines, cloud-managed) │
   └───────┬───────────────────────────────────────┬────────────────┘
           │                                       │
           ▼                                       ▼
┌─────────────────────────┐         ┌───────────────────────────────┐
│ RUNNER (production):    │         │ INTERFACES:                   │
│ GitHub Actions          │         │ 1. Telegram daily brief ⭐    │
│ autonomous_daily.yml    │────────▶│    (primary — phone, auto)    │
│ crons 06:00/06:15/      │         │ 2. app/ FastAPI dashboard     │
│ 10:15 UTC + Sat         │         │    (laptop, 127.0.0.1:8001)   │
│ auto-commits results    │         │ 3. archive/streamlit_legacy   │
└─────────────────────────┘         │    dashboard — transitional)  │
                                    └───────────────────────────────┘
```

## One stack per job — and the deprecation path

| Job | THE choice | Deprecates | When |
|-----|-----------|------------|------|
| Daily signal run | GitHub Actions `autonomous_daily.yml` | local APScheduler as daily driver | now |
| Daily user interface | Telegram brief | — | now |
| Laptop dashboard | `app/` (FastAPI + HTMX) | `archive/streamlit_legacy/` | DONE — streamlit archived |
| Mobile dashboard | `app/` (now mobile-responsive — 22-Jun nav fix) | `archive/streamlit_legacy/` | DONE — use app/ on phone too |

**Rule: no new parallel stacks.** New features go into `engines/` (logic) or `app/` (UI).

## What runs in production (the ~8% that matters)

`autonomous_daily.yml` (4 crons, auto-commits to git) runs:
data_coverage_monitor (universe-wide fetch-outage alarm — MUST RUN FIRST, so its verdict
explains every empty artifact later in the same run) → dip_hold_scanner →
phased_conviction_engine (12-phase ranking) →
profit_assured_engine → hold_tracker → hold_outcome_learner → next_day trackers →
move_attribution → Telegram brief. Roughly 21 modules / 6,500 LOC.

Every registry engine the cron invokes goes through `scripts/run_engine.py <id> -- <cmd>`
(20-Jul-2026): the wrapper records a per-engine OK/FAILED status for the same run instead
of letting a crash vanish into `|| true`, and it always exits 0 so best-effort cron
semantics are unchanged. `engines/testing/test_engine_registry_sync.py` asserts there are
no bare registry invocations left.

Everything else in `engines/` is research or validation tooling. As of 15 Jun 2026 a
dependency-closure check moved the 154 unreachable engines (superseded, research relics,
and the `overfit_reference_only` ones) into `archive/engines/` — see
`archive/engines/README.md`. The live `engines/` package now holds only the ~46 modules
reachable from a real entry point.

## Measured truth (Rule #65 — claims need an OOS artifact)

| Strategy | Measured | Artifact |
|----------|----------|----------|
| Dip-hold to +3% — ~~the ONLY validated edge~~ FALSIFIED 26-Jun-2026 (random beats it: `dip_steelman.json` n=1382 p=0.0, `dip_clusterrobust.json` 45/47 stocks p=0.0) | 93.3% full / 88.7% recent half, net +0.50%/trade recent, 11–14 sessions — a measured base rate, not a timing edge | `outputs/reports/dip_hold_oos.json` (506 trades) |
| Walk-forward OOS (15–90D engines) | 44.8–72.4% depending on the holding period, only 58 trades each | `outputs/reports/walkforward_results.json` |
| Next-day paper (live) | 14.7% (5W/29L) | `outputs/reports/next_day_paper_report.json` (not included) |
| Quick-book +1.5% pop | NET −0.70%/trade after costs | `outputs/reports/oneday_pop_probe.json` |
| Mass 2D paper backfill | 7 hit / 53 stop / 8 ambiguous | `outputs/reports/backfill_verification_report.json` (not included) |

**Operating mode: paper-only (Rule #57).** Engine signals are tracked on paper and never
turned into orders.

## Repo layout (post-consolidation)

```
investment/
├── engines/            # brain — all signal/validation/learning logic
├── app/                # THE dashboard (FastAPI + HTMX + SQLite, 33 tests)
├── shared/             # auth, market calendar, paths, telegram helpers
├── outputs/            # all engine-written data (cloud commits daily)
├── scripts/            # .bat launchers (all 11 fixed + verified 12-Jun)
├── docs/               # reference docs, research/, screenshots/ + this file
├── archive/            # dead code, kept for history — never imported
├── archive/streamlit_legacy/   # ARCHIVED Streamlit dashboards (superseded by app/)
├── alembic/ Dockerfile Procfile          # app/ deployment scaffolding
└── root *.json         # engine runtime files — DO NOT move (20+ writers)
```

## Why root JSONs stay at root

20+ engines write them via CWD-relative or `shared.paths` calls, and the cloud workflow
commits them daily. Moving them = breaking the one working pipeline for cosmetic gain
(that's what caused the 3-Jun breakage wave). Acceptable debt, documented here.

## Event Radar + Probability Bands (12 Jun 2026)

**What it is:** a width-only "kal kya KNOWN hai" layer — it lists tomorrow's already-known
events and how wide tomorrow usually is. It NEVER predicts direction (Rule #65: every
Hinglish message carries "Direction UNKNOWN" and passes `shared/honesty_guard.py` before
storage).

**Modules (5 engines + 3 shared):**

| Module | Role |
|--------|------|
| `engines/data/event_radar.py` | D+1 known events per stock (earnings/ex-div via yfinance, board meetings/corp actions via NSE best-effort) + market events (F&O expiry, RBI/FOMC from `shared/policy_calendar.json`, approx Nifty rebalance) with historical \|move\| context. Owns the PUBLIC `reaction_session_date()` contract. |
| `engines/analysis/probability_bands.py` | Per-stock empirical next-day return bands (68% = [16,84]pct, 95% = [2.5,97.5]pct): normal band = trailing 250 normal-day returns, event band = all past event-day returns (min 8), 3y closes. "% chance" wording auto-disables when the OOS artifact is missing. |
| `engines/analysis/big_move_flag.py` | Honest volatility flag: ATR14/ATR50 >= 1.25 expansion and/or known event tomorrow -> ELEVATED/HIGH; optional NSE ATM IV decoration. |
| `engines/validation/band_calibration_tracker.py` | Live calibration ledger: `record` snapshots tonight's bands, `check` grades yesterday's against the realized close; self-report goes ready at 30 resolved days. |
| `engines/validation/band_walkforward.py` | Weekly walk-forward OOS replay of the EXACT live formula (`shared.return_bands.live_formula_walkforward` — same code path the live engine quotes from), bands estimated only from data strictly before each test day; a fixed-window unconditional test is kept as reference only. |
| `shared/event_universe.py` | Holdings + watchlist universe (single source for all 5 modules). |
| `shared/return_bands.py` | The band math (percentile bands, event/normal split, ATR, coverage) — pure, unit-tested. |
| `shared/policy_calendar.json` | Manually verified RBI MPC (FY27) + FOMC (2026) decision dates; `last_verified` tracks refresh debt. |

**Data flow:** post-close (`autonomous_daily.yml` 15:45 IST step) `event_radar` ->
`probability_bands` -> `big_move_flag` -> `band_calibration_tracker check` (grade
yesterday) then `record` (ledger tomorrow). Weekly Saturday: `band_walkforward`
refreshes the OOS artifact. The Telegram brief (`scripts/autonomous_brief.py
_event_radar_lines`) relays the guard-checked Hinglish — it never composes new
directional language.

**Artifacts:** `outputs/reports/event_radar.json`, `outputs/reports/probability_bands.json`,
`outputs/reports/big_move_flags.json`, `outputs/trades/band_calibration_ledger.jsonl`,
`outputs/reports/band_calibration_report.json`, `outputs/reports/band_walkforward_oos.json`
(all auto-committed by the cloud run).

**Honesty rules:** direction is BANNED (guard-enforced at build time, re-screened +
Markdown-escaped at the brief relay, regression-tested); artifact-or-no-claim
(every number carries n + source; "% chance" wording self-disables without the artifact;
exact current coverages live in `band_walkforward_oos.json` — the doc cites no numbers
so it can never drift from the weekly-refreshed artifact. Known measured caveat: the
unconditional band undercovers on event days (~50% vs 68 expected), which is WHY the
separate event band + event-day caution exist); live calibration self-report stays
"pending" until 30 resolved trading days; all clocks are IST-explicit
(`shared.market_calendar.now_ist`) because GitHub runners are UTC.

## Dividend Salary Calendar (23 Jun 2026)

**What it is:** a month-by-month "salary slip" of EXPECTED dividend income from the user's
REAL holdings (Jan Rs X ... Dec Rs Y) — the missing MIDDLE view between `/calendar`'s ±35d
ex-date list and `/goal`'s multi-year corpus projection. It flags which months are "light"
(low/zero) and surfaces an INFORMATIONAL income-smoothing list of quality stocks that
historically pay in those light months.

| Piece | Detail |
|-------|--------|
| Engine | `engines/scanning/dividend_salary_calendar.py` (pure `assemble()` + `month_distribution()` split for offline tests; `fetch_pay_months()` is the only network call) |
| Artifact | `outputs/reports/dividend_salary_calendar.json` (`_meta.artifact_type:"derived"`, `canonical_source` → `dividend_roadmap.json`) |
| Route + UI | `/salary-calendar` in `app/routes.py` → `app/templates/salary_calendar.html`, nav link in `base.html` |
| Tests | `engines/testing/test_dividend_salary_calendar.py` (pytest + standalone main) |

**Mechanic (honest):** each holding's CANONICAL annual dividend basis (TTM DPS × shares,
READ from `dividend_roadmap.json` — never recomputed) is DISTRIBUTED across the calendar
months that stock HISTORICALLY went ex-dividend (yfinance history). A full-precision
accumulator means the 12-month sum reconciles EXACTLY with the canonical annual KPI
(`annual_reconciles`); the engine never redefines a canonical KPI under a real field name
(Rule #67 — uses `annual_expected` / `avg_month` / `months[].amount`).

**Honesty framing:** amounts are PATTERN-BASED, NOT a guarantee — like the event radar's
known-event projection, NOT market-direction prediction. Every output + UI string says so
("pichle pattern pe based, guaranteed nahi — company cut/skip/shift kar sakti hai", Rule #65).
The smoothing list is INFORMATIONAL only ("ye stocks historically aapke light months me pay
karte hain"), NOT a buy signal (Rule #57). Amounts are never fabricated — a holding with no
dividend data shows Rs 0 and lands in `data_gaps`; near-term months are cross-checked against
`holdings_calendar.json` scheduled ex-dates (Rule #1/#66).

## Dividend Safety Score + Cut Radar (24 Jun 2026)

**What it is:** a key RISK check — per REAL holding, a 0-100 Dividend SAFETY
score + a 3-band human LABEL (SAFE >=70 / MODERATE 45-69 / DANGER <45) + a separate CUT RADAR
flag ("dividend cut probability increasing") with plain-language Hinglish reasons. This is
CAPITAL-PRESERVATION for a dividend-FIRE investor: the real risk isn't a price dip, it's a
stock you depend on for income CUTTING its dividend. It is FUNDAMENTAL durability assessment
(payout, FCF, EPS trend, debt, cash, dividend history/CAGR, cyclicality, pledge) — NOT a price
forecast (Rule #65). It informs HOLD/TRIM review only; it is NOT an auto-trade (Rule #57).

| Piece | Detail |
|-------|--------|
| Engine | `engines/analysis/dividend_safety.py` (pure `score_safety()` + factor helpers split for offline tests; `analyze_symbol()`/`build()` are the network shell over broker-truth holdings) |
| Artifact | `outputs/reports/dividend_safety.json` (`_meta.artifact_type:"derived"`, `canonical_source` → `dividend_roadmap.json`) |
| Surface | Enhances the EXISTING `/risk` page (`app/routes.py` `page_risk` → `risk.html`) — dividend-cut risk lives next to concentration risk; NO new page (honors the lean 8-page goal) |
| Tests | `engines/testing/test_dividend_safety.py` (24 tests, pytest + standalone main) |

**Score factors (each independent, each source-tagged; missing → "unknown", DROPPED from the
re-normalized weighted average, never 0-filled or fabricated — Rule #1/#66):** payout ratio
(DPS/EPS — the #1 signal, weight 25), FCF coverage, EPS trend, debt/interest-coverage,
dividend history (years paid + confirmed cut in last 2y + 5y CAGR — rising > flat/falling),
cash buffer, cyclicality (metals/OMC/auto = less reliable than FMCG/utility). **Promoter pledge
is ALWAYS reported `unknown (no source)` with weight 0** — yfinance does not provide it, so the
gap is surfaced honestly (and pointed to Screener) rather than faked.

**Reuse, not recompute (Rule #67 + one-source discipline):** the accounting metrics
(fcf_positive, interest_coverage, debt_change_pct, earnings_trend) are READ from
`outputs/reports/earnings_quality.json`; the dividend BASIS (annual rupee + DPS) is READ from
the canonical `dividend_roadmap.json` and only EXPOSED as context — never redefined under a
real KPI field. The engine itself fetches only the dividend-specific bits (payout EPS, sector,
cash, `.dividends` history) from yfinance.

**Key honesty mechanics:** a VERIFIED payout >100% (paying out more than it earns) CAPS the
score into the DANGER band so a pristine balance sheet can't mask the single fatal "can't fund
the dividend from earnings" flag (score stays coherent with label). A non-payer is labelled
`NO_DIVIDEND` (out of scope), NOT DANGER. A "cut" requires a material >15% YoY drop in annual
DPS so interim/final/special-dividend timing noise never falsely cries "cut" (Rule #1 — honest,
not alarmist). Atomic tmp+`os.replace` write; degraded-mode if the upstream JSONs are
stale/missing (factors shown "unknown" + `/risk` stale banner) rather than crashing.

---

## Changelog

- **24 Jun 2026** — Added **Dividend Safety Score + Cut Radar** (engine + artifact + `/risk`
  page enhancement + 24 tests). Per-holding 0-100 dividend SAFETY score + SAFE/MODERATE/DANGER
  label + separate cut-radar flag; capital-preservation / fundamental durability (payout, FCF,
  EPS, debt, history, cyclicality), NOT price prediction (Rule #65), informs HOLD/TRIM not
  auto-trade (Rule #57). Reuses earnings_quality.json + canonical dividend_roadmap.json basis
  (Rule #67); promoter pledge honestly `unknown` (no yfinance source, Rule #66). Surfaced on the
  existing `/risk` page — no new page.
- **23 Jun 2026** — Added the **Dividend Salary Calendar** feature (engine + artifact +
  `/salary-calendar` route/template + tests). Month-by-month expected dividend income from
  real holdings with light-month smoothing suggestions; pattern-based (not a guarantee),
  smoothing informational (not a buy signal).
