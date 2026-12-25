"""
B1 GUARD — the universe-wide fetch-outage alarm (engines/validation/data_coverage_monitor.py).

The bug this alarm exists for is "failure that looks like success": a total yfinance outage
makes every engine skip every symbol, write an empty-but-well-formed artifact, and leave
system_health green. So the ONE thing these tests must nail down is that the verdict
function can never answer 'OK' without the evidence for it.

Everything here is OFFLINE: the classifier is pure, and the run()/main() paths are exercised
with the probe monkeypatched, so no test ever touches the network.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.validation import data_coverage_monitor as dcm


# ------------------------------------------------------------------ pure: coverage_ratio
def test_coverage_ratio_basic():
    assert dcm.coverage_ratio(10, 10) == 1.0
    assert dcm.coverage_ratio(10, 5) == 0.5
    assert dcm.coverage_ratio(4, 1) == 0.25


def test_coverage_ratio_is_none_when_unmeasurable():
    """None, never 0.0/1.0 — an unmeasurable ratio must not look like a measured one."""
    assert dcm.coverage_ratio(0, 0) is None
    assert dcm.coverage_ratio(-1, 0) is None
    assert dcm.coverage_ratio(5, 6) is None      # more successes than attempts = nonsense
    assert dcm.coverage_ratio(5, -1) is None
    assert dcm.coverage_ratio(None, 3) is None
    assert dcm.coverage_ratio("x", "y") is None


# ------------------------------------------------------------------ pure: coverage_verdict
def test_zero_attempted_is_unknown_never_ok():
    """THE core acceptance: nothing attempted => UNKNOWN. 'OK' would be a lie."""
    assert dcm.coverage_verdict(0, 0) == "UNKNOWN"


def test_inconsistent_counts_are_unknown_never_ok():
    assert dcm.coverage_verdict(5, 9) == "UNKNOWN"
    assert dcm.coverage_verdict(-3, 0) == "UNKNOWN"
    assert dcm.coverage_verdict(5, -2) == "UNKNOWN"


def test_ratio_below_outage_floor_is_outage_not_ok():
    """THE core acceptance: coverage below the outage floor => OUTAGE."""
    # a total outage: every symbol missing
    assert dcm.coverage_verdict(66, 0) == "OUTAGE"
    # just under the floor
    assert dcm.coverage_verdict(100, 49) == "OUTAGE"
    assert dcm.coverage_verdict(1000, 499) == "OUTAGE"


def test_outage_floor_boundary_is_inclusive_at_degraded():
    """Exactly at the OUTAGE floor is DEGRADED (floors are inclusive going up)."""
    assert dcm.coverage_verdict(100, 50) == "DEGRADED"
    assert dcm.coverage_verdict(100, 51) == "DEGRADED"


def test_partial_loss_is_degraded_not_ok():
    assert dcm.coverage_verdict(100, 89) == "DEGRADED"
    assert dcm.coverage_verdict(100, 75) == "DEGRADED"


def test_ok_floor_boundary_and_full_coverage():
    assert dcm.coverage_verdict(100, 90) == "OK"
    assert dcm.coverage_verdict(100, 99) == "OK"
    assert dcm.coverage_verdict(66, 66) == "OK"


def test_observed_production_coverage_stays_ok():
    """Anti-false-alarm guard, tied to the documented evidence: the WORST coverage ever
    observed in the production cron (93/95 = 97.9%, outputs/signals/deep_value_alert.json
    counts across 22-Jun..15-Jul-2026) must classify OK, or the alarm would page on
    ordinary vendor flakiness and get switched off."""
    assert dcm.coverage_verdict(95, 93) == "OK"
    assert dcm.coverage_verdict(95, 94) == "OK"
    # and a couple of permanently dead/delisted holdings in a ~66-symbol basket, too
    assert dcm.coverage_verdict(66, 63) == "OK"


def test_never_ok_below_the_ok_floor_sweep():
    """Exhaustive sweep: for every count below the OK floor the verdict is never 'OK'."""
    attempted = 200
    for ok in range(0, attempted + 1):
        verdict = dcm.coverage_verdict(attempted, ok)
        ratio = ok / attempted
        if ratio < dcm.OK_RATIO:
            assert verdict != "OK", f"{ok}/{attempted} (ratio {ratio}) wrongly classified OK"
        if ratio < dcm.OUTAGE_RATIO:
            assert verdict == "OUTAGE", f"{ok}/{attempted} below outage floor but got {verdict}"


def test_thresholds_are_ordered_and_sane():
    assert 0.0 < dcm.OUTAGE_RATIO < dcm.OK_RATIO <= 1.0


def test_verdict_floors_are_injectable_and_pure():
    """The floors are parameters, so the classifier is testable without touching config."""
    assert dcm.coverage_verdict(10, 7, ok_ratio_floor=0.6, outage_ratio_floor=0.3) == "OK"
    assert dcm.coverage_verdict(10, 4, ok_ratio_floor=0.6, outage_ratio_floor=0.3) == "DEGRADED"
    assert dcm.coverage_verdict(10, 2, ok_ratio_floor=0.6, outage_ratio_floor=0.3) == "OUTAGE"


# ------------------------------------------------------------------ pure: build_basket
def test_basket_always_contains_the_pinned_canaries_and_an_index():
    basket = dcm.build_basket([])
    assert set(dcm.PINNED_CANARIES) <= set(basket)
    assert "^NSEI" in basket, "an index ticker is the strongest canary — keep it pinned"
    assert len(dcm.PINNED_CANARIES) >= 25


def test_basket_merges_holdings_and_dedupes_and_sorts():
    basket = dcm.build_basket(["RECLTD", "reliance", " ITC ", "RECLTD"])
    assert basket == sorted(basket)
    assert len(basket) == len(set(basket))
    assert "RECLTD" in basket
    assert basket.count("RELIANCE") == 1   # already pinned; normalised, not duplicated
    assert basket.count("ITC") == 1


def test_basket_survives_an_empty_or_junk_holdings_list():
    assert dcm.build_basket(None) == sorted(set(dcm.PINNED_CANARIES))
    assert dcm.build_basket(["", "   ", None]) == sorted(set(dcm.PINNED_CANARIES))


# ------------------------------------------------------------------ probe (boundary use)
def test_probe_reports_absence_as_false_and_never_fabricates(monkeypatch):
    calls = {}

    def fake_fetch(symbol, **kw):
        calls[symbol] = kw
        return None
    monkeypatch.setattr(dcm, "fetch_history", fake_fetch)
    assert dcm.probe("COALINDIA") is False
    assert calls["COALINDIA"]["suffix"] == ".NS"
    assert calls["COALINDIA"]["min_rows"] == dcm.PROBE_MIN_ROWS


def test_probe_counts_a_raising_boundary_as_missing_not_as_a_crash(monkeypatch):
    """If the boundary ever raised, one bad symbol must not take the whole alarm down."""
    def boom(symbol, **kw):
        raise RuntimeError("vendor exploded")
    monkeypatch.setattr(dcm, "fetch_history", boom)
    assert dcm.probe("COALINDIA") is False


def test_probe_uses_no_suffix_for_index_tickers(monkeypatch):
    seen = {}

    def fake_fetch(symbol, **kw):
        seen[symbol] = kw
        return object()          # any non-None means the vendor answered
    monkeypatch.setattr(dcm, "fetch_history", fake_fetch)
    assert dcm.probe("^NSEI") is True
    assert seen["^NSEI"]["suffix"] is None


# ------------------------------------------------------------------ run() end to end (offline)
def _patch_out(monkeypatch, tmp_path):
    out = tmp_path / "data_coverage.json"
    monkeypatch.setattr(dcm, "OUTPUT", str(out))
    return out


def test_run_writes_the_required_schema(monkeypatch, tmp_path):
    out = _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: (["RECLTD", "COALINDIA"], None))
    monkeypatch.setattr(dcm, "probe", lambda s: True)

    res = dcm.run()
    for key in ("attempted", "ok", "missing", "ok_ratio", "verdict"):
        assert key in res, f"acceptance schema key missing: {key}"
    assert res["verdict"] == "OK"
    assert res["ok"] == res["attempted"]
    assert res["missing"] == 0
    assert res["missing_symbols"] == []
    assert res["ok_ratio"] == 1.0
    assert res["attempted"] == len(dcm.build_basket(["RECLTD", "COALINDIA"]))

    on_disk = json.loads(out.read_text(encoding="utf-8"))
    assert on_disk["verdict"] == "OK"
    assert on_disk["_meta"]["generated_by"].endswith("data_coverage_monitor.py")
    assert on_disk["thresholds"]["ok_ratio_floor"] == dcm.OK_RATIO


def test_run_names_missing_symbols_and_never_fills_them(monkeypatch, tmp_path):
    _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: ([], None))
    dead = {"^NSEBANK", "GRASIM"}
    monkeypatch.setattr(dcm, "probe", lambda s: s not in dead)

    res = dcm.run()
    assert res["missing"] == len(dead)
    assert set(res["missing_symbols"]) == dead
    assert res["ok"] == res["attempted"] - len(dead)
    # a gap stays a gap: the missing symbols are named, never substituted
    assert res["ok"] + res["missing"] == res["attempted"]


def test_total_outage_is_reported_as_outage(monkeypatch, tmp_path):
    """The whole point: everything fails, and the artifact says OUTAGE — not a clean run."""
    _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: (["RECLTD"], None))
    monkeypatch.setattr(dcm, "probe", lambda s: False)

    res = dcm.run()
    assert res["verdict"] == "OUTAGE"
    assert res["ok"] == 0
    assert res["ok_ratio"] == 0.0
    assert len(res["missing_symbols"]) == res["attempted"]


def test_unreadable_holdings_store_is_reported_not_faked(monkeypatch, tmp_path):
    """holdings.json is the ONLY holdings source (Rule #66). If it cannot be read we shrink
    to the pinned canaries and SAY SO — we never substitute a remembered holdings list."""
    _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: ([], "OSError: boom"))
    monkeypatch.setattr(dcm, "probe", lambda s: True)

    res = dcm.run()
    assert res["basket"]["holdings_error"] == "OSError: boom"
    assert res["basket"]["holdings"] == 0
    assert res["attempted"] == len(set(dcm.PINNED_CANARIES))


def test_run_accepts_an_explicit_basket(monkeypatch, tmp_path):
    _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: ([], None))
    monkeypatch.setattr(dcm, "probe", lambda s: s == "AAA")

    res = dcm.run(symbols=["AAA", "BBB", "CCC", "DDD"])
    assert res["attempted"] == 4
    assert res["ok"] == 1
    assert res["verdict"] == "OUTAGE"


def test_empty_basket_is_unknown_not_ok(monkeypatch, tmp_path):
    _patch_out(monkeypatch, tmp_path)
    monkeypatch.setattr(dcm, "_holdings_symbols", lambda: ([], None))
    monkeypatch.setattr(dcm, "probe", lambda s: True)

    res = dcm.run(symbols=[])
    assert res["verdict"] == "UNKNOWN"
    assert res["ok_ratio"] is None


# ------------------------------------------------------------------ alarm wiring
@pytest.mark.parametrize("verdict,expected_rc", [
    ("OK", 0), ("DEGRADED", 0), ("OUTAGE", 1), ("UNKNOWN", 1),
])
def test_main_exit_code_pages_only_on_untrustworthy_data(monkeypatch, verdict, expected_rc):
    """run_engine.py turns a non-zero exit into status=failed -> system_health FAILED (core)
    -> cron_health_alert fails the job. DEGRADED must stay quiet (anti-fatigue)."""
    monkeypatch.setattr(dcm, "run", lambda: {
        "verdict": verdict, "ok": 1, "attempted": 2, "missing": 1,
        "missing_symbols": ["X"], "ok_ratio": 0.5, "duration_s": 0.1,
        "basket": {"holdings_error": None},
    })
    assert dcm.main() == expected_rc


def test_engine_is_registered_as_core():
    """The alarm only pages if the registry says it is core."""
    from shared import engine_registry as reg
    meta = reg.by_id("data_coverage")
    assert meta is not None, "data_coverage must be registered in shared/engine_registry.py"
    assert meta["criticality"] == "core"
    assert meta["module"] == "engines.validation.data_coverage_monitor"
    assert meta["artifact"] == "outputs/reports/data_coverage.json"
