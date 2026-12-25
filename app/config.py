"""
App configuration — env-driven, safe defaults for local dev.
Per Rule #10 (Data Sovereignty): secrets ONLY from env, never committed.
"""
import os
from pathlib import Path

# --- Paths ---
ROOT_DIR = Path(__file__).resolve().parent.parent  # investment/ folder
APP_DIR = ROOT_DIR / "app"
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
DB_PATH = ROOT_DIR / "investment_ai.db"

# --- Database ---
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{DB_PATH}")

# --- Telegram (reuse existing token per Rule #36) ---
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# --- Scheduling / timezone ---
TIMEZONE = "Asia/Kolkata"  # IST always — Rule #23

# --- Observability ---
# EGRESS GATE (Rule #5: nothing leaves this laptop; Rule #10: data sovereignty).
# Sentry ships stack frames, and the frames on this app's pages hold portfolio values,
# net worth and lot-level buy prices. A DSN alone used to be enough to start streaming
# that to a vendor tied to a billing account. Now it takes TWO deliberate acts: the DSN
# *and* SENTRY_ALLOW_CLOUD=true. A DSN set by accident (copied .env, CI var, a tutorial)
# is inert. app/main.py only initialises Sentry when this resolves non-empty.
SENTRY_ALLOW_CLOUD = os.environ.get("SENTRY_ALLOW_CLOUD", "").strip().lower() in ("true", "1", "yes", "on")
SENTRY_DSN = os.environ.get("SENTRY_DSN", "") if SENTRY_ALLOW_CLOUD else ""
ENVIRONMENT = os.environ.get("ENVIRONMENT", "development")

# --- Server ---
# SECURITY (Rule #10 + #43): `python -m app.main` binds THIS host — default localhost
# ONLY, so nobody on the same WiFi/LAN can reach the dashboard at http://<laptop-ip>:PORT
# and read the portfolio. NOTE: the launcher (scripts/RUN_DASHBOARD.bat) and Docker
# deliberately bind 0.0.0.0 for mobile access BEHIND the auth gate; set HOST=0.0.0.0 to
# opt into LAN access via `python -m app.main` too.
def _int_env(name: str, default: int) -> int:
    """Parse an int env var; fall back to default on a malformed value so a typo
    (e.g. PORT=abc) can never crash boot (V1.1 startup robustness)."""
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


HOST = os.environ.get("HOST", "127.0.0.1")
# Default 8001, not 8000: many local dev servers already use 8000. This matches
# scripts/RUN_DASHBOARD.bat and the docs. Override with PORT=... if needed.
PORT = _int_env("PORT", 8001)

# --- Security / auth ---
# Idle minutes before the session auto-logs out (unattended-laptop defence).
# Real secret + password hash live in app/security.py (.app_secrets.json).
SESSION_IDLE_MINUTES = _int_env("SESSION_IDLE_MINUTES", 30)
# Set AUTH_ENABLED=false ONLY for headless CI/tests that can't log in.
# FAIL-SAFE: default is ON, and ONLY the explicit disable words below turn it off.
# A truthy-looking typo (AUTH_ENABLED=1 / yes / on) must NEVER silently disable auth
# on a LAN-reachable dashboard — it stays ON. CI's `AUTH_ENABLED=false` still works.
AUTH_ENABLED = os.environ.get("AUTH_ENABLED", "true").strip().lower() not in ("false", "0", "no", "off")


