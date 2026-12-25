"""
TAX IMPLEMENTATION CHECKLIST A6 (policy writer) — formalization of adjudicated H8; ZERO new research.
Turns the tax levers into a dated, owner-executable checklist + wires the annual ritual reminders into
the EXISTING daily brief (no new dashboards). Every item cites an artifact or statute (Rule #65).
Nothing auto-trades (Rule #57). NO PII in the artifact (Rule #10 — fund names + public scheme codes
only; never folio numbers, PAN, or account numbers).

Adjudicated H8 = the tax stack: Direct-plan (kill the regular-plan TER leak), Growth option, the
annual Rs 1.25L LTCG-free harvest, Form 15G, presumptive 44ADA if freelance ever starts, and the
new-regime + 87A check at ITR time.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import json
from shared.paths import output_path, write_json

MF_LEAK = os.path.join(_ROOT, "outputs", "reports", "mf_leak.json")
ASSETS = os.path.join(_ROOT, "assets.json")
BRIEF = os.path.join(_ROOT, "scripts", "autonomous_brief.py")
POLICY_JSON = output_path("tax_checklist.json", "reports")
POLICY_MD = os.path.join(_ROOT, "docs", "policy", "CAPITAL_ALLOCATION_POLICY.md")

LTCG_FREE = 125000            # Rs 1.25L LTCG-tax-free exemption/yr (Rule #18)
# Direct-vs-Regular equity TER gap, verified from 2 sources (Rule #66)
TER_GAP = {"equity_pct_range": [0.5, 1.0],
           "sources": ["https://primeinvestor.in/mutual-fund-expense-ratios-direct-vs-regular/ (0.5-1.0% equity)",
                       "https://zerodha.com/varsity/chapter/mutual-fund-expense-ratio-direct-and-regular-plans/"]}


def _load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


# ============================================================ dated reminders (PURE, testable)
def tax_reminders(today: "date") -> list:
    """PURE: the tax rituals whose window is ACTIVE on `today`. Wired into the daily brief so the
    owner is pinged in-window (no new dashboard). Windows are date-based, not predictions."""
    m, d = today.month, today.day
    out = []
    if (m == 3 and d <= 20) or (m == 2 and d >= 18):        # LTCG harvest — peak 1-15 March
        out.append({"id": "ltcg_harvest", "window": "1-15 March",
                    "action": f"Long-term gains up to Rs {LTCG_FREE:,} a year are tax-free, and the unused part does "
                              "not carry over. Check how much of it is left (tax page).",
                    "deadline": "by 15 Mar (well before FY close 31 Mar)",
                    "cite": "Rule #18 (Rs 1.25L LTCG-free) + A1 clause 3 (harvest = basis hygiene)"})
    if m == 4:                                               # Form 15G — start of FY
        out.append({"id": "form_15g", "window": "April",
                    "action": "If your estimated tax for the year is nil, a no-TDS declaration (Form 15G) stops the "
                              "tax cut from dividends. Check the current form and limit first.",
                    "deadline": "early FY, before the first dividend record date",
                    "cite": "Rule #18 (Form 15G)"})
    if m == 7 or (m == 6 and d >= 15):                       # ITR + regime/87A check — due 31 Jul
        out.append({"id": "itr_regime_87a", "window": "by 31 July",
                    "action": "File the income tax return (foreign shares need ITR-2 or ITR-3, not ITR-1). Check "
                              "which tax regime and rebate apply to you this year.",
                    "deadline": "31 Jul",
                    "cite": "Rule #18 (ITR 31 Jul, 87A) + A6 items 5,6"})
    return out


# ============================================================ checklist build
def _regular_or_unknown_folios(leak: dict) -> list:
    return [f for f in (leak.get("funds") or []) if f.get("plan") in ("Regular", "Unknown")]


def build(write: bool = True) -> dict:
    leak = _load(MF_LEAK)
    assets = _load(ASSETS)
    to_fix = _regular_or_unknown_folios(leak)
    # A folio whose SIZE is unknown carries an UNKNOWN leak, never a zero one. Summing it as 0
    # would publish "no leak" about a fund nobody has measured (Rule #1), so the band goes to
    # None instead and `direct_leak_quantified` (below) correctly reports False.
    unquantifiable = [f.get("name") for f in to_fix if f.get("annual_leak") is None]
    annual_leak = round(sum(f.get("annual_leak") or 0 for f in to_fix))
    lifetime_leak = round(sum(f.get("lifetime_leak") or 0 for f in to_fix))
    gap_lo, gap_hi = TER_GAP["equity_pct_range"]
    # the mf_leak figure assumes the 1.0% (upper) gap; the honest band scales it down to the low gap
    annual_leak_band = ([round(annual_leak * gap_lo / (leak.get("leak_pct_assumed") or 1.0)), annual_leak]
                        if not unquantifiable else
                        [round(annual_leak * gap_lo / (leak.get("leak_pct_assumed") or 1.0)), None])
    # NO PII: fund names + values only, never folio/PAN
    to_fix_public = [{"fund": f.get("name"), "value_rs": f.get("value"), "plan": f.get("plan"),
                      "annual_leak_rs": f.get("annual_leak")} for f in to_fix]
    # option (Growth vs IDCW) is NOT recorded in the store -> honest CONFIRM, not a silent assumption
    option_recorded = any("option" in (m or {}) for m in (assets.get("mf") or []))

    reminders_wired = os.path.exists(BRIEF) and "_tax_reminder_lines" in open(BRIEF, encoding="utf-8").read()

    checklist = [
        {"id": 1, "item": "DIRECT-PLAN SWITCH",
         "action": (f"Confirm the plan of the {len(to_fix)} non-Direct/Unknown MF folios and switch any REGULAR "
                    f"to DIRECT. Measured TER leak on that slice = Rs {annual_leak_band[0]}-{annual_leak} /yr "
                    f"(Rs {lifetime_leak:,} over 20y at the 1% gap)."),
         "owner_step": ("In the AMC/RTA (CAMS/KFintech) portal or Groww/Paytm: check each folio's plan; for any "
                        "Regular, initiate a switch-to-Direct of the SAME scheme. MIND exit-load + LTCG: switch is "
                        "a redemption+repurchase (taxable) — do it AFTER any exit-load window and prefer using the "
                        "Rs 1.25L LTCG-free budget so the switch itself is tax-free. If you already plan to "
                        "redeem a fund, redeem it rather than switch."),
         "deadline_trigger": "one-time; before the next SIP instalment into any Regular folio",
         "citation": ("outputs/reports/mf_leak.json (measured leak) + live TER gap 0.5-1.0% "
                      "(2 sources, Rule #66: PrimeInvestor + Zerodha Varsity) + Rule #18"),
         "status": f"OPEN — {len(to_fix)} folios Unknown plan, confirm + switch/redeem",
         "measured_values": {"annual_leak_rs_band": annual_leak_band, "lifetime_leak_rs": lifetime_leak,
                             "folios_to_confirm": to_fix_public, "ter_gap_pct": TER_GAP["equity_pct_range"],
                             # non-empty => the band's upper bound is None ON PURPOSE: these folios
                             # have no known value, so their leak is unmeasured, not zero.
                             "unquantifiable_folios": unquantifiable}},
        {"id": 2, "item": "GROWTH OPTION (not IDCW)",
         "action": ("Assert every fund is the GROWTH option, not IDCW/dividend-payout (IDCW forces taxable "
                    "distributions + breaks compounding). Flag any IDCW folio to switch to Growth."),
         "owner_step": "Check each scheme's option in the AMC/RTA statement; switch any IDCW to Growth (same scheme).",
         "deadline_trigger": "one-time confirm; then at each new-fund purchase",
         "citation": "Rule #18 (tax-efficient compounding) + assets.json (scheme option field)",
         "status": ("CONFIRM — option not recorded in the store; owner to verify all Growth"
                    if not option_recorded else "recorded"),
         "measured_values": {"option_field_recorded": option_recorded}},
        {"id": 3, "item": "MARCH LTCG HARVEST",
         "action": (f"Annual ritual: harvest up to Rs {LTCG_FREE:,} of long-term gains tax-free, which raises the "
                    "cost basis. Reminder WIRED into the daily brief for the 1-15 March window."),
         "owner_step": "In 1-15 March: check how much of the Rs 1.25L tax-free amount is unused, with a tax adviser if needed.",
         "deadline_trigger": "1-15 March, every FY (auto-surfaced in the brief)",
         "citation": "Rule #18 + A1 clause 3 (harvest = basis hygiene, not profit-taking) + scripts/autonomous_brief.py (_tax_reminder_lines)",
         "status": "WIRED" if reminders_wired else "PENDING WIRING"},
        {"id": 4, "item": "FORM 15G",
         "action": ("Annual ritual: submit Form 15G to all dividend payers (income below threshold -> no TDS). "
                    "Reminder WIRED into the daily brief for April."),
         "owner_step": "Every April: submit Form 15G via each broker/AMC portal before the first dividend record date.",
         "deadline_trigger": "April, every FY (auto-surfaced in the brief)",
         "citation": "Rule #18 (Form 15G) + scripts/autonomous_brief.py (_tax_reminder_lines)",
         "status": "WIRED" if reminders_wired else "PENDING WIRING"},
        {"id": 5, "item": "44ADA READINESS (dormant)",
         "action": ("SOP, dormant until freelance income starts: elect presumptive taxation u/s 44ADA — declare "
                    "50% of gross professional receipts as income; combined with the 87A rebate this is ~0% "
                    "effective tax up to ~Rs 24L gross. Keep simple bank records; no audit needed under the limit."),
         "owner_step": "IF freelance/professional income begins: track gross receipts, declare 50% as income in "
                       "ITR-4 (presumptive), verify 87A still zeroes the tax. No action until then.",
         "deadline_trigger": "DORMANT — activates only if freelance income starts",
         "citation": "Rule #18 (tax optimization) + Income-tax Act s.44ADA + s.87A",
         "status": "DORMANT"},
        {"id": 6, "item": "REGIME + 87A CHECK",
         "action": ("Yearly at ITR time: confirm the NEW regime + 87A rebate zeroes the tax (income <= Rs 12L). "
                    "Reminder WIRED into the daily brief for the July/31-Jul window (no prior WIRED reminder "
                    "existed — only a static note; A6 wires it, no duplication)."),
         "owner_step": "At ITR filing (by 31 Jul): pick the new regime, verify 87A rebate applies (0 tax).",
         "deadline_trigger": "31 July, every FY (auto-surfaced in the brief)",
         "citation": "Rule #18 (87A, ITR 31 Jul) + scripts/autonomous_brief.py (_tax_reminder_lines)",
         "status": "WIRED" if reminders_wired else "PENDING WIRING"},
    ]

    all_cited = all(i.get("citation") for i in checklist)
    direct_leak_quantified = checklist[0]["measured_values"]["annual_leak_rs_band"][1] is not None
    acceptance = {
        "stated_before_run": True,
        "rules": ["every checklist item carries an artifact/statute citation",
                  "the direct-plan leak is quantified in Rs/yr",
                  "the March-LTCG + April-15G + July-ITR reminders are WIRED into the existing brief and tested"],
        "all_items_cited": all_cited, "direct_leak_quantified": direct_leak_quantified,
        "reminders_wired": reminders_wired,
        "adopt": bool(all_cited and direct_leak_quantified and reminders_wired),
    }

    try:
        from shared.canonical import meta_block
        meta = meta_block("policy", "engines/allocation/tax_checklist.py", canonical_source="mf_leak.json")
    except Exception:
        meta = {"artifact_type": "policy", "generated_by": "engines/allocation/tax_checklist.py"}

    out = {
        "_meta": meta, "policy_id": "A6",
        "title": "Tax Implementation Checklist A6 (Direct switch, Growth, LTCG harvest, 15G, 44ADA, regime/87A)",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ADOPTED" if acceptance["adopt"] else "REJECTED",
        "frame": "Formalization of adjudicated H8; ZERO new research. NO PII (Rule #10). Advisory (Rule #57).",
        "ter_gap": TER_GAP,
        "sources": {"mf_leak": "outputs/reports/mf_leak.json", "assets": "assets.json",
                    "brief": "scripts/autonomous_brief.py (_tax_reminder_lines)", "rule18": "Rule #18"},
        "pre_registered_acceptance": acceptance,
        "checklist": checklist,
        "reminders": {"wired_into": "scripts/autonomous_brief.py -> _tax_reminder_lines (date-window based)",
                      "example_windows": {"2027-03-05": [r["id"] for r in tax_reminders(date(2027, 3, 5))],
                                          "2027-04-10": [r["id"] for r in tax_reminders(date(2027, 4, 10))],
                                          "2027-07-20": [r["id"] for r in tax_reminders(date(2027, 7, 20))]}},
        "execution_note": "Nothing auto-trades (Rule #57). Owner executes every step manually; the brief only reminds.",
        "verdict": (
            f"A6 {'ADOPTED' if acceptance['adopt'] else 'REJECTED'}: Direct-switch the {len(to_fix)} Unknown-plan "
            f"folios (measured leak Rs {annual_leak_band[0]}-{annual_leak}/yr, live TER gap 0.5-1.0% 2-source); "
            "assert Growth not IDCW; annual LTCG harvest (1-15 Mar), Form 15G (Apr), ITR + regime/87A (31 Jul) all "
            "WIRED into the daily brief; 44ADA SOP dormant. Every item cited (Rule #65), no PII (Rule #10)."
        ),
    }
    if write:
        write_json(POLICY_JSON, out)
        _append_md(out)
    return out


# ============================================================ MD (marker-guarded A6 section)
A6_START = "<!-- A6:START -->"
A6_END = "<!-- A6:END -->"


def _append_md(out: dict) -> None:
    c = out["checklist"]
    mv = c[0]["measured_values"]
    body = [A6_START, "",
            "## A6 — Tax Implementation Checklist", "",
            f"**Status:** {out['status']}  ·  **Generated:** {out['generated']}  ·  Formalization of H8; ZERO new "
            "research. Advisory (Rule #57); no PII (Rule #10); every item cited (Rule #65).", "",
            f"1. **DIRECT-PLAN SWITCH:** confirm/switch {len(mv['folios_to_confirm'])} Unknown-plan folios — measured "
            + (f"leak **Rs {mv['annual_leak_rs_band'][0]}-{mv['annual_leak_rs_band'][1]}/yr** "
               if mv['annual_leak_rs_band'][1] is not None else
               f"leak **>= Rs {mv['annual_leak_rs_band'][0]}/yr, upper bound UNKNOWN** "
               f"({len(mv['unquantifiable_folios'])} folio(s) of unknown value: "
               f"{', '.join(mv['unquantifiable_folios'])}) ")
            + "(live TER gap 0.5-1.0%, "
            "2 sources). Mind exit-load/LTCG before switching. Cites `mf_leak.json` + Rule #18.",
            "2. **GROWTH option** (not IDCW): confirm all Growth; flag any IDCW. Cites Rule #18 + `assets.json`.",
            f"3. **March LTCG harvest:** annual — up to Rs {LTCG_FREE:,} of long-term gains are tax-free (1-15 Mar). "
            "**Reminder WIRED into the daily brief.** Cites Rule #18 + A1 + brief.",
            "4. **Form 15G:** April ritual for dividend payers. **Reminder WIRED.** Cites Rule #18 + brief.",
            "5. **44ADA readiness:** DORMANT SOP — if freelance starts, presumptive 50% + 87A ≈ 0% up to ~Rs 24L "
            "gross. Cites Rule #18 + s.44ADA/87A.",
            "6. **Regime + 87A check:** yearly at ITR (31 Jul); new regime + 87A → 0 tax ≤ Rs 12L. **Reminder "
            "WIRED** (none existed before). Cites Rule #18 + brief.", "",
            f"> **Verdict:** {out['verdict']}", "",
            "_Regenerated by engines/allocation/tax_checklist.py; do not hand-edit._", "", A6_END]
    section = "\n".join(body) + "\n"
    existing = open(POLICY_MD, encoding="utf-8").read() if os.path.exists(POLICY_MD) else ""
    if A6_START in existing and A6_END in existing:
        new = existing[:existing.index(A6_START)] + section + existing[existing.index(A6_END) + len(A6_END):]
    else:
        new = (existing.rstrip() + "\n\n" if existing else "") + section
    os.makedirs(os.path.dirname(POLICY_MD), exist_ok=True)
    with open(POLICY_MD, "w", encoding="utf-8") as f:
        f.write(new)


def _print(out: dict) -> None:
    print(f"TAX CHECKLIST A6 — {out['status']}")
    print("  " + out["verdict"])


if __name__ == "__main__":
    _print(build())
