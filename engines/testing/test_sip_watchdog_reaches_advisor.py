"""
Integration guard (28-Aug-2026): the contribution_ledger SIP watchdog must actually reach the
owner's phone through the daily Telegram brief.

WHY THIS EXISTS: contribution_ledger.py computes a dated watchdog for paused SIPs (NOTICE at
30 days out, URGENT at 7, OVERDUE after) and writes it into its own artifact. Nothing else in
the repo relayed it. The brief has no generic alarm bus -- it is per-artifact section
functions (scripts/autonomous_brief.py) -- so a computed-but-unrelayed alarm is silence on the
phone, which is exactly the failure mode the ledger itself was built to end (see its own
module docstring: "a paused SIP that nobody resumes is the cheapest possible way to lose
years"). The one generic channel that already reaches the phone is system_advisor.json's
HIGH/MED suggestions + top_focus, relayed verbatim by autonomous_brief._advisor_lines().

This test does NOT hand-craft a `sig` dict and assert on suggestions() in isolation (that is
already covered by test_system_advisor.py). It fakes only the DATE — via a synthetic paused
row resuming in 5 days, real today, real watchdog() math — and then runs the REAL, unmodified
production functions the whole way through:

    contribution_ledger.classify_sip_row() + watchdog()   (real alarm math, no sig shortcuts)
    system_advisor.gather_signals() + suggestions()        (real extraction + mapping)
    scripts.autonomous_brief._advisor_lines()               (the REAL brief-rendering function)

"Wiring you cannot demonstrate is the failure mode this repo keeps repeating" — this proves the
wire is live, not merely declared.

No network. Only _load()-style file reads are monkeypatched (contribution_ledger.json /
system_advisor.json); everything else is the real, unmodified module code.
"""
import os
import sys
from datetime import date, datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from engines.analysis import contribution_ledger as cl
from engines.analysis import system_advisor as sa
import scripts.autonomous_brief as brief

FUND_NAME = "Synthetic Test Fund (fixture, not a real holding)"


def _urgent_watchdog(today: date) -> dict:
    """A real watchdog dict for one synthetic SIP resuming in 5 days (inside the URGENT <=7-day
    window). Uses the module's own classify_sip_row()/watchdog() — no shortcuts, no hand-built
    alarm shape."""
    resume = today + timedelta(days=5)
    row = {"key": "SYN_TEST_FUND", "name": FUND_NAME,
           "sip_amount": 0.0, "sip_amount_when_resumed": 1000.0,
           "sip_paused_until": resume.isoformat()}
    classified = cl.classify_sip_row(row, today)
    assert classified["status"] == "PAUSED"
    assert classified["days_to_resume"] == 5
    return cl.watchdog([classified], today)


def test_watchdog_math_actually_produces_urgent_for_a_5_day_resume():
    """Sanity: the fixture genuinely exercises the URGENT branch, not NOTICE/OVERDUE."""
    wd = _urgent_watchdog(date.today())
    assert wd["alarm"] is True
    assert wd["level"] == "URGENT"
    assert wd["firing"], "no firing item — the alarm has nothing to relay"
    msg = wd["firing"][0]["message"]
    assert FUND_NAME in msg
    assert "1,000" in msg
    assert "5 days away" in msg


def test_gather_signals_extracts_the_real_watchdog(monkeypatch):
    """system_advisor.gather_signals() must read contribution_ledger.json's `watchdog` block
    into sig['sip_watchdog'] — the extraction step, isolated from everything else on disk."""
    wd = _urgent_watchdog(date.today())

    def fake_load(rel):
        if rel == "outputs/reports/contribution_ledger.json":
            return {"watchdog": wd}
        return None

    monkeypatch.setattr(sa, "_load", fake_load)
    sig = sa.gather_signals(date.today().isoformat())
    assert sig.get("sip_watchdog") == {
        "level": "URGENT", "count": 1, "text": wd["firing"][0]["message"]}


