"""
TAX HELPER — honest LTCG/STCG timing for Indian listed equity (Rule #18).

Built: 15 Jun 2026.

This is REAL-MONEY value, not a prediction: holding a winner past 12 months
turns a 20% STCG bill into a 12.5% LTCG bill (with a Rs 1.25L/FY exemption on top).
The helper answers two concrete questions per holding:
  1. "When does this lot cross 12 months?" -> hold N more days to qualify for LTCG.
  2. "How much of my Rs 1.25L LTCG exemption is left this FY?"

TAX RULES (Indian listed equity with STT, per Rule #18 + post-Jul-2024 law):
  - Short-term  (held <= 12 months): 20%   (STCG_RATE)
  - Long-term   (held  > 12 months): 12.5% on gains OVER Rs 1.25L/FY (LTCG_RATE)
  - "More than 12 months" is calendar date-to-date, NOT 365 days.
  - FY = 1 April to 31 March.

HONESTY (Rule #65 / #30): the helper computes tax TIMING from rules + the user's
real buy dates — it never predicts prices. Lots with no buy_date are reported as
"date missing" (fill on /portfolio), never guessed. A low income may
make the effective tax lower (even zero) — the page says so; the LONG-TERM hold +
exemption are still the safe default, so the days-to-LTCG guidance always holds.

Pure date/number math — no network, no I/O. Fully unit-tested.
"""
from __future__ import annotations

from datetime import date, datetime

# Rates / thresholds (listed equity, STT paid). Bump here if the law changes.
STCG_RATE = 0.20
LTCG_RATE = 0.125
LTCG_EXEMPTION_PER_FY = 125000
RULES_SOURCE = ("Indian listed-equity capital gains (STT paid), Rule #18 + "
                "post-Jul-2024 law: STCG 20%, LTCG 12.5% over Rs 1.25L/FY")


def _to_date(d):
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return datetime.strptime(str(d)[:10], "%Y-%m-%d").date()


# ----------------------------------------------------------------- financial year
def fy_of(d) -> str:
    """Indian FY label for a date: 1-Apr..31-Mar -> 'YYYY-YY'. Apr 2026 -> '2026-27'."""
    d = _to_date(d)
    start_year = d.year if d.month >= 4 else d.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def fy_bounds(fy_label: str):
    """('2026-27') -> (date(2026,4,1), date(2027,3,31))."""
    start_year = int(str(fy_label)[:4])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


# ----------------------------------------------------------------- holding period
def add_one_year(d):
    """d + 1 year, mapping 29-Feb -> 28-Feb when the next year isn't a leap year."""
    d = _to_date(d)
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                 # 29 Feb -> 28 Feb
        return d.replace(year=d.year + 1, month=2, day=28)


def ltcg_first_date(buy_date):
    """First calendar date a lot qualifies as LONG-TERM (held > 12 months).

    12 months complete on add_one_year(buy); 'more than 12 months' means the day
    AFTER that. Buy 15-Jun-2025 -> first LT date 16-Jun-2026.
    """
    from datetime import timedelta
    return add_one_year(buy_date) + timedelta(days=1)


def holding_days(buy_date, today=None) -> int:
    today = _to_date(today or date.today())
    return (today - _to_date(buy_date)).days


def is_long_term(buy_date, today=None) -> bool:
    today = _to_date(today or date.today())
    return today >= ltcg_first_date(buy_date)


def days_to_ltcg(buy_date, today=None) -> int:
    """Days until the lot becomes long-term; 0 if it already is."""
    today = _to_date(today or date.today())
    return max(0, (ltcg_first_date(buy_date) - today).days)


# ----------------------------------------------------------------- tax estimates
def stcg_tax(gain: float) -> float:
    return round(max(0.0, gain) * STCG_RATE, 2)


def ltcg_tax(gain_over_exemption: float) -> float:
    """Tax on the LTCG amount that EXCEEDS the Rs 1.25L/FY exemption."""
    return round(max(0.0, gain_over_exemption) * LTCG_RATE, 2)


def classify_lot(lot: dict, cmp=None, today=None) -> dict:
    """One holdings-store lot -> tax view (term, ltcg date, days-to-LTCG, gain).

    cmp (live price) is optional: without it, gain/tax fields are None (the lot
    still shows its holding period + days-to-LTCG, which need no price).
    """
    today = _to_date(today or date.today())
    buy_date = lot.get("buy_date")
    qty = lot.get("qty") or 0
    buy_avg = lot.get("buy_avg") or 0
    out = {
        "symbol": lot.get("symbol"),
        "qty": qty,
        "buy_avg": buy_avg,
        "buy_date": buy_date,
        "has_date": bool(buy_date),
    }
    if not buy_date:
        out.update({"term": None, "note": "buy_date missing — set it on /portfolio"})
        return out
    lt = is_long_term(buy_date, today)
    out.update({
        "term": "LONG" if lt else "SHORT",
        "holding_days": holding_days(buy_date, today),
        "ltcg_date": ltcg_first_date(buy_date).isoformat(),
        "days_to_ltcg": days_to_ltcg(buy_date, today),
    })
    if cmp is not None and qty and buy_avg:
        gain = (cmp - buy_avg) * qty
        out["gain"] = round(gain, 2)
        out["is_gain"] = gain > 0
        # per-lot ROUGH tax-if-sold-today (LTCG shown pre-exemption; aggregate
        # exemption is applied at the portfolio level by summarize()).
        out["tax_if_sold_today"] = stcg_tax(gain) if not lt else round(max(0.0, gain) * LTCG_RATE, 2)
        # the tax a SHORT lot would save by waiting to become LONG (on this gain)
        out["tax_saved_if_held_to_lt"] = (round(max(0.0, gain) * (STCG_RATE - LTCG_RATE), 2)
                                          if not lt else 0.0)
    return out


def summarize(classified: list, today=None) -> dict:
    """Portfolio-level tax view from classify_lot() rows.

    Applies the Rs 1.25L/FY LTCG exemption at the AGGREGATE level (it's per-person-
    per-FY, not per-lot). Reports STCG vs LTCG unrealized gains, the LTCG exemption
    headroom remaining, and the soonest lots about to qualify for LTCG.
    """
    today = _to_date(today or date.today())
    fy = fy_of(today)
    rows = [c for c in classified if c.get("has_date")]
    st_gain = sum(c.get("gain", 0) for c in rows
                  if c.get("term") == "SHORT" and (c.get("gain") or 0) > 0)
    lt_gain = sum(c.get("gain", 0) for c in rows
                  if c.get("term") == "LONG" and (c.get("gain") or 0) > 0)
    lt_taxable = max(0.0, lt_gain - LTCG_EXEMPTION_PER_FY)
    # short lots that are close to qualifying (sorted soonest-first), with tax saved
    waiting = sorted([c for c in rows if c.get("term") == "SHORT"],
                     key=lambda c: c.get("days_to_ltcg", 10**9))
    return {
        "fy": fy,
        "n_lots": len(classified),
        "n_with_date": len(rows),
        "n_missing_date": len(classified) - len(rows),
        "short_term_gain": round(st_gain, 2),
        "long_term_gain": round(lt_gain, 2),
        "ltcg_exemption": LTCG_EXEMPTION_PER_FY,
        "ltcg_exemption_left": round(max(0.0, LTCG_EXEMPTION_PER_FY - lt_gain), 2),
        "ltcg_taxable_now": round(lt_taxable, 2),
        "ltcg_tax_now": ltcg_tax(lt_taxable),
        "stcg_tax_if_all_sold": stcg_tax(st_gain),
        "rules_source": RULES_SOURCE,
    }, waiting
