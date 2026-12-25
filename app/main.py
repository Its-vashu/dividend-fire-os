"""
FastAPI entry point of the Dividend FIRE Operating System.

Run locally:
    pip install -r requirements-web.txt
    python -m uvicorn app.main:app --reload

Production:
    uvicorn app.main:app --host 0.0.0.0 --port $PORT

The daily engines run in the cloud cron (.github/workflows/autonomous_daily.yml) — this app
READS the committed artifacts + provides the dashboard. The in-process scheduler is a local
dev mirror, default OFF (SCHEDULER_ENABLED=false); the cloud cron is the single runner.
"""
from __future__ import annotations
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import (
    STATIC_DIR, SENTRY_DSN, ENVIRONMENT, AUTH_ENABLED, SESSION_IDLE_MINUTES,
    SCHEDULER_ENABLED, ALLOWED_HOSTS, COOKIE_SECURE,
)
from app.db import init_db
from app.routes import router
from app.scheduler import start_scheduler, stop_scheduler
from app.security import (
    get_session_secret, SecurityHeadersMiddleware,
    session_absolute_expired, stamp_session_issued_at,
    session_epoch_stale, stamp_session_epoch,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("app.main")

# Sentry (optional)
if SENTRY_DSN:
    import sentry_sdk
    sentry_sdk.init(dsn=SENTRY_DSN, environment=ENVIRONMENT, traces_sample_rate=0.1)
    log.info("Sentry initialized")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        from shared import engine_registry as _reg
        n_eng, n_core = len(_reg.all_engines()), len(_reg.core_ids())
    except Exception:  # pragma: no cover - never block boot on a registry import
        n_eng = n_core = "?"
    log.info("Starting Dividend FIRE Operating System V2.0 (env=%s) — %s engines registered (%s core); "
             "runner=cloud cron; local scheduler=%s; auth=%s",
             ENVIRONMENT, n_eng, n_core,
             "ON" if SCHEDULER_ENABLED else "off(default)",
             "ON" if AUTH_ENABLED else "off")
    try:
        init_db()
    except Exception:  # a locked/read-only DB must not kill the dashboard — artifact pages still serve
        log.exception("init_db failed — DB-backed pages (alerts/health/signals) degraded; artifact pages OK")
    try:
        start_scheduler()
    except Exception:  # the scheduler is optional (cloud cron is the runner) — never block boot
        log.exception("start_scheduler failed — continuing without the local scheduler")
    yield
    log.info("Shutting down Dividend FIRE Operating System")
    stop_scheduler()


app = FastAPI(
    title="Dividend FIRE Operating System",
    description="Tracks the dividends of your Indian stocks on your own computer. It answers ten "
                "standing questions about your own numbers and names the source of each answer. "
                "Not investment advice; it places no orders.",
    version="2.0.0",
    lifespan=lifespan,
)

# Paths reachable WITHOUT a login (everything else is locked).
_PUBLIC_PREFIXES = ("/login", "/logout", "/static", "/ping", "/favicon")


# IMPORTANT ordering: middleware added LATER runs OUTER (first). The session
# cookie must be parsed before auth_gate reads request.session, so auth_gate is
# added FIRST (inner) and SessionMiddleware LAST (outer). Getting this backwards
# raises "SessionMiddleware must be installed" -> HTTP 500.
@app.middleware("http")
async def auth_gate(request: Request, call_next):
    """
    Lock the whole app behind the session login (Rule #10 + #43).

    - Unauthenticated HTML request  -> redirect to /login
    - Unauthenticated /api/* request -> 401 JSON
    - Authenticated request          -> refresh idle timer, continue
    - Session past the ABSOLUTE cap  -> treated exactly like unauthenticated (below)
    - Session from a REVOKED epoch   -> treated exactly like unauthenticated (below)

    ABSOLUTE SESSION CAP (28-Aug-2026): without this, a session touched once every
    <30 min is IMMORTAL — a lost/stolen phone's cookie stays valid forever. Rolling
    idle expiry alone cannot fix that; this caps total session life regardless of
    activity (app.config.SESSION_ABSOLUTE_HOURS, default 12h).

    SESSION EPOCH (29-Aug-2026): the actual "log out everywhere" mechanism. Checked
    HERE, per request, rather than relying on the session-signing secret — verified
    against the installed starlette source that SessionMiddleware's signer is fixed at
    process boot and never re-reads the secret file, so a secret rotation ALONE would
    silently do nothing to a live server until it happened to restart. The epoch check
    below is what actually makes a revoke instant, on THIS running process, no restart.
    """
    if not AUTH_ENABLED:
        return await call_next(request)

    path = request.url.path
    if any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        response = await call_next(request)
        # Stamp issued_at/epoch at the TRUE moment of login, not lazily on the session's
        # next request. app/routes.py's login route sets
        # `authed=True` as a side effect on `request.session` when /login succeeds — and
        # /login is itself a public prefix, so it reaches exactly this branch. Mutating
        # `request.session` here, AFTER call_next() returns but before this response is
        # sent, still lands in the outgoing cookie: verified against the installed
        # starlette source that SessionMiddleware reads scope["session"] (the same dict)
        # at http.response.start — i.e. after every inner layer, including this one, has
        # finished running.
        #
        # THIS FIXES A REAL RACE that a lazy-stamp-on-next-request design had: if
        # revoke_all_sessions() bumped the epoch in the gap between login succeeding and
        # the browser's SECOND request, a lazy stamp on that second request would read
        # the ALREADY-BUMPED epoch and "bless" the session as current — silently
        # surviving a revoke that happened before its very first real page load.
        # Reproduced directly (two clients, revoke between login and first page load)
        # before this fix landed; app/tests/test_session_epoch.py pins it.
        sess = request.session
        if sess.get("authed") is True:
            if "issued_at" not in sess:
                stamp_session_issued_at(sess)
            if "epoch" not in sess:
                stamp_session_epoch(sess)
        return response

    sess = request.session
    now = datetime.now(timezone.utc).timestamp()
    authed = sess.get("authed") is True
    last_seen = sess.get("last_seen", 0)
    idle_ok = (now - float(last_seen)) <= SESSION_IDLE_MINUTES * 60

    if not authed or not idle_ok:
        sess.clear()
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        return RedirectResponse(url="/login", status_code=303)

    # Lazy-stamp fallback, for a session that predates this feature entirely (created
    # before issued_at/epoch tracking existed at all, so the /login-time stamp above
    # never ran for it). Not exposed to the race described above — that race is
    # specifically about the gap between login and a session's first-ever request, and a
    # session reaching this line has, by definition, already made at least one prior
    # authenticated request. Gets a fresh SESSION_ABSOLUTE_HOURS window and blessed at
    # whatever epoch is current now, rather than being logged out the instant this
    # code deploys.
    if "issued_at" not in sess:
        stamp_session_issued_at(sess, now=now)
    if "epoch" not in sess:
        stamp_session_epoch(sess)

    if session_absolute_expired(sess, now=now) or session_epoch_stale(sess):
        sess.clear()
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        return RedirectResponse(url="/login", status_code=303)

    sess["last_seen"] = now
    return await call_next(request)


# --- Session cookie (signed with the local secret) — added LAST so it is OUTERMOST ---
try:
    _SESSION_SECRET = get_session_secret()
except Exception:  # read-only FS on first boot etc. — an ephemeral secret keeps the app up
    import secrets as _secrets
    log.exception("session secret init failed — using an ephemeral secret (logins reset on restart)")
    _SESSION_SECRET = _secrets.token_hex(32)

app.add_middleware(
    SessionMiddleware,
    secret_key=_SESSION_SECRET,
    session_cookie="invai_session",
    max_age=SESSION_IDLE_MINUTES * 60,
    same_site="lax",
    # COOKIE_SECURE (app/config.py) defaults False — unchanged behaviour today, since
    # this app serves plain HTTP. Flip via env once TLS terminates in front of it (e.g.
    # `tailscale cert`); until then Secure=True would make the browser silently DROP the
    # cookie over http, which would look like login "not working" rather than an error.
    https_only=COOKIE_SECURE,
)

# --- Host validation — the DNS-rebinding defence. Added AFTER SessionMiddleware so it
# is MORE outer (runs first): a request with an untrusted Host is rejected before any
# session-cookie parsing happens at all. See app/config.ALLOWED_HOSTS — the default is
# loopback-only (127.0.0.1/localhost); reaching this app over a LAN IP or a Tailscale
# name requires ALLOWED_HOSTS to list it explicitly, or every such request gets
# "400 Invalid host header" the moment this deploys. Verified against the installed
# starlette (0.46.2) source: Host is compared with the PORT already stripped, so
# "127.0.0.1:8001" correctly matches an ALLOWED_HOSTS entry of "127.0.0.1".
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

# --- Response hardening headers — added LAST so it is OUTERMOST, wrapping every
# response including a TrustedHost rejection or an auth_gate redirect. Includes
# Cache-Control: no-store on every non-/static/ response (28-Aug-2026 finding: money
# pages carried no caching header at all, which is what lets Chrome's back/forward
# cache keep a rendered page alive after logout). See app/security.py for the full CSP.
app.add_middleware(SecurityHeadersMiddleware)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(router)


if __name__ == "__main__":
    # `python -m app.main` -> bind the SAFE localhost default (app.config.HOST = 127.0.0.1),
    # so the documented localhost-only run actually happens for a single-machine session.
    # The launcher (scripts/RUN_DASHBOARD.bat) and Docker still bind 0.0.0.0 EXPLICITLY for
    # mobile access behind the auth gate — this entry point is the private default, not a
    # replacement for them. Set HOST=0.0.0.0 to opt into LAN access here too.
    import uvicorn
    from app.config import HOST, PORT
    uvicorn.run(app, host=HOST, port=PORT)
