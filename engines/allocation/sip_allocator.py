"""
SIP ALLOCATOR — splits the monthly amount across stocks with your own rules.

WHY THIS EXISTS (and how it differs from its neighbours):
  - capital_allocation.py is a BUCKET router (SIP -> emergency -> opportunity -> reinvest);
    it decides how many rupees flow to "buy stocks", not WHICH stocks.
  - deep_value_alert.py is a WHOLE-MARKET dip scan; it lists opportunities, not a monthly plan.
  - THIS engine takes this month's rupees and works out an example split in whole shares
    from two rules: dividend yield and dividend safety. It is arithmetic on your own data,
    not advice (Rule #57). No auto-trade, no prediction (Rule #65).

WHAT THE RULES ARE BASED ON:
  - docs/FACTOR_ABLATION.md: the factors that EARN their place are YIELD, LOW-VOL, LOW-DRAWDOWN.
    growth / consistency / momentum are DEAD WEIGHT — we do NOT rank on them. Dividend-safety
    (SAFE > MODERATE) is the low-risk / durability proxy here.
  - Constant SIP is optimal — we never valuation-time the AMOUNT, only the destination.

REMOVED 28-Aug-2026 — the dip-hold scoring bonus. This module used to describe dip-buy-and-hold
as "the ONLY validated timing edge" and give any candidate flagged `is_dip` (from
deep_value_alert.json's buy_now) a +5.0 score bonus on that basis — but that claim was
FALSIFIED 26-Jun-2026, before this fix landed: a matched RANDOM entry beats it (dip_steelman.json,
trade-level n=1382, p=0.0; dip_clusterrobust.json, stock-level clustering-robust, random beat
dip in 45 of 47 stocks, p=0.0). This was not a text
error: the bonus changed the split itself. Measured before removal, it pushed one name out of
the top three and changed another name's quantity.
No replacement factor was added. "Currently down from its own recent high" (deep_value_alert's
is_dip signal) is NOT the same thing as the validated low-drawdown FACTOR_ABLATION factor above
— low-drawdown there measures a stock's HISTORICAL volatility/drawdown PROFILE (a stability
trait); is_dip is a MOMENTARY price-level fact (how far below a recent peak, right now). Folding
the second into a "low-drawdown" bonus would have been exactly the reflex that created this bug
in the first place — smuggling the same tilt back in under a defensible-sounding name. yield_pct
already fully prices "cheaper now = more current income per rupee spent"; nothing further about
price level earns a place on TOP of that. `is_dip` is still read and still appears in `ranked[]`
for transparency, but no longer affects score_candidate, _reason(), or _source().

READS (degrades gracefully if any file is missing):
  income.json (sip.amount) [+ capital_store.json opportunity.balance if > 0] = investable Rs;
  holdings_store (current lots); dividend_roadmap.json (yield-on-cost per holding);
  dividend_safety.json (SAFE/MODERATE/DANGER + cut_radar — DANGER/cut names are excluded);
  deep_value_alert.json (buy_now = candidate source for NEW buys; informational is_dip flag
    only, does not affect scoring — see REMOVED note above);
  live_prices.json cache (whole-share math; never guess a price — Rule #1).

WRITES: outputs/reports/sip_allocation.json (artifact_type canonical-adjacent, Rule #67).

The two pure functions — `score_candidate` and `allocate_sip` — carry all the logic and are
unit-tested offline (no network).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ----------------------------------------------------------------- tiny helpers
def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


_EPS = 1e-6   # float-safety only; far below the Rs 0.01 price granularity, so it can never
              # let a real over-spend through nor round a real 6.9 up to 7 shares.


# ----------------------------------------------------------------- PURE: scoring
_SAFETY_POINTS = {"SAFE": 6.0, "MODERATE": 3.0}   # SAFE > MODERATE (durability = low-risk proxy)


def score_candidate(c: dict) -> float:
    """PURE. Score a candidate on VALIDATED factors ONLY (FACTOR_ABLATION):
        yield (earned) + safety points (low-risk proxy).
    growth / consistency / momentum are deliberately NOT read — they are dead weight. Nor is
    is_dip: the dip-hold scoring bonus this function used to add was removed 28-Aug-2026 (see
    module docstring) after dip-hold was FALSIFIED — no replacement factor was substituted.
    """
    yld = max(0.0, _f(c.get("yield_pct")))            # YIELD factor (yoc for holdings, div-yield for new)
    safety = _SAFETY_POINTS.get(c.get("safety_label"), 0.0)
    return round(yld + safety, 4)


# ----------------------------------------------------------------- PURE: reasons
def _reason(c: dict) -> str:
    """is_dip does NOT appear here (removed 28-Aug-2026, see module docstring) — the reason
    text must not claim a validated edge the score no longer relies on."""
    lbl = c.get("safety_label") or "unrated"
    yld = _f(c.get("yield_pct"))
    if c.get("kind") == "new":
        return f"Not held yet; dividend yield {yld:.2f}%, dividend safety {lbl}."
    return f"Already held; dividend safety {lbl}, yield on your cost {yld:.2f}%."


def _source(c: dict) -> list:
    """is_dip no longer adds a citation here (removed 28-Aug-2026) — it does not influence
    the split any more, so it should not appear to justify it."""
    s = []
    lbl = c.get("safety_label")
    if lbl:
        s.append(f"dividend_safety.json ({lbl})")
    if c.get("kind") == "topup":
        s.append("dividend_roadmap.json (yield_on_cost)")
    else:
        s.append("deep_value_alert.json (buy_now)")
    s.append("docs/FACTOR_ABLATION.md (yield+lowvol+lowdd earned factors)")
    return list(dict.fromkeys(s))   # dedupe, preserve order


# ----------------------------------------------------------------- PURE: allocator
def allocate_sip(investable, candidates, max_names: int = 3) -> dict:
    """PURE. Split `investable` rupees into whole shares.

    candidates: list of dicts {symbol, price, yield_pct, safety_label (SAFE/MODERATE/DANGER/None),
                cut_radar (bool), is_dip (bool), kind ('topup'|'new'), current_yield}.

    Rules honoured:
      - DANGER / cut_radar / no-live-price candidates are EXCLUDED (with a logged reason).
      - rank by validated factors only (score_candidate); tie-break by yield then symbol.
      - fund the top `max_names` (2-3) affordable names — spread, never dump all into one.
      - qty = floor(budget_share / price); round DOWN; total spend never exceeds investable.

    Returns {investable_rs, picks, leftover_cash, ranked, excluded}.
    """
    investable = max(0.0, _f(investable))

    # 1. normalize + hard filters ------------------------------------------------
    eligible, excluded = [], []
    for raw in (candidates or []):
        sym = str(raw.get("symbol") or "").upper().strip()
        if not sym:
            continue
        price = round(_f(raw.get("price")), 2)
        if price <= 0:
            excluded.append({"symbol": sym, "reason": "no live price — skipped (never guess a price, Rule #1)"})
            continue
        if raw.get("safety_label") == "DANGER":
            excluded.append({"symbol": sym, "reason": "dividend_safety label DANGER — excluded from buys"})
            continue
        if raw.get("cut_radar"):
            excluded.append({"symbol": sym, "reason": "on dividend cut_radar — excluded (income at risk)"})
            continue
        c = dict(raw)
        c["symbol"] = sym
        c["price"] = price
        c["score"] = score_candidate(c)
        eligible.append(c)

    # 2. rank (validated factors only; deterministic tie-break) -------------------
    eligible.sort(key=lambda c: (-c["score"], -_f(c.get("yield_pct")), c["symbol"]))
    ranked = [{"symbol": c["symbol"], "score": c["score"],
               "yield_pct": round(_f(c.get("yield_pct")), 2), "is_dip": bool(c.get("is_dip"))}
              for c in eligible]

    # 3. select the top affordable names (spread across 2-3) ----------------------
    selected = [c for c in eligible if c["price"] <= investable][:max(1, int(max_names))]

    # 4. whole-share allocation: rank-ordered round-robin (1 share/turn) ----------
    #    Spreads across the top names instead of dumping the whole budget into #1;
    #    higher-ranked names get first pick each pass; naturally floors + caps spend.
    qty = {c["symbol"]: 0 for c in selected}
    remaining = investable
    progress = bool(selected)
    while progress:
        progress = False
        for c in selected:                                   # rank order (highest score first)
            if remaining + _EPS >= c["price"]:
                qty[c["symbol"]] += 1
                remaining -= c["price"]
                progress = True

    # 5. build the buy list (rank order, funded names only) -----------------------
    picks = []
    for c in selected:
        q = qty[c["symbol"]]
        if q <= 0:
            continue
        picks.append({
            "symbol": c["symbol"],
            "qty": q,
            "price": c["price"],
            "cost_rs": round(q * c["price"], 2),
            "current_yield": (round(_f(c.get("current_yield")), 2)
                              if c.get("current_yield") is not None else None),
            "score": c["score"],
            "reason": _reason(c),
            "source": _source(c),
        })
    leftover = round(investable - sum(p["cost_rs"] for p in picks), 2)
    return {
        "investable_rs": round(investable, 2),
        "picks": picks,
        "leftover_cash": leftover,
        "ranked": ranked,
        "excluded": excluded,
    }


# ----------------------------------------------------------------- IMPURE: gather
def _read(rel_parts, default):
    from shared.paths import read_json, ROOT_DIR
    return read_json(ROOT_DIR.joinpath(*rel_parts), default)


def gather() -> dict:
    """Collect every input (all optional; degrade gracefully). No prediction, no network here
    beyond the cached price file."""
    # investable = committed SIP (+ freed opportunity cash if any)
    sip_amt = 0.0
    try:
        from shared import income_store as inc
        sip_amt = _f(inc.get_sip().get("amount"))
    except Exception:
        sip_amt = _f((_read(["income.json"], {}).get("sip") or {}).get("amount"))
    opp = _f((_read(["capital_store.json"], {}).get("opportunity") or {}).get("balance"))
    opp = opp if opp > 0 else 0.0                    # add only freed capital (> 0)

    holdings = []
    try:
        from shared import holdings_store as hs
        holdings = hs.as_holdings()
    except Exception:
        holdings = []

    per_stock = {}
    for r in ((_read(["outputs", "reports", "dividend_roadmap.json"], {})
               .get("current_state") or {}).get("per_stock") or []):
        per_stock[str(r.get("symbol", "")).upper()] = r

    safety = _read(["outputs", "reports", "dividend_safety.json"], {})
    safety_rows = {str(r.get("symbol", "")).upper(): r for r in (safety.get("rows") or [])}
    danger_set = {str(s).upper() for s in (safety.get("danger") or [])}
    cut_set = {str(s).upper() for s in (safety.get("cut_radar") or [])}

    buy_now = {}
    for e in (_read(["outputs", "signals", "deep_value_alert.json"], {}).get("buy_now") or []):
        sym = str(e.get("symbol") or e.get("ticker") or "").upper().strip()
        if sym:
            buy_now[sym] = e

    prices = {}
    try:
        from shared import live_prices as lp
        prices, _ = lp.get_cached_prices()
    except Exception:
        prices = {}

    return {"sip": sip_amt, "opportunity": opp, "investable": round(sip_amt + opp, 2),
            "holdings": holdings, "per_stock": per_stock, "safety_rows": safety_rows,
            "danger_set": danger_set, "cut_set": cut_set, "buy_now": buy_now, "prices": prices}


def build_candidates(g: dict) -> list:
    """Assemble candidates: SAFE/MODERATE existing holdings (top-ups) + deep_value buy_now
    names (new buys). Dip candidates that we already hold are simply flagged is_dip on the
    top-up. Never guesses a price (Rule #1) — a name with no usable price is dropped downstream."""
    def safety_of(sym):
        row = g["safety_rows"].get(sym)
        label = (row or {}).get("label")
        cut = bool(sym in g["cut_set"] or ((row or {}).get("cut_radar") or {}).get("flag"))
        return label, cut

    def price_of(sym, *fallbacks):
        p = _f(g["prices"].get(sym))                 # 1) live_prices cache (Rule #29 tier #1)
        if p > 0:
            return round(p, 2), "live_prices.json (cache)"
        for val, src in fallbacks:                   # 2) deep_value cmp  3) roadmap value/shares
            val = _f(val)
            if val > 0:
                return round(val, 2), src
        return 0.0, None

    cands = {}
    # --- top-ups: existing SAFE/MODERATE holdings ---
    for h in g["holdings"]:
        sym = str(h.get("symbol", "")).upper().strip()
        if not sym:
            continue
        label, cut = safety_of(sym)
        if label not in ("SAFE", "MODERATE"):        # only confirmed-safe holdings get topped up
            continue
        ps = g["per_stock"].get(sym, {})
        rm_price = (_f(ps.get("current_value")) / _f(ps.get("shares"))
                    if _f(ps.get("shares")) > 0 else 0.0)
        dv = g["buy_now"].get(sym) or {}
        price, psrc = price_of(sym, (dv.get("cmp") or dv.get("price"), "deep_value_alert.json (cmp)"),
                               (rm_price, "dividend_roadmap.json (value/shares)"))
        cands[sym] = {
            "symbol": sym, "kind": "topup", "price": price, "price_source": psrc,
            "yield_pct": _f(ps.get("yield_on_cost")), "current_yield": ps.get("current_yield"),
            "safety_label": label, "cut_radar": cut, "is_dip": sym in g["buy_now"],
        }
    # --- new buys: deep_value buy_now names we don't already hold ---
    for sym, e in g["buy_now"].items():
        if sym in cands:
            cands[sym]["is_dip"] = True               # already a holding — just a dip flag
            continue
        label, cut = safety_of(sym)
        price, psrc = price_of(sym, (e.get("cmp") or e.get("price"), "deep_value_alert.json (cmp)"))
        cands[sym] = {
            "symbol": sym, "kind": "new", "price": price, "price_source": psrc,
            "yield_pct": _f(e.get("div_yield")), "current_yield": e.get("div_yield"),
            "safety_label": label, "cut_radar": cut, "is_dip": True,
        }
    return list(cands.values())


# ----------------------------------------------------------------- build + write
def build(write: bool = True) -> dict:
    g = gather()
    candidates = build_candidates(g)
    result = allocate_sip(g["investable"], candidates)

    try:
        from shared.canonical import meta_block
        meta = meta_block("canonical-adjacent", "engines/allocation/sip_allocator.py",
                          canonical_source="income.json")
    except Exception:
        meta = {"artifact_type": "canonical-adjacent",
                "generated_by": "engines/allocation/sip_allocator.py",
                "canonical_source": "income.json"}

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sources": ["income.json", "capital_store.json", "holdings.json",
                    "dividend_roadmap.json", "dividend_safety.json", "deep_value_alert.json",
                    "outputs/cache/live_prices.json", "docs/FACTOR_ABLATION.md"],
        "investable_rs": g["investable"],
        "investable_breakdown": {"monthly_sip": g["sip"], "opportunity_added": g["opportunity"]},
        "candidates_considered": len(candidates),
        "picks": result["picks"],
        "leftover_cash": result["leftover_cash"],
        "ranked": result["ranked"],
        "excluded": result["excluded"],
        "factor_basis": "yield+lowvol+lowdd earned; growth/momentum dead — FACTOR_ABLATION",
        "disclaimer": ("An example split by fixed rules (yield and dividend safety), not advice and not "
                       "a prediction. No orders are placed."),
    }
    if write:
        from shared.paths import write_json, output_path
        write_json(output_path("sip_allocation.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print("=" * 66)
    print(f"SIP ALLOCATOR ({out['generated']} IST) — investable Rs {out['investable_rs']:.0f} "
          f"(SIP {out['investable_breakdown']['monthly_sip']:.0f}"
          f" + opp {out['investable_breakdown']['opportunity_added']:.0f})")
    print("=" * 66)
    if not out["picks"]:
        print("  No stock passes the rules this month, or one share costs more than the amount.")
    for p in out["picks"]:
        cy = f"{p['current_yield']:.2f}%" if p["current_yield"] is not None else "n/a"
        print(f"  {p['qty']:>4} x {p['symbol']:<11} @ Rs {p['price']:>9.2f} "
              f"= Rs {p['cost_rs']:>9.2f}  (yield {cy})")
        print(f"        {p['reason']}")
    print(f"  Leftover cash: Rs {out['leftover_cash']:.2f}")
    if out["excluded"]:
        print("  Excluded:")
        for e in out["excluded"]:
            print(f"    - {e['symbol']}: {e['reason']}")
    print("  " + out["disclaimer"])


if __name__ == "__main__":
    _print(build())
