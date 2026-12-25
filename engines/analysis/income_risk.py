"""
INCOME RISK LENS — the dividend-investor's REAL risk: income concentration + income-at-risk.

WHY (CFO "What risks require attention?"): portfolio_risk_engine already measures PRICE-weight
concentration (which stock is the biggest slice of *market value*). But a dividend-FIRE investor
lives off INCOME, and income risk is DIFFERENT: a stock can be a tiny slice of portfolio value yet
pay a huge slice of the monthly dividend, and a "safe-looking" balance sheet can still be on
cut-radar. This engine answers two income questions the price lens can't:

  1. INCOME CONCENTRATION — how much of the monthly dividend rides on one stock (share %, HHI,
     effective number of income sources). Flag if any single stock > 25% of income.
  2. INCOME AT RISK — how much monthly dividend ₹ comes from holdings the durability lens flags
     DANGER or cut-radar. Flag if > 10% of income sits on shaky payers.

HONEST (Rule #65): this MEASURES current income structure + durability-flagged income. It does NOT
predict prices or dividend cuts. Advisory only (Rule #57 — paper, review-support, never auto-trade).
Rule #67: artifact_type = canonical-adjacent — it READS the canonical dividend_roadmap.json (income)
and dividend_safety.json (durability) and never re-computes a divergent headline dividend figure.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import read_json, write_json, output_path

try:
    from shared.canonical import meta_block
except Exception:  # pragma: no cover - defensive
    def meta_block(artifact_type, generated_by, canonical_source=None):
        m = {"artifact_type": artifact_type, "generated_by": generated_by,
             "schema_version": "1.0"}
        if canonical_source:
            m["canonical_source"] = canonical_source
        return m

# ---- config (module constants, per the feature contract) -------------------
CONCENTRATION_TOL_PCT = 25.0     # single-stock share of monthly income above this = flag
INCOME_AT_RISK_TOL_PCT = 10.0    # % of monthly income on DANGER/cut-radar payers above this = flag

ROADMAP_FILE = "outputs/reports/dividend_roadmap.json"
SAFETY_FILE = "outputs/reports/dividend_safety.json"
OUTPUT_REL = "income_risk.json"

# A durability label that means the income itself is fragile. DANGER is the safety engine's
# lowest band (score < 45); cut-radar is a separate "cut risk rising" flag a stock can carry
# even while MODERATE/SAFE-scored.
AT_RISK_LABELS = {"DANGER"}


# ============================================================================
# PURE FUNCTIONS (offline, deterministic, unit-testable — no I/O)
# ============================================================================
def monthly_income_map(per_stock) -> dict:
    """PURE. Build {symbol: monthly_dividend_₹} from dividend_roadmap.json's
    current_state.per_stock. Each holding carries an `annual_dividend`; some may also carry an
    explicit `monthly_dividend`. Prefer the explicit monthly figure, else annual/12. Non-payers
    (0 / missing) are dropped — they carry no income and are out of scope for income risk."""
    out: dict[str, float] = {}
    for h in per_stock or []:
        if not isinstance(h, dict):
            continue
        sym = str(h.get("symbol") or "").strip()
        if not sym:
            continue
        m = h.get("monthly_dividend")
        if m is None:
            a = h.get("annual_dividend")
            m = (a / 12.0) if isinstance(a, (int, float)) else None
        if not isinstance(m, (int, float)):
            continue
        m = float(m)
        if m <= 0:
            continue
        out[sym] = out.get(sym, 0.0) + m
    return out


def safety_lookup(rows, cut_radar=None, danger=None) -> dict:
    """PURE. Build {SYMBOL: {label, on_cut_radar, at_risk}} from dividend_safety.json.

    A holding is `at_risk` if its durability label is DANGER (in AT_RISK_LABELS) OR it is on the
    cut-radar. Cut-radar membership is read from BOTH the top-level `cut_radar` list AND each row's
    `cut_radar` field (which is a {flag, level, reasons} dict, or a bool in older shapes). The
    top-level `danger` list is also honoured even if no matching row is present."""
    cut_set = {str(s).upper() for s in (cut_radar or [])}
    danger_set = {str(s).upper() for s in (danger or [])}
    out: dict[str, dict] = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").upper()
        if not sym:
            continue
        label = r.get("label")
        rcr = r.get("cut_radar")
        on_radar = sym in cut_set
        if isinstance(rcr, dict):
            on_radar = on_radar or bool(rcr.get("flag"))
        elif isinstance(rcr, bool):
            on_radar = on_radar or rcr
        is_danger = (label in AT_RISK_LABELS) or (sym in danger_set)
        out[sym] = {
            "label": label,
            "on_cut_radar": bool(on_radar),
            "at_risk": bool(is_danger or on_radar),
        }
    # symbols present only in the top-level lists (no full row) — still record them.
    for sym in cut_set | danger_set:
        if sym not in out:
            out[sym] = {
                "label": "DANGER" if sym in danger_set else None,
                "on_cut_radar": sym in cut_set,
                "at_risk": True,
            }
    return out


def income_concentration(monthly_map) -> dict:
    """PURE. Income-concentration math over {symbol: monthly_div}. Self-consistent: shares are a
    fraction of the SUM of the inputs, so they add to 100% and HHI is coherent.

    Returns total_monthly, shares (list of {symbol, monthly_div, share_pct} sorted desc),
    top_symbol, top_concentration_pct, hhi (Σ fraction², 0..1) and effective_n (1/hhi)."""
    items = [(str(s), float(v)) for s, v in (monthly_map or {}).items() if isinstance(v, (int, float)) and v > 0]
    total = sum(v for _, v in items)
    shares = []
    for s, v in items:
        share = (v / total * 100.0) if total > 0 else 0.0
        shares.append({"symbol": s, "monthly_div": round(v, 2), "share_pct": round(share, 2)})
    shares.sort(key=lambda x: (-x["monthly_div"], x["symbol"]))
    hhi = round(sum((v / total) ** 2 for _, v in items), 4) if total > 0 else 0.0
    effective_n = round(1.0 / hhi, 2) if hhi > 0 else 0.0
    top_symbol = shares[0]["symbol"] if shares else None
    top_pct = shares[0]["share_pct"] if shares else 0.0
    return {
        "total_monthly": round(total, 2),
        "shares": shares,
        "top_symbol": top_symbol,
        "top_concentration_pct": top_pct,
        "hhi": hhi,
        "effective_n": effective_n,
    }


def income_at_risk(monthly_map, safety) -> dict:
    """PURE. Sum of monthly dividend ₹ from holdings flagged DANGER or on cut-radar, plus that as a
    % of total monthly income, and the list of symbols. `safety` is the safety_lookup() output."""
    items = [(str(s), float(v)) for s, v in (monthly_map or {}).items() if isinstance(v, (int, float)) and v > 0]
    total = sum(v for _, v in items)
    safety = safety or {}
    at_risk = [(s, v) for s, v in items if safety.get(s.upper(), {}).get("at_risk")]
    rs = round(sum(v for _, v in at_risk), 2)
    pct = round(rs / total * 100.0, 2) if total > 0 else 0.0
    return {
        "rs_monthly": rs,
        "pct": pct,
        "symbols": sorted(s for s, _ in at_risk),
    }


def compute(monthly_map, safety) -> dict:
    """PURE. The full income-risk block: enriched per_stock, concentration, income-at-risk, flags,
    and a one-line summary. Aggregates income_concentration() + income_at_risk() + safety labels."""
    safety = safety or {}
    conc = income_concentration(monthly_map)
    risk = income_at_risk(monthly_map, safety)
    total = conc["total_monthly"]

    per_stock = []
    for row in conc["shares"]:
        sym = row["symbol"]
        info = safety.get(sym.upper(), {})
        per_stock.append({
            "symbol": sym,
            "monthly_div": row["monthly_div"],
            "share_pct": row["share_pct"],
            "safety_label": info.get("label") or "UNKNOWN",
            "at_risk": bool(info.get("at_risk")),
        })

    flags = []
    top_sym = conc["top_symbol"]
    top_pct = conc["top_concentration_pct"]
    if top_pct > CONCENTRATION_TOL_PCT:
        flags.append(
            f"INCOME CONCENTRATION: {top_sym} = {top_pct}% of monthly dividend "
            f"(> {CONCENTRATION_TOL_PCT:.0f}% tol)"
        )
    if risk["pct"] > INCOME_AT_RISK_TOL_PCT:
        flags.append(
            f"INCOME AT RISK: {risk['pct']}% of monthly dividend from DANGER/cut-radar "
            f"holdings (> {INCOME_AT_RISK_TOL_PCT:.0f}% tol) — {', '.join(risk['symbols'])}"
        )

    if per_stock:
        summary = (
            f"Rs {total:.2f}/mo income across {len(per_stock)} payers; top = "
            f"{top_sym} {top_pct}% (effective_n {conc['effective_n']}); "
            f"{risk['pct']}% at risk on {len(risk['symbols'])} holding(s)."
        )
    else:
        summary = "No dividend-paying holdings found — nothing to assess for income risk."

    return {
        "total_monthly_dividend": total,
        "per_stock": per_stock,
        "top_concentration_pct": top_pct,
        "hhi": conc["hhi"],
        "effective_n": conc["effective_n"],
        "income_at_risk": {
            "rs_monthly": risk["rs_monthly"],
            "pct": risk["pct"],
            "symbols": risk["symbols"],
        },
        "flags": flags,
        "summary": summary,
    }


# ============================================================================
# I/O + assembly (impure — reads canonical artifacts, writes the report)
# ============================================================================
def _load_inputs():
    """Read the two canonical artifacts, degrading gracefully if either is missing."""
    roadmap = read_json(os.path.join(_ROOT, ROADMAP_FILE), default=None)
    safety_doc = read_json(os.path.join(_ROOT, SAFETY_FILE), default=None)

    per_stock, canonical_monthly = [], None
    if isinstance(roadmap, dict):
        cs = roadmap.get("current_state") or {}
        per_stock = cs.get("per_stock") or []
        canonical_monthly = cs.get("monthly_dividend")

    rows, cut_radar, danger = [], [], []
    if isinstance(safety_doc, dict):
        rows = safety_doc.get("rows") or []
        cut_radar = safety_doc.get("cut_radar") or []
        danger = safety_doc.get("danger") or []

    return {
        "roadmap_ok": isinstance(roadmap, dict),
        "safety_ok": isinstance(safety_doc, dict),
        "per_stock": per_stock,
        "canonical_monthly": canonical_monthly,
        "rows": rows,
        "cut_radar": cut_radar,
        "danger": danger,
    }


def build() -> dict:
    """Assemble the full income_risk.json payload (does not write)."""
    inp = _load_inputs()
    monthly_map = monthly_income_map(inp["per_stock"])
    safety = safety_lookup(inp["rows"], cut_radar=inp["cut_radar"], danger=inp["danger"])
    result = compute(monthly_map, safety)

    sources = [
        {
            "file": ROADMAP_FILE,
            "used_for": "current_state.per_stock (monthly dividend per holding) + "
                        "current_state.monthly_dividend (portfolio total, cross-check)",
            "available": inp["roadmap_ok"],
        },
        {
            "file": SAFETY_FILE,
            "used_for": "rows[].label + rows[].cut_radar + top-level cut_radar/danger "
                        "(income-at-risk durability flags)",
            "available": inp["safety_ok"],
        },
    ]

    if not inp["roadmap_ok"]:
        result.setdefault("flags", []).insert(
            0, "DATA GAP: dividend_roadmap.json missing/unreadable — income figures unavailable")
    if not inp["safety_ok"]:
        result.setdefault("flags", []).insert(
            0, "DATA GAP: dividend_safety.json missing/unreadable — income-at-risk not assessed")

    payload = {
        "_meta": meta_block(
            "canonical-adjacent",
            "engines/analysis/income_risk.py",
            canonical_source=ROADMAP_FILE,
        ),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "canonical_monthly_dividend": inp["canonical_monthly"],
        "concentration_tol_pct": CONCENTRATION_TOL_PCT,
        "income_at_risk_tol_pct": INCOME_AT_RISK_TOL_PCT,
        **result,
        "disclaimer": (
            "Advisory only (Rule #57 — paper/review-support, never auto-trade). "
            "Measures CURRENT income concentration + durability-flagged income; it does NOT "
            "predict prices or dividend cuts (Rule #65)."
        ),
    }
    return payload


def run() -> dict:
    """Headless entry for the app/cron layer: build + write + return the payload."""
    payload = build()
    try:
        write_json(output_path(OUTPUT_REL, "reports"), payload)
    except Exception as e:  # pragma: no cover - defensive
        print(f"save failed: {e}")
    return payload


def main():
    payload = run()
    print("=" * 72)
    print("INCOME RISK LENS — income concentration + income-at-risk")
    print(f"Generated: {payload.get('generated')}")
    print("=" * 72)
    print(f"Total monthly dividend: Rs {payload.get('total_monthly_dividend', 0):.2f}"
          f"  (canonical: {payload.get('canonical_monthly_dividend')})")
    ps = payload.get("per_stock", [])
    print(f"\n[INCOME BY HOLDING] {len(ps)} payers"
          f" | HHI {payload.get('hhi')} | effective_n {payload.get('effective_n')}")
    print(f"{'Symbol':<14}{'Rs/mo':>9}{'Share%':>9}{'Safety':<12}{'AtRisk':>8}")
    print("-" * 72)
    for h in ps:
        print(f"{h['symbol']:<14}{h['monthly_div']:>9.2f}{h['share_pct']:>9.2f}  "
              f"{str(h['safety_label']):<10}{'YES' if h['at_risk'] else '.':>8}")
    print("-" * 72)
    iar = payload.get("income_at_risk", {})
    print(f"Income at risk: Rs {iar.get('rs_monthly', 0):.2f}/mo "
          f"({iar.get('pct', 0)}%) on {', '.join(iar.get('symbols', [])) or 'none'}")
    print(f"Top concentration: {payload.get('top_concentration_pct')}% "
          f"(tol {CONCENTRATION_TOL_PCT:.0f}%)")
    flags = payload.get("flags", [])
    print(f"\n[FLAGS: {len(flags)}]")
    for f in flags:
        print(f"  ! {f}")
    if not flags:
        print("  none — income well-diversified and durably sourced")
    print(f"\n{payload.get('summary')}")


if __name__ == "__main__":
    main()
