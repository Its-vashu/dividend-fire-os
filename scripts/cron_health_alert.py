"""
cron_health_alert.py — the FAIL-LOUD gate + notifier for the autonomous cron (Backlog Item #1).

It reads the SOURCE OF TRUTH — outputs/reports/system_health.json (written by
engines/analysis/system_health.py, which the dashboard /selfcheck also renders) — and:
  * exits 1 (fails the GitHub job -> red badge + GitHub's native failure email) if ANY
    CORE engine is FAILED or STALE, OR if the health artifact itself is missing;
  * sends ONE consolidated Telegram message as a NOTIFICATION ON TOP (best-effort).

Per the agreed architecture: notifications are NEVER the source of truth. This script makes
no health judgement of its own — it only relays what the committed artifact already says.
If Telegram is muted/down, the gate (exit code + dashboard) is unaffected.
"""
from __future__ import annotations

import os
import sys
import json

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HEALTH = os.environ.get("SYSTEM_HEALTH_FILE") or os.path.join(_ROOT, "outputs", "reports", "system_health.json")


def _stdlib_telegram(title: str, body: str) -> None:
    """Zero-dependency Telegram POST (stdlib urllib only), creds from the env the cron already
    sets. Used only when app.telegram can't be imported in the lean cron env."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        sys.stderr.write("(telegram stdlib relay skipped: no creds in env)\n")
        return
    import urllib.request as _u
    payload = json.dumps({"chat_id": chat, "text": f"\U0001F6A8 {title}\n\n{body}"}).encode("utf-8")
    req = _u.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                     data=payload, headers={"Content-Type": "application/json"})
    _u.urlopen(req, timeout=15)  # noqa: S310 -- fixed Telegram API host


def _try_telegram(title: str, body: str) -> None:
    """Best-effort relay of the SOT. Any failure here must NOT change the gate.

    Primary path = app.telegram.send_alert (respects notify_gate + logs to the alerts DB) when the
    web-tier deps are present (dashboard/local). The lean cron env installs only requirements.txt
    (no httpx), so app.telegram raised ModuleNotFoundError and the RED alert NEVER reached Telegram
    — the failed run only ever surfaced via GitHub's failure email. On an ImportError we fall back
    to a self-contained stdlib POST so the alert actually lands. A non-import error means send_alert
    DID run (e.g. notify_gate deliberately muted it) — we respect that and do NOT re-send.
    (Fixed 27-Jul-2026.)
    """
    try:
        sys.path.insert(0, _ROOT)
        from app.telegram import send_alert  # respects notify_gate; cron sets NOTIFY_FORCE=1
        send_alert("RED", title, body)
        return
    except ImportError as e:
        sys.stderr.write(f"(app.telegram unavailable: {e}; using stdlib relay)\n")
    except Exception as e:  # noqa: BLE001 -- send_alert ran (e.g. notify_gate mute): respect it
        sys.stderr.write(f"(telegram relay skipped: {e})\n")
        return
    try:
        _stdlib_telegram(title, body)
    except Exception as e:  # noqa: BLE001 -- best-effort: never touch the gate
        sys.stderr.write(f"(telegram stdlib relay skipped: {e})\n")


def main() -> int:
    if not os.path.exists(HEALTH):
        # The health artifact itself is missing -> the run is broken. Fail loudly.
        msg = "system_health.json missing — the daily run did not produce a health artifact."
        sys.stderr.write("::error::" + msg + "\n")
        _try_telegram("Autonomous cron: NO HEALTH ARTIFACT", msg)
        return 1

    try:
        with open(HEALTH, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001
        msg = f"system_health.json unreadable ({e}) — treating as a failed run."
        sys.stderr.write("::error::" + msg + "\n")
        _try_telegram("Autonomous cron: HEALTH ARTIFACT CORRUPT", msg)
        return 1

    detail = (data.get("artifacts") or {}).get("detail") or []
    # CORE engines in a FAILED/STALE state are the only thing that pages (criticality + state
    # both come straight from the artifact — no logic re-derived here).
    bad = [a for a in detail
           if a.get("criticality") == "core" and a.get("status") in ("FAILED", "STALE")]

    if not bad:
        print(f"Run-health OK — verdict {data.get('verdict')} {data.get('health_score')}/100; "
              "no CORE engine FAILED/STALE.")
        return 0

    lines = []
    for a in bad:
        run = a.get("run") or {}
        why = run.get("exception") or (f"{a.get('age_days')}d old (warn {a.get('warn_days')}d)")
        lines.append(f"- {a.get('label', a.get('id'))}: {a.get('status')} ({why})")
    body = ("CORE engines down in today's autonomous run "
            f"(verdict {data.get('verdict')} {data.get('health_score')}/100):\n"
            + "\n".join(lines)
            + "\n\nDashboard /selfcheck has the full picture. Acting on stale data risk — check it.")
    title = f"Autonomous cron: {len(bad)} CORE engine(s) FAILED/STALE"

    sys.stderr.write("::error::" + title + "\n")
    for ln in lines:
        sys.stderr.write(ln + "\n")
    _try_telegram(title, body)
    return 1  # fail the job regardless of whether Telegram delivered


if __name__ == "__main__":
    sys.exit(main())