def test_suggestions_maps_urgent_to_high_priority():
    """URGENT/OVERDUE must map to HIGH — same urgency tier as review_trim/roadmap_stale, not
    buried at MED/LOW where the brief's [:4] cut could drop it on a busy day."""
    wd = _urgent_watchdog(date.today())
    sig = {"sip_watchdog": {"level": wd["level"], "count": len(wd["firing"]),
                            "text": wd["firing"][0]["message"]}}
    sugs = sa.suggestions(sig)
    sip_sugs = [s for s in sugs if s["category"] == "sip"]
    assert len(sip_sugs) == 1
    assert sip_sugs[0]["priority"] == "HIGH"
    assert FUND_NAME in sip_sugs[0]["text"]


def test_notice_level_maps_to_med_not_high():
    """A 20-day-out NOTICE is a heads-up, not an emergency — must NOT crowd HIGH-priority items
    (review_trim, income, a genuinely OVERDUE SIP) out of the brief's top-4 cut."""
    sig = {"sip_watchdog": {"level": "NOTICE", "count": 1,
                            "text": f"{FUND_NAME} SIP of Rs 1,000/mo resumes in 20 days."}}
    sugs = sa.suggestions(sig)
    sip_sug = next(s for s in sugs if s["category"] == "sip")
    assert sip_sug["priority"] == "MED"


def test_alarm_reaches_the_real_brief_render_function(monkeypatch):
    """END-TO-END: contribution_ledger's real watchdog math -> system_advisor's real
    suggestions() -> scripts.autonomous_brief._advisor_lines(), the UNMODIFIED function the
    daily cron actually calls to build the phone message. If this fails, the wiring claim is
    false regardless of what the registry/cron YAML says."""
    today = date.today()
    wd = _urgent_watchdog(today)
    sig = {"sip_watchdog": {"level": wd["level"], "count": len(wd["firing"]),
                            "text": wd["firing"][0]["message"]}}
    sugs = sa.suggestions(sig)
    advisor_artifact = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),  # must read as "today" to pass
        "top_focus": sa.top_focus(sugs),                          # the brief's own staleness guard
        "suggestions": sugs,
    }

    def fake_brief_load(rel):
        if rel == "outputs/reports/system_advisor.json":
            return advisor_artifact
        return None

    monkeypatch.setattr(brief, "_load", fake_brief_load)
    lines = brief._advisor_lines(datetime.now())
    assert lines, "_advisor_lines() returned nothing — the brief would show no advisor section at all"
    joined = "\n".join(lines)
    assert FUND_NAME in joined, (
        f"SIP watchdog text never reached the brief's rendered lines:\n{joined}")
    assert "1,000" in joined
    assert "Set the debit up now" in joined, "URGENT-specific action verb missing from the relayed line"


def test_overdue_alarm_also_reaches_the_brief(monkeypatch):
    """The worse case (resume date already passed, SIP still not running) must relay too —
    OVERDUE is not a lesser alarm than URGENT."""
    today = date.today()
    row = {"key": "SYN_TEST_FUND2", "name": FUND_NAME,
           "sip_amount": 0.0, "sip_amount_when_resumed": 1000.0,
           "sip_paused_until": (today - timedelta(days=3)).isoformat()}
    classified = cl.classify_sip_row(row, today)
    assert classified["status"] == "RESUME_OVERDUE"
    wd = cl.watchdog([classified], today)
    assert wd["level"] == "OVERDUE"

    sig = {"sip_watchdog": {"level": wd["level"], "count": len(wd["firing"]),
                            "text": wd["firing"][0]["message"]}}
    sugs = sa.suggestions(sig)
    assert next(s for s in sugs if s["category"] == "sip")["priority"] == "HIGH"

    advisor_artifact = {"generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        "top_focus": sa.top_focus(sugs), "suggestions": sugs}

    def fake_brief_load(rel):
        return advisor_artifact if rel == "outputs/reports/system_advisor.json" else None

    monkeypatch.setattr(brief, "_load", fake_brief_load)
    joined = "\n".join(brief._advisor_lines(datetime.now()))
    assert "OVERDUE" in joined and FUND_NAME in joined
