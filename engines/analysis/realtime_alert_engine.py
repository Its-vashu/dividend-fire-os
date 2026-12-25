"""
REALTIME ALERT ENGINE — intraday price watch on the owner's REAL positions.

Goal (Rule #60): a red alert before a stop-loss is hit, so the profit can still be booked.

WHAT IT DOES
------------
On each intraday tick of the local scheduler (:15/:45, Mon-Fri) it reads the CURRENT
position sources, takes ONE validated live price per WATCHABLE position, and emits an
alert only when the price is near a level that actually exists — a GTT trigger the owner
placed with the broker, or the stop/target the profit_assured paper engine wrote.

WHY IT WAS REPOINTED (F2, 20-Jul-2026)
--------------------------------------
It used to read `live_predictions.json` — the V8-era signal log whose producers
(master_daily_engine_v2, daily_signal_system) were archived on 11-Jul-2026 (V1.0 M1).
That file has not been written since 3-Jun-2026, yet every row in it still parsed as
"unresolved": the reader skipped only statuses WIN/LOSS/FLAT, and the backfill verifier
had written TARGET_HIT/STOP_HIT. So the engine burned ~13 network calls a day to
re-alert on a dead signal from a retired engine — the worst kind of output, because it
looks live. `app/news_exit.py` had already dropped that same source for the same reason
(V1.1); this brings the PRICE watch onto the same real sources the NEWS watch uses.

POSITION SOURCES (the only symbols that can ever produce an alert)
------------------------------------------------------------------
  1. holdings.json lots via `shared.holdings_store` — what the owner actually OWNS and
     the single source of truth for it (Rule #66/#A4). `entry` = share-weighted buy
     average; `gtt` = that symbol's GTT trigger price, when one is recorded.
  2. `outputs/signals/profit_assured_signals.json` — the live paper picks, which carry an
     engine-written stop and timeframe targets.
De-duped by symbol, holdings first (broker truth outranks a paper signal).

GTT SEMANTICS — WHY THIS IS DELIBERATELY NOT CALLED A "STOP LOSS"
------------------------------------------------------------------
The store records a GTT trigger PRICE but not its direction, and most triggers sit
ABOVE the buy average (buy 100 -> trigger 150) i.e. they are sell / profit-book GTTs,
while a few sit below it (buy 100 -> trigger 95). Calling
all of them "stop loss" would be a fabricated fact about the owner's own orders. So this
engine states only what it can verify against the live price: the trigger is above or
below the current price, and the price is within N% of it. Both sides are actionable —
the owner set that trigger, so knowing the price has reached it is the entire point.

PRICE (Rule #1 — never from memory, never fabricated)
-----------------------------------------------------
  quote     : `shared.live_quote.last_price`      (B2 — rejects NaN / inf / <= 0)
  fallback  : `shared.market_data.fetch_history`  (A2 — validated bars), last close, and
              only when that bar is not stale.
No trustworthy price => NO alert for that symbol, and the symbol is listed in
`prices_unavailable`. A missing price is never substituted by a stored or previous one.

PAPER-ONLY (Rule #57): this engine only ALERTS. It never places an order.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta

# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.canonical import meta_block
from shared.live_quote import coerce_price, last_price as _last_price
from shared.market_data import fetch_history, is_stale
from shared.paths import OUTPUTS_DIR, data_path, write_json

log = logging.getLogger(__name__)

TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID', '')

# Inputs / outputs. Module-level and overridable so tests can redirect them; neither
# call creates a directory, so importing this module has no filesystem side effects.
PROFIT_ASSURED_FILE = OUTPUTS_DIR / "signals" / "profit_assured_signals.json"
ALERTS_FILE = data_path('realtime_alerts.json')

# --- Alert thresholds -----------------------------------------------------------------
# Engine-written level sets (profit_assured): measured against the entry->stop cushion,
# where 100% = price still at entry and 0% = price at the stop.
PROFIT_BOOK_AT_PCT = 70        # >= this much of the entry->target move captured -> book
NEAR_TARGET_PCT = 90           # >= this -> target is one nudge away
NEAR_STOP_CUSHION_PCT = 20     # < this much cushion left -> RED
WARNING_CUSHION_PCT = 50       # < this much cushion left -> watch closely
# Broker GTT triggers (holdings): plain distance from the trigger price itself, because
# there is no entry->stop cushion to measure against and no recorded direction.
GTT_PROXIMITY_PCT = 1.5        # mirrors app/news_exit.NEAR_STOP_PCT

# Price fallback: a daily bar is only acceptable as "current" while it is recent. 5 days
# covers a weekend plus a couple of holidays; beyond that a bar is history, not a quote.
BAR_FALLBACK_PERIOD = "5d"
MAX_BAR_AGE_DAYS = 5

HISTORY_MAX = 300              # rolling alert log kept in the artifact


# =====================================================================================
# small pure helpers
# =====================================================================================
def _price(value):
    """A trustworthy price (finite, > 0) or None. Same rule as the B2 quote boundary."""
    return coerce_price(value)


def _load_json(path):
    """Parsed JSON from `path`, or None. A missing/corrupt file is never fatal."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("realtime_alert: could not parse %s (%s)", path, type(e).__name__)
        return None


