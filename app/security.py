"""
FastAPI security layer — hardens `shared.local_auth` for the web app.

The pages show private money data, and anyone near the screen or on the same network
could open them. So the whole app is locked behind a password (see app/config.HOST
+ the auth_gate middleware in app/main.py).

All password / secret STORAGE still lives in shared/local_auth.py — one password, one
secret file (.app_secrets.json), shared with the (archived) Streamlit dashboard.
This module used to be a bare re-export. It is now a FAIL-CLOSED wrapper around it,
because the bare delegation had a hole that ended in unauthenticated takeover.

--------------------------------------------------------------------------------
THE HOLE
--------------------------------------------------------------------------------
`shared.local_auth._load()` catches EVERY exception and returns `{}` (local_auth.py:32-38).
So an unreadable .app_secrets.json is indistinguishable from "no password yet":

    corrupt file -> _load() == {}          -> is_password_set() == False
                 -> app/routes.py:100 sets  setup_mode = True
                 -> GET  /login renders the CREATE-A-PASSWORD form to any visitor
                 -> POST /login calls set_password() with NO authentication
                 -> next HTTP visitor owns the dashboard; the owner is locked out

And corruption is the expected failure, not an exotic one: `_save()` is a plain
non-atomic `write_text` (local_auth.py:41-46) that runs on EVERY login attempt —
success or failure, measured — so any interrupted write (crash, power cut, OneDrive
sync conflict, full disk) lands exactly in that state.

--------------------------------------------------------------------------------
WHAT THIS MODULE DOES ABOUT IT
--------------------------------------------------------------------------------
1. `secrets_state()` makes the distinction local_auth never made:
       absent      -> legitimate first run, setup allowed
       ok          -> parses as a JSON object
       unreadable  -> present but corrupt/empty/wrong-shape -> FAIL CLOSED
2. On `unreadable`: setup mode is refused, set_password raises, verify_password returns
   False, and NOTHING is written — the damaged file is preserved for recovery instead
   of being silently overwritten.
3. `_save` is replaced with an atomic tmp+os.replace write, which removes the
   corruption path that feeds (1) in the first place.
4. The new-password floor is raised to app.config.MIN_PASSWORD_LEN (12).
5. `revoke_all_sessions()` — a "log out everywhere" kill switch that did not exist.

app/main.py and app/routes.py import their auth functions from HERE, so these
protections apply to the whole FastAPI surface without editing shared/local_auth.py.
The proper long-term home for (1) and (3) is shared/local_auth.py itself; until that
lands, this shim is the enforcement point. Rule #10 + #43.

Also here:
    SecurityHeadersMiddleware, content_security_policy(),
    session_absolute_expired(), stamp_session_issued_at()  (used by app/main.py)
    issue_csrf_token(), validate_csrf()                    (ready, not called yet)
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets as _secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from shared import local_auth as _LA

# Re-exported unchanged — storage-level constants owned by shared/local_auth.py.
from shared.local_auth import (  # noqa: F401
    SECRETS_FILE,
    SESSION_IDLE_MINUTES,
    MAX_FAILED_ATTEMPTS,
    LOCKOUT_MINUTES,
)

from app.config import (
    MIN_PASSWORD_LEN,
    SESSION_ABSOLUTE_HOURS,
    CSP_ALLOW_INLINE_SCRIPTS,
    SECRETS_FILE_OVERRIDE,
)

log = logging.getLogger(__name__)

__all__ = [
    "SecretsUnavailable",
    "SECRETS_ABSENT", "SECRETS_OK", "SECRETS_UNREADABLE",
    "secrets_state", "is_password_set", "set_password", "verify_password",
    "lockout_seconds_remaining", "get_session_secret", "revoke_all_sessions",
    "get_session_epoch", "stamp_session_epoch", "session_epoch_stale",
    "logout_everywhere_now",
    "harden_secrets_file_permissions",
    "MIN_PASSWORD_LEN", "SESSION_IDLE_MINUTES", "MAX_FAILED_ATTEMPTS",
    "LOCKOUT_MINUTES", "SECRETS_FILE",
    "SecurityHeadersMiddleware", "content_security_policy",
    "stamp_session_issued_at", "session_absolute_expired",
    "issue_csrf_token", "validate_csrf", "require_csrf",
]


class SecretsUnavailable(ValueError):
    """The secret store exists but cannot be trusted, so the operation is refused.

    Subclasses ValueError deliberately: app/routes.py:110 already wraps set_password in
    `except ValueError`, so this renders as a login-page error instead of a 500.
    """


SECRETS_ABSENT = "absent"
SECRETS_OK = "ok"
SECRETS_UNREADABLE = "unreadable"

_REMEDIATION = (
    "Refusing to serve setup mode. Restore .app_secrets.json from a backup, or delete "
    "it deliberately to start a genuine first-run password setup."
)


# ---------------------------------------------------------------------------
# Optional relocation out of a cloud-synced folder (opt-in; default changes nothing)
# ---------------------------------------------------------------------------

if SECRETS_FILE_OVERRIDE:
    _override = Path(SECRETS_FILE_OVERRIDE)
    _LA.SECRETS_FILE = _override
    SECRETS_FILE = _override
    log.info("Secrets file relocated via APP_SECRETS_FILE (path not logged)")


def _secrets_path() -> Path:
    """Resolved at CALL time, never cached — tests monkeypatch `local_auth.SECRETS_FILE`
    after import, and the relocation above rebinds it too."""
    return Path(_LA.SECRETS_FILE)


# ---------------------------------------------------------------------------
# Atomic secret writes (removes the corruption path that feeds the fail-open)
# ---------------------------------------------------------------------------

# Serialises this process's read-modify-write cycles on the secret store. The store is
# read, mutated and rewritten on EVERY login attempt (local_auth.py:75-89), and
# app/routes.py:97 is a sync def, so FastAPI runs concurrent logins in anyio's threadpool
# — they genuinely overlap.
_SAVE_LOCK = threading.RLock()


def _atomic_save(data: dict) -> None:
    """Write the secret store whole-or-not-at-all.

    `os.replace` is atomic on both POSIX and Windows, so a reader never observes a
    partially written file and a crash mid-write leaves the previous contents intact.

    THE TEMP NAME MUST BE UNIQUE PER WRITE. A first cut of this function used a single
    fixed `<name>.tmp` for every writer, which was a real regression: measured 120
    unhandled PermissionErrors at 10 concurrent logins and 812 at 40, because two threads
    opened the same temp file and Windows refuses to replace a file another handle holds.
    Those escaped through local_auth.py:88 to app/routes.py:136, which has no guard — so
    ~10 simultaneous requests to the PRE-AUTH login route turned it into HTTP 500s and
    locked the owner out of the dashboard for as long as the flood lasted. The old
    non-atomic write raised nothing under the same test, so it would have been a
    straight downgrade. pid+token makes collisions impossible.
    """
    path = _secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{_secrets.token_hex(4)}.tmp")
    with _SAVE_LOCK:
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
                fh.flush()
                # Durability, not just crash-safety: shared/paths.write_json fsyncs for
                # the same reason. Without it a power cut can leave an empty file even
                # though the rename "succeeded".
                os.fsync(fh.fileno())
            _replace_with_retry(tmp, path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    try:
        os.chmod(path, 0o600)  # real on POSIX; a no-op on Windows — see below
    except OSError:
        pass


def _replace_with_retry(tmp: Path, path: Path, attempts: int = 5) -> None:
    """os.replace, tolerating a transient Windows lock.

    Even with unique temp names, an antivirus scan, the OneDrive sync client or the
    Windows indexer can hold the TARGET open for a few milliseconds. Failing the login
    outright for that is the wrong trade.
    """
    for i in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.02 * (i + 1))


_atomic_save.__atomic_secrets_write__ = True  # type: ignore[attr-defined]


def _ensure_atomic_save() -> None:
    """Install the atomic writer, idempotently.

    Re-checked on every entry point rather than only at import, because
    `importlib.reload(shared.local_auth)` (app/tests/test_security.py:19 does this)
    would otherwise silently restore the unsafe writer.
    """
    if getattr(_LA._save, "__atomic_secrets_write__", False):
        return
    _LA._save = _atomic_save  # type: ignore[assignment]


_ensure_atomic_save()


# ---------------------------------------------------------------------------
# State of the secret store — the distinction local_auth never made
# ---------------------------------------------------------------------------

def secrets_state() -> str:
    """Classify the secret store as absent / ok / unreadable.

    "absent" is the ONLY state that may open setup mode. Everything ambiguous is
    unreadable, and unreadable fails closed.
    """
    path = _secrets_path()

    # A transient OS-level lock (antivirus, the OneDrive client, the Windows indexer,
    # or a concurrent replace) must NOT be mistaken for corruption — declaring
    # UNREADABLE denies logins, so a passing AV scan would lock the owner out of the
    # dashboard. Retry the OS error only. A JSON error is never retried: os.replace is
    # atomic, so a reader can never see a half-written file, which means bad JSON is
    # genuine corruption and must fail closed immediately and deterministically.
    raw = None
    for attempt in range(3):
        try:
            if not path.exists():
                return SECRETS_ABSENT
            raw = path.read_text(encoding="utf-8")
            break
        except OSError:
            if attempt == 2:
                log.warning("Secret store unreadable after 3 attempts (locked or gone)")
                return SECRETS_UNREADABLE
            time.sleep(0.02 * (attempt + 1))
    if raw is None:  # pragma: no cover - defensive
        return SECRETS_UNREADABLE

    if not raw.strip():
        # A zero-byte file is the classic corpse of a truncating write that died.
        return SECRETS_UNREADABLE

    try:
        data = json.loads(raw)
    except ValueError:
        return SECRETS_UNREADABLE

    if not isinstance(data, dict):
        return SECRETS_UNREADABLE
    return SECRETS_OK


def _refuse_if_unreadable(action: str) -> None:
    if secrets_state() == SECRETS_UNREADABLE:
        log.critical("Secret store unreadable — %s refused. %s", action, _REMEDIATION)
        raise SecretsUnavailable(
            "The password store is damaged and cannot be read. "
            "Restore .app_secrets.json from a backup, then reload this page."
        )


# ---------------------------------------------------------------------------
# Fail-closed auth surface (what app/routes.py and app/main.py import)
# ---------------------------------------------------------------------------

def is_password_set() -> bool:
    """True when a password exists — or when we cannot prove one does not.

    app/routes.py:100 computes `setup_mode = not is_password_set()`. Returning True on
    an unreadable store is what keeps the create-a-password form off the screen.
    """
    _ensure_atomic_save()
    state = secrets_state()
    if state == SECRETS_UNREADABLE:
        log.critical("Secret store unreadable — assuming a password IS set. %s", _REMEDIATION)
        return True
    return bool(_LA.is_password_set())


def set_password(password: str) -> None:
    """Create or change the password. Refuses on a damaged store, and enforces the
    app-level length floor (stricter than local_auth's own)."""
    _ensure_atomic_save()
    _refuse_if_unreadable("set_password")
    if not password or len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LEN} characters")
    _LA.set_password(password)


