"""
MARKET INTELLIGENCE ENGINE — collect + normalize PUBLIC information, then explain
how it may be RELEVANT to my holdings / watchlist / sectors / dividend income /
Opportunity Fund.

NOT a prediction engine. It NEVER claims direction or future price (Rule #65) and
NEVER emits BUY/SELL (Rule #57). It is the awareness layer: which public news
matters for which stock in the portfolio.

REUSE, never duplicate (the collectors read EXISTING engines' output):
  * engines.data.event_radar          -> earnings / ex-div / board / corp-action /
                                          FNO expiry / RBI / Fed / index rebalance
  * engines.analysis.dividend_safety   -> dividend-cut radar (capital preservation)
  * engines.data.news_catalyst_module  -> material per-holding news (sentiment label)
  * engines.data.fii_dii_module        -> market FII/DII flow (factual, no direction)
  * engines.intelligence.portfolio_impact / sector_intelligence (PURE mappers)
  * shared.honesty_guard               -> direction-claim firewall

News quality: source allow-list, dedupe identical stories, ignore social/anonymous/
rumour, flag uncertain. Output is typed `derived` (Rule #67) and reads broker-truth
holdings (Rule #66). The collectors + normalizer + brief assembler are PURE
(unit-tested offline); build() is the thin network/I/O shell.
"""
from __future__ import annotations

import os
import sys
import re
import json
import logging
from datetime import datetime

log = logging.getLogger(__name__)

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.honesty_guard import assert_no_direction_claims, DirectionClaimError

from engines.intelligence import portfolio_impact as pi
from engines.intelligence import sector_intelligence as si

OUTPUT_FILE = str(output_path("market_intelligence.json", "reports"))

# News-quality: any source string containing one of these is rumour/social -> dropped.
BANNED_SOURCE_TERMS = (
    "twitter", "x.com", "reddit", "telegram", "whatsapp", "blogspot", "blogger",
    "rumour", "rumor", "unconfirmed", "anonymous", "tip", "tipster", "forum",
    "stocktwits", "quora",
)
MAX_NEWS_SYMBOLS = 40          # bound the per-holding news fetch
MAX_EVENTS = 200               # safety cap on normalized events