def _first_target(targets):
    """(target_price, timeframe_key) from a profit_assured `targets` block, or (None, None).

    The FIRST timeframe's LOW target is used: it is the nearest level, and booking early
    rather than waiting for the far target is the owner's stated preference (Rule #60).
    """
    if not isinstance(targets, dict):
        return None, None
    for tf, block in targets.items():
        if not isinstance(block, dict):
            continue
        px = _price(block.get("target_low")) or _price(block.get("target_high"))
        if px is not None:
            return px, str(tf)
    return None, None


def has_level(pos: dict) -> bool:
    """True when this position carries at least one price level to measure against.

    A position with no stop, no target and no GTT can never produce an alert, so it is
    never fetched — that is what keeps the intraday network cost proportional to the
    number of levels the owner actually set, not to the size of the portfolio.
    """
    return any(pos.get(k) is not None for k in ("stop", "target", "gtt"))


# =====================================================================================
# position sources
# =====================================================================================
def load_positions() -> dict[str, dict]:
    """{SYMBOL: position} across the REAL position sources. Holdings win on a clash.

    Position shape: {symbol, entry, stop, target, target_tf, gtt, source}.
    Every field except `symbol` and `source` may be None — a level that does not exist is
    left absent rather than defaulted to a number that would read as a real level.
    """
    out: dict[str, dict] = {}

    # 1) REAL broker-truth holdings (Rule #66). entry = share-weighted buy average;
    #    gtt = the trigger the owner placed (direction unrecorded — see module docstring).
    try:
        from shared import holdings_store as hs
        lots = hs.load_lots()
        gtt_by: dict[str, float] = {}
        for lot in lots:
            g = _price(lot.get("gtt")) if isinstance(lot, dict) else None
            if g is None:
                continue
            sym = hs.normalize_symbol(str(lot.get("symbol", "")))
            if sym:
                gtt_by.setdefault(sym, g)      # first lot's trigger for that symbol
        for h in hs.as_holdings(lots):
            sym = str(h.get("symbol", "")).upper()
            if not sym:
                continue
            out[sym] = {
                "symbol": sym, "entry": _price(h.get("avg_price")),
                "stop": None, "target": None, "target_tf": None,
                "gtt": gtt_by.get(sym), "source": "holding",
            }
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        log.exception("realtime_alert: holdings_store position read failed")

    # 2) profit_assured paper picks — an engine-written stop + timeframe targets, so
    #    here the direction of each level IS unambiguous.
    pa = _load_json(PROFIT_ASSURED_FILE)
    signals = pa.get("signals") if isinstance(pa, dict) else None
    for s in signals or []:
        if not isinstance(s, dict):
            continue
        sym = str(s.get("symbol", "")).upper().strip()
        if not sym or sym in out:
            continue
        stop = _price(s.get("hard_stop_loss"))
        if stop is None:
            stop = _price(s.get("soft_review_below_price"))
        target, tf = _first_target(s.get("targets"))
        out[sym] = {
            "symbol": sym, "entry": _price(s.get("entry_price")),
            "stop": stop, "target": target, "target_tf": tf,
            "gtt": None, "source": "profit_assured",
        }

    return out


