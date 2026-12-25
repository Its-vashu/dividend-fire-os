# Backup & Restore (personal, local-first)

Your private files live on one machine and git ignores them, so a `git clone` never brings them
back. Two things protect them:

| Layer | Covers | Notes |
|---|---|---|
| **A synced or external folder** | the whole repo folder, including `.app_secrets.json` and `investment_ai.db` | off-machine copy with version history, but it syncs a corrupted file too |
| **`scripts/backup_local.py`** | dated snapshot of the irreplaceable files (incl. `.app_secrets.json`) | a known-good version you can roll back to |

## Take a backup
```bash
python scripts/backup_local.py
# -> ../investment-backups/<YYYY-MM-DD_HHMMSS>/  (override with BACKUP_DIR=...)
```
Copies (when present): `holdings.json`, `watchlist.json`, `capital_store.json`,
`portfolio_config.json`, `assets.json`, `income.json`, `dividend_ledger.json`,
`.app_secrets.json`, `investment_ai.db` + a `MANIFEST.txt`. Run it before risky edits, or
schedule it (Windows Task Scheduler) weekly.

## Restore (manual, deliberate)
Restoring **overwrites live data**, so it is intentionally not automated:
1. Pick the snapshot folder you want (they are dated).
2. Copy the specific file(s) you need back into the repo root, replacing the live copy.
3. If you restored `holdings.json`/`capital_store.json`, restart the dashboard so the
   store re-reads them.

## New machine
1. `git clone` the repo. This brings the code only.
2. Copy your private files from your synced folder or a `backup_local.py` snapshot: `holdings.json`,
   `income.json`, `assets.json`, `dividend_ledger.json`, `watchlist.json`, `.app_secrets.json` (or delete it to set a fresh password on first `/login`),
   `capital_store.json`, and any local-only JSON.
3. `pip install -r requirements-web.txt -r requirements.txt`, then `python -m app.main`
   (localhost) or `scripts/RUN_DASHBOARD.bat` (mobile).
