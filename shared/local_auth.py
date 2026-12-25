"""
SINGLE SOURCE OF TRUTH for the local app password — Rule #10 + #43.

Both the FastAPI app (app/security.py) AND the Streamlit dashboard read from
here, so there is ONE password and ONE secret file for the whole system.

ZERO third-party deps — Python stdlib only. Secret lives in .app_secrets.json
at the repo root (gitignored, chmod 600 best-effort).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets as _secrets
from datetime import datetime, timezone
from pathlib import Path

# shared/local_auth.py -> shared/ -> investment/  (repo root)
ROOT_DIR = Path(__file__).resolve().parent.parent
SECRETS_FILE = ROOT_DIR / ".app_secrets.json"

PBKDF2_ROUNDS = 240_000
PBKDF2_ALGO = "sha256"
SESSION_IDLE_MINUTES = 30
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 5
MIN_PASSWORD_LEN = 6


def _load() -> dict:
    if SECRETS_FILE.exists():
        try:
            return json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save(data: dict) -> None:
    SECRETS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(SECRETS_FILE, 0o600)
    except Exception:
        pass


def _hash_pw(password: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        PBKDF2_ALGO, password.encode("utf-8"), bytes.fromhex(salt_hex), PBKDF2_ROUNDS
    )
    return dk.hex()


def is_password_set() -> bool:
    s = _load()
    return bool(s.get("pw_hash") and s.get("pw_salt"))


def set_password(password: str) -> None:
    if not password or len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LEN} characters")
    salt = _secrets.token_hex(16)
    s = _load()
    s["pw_hash"] = _hash_pw(password, salt)
    s["pw_salt"] = salt
    s.setdefault("session_secret", _secrets.token_hex(32))
    s["failed_attempts"] = 0
    s["locked_until"] = None
    s["updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    _save(s)


def verify_password(password: str) -> bool:
    s = _load()
    if not s.get("pw_hash") or not s.get("pw_salt"):
        return False
    candidate = _hash_pw(password, s["pw_salt"])
    ok = hmac.compare_digest(candidate, s["pw_hash"])
    if ok:
        s["failed_attempts"] = 0
        s["locked_until"] = None
    else:
        s["failed_attempts"] = int(s.get("failed_attempts", 0)) + 1
        if s["failed_attempts"] >= MAX_FAILED_ATTEMPTS:
            s["locked_until"] = datetime.now(timezone.utc).replace(tzinfo=None).timestamp() + LOCKOUT_MINUTES * 60
    _save(s)
    return ok


def lockout_seconds_remaining() -> int:
    s = _load()
    locked_until = s.get("locked_until")
    if not locked_until:
        return 0
    return max(0, int(float(locked_until) - datetime.now(timezone.utc).replace(tzinfo=None).timestamp()))


def get_session_secret() -> str:
    env = os.environ.get("APP_SESSION_SECRET")
    if env:
        return env
    s = _load()
    sec = s.get("session_secret")
    if not sec:
        sec = _secrets.token_hex(32)
        s["session_secret"] = sec
        _save(s)
    return sec