# ----------------------------------------------------------------- PURE: normalize
def _norm_key(text: str) -> str:
    """Collapse a headline to an alphanumeric fingerprint for dedup."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())[:60]


def source_ok(source: str) -> bool:
    """PURE: reject rumour/social/anonymous sources (Rule #5 + news-quality)."""
    s = (source or "").lower()
    return not any(t in s for t in BANNED_SOURCE_TERMS)


def make_event(category: str, scope: str, headline: str, *, symbol: str | None = None,
               source: str = "", confidence: str = "MEDIUM", date: str | None = None,
               context: dict | None = None) -> dict | None:
    """PURE builder for ONE normalized event. Guard-checks the headline (Rule #65):
    if a (third-party) headline would read as a direction claim, it is replaced with a
    neutral category descriptor rather than emitted as our own claim. Returns None if
    the source is rumour/social (dropped)."""
    if not source_ok(source):
        return None
    cat = (category or "").upper()
    try:
        headline = assert_no_direction_claims(headline)
    except DirectionClaimError:
        sym = (symbol or "").upper()
        headline = (f"{cat.replace('_', ' ').title()} event"
                    + (f" on {sym}" if sym else "") + " (details at source)")
        headline = assert_no_direction_claims(headline)
    return {
        "id": f"{cat}:{(symbol or '').upper()}:{_norm_key(headline)}:{date or ''}",
        "category": cat,
        "scope": (scope or "STOCK").upper(),
        "symbol": (symbol or "").upper() or None,
        "headline": headline,
        "evidence_source": source,
        "confidence": (confidence or "MEDIUM").upper(),
        "date": date,
        "context": context or {},
    }


def dedupe_events(events: list) -> list:
    """PURE: drop identical stories (same id) keeping the first; cap to MAX_EVENTS."""
    seen, out = set(), []
    for e in events:
        if e is None:
            continue
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        out.append(e)
        if len(out) >= MAX_EVENTS:
            break
    return out


# ----------------------------------------------------------------- PURE collectors
# event_radar event_type -> our category. Exchange/known events => HIGH confidence.
_RADAR_CAT = {
    "EARNINGS": "EARNINGS", "EX_DIVIDEND": "EX_DIVIDEND",
    "CORPORATE_ACTION": "CORPORATE_ACTION", "BOARD_MEETING": "BOARD_MEETING",
    "FNO_EXPIRY": "FNO_EXPIRY", "RBI_POLICY": "RBI_POLICY",
    "FED_POLICY": "FED_POLICY", "INDEX_REBALANCE": "INDEX_REBALANCE",
}
_MARKET_TYPES = {"FNO_EXPIRY", "RBI_POLICY", "FED_POLICY", "INDEX_REBALANCE"}


def events_from_radar(radar: dict) -> list:
    """PURE: event_radar.scan() dict -> normalized events. Reuses radar's already
    guard-clean 'hinglish' string as the headline."""
    out = []
    if not isinstance(radar, dict):
        return out
    for ev in radar.get("stock_events", []) or []:
        et = (ev.get("event_type") or "").upper()
        cat = _RADAR_CAT.get(et, "CORPORATE_ACTION")
        out.append(make_event(
            cat, "STOCK", ev.get("hinglish") or ev.get("details") or f"{cat} event",
            symbol=ev.get("symbol"), source="event_radar (NSE/yfinance)",
            confidence="HIGH", date=ev.get("event_date"),
            context={"history": ev.get("history"), "history_note": ev.get("history_note")}))
    for ev in radar.get("market_events", []) or []:
        et = (ev.get("event_type") or "").upper()
        cat = _RADAR_CAT.get(et, et or "GOVT")
        out.append(make_event(
            cat, "MARKET", ev.get("hinglish") or ev.get("details") or f"{cat} event",
            source=ev.get("source") or "event_radar", confidence="HIGH",
            date=ev.get("event_date")))
    return out


def events_from_cut_radar(safety: dict) -> list:
    """PURE: dividend_safety.json -> DIVIDEND_CUT_RISK events for flagged holdings."""
    out = []
    if not isinstance(safety, dict):
        return out
    for row in safety.get("rows", []) or []:
        cr = row.get("cut_radar") or {}
        if not cr.get("flag"):
            continue
        sym = row.get("symbol")
        reasons = "; ".join(cr.get("reasons", [])[:3]) or "durability concern"
        head = (f"Dividend cut-radar: {sym} flagged ({cr.get('level', 'watch')}) — "
                f"{reasons}")
        out.append(make_event(
            "DIVIDEND_CUT_RISK", "STOCK", head, symbol=sym,
            source="dividend_safety", confidence="HIGH",
            context={"safety_score": row.get("score"), "label": row.get("label")}))
    return out


def events_from_news(news_by_symbol: dict) -> list:
    """PURE: {SYM: news_catalyst score dict} -> material-news events. We emit OUR OWN
    neutral descriptor (sentiment label + count), never a third-party direction
    headline; raw titles are kept as attributed evidence in context."""
    out = []
    for sym, ns in (news_by_symbol or {}).items():
        if not isinstance(ns, dict):
            continue
        sentiment = (ns.get("sentiment") or "NEUTRAL").upper()
        count = ns.get("news_count") or 0
        if sentiment == "NEUTRAL" or count == 0:
            continue            # only surface material (non-neutral) news
        catastrophic = sentiment == "STRONG_NEGATIVE"
        titles = [t.get("title") for t in (ns.get("recent_news") or [])[:2] if t.get("title")]
        head = (f"Material news on {sym}: sentiment {sentiment} "
                f"({count} article{'s' if count != 1 else ''})")
        out.append(make_event(
            "NEWS", "STOCK", head, symbol=sym,
            source="news_catalyst (yfinance+GoogleNews+Moneycontrol)",
            confidence="MEDIUM" if count >= 2 else "LOW",
            context={"sentiment": sentiment, "catastrophic": catastrophic,
                     "news_count": count, "source_titles": titles,
                     "uncertain": count < 2}))
    return out


def events_from_flow(flow: dict) -> list:
    """PURE: fii_dii get_flow_sentiment() -> a single factual MARKET flow event
    (rupee in/outflow figures only — no price-direction claim, Rule #65)."""
    if not isinstance(flow, dict):
        return []
    fii = flow.get("fii_net")
    dii = flow.get("dii_net")
    if fii is None and dii is None:
        return []

    def _fmt(v):
        if v is None:
            return "n/a"
        return f"Rs {v:+.0f}cr ({'inflow' if v >= 0 else 'outflow'})"

    head = f"FII/DII flow today — FII {_fmt(fii)}, DII {_fmt(dii)} (source: {flow.get('source', 'NSE')})"
    ev = make_event("MACRO_FLOW", "MARKET", head, source=f"fii_dii ({flow.get('source', 'NSE')})",
                    confidence="HIGH", date=flow.get("date"),
                    context={"fii_net": fii, "dii_net": dii})
    return [ev] if ev else []


def collect_events(radar=None, safety=None, news_by_symbol=None, flow=None) -> list:
    """PURE: combine all collectors, source-filter, dedupe. Inject data for tests."""
    events = []
    events += events_from_radar(radar or {})
    events += events_from_cut_radar(safety or {})
    events += events_from_news(news_by_symbol or {})
    events += events_from_flow(flow or {})
    return dedupe_events(events)


# ----------------------------------------------------------------- PURE: brief
def _cats(impacts, cats):
    return [i for i in impacts if (i.get("category") or "") in cats]


def build_brief(impact_result: dict, sector_intel: dict, opp_symbols: set) -> dict:
    """PURE: assemble the concise daily brief from impacts + sector intel."""
    impacts = impact_result.get("impacts", [])
    holdings_impact = [i for i in impacts if i.get("affected_holdings")]
    watchlist_impact = [i for i in impacts if i.get("affected_watchlist") and not i.get("affected_holdings")]
    opp_watch = [i for i in impacts if (i.get("symbol") or "") in opp_symbols]

    top_sectors = [s for s in sector_intel.get("sectors", []) if s.get("events_count")][:6]

    return {
        "todays_events_count": len(impacts),
        "portfolio_impact": [_slim(i) for i in holdings_impact[:12]],
        "watchlist_impact": [_slim(i) for i in watchlist_impact[:10]],
        "dividend_events": [_slim(i) for i in _cats(impacts, {"EX_DIVIDEND", "DIVIDEND_CUT_RISK"})[:10]],
        "corporate_actions": [_slim(i) for i in _cats(
            impacts, {"CORPORATE_ACTION", "BOARD_MEETING", "BUYBACK", "BONUS", "SPLIT", "RIGHTS"})[:10]],
        "government_actions": [_slim(i) for i in _cats(
            impacts, {"RBI_POLICY", "SEBI", "BUDGET", "GOVT", "FED_POLICY"})[:10]],
        "risk_alerts": [_slim(i) for i in impact_result.get("needs_attention", [])[:10]],
        "items_requiring_review": [_slim(i) for i in impact_result.get("requires_review", [])[:12]],
        "sector_summary": [
            {"sector": s["sector"], "holdings_count": s["holdings_count"],
             "events_count": s["events_count"], "portfolio_weight_pct": s["portfolio_weight_pct"]}
            for s in top_sectors],
        "opportunity_fund_watch": [_slim(i) for i in opp_watch[:8]],
    }


def _slim(i: dict) -> dict:
    return {
        "symbol": i.get("symbol"),
        "category": i.get("category"),
        "impact_level": i.get("impact_level"),
        "action": i.get("action"),
        "headline": i.get("headline"),
        "why": i.get("why"),
        "affected_sector": i.get("affected_sector"),
    }


# ----------------------------------------------------------------- I/O shell
def _load_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _holdings_watchlist():
    """Broker-truth holdings (Rule #66) + watchlist + cost-basis weights.

    Returns (holdings, watchlist, weights, holdings_ok). holdings_ok=False if the
    broker-truth load failed (corrupt/missing holdings.json or store import error) —
    so build() can warn instead of silently reporting an empty portfolio."""
    holdings, watchlist, weights = set(), set(), {}
    holdings_ok = True
    try:
        from shared import holdings_store as hs
        lots = hs.load_lots()
        cost = {}
        total = 0.0
        for l in lots:
            try:
                sym = hs.normalize_symbol(l.get("symbol", ""))
                c = int(l.get("qty", 0)) * float(l.get("buy_avg", 0) or 0)
            except (TypeError, ValueError):
                continue
            if not sym:
                continue
            holdings.add(sym)
            cost[sym] = cost.get(sym, 0.0) + c
            total += c
        if total > 0:
            weights = {s: round(c / total * 100, 2) for s, c in cost.items()}
    except Exception:
        holdings_ok = False
        log.warning("market_intelligence: holdings load failed (Rule #66)", exc_info=True)
    try:
        from shared import watchlist_store as ws
        for it in ws.load_items():
            sym = (it.get("symbol") or "").upper()
            if sym:
                watchlist.add(sym)
    except Exception:
        log.warning("market_intelligence: watchlist load failed", exc_info=True)
    return holdings, watchlist, weights, holdings_ok


def _position_weights():
    """Prefer position_engine.json's market-value weights (Rule #67) if present."""
    data = _load_json(str(output_path("position_engine.json", "reports")))
    w = {}
    for p in data.get("positions", []) or []:
        ev = p.get("evidence") or {}
        wp = ev.get("weight_pct")
        if p.get("symbol") and wp is not None:
            w[p["symbol"].upper()] = wp
    return w


def _opportunity_symbols():
    data = _load_json(str(output_path("opportunity_fund.json", "reports")))
    return {(r.get("symbol") or "").upper() for r in data.get("recs", []) or [] if r.get("symbol")}


def _news_for_holdings(holdings: set):
    """Returns (news_by_symbol, news_ok). news_ok=False if the news layer could not run
    (module import failed) or every attempted symbol failed (e.g. network down) — so a
    fresh timestamp can never hide a silently-empty news scan."""
    out = {}
    attempted = failed = 0
    try:
        from engines.data import news_catalyst_module as nc
    except Exception:
        log.warning("market_intelligence: news_catalyst import failed", exc_info=True)
        return out, False
    for sym in sorted(holdings)[:MAX_NEWS_SYMBOLS]:
        attempted += 1
        try:
            out[sym] = nc.calculate_news_score(sym)
        except Exception:
            failed += 1
            continue
    news_ok = not (attempted > 0 and failed == attempted)
    if not news_ok:
        log.warning("market_intelligence: news fetch failed for all %d symbols", attempted)
    return out, news_ok


def _flow():
    try:
        from engines.data import fii_dii_module as fd
        return fd.get_flow_sentiment()
    except Exception:
        return {}


def build(write: bool = True, *, radar=None, safety=None, news_by_symbol=None,
          flow=None, holdings=None, watchlist=None, weights=None,
          opp_symbols=None) -> dict:
    """Assemble the full Market Intelligence artifact.

    All inputs are injectable (tests pass them PURE); otherwise build() reads the
    canonical artifacts + calls the bounded network helpers itself.
    """
    holdings_ok = True          # injected inputs are trusted; only a real load can fail
    news_ok = True
    if holdings is None or watchlist is None or weights is None:
        h, w, cost_weights, holdings_ok = _holdings_watchlist()
        holdings = holdings if holdings is not None else h
        watchlist = watchlist if watchlist is not None else w
        if weights is None:
            pw = _position_weights()           # MV weights preferred
            weights = pw or cost_weights        # fall back to cost-basis
    holdings = {s.upper() for s in holdings}
    watchlist = {s.upper() for s in watchlist}

    if radar is None:
        radar = _load_json(str(output_path("event_radar.json", "reports")))
    if safety is None:
        safety = _load_json(str(output_path("dividend_safety.json", "reports")))
    if news_by_symbol is None:
        news_by_symbol, news_ok = _news_for_holdings(holdings)
    if flow is None:
        flow = _flow()
    if opp_symbols is None:
        opp_symbols = _opportunity_symbols()
    opp_symbols = {s.upper() for s in opp_symbols}

    events = collect_events(radar=radar, safety=safety,
                            news_by_symbol=news_by_symbol, flow=flow)
    impact_result = pi.impacts_for_events(events, holdings, watchlist, si.SYMBOL_SECTORS, weights)
    sector_intel = si.build_sector_intel(impact_result["impacts"], holdings, watchlist, weights)
    brief = build_brief(impact_result, sector_intel, opp_symbols)

    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/intelligence/market_intelligence.py",
                          canonical_source="event_radar.json + dividend_safety.json + holdings.json")
    except Exception:
        meta = {"artifact_type": "derived",
                "generated_by": "engines/intelligence/market_intelligence.py"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "no_prediction": True,
        "advisory_only": True,
        "rule_65": "No direction/price claims — only Review/Monitor/No Action/Verify/Needs Attention.",
        "rule_57": "Paper-first: no trade calls, no orders.",
        "events_count": len(events),
        "holdings_scanned": len(holdings),
        "watchlist_scanned": len(watchlist),
        "data_quality": {"holdings_ok": holdings_ok, "news_ok": news_ok},
        "counts": impact_result["counts"],
        "action_counts": impact_result["action_counts"],
        "brief": brief,
        "impacts": impact_result["impacts"],
        "sectors": sector_intel["sectors"],
        "unmapped_holdings": sector_intel.get("unmapped_holdings", []),
        "unmapped_count": sector_intel.get("unmapped_count", 0),
        "unmapped_weight_pct": sector_intel.get("unmapped_weight_pct", 0),
        "sources": {
            "events": "event_radar.json (NSE/yfinance known events)",
            "cut_radar": "dividend_safety.json",
            "news": "news_catalyst_module (yfinance + Google News + Moneycontrol)",
            "flow": "fii_dii_module (NSE official / yfinance proxy)",
        },
        "note": ("Awareness layer: maps PUBLIC events -> MY holdings/watchlist/sectors with a "
                 "relevance level + an honest action verb. NEVER predicts price/direction "
                 "(Rule #65); reuses existing engines (no duplicate fetches); reads broker-truth "
                 "holdings (Rule #66); typed derived (Rule #67)."),
    }
    if write:
        write_json(OUTPUT_FILE, out)
    return out


def _print(out: dict) -> None:
    b = out.get("brief", {})
    print(f"MARKET INTELLIGENCE ({out.get('generated')} IST) — {out.get('events_count')} events, "
          f"holdings scanned {out.get('holdings_scanned')}")
    print(f"  action_counts: {out.get('action_counts')}")
    ra = b.get("risk_alerts", [])
    if ra:
        print("  RISK ALERTS (Needs Attention):")
        for i in ra:
            print(f"    [{i['impact_level']}] {i['symbol'] or '-'} {i['category']} -> {i['action']}: {i['why']}")
    rv = b.get("items_requiring_review", [])
    if rv:
        print(f"  REVIEW/VERIFY ({len(rv)}):")
        for i in rv[:6]:
            print(f"    {i['symbol'] or '-'} {i['category']} -> {i['action']}")
    print(f"  sectors with events: {len(b.get('sector_summary', []))}")


if __name__ == "__main__":
    _print(build())
