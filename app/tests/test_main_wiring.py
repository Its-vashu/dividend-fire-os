"""
End-to-end proof for the middleware wired into app/main.py on 28-Aug-2026:
absolute session expiry, TrustedHostMiddleware, and SecurityHeadersMiddleware.

Each piece existed in app/security.py already — built, unit-tested, documented as
INERT until app/main.py actually adds it. This file proves the WIRING itself: that
adding it to the real app produces the real effect, against the real FastAPI app
object (not a throwaway stand-in), through TestClient — never against a
server that is already running on 127.0.0.1:8001.

Every test here repoints SECRETS_FILE at tmp_path — the real .app_secrets.json is never
read or written.

Run:
    pytest app/tests/test_main_wiring.py -q
"""
from __future__ import annotations

import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PW = "testpass1234-long-enough"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The real app, auth ON, isolated secrets — base_url set to a HOST that passes the
    real ALLOWED_HOSTS default (127.0.0.1), not the conftest-only "testserver" allowance,
    so these tests exercise the actual production allow-list, not the test carve-out."""
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")

    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    return TestClient(m.app, base_url="http://127.0.0.1")


def _login(client):
    return client.post("/login", data={"password": PW, "confirm": PW}, follow_redirects=False)


# --------------------------------------------------------------------------
# TrustedHostMiddleware
# --------------------------------------------------------------------------

def test_trustedhost_accepts_the_default_allowed_host(client):
    """The baseline: a legitimate Host is not rejected."""
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 200


def test_trustedhost_accepts_127_0_0_1_with_a_port_the_adb_tunnel_shape(tmp_path, monkeypatch):
    """A phone can reach this app via an
    ADB reverse tunnel, so the Host header IS "127.0.0.1:PORT" as far as the server
    sees it. Confirmed by reading the installed starlette source (0.46.2): Host is
    compared with the port already stripped, so ALLOWED_HOSTS=127.0.0.1 must match
    Host: 127.0.0.1:8001 — proving that here, not just citing the source."""
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    c = TestClient(m.app, base_url="http://127.0.0.1")

    r = c.get("/login", headers={"Host": "127.0.0.1:8001"}, follow_redirects=False)
    assert r.status_code == 200, f"ADB-tunnel-shaped Host header was rejected: {r.status_code}"


def test_trustedhost_rejects_an_unrecognised_host(client):
    """The actual defence proven working: THIS is what stops DNS rebinding — a page the
    owner visits that re-resolves to this machine's LAN IP presents a Host header the
    allow-list does not recognise (its own DNS name), and gets refused before auth_gate
    or SessionMiddleware ever run."""
    r = client.get("/login", headers={"Host": "evil.example"}, follow_redirects=False)
    assert r.status_code == 400
    assert "invalid host" in r.text.lower()


def test_trustedhost_runs_before_the_auth_gate(client):
    """A protected page with a bad Host must ALSO 400, not redirect to /login — proving
    TrustedHostMiddleware is genuinely outer to auth_gate, not bypassed by it."""
    r = client.get("/cockpit", headers={"Host": "evil.example"}, follow_redirects=False)
    assert r.status_code == 400


# --------------------------------------------------------------------------
# Absolute session expiry
# --------------------------------------------------------------------------

def test_fresh_login_is_not_immediately_expired(client):
    """Regression lock for the exact bug this wiring could have introduced: a session's
    FIRST request after login has no issued_at yet. If the absolute-expiry check ran
    BEFORE the lazy-stamp, this would immediately log the owner back out after login."""
    r = _login(client)
    assert r.status_code == 303
    r2 = client.get("/selfcheck", follow_redirects=False)
    assert r2.status_code == 200, "fresh login was treated as already expired"


def test_session_survives_well_within_the_absolute_cap(client):
    _login(client)
    assert client.get("/selfcheck", follow_redirects=False).status_code == 200
    # Repeated use within the window keeps working (mirrors the idle-refresh test already
    # proven elsewhere; this asserts the absolute check doesn't ALSO fire early).
    assert client.get("/selfcheck", follow_redirects=False).status_code == 200


def test_session_expires_past_the_absolute_cap_even_if_never_idle(tmp_path, monkeypatch):
    """THE proof this wiring does what it's for: a session touched continuously (never
    idle) must still expire once it's older than SESSION_ABSOLUTE_HOURS — this is
    exactly the "stolen phone touched every 29 minutes forever" case the doc names.

    Cap is a fraction of an hour (~1s), not literally 0. issued_at is now stamped at the
    TRUE moment of login (app/main.py auth_gate's public-prefix branch — fixed 29-Aug-2026
    alongside the session_epoch mechanism, see app/tests/test_session_epoch.py), not
    lazily on the first subsequent request. A cap of exactly 0 would therefore give ZERO
    grace period even for the request immediately after login (any positive elapsed time,
    even microseconds, exceeds a 0 threshold) — that used to look like a full free request
    of headroom under the OLD, buggy lazy-stamp timing, which is a fossil of the bug this
    test file's sibling regression-locks, not a real behaviour to preserve.
    """
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    import app.main as m
    import app.security as sec
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    monkeypatch.setattr(sec, "SESSION_ABSOLUTE_HOURS", 1 / 3600)  # ~1 second
    c = TestClient(m.app, base_url="http://127.0.0.1")

    c.post("/login", data={"password": PW, "confirm": PW}, follow_redirects=False)
    assert c.get("/selfcheck", follow_redirects=False).status_code == 200, (
        "login-time stamping is broken — the request immediately after login should "
        "still be well within a ~1s cap"
    )
    time.sleep(1.5)  # now older than the ~1s cap
    r = c.get("/selfcheck", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_absolute_expiry_returns_401_json_for_api_paths(tmp_path, monkeypatch):
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    import app.main as m
    import app.security as sec
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    monkeypatch.setattr(sec, "SESSION_ABSOLUTE_HOURS", 1 / 3600)  # ~1 second
    c = TestClient(m.app, base_url="http://127.0.0.1")

    r0 = c.post("/login", data={"password": PW, "confirm": PW}, follow_redirects=False)
    assert r0.status_code == 303  # issued_at stamped here, at login — not below
    time.sleep(1.5)
    r = c.get("/api/signals", follow_redirects=False)
    assert r.status_code == 401


# --------------------------------------------------------------------------
# SecurityHeadersMiddleware — wired for real, against real pages
# --------------------------------------------------------------------------

def test_real_pages_carry_the_security_headers(client):
    """Not the synthetic FastAPI app in test_security_hardening.py — the REAL /cockpit
    page, through the REAL app, with REAL template rendering."""
    _login(client)
    r = client.get("/cockpit", follow_redirects=False)
    assert r.status_code == 200
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_static_assets_are_exempt_from_no_store_when_served_by_the_real_app(client):
    r = client.get("/static/app.css", follow_redirects=False)
    assert r.status_code == 200
    assert r.headers.get("cache-control") != "no-store"


def test_security_headers_present_even_on_a_trustedhost_rejection(client):
    """Proves the middleware ORDER is right: SecurityHeadersMiddleware wraps EVERY
    response, including one TrustedHostMiddleware itself rejects."""
    r = client.get("/login", headers={"Host": "evil.example"}, follow_redirects=False)
    assert r.status_code == 400
    assert r.headers.get("x-frame-options") == "DENY", (
        "security headers missing on a rejected response — middleware ordering is wrong"
    )


def test_login_page_itself_does_not_violate_its_own_csp(client):
    """The most likely real breakage: does the CSP the app now sends actually match what the real templates use? login.html loads
    /static/vendor/tailwindcss-play.js (external, same-origin — allowed under
    script-src 'self') and has no inline <script> block requiring 'unsafe-inline' to
    itself register (only ~4 OTHER templates' inline onsubmit/onclick handlers do,
    which is exactly why CSP_ALLOW_INLINE_SCRIPTS defaults True)."""
    r = client.get("/login", follow_redirects=False)
    csp = r.headers["content-security-policy"]
    assert "script-src 'self' 'unsafe-inline'" in csp
    assert "/static/vendor/tailwindcss-play.js" in r.text
    assert "object-src 'none'" in csp


def test_cockpit_page_renders_fully_under_csp_with_no_server_error(client):
    """The broadest real-page check: /cockpit (the heaviest template,
    ~29-160KB rendered) must still return 200 with real content once every
    header is active together — not just that headers are present, but that nothing
    about adding them broke rendering itself."""
    _login(client)
    r = client.get("/cockpit", follow_redirects=False)
    assert r.status_code == 200
    assert len(r.text) > 5000
    assert 'name="confirm"' not in r.text  # the real page, not an accidental login page
