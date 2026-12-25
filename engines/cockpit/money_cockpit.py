"""
MONEY COCKPIT — the unified financial view (target architecture 7.1).

WHY: tracking the PORTFOLIO alone does not show the user's WHOLE money picture.
The cockpit is the single page that does: net worth + monthly dividend + emergency fund +
opportunity bucket + SIP + investable cash + the rule-based flags that show what to attend to.

HONEST (Rule #65): every headline number is READ from its canonical source (Rule #67) via
shared.canonical — the cockpit never recomputes a divergent value. The flags are DETERMINISTIC
cashflow rules, not predictions; each is run through honesty_guard so a direction claim can
never leak in. Runs with ZERO AI (the deterministic core that survives even if every LLM goes
away). Degrades gracefully: a missing source shows "unknown", not 0.

READING IS NOT ENOUGH (27-Aug-2026): reading canonical correctly still let this artifact
publish a net worth that contradicted canonical for 13 days, because a COPY with no
provenance cannot be checked. So net worth is now taken from ONE read of the canonical
document (total + breakdown together), stamped with where it came from in `net_worth_source`,
and published as UNKNOWN if canonical was computed from a holdings generation the store no
longer has. See net_worth_from_canonical() for the full incident write-up.

INVESTABLE CASH (the one new derived number) =
    opportunity.balance  +  max(0, emergency.current - emergency.floor)
i.e. the deploy bucket PLUS any emergency surplus above the floor. Money you could put to
work without touching the untouchable emergency floor.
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
from shared.honesty_guard import assert_no_direction_claims

_PRIO = {"HIGH": 0, "MED": 1, "LOW": 2, "INFO": 3}


def _load(rel: str):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


def _live_holdings_count():
    """Unique symbols in holdings.json RIGHT NOW, or None if the store cannot be read.

    holdings.json is the authority for what is owned (Rule #66), so it is also the yardstick
    for whether a stored net worth still describes the portfolio."""
    try:
        from shared import holdings_store as hs
        return len({l.get("symbol") for l in hs.load_lots() if l.get("symbol")})
    except Exception:
        return None


def net_worth_from_canonical() -> tuple:
    """Read net worth + its breakdown from the ONE canonical artifact, in ONE read, and decide
    whether that value is still a FACT. Returns (total, breakdown, source).

    WHY THIS IS SHAPED LIKE THIS (the 27-Aug-2026 Rule #67 incident):
      money_cockpit.json published net_worth Rs 512,345.50 while the canonical
      networth.json published total Rs 518,765.25. The cockpit was NOT recomputing a rival
      number — it already called resolve_kpi(). Two other things were wrong:

      1. It read canonical TWICE — resolve_kpi() for the total, and a hard-coded
         _load("outputs/reports/networth.json") for the breakdown. Two reads of a file the
         cloud cron rewrites daily can describe two different moments, and hard-coding the
         path is the exact thing Rule #67's contract forbids. Now: canonical_document() once,
         both fields dug out of that single document.

      2. It COPIED the value into its own artifact under its own field name with no
         provenance, so the copy could freeze undetected — and it did, for 13 days.
         Neither published number was ever correct on 27-Aug: 512,345.50 was computed on
         14-Aug from an older holdings generation and 518,765.25 on
         26-Aug by the cloud cron from another one, while the real store held a third
         set of lots. Picking the "nicer" number would have shipped
         a third wrong answer. The correct value is whatever shared/networth.py computes from
         the CURRENT store; the correct behaviour when it has not been recomputed is to say
         so. So: if the canonical breakdown was built from a different number of holdings
         than the store now has, the value is published as UNKNOWN (Rule #65 — never state
         what cannot be verified) with the reason, plus a HIGH flag to re-run the writer.
    """
    from shared.canonical import KPI_REGISTRY, canonical_document, field_of, provenance

    doc, spec = canonical_document("net_worth_total")
    if not isinstance(doc, dict):
        # Unreadable canonical: still report WHERE it should have come from — taken from the
        # registry, never a literal path (a literal here is how the drift started).
        reg = KPI_REGISTRY["net_worth_total"]
        return None, None, {"file": reg["file"], "field_path": reg["field_path"],
                            "writer": reg["writer"], "canonical_generated": None,
                            "stale": True, "stale_reason": str(spec), "basis_checked": False}

    total = field_of(doc, "net_worth_total")
    breakdown = field_of(doc, "net_worth_breakdown")
    src = provenance("net_worth_total", doc)

    basis = ((breakdown or {}).get("equity") or {}).get("holdings")
    live = _live_holdings_count()
    src.update({"canonical_holdings": basis, "live_holdings": live,
                "basis_checked": basis is not None and live is not None,
                "stale": False, "stale_reason": None})

    if total is None:
        src.update({"stale": True, "stale_reason": "canonical file has no `total` field"})
    elif src["basis_checked"] and int(basis) != int(live):
        src.update({"stale": True,
                    "stale_reason": (f"canonical net worth was computed from {basis} holdings, "
                                     f"holdings.json now has {live} — re-run shared/networth.py")})

    if src["stale"]:
        return None, None, src
    return total, breakdown, src


def investable_cash(emergency: dict, opportunity: dict) -> float:
    """Deploy bucket + emergency surplus above floor (never dips into the floor)."""
    surplus = max(0.0, float(emergency.get("current", 0)) - float(emergency.get("floor", 0)))
    return round(float(opportunity.get("balance", 0)) + surplus, 2)


# ----------------------------------------------------------------- PURE flag logic
def build_flags(state: dict) -> list:
    """PURE. Cockpit numbers -> prioritized cashflow flags (Hinglish). No prediction.
    Every text is honesty-guarded (Rule #65) by the caller-facing assert below."""
    out = []
    em = state.get("emergency") or {}
    inv = state.get("investable_cash") or 0
    sip = state.get("monthly_sip")
    danger = state.get("cut_radar_danger") or 0
    radar = state.get("cut_radar_count") or 0
    rt = state.get("review_trim") or 0
    monthly = state.get("monthly_dividend")
    pct = state.get("goal_progress_pct")

    nw_src = state.get("net_worth_source") or {}
    if nw_src.get("stale"):
        out.append({"priority": "HIGH", "category": "data",
                    "text": f"Net worth is unknown: {nw_src.get('stale_reason')}. "
                            "Run `python shared/networth.py` to refresh it."})
    if em and not em.get("ok", True):
        out.append({"priority": "HIGH", "category": "emergency",
                    "text": f"Emergency fund Rs {em.get('current',0):,.0f} < floor Rs {em.get('floor',0):,.0f} "
                            f"(shortfall Rs {em.get('shortfall',0):,.0f}). Your rules fill this first."})
    if sip is not None and sip <= 0:
        out.append({"priority": "HIGH", "category": "sip",
                    "text": "No monthly SIP is set. You can enter it on /income."})
    if danger:
        out.append({"priority": "HIGH", "category": "risk",
                    "text": f"{danger} holding(s) with a dividend-safety score of DANGER. The reasons are on /risk."})
    elif radar:
        out.append({"priority": "MED", "category": "risk",
                    "text": f"{radar} holding(s) on the dividend cut radar. The reasons are on /risk."})
    if rt:
        out.append({"priority": "MED", "category": "portfolio",
                    "text": f"{rt} holding(s) flagged by a rule. The reasons are on /risk."})
    if em.get("ok", False) and inv > 0:
        out.append({"priority": "MED", "category": "opportunity",
                    "text": f"Rs {inv:,.0f} is free above your emergency floor."})
    # income is always listed: it moves the goal date more than any stock choice
    out.append({"priority": "HIGH", "category": "income",
                "text": "Earning more and investing the difference moves your goal date more than any stock "
                        "choice. /income shows by how many years."})
    if monthly is not None and pct is not None:
        out.append({"priority": "INFO", "category": "goal",
                    "text": f"Dividend Rs {monthly:,.0f}/mo = {pct}% of Rs 25,000 goal — "
                            "regular investing and a growing income close the gap."})
    out.append({"priority": "INFO", "category": "tax",
                "text": "If you run a business, keep its money apart from your own investments. It makes "
                        "the tax return easier."})
    flags = sorted(out, key=lambda s: _PRIO.get(s["priority"], 9))
    for f in flags:                     # Rule #65 firewall — no direction claim can leak in
        assert_no_direction_claims(f["text"])
    return flags


# ----------------------------------------------------------------- gather + build
def gather_state() -> dict:
    """Read every stream from its canonical/own source. Graceful: missing -> None/0."""
    state = {"sources": {}}

    # Canonical headline numbers (Rule #67 — resolve, never recompute)
    try:
        from shared.canonical import resolve_kpi
        md, _ = resolve_kpi("current_monthly_dividend")
        ad, _ = resolve_kpi("current_annual_dividend")
        gp, _ = resolve_kpi("dividend_goal_progress_pct")
        sip, _ = resolve_kpi("monthly_sip")
        state["monthly_dividend"] = md
        state["annual_dividend"] = ad
        state["goal_progress_pct"] = gp
        state["monthly_sip"] = sip
        state["sources"]["canonical"] = "resolve_kpi (Rule #67)"
    except Exception:
        pass

    # Net worth + its breakdown: ONE read of the ONE canonical artifact, with provenance and a
    # freshness verdict stamped alongside the copy. See net_worth_from_canonical().
    try:
        nw, breakdown, nw_src = net_worth_from_canonical()
    except Exception as e:
        nw, breakdown, nw_src = None, None, {"stale": True, "stale_reason": type(e).__name__}
    state["net_worth"] = nw
    state["networth_breakdown"] = breakdown
    state["net_worth_source"] = nw_src

    # Capital buckets
    try:
        from shared import capital_store as cs
        s = cs.load()
        state["emergency"] = cs.emergency_status(s)
        state["opportunity"] = cs.opportunity_status(s)
        state["investable_cash"] = investable_cash(state["emergency"], cs.load())
    except Exception:
        state["emergency"] = {}
        state["opportunity"] = {}
        state["investable_cash"] = 0.0

    # Latest income (for the cockpit header)
    try:
        from shared import income_store as inc
        state["income_latest"] = inc.latest_income()
    except Exception:
        state["income_latest"] = None

    # Dividend-cut radar (capital preservation)
    ds = _load("outputs/reports/dividend_safety.json")
    if ds:
        state["cut_radar_danger"] = len(ds.get("danger", []) or [])
        state["cut_radar_count"] = len(ds.get("cut_radar", []) or [])

    # Holdings needing action
    ha = _load("outputs/reports/holding_actions.json")
    if ha:
        c = ha.get("counts") or {}
        state["review_trim"] = (c.get("REVIEW", 0) + c.get("TRIM", 0))

    return state


def build(write: bool = True) -> dict:
    state = gather_state()
    flags = build_flags(state)
    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/cockpit/money_cockpit.py",
                          canonical_source="canonical_registry.json")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/cockpit/money_cockpit.py"}
    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "net_worth": state.get("net_worth"),
        # Provenance for the copy above: which file/field/writer it came from, when canonical
        # was generated, and whether its holdings basis still matches the store. Without this
        # a frozen copy is unfalsifiable — nobody can tell it stopped agreeing with canonical.
        "net_worth_source": state.get("net_worth_source"),
        "networth_breakdown": state.get("networth_breakdown"),
        "monthly_dividend": state.get("monthly_dividend"),
        "annual_dividend": state.get("annual_dividend"),
        "goal_progress_pct": state.get("goal_progress_pct"),
        "monthly_sip": state.get("monthly_sip"),
        "income_latest": state.get("income_latest"),
        "emergency": state.get("emergency"),
        "opportunity": state.get("opportunity"),
        "investable_cash": state.get("investable_cash"),
        "cut_radar_danger": state.get("cut_radar_danger", 0),
        "cut_radar_count": state.get("cut_radar_count", 0),
        "review_trim": state.get("review_trim", 0),
        "flags": flags,
        "counts": {"high": sum(1 for f in flags if f["priority"] == "HIGH"), "total": len(flags)},
        "note": ("Unified money view. Headline numbers READ from canonical sources (Rule #67); "
                 "flags are deterministic cashflow rules, NOT predictions (Rule #65). Runs with "
                 "zero AI. Goal gap closes via SIP + income, not trading."),
    }
    if write:
        write_json(output_path("money_cockpit.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    nw = out.get("net_worth")
    md = out.get("monthly_dividend")
    print(f"MONEY COCKPIT ({out['generated']} IST)")
    print(f"  Net worth: Rs {nw:,.0f}" if isinstance(nw, (int, float)) else "  Net worth: unknown")
    print(f"  Dividend:  Rs {md}/mo ({out.get('goal_progress_pct')}% of goal)")
    em = out.get("emergency") or {}
    print(f"  Emergency: Rs {em.get('current',0):,.0f}/{em.get('floor',0):,.0f} ({em.get('funded_pct')}%)")
    print(f"  Investable cash: Rs {out.get('investable_cash',0):,.0f}")
    print(f"  Flags: {out['counts']['high']} HIGH / {out['counts']['total']} total")
    for f in out["flags"]:
        print(f"    [{f['priority']:4}] {f['category']:11} {f['text']}")


if __name__ == "__main__":
    _print(build())
