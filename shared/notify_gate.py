"""
NOTIFY GATE — single master switch for ALL outbound Telegram messages.

Notifications are MUTED by default during the paper forward-test phase (Rule #57). Nothing reaches Telegram until the system is
explicitly validated and you flip the switch.

How it works (fail-safe = MUTED):
  - Enabled ONLY if the flag file `outputs/.notify_enabled` exists and contains "1"/"on/true",
    OR env NOTIFY_FORCE=1 (for a one-off test send).
  - Absent file  -> MUTED (this is the current, intended state).
  - Every muted message is still recorded to outputs/data/notify_muted_log.jsonl so the
    dashboard / audit log shows exactly what WOULD have been sent. Nothing is lost — just not pushed.

Flip ON  (when validated):  python -m shared.notify_gate on
Flip OFF (mute again):      python -m shared.notify_gate off
Check:                      python -m shared.notify_gate status
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FLAG_FILE = os.path.join(ROOT, "outputs", ".notify_enabled")
MUTE_LOG = os.path.join(ROOT, "outputs", "data", "notify_muted_log.jsonl")


def notifications_enabled() -> bool:
    """True only if explicitly enabled. Fail-safe default = False (muted)."""
    if os.environ.get("NOTIFY_FORCE", "").strip() in ("1", "on", "true", "yes"):
        return True
    try:
        with open(FLAG_FILE, encoding="utf-8") as f:
            return f.read().strip().lower() in ("1", "on", "true", "yes")
    except Exception:
        return False


def log_muted(channel: str, title: str, body: str) -> None:
    """Record a message that was suppressed (so nothing is silently lost)."""
    try:
        os.makedirs(os.path.dirname(MUTE_LOG), exist_ok=True)
        with open(MUTE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": datetime.now().isoformat(timespec="seconds"),
                "channel": channel,
                "title": title,
                "body": (body or "")[:1000],
            }, default=str) + "\n")
    except Exception:
        pass


def set_enabled(on: bool) -> None:
    os.makedirs(os.path.dirname(FLAG_FILE), exist_ok=True)
    with open(FLAG_FILE, "w", encoding="utf-8") as f:
        f.write("1" if on else "0")


def _cli() -> None:
    arg = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
    if arg in ("on", "enable", "1"):
        set_enabled(True)
        print("Telegram notifications: ENABLED (messages will be sent).")
    elif arg in ("off", "disable", "0", "mute"):
        set_enabled(False)
        print("Telegram notifications: MUTED (paper phase — nothing sent).")
    else:
        print("Telegram notifications:", "ENABLED" if notifications_enabled() else "MUTED (default)")
        print("flag file:", FLAG_FILE, "(exists)" if os.path.exists(FLAG_FILE) else "(absent -> muted)")


if __name__ == "__main__":
    _cli()
