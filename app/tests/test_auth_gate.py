"""
Integration tests for the auth_gate middleware (Backlog Item: T2).

The app's most security-critical code (app/main.py auth_gate) was previously UNTESTED —
CI runs with AUTH_ENABLED=false. These tests turn the gate ON and assert its documented
contract:
  - unauthenticated HTML request   -> 303 redirect to /login
  - unauthenticated /api/* request -> 401 JSON
  - public prefixes (/login)       -> reachable without a session
  - valid login                    -> session established, protected pages reachable
  - logout                         -> session cleared, gate re-locks
  - idle session                   -> expires -> redirect to /login

Network-free + DB-free: the 401/redirect happen in the middleware before any route runs;
the authed page (/selfcheck) builds locally; login writes a TEMP secrets file (the real
.app_secrets.json is never touched).
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PW = "testpass123-long-enough"  # >= MIN_PASSWORD_LEN (12, raised from 6 — app/config.py)


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Isolate the password store to a temp file so POST /login does a first-run set
    # (never reads/writes the real .app_secrets.json). The auth functions read this
    # module global at call time, so the patch reaches set_password/verify_password.
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")

    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)  # turn the gate ON (CI default is off)
    return TestClient(m.app)


def _login(client):
    return client.post("/login", data={"password": PW, "confirm": PW}, follow_redirects=False)


def test_unauth_page_redirects_to_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_unauth_api_returns_401(client):
    r = client.get("/api/signals", follow_redirects=False)
    assert r.status_code == 401


def test_public_login_page_is_open(client):
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 200


def test_first_run_login_grants_access(client):
    r = _login(client)
    assert r.status_code == 303
    assert r.headers["location"] == "/cockpit"
    # cookie persists on the client -> a protected page is now reachable
    r2 = client.get("/selfcheck", follow_redirects=False)
    assert r2.status_code == 200


def test_logout_relocks(client):
    _login(client)
    assert client.get("/selfcheck", follow_redirects=False).status_code == 200
    client.get("/logout", follow_redirects=False)
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_idle_session_expires(client, monkeypatch):
    import app.main as m
    _login(client)
    assert client.get("/selfcheck", follow_redirects=False).status_code == 200
    # collapse the idle window to 0 -> the next request is past idle -> re-locked
    monkeypatch.setattr(m, "SESSION_IDLE_MINUTES", 0)
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