def verify_password(password: str) -> bool:
    """Check a login. On a damaged store: deny, and do not write.

    Not writing matters — local_auth.verify_password would otherwise rewrite the file
    on every attempt, destroying the damaged original that recovery depends on.
    """
    _ensure_atomic_save()
    # Serialise the whole check. local_auth.verify_password is a read-modify-write of
    # failed_attempts/locked_until (local_auth.py:75-89); concurrent attempts otherwise
    # clobber each other's counter — under-counting exactly when it matters, during a
    # brute-force burst. Holding the lock across the call also keeps overlapping logins
    # off each other's toes.
    with _SAVE_LOCK:
        if secrets_state() == SECRETS_UNREADABLE:
            log.critical("Secret store unreadable — denying login without writing. %s", _REMEDIATION)
            return False
        return bool(_LA.verify_password(password))


def lockout_seconds_remaining() -> int:
    """Seconds left on the brute-force lockout (0 when not locked).

    NOTE the lockout counter lives in the same file it protects, so a damaged store
    resets it to 0. That is safe here only because verify_password() above already
    denies every login while the store is unreadable.
    """
    _ensure_atomic_save()
    if secrets_state() == SECRETS_UNREADABLE:
        return 0
    return int(_LA.lockout_seconds_remaining())


def get_session_secret() -> str:
    """The key Starlette signs session cookies with.

    Raises on a damaged store. app/main.py:124 catches that and falls back to an
    ephemeral secret — which invalidates every existing cookie. That is the correct
    fail-closed outcome: the app still boots, but nobody stays logged in.
    """
    _ensure_atomic_save()
    _refuse_if_unreadable("get_session_secret")
    return _LA.get_session_secret()


