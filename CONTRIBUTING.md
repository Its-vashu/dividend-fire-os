# Contributing

Thanks for your interest in improving this project. It is a **paper-only** research and
tracking system for Indian equities: it measures, tracks, and alerts — it never places
trades and it deliberately makes **no return or direction predictions**. Honesty-first
engineering is the brand, and contributions are held to the same bar.

---

## Development setup

**Requirements:** Python **3.11+** (CI runs 3.11), git.

```bash
git clone <your-fork-url>
cd <repo-folder>

# Web/app stack (FastAPI, uvicorn, SQLAlchemy, ...) — exact pins, see file header
pip install -r requirements-web.txt

# Engine deps (yfinance, pandas, numpy, scikit-learn, ...) — exact pins
pip install -r requirements.txt

# Test tools (same file CI uses)
pip install -r requirements-dev.txt
```

Both requirements files are **pinned exactly** (`==`) after a real version-skew incident
(see the headers of `requirements.txt` and `requirements-web.txt`). Never bump a pin
casually — pin changes go in a dedicated commit and must pass CI before being trusted.

---

## Running the app

```bash
uvicorn app.main:app --port 8001
# then open http://localhost:8001
```

Useful environment flags (both are set to `false` in CI):

| Variable | Purpose |
|---|---|
| `AUTH_ENABLED=false` | Disable the password gate (headless dev / test runs) |
| `SCHEDULER_ENABLED=false` | Don't start the in-app APScheduler jobs (the scheduler is a local extra; the workflow is the main runner) |

---

## Running the tests

The always-clean primary suite is `app/tests` — a bare `pytest` from the repo root is
scoped to it via `pytest.ini`:

```bash
AUTH_ENABLED=false SCHEDULER_ENABLED=false python -m pytest app/tests -q
```

Engine test suites live in `engines/testing/`. The full suite is the command to
run before every pull request (all tests are network-free and deterministic):

```bash
AUTH_ENABLED=false python -m pytest engines/testing app/tests -q   # full suite
```

All engine tests are network-free and deterministic by design. CI also runs an
**import smoke** over every production module the workflow and app actually drive — if your
change breaks an import, CI goes red even though the workflow itself swallows errors.

---

## The engine-registry pattern (required for new engines)

`shared/engine_registry.py` is the **single source of truth for engine metadata**.
Health monitoring, the workflow's fail-loud gate, and the dashboard all *derive* from it.

If you add an engine, you must:

1. **Register it** in `shared/engine_registry.py` with: `id`, `module` (dotted import
   path), `artifact` (its output JSON, or `None` for run-only engines),
   `label`, `criticality` (`"core"` or `"best_effort"`), `cadence`, `fresh_days`,
   `warn_days`, and `reads` (dependency hints).
2. **Wire it into the workflow** (`.github/workflows/autonomous_daily.yml`) if it is `core` —
   the drift test asserts every core engine actually appears in the production workflow.
3. **Add a test** in `engines/testing/test_<name>.py` and append it to the explicit list
   in `ci.yml` — the meta-test `test_core_engines_have_tests.py` fails loudly if a core
   engine has no test referencing its module.
4. Make it **import-safe** (no network calls at import time) and add it to the CI import
   smoke list if the workflow or app drives it.

The sync guard (`engines/testing/test_engine_registry_sync.py`) enforces that the
registry can never silently drift: every registered module must import, must not resolve
into an `archive/` folder, every core engine must be run by the workflow, and the health
watcher's set must derive from the registry. If one of these fails, fix the registry or
the workflow — never the test.

---

## Honesty rules (non-negotiable)

These are enforced in code and in review; PRs that violate them will not be merged.

1. **No direction-prediction features.** The system forecasts *known events* and
   *volatility width* only — never direction. `shared/honesty_guard.py` is a firewall
   that rejects user-facing strings containing direction claims ("will rise", "bullish",
   certainty language, etc.); event/band output must carry the `Direction UNKNOWN`
   disclaimer. Guard tests (`test_market_intel_no_prediction.py`, the honesty-guard
   suites) keep this locked.
2. **One canonical writer per KPI.** Every headline number (monthly dividend, goal
   progress, ...) has exactly one canonical `(file, field, writer)` registered in
   `shared/canonical.py` (`KPI_REGISTRY`). Derived artifacts must declare an
   `artifact_type` in their `_meta` block and must never expose a hypothetical value
   under the same field name as the real one. `test_canonical_registry.py` guards this.
   If your feature needs a KPI, call `resolve_kpi(name)` — do not hard-code a filename.
3. **Accuracy claims require an out-of-sample artifact.** Any measured claim must cite a
   real artifact file (e.g. `outputs/reports/dip_hold_oos.json`). Backtests are not
   proof; walk-forward OOS + forward paper-testing are.
4. **Paper-only stays paper-only.** No broker order placement, no auto-trade paths,
   no code that wires real money.
5. **No fabricated data.** Missing data is shown as unknown/missing, never estimated
   silently.
6. **No personal data.** Never commit holdings, credentials, tokens, or any personal
   files. CI's secret guard blocks anything shaped like a Telegram bot token; don't add new
   secrets to the tree — use GitHub Secrets / env vars.

---

## Pull request flow

1. **Fork** the repository and create a topic branch from `main`
   (`git checkout -b fix/short-description`).
2. Make your change. Keep it focused — one concern per PR.
3. **Run the tests** (app suite + any engine suites you touched) and make sure they are
   green locally.
4. If you added an engine: registry row, workflow step (if core), test file, CI list entry,
   import-smoke entry (see above).
5. Update docs if behavior changed.
6. Open a **pull request** against `main` and fill in the PR template. CI (secret guard,
   app tests, engine suites, import smoke) must pass.

Small, well-tested, honestly-described PRs get reviewed fastest.
