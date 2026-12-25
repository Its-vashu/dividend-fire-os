"""
CONTRIBUTION LEDGER — what SIP is CONFIGURED vs what is ACTUALLY RUNNING, plus a dated
watchdog for a paused SIP that nothing else in the repo was ever going to resume.

WHY THIS EXISTS
---------------
A paused SIP in assets.json looks like this:

    "sip_paused_until": "2027-02-28",
    "sip_amount_when_resumed": 1000.0

and NOTHING read either field. Not an engine, not a template, not the brief. So the
contribution was set to silently not resume on that date with no reminder anywhere —
and contribution is the one lever this repo calls binding (income.json -> sip.amount feeds
goal_timeline). A paused SIP that nobody resumes is the cheapest possible way to lose years.

WHAT IT DOES
------------
  * splits every MF row into RUNNING (debiting today) vs PAUSED (configured, not debiting)
    vs RESUME_OVERDUE (the resume date passed and the SIP is STILL zero) vs IDLE;
  * RECONCILES the running total against the canonical monthly_sip KPI (Rule #67), so the
    class of bug where income.json claims a SIP that no engine has ever verified
    fails loudly instead of quietly overstating contributions;
  * runs a dated WATCHDOG: NOTICE at 30 days to resume, URGENT at 7, OVERDUE after.

HONEST (Rule #65): pure arithmetic over two local stores. No forecast, no market view, no
network. "Rupees forgone" is months x amount, not a projection of what they'd have grown to
— that question belongs to goal_timeline, which is canonical for years-to-goal.

Rule #67: this artifact is canonical-adjacent. It READS canonical monthly_sip rather than
recomputing it, and never republishes a SIP figure under the canonical field's name.
READ-ONLY on assets.json and income.json — this engine never writes a store.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

LEAD_DAYS_NOTICE = 30    # <= 30 days to the resume date -> raise a NOTICE
LEAD_DAYS_URGENT = 7     # <= 7  days -> URGENT (act now: the debit needs setting up)


def _f(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------- PURE core
def parse_date(s):
    """'YYYY-MM-DD' -> date, else None. Never raises — a junk store value must not be able
    to crash the watchdog into silence (silence is the failure mode we are fixing)."""
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def classify_sip_row(row: dict, today: date) -> dict:
    """One MF row -> its contribution status on `today`.

    sip_amount is the truth of what DEBITS today; sip_paused_until / sip_amount_when_resumed
    describe money that is configured but currently switched off. A row that claims both is a
    store contradiction: we count sip_amount (the debit) and flag it rather than guessing.
    """
    sip = _f(row.get("sip_amount"))
    resume_amt = _f(row.get("sip_amount_when_resumed"))
    raw_until = row.get("sip_paused_until")
    until = parse_date(raw_until)
    conflicts = []
    if raw_until and until is None:
        conflicts.append(f"sip_paused_until is unparseable ({raw_until!r}) — pause ignored")

    if until is None:
        status = "RUNNING" if sip > 0 else "IDLE"
        running, paused, days = sip, 0.0, None
    else:
        days = (until - today).days
        if days > 0:                                  # still inside the pause window
            status = "PAUSED"
            running, paused = sip, resume_amt
            if sip > 0:
                conflicts.append(
                    f"row is marked paused until {raw_until} but sip_amount is {sip} — "
                    "the store contradicts itself")
            if resume_amt <= 0:
                conflicts.append(
                    "paused, but sip_amount_when_resumed is missing/zero — resume amount "
                    "unknown, NOT assumed")
        elif sip > 0:                                 # the pause ended and money is flowing
            status, running, paused = "RUNNING", sip, 0.0
        else:                                         # the pause ended and nobody resumed it
            status, running, paused = "RESUME_OVERDUE", 0.0, resume_amt

    return {
        "key": row.get("key"),
        "name": row.get("name") or row.get("key"),
        "status": status,
        "running_inr": round(running, 2),
        "paused_inr": round(paused, 2),
        "resume_on": raw_until if until else None,
        "days_to_resume": days,
        "conflicts": conflicts,
    }


def build_ledger(assets: dict, today: date) -> dict:
    """CONFIGURED vs RUNNING across every MF row."""
    rows = [classify_sip_row(r, today) for r in (assets or {}).get("mf", []) or []]
    running = round(sum(r["running_inr"] for r in rows), 2)
    paused = round(sum(r["paused_inr"] for r in rows), 2)
    configured = round(running + paused, 2)
    return {
        "rows": rows,
        "running_monthly_inr": running,
        "paused_monthly_inr": paused,
        "configured_monthly_inr": configured,
        "paused_share_pct": round(paused / configured * 100, 1) if configured > 0 else 0.0,
    }



def whole_months(days: int) -> int:
    """Whole 30-day months left in a pause window. Deliberately crude and labelled as such —
    it counts missed DEBITS, not what those debits would have grown into."""
    return max(0, int(days) // 30)


def forgone_until_resume(rows: list) -> float:
    """Rupees that will NOT be contributed between today and the resume date.

    Plain arithmetic: whole months remaining x the paused monthly amount. Rule #65 — the
    "what would it have become" question belongs to goal_timeline, not to this engine.
    """
    total = 0.0
    for r in rows:
        if r["status"] == "PAUSED" and r["days_to_resume"] is not None:
            total += whole_months(r["days_to_resume"]) * r["paused_inr"]
    return round(total, 2)


# ----------------------------------------------------------------- reconciliation (Rule #67)
def reconcile(running_inr, canonical_inr, tol: float = 1.0) -> dict:
    """The ledger's ACTUALLY-RUNNING total vs the canonical monthly_sip KPI.

    This guards against income.json advertising a SIP that no engine has ever verified
    against the broker, which overstates the binding lever. A drift here means one of the two is stale — surface it, never average them.
    """
    running = round(_f(running_inr), 2)
    if canonical_inr is None:
        return {
            "status": "UNKNOWN",
            "ledger_running_monthly_inr": running,
            "canonical_monthly_sip": None,
            "delta_inr": None,
            "note": "canonical monthly_sip unreadable - no delta invented (Rule #30)",
        }
    canonical = round(_f(canonical_inr), 2)
    delta = round(running - canonical, 2)
    return {
        "status": "RECONCILED" if abs(delta) <= tol else "DRIFT",
        "ledger_running_monthly_inr": running,
        "canonical_monthly_sip": canonical,
        "delta_inr": delta,
        "note": ("ledger (assets.json sip_amount) vs canonical KPI monthly_sip "
                 "(income.json -> sip.amount). DRIFT = one of the two is stale."),
    }


# ----------------------------------------------------------------- the watchdog
_LEVEL_RANK = {"NOTICE": 1, "URGENT": 2, "OVERDUE": 3}


def watchdog(rows: list, today: date) -> dict:
    """Dated alarm for every paused SIP: NOTICE at 30 days out, URGENT at 7, OVERDUE after.

    Paused rows stay on the watchlist even while quiet, so the resume date is ALWAYS visible.
    A watchdog that only exists inside its final 30 days is one stale cron away from silence,
    which is the exact failure this engine was built to end.
    """
    watchlist, firing = [], []
    for r in rows:
        if r["status"] not in ("PAUSED", "RESUME_OVERDUE"):
            continue
        days, amt, due, name = r["days_to_resume"], r["paused_inr"], r["resume_on"], r["name"]
        if r["status"] == "RESUME_OVERDUE":
            level = "OVERDUE"
            msg = (f"OVERDUE: {name} SIP of Rs {amt:,.0f}/mo was due to resume on {due} "
                   f"({abs(days or 0)} days ago) and is STILL not running. Restart it in the "
                   f"broker app, then update assets.json + income.json.")
        else:
            level = ("URGENT" if days <= LEAD_DAYS_URGENT else
                     "NOTICE" if days <= LEAD_DAYS_NOTICE else None)
            verb = "Set the debit up now" if level == "URGENT" else "Diarise the restart"
            msg = (f"{name} SIP of Rs {amt:,.0f}/mo resumes on {due} - {days} days away. "
                   f"{verb}; nothing else in this repo will do it for you.")
        item = {"key": r["key"], "name": name, "amount_inr": amt, "due_date": due,
                "days_to_resume": days, "level": level, "message": msg}
        watchlist.append(item)
        if level:
            firing.append(item)

    watchlist.sort(key=lambda i: (i["days_to_resume"] if i["days_to_resume"] is not None else 10**6))
    firing.sort(key=lambda i: -_LEVEL_RANK[i["level"]])
    worst = max((i["level"] for i in firing), key=lambda lv: _LEVEL_RANK[lv], default=None)
    due_dates = [i["due_date"] for i in watchlist if i["due_date"]]
    return {
        "alarm": bool(firing),
        "level": worst,
        "lead_days": {"notice": LEAD_DAYS_NOTICE, "urgent": LEAD_DAYS_URGENT},
        "next_due_date": min(due_dates) if due_dates else None,
        "firing": firing,
        "watchlist": watchlist,
    }


# ----------------------------------------------------------------- gather + build
def _canonical_sip():
    """The canonical monthly_sip KPI via the Rule #67 registry (never a hard-coded path).
    Falls back to the income store only if the registry read fails. -> (value|None, source)."""
    try:
        from shared.canonical import resolve_kpi
        val, _src = resolve_kpi("monthly_sip")
        if val is not None:
            return _f(val), "KPI monthly_sip -> income.json:sip.amount"
    except Exception:
        pass
    try:
        from shared import income_store
        return _f(income_store.get_sip().get("amount")), "income_store.get_sip() (registry read failed)"
    except Exception:
        return None, "unreadable"


def gather(today: date) -> dict:
    """Read the two stores. READ-ONLY — this engine never writes assets.json or income.json."""
    from shared import assets_store
    ledger = build_ledger(assets_store.load(), today)
    canonical, csrc = _canonical_sip()
    return {
        "ledger": ledger,
        "reconciliation": {**reconcile(ledger["running_monthly_inr"], canonical),
                           "canonical_read_via": csrc},
    }


def build(write: bool = True, today=None) -> dict:
    today = today or date.today()
    g = gather(today)
    ledger = g["ledger"]
    wd = watchdog(ledger["rows"], today)
    try:
        from shared.canonical import meta_block
        meta = meta_block("canonical-adjacent", "engines/analysis/contribution_ledger.py",
                          canonical_source="income.json -> sip.amount (KPI monthly_sip)")
    except Exception:
        meta = {"artifact_type": "canonical-adjacent",
                "generated_by": "engines/analysis/contribution_ledger.py"}

    conflicts = [{"key": r["key"], "issue": c} for r in ledger["rows"] for c in r["conflicts"]]
    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "as_of": today.isoformat(),
        "contribution": {
            "running_monthly_inr": ledger["running_monthly_inr"],
            "paused_monthly_inr": ledger["paused_monthly_inr"],
            "configured_monthly_inr": ledger["configured_monthly_inr"],
            "paused_share_pct": ledger["paused_share_pct"],
            "forgone_inr_until_resume": forgone_until_resume(ledger["rows"]),
        },
        "reconciliation": g["reconciliation"],
        "watchdog": wd,
        "rows": ledger["rows"],
        "conflicts": conflicts,
        "note": ("CONFIGURED vs ACTUALLY-RUNNING SIP + a dated watchdog for paused SIPs. "
                 "Read-only over assets.json + income.json; no network, no forecast (Rule #65). "
                 "'forgone_inr_until_resume' is whole months x amount - rupees NOT debited, not "
                 "a projection of their future value (that is goal_timeline's job). Canonical "
                 "monthly_sip is READ here, never republished under its own name (Rule #67)."),
    }
    if write:
        write_json(output_path("contribution_ledger.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    c, rec, wd = out["contribution"], out["reconciliation"], out["watchdog"]
    print(f"CONTRIBUTION LEDGER (as of {out['as_of']}) - RUNNING Rs {c['running_monthly_inr']:,.0f}/mo "
          f"of Rs {c['configured_monthly_inr']:,.0f} configured ({c['paused_share_pct']}% paused)")
    print(f"  reconcile: {rec['status']} - ledger Rs {rec['ledger_running_monthly_inr']:,.0f} vs "
          f"canonical monthly_sip Rs {rec['canonical_monthly_sip']} (delta {rec['delta_inr']})")
    for r in out["rows"]:
        if r["status"] == "IDLE":
            continue
        tail = f"   resumes {r['resume_on']} (in {r['days_to_resume']}d)" if r["resume_on"] else ""
        amt = r["running_inr"] or r["paused_inr"]
        print(f"  {r['status']:14} {r['name'][:28]:28} Rs {amt:>7,.0f}/mo{tail}")
    if wd["watchlist"]:
        print(f"  WATCHDOG alarm={wd['alarm']} level={wd['level']} next_due={wd['next_due_date']}")
        for i in wd["watchlist"]:
            print(f"    [{i['level'] or 'quiet'}] {i['message']}")
    if out["conflicts"]:
        print("  CONFLICTS:", out["conflicts"])
    print(f"  forgone until resume: Rs {c['forgone_inr_until_resume']:,.0f} (whole months x amount)")


if __name__ == "__main__":
    _print(build())
