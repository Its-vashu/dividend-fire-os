"""
Telegram outbound client — reuses existing bot token per Rule #36.
Every send is logged to the alerts table.
"""
from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional

import httpx

from app.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
from app.db import Alert, SessionLocal

try:
    from shared.notify_gate import notifications_enabled, log_muted
except Exception:  # pragma: no cover - fail-safe = muted
    def notifications_enabled() -> bool:
        return False

    def log_muted(channel, title, body):  # noqa: ANN001
        return None

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"


def send_alert(
    level: str,
    title: str,
    body: str,
    deep_link: Optional[str] = None,
) -> bool:
    """
    Send a Telegram alert and log it.

    Args:
        level: GREEN / YELLOW / RED / CELEBRATION
        title: Short headline
        body: Full message (truncated to 3800 chars for Telegram)
        deep_link: Optional URL appended at end (e.g. dashboard signal page)

    Returns:
        True if Telegram accepted the message, False otherwise.
    """
    emoji = {
        "GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴", "CELEBRATION": "🎉",
    }.get(level.upper(), "ℹ️")

    msg_parts = [f"{emoji} *{title}*", "", body]
    if deep_link:
        msg_parts += ["", f"🔗 {deep_link}"]
    msg = "\n".join(msg_parts)[:3800]

    delivered = False
    err: Optional[str] = None

    # MASTER MUTE GATE (Rule #57 paper phase): suppress all sends until the user
    # flips notifications on. Still DB-logged + mute-logged so nothing is lost.
    if not notifications_enabled():
        err = "MUTED (paper phase — notify_gate off)"
        log_muted("app", title, body)
        log.info("Telegram MUTED: %s", title)
    elif not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        err = "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"
        log.warning("Telegram skipped: %s", err)
    else:
        try:
            r = httpx.post(
                f"{API_BASE}/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": msg,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True,
                },
                timeout=15.0,
            )
            r.raise_for_status()
            delivered = True
        except Exception as e:  # noqa: BLE001
            err = str(e)
            log.exception("Telegram send failed")

    # Log to DB
    db = SessionLocal()
    try:
        db.add(Alert(
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            level=level.upper(),
            title=title,
            body=body,
            delivered=delivered,
            delivery_error=err,
        ))
        db.commit()
    except Exception:
        log.exception("Failed to log alert")
        db.rollback()
    finally:
        db.close()

    return delivered
