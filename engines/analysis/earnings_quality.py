"""
EARNINGS-QUALITY / "ROT DETECTOR" — the deeper half of the dip vs value-trap check.

drawdown_lens asks "are profits GROWING or DECLINING?" (the headline number). This asks
the harder question top firms ask: *are the profits even REAL CASH, or accounting air?*
A company can show rising "profit" while the cash never arrives (receivables/inventory
balloon, debt funds the gap) — the classic pre-collapse rot (Satyam, many midcaps). So we
read the cash-flow + balance-sheet, not just the P&L:

  1. Cash conversion  = Operating Cash Flow / Net Income   (>0.8 good, <0.5 red: profit ≠ cash)
  2. Accrual ratio    = (Net Income - OCF) / |Net Income|  (high = earnings are accruals, low quality)
  3. Free cash flow   > 0 ?                                  (negative = burning cash)
  4. Interest coverage= EBIT / |Interest Expense|           (>3 safe, <1.5 debt-stressed)
  5. Debt trend       = total debt newest vs oldest         (sharply rising = caution)
  6. Earnings trend   = reuse drawdown_lens.earnings_trend  (DECLINING = flag)

Output is a label (CLEAN / WATCH / RED_FLAG) PLUS an explicit `concerns` list, so no
name is ever shown without its weak points.

HONEST (Rule #65): this is a DIAGNOSTIC of accounting quality from reported statements —
NOT a prediction of the price. yfinance statements are flaky/sparse, so every metric is
computed independently and missing data lowers `confidence` instead of faking a number
(Rule #30). Pure scoring is unit-tested; build() is the network shell over broker-truth
holdings (Rule #66).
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
from engines.analysis.drawdown_lens import earnings_trend

# thresholds (honest, conventional accounting cut-offs)
CASH_CONV_GOOD = 0.80    # OCF/PAT above this = profits convert to cash
CASH_CONV_BAD = 0.50     # below this = profit not turning into cash (accrual rot)
ACCRUAL_BAD = 0.30       # (PAT-OCF)/|PAT| above this = earnings driven by accruals
ICR_SAFE = 3.0           # interest coverage above this = comfortable
ICR_STRESS = 1.5         # below this = debt-servicing stress
DEBT_RISE_BAD = 0.50     # total debt up >50% across the window = caution
DE_MATERIAL = 0.25       # only flag rising debt if Total-Debt/Equity is this material
                         # (else a near-debt-free co like ITC shows huge % on a ~0 base = noise)


# ----------------------------------------------------------------- pure metrics
def cash_conversion(ocf, pat):
    """PURE. OCF / PAT. None if unusable. (PAT<=0 -> can't form a clean ratio.)"""
    if ocf is None or pat is None or pat <= 0:
        return None
    return round(ocf / pat, 2)


def accrual_ratio(ocf, pat):
    """PURE. (PAT - OCF) / |PAT| — Sloan accruals; high positive = low earnings quality."""
    if ocf is None or pat is None or pat == 0:
        return None
    return round((pat - ocf) / abs(pat), 2)


def interest_coverage(ebit, interest):
    """PURE. EBIT / |Interest|. None if no/zero interest (i.e. effectively debt-free)."""
    if ebit is None or interest is None or interest == 0:
        return None
    return round(ebit / abs(interest), 1)


def debt_change_pct(debts):
    """PURE. debts NEWEST-first. % change oldest->newest (rising debt = positive)."""
    vals = [float(x) for x in (debts or []) if x is not None]
    if len(vals) < 2 or vals[-1] == 0:
        return None
    return round((vals[0] - vals[-1]) / abs(vals[-1]) * 100, 1)


# ----------------------------------------------------------------- pure scorer
def score_quality(*, cash_conv=None, accrual=None, fcf_positive=None,
                  icr=None, debt_chg_pct=None, earn_trend=None) -> dict:
    """PURE. Combine the metrics into a label + green flags + `concerns`.
    Label: >=2 concerns -> RED_FLAG; exactly 1 -> WATCH; 0 concerns & >=2 greens -> CLEAN; else WATCH.
    confidence scales with how many of the 6 metrics were actually available."""
    greens, concerns = [], []
    have = 0

    if cash_conv is not None:
        have += 1
        if cash_conv >= CASH_CONV_GOOD:
            greens.append(f"cash conversion {cash_conv} (the profit arrives as cash)")
        elif cash_conv < CASH_CONV_BAD:
            concerns.append(f"cash conversion only {cash_conv}: the profit does not arrive as cash")

    if accrual is not None:
        have += 1
        if accrual > ACCRUAL_BAD:
            concerns.append(f"accrual ratio {accrual}: earnings come from accounting, not from cash")
        elif accrual <= 0:
            greens.append("accruals negative, so earnings are backed by cash")

    if fcf_positive is not None:
        have += 1
        if fcf_positive:
            greens.append("free cash flow positive")
        else:
            concerns.append("free cash flow negative: the company uses more cash than it makes")

    if icr is not None:
        have += 1
        if icr >= ICR_SAFE:
            greens.append(f"interest coverage {icr}x (comfortable)")
        elif icr < ICR_STRESS:
            concerns.append(f"interest coverage only {icr}x: interest is hard to pay")

    if debt_chg_pct is not None:
        have += 1
        if debt_chg_pct > DEBT_RISE_BAD * 100:
            concerns.append(f"total debt +{debt_chg_pct}%, rising fast")
        elif debt_chg_pct < -10:
            greens.append(f"debt {debt_chg_pct}% (de-leveraging)")

    if earn_trend:
        have += 1
        if earn_trend == "DECLINING":
            concerns.append("net profit falling")
        elif earn_trend == "GROWING":
            greens.append("net profit growing")

    n_concern = len(concerns)
    if n_concern >= 2:
        label = "RED_FLAG"
    elif n_concern == 1:
        label = "WATCH"
    elif len(greens) >= 2:
        label = "CLEAN"
    else:
        label = "WATCH"
    confidence = round(have / 6 * 100)
    return {"label": label, "greens": greens, "concerns": concerns,
            "metrics_available": have, "confidence_pct": confidence}


# ----------------------------------------------------------------- network shell
def _row(df, key, n=4):
    """Newest-first list of up to n values for a statement row label, NaN-safe; [] on miss."""
    try:
        if df is not None and key in df.index:
            return [float(v) for v in df.loc[key].values[:n] if v is not None and v == v]
    except Exception:
        pass
    return []


def _is_financial(t) -> bool:
    """True for banks / NBFCs / insurers — for them OCF/FCF/cash-conversion/debt are NOT
    meaningful (borrowings/deposits ARE the raw material). Applying industrial ratios to a
    bank = false 'rot' flags (the Rule #66 lesson). None-safe -> False on any failure."""
    try:
        return (t.info or {}).get("sector") == "Financial Services"
    except Exception:
        return False


def analyze_symbol(symbol: str) -> dict:
    """Read yfinance statements for one NSE symbol and score earnings quality.
    Every field independent + None-safe — sparse data lowers confidence, never fakes.
    Financials: industrial cash/debt ratios suppressed (only earnings-trend applies)."""
    import yfinance as yf
    t = yf.Ticker(f"{symbol}.NS")
    out = {"symbol": symbol}
    try:
        cf = getattr(t, "cashflow", None)
        bs = getattr(t, "balance_sheet", None)
        inc = getattr(t, "income_stmt", None)
    except Exception as e:
        return {**out, "label": "UNKNOWN", "concerns": [],
                "verdict": f"statement fetch failed: {e!r}", "confidence_pct": 0}

    nis = _row(inc, "Net Income", 4)
    etrend = earnings_trend(nis)
    financial = _is_financial(t)

    if financial:
        # Bank/NBFC/insurer: cash-flow + debt ratios don't apply — only the profit trend does.
        cc = ac = fcf_pos = icr = dchg = None
        note = "Bank, lender or insurer: cash-flow and debt ratios do not apply, so only the profit trend is checked"
    else:
        ocf = _row(cf, "Operating Cash Flow", 1)
        pat = _row(inc, "Net Income", 1)
        fcf = _row(cf, "Free Cash Flow", 1)
        ebit = _row(inc, "EBIT", 1)
        intr = _row(inc, "Interest Expense", 1)
        debts = _row(bs, "Total Debt", 4)
        equity = _row(bs, "Stockholders Equity", 1) or _row(bs, "Common Stock Equity", 1)

        ocf1 = ocf[0] if ocf else None
        pat1 = pat[0] if pat else None
        cc = cash_conversion(ocf1, pat1)
        ac = accrual_ratio(ocf1, pat1)
        fcf_pos = (fcf[0] > 0) if fcf else None
        icr = interest_coverage(ebit[0] if ebit else None, intr[0] if intr else None)
        # only flag rising debt when it's MATERIAL vs equity (else near-debt-free % is noise)
        de = (debts[0] / equity[0]) if (debts and equity and equity[0] > 0) else None
        dchg = debt_change_pct(debts) if (de is not None and de >= DE_MATERIAL) else None
        note = None

    sc = score_quality(cash_conv=cc, accrual=ac, fcf_positive=fcf_pos,
                       icr=icr, debt_chg_pct=dchg, earn_trend=etrend)
    out.update(sc)
    if financial:
        out["sector"] = "Financial Services"
    if note:
        out["note"] = note
    out["raw"] = {"cash_conversion": cc, "accrual_ratio": ac, "fcf_positive": fcf_pos,
                  "interest_coverage": icr, "debt_change_pct": dchg, "earnings_trend": etrend,
                  "net_income_cr": [round(v / 1e7) for v in nis] if nis else []}
    return out


def build(symbols: list = None, write: bool = True) -> dict:
    """Run the rot-detector over broker-truth holdings (or a given list)."""
    if symbols is None:
        try:
            from shared import holdings_store as hs
            symbols = sorted({h["symbol"] for h in hs.as_holdings()})
        except Exception:
            symbols = []
    rows = [analyze_symbol(s) for s in symbols]
    order = {"RED_FLAG": 0, "WATCH": 1, "CLEAN": 2, "UNKNOWN": 3}
    rows.sort(key=lambda r: order.get(r.get("label"), 9))
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(rows),
        "red_flags": [r["symbol"] for r in rows if r.get("label") == "RED_FLAG"],
        "rows": rows,
        "lesson": ("A profit figure can mislead; cash is harder to fake. This looks at cash conversion "
                   "(OCF/PAT), accruals, free cash flow, interest coverage and debt, and lists the "
                   "concerns for each company. It describes past accounts and predicts nothing. "
                   "The free data has gaps: confidence % says how much of it was found."),
    }
    if write:
        write_json(output_path("earnings_quality.json", "reports"), out)
    return out


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    o = build()
    print(f"EARNINGS-QUALITY rot-detector — {o['count']} holdings ({len(o['red_flags'])} red flags)")
    for r in o["rows"]:
        print(f"  {r['symbol']:<12} {r.get('label','?'):<9} conf {r.get('confidence_pct',0):>3}%  "
              + ("; ".join(r.get("concerns", [])) or "no concerns"))
