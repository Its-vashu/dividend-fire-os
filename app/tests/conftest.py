"""
Test-suite bootstrap: sets the env flags before any `app.` module is imported, so the
tests run with the auth gate off and never write into the production database.

`app/config.py` reads its flags from os.environ at import time, and `app/main.py` copies
them by value. Whichever test module imports `app.` first fixes them for the whole session,
so a per-module `os.environ.setdefault` can run too late. pytest imports `conftest.py`
before any sibling test module, which makes this the safe place to set them.
"""
from __future__ import annotations

import os
import sys
import warnings

# ---------------------------------------------------------------------------
# MUST run before anything under `app.` is imported. Keep at module top level.
# ---------------------------------------------------------------------------

# Never start the background scheduler in tests (single-runner rule: the cloud cron
# is the production runner — docs/ARCHITECTURE.md).
os.environ.setdefault("SCHEDULER_ENABLED", "false")

# Headless tests cannot complete a login form (Rule #43 flag). Matches ci.yml:26.
# The auth-gate suites turn the gate back ON per-test by patching app.main.AUTH_ENABLED,
# so this does not reduce their coverage.
os.environ.setdefault("AUTH_ENABLED", "false")

# FORCED, not setdefault: a test run must never be able to touch investment_ai.db.
# `_test.db` is the name test_smoke.py uses, and .gitignore already covers it.
os.environ["DATABASE_URL"] = "sqlite:///./_test.db"

# `TrustedHostMiddleware` (app/main.py) rejects any Host header not in ALLOWED_HOSTS, and
# Starlette's TestClient sends "testserver" by default. Allow it for the test session only
# (never in the production default in app/config.py).
os.environ.setdefault("ALLOWED_HOSTS", "127.0.0.1,localhost,testserver")

# Belt and braces: if some plugin or a stray import already pulled app.config in before
# this file ran, the values above are already stale — rebind them rather than fail silently.
if "app.config" in sys.modules:  # pragma: no cover - defensive
    import importlib

    importlib.reload(sys.modules["app.config"])
    warnings.warn(
        "app.config was imported before app/tests/conftest.py — env flags were rebound. "
        "If suite behaviour looks wrong, find and remove the early import.",
        RuntimeWarning,
        stacklevel=1,
    )

import pytest  # noqa: E402  (must follow the env setup above)


@pytest.fixture(scope="session", autouse=True)
def _guard_production_database():
    """Refuse to run if the suite is aimed at the real database.

    Turns a silent, cumulative corruption of live financial state into an immediate,
    obvious failure.
    """
    from app.config import DATABASE_URL

    if "investment_ai.db" in DATABASE_URL:
        pytest.exit(
            "REFUSING TO RUN: the test suite is pointed at the production database "
            f"({DATABASE_URL}). Something imported app.config before conftest.py.",
            returncode=3,
        )
    yield


@pytest.fixture(scope="session", autouse=True)
def _isolate_holdings_store(tmp_path_factory):
    """Point the holdings store at a throwaway COPY of holdings.json.

    `test_smoke.py::test_portfolio_add_then_delete_roundtrip` POSTs to /portfolio/add and
    /portfolio/delete, which call `shared.holdings_store.save_lots()` and would otherwise
    rewrite the real holdings.json.

    holdings.json is the single source of truth for the whole portfolio (Rule #66) AND it
    is tracked in git, so a test-written change would commit. The suite gets a copy.

    Redirecting the module global is enough: every function in holdings_store resolves
    `path or HOLDINGS_FILE` at call time, and nothing imports HOLDINGS_FILE by value.
    """
    import shutil
    from pathlib import Path
    from shared import holdings_store as hs

    real = Path(hs.HOLDINGS_FILE)
    sandbox = tmp_path_factory.mktemp("holdings") / "holdings.json"
    if real.exists():
        shutil.copy2(real, sandbox)  # keep real shape, so tests exercise real data
    original = real.read_bytes() if real.exists() else None

    hs.HOLDINGS_FILE = str(sandbox)
    try:
        yield sandbox
    finally:
        hs.HOLDINGS_FILE = str(real)
        # Belt: if anything reached past the redirect, put it back and say so.
        if original is not None and real.exists() and real.read_bytes() != original:
            real.write_bytes(original)
            raise AssertionError(
                "A test wrote to the REAL holdings.json despite the sandbox redirect. "
                "It has been restored — find the code path that bypasses "
                "shared.holdings_store.HOLDINGS_FILE."
            )


@pytest.fixture(scope="session", autouse=True)
def _guard_real_secrets_file():
    """Fail loudly if a test would read or write the owner's real .app_secrets.json.

    Every auth test is supposed to repoint `shared.local_auth.SECRETS_FILE` at a
    tmp_path. This records the real path at session start so a leak is attributable,
    and asserts the file was not clobbered by the run.
    """
    # On a fresh clone the app creates this file itself the first time it is imported.
    # Let that happen before the snapshot, so only a write made by a test is reported.
    import app.main  # noqa: F401

    from shared import local_auth as LA
    from pathlib import Path

    real = Path(LA.SECRETS_FILE)
    before = real.read_bytes() if real.exists() else None
    yield
    after = real.read_bytes() if real.exists() else None
    if before != after:
        raise AssertionError(
            "A test modified the REAL .app_secrets.json. Every auth test must "
            "monkeypatch shared.local_auth.SECRETS_FILE to a tmp_path."
        )
