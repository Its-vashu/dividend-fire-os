"""
CONSOLIDATED NET WORTH — the ONE true number across all assets.

Sums the three sleeves so /goal, /income, /risk finally see the WHOLE corpus, not just
equity (~half). Equity = holdings_store lots × live cached price (fallback to cost when a
price is missing); MF = assets_store units × latest NAV, falling back to the broker's
reported value when the unit count is unknown (a folio with neither stays UNKNOWN and is
excluded, never zeroed — see consolidated_networth); US = assets_store lump. Writes
outputs/reports/networth.json so cron engines (income_lever, dividend_roadmap) can read a
cached corpus without doing their own network fetch. Pure-ish + degrades gracefully.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))  # shared/ -> repo root
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import holdings_store as hs
from shared import assets_store as a

NETWORTH_FILE = str(output_path("networth.json", "reports"))


def _equity_value() -> tuple:
    """(value, n_priced, n_total) for equity lots using the live price cache; lots whose
    price is missing fall back to cost (qty × buy_avg) so the total is never understated."""
    try:
        from shared import live_prices as lp
        lots = hs.load_lots()
        syms = sorted({l["symbol"] for l in lots if l.get("symbol")})
        prices, _ = lp.get_cached_prices(syms)
    except Exception:
        lots, prices = hs.load_lots(), {}
    val, n_priced = 0.0, 0
    for l in lots:
        qty = float(l.get("qty") or 0)
        cmp = prices.get(l.get("symbol"))
        if cmp is not None:
            val += qty * float(cmp)
            n_priced += 1
        else:
            val += qty * float(l.get("buy_avg") or 0)
    syms = {l.get("symbol") for l in lots if l.get("symbol")}
    return round(val, 2), n_priced, len(syms)


def consolidated_networth() -> dict:
    """The whole balance sheet: equity + MF + US, with a per-sleeve breakdown.

    HONESTY CONTRACT (Rule #30): the MF sleeve can contain a folio whose size nobody has
    measured yet — no unit count and no broker-reported value. Such a folio is EXCLUDED,
    never counted as Rs 0, so `total` is then a FLOOR rather than a complete figure. When
    that happens `is_floor` is True and `excludes_note` names what was left out, so a
    reader (or the daily brief) can never mistake the floor for the whole number.
    """
    eq, n_priced, n_total = _equity_value()
    store = a.load()
    val = a.mf_valuation(store)
    mf, us = val["value"], a.us_value(store)
    total = round(eq + mf + us, 2)
    def pct(x):
        return round(x / total * 100, 1) if total else 0.0
    unknown = val["unknown_funds"]
    return {
        "total": total,
        # True => `total` omits at least one folio of unknown value: a lower bound.
        "is_floor": val["is_floor"],
        "excludes_note": (
            f"FLOOR: excludes {len(unknown)} mutual-fund folio(s) of UNKNOWN value "
            f"({', '.join(unknown)}). Their size is not known, so they are left out rather "
            f"than counted as Rs 0 (Rule #30). Real net worth is higher by that amount."
            if unknown else ""),
        "breakdown": {
            "equity": {"value": eq, "pct": pct(eq), "priced": n_priced, "holdings": n_total},
            "mutual_funds": {
                "value": mf, "pct": pct(mf), "count": len(store.get("mf", [])),
                # How the sleeve was valued, so a broker-reported figure is never mistaken
                # for one we computed from units (Rule #66 — evidence is not fungible).
                "value_known_count": sum(1 for r in val["rows"] if r["value_known"]),
                "valued_from_units": sum(1 for r in val["rows"]
                                         if r["basis"] == a.BASIS_COMPUTED),
                "valued_from_broker": sum(1 for r in val["rows"]
                                          if r["basis"] == a.BASIS_BROKER),
                "value_unknown_count": val["n_unknown"],
                "value_unknown_funds": unknown,
            },
            "us_stocks": {"value": us, "pct": pct(us)},
        },
    }


def total_networth() -> float:
    """Convenience: just the consolidated total (used to feed P0 into income/goal math)."""
    return consolidated_networth()["total"]


def build(write: bool = True) -> dict:
    nw = consolidated_networth()
    nw["generated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        from shared.canonical import meta_block
        nw["_meta"] = meta_block("canonical", "shared/networth.py")
    except Exception:
        nw["_meta"] = {"artifact_type": "canonical", "generated_by": "shared/networth.py"}
    if write:
        write_json(NETWORTH_FILE, nw)
    return nw


if __name__ == "__main__":
    nw = build()
    b = nw["breakdown"]
    print(f"NET WORTH Rs {nw['total']:,.0f}  (equity {b['equity']['pct']}% / "
          f"MF {b['mutual_funds']['pct']}% / US {b['us_stocks']['pct']}%)")
