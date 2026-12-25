"""
PORTFOLIO IMPACT ENGINE — map each normalized public event to MY exposure.

PURE core (no network, fully unit-testable). For every event it answers:
  * which of MY holdings are affected?
  * which watchlist names are affected?
  * which sector?
  * how RELEVANT is it (LOW / MEDIUM / HIGH / UNKNOWN) — relevance/severity, NEVER a
    price prediction (Rule #65)?
  * what should I DO — and the honest verb set is ONLY:
        No Action | Monitor | Review | Verify | Needs Attention
    (never BUY / SELL / "price will rise" / "price will fall").
  * WHY (a plain Hinglish reason, guard-checked).

This module NEVER fetches data; market_intelligence.py feeds it normalized events.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.honesty_guard import assert_no_direction_claims

# ----------------------------------------------------------------- vocab (Rule #65)
IMPACT_LEVELS = ("LOW", "MEDIUM", "HIGH", "UNKNOWN")
# The ONLY actions this system may emit. No BUY/SELL/price-direction ever.
ACTIONS = ("No Action", "Monitor", "Review", "Verify", "Needs Attention")

# Event categories grouped by base severity (relevance to a dividend-FIRE holder).
HIGH_CATS = {"DIVIDEND_CUT_RISK"}
MEDIUM_CATS = {"EARNINGS", "BOARD_MEETING", "CORPORATE_ACTION",
               "CREDIT_RATING", "PROMOTER_PLEDGE", "RIGHTS"}
LOW_CATS = {"EX_DIVIDEND", "BUYBACK", "BONUS", "SPLIT"}
MACRO_CATS = {"RBI_POLICY", "FED_POLICY", "FNO_EXPIRY", "INDEX_REBALANCE",
              "MACRO_FLOW", "BUDGET", "SEBI", "COMMODITY", "CURRENCY", "GOVT"}
# Categories whose DETAILS must be checked at source before acting on them.
VERIFY_CATS = {"CORPORATE_ACTION", "CREDIT_RATING", "PROMOTER_PLEDGE", "RIGHTS"}

_DEMOTE = {"HIGH": "MEDIUM", "MEDIUM": "LOW", "LOW": "LOW", "UNKNOWN": "UNKNOWN"}

# A held position smaller than this % of the portfolio gets its alert demoted one
# level (a dividend cut on a Rs 600 / 0.3% position is not the same urgency as on a
# Rs 30k / 15% one). Catastrophic news is NEVER demoted (a fraud is a fraud at any size).
WEIGHT_DEMOTE_THRESHOLD = 2.0

# News sentiment labels that escalate a NEWS event's severity.
_STRONG_NEG = {"STRONG_NEGATIVE"}
_NEG = {"NEGATIVE"}


def base_severity(category: str, sentiment: str | None = None,
                  catastrophic: bool = False) -> str:
    """Relevance/severity of an event TYPE, independent of who holds it.

    PURE. For NEWS, severity rides the sentiment label (catastrophic keyword or
    STRONG_NEGATIVE -> HIGH, NEGATIVE -> MEDIUM, else LOW). This is a relevance
    classification, NOT a direction claim.
    """
    cat = (category or "").upper()
    if cat == "NEWS":
        if catastrophic or (sentiment or "").upper() in _STRONG_NEG:
            return "HIGH"
        if (sentiment or "").upper() in _NEG:
            return "MEDIUM"
        return "LOW"
    if cat in HIGH_CATS:
        return "HIGH"
    if cat in MEDIUM_CATS:
        return "MEDIUM"
    if cat in LOW_CATS:
        return "LOW"
    if cat in MACRO_CATS:
        return "LOW"          # market-wide -> awareness, never a stock-level alarm
    return "UNKNOWN"


def classify_impact(category: str, scope: str, on_holding: bool, on_watchlist: bool,
                    confidence: str = "MEDIUM", sentiment: str | None = None,
                    catastrophic: bool = False, weight_pct: float | None = None) -> tuple[str, str]:
    """PURE -> (impact_level, action). Relevance + the honest verb, never direction.

    Logic:
      * confidence UNKNOWN  -> (UNKNOWN, Verify)   [Rule #30 — don't pretend]
      * MARKET scope        -> (base, Monitor)     [affects everything = awareness]
      * STOCK on a holding  -> base severity, demoted one level if it is a tiny
                               (<WEIGHT_DEMOTE_THRESHOLD %) position (unless catastrophic)
      * STOCK on watchlist  -> demoted one level
      * STOCK on neither    -> (LOW, No Action)    [not yours -> just info]
      * action from (level, category, exposure).
    weight_pct: this holding's % of the portfolio (None = unknown -> no demotion).
    """
    cat = (category or "").upper()
    scope = (scope or "STOCK").upper()
    if (confidence or "").upper() == "UNKNOWN":
        return "UNKNOWN", "Verify"

    sev = base_severity(cat, sentiment, catastrophic)

    if scope == "MARKET":
        # Market-wide (RBI/Fed/flows/expiry/rebalance/budget). Awareness only.
        return sev, "Monitor"

    if scope == "SECTOR" and not (on_holding or on_watchlist):
        return "LOW", "Monitor"

    if not (on_holding or on_watchlist):
        # A stock event on a name you neither hold nor watch.
        return "LOW", "No Action"

    if on_watchlist and not on_holding:
        sev = _DEMOTE.get(sev, sev)

    # A tiny held position carries small rupee risk -> demote one level so micro-positions
    # don't drown the alert list. Catastrophic news (fraud/probe) is never demoted.
    if (on_holding and not catastrophic and weight_pct is not None
            and weight_pct < WEIGHT_DEMOTE_THRESHOLD):
        sev = _DEMOTE.get(sev, sev)

    # Decide the verb from severity + category.
    if sev == "UNKNOWN":
        return "UNKNOWN", "Verify"
    if sev == "HIGH":
        # HIGH only survives for a held name (watchlist already demoted to MEDIUM).
        return "HIGH", "Needs Attention"
    if sev == "MEDIUM":
        return "MEDIUM", ("Verify" if cat in VERIFY_CATS else "Review")
    return "LOW", "Monitor"


def build_why(event: dict, affected_holdings: list, affected_watchlist: list,
              affected_sector: str | None, impact_level: str, action: str) -> str:
    """PURE -> a plain Hinglish reason. Guard-checked (Rule #65): explains RELEVANCE
    only, never says price up/down. Raises DirectionClaimError if it ever would."""
    cat = (event.get("category") or "").replace("_", " ").title()
    scope = (event.get("scope") or "STOCK").upper()
    sym = event.get("symbol")

    if scope == "MARKET":
        why = (f"Market-wide event ({cat}) — sabhi holdings pe ek-jaisa asar; "
               f"sirf awareness ke liye, koi stock-level action nahi.")
    elif affected_holdings and action == "Needs Attention":
        why = (f"{sym} aapki holding hai aur {cat} ek capital-preservation / income "
               f"flag hai — ise dhyaan se dekhna zaroori (review).")
    elif affected_holdings:
        why = (f"{sym} aapki holding hai; {cat} hua hai — evidence dekho aur "
               f"position review/verify karo.")
    elif affected_watchlist:
        why = (f"{sym} aapki watchlist pe hai; {cat} hua hai — note kar lo, "
               f"Opportunity-Fund dip-watch ke liye relevant ho sakta.")
    elif affected_sector:
        why = (f"{cat} {affected_sector} sector se juda hai; aapki us sector me "
               f"exposure ke hisaab se sirf monitor karo.")
    else:
        why = (f"{cat} ek public event hai jo aapki holding/watchlist pe nahi — "
               f"sirf jaankari ke liye.")
    return assert_no_direction_claims(why)


def impact_for_event(event: dict, holdings: set, watchlist: set,
                     symbol_sectors: dict, weights: dict | None = None) -> dict:
    """PURE: enrich ONE normalized event with exposure + impact + action + why.

    holdings/watchlist: sets of UPPER symbols. symbol_sectors: {SYM: [sector,...]}.
    weights: {SYM: weight_pct} (optional) -> demotes alerts on tiny held positions.
    """
    sym = (event.get("symbol") or "").upper() or None
    scope = (event.get("scope") or "STOCK").upper()
    confidence = (event.get("confidence") or "MEDIUM").upper()
    ctx = event.get("context") or {}
    sentiment = ctx.get("sentiment")
    catastrophic = bool(ctx.get("catastrophic"))

    on_holding = bool(sym and sym in holdings)
    on_watchlist = bool(sym and sym in watchlist)
    affected_holdings = [sym] if on_holding else []
    affected_watchlist = [sym] if on_watchlist else []
    sectors = symbol_sectors.get(sym, []) if sym else []
    affected_sector = sectors[0] if sectors else None
    weight_pct = (weights or {}).get(sym) if sym else None

    level, action = classify_impact(
        event.get("category"), scope, on_holding, on_watchlist,
        confidence=confidence, sentiment=sentiment, catastrophic=catastrophic,
        weight_pct=weight_pct)

    why = build_why(event, affected_holdings, affected_watchlist,
                    affected_sector, level, action)

    out = dict(event)
    out.update({
        "affected_holdings": affected_holdings,
        "affected_watchlist": affected_watchlist,
        "affected_sector": affected_sector,
        "weight_pct": weight_pct,
        "impact_level": level,
        "action": action,
        "why": why,
    })
    return out


_LEVEL_ORDER = {"HIGH": 0, "MEDIUM": 1, "UNKNOWN": 2, "LOW": 3}
_ACTION_ORDER = {"Needs Attention": 0, "Verify": 1, "Review": 2, "Monitor": 3, "No Action": 4}


def impacts_for_events(events: list, holdings: set, watchlist: set,
                       symbol_sectors: dict, weights: dict | None = None) -> dict:
    """PURE: map a list of normalized events -> impacts + a summary.

    weights: {SYM: weight_pct} (optional) -> tiny held positions get demoted.
    Returns {
      'impacts': [...] (sorted: highest relevance + a held name first),
      'counts': {level: n}, 'action_counts': {action: n},
      'needs_attention': [...], 'requires_review': [...]
    }
    """
    impacts = [impact_for_event(e, holdings, watchlist, symbol_sectors, weights) for e in events]

    def _key(i):
        owns = 0 if (i["affected_holdings"]) else (1 if i["affected_watchlist"] else 2)
        return (_LEVEL_ORDER.get(i["impact_level"], 9), owns,
                _ACTION_ORDER.get(i["action"], 9))

    impacts.sort(key=_key)

    counts, action_counts = {}, {}
    for i in impacts:
        counts[i["impact_level"]] = counts.get(i["impact_level"], 0) + 1
        action_counts[i["action"]] = action_counts.get(i["action"], 0) + 1

    needs = [i for i in impacts if i["action"] == "Needs Attention"]
    review = [i for i in impacts if i["action"] in ("Review", "Verify")]
    return {
        "impacts": impacts,
        "counts": counts,
        "action_counts": action_counts,
        "needs_attention": needs,
        "requires_review": review,
    }