def revoke_all_sessions() -> None:
    """"Log out everywhere" — kills every existing session, INSTANTLY, no restart needed.

    THE BUG THIS FIXES IN ITS OWN EARLIER VERSION (29-Aug-2026): the original
    implementation only rotated `session_secret`. That is real hardening, but VERIFIED
    AGAINST THE INSTALLED STARLETTE SOURCE to be a red herring for "instant": Starlette's
    `SessionMiddleware.__init__` builds `self.signer = itsdangerous.TimestampSigner(
    str(secret_key))` ONCE, at app boot, and never re-reads it. app/main.py loads
    `_SESSION_SECRET` once at import (line ~123). So the OLD rotate-only version would
    silently do NOTHING to a session already in someone's hands on a RUNNING server —
    the button would have looked like it worked and would not have, until the process
    happened to restart. That is exactly the "false comfort" this control must not create.

    THE FIX: a `session_epoch` counter, checked on EVERY request (app/main.py auth_gate,
    via session_epoch_stale() below) — not baked into any object at boot. Bumping it here
    invalidates every session whose stamped epoch doesn't match, on their VERY NEXT
    request, against the SAME running process. Proven instant, not restart-dependent, in
    app/tests/test_session_epoch.py: two independent logged-in clients against one live
    app instance — revoking from one immediately rejects the other's next request.

    Still ALSO rotates `session_secret` (defence in depth for anything relying on the
    signer directly, and hardens the NEXT restart too) and preserves password/lockout
    state — unchanged from before.

    WHAT THIS DOES NOT DO, stated because a partial fix presented as complete is worse
    than no fix (Rule #1/#65 spirit): it does NOT change the password, and does NOT stop
    whoever knows the password from logging back in immediately afterward. If the
    password itself may be compromised, revoking sessions buys time, not permanent safety.
    """
    _ensure_atomic_save()
    _refuse_if_unreadable("revoke_all_sessions")
    data = _LA._load()
    data["session_epoch"] = int(data.get("session_epoch", 0)) + 1
    data["session_secret"] = _secrets.token_hex(32)
    data["session_secret_rotated_at"] = datetime.now(timezone.utc).isoformat()
    _LA._save(data)
    log.warning("Session epoch bumped to %s (instant) + signing secret rotated (next "
                "restart) — every existing session, including the caller's own, is now "
                "invalid", data["session_epoch"])


