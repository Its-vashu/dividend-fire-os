"""
End-to-end HTTP tests for the hardened auth gate.

Proves the FAIL-OPEN TAKEOVER is closed at the HTTP layer, not just at the function layer.
app/tests/test_security_hardening.py pins the primitives; this file drives the actual
FastAPI login route:

    corrupt .app_secrets.json -> GET /login renders the CREATE-A-PASSWORD form
                              -> POST /login sets a password with no authentication

Network-free and DB-free: the gate answers before any route body runs, /selfcheck builds
locally, and every test repoints SECRETS_FILE at tmp_path so the real .app_secrets.json
is never read or written.

Run:
    pytest app/tests/test_auth_gate_hardened.py -q
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PW = "testpass1234-long-enough"  # >= MIN_PASSWORD_LEN (12)
CORRUPT = "{ this is not valid json"


@pytest.fixture
def secrets_file(tmp_path, monkeypatch):
    """Redirect the password store to a throwaway file, for both modules."""
    import shared.local_auth as la
    import app.security  # noqa: F401  (ensures the atomic writer is installed)
    path = tmp_path / ".app_secrets.json"
    monkeypatch.setattr(la, "SECRETS_FILE", path)
    return path


@pytest.fixture
def client(secrets_file, monkeypatch):
    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)  # gate ON (CI default is off)
    return TestClient(m.app)


def _login(client, password=PW):
    return client.post(
        "/login",
        data={"password": password, "confirm": password},
        follow_redirects=False,
    )


# --------------------------------------------------------------------------
# The takeover, driven over HTTP — every step must now fail
# --------------------------------------------------------------------------

def test_corrupt_store_does_not_render_the_setup_form(client, secrets_file):
    """The screen the attacker needs. `setup_mode` must be False, so no confirm field
    and no "Set password" button — just the ordinary unlock prompt."""
    _login(client)                                    # establish a real password
    secrets_file.write_text(CORRUPT, encoding="utf-8")  # then damage the store
    client.cookies.clear()

    r = client.get("/login", follow_redirects=False)

    assert r.status_code == 200
    assert 'name="confirm"' not in r.text, "setup form served on a corrupt secrets store"
    assert "Set password" not in r.text
    assert 'name="password"' in r.text  # the normal unlock prompt is still there


def test_corrupt_store_cannot_be_taken_over_by_a_post(client, secrets_file):
    """The takeover itself: POST /login must not mint an attacker password, and must
    not grant a session."""
    _login(client)
    secrets_file.write_text(CORRUPT, encoding="utf-8")
    client.cookies.clear()

    r = client.post(
        "/login",
        data={"password": "attacker-chosen-password", "confirm": "attacker-chosen-password"},
        follow_redirects=False,
    )

    assert r.status_code != 303, "corrupt store granted a session to an unauthenticated POST"
    assert client.get("/selfcheck", follow_redirects=False).status_code == 303
    # And the damaged file is preserved for recovery, not overwritten.
    assert secrets_file.read_text(encoding="utf-8") == CORRUPT


def test_corrupt_store_denies_even_the_correct_password(client, secrets_file):
    """Fail CLOSED, not fail-open-for-the-owner: with the store unreadable there is
    nothing to verify against, so nobody gets in until it is restored."""
    _login(client)
    secrets_file.write_text(CORRUPT, encoding="utf-8")
    client.cookies.clear()

    r = _login(client)
    assert r.status_code != 303
    assert client.get("/selfcheck", follow_redirects=False).status_code == 303


def test_corrupt_store_does_not_500(client, secrets_file):
    """SecretsUnavailable subclasses ValueError so app/routes.py:110 renders it as a
    login-page error. A 500 would still be fail-closed, but it leaks a stack trace."""
    secrets_file.write_text(CORRUPT, encoding="utf-8")
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 200


# --------------------------------------------------------------------------
# The raised password floor, enforced through the real route
# --------------------------------------------------------------------------

def test_short_password_rejected_at_first_run(client):
    from app.config import MIN_PASSWORD_LEN

    short = "x" * (MIN_PASSWORD_LEN - 1)
    r = client.post("/login", data={"password": short, "confirm": short},
                    follow_redirects=False)

    assert r.status_code == 200, "a sub-floor password was accepted at setup"
    assert str(MIN_PASSWORD_LEN) in r.text
    assert client.get("/selfcheck", follow_redirects=False).status_code == 303


def test_floor_length_password_accepted(client):
    from app.config import MIN_PASSWORD_LEN

    pw = "a" * MIN_PASSWORD_LEN
    r = client.post("/login", data={"password": pw, "confirm": pw}, follow_redirects=False)
    assert r.status_code == 303


# --------------------------------------------------------------------------
# Coverage carried over from test_auth_gate.py while its PW constant is short
# --------------------------------------------------------------------------

def test_unauth_page_redirects_to_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_unauth_api_returns_401(client):
    assert client.get("/api/signals", follow_redirects=False).status_code == 401


def test_first_run_login_grants_access(client):
    r = _login(client)
    assert r.status_code == 303
    assert r.headers["location"] == "/cockpit"
    assert client.get("/selfcheck", follow_redirects=False).status_code == 200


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
    monkeypatch.setattr(m, "SESSION_IDLE_MINUTES", 0)
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_wrong_password_does_not_grant_access(client):
    _login(client)
    client.cookies.clear()
    r = client.post("/login", data={"password": "wrong-but-long-enough", "confirm": ""},
                    follow_redirects=False)
    assert r.status_code == 200
    assert client.get("/selfcheck", follow_redirects=False).status_code == 303


def test_session_cookie_is_httponly(client):
    """HttpOnly keeps the session out of reach of any script that lands on the page."""
    _login(client)
    jar = client.cookies.jar
    cookie = next((c for c in jar if c.name == "invai_session"), None)
    assert cookie is not None
    assert cookie.has_nonstandard_attr("HttpOnly") or cookie.has_nonstandard_attr("httponly")
