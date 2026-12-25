"""
EXIT FRAMEWORK — fixed, explainable rules that flag a holding for a closer look.

The default is "no flag". A price move alone never raises one: there is no price target, no
trailing stop and no "+X%" rule. Every rule fires only on a condition you can check yourself.
The codes (EXIT, REPLACE, TRIM, WATCH) are internal: they set the order on the page, where
shared/plain_words.py shows them in plain words. The reasons state facts, not advice.

THE 7 REQUIRED RULES (each returns {rule, code, reason, evidence} or nothing):
  1. dividend_cut_risk     — safety DANGER => EXIT; on cut-radar => WATCH (durability slipping)
  2. valuation_excess      — current yield << yield-on-cost (price ran up vs dividend) => TRIM
  3. better_replacement    — a flagged holding + other names that match the filter => REPLACE
  4. thesis_broken         — catastrophic news / value-trap / earnings rot => EXIT (or REPLACE if value-trap)
  5. capital_reallocation  — tiny position w/ negligible dividend (dilutes focus) => REPLACE/consolidate
  6. risk_concentration    — weight > 15% => TRIM
  7. opportunity_cost      — idle/flagged holding + deployable cash + candidates => WATCH (better use exists)

NOT a prediction (Rule #65): no rule claims a price will move; valuation_excess is a ratio of
KNOWN facts (current yield vs your yield-on-cost), never "it will fall". Advisory only — never auto-executes (no auto-trade). Pure stdlib, fully unit-testable.
"""
from __future__ import annotations