def get_session_epoch() -> int:
    """Current epoch. 0 if the store is absent/fresh/unreadable — fails OPEN here
    deliberately: this is a READ used only to compare against, never itself a gate; the
    actual security boundary is session_epoch_stale() below, which fails CLOSED on any
    ambiguity. A missing epoch must not itself deny a fresh, otherwise-valid login."""
    if secrets_state() != SECRETS_OK:
        return 0
    try:
        return int(_LA._load().get("session_epoch", 0))
    except (TypeError, ValueError):
        return 0


def stamp_session_epoch(session) -> None:
    """Bless a session with the CURRENT epoch — ONLY if it has none yet.

    MUST NEVER overwrite an EXISTING epoch value, even a stale one. That is the entire
    point: a session revoked mid-life must be caught and rejected by
    session_epoch_stale() below, not silently "refreshed" to the new epoch here first.
    Same lazy-stamp shape as stamp_session_issued_at() (app/routes.py's login sets
    authed=True but doesn't itself stamp anything — this module owns that instead), for
    the identical reason: a session's first post-login request has no epoch yet, and a
    session predating this feature entirely gets blessed at whatever epoch is current now.
    """
    if "epoch" not in session:
        session["epoch"] = get_session_epoch()


def session_epoch_stale(session) -> bool:
    """True if this session was stamped at an OLDER epoch than the current one — i.e. a
    revoke_all_sessions() happened since. Fails CLOSED: a session with no epoch at all
    (should not happen if stamp_session_epoch() is called first, per app/main.py
    auth_gate's ordering — but this is the security boundary, so it does not trust that)
    is treated as stale."""
    try:
        stamped = int(session.get("epoch"))
    except (TypeError, ValueError):
        return True
    return stamped != get_session_epoch()


