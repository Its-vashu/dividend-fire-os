"""Pure-logic guard for the decision journal (Rule #25). The extraction (which verdicts become
journalled decisions) and the dedup (a re-run on the same day must never double-log) are the two
behaviours that matter — both are pure, so tested offline with no artifacts."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.analysis import decision_journal as dj


POSITION = {"positions": [
    {"symbol": "BOSCHLTD", "verdict": "TRIM", "reasons": ["richly priced vs dividend", "yield low"]},
    {"symbol": "ITC", "verdict": "HOLD", "reasons": ["fine"]},          # non-action -> skipped
    {"symbol": "VEDL", "verdict": "EXIT", "reasons": ["thesis break"]},
    {"symbol": "HDFCBANK", "verdict": "WATCH", "reasons": ["ok"]},      # non-action -> skipped
    {"symbol": "REC", "verdict": "ADD", "reasons": ["validated dip"]},
]}
DEEPVALUE = {"buy_now": [
    {"symbol": "ONGC", "price": 243.68, "qty": 12, "reason": "deep value + dip"},
    {"ticker": "BPCL", "cmp": 308.95},
    {"no_symbol": True},                                                 # skipped
]}


def test_extract_only_actionable_verdicts():
    ds = dj.extract_decisions(POSITION, DEEPVALUE, "2026-07-11")
    acts = {(d["source"], d["symbol"], d["action"]) for d in ds}
    assert ("position_engine", "BOSCHLTD", "TRIM") in acts
    assert ("position_engine", "VEDL", "EXIT") in acts
    assert ("position_engine", "REC", "ADD") in acts
    assert ("deep_value", "ONGC", "BUY") in acts
    assert ("deep_value", "BPCL", "BUY") in acts
    # HOLD / WATCH / no-symbol are NOT journalled
    assert not any(d["symbol"] in ("ITC", "HDFCBANK") for d in ds)
    assert len(ds) == 5
    # every logged decision is paper-only (Rule #57)
    assert all(d["paper_only"] is True for d in ds)


def test_extract_handles_missing_inputs():
    assert dj.extract_decisions(None, None, "2026-07-11") == []
    assert dj.extract_decisions({}, {}, "2026-07-11") == []


def test_merge_dedups_same_day_rerun():
    todays = dj.extract_decisions(POSITION, DEEPVALUE, "2026-07-11")
    merged1, n1 = dj.merge([], todays)
    assert n1 == 5 and len(merged1) == 5
    # a same-day re-run appends NOTHING new
    merged2, n2 = dj.merge(merged1, todays)
    assert n2 == 0 and len(merged2) == 5


def test_merge_appends_new_day():
    d1 = dj.extract_decisions(POSITION, DEEPVALUE, "2026-07-11")
    d2 = dj.extract_decisions(POSITION, DEEPVALUE, "2026-07-12")   # same picks, next day
    merged, _ = dj.merge([], d1)
    merged, n = dj.merge(merged, d2)
    assert n == 5 and len(merged) == 10   # a new day is a new decision record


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
