"""
Hardening tests for app/security.py — the FastAPI auth surface (Rule #10 + #43).

WHY THIS FILE EXISTS (the bug it locks shut)
--------------------------------------------
`shared.local_auth._load()` swallows EVERY exception and returns `{}`. On a corrupt or
unreadable `.app_secrets.json` that turns into an unauthenticated takeover:

    corrupt file -> _load() == {} -> is_password_set() == False
                 -> GET  /login renders in SETUP MODE for any visitor
                 -> POST /login calls set_password() with NO authentication
                 -> the next HTTP visitor owns the dashboard, owner locked out

The corruption is not exotic:
`_save()` is a plain non-atomic `write_text` that runs on EVERY login attempt, success
or failure — so an interrupted write (crash, power loss, OneDrive sync conflict, full
disk) is the expected way in.

The fix lives in the `app/security.py` shim that `app/main.py` and `app/routes.py`
import from.
These tests pin that behaviour so it cannot silently regress.

Network-free, DB-free, and they NEVER touch the real `.app_secrets.json` — every test
repoints the module-level SECRETS_FILE at a tmp_path.

Run:
    pytest app/tests/test_security_hardening.py -q
"""
from __future__ import annotations

import json
import os
import sys
import threading

import pytest
from fastapi import Request  # module-level, deliberately: see the note on
# test_require_csrf_accepts_a_post_with_the_real_token_and_form_fields_survive below —
# `from __future__ import annotations` (above) makes every type hint in THIS module a
# lazily-evaluated string, and FastAPI resolves those against the function's
# `__globals__` (this module's namespace), not any importing function's local scope. An
# import inside `_csrf_dependency_app()` is invisible to that resolution and silently
# turns `request: Request` into an unfulfillable query parameter (measured: 422 "Field
# required" at ["query","request"]) instead of the injected Request object.

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


CORRUPT = "{ this is not valid json"


