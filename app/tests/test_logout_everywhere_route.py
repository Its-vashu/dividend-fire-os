"""POST /security/logout-everywhere — the route wiring for app.security.logout_everywhere_now(),
the "I lost my phone" button.

The mechanism (session_epoch, checked on every request, instant across a running
process, no restart needed) was already built and unit-tested (app/tests/
test_session_epoch.py, 13 tests) before this file existed. What was missing was the
route + the two template surfaces (login.html's notice, a button on /selfcheck) — the
actual "make it reachable" half of the feature. This file locks that half:

  1. The route requires an active session (same bar as every other mutating route) -
     it is NOT in _PUBLIC_PREFIXES, so an unauthenticated POST is redirected, never run.
  2. On success it returns login.html with the mechanism's OWN message, VERBATIM - the
     wording that states plainly it kills sessions, does NOT change the password, and
     does not stop someone who knows the password from logging back in. This must never
     be paraphrased into something that sounds more reassuring than it is.
  3. The caller's OWN session is also rejected afterwards - proof the button actually
     logs the CURRENT device out too, not just other devices.
  4. login.html renders the notice when passed and stays silent (and unbroken) when it
     is not - the four EXISTING calls to that template do not pass `notice` at all.
  5. selfcheck.html carries a confirm-guarded button pointing at the route.
"""
import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PW = "testpass123-long-enough"


@pytest.fixture
def client(tmp_path, monkeypatch):
    import shared.local_auth as la
    monkeypatch.setattr(la, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    return TestClient(m.app)


def _login(client):
    return client.post("/login", data={"password": PW, "confirm": PW}, follow_redirects=False)


# --------------------------------------------------------------------------- protection
def test_the_route_is_outside_every_public_prefix():
    """The exact trap the doc names: /logout-all would fall inside the /logout public
    prefix and become reachable with no session at all."""
    import app.main as m
    assert not any("/security/logout-everywhere".startswith(p) for p in m._PUBLIC_PREFIXES)


def test_unauthenticated_post_is_redirected_never_executed(client):
    r = client.post("/security/logout-everywhere", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


# --------------------------------------------------------------------------- the honest message
def test_authenticated_post_returns_login_page_with_the_verbatim_honest_notice(client):
    _login(client)
    r = client.post("/security/logout-everywhere", follow_redirects=False)
    assert r.status_code == 200
    body = r.text
    assert "Every session is now logged out" in body
    assert "did NOT change your password" in body
    assert "anyone who knows it can log back in immediately" in body
    assert "delete .app_secrets.json" in body


def test_the_route_never_composes_its_own_wording_only_relays_the_mechanisms(client, monkeypatch):
    """Regression guard against the one failure mode that matters here: someone
    'improving' the copy into something softer. Patch the mechanism to return a
    distinctive message and prove the EXACT string reaches the page, untouched."""
    _login(client)
    import app.routes as routes
    monkeypatch.setattr(routes, "logout_everywhere_now",
                        lambda request: {"ok": True, "message": "DISTINCTIVE-TEST-MESSAGE-42"})
    r = client.post("/security/logout-everywhere", follow_redirects=False)
    assert "DISTINCTIVE-TEST-MESSAGE-42" in r.text


# --------------------------------------------------------------------------- actually logs out
def test_it_also_logs_out_the_caller_who_clicked_it(client):
    _login(client)
    client.post("/security/logout-everywhere", follow_redirects=False)
    r = client.get("/selfcheck", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


# --------------------------------------------------------------------------- login.html
def _render_login(**over):
    from app.routes import templates
    from app.config import MIN_PASSWORD_LEN
    ctx = {"setup_mode": False, "min_len": MIN_PASSWORD_LEN, "error": None, "lockout": 0}
    ctx.update(over)
    return templates.get_template("login.html").render(request=None, **ctx)


def test_login_page_shows_the_notice_when_provided():
    html = _render_login(notice="Every session is now logged out, including this one.")
    assert "Every session is now logged out" in html


def test_login_page_renders_unchanged_when_notice_is_absent():
    """The four EXISTING calls in app/routes.py (login_form, login_submit's setup/normal/
    lockout branches) do not pass `notice` at all - must not crash or show an empty box."""
    html = _render_login()
    assert "logged out" not in html.lower()


def test_notice_and_error_can_coexist_without_crashing():
    html = _render_login(notice="ok message", error="Wrong password.")
    assert "ok message" in html and "Wrong password." in html


# --------------------------------------------------------------------------- selfcheck.html button
def test_selfcheck_has_a_confirm_guarded_logout_everywhere_button():
    from app.routes import templates
    html = templates.get_template("selfcheck.html").render(
        request=None,
        data={"verdict": "HEALTHY", "health_score": 90, "engines": {"wired": 1, "total": 1},
             "artifacts": {"fresh": 1, "total": 1, "detail": []},
             "validated_edges": 0, "notifications_enabled": True,
             "honest_statement": "test", "decisions_logged": 0,
             "edge": {"age_days": 0, "win_rate_recent_pct": None},
             "gate": {"resolved": 0, "needed": 30}})
    m = re.search(r'<form[^>]*action="/security/logout-everywhere"[^>]*>(.*?)</form>',
                  html, re.S)
    assert m, "no form posting to /security/logout-everywhere found on /selfcheck"
    assert "confirm(" in m.group(0)
    assert 'method="post"' in m.group(0)