def logout_everywhere_now(request: Request) -> dict:
    """Everything a "Log out everywhere" ROUTE needs, in one call, so
    app/routes.py only has to call it.

    Protection: relies on the SAME auth gate every other route already has — this
    function's caller must already be inside an authenticated request, i.e. do NOT add
    this path to app/main._PUBLIC_PREFIXES. That alone stops it being a denial-of-service
    button anyone could hit: triggering it requires the passphrase, same bar as every
    other mutating route today. (CSRF is not wired here, as on the other mutating routes:
    SameSite=Lax already blocks cross-site POST forgery.)

    Clears the CALLER's own session explicitly for an immediate, clean redirect — not
    strictly required for security (their epoch is now stale too, so their very next
    request would be rejected regardless), but avoids a request that "still looks logged
    in" for one extra round-trip.

    Returns a dict so the caller decides its own response shape:
        {"ok": True, "message": "..."}   on success
        {"ok": False, "message": "..."}  if the secret store is unreadable — refuses
                                          rather than silently doing nothing
    The message is written to be shown to the owner VERBATIM — it states plainly what
    this did and did not do, so the button cannot create false comfort about the
    password itself (see revoke_all_sessions()'s docstring for why that matters).
    """
    try:
        revoke_all_sessions()
    except SecretsUnavailable:
        return {
            "ok": False,
            "message": ("Could not log out everywhere — the password store is unreadable. "
                       "Restore .app_secrets.json from a backup first."),
        }
    request.session.clear()
    return {
        "ok": True,
        "message": ("Every session is now logged out, including this one — log back in "
                   "with your passphrase. This did NOT change your password: anyone who "
                   "knows it can log back in immediately. There is no in-app way to "
                   "change the password yet — if you think it may be known to someone "
                   "else, delete .app_secrets.json on the laptop instead, which forces a "
                   "fresh password setup on the next visit to /login."),
    }


def harden_secrets_file_permissions() -> bool:
    """Best-effort: restrict .app_secrets.json to the current user only.

    `os.chmod(0o600)` in local_auth.py:44 is a NO-OP on Windows — the file inherits the
    directory ACL, which may let other local accounts read a file holding the session
    signing secret and the password hash.

    Deliberately NOT called on import: changing ACLs is an administrative act and should
    be an explicit decision, not a side effect of serving a page.
    """
    path = _secrets_path()
    if not path.exists():
        return False
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if sys.platform != "win32":
        return True
    user = os.environ.get("USERNAME", "")
    if not user:
        return False
    try:
        # Break inheritance, drop everyone else, grant the owner full control.
        subprocess.run(["icacls", str(path), "/inheritance:r"], check=True,
                       capture_output=True, timeout=30)
        subprocess.run(["icacls", str(path), "/grant:r", f"{user}:F"], check=True,
                       capture_output=True, timeout=30)
        return True
    except (subprocess.SubprocessError, OSError):
        log.warning("Could not tighten the secrets-file ACL; run icacls manually")
        return False


# ---------------------------------------------------------------------------
# Headers, session expiry and CSRF helpers (only CSRF is not wired in)
# ---------------------------------------------------------------------------

