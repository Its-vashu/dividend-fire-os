"""
NEWS GUARD: warns about serious bad news on stocks you track.

Goal (Rule #60): show sudden bad news before the price reaches your stop.

A normal stop-loss is reactive: by the time price reaches the stop, a bad-news
gap may have already blown through it. This engine is PROACTIVE — for every
ACTIVE position it scans the latest news and, if a catastrophic catalyst
(fraud / SEBI probe / raid / bankruptcy / downgrade ...) or strong-negative
sentiment appears, it sends a RED Telegram alert with the headlines. The codes below
(EXIT_NOW, BOOK_PROFIT, ...) are internal; the alert shows plain words.

LAYERING (Clean Architecture): this is APPLICATION logic. It orchestrates
domain utilities and never the other way round:
  - positions : app.db Signal(status=ACTIVE)  +  legacy json fallback
  - news      : engines.data.news_catalyst_module.calculate_news_score (reused)
  - price     : yfinance live (Rule #1 — never from memory)
  - delivery  : app.telegram.send_alert (canonical, DB-logged)

Paper-only system (Rule #57): this engine only ALERTS. It never places orders.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Optional

from app.config import ROOT_DIR
# NOTE: app.telegram (httpx) AND app.db (sqlalchemy) are imported LAZILY (see _alert()
# and load_positions()) — the cloud engine env (requirements.txt) has NEITHER, and this
# module must import cleanly there. The alert fallback uses `requests` (which IS available).

# Existing engines live at repo root / engines.* — make them importable.
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Validated live-quote boundary (B2). Stdlib-only at import time (yfinance is lazy inside),
# so this is safe in the cloud engine env too.
from shared.live_quote import last_price as _last_price
from shared.plain_words import shown

log = logging.getLogger(__name__)

# --- Tuning ---------------------------------------------------------------
# Catastrophic catalysts count regardless of the numeric sentiment score.
CATASTROPHIC_KEYWORDS = [
    "fraud", "scam", "sebi probe", "ed raid", "raid", "investigation", "probe",
    "bankruptcy", "insolvency", "default", "delisting", "suspension", "scandal",
    "embezzle", "money laundering", "auditor resign", "arrest", "ban on",
    "lawsuit", "downgrade", "fire ceo", "ceo resign", "accounting", "shutdown",
]
STRONG_NEG_SCORE = -20      # news_catalyst sentiment ≤ this = strong negative
NEG_SCORE = -10             # ≤ this = mild negative (watch)
NEAR_STOP_PCT = 1.5         # price within this % above stop = danger zone

OUT_FILE = ROOT_DIR / "outputs" / "alerts" / "news_driven_exit_alerts.json"


# --- Helpers --------------------------------------------------------------
def _f(x) -> Optional[float]:
    try:
        v = float(x)
        return v if v else None
    except (TypeError, ValueError):
        return None


def _load_json(rel_path: str):
    p = ROOT_DIR / rel_path
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        log.exception("Failed to parse %s", rel_path)
        return None


def load_positions() -> dict[str, dict]:
    """
    Unify ACTIVE positions across REAL holdings + the DB + profit_assured signals.
    De-duped by symbol (first writer wins: holdings > DB > profit_assured).
    Each position: {symbol, entry, stop, target, source}.
    """
    out: dict[str, dict] = {}

    # 0) REAL broker-truth holdings FIRST: the Rule #60 "red alert
    #    before stop / catastrophic news" MUST guard what the user actually OWNS — the
    #    paper-signal sources below may not overlap the real holdings at all. entry =
    #    buy_avg, stop = the lot's GTT if set (else None -> news guard still applies).
    try:
        from shared import holdings_store as hs
        lots = hs.load_lots()
        gtt_by: dict[str, float] = {}
        for lot in lots:
            if lot.get("gtt"):
                gtt_by[hs.normalize_symbol(lot.get("symbol", ""))] = lot["gtt"]
        for h in hs.as_holdings(lots):
            sym = str(h.get("symbol", "")).upper()
            if sym and sym not in out:
                out[sym] = {"symbol": sym, "entry": h.get("avg_price"),
                            "stop": gtt_by.get(sym), "target": None, "source": "holding"}
    except Exception:
        log.exception("holdings_store position read failed")

    # 1) DB Signal table (app-native; only when the web/db stack is installed — the
    #    cloud engine env has no sqlalchemy, so import lazily + skip gracefully there).
    try:
        from app.db import SessionLocal, Signal
        db = SessionLocal()
        try:
            for s in db.query(Signal).filter(Signal.status == "ACTIVE").all():
                sym = (s.symbol or "").upper()
                if sym and sym not in out:
                    out[sym] = {
                        "symbol": sym, "entry": s.entry_price, "stop": s.stop_loss,
                        "target": s.target_price, "source": f"db:{s.engine}",
                    }
        finally:
            db.close()
    except ModuleNotFoundError:
        log.debug("DB position read skipped — sqlalchemy not in this env (holdings_store is primary)")
    except Exception:
        log.exception("DB position read failed")

    # 2) profit_assured_signals.json
    pa = _load_json("outputs/signals/profit_assured_signals.json")
    if isinstance(pa, dict):
        for s in pa.get("signals", []) or []:
            sym = str(s.get("symbol", "")).upper()
            if not sym or sym in out:
                continue
            tgt = None
            tdict = s.get("targets") or {}
            if isinstance(tdict, dict) and tdict:
                first = next(iter(tdict.values()))
                if isinstance(first, dict):
                    tgt = _f(first.get("target_high") or first.get("target_low"))
            out[sym] = {
                "symbol": sym, "entry": _f(s.get("entry_price")),
                "stop": _f(s.get("hard_stop_loss") or s.get("soft_review_below_price")),
                "target": tgt, "source": "profit_assured",
            }

    # (V1.1, 11-Jul-2026) The old source #3 `outputs/reports/live_predictions.json` was
    # REMOVED — all its producers (master_daily_engine_v2, daily_signal_system) are archived,
    # so it only resurrected month-stale positions into today's news/stop scan (a reliability
    # bug). Real holdings + profit_assured are the live sources.

    return out


def live_price(symbol: str) -> Optional[float]:
    """Live price via the validated quote boundary (Rule #1). None if unavailable.

    (B2) This used to be `float(px) if px else None` on `fast_info.last_price`. NaN is
    TRUTHY, so a NaN quote was returned as a real price and fed the near-stop comparison
    in assess() and the alert body. shared.live_quote rejects NaN/inf/<=0 and never
    substitutes a stored value — a missing quote stays missing.
    """
    return _last_price(symbol)


def news_for(symbol: str) -> dict:
    """
    Fresh news sentiment + catastrophic-keyword scan for one symbol.
    Reuses engines.data.news_catalyst_module (no 6h cache → fresh each run).
    """
    try:
        from engines.data.news_catalyst_module import calculate_news_score
        ns = calculate_news_score(symbol, None)
    except Exception:
        log.warning("news fetch failed for %s", symbol)
        return {"score": 0, "sentiment": "UNKNOWN", "titles": [], "catastrophic": []}

    titles = [n.get("title", "") for n in ns.get("recent_news", [])]
    hits = []
    for t in titles:
        tl = (t or "").lower()
        for kw in CATASTROPHIC_KEYWORDS:
            if kw in tl and kw not in hits:
                hits.append(kw)
    return {
        "score": ns.get("score", 0),
        "sentiment": ns.get("sentiment", "NEUTRAL"),
        "news_count": ns.get("news_count", 0),
        "titles": titles[:3],
        "catastrophic": hits,
    }


def assess(pos: dict, price: Optional[float], news: dict) -> dict:
    """
    PURE decision function (no I/O) — unit-testable.

    Returns {action, level, reason}:
      EXIT_NOW (RED)    — catastrophic news, OR strong-neg news while near stop / in loss
      BOOK_PROFIT (RED) — strong-neg news while the price is above the entry
      NEAR_STOP (RED)   — price already in the danger zone above stop (news-agnostic)
      WATCH (YELLOW)    — mild negative news
      HOLD (none)       — nothing actionable
    """
    stop = pos.get("stop")
    entry = pos.get("entry")
    score = news.get("score", 0)
    catastrophic = news.get("catastrophic") or []

    in_profit = price is not None and entry is not None and price > entry
    in_loss = price is not None and entry is not None and price < entry
    near_stop = (
        price is not None and stop is not None and stop > 0
        and price <= stop * (1 + NEAR_STOP_PCT / 100.0)
    )

    if catastrophic:
        return {"action": "EXIT_NOW", "level": "RED",
                "reason": f"Serious bad news in the headlines: {', '.join(catastrophic)}."}

    if score <= STRONG_NEG_SCORE:
        if near_stop or in_loss:
            return {"action": "EXIT_NOW", "level": "RED",
                    "reason": f"Strong negative news (score {score}); the price is {'close to your stop' if near_stop else 'below your entry'}."}
        if in_profit:
            return {"action": "BOOK_PROFIT", "level": "RED",
                    "reason": f"Strong negative news (score {score}); the price is above your entry."}
        return {"action": "EXIT_NOW", "level": "RED",
                "reason": f"Strong negative news (score {score})."}

    if near_stop:
        return {"action": "NEAR_STOP", "level": "RED",
                "reason": f"Price {price} is within {NEAR_STOP_PCT}% of your stop {stop}."}

    if score <= NEG_SCORE:
        return {"action": "WATCH", "level": "YELLOW",
                "reason": f"Mild negative news (score {score})."}

    return {"action": "HOLD", "level": "GREEN", "reason": "No negative catalyst."}


def _fmt_alert(pos: dict, price: Optional[float], news: dict, decision: dict) -> tuple[str, str]:
    sym = pos["symbol"]
    ts = datetime.now(timezone.utc).astimezone().strftime("%d-%b-%Y %H:%M IST")
    title = f"{shown(decision['action'])}: {sym}"
    lines = [
        decision["reason"], "",
        f"Symbol : {sym} ({pos.get('source')})",
        f"Price  : {price if price is not None else 'n/a'}  (live, {ts})",
        f"Entry  : {pos.get('entry')}   Stop: {pos.get('stop')}   Target: {pos.get('target')}",
        f"News   : score {news.get('score')} ({news.get('sentiment')}), {news.get('news_count')} items",
    ]
    if news.get("titles"):
        lines.append("Headlines:")
        lines += [f"  • {t[:110]}" for t in news["titles"]]
    lines += ["", "Read the headlines yourself; keyword checks make mistakes. Not advice, no orders."]
    return title, "\n".join(lines)


def _alert(level: str, title: str, body: str) -> None:
    """Deliver an alert robustly across BOTH environments:
      - laptop/web: app.telegram.send_alert (canonical, DB-logged)  [needs httpx + sqlalchemy]
      - cloud engine env: a lightweight `requests` Telegram send     [no httpx/db there]
    Both respect the notify gate (Rule #57). A delivery glitch must never crash the scan."""
    try:
        from app.telegram import send_alert as _canonical
        _canonical(level, title, body)
        return
    except ImportError:
        pass  # cloud engine env (no httpx/sqlalchemy) -> requests fallback below
    except Exception:
        log.exception("canonical send_alert failed; trying requests fallback")
    try:
        from shared.notify_gate import notifications_enabled
    except Exception:
        def notifications_enabled():  # fail-safe = muted
            return False
    if not notifications_enabled():
        log.info("news alert MUTED (gate off): %s %s", level, title)
        return
    import os
    try:
        import requests
    except Exception:
        log.warning("news alert: requests unavailable")
        return
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.warning("news alert: telegram creds missing in env")
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": f"{level}: {title}\n{body}",
                  "disable_web_page_preview": True},
            timeout=15,
        ).raise_for_status()
    except Exception:
        log.exception("news alert requests fallback failed")


