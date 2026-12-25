# scripts/ — launchers & helpers

## ✅ The ONE launcher you use
**`RUN_DASHBOARD.bat`** → starts the live app (FastAPI + HTMX) on **http://localhost:8001**
(binds `0.0.0.0` so your phone on the same WiFi can reach it too, behind the password gate).

Equivalent from a terminal:
```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8001   # what the .bat runs
python -m app.main                                          # localhost-only (127.0.0.1) private mode
```

The engine run does **not** use any launcher: `.github/workflows/autonomous_daily.yml` runs it
on GitHub when you start it by hand (it has no schedule).

## 🔧 Operational helpers (used by the workflow, not double-clicked)
- `run_engine.py` — wraps one engine, records ok/failed to `outputs/run_status.json`, always exits 0.
- `cron_health_alert.py` — fails the daily job loudly if a CORE artifact is FAILED/STALE.
- `backup_local.py` — dated snapshot of the irreplaceable local files (see `docs/BACKUP_RESTORE.md`).