CONCENTRATION_PCT = 15.0          # portfolio_risk HIGH threshold
TINY_WEIGHT_PCT = 0.7             # below this + tiny dividend = diluting
TINY_ANNUAL_DIV = 50.0            # Rs/year — negligible contribution
RICH_YIELD_RATIO = 0.65          # current_yield <= 0.65 * yield_on_cost => richly priced vs dividend
MIN_YOC_FOR_VALUATION = 2.0       # only judge valuation on real dividend payers (yoc >= 2%)


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def evaluate(ctx: dict, disabled: "set|None" = None) -> list:
    """PURE. Given a per-holding context dict, return the list of triggered exit/reduce rules.
    Each item: {rule, code in EXIT|REPLACE|TRIM|WATCH, reason, evidence}.
    `disabled` = rule NAMES to drop (A3 event-study DELETE verdicts) — kept a param so this stays
    pure/testable; the caller passes validated_deletions()."""
    out = []

    label = ctx.get("dividend_label")
    on_radar = bool(ctx.get("on_cut_radar"))
    weight = _f(ctx.get("weight"))
    yoc = _f(ctx.get("yield_on_cost"))
    cy = _f(ctx.get("current_yield"))
    ann_div = _f(ctx.get("annual_dividend")) or 0.0
    drawdown_label = ctx.get("drawdown_label")
    earnings_label = ctx.get("earnings_label")
    catastrophic = bool(ctx.get("catastrophic"))
    repl_available = bool(ctx.get("replacement_available"))
    repl_hint = ctx.get("replacement_hint") or "see /opportunities"
    cash_available = bool(ctx.get("cash_available"))

    # 1. DIVIDEND CUT RISK (primary for a dividend portfolio)
    if label == "DANGER":
        out.append({"rule": "dividend_cut_risk", "code": "EXIT",
                    "reason": "The dividend-safety score is DANGER. The reasons are listed under Dividend Safety.",
                    "evidence": {"dividend_label": "DANGER", "cut_radar_reason": ctx.get("cut_radar_reason")}})
    elif on_radar:
        out.append({"rule": "dividend_cut_risk", "code": "WATCH",
                    "reason": f"On the dividend cut radar: {ctx.get('cut_radar_reason') or 'pressure on profit or payout'}.",
                    "evidence": {"on_cut_radar": True}})

    # 4. THESIS BROKEN
    if catastrophic:
        out.append({"rule": "thesis_broken", "code": "EXIT",
                    "reason": "Serious bad news in the headlines (such as fraud, default or delisting).",
                    "evidence": {"catastrophic_news": True, "holding_reasons": ctx.get("holding_reasons")}})
    if drawdown_label == "VALUE_TRAP":
        out.append({"rule": "thesis_broken", "code": "REPLACE" if repl_available else "EXIT",
                    "reason": "The price is far below its peak and earnings are falling too.",
                    "evidence": {"drawdown_label": "VALUE_TRAP", "drawdown_pct": ctx.get("drawdown_pct")}})
    if earnings_label == "RED_FLAG":
        code = "REPLACE" if (on_radar and repl_available) else "WATCH"
        out.append({"rule": "thesis_broken", "code": code,
                    "reason": "Earnings quality is RED_FLAG: two or more concerns in cash flow, debt or profit.",
                    "evidence": {"earnings_label": "RED_FLAG"}})

    # 6. RISK CONCENTRATION
    if weight is not None and weight > CONCENTRATION_PCT:
        out.append({"rule": "risk_concentration", "code": "TRIM",
                    "reason": f"Weight {weight:.1f}% is above the {CONCENTRATION_PCT:.0f}% limit for one stock.",
                    "evidence": {"weight_pct": weight}})

    # 2. VALUATION EXCESS (ratio of known facts — NOT a price forecast)
    if (yoc is not None and cy is not None and yoc >= MIN_YOC_FOR_VALUATION
            and cy > 0 and cy <= RICH_YIELD_RATIO * yoc):
        out.append({"rule": "valuation_excess", "code": "TRIM",
                    "reason": (f"The price has grown faster than the dividend: current yield {cy:.1f}%, yield on "
                               f"your cost {yoc:.1f}%. This is not a price forecast."),
                    "evidence": {"yield_on_cost": yoc, "current_yield": cy}})

    # 5. CAPITAL REALLOCATION (tiny diluting position)
    if weight is not None and weight < TINY_WEIGHT_PCT and ann_div < TINY_ANNUAL_DIV:
        out.append({"rule": "capital_reallocation", "code": "REPLACE",
                    "reason": (f"Very small position: {weight:.2f}% of the portfolio, about Rs {ann_div:.0f} "
                               "dividend a year."),
                    "evidence": {"weight_pct": weight, "annual_dividend": ann_div}})

    # 3. BETTER REPLACEMENT AVAILABLE — only for STRONGLY flagged holdings (a thesis break),
    #    NOT a mere cut-radar (that stays WATCH). Default is HOLD-forever; we rotate only the
    #    genuinely broken: dividend DANGER, value-trap, or earnings rot.
    flagged_strong = (label == "DANGER") or (drawdown_label == "VALUE_TRAP") or (earnings_label == "RED_FLAG")
    if flagged_strong and repl_available:
        out.append({"rule": "better_replacement", "code": "REPLACE",
                    "reason": "It failed a safety rule, and other stocks match your filter today (see /opportunities).",
                    "evidence": {"replacement_hint": repl_hint}})

    # 7. OPPORTUNITY COST (strongly-flagged + cash + candidates -> nudge, lowest priority)
    if cash_available and repl_available and flagged_strong:
        out.append({"rule": "opportunity_cost", "code": "WATCH",
                    "reason": "There is cash in the opportunity bucket and other stocks match your filter.",
                    "evidence": {"cash_available": True}})

    if disabled:
        out = [r for r in out if r["rule"] not in disabled]
    return out


def validated_deletions() -> set:
    """Rule names A3 marked DELETE in outputs/reports/exit_framework_validation.json (empty if none/
    absent). A rule the event study proved harmful-on-both is thus auto-dropped from evaluate(). This
    is the ONLY place a rule leaves the framework — never a silent hand-edit (Rule #65/#57)."""
    import os
    import json
    p = os.path.join(os.path.dirname(__file__), "..", "..", "outputs", "reports",
                     "exit_framework_validation.json")
    try:
        d = json.load(open(os.path.abspath(p), encoding="utf-8"))
        return {r for r, v in (d.get("rules") or {}).items()
                if v.get("verdict") == "DELETE" and v.get("kind") == "framework_rule"}
    except Exception:
        return set()


def strongest_code(rules: list) -> str | None:
    """The most severe reduce/rotate code among triggered rules (None if no exit-side rule)."""
    order = ["EXIT", "REPLACE", "TRIM", "WATCH"]
    codes = {r.get("code") for r in rules}
    for c in order:
        if c in codes:
            return c
    return None
