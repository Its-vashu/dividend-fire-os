"""
ANSWER PACK — the ONE producer of pre-rendered answers for every screen.

WHAT THIS IS
    A read-only renderer. It opens artifacts the daily cron already wrote, and emits
    outputs/reports/answer_pack.json: a flat list of answers whose `short` / `detail[]`
    strings are FULLY RENDERED IN PYTHON. The screens that show them never format a number or
    learn a field path.

WHAT IT IS NOT
    It computes NOTHING. No network, no LLM, no yfinance, no KPI recomputation. Every number
    is copied from the canonical artifact that owns it (Rule #67). If a KPI needs deriving, it
    is derived by ITS canonical writer -- the years ledger, for instance, is computed inside
    engines/analysis/goal_timeline.py (already the registered years-to-goal writer) and merely
    copied here.

THE THREE HONESTY CONTRACTS (each is enforced by a test in engines/testing/test_answer_pack.py)
    1. FRESHNESS IS PER-ARTIFACT, NEVER GLOBAL. Every answer carries `freshness`: the source
       file, that file's OWN `as_of` string (copied verbatim -- never datetime.now()), its age
       in days at build time, the fresh/warn thresholds SHIPPED from system_health, and a
       status. networth.json, holding_actions.json and mf_nav.json genuinely have different
       vintages; one merged "last updated" line would be a lie.
    2. STALE NEVER HIDES THE NUMBER. Past warn_days the short answer is PREFIXED with
       "STALE: N din purana - " and still shows the figure. Suppressing it would push the
       owner back to the broker app; hiding the staleness would breach Rule #65.
    3. MISSING INPUT -> "pata nahi - {file} pending", status GAP, and NO NUMBER. Never a
       fallback, never a last-known value, never an interpolation (Rule #30).

    4. A GUARD TRIP DEGRADES ONE ANSWER, NEVER THE WHOLE PACK. Every emitted string is
       checked against shared.honesty_guard.find_direction_claims (Rule #65). A hit in
       `short` marks that ONE answer status=BLOCKED (no number shown, the trip disclosed
       in `guard_blocked`); a hit only in a `detail` line drops just that line. This is
       the fix for the actual bug that had left this artifact never written: an honestly
       WORDED disclaimer from another engine ("...NOT A GUARANTEE") tripped the guard's
       \bguaranteed?\b pattern (which has no concept of negation), and an unguarded
       assert crashed the entire build on every single run. See build_answers/_apply_guard.

Artifact: outputs/reports/answer_pack.json   (artifact_type: derived)
Pure + offline: build(reports=..., health=...) takes pre-loaded dicts, so the whole pack is
unit-testable with no disk and no cron.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, read_json, write_json
from shared.honesty_guard import find_direction_claims
from shared.plain_words import shown_counts

SCHEMA_ANSWER_KEYS = ("id", "q_hi", "q_en", "short", "detail", "sources", "freshness", "status")

# Fallback freshness window for files system_health does not register (the owner-edited
# stores). Emitted WITH threshold_source="default(2/4)" so the guess is visible, never silent.
DEFAULT_FRESH_DAYS = 2
DEFAULT_WARN_DAYS = 4

# repo-relative path -> the artifacts this pack reads. Loaded once per build.
SOURCE_FILES = {
    "networth": "outputs/reports/networth.json",
    "income": "income.json",
    "assets": "assets.json",
    "dividend_roadmap": "outputs/reports/dividend_roadmap.json",
    "goal_timeline": "outputs/reports/goal_timeline.json",
    "holding_actions": "outputs/reports/holding_actions.json",
    "position_engine": "outputs/reports/position_engine.json",
    "dividend_salary_calendar": "outputs/reports/dividend_salary_calendar.json",
    "holdings_calendar": "outputs/reports/holdings_calendar.json",
    "dip_hold_oos": "outputs/reports/dip_hold_oos.json",
    "forward_test_verdict": "outputs/reports/forward_test_verdict.json",
    "system_health": "outputs/reports/system_health.json",
    "capital_store": "capital_store.json",
    # lots store = broker authority (Rule #66); the view layer renders per-symbol rows from it
    "holdings": "holdings.json",
    # premium-tier answers - what paid apps CHARGE
    # for, already built, but living only on the web dashboard until now.
    "lookthrough_overlap": "outputs/reports/lookthrough_overlap.json",
    "mf_leak": "outputs/reports/mf_leak.json",
    "mf_rot_monitor": "outputs/reports/mf_rot_monitor.json",
}

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ------------------------------------------------------------------ rendering (PURE)
def inr(x, decimals: int = 0) -> str:
    """PURE: Indian digit grouping -> 'Rs 5,18,765' / 'Rs 711.00'. `None` -> 'pata nahi'.

    Hand-rolled on purpose: this must produce identical bytes in Python and be readable on a
    phone with no locale data. Lakh/crore grouping is 2-2-3, not 3-3-3.
    """
    if x is None:
        return "pata nahi"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "pata nahi"
    neg = v < 0
    v = abs(v)
    whole = int(v)
    frac = f"{v - whole:.{decimals}f}"[2:] if decimals else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    out = f"Rs {s}" + (f".{frac}" if decimals else "")
    return ("-" + out) if neg else out


def pct(x, decimals: int = 2) -> str:
    """PURE: '+12.50%' / '0.81%'. `None` -> 'pata nahi'."""
    if x is None:
        return "pata nahi"
    try:
        return f"{float(x):.{decimals}f}%"
    except (TypeError, ValueError):
        return "pata nahi"


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# ------------------------------------------------------------------ freshness (PURE core)
def artifact_as_of(doc: dict):
    """PURE: an artifact's OWN timestamp string, copied VERBATIM. Never now().

    Order: `generated` (the repo's engine convention) -> `updated_at` (the owner-edited stores)
    -> `timestamp` -> `_meta.last_verified`. Returns None when the artifact dates nothing --
    which is itself reportable, not something to paper over with the current time.
    """
    if not isinstance(doc, dict):
        return None
    for key in ("generated", "updated_at", "timestamp"):
        v = doc.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    v = (doc.get("_meta") or {}).get("last_verified")
    return v.strip() if isinstance(v, str) and v.strip() else None


def _parse_age_days(as_of: str, now: datetime):
    """PURE: whole days between an artifact's own timestamp and `now`. None if unparseable."""
    if not as_of:
        return None
    txt = as_of.strip().replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(txt, fmt)
        except ValueError:
            continue
        return max(0, (now - dt).days)
    return None


def _health_row(health: dict, rel_path: str):
    for row in ((health or {}).get("artifacts") or {}).get("detail") or []:
        if row.get("file") == rel_path:
            return row
    return None


def freshness(rel_path: str, doc, health: dict, now: datetime = None) -> dict:
    """PURE: the Freshness sub-object every value-bearing block carries.

    `doc` is the already-loaded artifact (or None when the file is absent). Thresholds come
    from system_health (which sources them from engine_registry) so Dart never forks the
    repo's definition of "too old"; unregistered files fall back to 2/4 and SAY SO.
    """
    now = now or datetime.now()
    row = _health_row(health, rel_path)
    fresh_days = _num((row or {}).get("fresh_days"))
    warn_days = _num((row or {}).get("warn_days"))
    if fresh_days is None or warn_days is None:
        fresh_days, warn_days = DEFAULT_FRESH_DAYS, DEFAULT_WARN_DAYS
        threshold_source = f"default({DEFAULT_FRESH_DAYS}/{DEFAULT_WARN_DAYS})"
    else:
        threshold_source = "system_health"

    if doc is None:
        return {"file": rel_path, "as_of": None, "age_days": None,
                "fresh_days": int(fresh_days), "warn_days": int(warn_days),
                "status": "MISSING", "threshold_source": threshold_source}

    as_of = artifact_as_of(doc)
    age = _parse_age_days(as_of, now)
    if age is None:
        # The file exists but dates nothing we can read. "Cannot prove fresh" is STALE, not
        # FRESH -- the conservative direction is the honest one here.
        status = "STALE"
    elif age <= fresh_days:
        status = "FRESH"
    elif age <= warn_days:
        status = "WARNING"
    else:
        status = "STALE"
    return {"file": rel_path, "as_of": as_of, "age_days": age,
            "fresh_days": int(fresh_days), "warn_days": int(warn_days),
            "status": status, "threshold_source": threshold_source}


def stale_prefix(short: str, fr: dict) -> str:
    """PURE: past warn_days, prefix the age -- and STILL show the number (contract #2)."""
    if fr.get("status") == "STALE" and short:
        age = fr.get("age_days")
        n = f"{age} din" if age is not None else "kitne din"
        return f"STALE: {n} purana - {short}"
    return short


# ------------------------------------------------------------------ answer builders (PURE)
# Each builder: (reports) -> (short|None, detail[], sources[]). `None` short == GAP: the answer
# renders "pata nahi - {file} pending" and carries NO number.

def _a_networth(r):
    nw = r.get("networth")
    total = _num((nw or {}).get("total"))
    if total is None:
        return None, [], [{"file": SOURCE_FILES["networth"], "field": "total"}]
    b = (nw or {}).get("breakdown") or {}
    eq = _num((b.get("equity") or {}).get("value"))
    mf = _num((b.get("mutual_funds") or {}).get("value"))
    us = _num((b.get("us_stocks") or {}).get("value"))
    short = (f"{inr(total)} - equity {inr(eq)[3:]} / MF {inr(mf)[3:]} / US {inr(us)[3:]}.")
    detail = [f"Equity {inr(eq)} ({pct((b.get('equity') or {}).get('pct'), 1)}), "
              f"MF {inr(mf)} ({pct((b.get('mutual_funds') or {}).get('pct'), 1)}), "
              f"US {inr(us)} ({pct((b.get('us_stocks') or {}).get('pct'), 1)}).",
              "Har sleeve ki apni vintage hoti hai - ye total us din ka hai jo upar likha hai."]
    return short, detail, [{"file": SOURCE_FILES["networth"], "field": "total"},
                           {"file": SOURCE_FILES["networth"], "field": "breakdown"}]


def _a_monthly_sip(r):
    inc = r.get("income")
    amt = _num(((inc or {}).get("sip") or {}).get("amount"))
    if amt is None:
        return None, [], [{"file": SOURCE_FILES["income"], "field": "sip.amount"}]
    running, paused = [], []
    for mf in ((r.get("assets") or {}).get("mf") or []):
        a = _num(mf.get("sip_amount")) or 0
        name = str(mf.get("name") or mf.get("key") or "?")
        if a > 0:
            running.append(f"{name} {inr(a)[3:]}")
        elif mf.get("sip_paused_until"):
            paused.append(f"{name} {inr(mf.get('sip_amount_when_resumed'))[3:]} "
                          f"PAUSED ({mf.get('sip_paused_until')} tak)")
    short = f"{inr(amt)}/mo ja raha hai" + (" - " + " + ".join(running) if running else "") + "."
    detail = []
    if paused:
        detail.append("Paused: " + "; ".join(paused) + ".")
    detail.append("Ye figure income.json ka hai; fund-wise break-up assets.json se.")
    return short, detail, [{"file": SOURCE_FILES["income"], "field": "sip.amount"},
                           {"file": SOURCE_FILES["assets"], "field": "mf[].sip_amount"}]


def _a_dividend_now(r):
    dr = r.get("dividend_roadmap")
    cs = (dr or {}).get("current_state") or {}
    m = _num(cs.get("monthly_dividend"))
    if m is None:
        return None, [], [{"file": SOURCE_FILES["dividend_roadmap"],
                           "field": "current_state.monthly_dividend"}]
    a = _num(cs.get("annual_dividend"))
    nodata = _num(((dr or {}).get("dividend_data_quality") or {}).get("no_data"))
    short = f"{inr(m)}/mahina aa raha hai ({inr(a)}/saal)."
    detail = [f"Yield-on-cost {pct(cs.get('yield_on_cost'))}."]
    if nodata:
        detail.append(f"{int(nodata)} stocks ka dividend data nahi - unka contribution Rs 0 mana gaya hai.")
    return short, detail, [{"file": SOURCE_FILES["dividend_roadmap"],
                            "field": "current_state.monthly_dividend"},
                           {"file": SOURCE_FILES["dividend_roadmap"],
                            "field": "dividend_data_quality.no_data"}]


def _a_goal_progress(r):
    dr = r.get("dividend_roadmap")
    p = _num((dr or {}).get("progress_pct"))
    if p is None:
        return None, [], [{"file": SOURCE_FILES["dividend_roadmap"], "field": "progress_pct"}]
    tgt = _num((dr or {}).get("target_monthly"))
    gap = _num((dr or {}).get("gap_remaining"))
    nxt = ((dr or {}).get("next_milestone") or {}).get("name")
    short = f"{pct(p)} - target {inr(tgt)}/mo, gap {inr(gap)}/mo."
    detail = [f"Agla milestone: {nxt}." if nxt else "Agla milestone artifact mein nahi hai."]
    return short, detail, [{"file": SOURCE_FILES["dividend_roadmap"], "field": "progress_pct"},
                           {"file": SOURCE_FILES["dividend_roadmap"], "field": "gap_remaining"}]


def _a_years_to_goal_25k(r):
    lg = ((r.get("goal_timeline") or {}).get("years_ledger") or {})
    base = lg.get("baseline") or {}
    det = _num(base.get("years_det"))
    if det is None:
        return None, [], [{"file": SOURCE_FILES["goal_timeline"],
                           "field": "years_ledger.baseline.years_det"}]
    mc = base.get("years_mc") or {}
    short = base.get("headline_str") or f"{det} saal."
    detail = [lg.get("basis_str") or "",
              f"Monte-Carlo band: P10 {mc.get('p10')} / P50 {mc.get('p50')} / P90 {mc.get('p90')} saal "
              f"({mc.get('pct_paths_reached')}% paths pahunchte hain)."]
    top = [row for row in (lg.get("rows") or []) if row.get("years_delta") is not None]
    for row in top[:3]:
        detail.append(f"{row['years_delta_str']}: {row['label_str']} {row.get('effort_str', '')}".strip())
    if lg.get("closing_str"):
        detail.append(lg["closing_str"])
    if base.get("age_at_goal") is None:
        detail.append("Umar nahi dikha rahe: income.json mein owner.birth_year set nahi hai "
                      "(prose se umar nikalna Rule #1 ke khilaf hai).")
    return short, [d for d in detail if d], [
        {"file": SOURCE_FILES["goal_timeline"], "field": "years_ledger.baseline"},
        {"file": SOURCE_FILES["goal_timeline"], "field": "years_ledger.rows[]"}]


def _a_sell_what(r):
    pe = r.get("position_engine")
    counts = (pe or {}).get("counts") or {}
    if not counts:
        return None, [], [{"file": SOURCE_FILES["position_engine"], "field": "counts"}]
    order = ("EXIT", "REPLACE", "TRIM", "ADD", "WATCH", "HOLD")
    short = shown_counts({k: counts[k] for k in order if _num(counts.get(k))}) + "."
    ha = (r.get("holding_actions") or {})
    detail = []
    if ha.get("counts"):
        detail.append(f"Doosri jaanch (holding_actions): {shown_counts(ha.get('counts'))}.")
    detail.append("Ye sirf fixed rules ka nateeja hai, salah nahi. System koi order nahi lagata.")
    detail.append("Price ka koi andaaza nahi hai. Aapke paas kya hai, ye broker app se hi pakka hota hai.")
    return short, detail, [{"file": SOURCE_FILES["position_engine"], "field": "counts"},
                           {"file": SOURCE_FILES["holding_actions"], "field": "counts"}]


def _a_next_dividend(r, today: datetime = None):
    cal = r.get("dividend_salary_calendar")
    months = (cal or {}).get("months") or []
    if not months:
        return None, [], [{"file": SOURCE_FILES["dividend_salary_calendar"], "field": "months[]"}]
    today = today or datetime.now()
    ordered = sorted(months, key=lambda m: int(m.get("month_num") or 0))
    nxt = None
    for offset in range(0, 12):
        want = ((today.month - 1 + offset) % 12) + 1
        cand = next((m for m in ordered if int(m.get("month_num") or 0) == want), None)
        if cand and (_num(cand.get("amount")) or 0) > 0:
            nxt = cand
            break
    if nxt is None:
        return None, ["Kisi bhi mahine ka projected amount 0 hai."], [
            {"file": SOURCE_FILES["dividend_salary_calendar"], "field": "months[]"}]
    contribs = sorted((nxt.get("contributors") or []),
                      key=lambda c: -(_num(c.get("amount")) or 0))[:3]
    short = (f"{nxt.get('month')}: ~{inr(nxt.get('amount'))} - "
             + ", ".join(f"{c.get('symbol')} {inr(c.get('amount'))[3:]}" for c in contribs) + ".")
    # DO NOT relay dividend_salary_calendar's own honesty.label verbatim: it is prose owned
    # by another engine (currently "PATTERN-BASED PROJECTION, NOT A GUARANTEE"), and that
    # exact wording crashed this module on every single run for the words "NOT A" negating
    # "GUARANTEE" - shared.honesty_guard's \bguaranteed?\b pattern has no concept of
    # negation. This module authors its OWN safe phrasing of the same fact instead of
    # trusting a foreign file's wording to always pass a firewall it does not know about.
    detail = ["Pattern-based projection hai - pichle record se anumaan, company ise "
              "badal sakti hai.",
              f"Saal bhar ka anumaan {inr(cal.get('annual_expected'))}, "
              f"average {inr(cal.get('avg_month'))}/mahina."]
    hc = r.get("holdings_calendar") or {}
    ev = [e for e in (hc.get("events") or []) if (e.get("days") is not None and e["days"] >= 0)]
    if ev:
        e = sorted(ev, key=lambda x: x["days"])[0]
        detail.append(f"{e.get('symbol')} {e.get('type')} {e.get('date')} "
                      f"({e.get('days')} din)."
                      + (" Is date se pehle rakhe shares ko ye dividend milta hai."
                         if e.get("type") == "ex_dividend" else ""))
    for g in (cal.get("data_gaps") or [])[:3]:
        detail.append(str(g))
    return short, detail, [{"file": SOURCE_FILES["dividend_salary_calendar"], "field": "months[]"},
                           {"file": SOURCE_FILES["holdings_calendar"], "field": "events[]"}]


def _a_edge_truth(r):
    dip = r.get("dip_hold_oos")
    rows = (dip or {}).get("results") or []
    row3 = next((x for x in rows if abs(float(x.get("target_pct") or 0) - 3.0) < 1e-9), None)
    if not row3:
        return None, [], [{"file": SOURCE_FILES["dip_hold_oos"], "field": "results[target_pct=3]"}]
    full, half = row3.get("full") or {}, row3.get("second_half") or {}
    v = ((r.get("forward_test_verdict") or {}).get("verdict") or {})
    gate = v.get("gate_met")
    # forward_test_verdict.json's own what_is_missing can say
    # "FALSIFIED - a matched RANDOM entry beats this edge". That shows in `detail` below, but
    # it is the most important fact, so the HEADLINE (the main phone-readable text) must lead
    # with it.
    falsified = any("FALSIFIED" in str(m) for m in (v.get("what_is_missing") or []))
    short = (f"{'FALSIFIED - ' if falsified else ''}dip -> +3% isolated measurement: "
             f"{full.get('win_rate_pct')}% full / {half.get('win_rate_pct')}% recent half, "
             f"{full.get('trades')} OOS trades. Paper-only.")
    detail = [f"Recent half: net {pct(half.get('net_pct_per_trade'), 3)} per trade, "
              f"~{half.get('avg_days_to_resolve')} din mein resolve.",
              "Paper test: " + ("abhi poora nahi hua, sirf paper pe." if gate is False
                                else f"gate_met={gate}.")]
    detail.extend(str(m) for m in (v.get("what_is_missing") or [])[:3])
    detail.append("Yahan test kiye kisi bhi trading rule ne random entry se behtar nahi kiya.")
    return short, detail, [
        {"file": SOURCE_FILES["dip_hold_oos"], "field": "results[target_pct=3]"},
        {"file": SOURCE_FILES["forward_test_verdict"], "field": "verdict.gate_met"}]


def _a_overlap(r):
    """Fund/direct-equity concentration - engines/analysis/lookthrough_overlap.json
    (MONTHLY). Only REAL findings (same-category concentration, an index fund's exact
    constituent overlap) reach the phone; the fund-pair NAV-correlation PROXY never
    does - a bare '0.94' on a phone screen with no room for its disclaimer would read
    as a holdings-overlap number, exactly the confusion /overlap's two-section layout
    exists to prevent. Structure only - never a switch/sell call (Rule #65)."""
    d = r.get("lookthrough_overlap")
    if d is None:
        return None, [], [{"file": SOURCE_FILES["lookthrough_overlap"],
                           "field": "category_concentration"}]
    cats = ((d.get("category_concentration") or {}).get("by_category")) or []
    multi = [c for c in cats if c.get("is_multi_fund")]
    idx = [i for i in (d.get("index_fund_overlap") or [])
          if i.get("status") == "OK" and i.get("overlap_count")]
    if not multi:
        short = "Koi ek category MF sleeve pe haavi nahi - concentration nahi mila."
    else:
        top = max(multi, key=lambda c: c.get("pct_of_mf_sleeve") or 0)
        short = (f"{top.get('pct_of_mf_sleeve')}% MF sleeve ek hi category mein "
                f"({top.get('category_label')}, {top.get('fund_count')} funds).")
    detail = []
    for i in idx[:1]:
        detail.append(f"{i['fund_key']}: aapke {i['overlap_count']} direct stocks "
                      f"already isi index mein hain (real overlap, index constituents).")
    detail.append("Structure hi hai - kisi fund ko badalne ki salah nahi (Rule #65). "
                  "Poora breakdown /overlap pe.")
    return short, detail, [{"file": SOURCE_FILES["lookthrough_overlap"],
                            "field": "category_concentration.by_category"},
                           {"file": SOURCE_FILES["lookthrough_overlap"],
                            "field": "index_fund_overlap"}]


def _a_mf_leak(r):
    """Direct vs Regular expense-leak check - engines/strategy/mf_leak.json (WEEKLY).
    States the fact only; the switch itself stays the owner's own call (Rule #65)."""
    d = r.get("mf_leak")
    if d is None:
        return None, [], [{"file": SOURCE_FILES["mf_leak"], "field": "n_regular"}]
    n_reg = _num(d.get("n_regular")) or 0
    unknown = d.get("value_unknown_funds") or []
    leak = _num(d.get("annual_leak_now"))
    if n_reg <= 0:
        short = "Koi Regular-plan fund nahi - Direct/Regular fee-leak Rs 0."
    elif unknown and (leak is None or leak == 0):
        # annual_leak_now sums only KNOWN-value regular funds, so it reads a clean 0.0 even
        # when a regular fund's value (and so its leak) is unknown. "Rs 0" here would claim
        # zero leak when it is unmeasured (Rule #30: UNKNOWN is never 0).
        short = (f"{n_reg} Regular-plan fund - fee-leak amount UNKNOWN "
                f"({', '.join(unknown)}: value not captured).")
    elif unknown:
        short = (f"{n_reg} Regular-plan fund - fee-leak >= {inr(leak)}/saal (floor, "
                f"{len(unknown)} fund's value still unknown).")
    else:
        leak_txt = inr(leak) if leak is not None else "pata nahi"
        short = f"{n_reg} Regular-plan fund - fee-leak {leak_txt}/saal."
    detail = []
    # only add the unknown-funds line when `short` did not already name them (the floor
    # case names a COUNT, not the funds; the all-unknown case above already names them)
    if unknown and not (leak is None or leak == 0):
        detail.append(f"Value UNKNOWN, leak quantify nahi ho saka: {', '.join(unknown)}.")
    detail.append("Ye sirf fee-leak fact hai, switch karna khud ka faisla hai (Rule #65). "
                  "Poora breakdown /funds pe.")
    return short, detail, [{"file": SOURCE_FILES["mf_leak"], "field": "n_regular"},
                           {"file": SOURCE_FILES["mf_leak"], "field": "annual_leak_now"}]


def _a_mf_rot(r):
    """Per-fund divergence vs its own history + peers - mf_rot_monitor.json (WEEKLY).
    Only the pre-digested look_at_these summary reaches the phone (never a per-fund
    score table - too much for one phone screen); the ARTIFACT's own attention_note is
    relayed verbatim so this answer can never drift from what the engine actually
    claims. Monitoring only, never a sell/buy call (Rule #65)."""
    d = r.get("mf_rot_monitor")
    if d is None:
        return None, [], [{"file": SOURCE_FILES["mf_rot_monitor"], "field": "look_at_these"}]
    look = d.get("look_at_these") or []
    if not look:
        short = "Koi fund apni history/peers se unusually alag nahi lag raha (monitoring only)."
    else:
        short = (f"{len(look)} fund{'s' if len(look) != 1 else ''} apne history/peers se "
                f"unusual lag rahe: {', '.join(look)}.")
    detail = [str(d.get("attention_note") or
                 "A high attention score is a prompt to look, not a reason to sell."),
             "Monitoring only - koi buy/sell call nahi (Rule #65). Poora breakdown /funds pe."]
    return short, detail, [{"file": SOURCE_FILES["mf_rot_monitor"], "field": "look_at_these"}]


def _a_data_fresh(r):
    h = r.get("system_health")
    score = _num((h or {}).get("health_score"))
    if score is None:
        return None, [], [{"file": SOURCE_FILES["system_health"], "field": "health_score"}]
    arts = (h or {}).get("artifacts") or {}
    short = (f"{int(score)}/100 {h.get('verdict')} - {arts.get('fresh')}/{arts.get('total')} "
             "artifacts fresh.")
    detail = []
    if arts.get("stale"):
        detail.append("Stale: " + ", ".join(str(s) for s in arts["stale"]) + ".")
    if h.get("honest_statement"):
        detail.append(str(h["honest_statement"]))
    detail.append("Ye health snapshot khud bhi purana ho sakta hai - iski apni date upar hai.")
    return short, detail, [{"file": SOURCE_FILES["system_health"], "field": "health_score"},
                           {"file": SOURCE_FILES["system_health"], "field": "artifacts"}]


# id, q_hi, q_en, primary artifact (whose freshness the answer inherits), builder
ANSWER_SPECS = (
    ("networth", "Total kitna hai?", "What is my net worth?", "networth", _a_networth),
    ("monthly_sip", "Har mahine kitna ja raha hai?", "How much am I investing monthly?",
     "income", _a_monthly_sip),
    ("dividend_now", "Dividend kitna aa raha hai?", "What dividend am I earning now?",
     "dividend_roadmap", _a_dividend_now),
    ("goal_progress", "Goal se kitna door?", "How far from the goal?",
     "dividend_roadmap", _a_goal_progress),
    ("years_to_goal_25k", "Kitne saal lagenge?", "How many years to Rs 25,000/mo?",
     "goal_timeline", _a_years_to_goal_25k),
    ("sell_what", "Kaunse holdings dekhne chahiye?", "Which holdings need a look?",
     "position_engine", _a_sell_what),
    ("next_dividend", "Agla dividend kab, kitna?", "When is the next dividend?",
     "dividend_salary_calendar", _a_next_dividend),
    ("edge_truth", "System paisa bana raha hai?", "Is the system making money?",
     "dip_hold_oos", _a_edge_truth),
    ("data_fresh", "Ye numbers fresh hain?", "Are these numbers fresh?",
     "system_health", _a_data_fresh),
    ("overlap", "Mera diversification asli hai?", "Is my diversification real?",
     "lookthrough_overlap", _a_overlap),
    ("mf_leak", "Koi fund fee leak kar raha hai?", "Is any fund leaking fees?",
     "mf_leak", _a_mf_leak),
    ("mf_rot", "Koi fund unusual behave kar raha hai?", "Is any fund behaving unusually?",
     "mf_rot_monitor", _a_mf_rot),
)


# ------------------------------------------------------------------ Rule #65 firewall
def _guard_check(texts: list) -> list:
    """[{field, index, preview, patterns}] for every string in `texts` that trips the
    honesty guard. Empty list = every string is clean. Reports, never raises - callers
    decide what to degrade (see _apply_guard below)."""
    hits = []
    for i, t in enumerate(texts):
        pats = find_direction_claims(t)
        if pats:
            hits.append({"index": i, "preview": str(t)[:120], "patterns": pats})
    return hits


def _apply_guard(short, detail):
    """Enforce Rule #65 WITHOUT letting one bad string crash the whole pack (the actual
    root cause of answer_pack.json never existing: a single upstream engine's honestly-
    worded disclaimer - 'NOT A GUARANTEE' - tripped shared.honesty_guard, which has no
    concept of negation, and an unguarded assert_no_direction_claims() call took every
    other answer down with it on every run).

    Every one of the 13 source files this pack reads is prose some OTHER engine composes.
    A future wording change anywhere in any of
    them must degrade AT MOST the one answer that carries it - never the artifact itself.

    Returns (short, detail, blocked) where `blocked` is None (clean) or a disclosure list
    naming exactly what was withheld and why - never silently dropped, never silently
    shown. A hit in `short` blocks the WHOLE answer (short is the primary rendered
    content); a hit only in `detail` drops just those lines and keeps the rest.
    """
    if short is not None:
        hit = _guard_check([short])
        if hit:
            return None, [], [{"field": "short", **hit[0]}]
    clean_detail, blocked = [], []
    for i, t in enumerate(detail or []):
        h = _guard_check([t])
        if h:
            blocked.append({"field": "detail", "index": i, **{k: v for k, v in h[0].items()
                                                                if k != "index"}})
        else:
            clean_detail.append(t)
    return short, clean_detail, (blocked or None)


# ------------------------------------------------------------------ assembly
def build_answers(reports: dict, health: dict, now: datetime = None) -> list:
    """PURE: the answers[] array from PRE-LOADED artifacts. No disk, no network."""
    now = now or datetime.now()
    out = []
    for aid, q_hi, q_en, primary_key, fn in ANSWER_SPECS:
        rel = SOURCE_FILES[primary_key]
        fr = freshness(rel, reports.get(primary_key), health, now)
        short, detail, sources = fn(reports)
        detail = [str(d) for d in (detail or [])]
        short, detail, guard_blocked = _apply_guard(short, detail)

        if guard_blocked and short is None:
            # the PRIMARY string tripped the guard - degrade the whole answer, loudly.
            # Distinct from GAP: this is not "no data", it is "data present, but this
            # module's own safety firewall would not let it be shown verbatim".
            status = "BLOCKED"
            short = f"pata nahi (Rule #65 firewall trip) - {rel} ki wording check karo"
        elif short is None:
            status = "GAP"
            short = f"pata nahi - {rel} pending"
            detail = detail + ["Koi number nahi dikhaya ja raha (Rule #30): "
                               "artifact ya field maujood nahi hai."]
        else:
            short = stale_prefix(short, fr)
            status = "OK" if fr["status"] in ("FRESH", "WARNING") else "STALE"
            if fr["status"] == "MISSING":
                status = "GAP"
        answer = {"id": aid, "q_hi": q_hi, "q_en": q_en, "short": short,
                  "detail": detail, "sources": list(sources or []), "freshness": fr,
                  "status": status}
        if guard_blocked:
            answer["guard_blocked"] = guard_blocked
        # belt-and-braces: after all degradation above, nothing published may still trip
        # the guard. This can only fire on a logic error above, never in normal operation -
        # if it does, fail loud rather than publish unsafe text.
        for text in [answer["short"], *answer["detail"]]:
            if find_direction_claims(text):
                raise AssertionError(
                    f"_apply_guard let a banned phrase through for {aid!r}: {text!r}")
        out.append(answer)
    return out


def load_reports(root: str = None) -> dict:
    """Read every source artifact once. A missing file becomes None (never {}), so the
    difference between 'absent' and 'present but empty' survives into the freshness block."""
    root = root or _ROOT
    return {k: read_json(os.path.join(root, rel), None) for k, rel in SOURCE_FILES.items()}


def build(write: bool = True, reports: dict = None, now: datetime = None) -> dict:
    reports = reports if reports is not None else load_reports()
    now = now or datetime.now()
    answers = build_answers(reports, reports.get("system_health") or {}, now)
    try:
        from shared.canonical import meta_block
        meta = meta_block("derived", "engines/advisor/answer_pack.py")
    except Exception:
        meta = {"artifact_type": "derived", "generated_by": "engines/advisor/answer_pack.py"}
    gaps = [a["id"] for a in answers if a["status"] == "GAP"]
    stale = [a["id"] for a in answers if a["status"] == "STALE"]
    blocked = [a["id"] for a in answers if a["status"] == "BLOCKED"]
    ok = len(answers) - len(gaps) - len(stale) - len(blocked)
    generated_str = now.strftime("%Y-%m-%d %H:%M")
    out = {
        "_meta": meta,
        "generated": generated_str,
        # TWO staleness clocks, both exposed (Rule #1/#65 - a phone app must never have to
        # compute either one itself): per-answer `freshness` is the SOURCE artifact's own
        # clock; `pack_freshness` is THIS pack's own build clock. They can diverge - if the
        # daily cron stops running (exactly what this module's crash caused), every nested
        # `freshness.status` still reads FRESH (frozen at the last successful build) while
        # the pack itself silently goes stale. pack_freshness.generated is that signal.
        "pack_freshness": {"generated": generated_str,
                          "note": ("Ye answer_pack khud kab bana tha. Har answer ke andar "
                                  "'freshness' uske SOURCE artifact ki apni date hai - "
                                  "alag cheez. Agar cron rukk gaya to yeh (pack ki apni "
                                  "date) purani ho jayegi even though har source FRESH "
                                  "dikhta rahega.")},
        "answers": answers,
        "counts": {"total": len(answers), "ok": ok, "stale": len(stale), "gap": len(gaps),
                   "blocked": len(blocked)},
        "gap_ids": gaps,
        "stale_ids": stale,
        "blocked_ids": blocked,
        "note": ("Pre-rendered answers. Every string is built HERE so no renderer (web, Telegram, "
                 "phone) formats a number or learns a canonical field path. Freshness is "
                 "per-artifact, thresholds are shipped from system_health, a stale answer still "
                 "shows its number, a missing input says 'pata nahi' instead of guessing, and a "
                 "source string that trips this module's own Rule #65 firewall blocks only that "
                 "one answer - never the whole pack (Rules #1/#30/#65/#67)."),
        "sources": dict(SOURCE_FILES),
    }
    # Structured render-layer: same numbers, shaped so a screen can lay them out
    # instead of printing paragraphs. Never fatal - a phone must still get its
    # answers if this block fails to assemble (Rule #30: degrade, never fabricate).
    try:
        from engines.advisor.pack_view import build_view
        out["view"] = build_view(reports, answers, inr)
    except Exception as exc:  # pragma: no cover - defensive
        out["view"] = {"error": f"view layer nahi bana: {exc}"}
    if write:
        write_json(output_path("answer_pack.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    c = out["counts"]
    print(f"ANSWER PACK ({out['generated']} IST) - {c['total']} answers "
          f"({c['ok']} OK / {c['stale']} STALE / {c['gap']} GAP / {c.get('blocked',0)} BLOCKED)")
    for a in out["answers"]:
        fr = a["freshness"]
        print(f"  [{a['status']:4}] {a['id']:18} {a['short']}")
        print(f"         ^ {fr['file']} · as_of {fr['as_of']} · {fr['age_days']}d "
              f"(fresh<={fr['fresh_days']}/warn<={fr['warn_days']}, {fr['threshold_source']})")


if __name__ == "__main__":
    _print(build())