# =====================================================================================
# price
# =====================================================================================
def get_price(symbol: str):
    """(price, source) for one symbol — ('quote' | 'last_bar'), or (None, None).

    Never raises, never fabricates. Both paths go through a validated boundary: the quote
    through `shared.live_quote` (NaN/inf/<=0 rejected) and the bar through
    `shared.market_data.fetch_history` (rows non-finite or non-positive are dropped, never
    filled). A stale last bar is refused outright rather than presented as "current".
    """
    px = _last_price(symbol)
    if px is not None:
        return px, "quote"

    hist = fetch_history(symbol, period=BAR_FALLBACK_PERIOD,
                         required=("Close",), min_rows=1)
    if hist is None:
        return None, None
    if is_stale(hist, MAX_BAR_AGE_DAYS):
        log.warning("realtime_alert: %s last bar older than %d days - no price used",
                    symbol, MAX_BAR_AGE_DAYS)
        return None, None
    try:
        close = coerce_price(hist["Close"].iloc[-1])
    except (KeyError, IndexError, TypeError, ValueError):
        return None, None
    return (close, "last_bar") if close is not None else (None, None)


def get_live_price(symbol: str):
    """Back-compat thin wrapper: the price only, or None."""
    return get_price(symbol)[0]


def check_news_for_stock(symbol: str) -> list[dict]:
    """Headlines from the last 24h with a crude sentiment tag. [] on any failure.

    Only called to ENRICH an alert that already fired, so it costs nothing on a quiet run.
    """
    try:
        import yfinance as yf
        news = yf.Ticker(f"{symbol}.NS").news or []
    except (ImportError, OSError, ValueError, TypeError, KeyError) as e:
        log.warning("realtime_alert: news fetch failed for %s (%s)", symbol, type(e).__name__)
        return []

    negative_words = ['fall', 'drop', 'plunge', 'loss', 'fraud', 'probe', 'penalty',
                      'investigation', 'crash', 'miss', 'cut', 'downgrade', 'concern']
    positive_words = ['beat', 'surge', 'rally', 'profit', 'gain', 'win', 'order',
                      'expansion', 'upgrade', 'breakthrough', 'dividend', 'bonus']
    cutoff = datetime.now() - timedelta(hours=24)
    recent: list[dict] = []
    for n in (news or [])[:5]:
        if not isinstance(n, dict):
            continue
        title = n.get('content', {}).get('title', n.get('title', '')) \
            if isinstance(n.get('content'), dict) else n.get('title', '')
        pub_time = n.get('providerPublishTime', 0)
        if not pub_time:
            continue
        try:
            pub_dt = datetime.fromtimestamp(float(pub_time))
        except (TypeError, ValueError, OSError, OverflowError):
            continue
        if pub_dt <= cutoff:
            continue
        tl = (title or "").lower()
        sentiment = ('NEGATIVE' if any(w in tl for w in negative_words)
                     else 'POSITIVE' if any(w in tl for w in positive_words)
                     else 'NEUTRAL')
        recent.append({'title': (title or "")[:100], 'sentiment': sentiment,
                       'time': pub_dt.strftime('%H:%M')})
    return recent


