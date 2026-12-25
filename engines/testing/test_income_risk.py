"""Pure-logic guard for the income-risk lens (income concentration + income-at-risk).

The four behaviours that matter are all PURE, so tested offline with no artifacts:
  1. per-holding income share (%) sums correctly and is sorted,
  2. top-concentration flag fires above CONCENTRATION_TOL_PCT (25%),
  3. HHI + effective_n are exact (two 50/50 payers -> HHI 0.5, effective_n 2),
  4. income-at-risk picks up DANGER-labelled AND cut-radar holdings (their Rs + % appear).
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import income_risk as ir


# hand-built inputs -----------------------------------------------------------
# roadmap-shaped per_stock rows (annual_dividend; one carries explicit monthly_dividend)
PER_STOCK = [
    {"symbol": "ALPHA", "annual_dividend": 600.0},   # -> 50/mo
    {"symbol": "BETA", "annual_dividend": 600.0},    # -> 50/mo
    {"symbol": "ZERO", "annual_dividend": 0.0},      # non-payer -> dropped
    {"symbol": "GAMMA", "monthly_dividend": 30.0},   # explicit monthly preferred
    {"no_symbol": True},                              # junk -> skipped
]

SAFETY_ROWS = [
    {"symbol": "ALPHA", "label": "SAFE", "cut_radar": {"flag": False, "reasons": []}},
    {"symbol": "BETA", "label": "DANGER", "cut_radar": {"flag": False, "reasons": []}},
    {"symbol": "GAMMA", "label": "MODERATE", "cut_radar": {"flag": True, "reasons": ["profit gir raha"]}},
]


def test_monthly_income_map_annual_and_explicit():
    m = ir.monthly_income_map(PER_STOCK)
    assert m == {"ALPHA": 50.0, "BETA": 50.0, "GAMMA": 30.0}   # ZERO + junk dropped
    assert "ZERO" not in m


def test_shares_and_hhi_two_equal_payers():
    conc = ir.income_concentration({"ALPHA": 50.0, "BETA": 50.0})
    assert conc["total_monthly"] == 100.0
    assert conc["top_concentration_pct"] == 50.0
    assert conc["hhi"] == 0.5            # 0.5^2 + 0.5^2
    assert conc["effective_n"] == 2.0    # 1 / 0.5
    shares = {r["symbol"]: r["share_pct"] for r in conc["shares"]}
    assert shares == {"ALPHA": 50.0, "BETA": 50.0}


def test_shares_uneven_exact():
    conc = ir.income_concentration({"A": 75.0, "B": 25.0})
    shares = {r["symbol"]: r["share_pct"] for r in conc["shares"]}
    assert shares == {"A": 75.0, "B": 25.0}
    assert conc["hhi"] == 0.625          # 0.75^2 + 0.25^2
    assert conc["effective_n"] == 1.6    # 1 / 0.625
    assert conc["top_symbol"] == "A"     # sorted desc by Rs


def test_single_payer_full_concentration():
    conc = ir.income_concentration({"ONLY": 100.0})
    assert conc["top_concentration_pct"] == 100.0
    assert conc["hhi"] == 1.0
    assert conc["effective_n"] == 1.0


def test_safety_lookup_danger_and_radar():
    look = ir.safety_lookup(SAFETY_ROWS)
    assert look["BETA"]["at_risk"] is True        # DANGER label
    assert look["GAMMA"]["at_risk"] is True        # cut-radar flag (label only MODERATE)
    assert look["GAMMA"]["on_cut_radar"] is True
    assert look["ALPHA"]["at_risk"] is False       # SAFE, not on radar


def test_safety_lookup_toplevel_lists():
    # a symbol present only in the top-level cut_radar / danger lists (no full row) still counts
    look = ir.safety_lookup([], cut_radar=["DELTA"], danger=["EPSILON"])
    assert look["DELTA"]["at_risk"] is True and look["DELTA"]["on_cut_radar"] is True
    assert look["EPSILON"]["at_risk"] is True and look["EPSILON"]["label"] == "DANGER"


def test_income_at_risk_rs_and_pct():
    monthly = {"ALPHA": 50.0, "BETA": 50.0, "GAMMA": 30.0}   # total 130
    safety = ir.safety_lookup(SAFETY_ROWS)
    risk = ir.income_at_risk(monthly, safety)
    # BETA (DANGER) + GAMMA (cut-radar) at risk = 50 + 30 = 80 of 130
    assert risk["rs_monthly"] == 80.0
    assert risk["pct"] == round(80.0 / 130.0 * 100, 2)   # 61.54
    assert risk["symbols"] == ["BETA", "GAMMA"]
    assert "ALPHA" not in risk["symbols"]


def test_compute_flags_and_per_stock():
    monthly = ir.monthly_income_map(PER_STOCK)          # ALPHA/BETA 50, GAMMA 30
    safety = ir.safety_lookup(SAFETY_ROWS)
    out = ir.compute(monthly, safety)
    assert out["total_monthly_dividend"] == 130.0
    # ALPHA is top payer at 50/130 = 38.46% (> 25% tol) -> concentration flag
    assert out["top_concentration_pct"] == round(50.0 / 130.0 * 100, 2)
    assert any("INCOME CONCENTRATION" in f for f in out["flags"])
    # 80/130 = 61.5% at risk (> 10% tol) -> income-at-risk flag
    assert any("INCOME AT RISK" in f for f in out["flags"])
    assert out["income_at_risk"]["symbols"] == ["BETA", "GAMMA"]
    # per_stock carries safety label + at_risk, sorted desc by Rs
    labels = {r["symbol"]: r["safety_label"] for r in out["per_stock"]}
    assert labels["BETA"] == "DANGER" and labels["ALPHA"] == "SAFE"
    at_risk = {r["symbol"]: r["at_risk"] for r in out["per_stock"]}
    assert at_risk["BETA"] is True and at_risk["ALPHA"] is False


def test_no_concentration_flag_when_diversified():
    # five equal payers -> each 20% (< 25% tol), none at risk -> zero flags
    monthly = {s: 100.0 for s in ("A", "B", "C", "D", "E")}
    out = ir.compute(monthly, {})
    assert out["top_concentration_pct"] == 20.0
    assert out["effective_n"] == 5.0
    assert out["flags"] == []


def test_graceful_empty_inputs():
    out = ir.compute({}, {})
    assert out["total_monthly_dividend"] == 0.0
    assert out["per_stock"] == []
    assert out["hhi"] == 0.0 and out["effective_n"] == 0.0
    assert out["income_at_risk"] == {"rs_monthly": 0.0, "pct": 0.0, "symbols": []}
    assert out["flags"] == []
    # loaders/pures never crash on None
    assert ir.monthly_income_map(None) == {}
    assert ir.safety_lookup(None) == {}


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