def run() -> dict:
    """
    Entry point (called by scheduler / routes / app.engines).
    Scans every ACTIVE position, fires RED/YELLOW alerts, writes a JSON log.
    """
    started = datetime.now(timezone.utc)
    positions = load_positions()
    results = []
    alerts_sent = 0

    for sym, pos in positions.items():
        price = live_price(sym)
        news = news_for(sym)
        decision = assess(pos, price, news)
        row = {
            "symbol": sym, "price": price, "decision": decision,
            "news_score": news.get("score"), "sentiment": news.get("sentiment"),
            "catastrophic": news.get("catastrophic"),
            "entry": pos.get("entry"), "stop": pos.get("stop"),
            "source": pos.get("source"),
        }
        results.append(row)

        if decision["level"] in ("RED", "YELLOW"):
            title, body = _fmt_alert(pos, price, news, decision)
            try:
                _alert(decision["level"], title, body)
                alerts_sent += 1
            except Exception:
                log.exception("Alert send failed for %s", sym)

    summary = {
        "ran_at": started.isoformat(),
        "positions_scanned": len(positions),
        "alerts_sent": alerts_sent,
        "actions": {r["symbol"]: r["decision"]["action"] for r in results},
        "results": results,
    }
    try:
        OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        OUT_FILE.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    except Exception:
        log.exception("Failed to write %s", OUT_FILE)

    log.info("news_exit: scanned=%d alerts=%d", len(positions), alerts_sent)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run(), indent=2, default=str))