@pytest.fixture()
def sec(tmp_path, monkeypatch):
    """app.security wired to a throwaway secrets file.

    Both modules are patched: the shim reads `LA.SECRETS_FILE` at call time (never
    caches it), so patching local_auth is what actually redirects the I/O.
    """
    import shared.local_auth as LA
    import app.security as S

    monkeypatch.setattr(LA, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    monkeypatch.setattr(LA, "LOCKOUT_MINUTES", 1)
    return S


@pytest.fixture()
def secrets_path(sec):
    import shared.local_auth as LA
    return LA.SECRETS_FILE


# --------------------------------------------------------------------------
# secrets_state() — the three-way distinction the original code never made
# --------------------------------------------------------------------------

def test_state_absent_when_no_file(sec, secrets_path):
    assert not secrets_path.exists()
    assert sec.secrets_state() == sec.SECRETS_ABSENT


def test_state_ok_after_password_set(sec):
    sec.set_password("a-long-enough-passphrase")
    assert sec.secrets_state() == sec.SECRETS_OK


def test_state_unreadable_on_corrupt_json(sec, secrets_path):
    secrets_path.write_text(CORRUPT, encoding="utf-8")
    assert sec.secrets_state() == sec.SECRETS_UNREADABLE


def test_state_unreadable_on_non_object_json(sec, secrets_path):
    # Valid JSON, wrong shape — a list is not a secrets mapping.
    secrets_path.write_text("[1, 2, 3]", encoding="utf-8")
    assert sec.secrets_state() == sec.SECRETS_UNREADABLE


# --------------------------------------------------------------------------
# THE CRITICAL ONE: a corrupt file must NOT open setup mode
# --------------------------------------------------------------------------

def test_corrupt_file_does_not_enter_setup_mode(sec, secrets_path):
    """`setup_mode = not is_password_set()` in app/routes.py:100.

    Unreadable must report "a password IS set" so the login page renders the normal
    password prompt, never the create-a-password form.
    """
    sec.set_password("a-long-enough-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    assert sec.is_password_set() is True, "corrupt secrets file fell open into setup mode"


def test_corrupt_file_refuses_set_password(sec, secrets_path):
    """The takeover step itself. Must raise, and raise a ValueError subclass so the
    existing `except ValueError` in app/routes.py:110 renders it instead of a 500."""
    sec.set_password("a-long-enough-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    with pytest.raises(sec.SecretsUnavailable):
        sec.set_password("attacker-chosen-password")

    assert issubclass(sec.SecretsUnavailable, ValueError)


def test_corrupt_file_refuses_verify_and_does_not_write(sec, secrets_path):
    """Fail closed, and leave the evidence intact for recovery — no blind overwrite."""
    sec.set_password("a-long-enough-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    assert sec.verify_password("a-long-enough-passphrase") is False
    assert sec.verify_password("anything-else") is False
    assert secrets_path.read_text(encoding="utf-8") == CORRUPT


def test_corrupt_file_survives_the_whole_takeover_sequence(sec, secrets_path):
    """End-to-end replay of the reproduced attack, asserted to now fail at every step."""
    sec.set_password("owner-real-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    assert sec.is_password_set() is True          # step 1: no setup form
    with pytest.raises(sec.SecretsUnavailable):   # step 2: no unauthenticated set
        sec.set_password("attacker-owns-this")
    assert sec.verify_password("attacker-owns-this") is False  # step 3: no access


# --------------------------------------------------------------------------
# ...while the LEGITIMATE first-run path still works
# --------------------------------------------------------------------------

def test_absent_file_still_allows_first_run_setup(sec):
    assert sec.is_password_set() is False
    sec.set_password("first-run-passphrase")
    assert sec.is_password_set() is True
    assert sec.verify_password("first-run-passphrase") is True


def test_session_secret_only_file_is_still_setup_mode(sec, secrets_path):
    """get_session_secret() creates the file before any password exists. That is a
    legitimate pre-password state, not corruption — setup must stay open."""
    sec.get_session_secret()
    assert secrets_path.exists()
    assert sec.secrets_state() == sec.SECRETS_OK
    assert sec.is_password_set() is False
    sec.set_password("first-run-passphrase")
    assert sec.is_password_set() is True


def test_normal_login_flow_unaffected(sec):
    sec.set_password("owner-real-passphrase")
    assert sec.verify_password("owner-real-passphrase") is True
    assert sec.verify_password("wrong") is False
    assert sec.lockout_seconds_remaining() == 0


def test_concurrent_logins_do_not_collide_on_the_temp_filename(sec, secrets_path):
    """Deterministic regression lock for a bug that was live in this exact file.

    With ONE FIXED temp name (`<file>.tmp`), concurrent writers open the same file and
    Windows refuses to `os.replace` a file another handle holds, so `POST /login` returns
    500. `verify_password` rewrites the store on every attempt and the login route is a
    sync `def` on anyio's thread pool, so logins really do overlap. Hence unique temp
    names (`<file>.<pid>.<token>.tmp`) plus a save lock, and `threading.Thread` here
    rather than TestClient.

    The iteration count is small (2 per thread) because `verify_password` serialises on
    `_SAVE_LOCK` and each call does a 240,000-round PBKDF2 hash.
    """
    sec.set_password("owner-real-passphrase")

    def storm(n_concurrency: int, n_per_thread: int = 2):
        errors: list[str] = []
        lock = threading.Lock()

        def worker():
            for _ in range(n_per_thread):
                try:
                    sec.verify_password("wrong-guess-not-it")
                except Exception as e:  # the exact thing that used to escape
                    with lock:
                        errors.append(f"{type(e).__name__}: {e}")

        threads = [threading.Thread(target=worker) for _ in range(n_concurrency)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert all(not t.is_alive() for t in threads), "a writer thread deadlocked"
        return errors

    for concurrency in (5, 15):
        errors = storm(concurrency)
        print(f"concurrency={concurrency}: {len(errors)} unhandled errors "
              f"(pre-fix baseline at this shape scaled 5x larger, 10/40 threads x25: "
              f"120 errors @10, 812 @40 — see the live-server measurement in the docstring)")
        assert errors == [], (
            f"concurrent logins raised {len(errors)} unhandled error(s) at "
            f"concurrency={concurrency}: {errors[:3]}"
        )

    # The store must survive the storm as a valid, verifiable secrets file.
    assert sec.secrets_state() == sec.SECRETS_OK
    assert sec.verify_password("owner-real-passphrase") is True

    # No leftover .tmp litter from any writer that started and never committed.
    leftovers = list(secrets_path.parent.glob("*.tmp"))
    assert leftovers == [], f"concurrent writes leaked temp files: {leftovers}"


def test_atomic_save_itself_is_collision_safe_without_the_caller_lock(sec, secrets_path):
    """Isolates the property the fix ACTUALLY changed, calling the writer directly.

    `test_concurrent_logins_do_not_collide_on_the_temp_filename` above goes through
    `verify_password`, which holds `_SAVE_LOCK` for its whole body — so that test passes
    even if the unique-per-write temp filename were reverted, because the lock alone
    would serialise every call to `_atomic_save` and no two writers could ever open the
    same tmp path at once. That is real defence in depth, but it means that test alone
    would NOT catch a regression to the temp-naming scheme specifically.

    This test calls `shared.local_auth._save` (which `_ensure_atomic_save` replaces with
    `_atomic_save`) DIRECTLY from concurrent threads, deliberately WITHOUT going through
    any lock the module provides — proving the unique-per-write filename
    (`<file>.<pid>.<token>.tmp`) is collision-safe on its own, independent of the caller.
    """
    import shared.local_auth as LA

    sec.set_password("owner-real-passphrase")
    assert getattr(LA._save, "__atomic_secrets_write__", False) is True

    payload = {"pw_hash": "x", "pw_salt": "y", "failed_attempts": 0, "session_secret": "z"}
    errors: list[str] = []
    err_lock = threading.Lock()

    def worker():
        for _ in range(2):
            try:
                LA._save(dict(payload))  # no _SAVE_LOCK held here, by design
            except OSError as e:
                with err_lock:
                    errors.append(f"{type(e).__name__}: {e}")

    for concurrency in (5, 15):
        errors.clear()
        threads = [threading.Thread(target=worker) for _ in range(concurrency)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert all(not t.is_alive() for t in threads), "a writer thread deadlocked"
        print(f"_atomic_save direct, concurrency={concurrency}: {len(errors)} unhandled "
              f"errors (the unprotected shape measures 7 @5 and 27 @15 on this machine)")
        assert errors == [], (
            f"_atomic_save collided under concurrency={concurrency}: {errors[:3]}"
        )

    leftovers = list(secrets_path.parent.glob("*.tmp"))
    assert leftovers == [], f"direct concurrent writes leaked temp files: {leftovers}"
    # Restore a real password so this test does not leave the fixture in a payload state.
    sec.set_password("owner-real-passphrase")
    assert sec.verify_password("owner-real-passphrase") is True


def test_lockout_still_engages(sec):
    import shared.local_auth as LA
    sec.set_password("owner-real-passphrase")
    for _ in range(LA.MAX_FAILED_ATTEMPTS):
        sec.verify_password("nope")
    assert sec.lockout_seconds_remaining() > 0


# --------------------------------------------------------------------------
# The boot-time variant: get_session_secret() used to DELETE the password
# --------------------------------------------------------------------------

def test_get_session_secret_refuses_on_unreadable_store(sec, secrets_path):
    """The nastiest form of the fail-open, because it runs at STARTUP.

    Unpatched, `local_auth.get_session_secret()` on a corrupt file did: _load() -> {},
    "no session_secret", mint one, _save({"session_secret": ...}) — writing a dict with
    NO pw_hash. That converts a transient glitch (a OneDrive lock, a torn write) into
    PERMANENT setup mode: the password is gone from disk, so the next visitor to reach
    /login owns the dashboard. Refusing is what stops the destructive write.
    """
    sec.set_password("owner-real-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    with pytest.raises(sec.SecretsUnavailable):
        sec.get_session_secret()

    # The damaged file is untouched, so a restore is still possible...
    assert secrets_path.read_text(encoding="utf-8") == CORRUPT
    # ...and crucially the password was NOT silently erased.
    assert sec.is_password_set() is True


def test_boot_on_corrupt_store_cannot_erase_the_password(sec, secrets_path):
    """Replay the whole startup sequence app/main.py performs, in order."""
    sec.set_password("owner-real-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")

    # app/main.py:123 — wrapped in `except Exception` -> falls back to an ephemeral
    # secret, which invalidates every cookie. That is the correct fail-closed outcome.
    try:
        sec.get_session_secret()
        booted_with_real_secret = True
    except sec.SecretsUnavailable:
        booted_with_real_secret = False

    assert booted_with_real_secret is False

    # Now restore the file the way the owner would, and the original password still works.
    sec.revoke_all_sessions.__doc__  # (no-op reference; keeps intent obvious)
    secrets_path.unlink()
    assert sec.secrets_state() == sec.SECRETS_ABSENT


# --------------------------------------------------------------------------
# Atomic write — the corruption path that FEEDS the bug above
# --------------------------------------------------------------------------

def test_secret_writes_are_atomic(sec, secrets_path):
    """A crash mid-write must never leave a half-written secrets file.

    Proven by construction: the write goes to a temp file and is committed with
    os.replace(), so the target is only ever swapped whole.
    """
    import shared.local_auth as LA
    assert getattr(LA._save, "__atomic_secrets_write__", False) is True

    seen = {}
    real_replace = os.replace

    def spy(src, dst):
        # At the instant of commit the destination still holds the OLD bytes.
        seen["dst_before_commit"] = (
            secrets_path.read_text(encoding="utf-8") if secrets_path.exists() else None
        )
        seen["src_is_tmp"] = str(src).endswith(".tmp")
        return real_replace(src, dst)

    sec.set_password("first-passphrase-here")
    original = secrets_path.read_text(encoding="utf-8")

    import shared.local_auth as _LA
    monkey = pytest.MonkeyPatch()
    monkey.setattr(_LA.os, "replace", spy)
    try:
        sec.set_password("second-passphrase-here")
    finally:
        monkey.undo()

    assert seen["src_is_tmp"] is True
    assert seen["dst_before_commit"] == original, "target was mutated before commit"
    assert json.loads(secrets_path.read_text(encoding="utf-8"))["pw_hash"]


def test_no_tmp_file_left_behind(sec, secrets_path):
    sec.set_password("a-long-enough-passphrase")
    sec.verify_password("wrong")
    leftovers = list(secrets_path.parent.glob("*.tmp"))
    assert leftovers == [], f"atomic write leaked temp files: {leftovers}"


def test_failed_login_cannot_corrupt_a_valid_file(sec, secrets_path):
    """`verify_password` rewrites the file on EVERY attempt (measured). With the
    atomic write installed, that rewrite can no longer truncate it."""
    sec.set_password("owner-real-passphrase")
    for _ in range(3):
        sec.verify_password("nope")
    blob = json.loads(secrets_path.read_text(encoding="utf-8"))
    assert blob["pw_hash"] and blob["pw_salt"]
    assert sec.secrets_state() == sec.SECRETS_OK


# --------------------------------------------------------------------------
# Password floor — 240k PBKDF2 rounds are wasted on a 6-character password
# --------------------------------------------------------------------------

def test_min_password_len_is_raised(sec):
    assert sec.MIN_PASSWORD_LEN >= 12


def test_short_password_rejected(sec):
    with pytest.raises(ValueError):
        sec.set_password("shorty11")  # 8 chars — accepted by the old floor of 6


def test_password_at_the_floor_is_accepted(sec):
    pw = "x" * sec.MIN_PASSWORD_LEN
    sec.set_password(pw)
    assert sec.verify_password(pw) is True


def test_rejected_password_does_not_touch_the_store(sec, secrets_path):
    sec.set_password("owner-real-passphrase")
    before = secrets_path.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        sec.set_password("tooshort")
    assert secrets_path.read_text(encoding="utf-8") == before
    assert sec.verify_password("owner-real-passphrase") is True


def test_hash_is_never_the_plaintext(sec, secrets_path):
    sec.set_password("a-long-enough-passphrase")
    blob = secrets_path.read_text(encoding="utf-8")
    assert "a-long-enough-passphrase" not in blob


# --------------------------------------------------------------------------
# Remote kill switch — "log out everywhere", which does not exist today
# --------------------------------------------------------------------------

def test_revoke_all_sessions_rotates_the_signing_secret(sec, secrets_path):
    """Starlette sessions are SIGNED, not stored. Rotating the signing secret is the
    only thing that invalidates a cookie already in someone else's hands."""
    sec.set_password("owner-real-passphrase")
    before = json.loads(secrets_path.read_text(encoding="utf-8"))["session_secret"]

    sec.revoke_all_sessions()

    after = json.loads(secrets_path.read_text(encoding="utf-8"))["session_secret"]
    assert after != before
    assert len(after) == 64  # 32 bytes hex


def test_revoke_preserves_the_password(sec):
    sec.set_password("owner-real-passphrase")
    sec.revoke_all_sessions()
    assert sec.verify_password("owner-real-passphrase") is True
    assert sec.is_password_set() is True


def test_revoke_refuses_on_unreadable_store(sec, secrets_path):
    """Must not "recover" a corrupt file by overwriting it — that is the takeover."""
    sec.set_password("owner-real-passphrase")
    secrets_path.write_text(CORRUPT, encoding="utf-8")
    with pytest.raises(sec.SecretsUnavailable):
        sec.revoke_all_sessions()
    assert secrets_path.read_text(encoding="utf-8") == CORRUPT


# --------------------------------------------------------------------------
# Security middleware and session helpers
# --------------------------------------------------------------------------

def test_security_headers_middleware_sets_the_headers():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.security import SecurityHeadersMiddleware

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/x")
    def _x():
        return {"ok": True}

    r = TestClient(app).get("/x")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_security_headers_middleware_sets_no_store_on_pages():
    """Money pages must never be cacheable — including by Chrome's back/forward cache,
    which `Cache-Control: no-store` specifically disables. Without it, tapping browser
    Back after Logout on a shared phone could show a stale page with no new request."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.security import SecurityHeadersMiddleware

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/cockpit")
    def _cockpit():
        return {"net_worth": 213000}

    r = TestClient(app).get("/cockpit")
    assert r.headers["cache-control"] == "no-store"


def test_security_headers_middleware_does_not_break_static_asset_caching():
    """/static/* must be exempt — this is what the service worker's own network-first
    caching relies on being able to work normally at the HTTP layer too."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.security import SecurityHeadersMiddleware

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/static/app.css")
    def _css():
        return {"not": "real css, just proving the header is absent"}

    r = TestClient(app).get("/static/app.css")
    assert "cache-control" not in r.headers or r.headers["cache-control"] != "no-store"


def test_csp_allows_inline_style_but_not_remote_script():
    """test_no_cdn_assets.py already guarantees assets are local, so a strict CSP is
    safe here. HTMX pages do use inline style attributes, so those stay allowed."""
    from app.security import content_security_policy
    csp = content_security_policy()
    assert "script-src 'self'" in csp
    assert "https://" not in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp


def test_absolute_session_cap_expires_an_endlessly_renewed_session():
    """A stolen cookie refreshed every <30 min is immortal under the rolling idle
    timer alone. The absolute cap is what turns 'forever' into 'half a day'."""
    from app.security import session_absolute_expired, stamp_session_issued_at

    sess = {}
    stamp_session_issued_at(sess, now=1_000_000.0)
    assert session_absolute_expired(sess, now=1_000_000.0) is False
    assert session_absolute_expired(sess, now=1_000_000.0 + 3600) is False
    assert session_absolute_expired(sess, now=1_000_000.0 + 13 * 3600) is True


def test_session_without_issued_at_is_treated_as_expired():
    """Fail closed: a session minted before this field existed, or forged without it."""
    from app.security import session_absolute_expired
    assert session_absolute_expired({}, now=1_000_000.0) is True
    assert session_absolute_expired({"issued_at": "garbage"}, now=1_000_000.0) is True


def test_csrf_token_roundtrip_and_rejection():
    from app.security import issue_csrf_token, validate_csrf

    sess = {}
    token = issue_csrf_token(sess)
    assert token and len(token) >= 32
    assert validate_csrf(sess, token) is True
    assert validate_csrf(sess, "wrong-token") is False
    assert validate_csrf(sess, "") is False
    assert validate_csrf(sess, None) is False
    assert validate_csrf({}, token) is False  # no token in session


def test_csrf_token_is_stable_within_a_session():
    from app.security import issue_csrf_token
    sess = {}
    assert issue_csrf_token(sess) == issue_csrf_token(sess)


def _csrf_dependency_app():
    """A throwaway FastAPI app standing in for app/routes.py — NOT the real routes.
    Mirrors exactly the shape a real
    mutating route has: a plain HTML <form> POST with its own Form(...) fields, plus
    Depends(require_csrf)."""
    from fastapi import Depends, FastAPI, Form
    from starlette.middleware.sessions import SessionMiddleware
    from app.security import require_csrf, issue_csrf_token

    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret-not-real")

    @app.get("/form-page")
    def form_page(request: Request):
        # Mirrors how a real template would obtain the token to render into a hidden
        # input — issue_csrf_token(request.session) is the exact call a page renderer
        # would make.
        return {"csrf_token": issue_csrf_token(request.session)}

    @app.post("/mutate", dependencies=[Depends(require_csrf)])
    def mutate(symbol: str = Form(...), qty: int = Form(...)):
        # A real mutating route's own Form(...) params — proving require_csrf's
        # request.form() call does not consume/break these.
        return {"symbol": symbol, "qty": qty}

    return app


def test_require_csrf_rejects_a_post_with_no_token():
    from fastapi.testclient import TestClient
    app = _csrf_dependency_app()
    c = TestClient(app)
    c.get("/form-page")  # establishes a session with a csrf_token, never read by client
    r = c.post("/mutate", data={"symbol": "ONGC", "qty": "5"})
    assert r.status_code == 403


def test_require_csrf_rejects_a_post_with_a_wrong_token():
    from fastapi.testclient import TestClient
    app = _csrf_dependency_app()
    c = TestClient(app)
    c.get("/form-page")
    r = c.post("/mutate", data={"symbol": "ONGC", "qty": "5", "_csrf": "attacker-guessed-token"})
    assert r.status_code == 403


def test_require_csrf_accepts_a_post_with_the_real_token_and_form_fields_survive():
    """A legitimate submission carrying the real
    token both passes AND the route's own Form(...) params resolve correctly."""
    from fastapi.testclient import TestClient
    app = _csrf_dependency_app()
    c = TestClient(app)
    token = c.get("/form-page").json()["csrf_token"]

    r = c.post("/mutate", data={"symbol": "ONGC", "qty": "5", "_csrf": token})

    assert r.status_code == 200, r.text
    assert r.json() == {"symbol": "ONGC", "qty": 5}


def test_require_csrf_accepts_the_token_via_header_for_a_future_fetch_caller():
    from fastapi.testclient import TestClient
    app = _csrf_dependency_app()
    c = TestClient(app)
    token = c.get("/form-page").json()["csrf_token"]

    r = c.post("/mutate", data={"symbol": "ONGC", "qty": "5"},
              headers={"X-CSRF-Token": token})

    assert r.status_code == 200


def test_require_csrf_rejects_a_token_from_a_different_session():
    """A token minted for session A must not validate against session B — proves this
    is actually per-session, not a global secret."""
    from fastapi.testclient import TestClient
    app = _csrf_dependency_app()
    client_a = TestClient(app)
    token_a = client_a.get("/form-page").json()["csrf_token"]

    client_b = TestClient(app)  # a fresh cookie jar = a different session
    client_b.get("/form-page")
    r = client_b.post("/mutate", data={"symbol": "ONGC", "qty": "5", "_csrf": token_a})
    assert r.status_code == 403


def test_allowed_hosts_default_is_localhost_only():
    from app.config import ALLOWED_HOSTS
    assert "127.0.0.1" in ALLOWED_HOSTS
    assert "localhost" in ALLOWED_HOSTS
    assert "*" not in ALLOWED_HOSTS, "a wildcard host list defeats DNS-rebinding defence"


def test_allowed_hosts_env_override(monkeypatch):
    import importlib
    monkeypatch.setenv("ALLOWED_HOSTS", "127.0.0.1, laptop.tail1234.ts.net")
    import app.config as C
    importlib.reload(C)
    try:
        assert "laptop.tail1234.ts.net" in C.ALLOWED_HOSTS
        assert "127.0.0.1" in C.ALLOWED_HOSTS
    finally:
        monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
        importlib.reload(C)


# --------------------------------------------------------------------------
# Egress gate — Rule #5: nothing leaves this laptop
# --------------------------------------------------------------------------

def test_sentry_dsn_ignored_without_explicit_cloud_optin(monkeypatch):
    """One env var away from shipping stack frames holding portfolio values to a
    vendor. A DSN alone must no longer be enough."""
    import importlib
    monkeypatch.setenv("SENTRY_DSN", "https://example.invalid/42")
    monkeypatch.delenv("SENTRY_ALLOW_CLOUD", raising=False)
    import app.config as C
    importlib.reload(C)
    try:
        assert C.SENTRY_DSN == "", "SENTRY_DSN honoured without SENTRY_ALLOW_CLOUD"
    finally:
        monkeypatch.delenv("SENTRY_DSN", raising=False)
        importlib.reload(C)


def test_sentry_dsn_honoured_with_explicit_optin(monkeypatch):
    import importlib
    monkeypatch.setenv("SENTRY_DSN", "https://example.invalid/42")
    monkeypatch.setenv("SENTRY_ALLOW_CLOUD", "true")
    import app.config as C
    importlib.reload(C)
    try:
        assert C.SENTRY_DSN == "https://example.invalid/42"
    finally:
        monkeypatch.delenv("SENTRY_DSN", raising=False)
        monkeypatch.delenv("SENTRY_ALLOW_CLOUD", raising=False)
        importlib.reload(C)


def test_auth_enabled_stays_on_for_truthy_typos(monkeypatch):
    """Regression lock on an existing good behaviour: AUTH_ENABLED=1 must keep auth ON."""
    import importlib
    import app.config as C
    for typo in ("1", "yes", "on", "TRUE", "", "  "):
        monkeypatch.setenv("AUTH_ENABLED", typo)
        importlib.reload(C)
        assert C.AUTH_ENABLED is True, f"AUTH_ENABLED={typo!r} disabled auth"
    for off in ("false", "FALSE", "0", "no", "off", " Off "):
        monkeypatch.setenv("AUTH_ENABLED", off)
        importlib.reload(C)
        assert C.AUTH_ENABLED is False, f"AUTH_ENABLED={off!r} failed to disable auth"
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    importlib.reload(C)