def content_security_policy(allow_inline_scripts: bool | None = None) -> str:
    """The CSP served by SecurityHeadersMiddleware.

    Everything this app loads is already local (app/tests/test_no_cdn_assets.py enforces
    that), so `default-src 'self'` costs nothing. The two clauses that earn their keep
    regardless of inline handlers are `frame-ancestors 'none'` (clickjacking) and
    `form-action 'self'` (a forged form cannot post the session anywhere else).

    `style-src` keeps 'unsafe-inline' because the vendored Tailwind Play build injects
    <style> at runtime. It does NOT need 'unsafe-eval' (verified: zero eval/new Function
    in app/static/vendor/tailwindcss-play.js).

    `script-src` keeps 'unsafe-inline' by default only because 4 templates still use
    inline handlers, three of them `onsubmit="return confirm(...)"` delete guards —
    blocking those would make the delete forms submit with NO confirmation, which is a
    net loss. Set CSP_ALLOW_INLINE_SCRIPTS=false once they move to htmx hx-confirm.
    """
    if allow_inline_scripts is None:
        allow_inline_scripts = CSP_ALLOW_INLINE_SCRIPTS
    script_src = "script-src 'self' 'unsafe-inline'" if allow_inline_scripts else "script-src 'self'"
    return "; ".join([
        "default-src 'self'",
        script_src,
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Response hardening headers. Added in app/main.py."""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", content_security_policy())
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy",
                                    "geolocation=(), microphone=(), camera=()")
        # Pages and API responses carry live rupee figures and must never be cached —
        # by the browser's disk cache, OR kept alive in Chrome's back/forward cache
        # (bfcache), which `Cache-Control: no-store` specifically opts a page out of.
        # Without this, tapping browser Back after Logout on a shared/unlocked phone
        # can show a fully-rendered, stale money page from bfcache with NO new request
        # (Rule #1/#65: never let a cache silently stand in for a live number).
        # Excluded: /static/* — those are the deliberately-cached, never-money assets
        # the service worker's own network-first strategy manages; this header would not
        # break that (HTTP cache and the SW's CacheStorage are independent mechanisms),
        # but there is no reason to disable normal HTTP caching for app.css/icons/vendor.
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response


def stamp_session_issued_at(session, now: float | None = None) -> None:
    """Record when a session was minted. Call once, at successful login."""
    session["issued_at"] = float(now if now is not None else time.time())


def session_absolute_expired(session, now: float | None = None) -> bool:
    """True when a session is older than SESSION_ABSOLUTE_HOURS, regardless of activity.

    The rolling idle timer alone makes a stolen cookie immortal: touch it once every 29
    minutes and it renews forever. This is the cap that turns that into half a day.
    Fails closed — a session with no (or a nonsense, or a future-dated) issued_at is
    treated as expired.
    """
    now = float(now if now is not None else time.time())
    try:
        issued = float(session.get("issued_at"))
    except (TypeError, ValueError):
        return True
    if issued > now + 60:  # clock skew, or a forged future stamp
        return True
    return (now - issued) > SESSION_ABSOLUTE_HOURS * 3600


def issue_csrf_token(session) -> str:
    """Per-session CSRF token, created on first use and stable thereafter."""
    token = session.get("csrf_token")
    if not token:
        token = _secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def validate_csrf(session, token) -> bool:
    """Constant-time check of a submitted CSRF token against the session's."""
    try:
        expected = session.get("csrf_token")
    except AttributeError:
        return False
    if not expected or not token:
        return False
    return hmac.compare_digest(str(expected), str(token))


async def require_csrf(request: Request) -> None:
    """FastAPI dependency for mutating routes — NOT YET WIRED anywhere.

    app/routes.py and app/templates/ (the 18 mutating POST routes and the forms that
    submit to them) do not use it yet. This is the reusable enforcement piece.
    To wire it: add `Depends(require_csrf)` to each mutating route, and a
    hidden `<input type="hidden" name="_csrf" value="{{ csrf_token }}">` to each form —
    `csrf_token` comes from calling `issue_csrf_token(request.session)` wherever the page
    that contains the form is rendered.

    DO NOT wire this as blanket middleware over every POST. Every one of the 18 routes'
    templates currently submits with NO token field — enforcing globally before those
    templates are updated would reject every real form submission with 403, including
    the owner's own live use. Route-by-route `Depends()` lets each one migrate when its
    template is ready, rather than an all-or-nothing cutover.

    Reads the submitted token from the `_csrf` form field (the path every form in this
    app already uses — plain HTML forms, no JS), falling back to an `X-CSRF-Token` header
    for any future fetch()/htmx call. Calling `request.form()` here and letting the route
    handler ALSO declare `Form(...)` parameters is safe — verified against the installed
    starlette (0.46.2) source: `Request._get_form` caches on `self._form`, so the second
    parse is a cache hit, not a second read of an already-consumed body stream.

    Raises 403 (not a redirect) on missing/invalid — this is a refused mutation, not an
    expired login; conflating the two would silently redirect a forged POST to /login
    and could be mistaken for auth working when CSRF is what actually caught it.
    """
    submitted = None
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        try:
            form = await request.form()
            submitted = form.get("_csrf")
        except Exception:
            submitted = None
        if not submitted:
            submitted = request.headers.get("x-csrf-token")
    if not validate_csrf(request.session, submitted):
        raise HTTPException(status_code=403, detail="Missing or invalid CSRF token")
