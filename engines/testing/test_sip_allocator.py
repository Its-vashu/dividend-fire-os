"""Pure, offline guard for the SIP allocator (engines/allocation/sip_allocator.py).

The two behaviours that matter are both PURE, so they are tested with fixed inputs and NO
network / NO artifacts:
  1. score_candidate ranks on VALIDATED factors only (yield + safety), ignoring dead
     factors (growth/momentum) AND the dip flag, which no longer affects score (see below).
  2. allocate_sip does honest whole-share math: floor qty, spend <= investable, correct
     leftover, DANGER / cut_radar / no-price names excluded, spread across the top names.

REMOVED 28-Aug-2026 — _DIP_BONUS: dip-hold was FALSIFIED 26-Jun-2026 (a matched random entry
beats it: dip_steelman.json trade-level n=1382 p=0.0; dip_clusterrobust.json stock-level
clustering-robust, random beat dip in 45 of 47 stocks, p=0.0). This engine's score_candidate
used to add +5.0 for any candidate flagged `is_dip` (from deep_value_alert.json's buy_now),
citing it as "the validated timing edge". The bonus could push a dip-flagged name into the
funded top-3 ahead of a better one, on the strength of a disproven idea. `is_dip` is still read and
still appears in `ranked[]` for transparency (which candidates deep_value_alert.json's
honestly-relabelled screen also flags), but it is now PURELY informational: it does not enter
score_candidate, and neither `_reason()` nor `_source()` cite it as validated any more.
`test_dip_flag_no_longer_affects_score` is the regression guard: it pins score PARITY between
an equal-yield dip and non-dip candidate, so a later change cannot silently reintroduce a
timing tilt under this or any other name.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.allocation import sip_allocator as sa


def _c(symbol, price, yield_pct, safety_label="SAFE", is_dip=False, cut_radar=False, kind="new"):
    return {"symbol": symbol, "price": price, "yield_pct": yield_pct,
            "safety_label": safety_label, "is_dip": is_dip, "cut_radar": cut_radar,
            "kind": kind, "current_yield": yield_pct}


# ------------------------------------------------------------------ scoring
def test_score_uses_only_validated_factors():
    # identical validated factors + bogus dead factors -> identical score (dead factors ignored)
    base = _c("AAA", 100, 5.0, "SAFE", is_dip=False)
    noisy = dict(base, symbol="BBB", growth=999, consistency=999, momentum=999)
    assert sa.score_candidate(base) == sa.score_candidate(noisy)
    # SAFE ranks above MODERATE at equal yield (low-risk proxy earns its place)
    assert sa.score_candidate(_c("S", 100, 5.0, "SAFE")) > sa.score_candidate(_c("M", 100, 5.0, "MODERATE"))


def test_dip_flag_no_longer_affects_score():
    """THE REGRESSION GUARD (28-Aug-2026). dip-hold was FALSIFIED 26-Jun-2026 (random beats
    it — dip_steelman.json p=0.0, dip_clusterrobust.json p=0.0), so an is_dip flag must score
    IDENTICALLY to an otherwise-equal non-dip candidate. If a later change reintroduces any
    dip-based scoring bonus — under _DIP_BONUS or any new name — this test catches it."""
    dip = _c("DIPX", 100, 5.0, "SAFE", is_dip=True)
    nodip = _c("NODIPY", 100, 5.0, "SAFE", is_dip=False)
    assert sa.score_candidate(dip) == sa.score_candidate(nodip)
    # 3200 / 100 = 32 shares total, evenly divisible between two names -- so an EXACT equal
    # split is the only honest way to prove no favouritism (an odd total, e.g. 3400 -> 33
    # shares, gives the round-robin's first-ranked name one extra share regardless of is_dip,
    # which would be round-robin arithmetic, not bias, but would make this assertion noisy).
    res = sa.allocate_sip(3200, [nodip, dip])
    # equal score -> the documented tie-break (yield, then symbol) decides order, not is_dip
    assert res["ranked"][0]["symbol"] == "DIPX" and res["ranked"][1]["symbol"] == "NODIPY"
    assert res["ranked"][0]["score"] == res["ranked"][1]["score"]
    # and funded EQUALLY, not preferentially
    q = {p["symbol"]: p["qty"] for p in res["picks"]}
    assert q["DIPX"] == q["NODIPY"] == 16
    # is_dip is still surfaced for transparency -- just not weighted
    assert res["ranked"][0]["is_dip"] is True and res["ranked"][1]["is_dip"] is False


def test_reason_and_source_no_longer_claim_a_validated_edge():
    """The text shown to the owner must not assert something the numbers no longer support."""
    dip_c = dict(_c("DIPX", 100, 5.0, "SAFE", is_dip=True), score=sa.score_candidate(
        _c("DIPX", 100, 5.0, "SAFE", is_dip=True)))
    reason = sa._reason(dip_c)
    source = sa._source(dip_c)
    for text in (reason.lower(), " ".join(source).lower()):
        assert "validated" not in text
        assert "dip_hold_generalization" not in text


# ------------------------------------------------------------------ share math
def test_whole_share_floor_and_leftover_single_name():
    res = sa.allocate_sip(3400, [_c("AAA", 500, 5.0, "SAFE")])
    assert len(res["picks"]) == 1
    p = res["picks"][0]
    assert p["qty"] == 6                      # floor(3400 / 500) = 6, NOT 6.8
    assert p["cost_rs"] == 3000.0
    assert res["leftover_cash"] == 400.0      # 3400 - 3000
    assert p["cost_rs"] <= res["investable_rs"]


def test_never_exceeds_investable_and_leftover_reconciles():
    cands = [_c("AAA", 500, 6.0, "SAFE"), _c("BBB", 300, 6.0, "SAFE")]
    res = sa.allocate_sip(3400, cands)
    spent = sum(p["cost_rs"] for p in res["picks"])
    assert spent <= 3400                                    # never over-spend
    assert round(spent + res["leftover_cash"], 2) == 3400.0  # money conserved
    assert all(isinstance(p["qty"], int) and p["qty"] > 0 for p in res["picks"])
    # two affordable names -> spread across both (not dumped into one)
    assert len(res["picks"]) == 2


def test_spreads_across_top_names_not_one():
    cands = [_c("AAA", 100, 7.0, "SAFE"), _c("BBB", 100, 6.0, "SAFE"),
             _c("CCC", 100, 5.0, "SAFE"), _c("DDD", 100, 4.0, "SAFE")]
    res = sa.allocate_sip(3400, cands, max_names=3)
    funded = {p["symbol"] for p in res["picks"]}
    assert len(funded) == 3                    # top-3 only, spread across them
    assert "DDD" not in funded                 # the 4th (lowest score) is not funded
    assert sum(p["cost_rs"] for p in res["picks"]) <= 3400


# ------------------------------------------------------------------ exclusions
def test_danger_and_cut_radar_and_no_price_excluded():
    cands = [
        _c("GOOD", 300, 5.0, "SAFE"),
        _c("DANGERX", 300, 9.0, "DANGER", is_dip=True),   # tempting high yield + dip, but DANGER
        _c("CUTX", 300, 8.0, "SAFE", cut_radar=True),      # on the dividend cut radar
        _c("NOPRICE", 0, 8.0, "SAFE"),                     # no live price -> never guess (Rule #1)
    ]
    res = sa.allocate_sip(3400, cands)
    funded = {p["symbol"] for p in res["picks"]}
    assert funded == {"GOOD"}                               # only the clean name is bought
    excluded = {e["symbol"] for e in res["excluded"]}
    assert {"DANGERX", "CUTX", "NOPRICE"} <= excluded
    # the DANGER name never leaks into the buy list even though it scored highest
    assert "DANGERX" not in [r["symbol"] for r in res["ranked"]]


# ------------------------------------------------------------------ edges
def test_empty_and_zero_inputs():
    assert sa.allocate_sip(3400, [])["picks"] == []
    assert sa.allocate_sip(3400, [])["leftover_cash"] == 3400.0
    r0 = sa.allocate_sip(0, [_c("AAA", 500, 5.0, "SAFE")])
    assert r0["picks"] == [] and r0["leftover_cash"] == 0.0


def test_unaffordable_name_left_in_ranked_but_not_funded():
    # a name priced above the whole budget is ranked (transparency) but never funded
    res = sa.allocate_sip(3400, [_c("PRICEY", 13710, 9.0, "SAFE", is_dip=True),
                                 _c("CHEAP", 300, 5.0, "SAFE")])
    assert "PRICEY" in [r["symbol"] for r in res["ranked"]]
    assert "PRICEY" not in [p["symbol"] for p in res["picks"]]
    assert "CHEAP" in [p["symbol"] for p in res["picks"]]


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
