# OPERATOR MANUAL — Dividend FIRE Operating System (V2.0)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

For whoever **runs and maintains** the system (you, or whoever takes over). Authority for HOW it
runs is `docs/ARCHITECTURE.md`; this manual is the operational how-to.

---

## 1. The model in one line
**The GitHub Actions cron (`.github/workflows/autonomous_daily.yml`) is the single runner** — it executes
the engines daily in the cloud (laptop off is fine), writes JSON artifacts, and auto-commits them. The
**FastAPI app (`app/`) only READS those artifacts** and serves the dashboard. `app/scheduler.py` is a
default-OFF local mirror — never rely on it.

## 2. Run the dashboard locally
```bash
pip install -r requirements-web.txt          # first time
python -m uvicorn app.main:app --reload       # localhost:8001 (or scripts/RUN_DASHBOARD.bat for LAN)
```
Auth is ON by default (set a password on first `/login`). `AUTH_ENABLED=false` only for headless/CI.
The boot log prints the name, version and engine count.

## 3. The daily automation (what runs, when)
Cron times are queue-adjusted (GitHub free runners lag ~3h); all IST. Stages:
- **PRE-OPEN** (~11:30/11:45): market regime, mover scan, price-filter screen, **Telegram brief**.
- **POST-CLOSE** (15:45): close record, dividend roadmap + verifier, portfolio risk, holdings calendar,
  networth, fire projection, goal timeline, all allocation policies, **the V2.0 CFO chain**
  (allocation_drift → income_risk → sip_allocator → cfo_core → position_engine → decision_journal →
  cfo_report), canonical registry, forward-test gate, money cockpit, market intelligence, system advisor,
  system health, **brief**.
- **WEEKLY** (Sat 10:00): walk-forward, edge finder, dip-hold OOS re-prove, band OOS, black swan, universe.
- **FINALIZE** (every run): authoritative `system_health`, **auto-commit**, fail-loud health gate + alert.

Manual trigger: `workflow_dispatch` on the Actions tab, or a single engine via
`python scripts/run_engine.py <id> -- python engines/<area>/<module>.py`.

## 4. Health & monitoring (how you know it's OK)
- **`/selfcheck`** (or `outputs/reports/system_health.json`) — verdict HEALTHY/WATCH/DEGRADED, per-artifact
  freshness, wired-engine count, edge age, the real-money gate, decisions-logged. This is the source of truth.
- **`scripts/cron_health_alert.py`** fails the daily job loudly (red badge + Telegram) if any **core** engine
  is FAILED/STALE. It reads `system_health.json` — it invents no judgement of its own.
- Everything derives from **`shared/engine_registry.py`** (core vs best-effort, freshness windows). A drift
  test (`engines/testing/test_engine_registry_sync.py`) guarantees registry ↔ cron ↔ health can't diverge.

## 5. Adding or changing an engine (the contract)
1. Write `engines/<area>/<name>.py` — a module docstring, read canonical artifacts via `shared.paths.read_json`
   (never recompute a KPI, Rule #67), write ONE artifact via `shared.paths.write_json` with a
   `shared.canonical.meta_block(...)` `_meta` + a `sources` list, and stay deterministic (no prediction,
   Rule #65; no order, Rule #57).
2. Add a pure-logic test in `engines/testing/test_<name>.py` and register it in `ci.yml`'s engine-test list.
3. If it writes a committed artifact: add a row to `shared/engine_registry.py`, add its run step to
   `autonomous_daily.yml` (in dependency order), and add its artifact to the `git add -f` list.
4. Run `pytest engines/testing/test_engine_registry_sync.py` — the drift guards must pass.

## 6. Data model (where state lives)
- **Operational state (you edit):** root JSON stores — `holdings.json` (broker = authority, Rule #66),
  `assets.json`, `income.json`, `capital_store.json`, `dividend_ledger.json`, `tranches.json`, `watchlist.json`.
- **Derived KPIs:** `outputs/reports/*.json`, one canonical writer per KPI (`shared/canonical.py`, Rule #67).
- **Ops/signal log:** `investment_ai.db` (SQLite+Alembic; gitignored/ephemeral — do not rely on it in cloud).
- **Research PIT panel:** `outputs/data/research.db` (gitignored, regenerable).

## 7. Backup & restore
`python scripts/backup_local.py` snapshots the irreplaceable local files (holdings/income/assets/capital/
ledger/tranches/watchlist + docs). See `docs/BACKUP_RESTORE.md`. Keep a second copy on another disk.

## 8. Troubleshooting
| Symptom | Cause / fix |
|---|---|
| A page is empty | The cron hasn't written its artifact yet; the empty state says which engine. Check `/selfcheck`. |
| `/valuation` `/scorecard` slow/logs an error | They fetch live NSE/yfinance at request time; on an API blip they degrade to 200 with the cached/empty state. Not a failure. |
| CI red on 17 smoke tests | You forgot `AUTH_ENABLED=false` — the auth gate returned 401. |
| A core engine STALE/FAILED | `cron_health_alert` paged; open `/selfcheck`, find the engine's `run.exception`, re-run it via `run_engine.py`. |
| Holdings look wrong | Broker is authority (Rule #66). Reconcile on `/portfolio`; never trust a 3rd-party split record over the broker. |

## 9. Release gates (how to prove a release)
1. `git grep` finds no leaked secret. 2. `pytest engines/testing app/tests` green (`AUTH_ENABLED=false`).
3. The ci.yml import-smoke imports every production module. 4. A live uvicorn serves every route (200).
5. Every CFO answer cites a producible artifact (0 dangling). 6. `system_health` verdict not DEGRADED.
See `docs/RELEASE_CHECKLIST.md`.

## 10. Security & privacy
Localhost by default; LAN only behind the password gate. Never commit secrets (CI checks for Telegram bot tokens).
Nothing leaves the machine except the opt-in, muted-by-default Telegram brief (Rule #10).
