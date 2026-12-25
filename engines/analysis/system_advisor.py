"""
SYSTEM ADVISOR — the engine that keeps SUGGESTING what to do next.

WHY: the results are spread over many files and pages. Every day it reads the WHOLE system's live state
and writes a sorted list of what needs a look, plus one top item.

HONEST (Rule #65): these are DETERMINISTIC suggestions from real system signals (stale
edge, holdings needing review, ex-dates this week, opportunities, the income lever, new
listings, the paper test) — NOT stock ideas, advice or predictions. For genuinely
NOVEL ideas, a periodic manual system review is the source; this engine
keeps the daily drumbeat. Reads only already-produced artifacts; degrades gracefully.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.plain_words import shown

_PRIO = {"HIGH": 0, "MED": 1, "LOW": 2, "INFO": 3}


def _load(rel: str):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as _f:
            return json.load(_f)
    except Exception:
        return None


def _age_days(stamp, today_iso):
    try:
        return (datetime.strptime(today_iso[:10], "%Y-%m-%d")
                - datetime.strptime(str(stamp)[:10], "%Y-%m-%d")).days
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------- pure suggestions
def suggestions(sig: dict) -> list:
    """PURE. System-state signals -> prioritized 'what to do / improve next' list."""
    out = []
    age = sig.get("edge_age_days")
    if age is not None and age > 14:
        out.append({"priority": "HIGH", "category": "edge",
                    "text": f"The dip test result is {age} days old. "
                            "Run dip_hold_oos.py to refresh it."})
    if sig.get("roadmap_stale"):
        out.append({"priority": "HIGH", "category": "data",
                    "text": "The dividend roadmap is older than your holdings. Run "
                            "dividend_roadmap_tracker.py, or the goal's dividend number is wrong."})
    if sig.get("misflagged_splits"):
        out.append({"priority": "HIGH", "category": "data",
                    "text": f"{sig['misflagged_splits']} holding(s): the data source treats a FACE-VALUE split as "
                            "a share split, so its price history is wrong. Check quantity and cost with your broker."})
    if sig.get("split_mismatch"):
        out.append({"priority": "MED", "category": "data",
                    "text": f"{sig['split_mismatch']} holding(s): the split ratio does not match the raw price. "
                            "Compare once on /portfolio."})
    # SIP watchdog relay (28-Aug-2026): contribution_ledger.py computes a dated watchdog for
    # paused SIPs (years on the goal
    # if nothing restarts one) but the daily Telegram brief has no generic alarm bus, only
    # per-artifact section functions. This is the ONE channel that already reaches the phone
    # (the brief's _advisor_lines() relays HIGH/MED suggestions + top_focus). RELAY the
    # ledger's own message verbatim -- never rebuild the wording here -- so this stays a copy,
    # not a second source of the same fact (Rule #67). Severity maps honestly to the ledger's
    # own levels: OVERDUE/URGENT (<=7 days, or already passed) is exactly as urgent as the
    # other HIGH items below; NOTICE (<=30 days) is a heads-up, MED like dividend_hold.
    wd = sig.get("sip_watchdog")
    if wd:
        priority = "HIGH" if wd.get("level") in ("URGENT", "OVERDUE") else "MED"
        n = wd.get("count") or 1
        prefix = f"{n} paused SIP(s) need attention -- worst: " if n > 1 else ""
        out.append({"priority": priority, "category": "sip",
                    "text": f"{prefix}{wd.get('text')}"})
    rt = sig.get("review_trim") or 0
    if rt:
        out.append({"priority": "HIGH", "category": "portfolio",
                    "text": f"{rt} holding(s) flagged by a rule. The reasons are on /risk."})
    dh = sig.get("dividend_hold") or 0
    if dh:
        out.append({"priority": "MED", "category": "dividend",
                    "text": f"{dh} holding(s) with an ex-date this week. The dates are on /calendar."})
    bn = sig.get("buy_now") or 0
    if bn:
        out.append({"priority": "MED", "category": "opportunity",
                    "text": f"{bn} stock(s) match the deep-value filter today. The list is on /opportunities."})
    # income is always listed: it moves the goal date more than any stock choice
    out.append({"priority": "HIGH", "category": "income",
                "text": "Income: earning more and investing the difference moves your goal date more than any "
                        "stock choice. /income shows by how many years."})
    g = sig.get("gate") or {}
    if g.get("resolved") is not None:
        out.append({"priority": "INFO", "category": "validation",
                    "text": f"Paper test: {g['resolved']} of at least {g.get('needed', 30)} trades closed. "
                            "Winners close first, so no win rate is shown here."})
    aw = sig.get("accumulation")
    if aw:
        out.append({"priority": "INFO", "category": "market",
                    "text": f"Market against its own history: {shown(aw).lower()}. This is not a forecast."})
    nl = sig.get("new_listings") or 0
    if nl:
        out.append({"priority": "LOW", "category": "discovery",
                    "text": f"{nl} companies were listed on the NSE recently."})
    return sorted(out, key=lambda s: _PRIO.get(s["priority"], 9))


def top_focus(sugs: list) -> str:
    for s in sugs:
        if s["priority"] == "HIGH":
            return s["text"]
    return sugs[0]["text"] if sugs else "Nothing needs a look today."


# ----------------------------------------------------------------- gather + build
def gather_signals(today_iso: str) -> dict:
    sig = {}
    oos = _load("outputs/reports/dip_hold_oos.json")
    if oos:
        sig["edge_age_days"] = _age_days(oos.get("generated"), today_iso)
    ha = _load("outputs/reports/holding_actions.json")
    if ha:
        c = ha.get("counts") or {}
        sig["review_trim"] = (c.get("REVIEW", 0) + c.get("TRIM", 0))
        sig["dividend_hold"] = c.get("DIVIDEND-HOLD", 0)
    cl = _load("outputs/reports/contribution_ledger.json")
    if cl:
        cwd = cl.get("watchdog") or {}
        firing = cwd.get("firing") or []
        if cwd.get("alarm") and firing:
            sig["sip_watchdog"] = {"level": cwd.get("level"), "count": len(firing),
                                   "text": firing[0].get("message")}
    dv = _load("outputs/signals/deep_value_alert.json")
    if dv:
        sig["buy_now"] = (dv.get("counts") or {}).get("buy_eligible", 0)
        sig["accumulation"] = (dv.get("accumulation_window") or {}).get("verdict")
    fv = _load("outputs/reports/forward_test_verdict.json")
    if fv:
        dipg = (fv.get("strategies") or {}).get("dip_hold") or {}
        gate = fv.get("gate_definition") or {}
        if dipg:
            sig["gate"] = {"resolved": dipg.get("resolved"), "needed": gate.get("min_resolved", 30),
                           "win": dipg.get("win_rate_wilson_lb95_pct")}
    nse = _load("nse_equity_master.json")
    if nse:
        sig["new_listings"] = nse.get("recent_listings_count", 0)
    # data-integrity from the Rule#66 dividend verifier (staleness + face-value-trap monitoring)
    dvv = _load("outputs/reports/holdings_dividend_verification.json")
    if dvv:
        al = dvv.get("alerts", {})
        def _find(prefix):
            return next((v for k, v in al.items() if k.startswith(prefix)), None)
        stale = _find("STALE_ROADMAP") or {}
        sig["roadmap_stale"] = bool(stale.get("is_stale"))
        sig["misflagged_splits"] = len(_find("MISFLAGGED_SPLITS") or [])   # urgent: face-value trap
        sig["split_mismatch"] = len(_find("SPLIT_MISMATCH") or [])         # softer: verify
    return sig


def build(write: bool = True) -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    sig = gather_signals(today)
    sugs = suggestions(sig)
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "top_focus": top_focus(sugs),
        "signals": sig,
        "suggestions": sugs,
        "counts": {"high": sum(1 for s in sugs if s["priority"] == "HIGH"), "total": len(sugs)},
        "note": ("Built from the system's own state with fixed rules. Not stock ideas, not advice, "
                 "not predictions."),
    }
    if write:
        write_json(output_path("system_advisor.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"SYSTEM ADVISOR ({out['generated']} IST) — {out['counts']['high']} HIGH / {out['counts']['total']} total")
    print("TOP FOCUS:", out["top_focus"])
    for s in out["suggestions"]:
        print(f"  [{s['priority']:4}] {s['category']:11} {s['text']}")


if __name__ == "__main__":
    _print(build())
