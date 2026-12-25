"""No Telegram message goes out until the signals are validated. Muted is the safe default."""
import importlib
import os


def test_muted_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("NOTIFY_FORCE", raising=False)
    import shared.notify_gate as ng
    importlib.reload(ng)
    # Point the flag file somewhere that does not exist -> must be muted.
    monkeypatch.setattr(ng, "FLAG_FILE", str(tmp_path / "absent_flag"))
    assert ng.notifications_enabled() is False


def test_force_env_enables(monkeypatch):
    monkeypatch.setenv("NOTIFY_FORCE", "1")
    import shared.notify_gate as ng
    importlib.reload(ng)
    assert ng.notifications_enabled() is True
    monkeypatch.delenv("NOTIFY_FORCE", raising=False)


def test_flag_file_on(monkeypatch, tmp_path):
    monkeypatch.delenv("NOTIFY_FORCE", raising=False)
    import shared.notify_gate as ng
    importlib.reload(ng)
    flag = tmp_path / "flag"
    flag.write_text("1")
    monkeypatch.setattr(ng, "FLAG_FILE", str(flag))
    assert ng.notifications_enabled() is True
    flag.write_text("0")
    assert ng.notifications_enabled() is False


def test_send_alert_muted_returns_false(monkeypatch):
    """With no flag + no NOTIFY_FORCE, app.telegram.send_alert must NOT deliver."""
    monkeypatch.delenv("NOTIFY_FORCE", raising=False)
    from app.telegram import send_alert
    assert send_alert("RED", "test", "should be muted") is False
