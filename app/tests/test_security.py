"""
Security unit tests — shared.local_auth (Rule #10 + #43).

Pure-function tests on a TEMP secret file so they never touch the real
.app_secrets.json. No server, no network.

Run:
    pytest app/tests/test_security.py -q
"""
import importlib

import pytest


@pytest.fixture()
def auth(tmp_path, monkeypatch):
    """Fresh local_auth module pointed at a throwaway secrets file."""
    from shared import local_auth as LA
    importlib.reload(LA)
    monkeypatch.setattr(LA, "SECRETS_FILE", tmp_path / ".app_secrets.json")
    monkeypatch.setattr(LA, "LOCKOUT_MINUTES", 1)
    return LA


def test_no_password_initially(auth):
    assert auth.is_password_set() is False
    assert auth.verify_password("anything") is False


def test_set_and_verify(auth):
    auth.set_password("hunter2pass")
    assert auth.is_password_set() is True
    assert auth.verify_password("hunter2pass") is True
    assert auth.verify_password("wrong") is False


def test_password_min_length(auth):
    with pytest.raises(ValueError):
        auth.set_password("abc")  # < MIN_PASSWORD_LEN


def test_hash_is_not_plaintext(auth):
    auth.set_password("topsecretvalue")
    import json
    blob = json.loads(auth.SECRETS_FILE.read_text())
    assert "topsecretvalue" not in json.dumps(blob)
    assert blob["pw_hash"] != "topsecretvalue"
    assert len(blob["pw_salt"]) == 32  # 16 bytes hex


def test_lockout_after_failures(auth):
    auth.set_password("correctpass")
    for _ in range(auth.MAX_FAILED_ATTEMPTS):
        auth.verify_password("nope")
    assert auth.lockout_seconds_remaining() > 0


def test_session_secret_persists(auth):
    s1 = auth.get_session_secret()
    s2 = auth.get_session_secret()
    assert s1 == s2 and len(s1) == 64  # 32 bytes hex
