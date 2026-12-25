# HTTP API Reference

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

Source of truth: `app/routes.py` (router) + `app/main.py` (auth middleware). The app is a
server-rendered FastAPI + HTMX dashboard plus a small JSON API.

Two properties frame everything below:

- **Auth gate.** When `AUTH_ENABLED` is on (the default), a session-cookie login locks the whole app.
  Only `/login`, `/logout`, `/static`, `/ping`, and `/favicon.ico` are public. An unauthenticated HTML
  request gets a `303` redirect to `/login`; an unauthenticated `/api/*` request gets `401 JSON`.
  Sessions expire after `SESSION_IDLE_MINUTES` of inactivity; failed logins are rate-limited with a
  lockout. First boot runs in setup mode (create the password).
- **Paper-only.** No endpoint places, modifies, or cancels an order — ever. `POST /api/run/{job}`
  triggers analysis/report engines only (Rule #57). The system measures, tracks, and alerts; it makes
  no return predictions (Rule #65).

---

## Pages (GET, HTML)

All pages are behind the auth gate. Most read cron-written JSON artifacts from `outputs/` and flag
themselves stale when the artifact is older than its freshness budget, rather than presenting old
analysis as today's.

| Route | Purpose |
|---|---|
| `/` | Redirects to `/cockpit`. |
| `/cockpit` | Home. Money Cockpit + deterministic CFO brief (net worth, dividend, emergency/opportunity funds, SIP, investable cash), the 10-question CFO answer sheet, this month's capital allocation, market-intelligence panel, holdings-staleness guard, passive benchmark. Builds live and network-free. |
| `/portfolio` | Editable holdings view — lots from the holdings store are the source of truth; prices come from the cached live-price layer with an honest as-of timestamp. |
| `/alerts` | Last 50 alerts from the local DB. |
| `/conviction` | "Research Ranking": names compared on fundamentals, news and trend in 12 steps (reads `outputs/signals/phased_conviction.json`). |
| `/opportunities` | Price screen: names on a fixed list that are far below their 52-week high (a filter result, not advice; reads `outputs/signals/deep_value_alert.json`). |
| `/verify/{symbol}` | On-demand multi-source deep-verify of ONE symbol: price cross-check (yfinance vs NSE EOD), news scan, fundamentals as CLAIMs, split-discontinuity test, downside markers. Live network — deliberately slow, runs only when opened. |
| `/strategy` | Strategy lab — a measured out-of-sample scorecard per strategy (VALIDATED / UNPROVEN / WEAK / FAILED / NET-NEGATIVE) from walk-forward + live-paper artifacts. |
| `/income` | The income lever: how each income level + the SIP it supports changes years-to-goal, using the real consolidated net worth as the starting corpus. |
| `/networth` | Consolidated net worth across equity + mutual funds + US holdings (MF NAVs from the free AMFI feed). |
| `/funds` | Mutual funds + the Direct-vs-Regular expense-leak check. |
| `/dividends` | Dividend-received ledger — actual cash credited, FY total, trailing-12-month run-rate vs the goal. |
| `/lessons` | Dip vs value-trap lens over the holdings + earnings-quality readout (diagnostic only). |
| `/advisor` | System Advisor — a daily list of what the rules found, plus the decision journal (Rule #25) surfaced for review. |
| `/selfcheck` | System self-verification: every engine wired, every artifact fresh, machine-counted capability ledger (distinct from `/health`). |
| `/goal` | Dividend-FIRE goal progress: roadmap, dividend-growth trajectory, goal velocity, FIRE projection, goal timeline, plus an independent dividend cross-check. |
| `/risk` | Portfolio risk + concentration, per-holding dividend safety / cut radar, and the Position Engine's one status per holding. |
| `/tranches` | Purchase log for the reserve fund — each entry you type in, running average, remaining reserve. |
| `/watchlist` | Your own price list, with a flag when a cached price reaches the price you set. |
| `/tax` | LTCG/STCG timing helper — when each lot crosses 12 months, plus the exemption context. |
| `/seasonality` | Market seasonality context (pure reader of the cron-built `outputs/cache/seasonality.json`). |
| `/valuation` | Market valuation context (pure reader of `outputs/cache/valuation.json`). |
| `/scorecard` | Market scorecard (pure reader of `outputs/cache/scorecard.json`). |
| `/buzz` | Known-event radar (earnings/board/ex-div/RBI/Fed for the next trading day); held names are starred; direction is always UNKNOWN. |
| `/calendar` | Forward ~35-day calendar of dividends / ex-dates / results for the actual holdings. |
| `/salary-calendar` | 12-month dividend "salary slip" from real holdings — pattern-based projection, explicitly not a guarantee. |
| `/theories` | Market-timing theory report card (Benner audit + every tested timing theory) — static audit conclusions. |
| `/health` | Scheduler job/run monitor: job list + last-run status and durations. |
| `/login` | Login page (public). First run = password setup; then session login with lockout. |
| `/logout` | Clears the session, redirects to `/login`. |
| `/ping` | Public liveness check — returns `{"status": "ok"}`, leaks nothing. |
| `/favicon.ico` | Returns `204` (no icon asset). |

### Form endpoints (POST, HTML redirects)

Small store-editing endpoints used by the pages above (all auth-gated, all local-file stores):
`/portfolio/add`, `/portfolio/update/{lot_id}`, `/portfolio/delete/{lot_id}`, `/portfolio/refresh-prices`,
`/income/log`, `/income/sip`, `/funds/plan/{mf_id}`, `/dividends/add`, `/dividends/delete/{eid}`,
`/tranches/add`, `/tranches/delete/{tid}`,
`/watchlist/add`, `/watchlist/update/{item_id}`, `/watchlist/delete/{item_id}`, `/watchlist/seed`,
`/watchlist/refresh-prices`, and `/login` (submit). Invalid input is rejected and logged; each
redirects back to its page (`303`).

---

## JSON API

### `GET /api/signals`

Recent signal rows from the local DB.

| Query param | Default | Meaning |
|---|---|---|
| `engine` | `null` | Filter by engine name (omit for all engines). |
| `limit` | `20` | Max rows returned. |

Each item: `id`, `created_at` (ISO), `engine`, `symbol`, `action`, `tier`, `entry_price`,
`target_price`, `stop_loss`, `qty`, `confidence`, `timeframe_days`, `status`. These are **paper**
signal records — nothing here was or will be executed.

### `GET /api/health`

Cheap always-200 health payload (suitable for an uptime monitor): `status`, `now` (UTC ISO),
`jobs` (scheduler job list), and `last_runs` (the 10 most recent job runs with `job`, `started_at`,
`status`, `duration_sec`). Auth-gated like the rest of `/api/*`; use `/ping` for an unauthenticated
liveness probe.

### `POST /api/run/{job}`

Manually trigger one engine run — **paper only (Rule #57)**; these compute artifacts/reports, they
never trade. Unknown names return `404` with the list of valid choices. The 21 job names:

```
realtime_alerts      news_exit            portfolio_risk       walkforward
edge_finder          mover_scan           daily_movers         profit_assured
phased_conviction    dividend_roadmap     dividend_safety      money_cockpit
capital_allocation   opportunity_fund     cfo                  position_engine
dividend_growth      goal_velocity        goal_timeline        market_intelligence
passive_benchmark
```

---

## Notes

- Displayed times are IST; DB datetimes are naive UTC converted at render (Rule #23).
- Money is rendered with Indian digit grouping (e.g. `1,23,456.00`).
- The daily engines normally run in the cloud cron (`.github/workflows/autonomous_daily.yml`); the app
  reads the committed artifacts. The in-process scheduler is a local dev mirror, default off.