def _bool_env(name: str, default: bool) -> bool:
    """Same fail-safe shape as AUTH_ENABLED: only explicit words flip the value, so a
    typo can never silently weaken a security control."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip().lower()
    if raw in ("false", "0", "no", "off"):
        return False
    if raw in ("true", "1", "yes", "on"):
        return True
    return default


# Minimum length for a NEWLY set password. Raised 6 -> 12:
# 240,000 PBKDF2 rounds are wasted on a 6-character password, and the phone is about to
# reach this app. NOTE this governs set_password() only — an EXISTING short password
# keeps working until it is changed, so raising this does not lock the owner out. It
# also does not strengthen what is already stored: set a new passphrase.
MIN_PASSWORD_LEN = _int_env("APP_MIN_PASSWORD_LEN", 12)

# Hard ceiling on a session's total life, independent of the rolling idle timer.
# Without it a stolen cookie touched once every 29 minutes never expires — which is
# exactly the phone-theft case. 12h means a stolen cookie dies the same day.
SESSION_ABSOLUTE_HOURS = _int_env("SESSION_ABSOLUTE_HOURS", 12)

# Host allow-list for TrustedHostMiddleware — the DNS-rebinding defence.
# Without Host validation, any page the owner visits can re-resolve its own hostname to
# the laptop's LAN IP and become SAME-ORIGIN with this dashboard, at which point
# SameSite=Lax (the only CSRF control on the mutating POST routes) stops helping.
#
# Default: loopback only (127.0.0.1 / localhost — matches an ADB reverse-tunnel phone,
# whose Host header IS "127.0.0.1:PORT" as far as this server sees it). Wiring this with
# ONLY the default WILL reject a phone or laptop reaching the app over its LAN IP
# (e.g. 192.168.1.x) with "400 Invalid host header" — that is not a corner case, it is
# the other access path this repo already uses. Before restarting the live server with
# this middleware active, set the env var to include whatever is actually in use:
#   ALLOWED_HOSTS=127.0.0.1,localhost,192.168.1.50,laptop.tailXXXX.ts.net
# A bare "*" is never a sane value here and defeats the whole control.
#
# NOTE an IPv6 loopback entry ("[::1]") was removed from this default 28-Aug-2026: it can
# never match. Verified against the installed starlette (0.46.2) TrustedHostMiddleware
# source — it compares `headers.get("host", "").split(":")[0]`, which for a bracketed
# IPv6 literal like "[::1]:8001" yields "[", not "[::1]". No practical loss: this app's
# access paths (LAN IP, Tailscale MagicDNS, ADB tunnel) are all IPv4/hostname, never a
# literal IPv6 address.
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if h.strip()
]

# Send the session cookie only over HTTPS. Stays False for plain-HTTP localhost; flip to
# true once TLS terminates in front of the app (e.g. `tailscale cert` + https). Until
# then a passive listener on a shared-PSK WiFi recovers the cookie AND the plaintext
# password from POST /login.
COOKIE_SECURE = _bool_env("COOKIE_SECURE", False)

# CSRF tokens on the mutating POST routes. Defence in depth behind TrustedHost.
CSRF_ENABLED = _bool_env("CSRF_ENABLED", True)

# Content-Security-Policy compatibility. app/templates has 4 inline event handlers
# (portfolio.html:79, tranches.html:59, verify.html:36, watchlist.html:72) — three are
# `onsubmit="return confirm(...)"` delete guards. Under a strict script-src those stop
# running and the delete forms submit with NO confirmation, which is worse than the CSP
# is good. So this defaults True. Flip to false AFTER those move to htmx hx-confirm.
CSP_ALLOW_INLINE_SCRIPTS = _bool_env("CSP_ALLOW_INLINE_SCRIPTS", True)

# Optional relocation of .app_secrets.json. It lives at the repo root by default. If you
# keep the repo in a cloud-synced folder (OneDrive, Dropbox, iCloud), the session signing
# secret and the password hash get synced too. Point this at a non-synced path, e.g.
#   APP_SECRETS_FILE=%LOCALAPPDATA%\investment\.app_secrets.json
# Empty (default) = unchanged, so setting nothing changes nothing. Moving the file means
# the existing password/session secret are left behind: the next login is a fresh setup.
SECRETS_FILE_OVERRIDE = os.path.expandvars(os.environ.get("APP_SECRETS_FILE", "").strip())

# --- Feature flags ---
# Single-runner rule (docs/ARCHITECTURE.md "one stack per job"): the cloud
# autonomous_daily.yml is the production runner; set SCHEDULER_ENABLED=true
# explicitly to run engines locally. Default false so launching the laptop
# dashboard never double-runs engines the cloud already runs.
SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "false").lower() == "true"
# Set by scripts/demo.py. Every page then says that the numbers are made up.
DEMO_MODE = _bool_env("DEMO_MODE", False)
AUTO_EXECUTE_TRADES = False  # ALWAYS False per Rule #57 (paper trade only)