# =====================================================================================
# decision (PURE — no I/O, fully unit-testable offline)
# =====================================================================================
def calculate_progress(entry, current, target, stop):
    """PURE. (progress_pct, cushion_pct, status) for an engine-written level set.

    progress_pct : % of the entry->target move captured. Below entry it is expressed as a
                   NEGATIVE % of the entry->stop cushion consumed.
    cushion_pct  : % of the entry->stop cushion still intact (100 = at entry, 0 = at stop).

    Either metric is None when the inputs given cannot support it (no entry, no stop, an
    inverted level set). None is returned rather than 0 on purpose: 0 would read as a real
    measurement — "no cushion left" — and would fire a RED alert out of thin air.
    """
    cur = _price(current)
    entry = _price(entry)
    target = _price(target)
    stop = _price(stop)

    progress = None
    if cur is not None and entry is not None:
        if target is not None and target > entry and cur >= entry:
            progress = (cur - entry) / (target - entry) * 100.0
        elif stop is not None and entry > stop and cur < entry:
            progress = (cur - entry) / (entry - stop) * 100.0

    cushion = None
    if cur is not None and entry is not None and stop is not None and entry > stop:
        cushion = (cur - stop) / (entry - stop) * 100.0

    if cur is None:
        return progress, cushion, "UNKNOWN"
    if target is not None and cur >= target:
        return progress, cushion, "TARGET_HIT"
    if stop is not None and cur <= stop:
        return progress, cushion, "STOP_HIT"
    if progress is not None and progress >= NEAR_TARGET_PCT:
        return progress, cushion, "NEAR_TARGET"
    if progress is not None and progress >= PROFIT_BOOK_AT_PCT:
        return progress, cushion, "PROFIT_BOOK_ZONE"
    if cushion is not None and cushion < NEAR_STOP_CUSHION_PCT:
        return progress, cushion, "NEAR_STOP_DANGER"
    if cushion is not None and cushion < WARNING_CUSHION_PCT:
        return progress, cushion, "WARNING"
    if progress is None and cushion is None:
        return None, None, "UNKNOWN"
    return progress, cushion, "IN_PROGRESS"


_ENGINE_LEVEL_ALERTS = {
    "STOP_HIT": ("RED", "STOP_HIT"),
    "NEAR_STOP_DANGER": ("RED", "PRE_STOP_WARNING"),
    "TARGET_HIT": ("CELEBRATION", "TARGET_HIT"),
    "NEAR_TARGET": ("GREEN", "TARGET_NEAR"),
    "PROFIT_BOOK_ZONE": ("GREEN", "PROFIT_BOOK_OPPORTUNITY"),
}


