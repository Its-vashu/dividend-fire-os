"""Direct, network-free unit tests for engines/scanning/dividend_roadmap_tracker.py — the
canonical monthly-dividend KPI writer (Rule #67). Previously covered only INDIRECTLY (via
test_goal_kpi_consistency); this adds direct coverage of its pure functions. No production
code is changed by this file."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import engines.scanning.dividend_roadmap_tracker as t
from engines.scanning.dividend_roadmap_tracker import (
    calculate_current_state, project_scenarios, calculate_trajectory, milestone_check,
    TARGET_MONTHLY, TARGET_ANNUAL,
)


class _FakePrice:
    """Stub yfinance: only the last_price lookup calculate_current_state does."""
    class _T:
        def __init__(self, *_a):
            pass

        @property
        def fast_info(self):
            class _FI:
                last_price = 1000.0
            return _FI()

    @staticmethod
    def Ticker(sym):
        return _FakePrice._T(sym)


def _one(monkeypatch, value, source, shares=10, avg=100.0):
    """calculate_current_state over a single holding with a stubbed dividend source."""
    monkeypatch.setattr(t, "yf", _FakePrice)
    monkeypatch.setattr(t, "fetch_annual_dividend_per_share", lambda sym: (value, source))
    return calculate_current_state([{"symbol": "X", "shares": shares, "avg_price": avg}])


def test_target_constants():
    assert TARGET_MONTHLY == 25000 and TARGET_ANNUAL == 300000


def test_current_state_empty_is_zeroed_not_fabricated():
    # empty holdings -> all zeros, never a hardcoded sample (the Rule #1 fix this engine exists for)
    s = calculate_current_state([])
    assert s["annual_dividend"] == 0 and s["monthly_dividend"] == 0
    assert s["total_invested"] == 0 and s["capital_gain_pct"] == 0
    assert s["dividend_data_quality"]["stocks"] == 0
    assert s["per_stock"] == []


def test_monthly_is_annual_over_12_invariant():
    s = calculate_current_state([])
    # the canonical relationship must always hold (KPI integrity)
    assert s["monthly_dividend"] == round(s["annual_dividend"] / 12, 2)


def test_milestone_check_progress():
    achieved, nxt = milestone_check({"monthly_dividend": 1200})
    assert "First Rs 1K/month" in achieved
    assert nxt[0] == 2500                      # next unmet milestone amount


def test_milestone_none_below_first():
    achieved, nxt = milestone_check({"monthly_dividend": 50})
    assert achieved == [] and nxt[0] == 100


def test_trajectory_needs_two_snapshots():
    assert calculate_trajectory({"snapshots": []}) is None
    assert calculate_trajectory({"snapshots": [{"date": "2026-06-01", "monthly_dividend": 100}]}) is None


def test_trajectory_growth_math():
    h = {"snapshots": [{"date": "2026-05-01", "monthly_dividend": 100},
                       {"date": "2026-06-30", "monthly_dividend": 160}]}
    t = calculate_trajectory(h)
    assert t["days_tracked"] == 60
    assert t["growth_pct"] == 60.0             # (160-100)/100*100
    assert t["latest_monthly_div"] == 160 and t["first_monthly_div"] == 100


def test_project_scenarios_structure(monkeypatch):
    # neutralize the optional net-worth lookup so the test is network-free + deterministic
    try:
        import shared.networth as nw
        monkeypatch.setattr(nw, "total_networth", lambda: None, raising=False)
    except Exception:
        pass
    r = project_scenarios({"annual_dividend": 1800.0, "total_value": 200000.0})
    assert set(r.keys()) == {"pessimistic", "realistic", "aggressive", "compound_only"}
    for v in r.values():
        assert "years_to_goal" in v and v["milestones"]
        m0 = v["milestones"][0]
        assert m0["monthly_dividend"] == round(m0["annual_dividend"] / 12, 0)


# ------------------------------------------------------------ data-quality accounting
# TWO DEFECTS FOUND 28-Aug-2026, both in how this engine describes its own evidence.
#
# (1) THE COUNTER LIED DOWNWARDS. src_counts was pre-seeded with the literal
#     "yfinance TTM (actual paid)" while fetch_annual_dividend_per_share returns
#     "yfinance TTM (split-adjusted, actual paid)". The .get() lookup never matched, so the
#     published block read "0 live / 0 estimated / 2 unknown" while nearly all stocks were
#     in fact live yfinance TTM. The counters did not add up to the number of stocks. The
#     daily Telegram brief broadcasts a percentage of the Rs 25,000 goal off this artifact, so a
#     SOLID number was being advertised as though it rested on almost nothing.
#
# (2) A FAILED FETCH WAS INDISTINGUISHABLE FROM A COMPANY THAT PAYS NOTHING. Both returned
#     0.0 tagged "no dividend data", and that 0.0 was multiplied into the headline total.
#     A dividend the system could not verify must never be counted as "no dividend": it
#     silently understates the owner's only goal metric (Rule #30 / Rule #65).

def test_live_sourced_dividend_is_actually_counted_as_live(monkeypatch):
    """Defect (1): the exact string-key mismatch that published 0 live."""
    q = _one(monkeypatch, 6.0, t.SRC_LIVE)["dividend_data_quality"]
    assert q["live_yfinance"] == 1, "a live-sourced dividend must be counted as live"
    assert q["stocks"] == 1


def test_quality_counters_account_for_every_stock(monkeypatch):
    """The counters must PARTITION the holdings. '0 live / 0 est / 2 unknown of 20' is a
    breakdown that does not add up to its own total — unreadable as evidence, and exactly
    how the mislabel stayed invisible. This invariant alone would have caught it."""
    for value, source in ((6.0, t.SRC_LIVE), (11.0, t.SRC_TABLE),
                          (0.0, t.SRC_NONE), (None, t.SRC_UNVERIFIED)):
        q = _one(monkeypatch, value, source)["dividend_data_quality"]
        counted = (q["live_yfinance"] + q["table_estimate"] + q["no_data"] + q["unverified"])
        assert counted == q["stocks"] == 1, f"{source} fell through every counter: {q}"


def test_unverifiable_dividend_is_not_silently_counted_as_zero(monkeypatch):
    """Defect (2): a failed fetch is NOT a company that pays nothing."""
    s = _one(monkeypatch, None, t.SRC_UNVERIFIED)
    q, row = s["dividend_data_quality"], s["per_stock"][0]
    assert row["div_per_share"] is None, "unverified must stay None, never 0.0"
    assert row["dividend_verified"] is False
    # annual_dividend deliberately stays NUMERIC 0.0: app/templates/goal.html sorts on this
    # field and pipes it through |round|int, so None would 500 the owner's /goal page. The
    # honesty lives on div_per_share (None) + dividend_verified (False) + the quality block,
    # which is what stops the 0.0 from being read as a measured "pays nothing".
    assert row["annual_dividend"] == 0.0
    assert q["unverified"] == 1 and q["no_data"] == 0
    assert s["annual_dividend"] == 0        # contributes nothing...
    assert q["is_floor"] is True            # ...and the artifact SAYS the total is a floor


def test_a_genuine_non_payer_is_a_measured_zero_not_an_unknown(monkeypatch):
    """The other side: a feed that answered 'this company paid nothing' IS evidence."""
    s = _one(monkeypatch, 0.0, t.SRC_NONE)
    q = s["dividend_data_quality"]
    assert s["per_stock"][0]["div_per_share"] == 0.0
    assert q["no_data"] == 1 and q["unverified"] == 0
    assert q["is_floor"] is False, "a verified zero does not make the total a floor"


def test_quality_block_states_its_own_coverage(monkeypatch):
    """Whatever the answer, the artifact must make its evidence base visible so nothing
    downstream can present the percentage as solid when it is not."""
    q = _one(monkeypatch, 6.0, t.SRC_LIVE)["dividend_data_quality"]
    assert q["coverage_pct"] == 100.0
    assert "1 of 1" in q["note"]
    q2 = _one(monkeypatch, None, t.SRC_UNVERIFIED)["dividend_data_quality"]
    assert q2["coverage_pct"] == 0.0
    assert "0 of 1" in q2["note"]


def test_failed_fetch_returns_unknown_not_zero(monkeypatch):
    """At the source boundary itself: an exception must not become a rupee figure."""
    class _Boom:
        @staticmethod
        def Ticker(sym):
            raise RuntimeError("network down")
    monkeypatch.setattr(t, "yf", _Boom)
    val, src = t.fetch_annual_dividend_per_share("NOTINTHETABLE")
    assert val is None, "a failed fetch must be UNKNOWN, never 0.0"
    assert src == t.SRC_UNVERIFIED


def test_feed_that_answers_with_no_events_is_a_verified_zero(monkeypatch):
    class _NoDiv:
        class _T:
            dividends = []
            splits = []
        @staticmethod
        def Ticker(sym):
            return _NoDiv._T()
    monkeypatch.setattr(t, "yf", _NoDiv)
    val, src = t.fetch_annual_dividend_per_share("NOTINTHETABLE")
    assert val == 0.0 and src == t.SRC_NONE


def test_empty_holdings_quality_block_is_not_flagged_as_a_floor():
    q = calculate_current_state([])["dividend_data_quality"]
    assert q["unverified"] == 0 and q["is_floor"] is False


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                if "monkeypatch" in fn.__code__.co_varnames:
                    continue   # needs pytest fixture
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} (excl. fixture tests) passed")
    sys.exit(0 if q == n else 1)
