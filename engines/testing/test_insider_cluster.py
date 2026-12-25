"""
Network-free tests for P1.1 insider-cluster (engines/research/insider_cluster_test.py).

Two things are guarded:
  1. The HONEST verdict path — in CI (no free 2015+ SEBI-PIT feed) PHASE 1 must return DATA-INCOMPLETE
     with the prereg intact, NO fabricated disclosures, required artifact fields null-with-reason,
     and the edge NOT added to do-not-retest (untested != disproven).
  2. The signal + harness MACHINE on SYNTHETIC disclosures/panel (mechanism only — NEVER a market
     result): noise exclusion, cluster detection (needs promoter net buy AND >=2 insiders),
     lookahead-safe entry (strictly after disclosure), and the harness backtest running THROUGH
     edge_harness.run_test with the random control matched to the event count.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.research import insider_cluster_test as P11
from engines.research.edge_harness import prereg_hash


def _disc(sym, dd, person, category, mode, acq="acquisition", qty=100):
    return {"symbol": sym, "disclosure_date": dd, "person": person, "category": category,
            "acq_disp": acq, "mode": mode, "qty": qty}


# ---------------------------------------------------------------- verdict / data gate (honest)
def test_data_incomplete_in_ci_and_prereg_intact():
    out = P11.build(write=False)
    assert out["verdict"] == "DATA-INCOMPLETE"
    assert prereg_hash(out["prereg"]) == out["prereg_hash"]
    assert out["prereg_locked_at"] <= out["computed_at"]
    assert out["prereg"]["family_size"] == 3                 # 3m/6m/12m only (multiple-testing lock)


def test_required_fields_null_with_reason_no_fabrication():
    out = P11.build(write=False)
    assert out["phase1_data"]["adequate"] is False
    assert out["event_counts"]["total_cluster_events"] is None
    assert out["excluded_noise_counts"]["value"] is None
    assert out["per_holding_tables"] == {"3m": None, "6m": None, "12m": None,
                                         "reason": out["per_holding_tables"]["reason"]}
    assert out["controls"]["buyhold"] is None and out["controls"]["random_entry"] is None
    assert out["survivorship"]["mode"] == "BOUNDS"
    assert out["do_not_retest"] is None                      # untested != disproven
    assert "untested" in out["implication"].lower()


def test_phase1_both_exchanges_attempted():
    out = P11.build(write=False)
    exch = {a.get("exchange") for a in out["phase1_data"]["evidence"]["attempts"]}
    assert {"NSE", "BSE"} <= exch                            # both genuinely attempted


# ---------------------------------------------------------------- PHASE 2 signal (SYNTHETIC)
def test_noise_excluded_by_category():
    discs = [
        _disc("X", "2020-02-01", "P1", "promoter", "open_market"),          # clean buy
        _disc("X", "2020-02-05", "D1", "director", "esop"),                 # ESOP -> excluded
        _disc("X", "2020-02-06", "P1", "promoter", "pledge"),               # pledge -> excluded
        _disc("X", "2020-02-07", "P2", "promoter_group", "inter_se"),       # inter-se -> excluded
        _disc("X", "2020-02-08", "D2", "director", "gift"),                 # gift -> excluded
        _disc("X", "2020-02-09", "I1", "other", "preferential"),            # pref -> excluded
        _disc("X", "2020-02-10", "P1", "promoter", "open_market", acq="disposal"),  # disposal -> excluded
    ]
    clean, excluded, disposals = P11.classify_and_exclude(discs)
    assert len(clean) == 1                                   # only the open-market acquisition
    assert excluded["esop"] == 1 and excluded["pledge"] == 1 and excluded["inter_se"] == 1
    assert excluded["gift"] == 1 and excluded["preferential"] == 1 and excluded["disposal"] == 1


def test_cluster_needs_promoter_net_buy_and_two_insiders():
    # POSITIVE: promoter + director both buy open-market within 90d -> cluster
    pos = [_disc("X", "2020-02-01", "P1", "promoter", "open_market", qty=1000),
           _disc("X", "2020-02-10", "D1", "director", "open_market", qty=500)]
    clean, _, disp = P11.classify_and_exclude(pos)
    ev = P11.find_clusters(clean, disp)
    assert len(ev) == 1 and ev[0]["n_insiders"] == 2 and ev[0]["promoter_net_qty"] > 0

    # NEGATIVE 1: only one insider -> no cluster
    one = [_disc("X", "2020-02-01", "P1", "promoter", "open_market", qty=1000)]
    c1, _, d1 = P11.classify_and_exclude(one)
    assert P11.find_clusters(c1, d1) == []

    # NEGATIVE 2: two insiders but NO promoter (net promoter buy == 0) -> no cluster
    nop = [_disc("X", "2020-02-01", "D1", "director", "open_market", qty=1000),
           _disc("X", "2020-02-10", "D2", "kmp", "open_market", qty=500)]
    c2, _, d2 = P11.classify_and_exclude(nop)
    assert P11.find_clusters(c2, d2) == []


def test_entry_is_strictly_after_disclosure_10_events():
    dates = [(date(2020, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(400)]
    panel_dates = {"X": dates}
    # 10 synthetic events on distinct disclosure dates
    events = [{"symbol": "X", "trigger_date": dates[30 + i * 20], "n_insiders": 2,
               "promoter_net_qty": 100.0} for i in range(10)]
    entry_idx, audit = P11.events_to_entry_indices(events, panel_dates)
    assert len(audit) == 10
    for a in audit:
        assert a["entry_after_disclosure"] is True           # every entry strictly AFTER disclosure
        assert a["entry_date"] > a["disclosure_date"]


# ---------------------------------------------------------------- PHASE 3 harness (SYNTHETIC)
def _panel(n=600, drift=0.0005):
    dates = [(date(2020, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]
    close = [100.0 * (1 + drift) ** i for i in range(n)]
    high = [c * 1.01 for c in close]
    return dates, close, high


def test_backtest_runs_through_harness_and_random_is_count_matched():
    import numpy as np
    from engines.research.edge_harness import _explicit_counts
    dates, close, high = _panel(600)
    panel = {"A": {"dates": dates, "close": close, "high": high},
             "B": {"dates": dates, "close": close, "high": high}}
    # events all past the harness 200-session warmup floor, spaced across validate+holdout
    events = [{"symbol": "A", "trigger_date": dates[i], "n_insiders": 2, "promoter_net_qty": 1.0}
              for i in (250, 350, 470)]
    events += [{"symbol": "B", "trigger_date": dates[i], "n_insiders": 2, "promoter_net_qty": 1.0}
               for i in (300, 480)]
    entry_idx, _ = P11.events_to_entry_indices(events, {s: d["dates"] for s, d in panel.items()})
    arrays = {s: {"c": np.asarray(d["close"], float), "hi": np.asarray(d["high"], float)}
              for s, d in panel.items()}
    # the random control's TARGET is _explicit_counts == per-symbol events in each split window:
    # this IS the "matched to signal count" guarantee (by construction, deterministic).
    total_target = 0
    for lo, hi in ((0.0, 0.5), (0.5, 0.75), (0.75, 1.0)):
        ec = _explicit_counts(arrays, entry_idx, lo, hi)
        total_target += sum(ec.values())
    assert total_target == len(events)                       # every event is matched by a random pick

    res = P11.backtest_clusters(events, panel, holding_sessions=63)
    assert "walk_forward" in res                             # ran THROUGH edge_harness.run_test
    assert res["config"]["entry_rule"] == "insider_cluster_event"
    ran_strategy = ran_random = False
    for split, w in res["walk_forward"].items():
        assert "buyhold" in w                                # buy-hold control present in every split
        if w["strategy"].get("n", 0) > 0:
            ran_strategy = True
        if w["random"].get("n", 0) > 0:
            ran_random = True
    assert ran_strategy and ran_random                       # both controls actually executed


def test_no_lookahead_entry_index_after_trigger_in_panel():
    dates, close, high = _panel(300)
    panel_dates = {"A": dates}
    ev = [{"symbol": "A", "trigger_date": dates[100], "n_insiders": 2, "promoter_net_qty": 1.0}]
    idx, audit = P11.events_to_entry_indices(ev, panel_dates)
    assert idx["A"][0] == 101                                 # session AFTER, never on the trigger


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