def evaluate(pos: dict, price) -> dict | None:
    """PURE. At most ONE alert for this position, or None.

    A missing/untrustworthy price returns None — an alert is never emitted about a price
    the engine does not have. Severity order is fixed so a position with several levels
    produces the single most urgent message rather than a burst.
    """
    px = _price(price)
    if px is None:
        return None

    sym = pos.get("symbol")
    entry = _price(pos.get("entry"))
    stop = _price(pos.get("stop"))
    target = _price(pos.get("target"))
    gtt = _price(pos.get("gtt"))

    # --- engine-written stop/target (profit_assured): direction is unambiguous ---------
    if stop is not None or target is not None:
        progress, cushion, status = calculate_progress(entry, px, target, stop)
        mapped = _ENGINE_LEVEL_ALERTS.get(status)
        if mapped:
            level, kind = mapped
            gain_pct = ((px / entry - 1) * 100.0) if entry is not None else None
            gain = f"{gain_pct:+.1f}%" if gain_pct is not None else "n/a (no entry price)"
            if kind == "STOP_HIT":
                msg = (f"STOP HIT: {sym} at Rs {px:.2f} is at/below the stop Rs {stop:.2f}. "
                       f"P&L vs entry: {gain}. Needs a look.")
            elif kind == "PRE_STOP_WARNING":
                msg = (f"WARNING: {sym} at Rs {px:.2f} is close to the stop Rs {stop:.2f} "
                       f"({cushion:.0f}% of the entry->stop cushion left).")
            elif kind == "TARGET_HIT":
                msg = (f"TARGET HIT: {sym} at Rs {px:.2f} reached the target Rs {target:.2f}. "
                       f"P&L vs entry: {gain}.")
            elif kind == "TARGET_NEAR":
                msg = (f"TARGET NEAR: {sym} at Rs {px:.2f} is {progress:.0f}% of the way to "
                       f"Rs {target:.2f}.")
            else:
                msg = (f"PROFIT ZONE: {sym} at Rs {px:.2f} is {progress:.0f}% of the way to "
                       f"Rs {target:.2f} (P&L vs entry {gain}).")
            return {
                "level": level, "type": kind, "symbol": sym,
                "source": pos.get("source"), "tf": pos.get("target_tf"),
                "price": round(px, 2),
                "level_name": "stop" if kind in ("STOP_HIT", "PRE_STOP_WARNING") else "target",
                "level_price": round(stop if kind in ("STOP_HIT", "PRE_STOP_WARNING")
                                     else target, 2),
                "progress_pct": round(progress, 1) if progress is not None else None,
                "stop_distance_pct": round(cushion, 1) if cushion is not None else None,
                "message": msg,
            }

    # --- broker GTT trigger (holdings): direction unrecorded, so state only the fact ---
    if gtt is not None:
        dist_pct = abs(px - gtt) / gtt * 100.0
        if dist_pct <= GTT_PROXIMITY_PCT:
            # Direction is stated from the live price, never guessed. At exact equality
            # the side is genuinely undetermined, so say so and treat it as urgent.
            if gtt < px:
                side, level = "below", "RED"
            elif gtt > px:
                side, level = "above", "GREEN"
            else:
                side, level = "exactly at", "RED"
            return {
                "level": level,
                "type": "GTT_TRIGGER_NEAR",
                "symbol": sym, "source": pos.get("source"), "tf": None,
                "price": round(px, 2),
                "level_name": "gtt", "level_price": round(gtt, 2),
                "progress_pct": None, "stop_distance_pct": None,
                "message": (
                    f"GTT NEAR: {sym} at Rs {px:.2f} is {dist_pct:.2f}% from your GTT "
                    f"trigger Rs {gtt:.2f} (trigger sits {side} the price). Check the "
                    f"order in your broker app - this engine never places one."
                ),
            }

    return None


# =====================================================================================
# delivery + persistence
# =====================================================================================
def send_telegram(msg: str, priority: bool = False) -> bool:
    """Send via Telegram, honouring the single notify gate (Rule #57). False if not sent."""
    if not TOKEN or not CHAT_ID:
        return False
    try:
        from shared.notify_gate import notifications_enabled, log_muted
    except ImportError:
        log.error("realtime_alert: notify gate unavailable - staying MUTED (fail-safe)")
        return False
    if not notifications_enabled():
        log_muted("realtime_alert_engine", "intraday alert", msg)
        return False
    try:
        import requests
    except ImportError:
        log.warning("realtime_alert: requests unavailable - alert not delivered")
        return False
    if priority:
        msg = "[ALERT] " + msg
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={'chat_id': CHAT_ID, 'text': msg[:3800]}, timeout=15)
        return True
    except (requests.RequestException, OSError) as e:
        log.warning("realtime_alert: telegram send failed (%s)", type(e).__name__)
        return False


def send_alert_summary(alerts: list[dict]) -> None:
    """One consolidated message per run. Silent when there is nothing to say."""
    if not alerts:
        return
    red = [a for a in alerts if a.get('level') == 'RED']
    green = [a for a in alerts if a.get('level') in ('GREEN', 'CELEBRATION')]

    msg = f"REALTIME ALERT [{datetime.now().strftime('%H:%M')}]\n" + "=" * 30 + "\n\n"
    for title, group in (("RED ALERTS (action needed)", red),
                         ("PROFIT OPPORTUNITIES", green)):
        if not group:
            continue
        msg += f"{title}:\n"
        for a in group:
            tag = a.get('tf') or a.get('source') or '-'
            msg += f"\n{a.get('symbol')} ({tag}):\n  {a.get('message')}\n"
        msg += "\n"
    msg += "Alert only - verify in your broker app before acting (Rule #57)."
    send_telegram(msg, priority=bool(red))


