"""
Network-free tests for the A2 position-sizing policy. Guards the sizing math: Kelly is DEGENERATE
(leverage) on the measured inflated win rate, the net-reconciliation identity holds, min-ticket
feasibility, the ruin MC is low + deterministic + guards never increase ruin, and build() adopts
with cited clauses (prices injected — no yfinance).
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import position_sizing_policy as A2

# a representative injected price snapshot (no network) — cheap PSU/energy + a couple expensive names
_PRICES = {"COALINDIA": 470, "NTPC": 340, "ONGC": 245, "ITC": 290, "POWERGRID": 290, "IOC": 140,
           "GAIL": 175, "PETRONET": 285, "RECLTD": 360, "BEL": 400, "PFC": 430, "BPCL": 310,
           "SBIN": 800, "RELIANCE": 1310, "ICICIBANK": 1400, "BHARTIARTL": 1900, "NESTLEIND": 2400,
           "HAL": 4500, "TITAN": 4300, "MARUTI": 13000}


def test_kelly_is_degenerate_leverage_on_measured():
    k = A2.kelly_from_measured(92.5, 3.0, 1.32)          # measured dip target-3% full sample
    assert abs(k["avg_win_pct"] - 2.34) < 1e-6           # 3.0 - 0.66
    assert abs(k["avg_loss_pct"] - (-11.26)) < 0.05      # loss tail backed out of the net identity
    assert k["full_kelly_position_fraction"] > 1.0       # Kelly asks for LEVERAGE
    assert k["degenerate_leverage"] is True              # quarter-Kelly still > 1


def test_kelly_net_reconciliation_identity():
    # p*W + q*L must equal the measured net (the loss tail is derived, not assumed)
    k = A2.kelly_from_measured(92.5, 3.0, 1.32)
    p, q = k["p"], k["q"]
    net = p * k["avg_win_pct"] + q * k["avg_loss_pct"]
    assert abs(net - 1.32) < 0.02


def test_min_ticket_feasibility():
    feas = A2.min_ticket_table(_PRICES, 2548)             # 25% of Rs 12,000
    assert "MARUTI" not in feas["buyable"] and "TITAN" not in feas["buyable"]  # too expensive
    assert "COALINDIA" in feas["buyable"] and "ONGC" in feas["buyable"]
    assert feas["n_buyable"] == sum(1 for r in feas["rows"] if r["buyable"])
    assert feas["n_universe"] == len(_PRICES)


def test_ruin_mc_low_deterministic_and_guards_safe():
    kw = dict(fund0=12000, cap=12000, per_pos_frac=0.25, n_slots=4, p_win=0.925,
              W=0.0234, loss_mean=0.1126, rounds=90, n_sims=2000, seed=42)
    g = A2.ruin_mc(use_guards=True, **kw)
    g2 = A2.ruin_mc(use_guards=True, **kw)
    b = A2.ruin_mc(use_guards=False, **kw)
    assert g == g2                                        # seed-deterministic
    assert g["p_ruin_50pct"] <= 1.0                       # ruin controlled
    assert g["p_ruin_50pct"] <= b["p_ruin_50pct"] + 1e-9  # guards never INCREASE ruin
    assert g["max_drawdown_p95_pct"] <= b["max_drawdown_p95_pct"] + 1e-6  # nor deepen the tail


def test_min_ticket_table_skips_a_missing_price_instead_of_sizing_on_it():
    """B2 known-risk guard: a symbol with no trustworthy quote is NOT buyable — it is
    skipped, never sized on a hole, and its price is reported as null (not fabricated)."""
    feas = A2.min_ticket_table({"COALINDIA": None, "ONGC": 245}, 2548)
    assert feas["buyable"] == ["ONGC"]
    assert feas["n_universe"] == 2 and feas["n_buyable"] == 1
    row = next(r for r in feas["rows"] if r["symbol"] == "COALINDIA")
    assert row["price"] is None and row["buyable"] is False and row["whole_shares"] == 0


def _fake_yf(monkeypatch, value):
    """Stub yfinance whose fast_info.last_price is `value` (no network)."""
    mod = types.ModuleType("yfinance")

    class _Ticker:
        def __init__(self, tkr):
            pass

        @property
        def fast_info(self):
            return types.SimpleNamespace(last_price=value)

    mod.Ticker = _Ticker
    monkeypatch.setitem(sys.modules, "yfinance", mod)


def test_fetch_prices_maps_untrustworthy_quote_to_none(monkeypatch):
    """B2: `float(px) if px else None` let a NaN quote through (NaN is truthy), which then
    blew up `int(budget // nan)` in min_ticket_table. It must be None now."""
    _fake_yf(monkeypatch, float("nan"))
    assert A2._fetch_prices(["COALINDIA", "ONGC"]) == {"COALINDIA": None, "ONGC": None}


def test_fetch_prices_passes_good_quote(monkeypatch):
    _fake_yf(monkeypatch, 470.25)
    assert A2._fetch_prices(["COALINDIA"]) == {"COALINDIA": 470.25}


def test_build_adopts_with_cited_clauses():
    if not os.path.exists(A2.ALLOC_POLICY):
        # build() reads the A1 allocation-policy artifact, not part of this repository.
        pytest.skip("requires generated artifact outputs/reports/allocation_policy.json — "
                    "run engines/allocation/allocation_policy.py first")
    out = A2.build(write=False, prices=_PRICES)
    assert out["policy_id"] == "A2"
    assert out["pre_registered_acceptance"]["stated_before_run"] is True
    a = out["acceptance_result"]
    assert a["adopt"] == (a["ruin_pass"] and a["efficiency_pass"])
    assert a["ruin_pass"] is True                          # 0% ruin under guards
    # every clause carries a citation (Rule #65)
    for key in ("1_ladder_sleeve_sizing", "1b_min_ticket_feasibility", "2_core_sleeves", "3_ruin_guards"):
        assert out["policy"][key]["cite"], f"{key} missing citation"
    # the core single-stock cap is the Rule #40 10% threshold
    assert out["policy"]["2_core_sleeves"]["measured_values"]["single_stock_cap_pct"] == 10.0


if __name__ == "__main__":
    # Standalone harness (no pytest): fixture-taking tests (monkeypatch) can only run under
    # pytest, so they are delegated rather than silently skipped.
    import inspect
    import traceback
    n = q = 0
    fixture_tests = []
    for name, fn in sorted(globals().items()):
        if not (name.startswith("test_") and callable(fn)):
            continue
        if inspect.signature(fn).parameters:
            fixture_tests.append(name)
            continue
        n += 1
        try:
            fn(); q += 1; print(f"  PASS {name}")
        except Exception as e:
            print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    if fixture_tests:
        print(f"  ({len(fixture_tests)} fixture-based test(s) need pytest: {', '.join(fixture_tests)})")
        rc = pytest.main([__file__, "-q"])
        sys.exit(int(rc) or (0 if q == n else 1))
    sys.exit(0 if q == n else 1)