def save_result(result: dict) -> None:
    """Persist the run snapshot, carrying a bounded rolling alert log forward.

    Schema change (F2): the artifact used to be a bare JSON LIST of the last 500 alerts.
    That could not represent a run that found nothing — `write_json([])` is rejected by the
    A1 integrity gate as "a failed or no-op run" — and with real positions "no alerts" is
    the normal case. It is now a dict whose collections may legitimately be empty, so an
    honest quiet run is writable and self-describing.
    """
    previous = _load_json(ALERTS_FILE)
    history: list = []
    if isinstance(previous, list):                       # legacy bare-list artifact
        history = [a for a in previous if isinstance(a, dict)]
    elif isinstance(previous, dict):
        history = [a for a in (previous.get("history") or []) if isinstance(a, dict)]
        history += [a for a in (previous.get("alerts") or []) if isinstance(a, dict)]
    payload = dict(result)                               # the returned summary stays lean
    payload["history"] = history[-HISTORY_MAX:]
    write_json(ALERTS_FILE, payload)


# =====================================================================================
# orchestration
# =====================================================================================
def run() -> dict:
    """Scan every WATCHABLE position, alert, persist, and return the run summary.

    Called in-process by app.engines.run_realtime_alerts, so it prints nothing.
    """
    started = datetime.now()
    positions = load_positions()
    watchable = {s: p for s, p in positions.items() if has_level(p)}

    alerts: list[dict] = []
    unpriced: list[str] = []
    rows: list[dict] = []

    for sym in sorted(watchable):
        pos = watchable[sym]
        price, price_source = get_price(sym)
        if price is None:
            unpriced.append(sym)
        alert = evaluate(pos, price)
        if alert is not None:
            news = check_news_for_stock(sym)
            negative = [n for n in news if n.get('sentiment') == 'NEGATIVE']
            if negative:
                alert['news_context'] = negative
                alert['message'] += f"\n\nNEGATIVE NEWS: {negative[0]['title']}"
            alert['timestamp'] = datetime.now().isoformat()
            alerts.append(alert)
        rows.append({
            "symbol": sym, "source": pos.get("source"),
            "price": round(price, 2) if price is not None else None,
            "price_source": price_source,
            "entry": pos.get("entry"), "stop": pos.get("stop"),
            "target": pos.get("target"), "gtt": pos.get("gtt"),
            "alerted": alert.get("type") if alert else None,
        })

    sources: dict[str, int] = {}
    for p in positions.values():
        sources[p.get("source", "?")] = sources.get(p.get("source", "?"), 0) + 1

    result = {
        "_meta": meta_block("canonical", "engines/analysis/realtime_alert_engine.py"),
        "generated": started.isoformat(timespec="seconds"),
        "positions_total": len(positions),
        "positions_watched": len(watchable),
        "position_sources": sources,
        "prices_unavailable": unpriced,
        "alerts": alerts,
        "positions": rows,
    }
    save_result(result)
    send_alert_summary(alerts)
    log.info("realtime_alert: positions=%d watched=%d alerts=%d unpriced=%d",
             len(positions), len(watchable), len(alerts), len(unpriced))
    return result


def main() -> dict:
    print("=" * 70)
    print("REALTIME ALERT ENGINE")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}")
    print("=" * 70)

    result = run()

    print(f"\nPositions: {result['positions_total']} "
          f"(watchable, i.e. carrying a stop/target/GTT: {result['positions_watched']})")
    print(f"Sources  : {result['position_sources']}")
    if result['prices_unavailable']:
        print(f"No live price (no alert emitted for these): "
              f"{', '.join(result['prices_unavailable'])}")
    print(f"\nGenerated {len(result['alerts'])} alerts")
    for a in result['alerts'][:10]:
        print(f"\n[{a['level']}] {a['symbol']} ({a.get('tf') or a.get('source')}): {a['type']}")
        print(f"   {a['message'][:120]}")
        if a.get('news_context'):
            print(f"   NEWS: {a['news_context'][0]['title'][:80]}")

    print(f"\nSaved to {ALERTS_FILE}")
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
