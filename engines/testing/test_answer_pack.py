"""
Offline tests for the answer pack (engines/advisor/answer_pack.py) - the Python half of
the phone app: every string is pre-rendered here so no renderer (web/Telegram/phone) ever
formats a number or learns a canonical field path.

No network, no disk by default: build_answers()/build() take pre-loaded dicts. The one
disk-touching test at the bottom runs against the REAL repo artifacts as a smoke test -
an honestly-worded, negated disclaimer string must not crash the module, for this
string or any other like it.
"""
import json
import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import engines.advisor.answer_pack as ap
from shared.honesty_guard import find_direction_claims

NOW = datetime(2026, 8, 28, 9, 0)


def _full_reports(now_str="2026-08-27 09:00"):
    """Every SOURCE_FILES key populated with plausible, realistic data so all 9 answer
    builders take their happy path at once."""
    return {
        "networth": {"generated": now_str, "total": 515050.25,
                    "breakdown": {"equity": {"value": 309030.15, "pct": 60.0},
                                  "mutual_funds": {"value": 198294.35, "pct": 38.5},
                                  "us_stocks": {"value": 7725.75, "pct": 1.5}}},
        "income": {"updated_at": now_str, "sip": {"amount": 4000.0}},
        "assets": {"updated_at": now_str, "mf": [
            {"name": "Dsp Smallcap", "sip_amount": 1000.0},
            {"name": "Demo Smallcap", "sip_amount": 0.0,
             "sip_paused_until": "2027-02-28", "sip_amount_when_resumed": 1000.0}]},
        "dividend_roadmap": {"generated": now_str,
                             "current_state": {"monthly_dividend": 320.50,
                                               "annual_dividend": 3846.0,
                                               "yield_on_cost": 4.2},
                             "dividend_data_quality": {"no_data": 2},
                             "progress_pct": 1.28, "target_monthly": 25000.0,
                             "gap_remaining": 24679.5,
                             "next_milestone": {"name": "Rs 1,000 dividend year"}},
        "goal_timeline": {"generated": now_str, "years_ledger": {
            "basis_str": "SIP Rs 4,000/mo, 12% CAGR maan kar.",
            "closing_str": "Sabse bada lever income hai.",
            "baseline": {"years_det": 27.9,
                        "years_mc": {"p10": 24, "p50": 32, "p90": 45,
                                    "pct_paths_reached": 91},
                        "age_at_goal": None, "headline_str": "~32 saal (P50)."},
            "rows": [{"years_delta": -5.2, "years_delta_str": "-5.2 saal",
                     "label_str": "SIP double karo", "effort_str": "Rs 8,000/mo"}]}},
        "holding_actions": {"generated": now_str, "counts": {"HOLD": 30, "TRIM": 2}},
        "position_engine": {"generated": now_str,
                            "counts": {"EXIT": 0, "REPLACE": 0, "TRIM": 2, "WATCH": 5,
                                      "HOLD": 28}},
        "dividend_salary_calendar": {"generated": now_str,
                                     "months": [
                                         {"month_num": 9, "month": "Sep", "amount": 42.0,
                                          "contributors": [{"symbol": "RECLTD", "amount": 31.0}]}],
                                     "annual_expected": 3846.0, "avg_month": 320.50,
                                     "honesty": {"label": "PATTERN-BASED PROJECTION, NOT A GUARANTEE"},
                                     "data_gaps": []},
        "holdings_calendar": {"generated": now_str, "events": [
            {"symbol": "GAIL", "type": "ex_dividend", "date": "2026-09-01", "days": 4}]},
        "dip_hold_oos": {"generated": now_str, "results": [
            {"target_pct": 3.0, "trades": 526,
             "full": {"win_rate_pct": 92.6}, "second_half": {"win_rate_pct": 89.4,
                                                              "net_pct_per_trade": 0.69,
                                                              "avg_days_to_resolve": 12}}]},
        "forward_test_verdict": {"generated": now_str,
                                 "verdict": {"gate_met": False, "what_is_missing": [
                                     "30+ resolved live signals"]}},
        "system_health": {"generated": now_str, "health_score": 91, "verdict": "GOOD",
                          "artifacts": {"fresh": 61, "total": 62,
                                       "stale": ["Nifty valuation context (/valuation)"],
                                       "detail": []},
                          "honest_statement": "91 engines wired, 61/62 fresh."},
        "capital_store": {"updated_at": now_str},
    }


# =====================================================================================
# pure: inr / pct
# =====================================================================================
def test_inr_lakh_crore_grouping():
    assert ap.inr(515050.25, 0) == "Rs 5,15,050"
    assert ap.inr(711.0, 2) == "Rs 711.00"
    assert ap.inr(None) == "pata nahi"
    assert ap.inr(-500) == "-Rs 500"


def test_pct_formats_and_handles_none():
    assert ap.pct(0.81) == "0.81%"
    assert ap.pct(None) == "pata nahi"


# =====================================================================================
# CONTRACT 1: freshness is per-artifact, never global
# =====================================================================================
def test_freshness_names_its_own_file_and_copies_as_of_verbatim():
    doc = {"generated": "2026-08-20 09:00"}
    fr = ap.freshness("outputs/reports/networth.json", doc, {}, now=NOW)
    assert fr["file"] == "outputs/reports/networth.json"
    assert fr["as_of"] == "2026-08-20 09:00"          # exact string, not reformatted
    assert fr["age_days"] == 8


def test_freshness_uses_system_health_thresholds_when_registered():
    health = {"artifacts": {"detail": [
        {"file": "outputs/reports/networth.json", "fresh_days": 1, "warn_days": 3}]}}
    fr = ap.freshness("outputs/reports/networth.json", {"generated": "2026-08-26 09:00"},
                      health, now=NOW)
    assert fr["fresh_days"] == 1 and fr["warn_days"] == 3
    assert fr["threshold_source"] == "system_health"
    assert fr["age_days"] == 2
    assert fr["status"] == "WARNING"                  # 2 days: past fresh_days=1, within warn_days=3


def test_freshness_falls_back_to_default_and_says_so():
    fr = ap.freshness("some_owner_edited_store.json", {"updated_at": "2026-08-27 09:00"},
                      {}, now=NOW)
    assert fr["threshold_source"] == "default(2/4)"
    assert fr["fresh_days"] == 2 and fr["warn_days"] == 4


def test_freshness_missing_doc_is_status_missing_with_no_age():
    fr = ap.freshness("outputs/reports/networth.json", None, {}, now=NOW)
    assert fr["status"] == "MISSING" and fr["as_of"] is None and fr["age_days"] is None


def test_freshness_undated_doc_is_stale_not_fresh():
    """Cannot prove fresh -> STALE, the conservative reading, not a default FRESH."""
    fr = ap.freshness("x.json", {"no_timestamp_field": True}, {}, now=NOW)
    assert fr["status"] == "STALE" and fr["age_days"] is None


# =====================================================================================
# CONTRACT 2: stale never hides the number
# =====================================================================================
def test_stale_prefix_keeps_the_number_and_shows_age():
    fr = {"status": "STALE", "age_days": 12}
    assert ap.stale_prefix("Rs 515050", fr) == "STALE: 12 din purana - Rs 515050"


def test_stale_prefix_leaves_fresh_and_warning_untouched():
    assert ap.stale_prefix("Rs 515050", {"status": "FRESH"}) == "Rs 515050"
    assert ap.stale_prefix("Rs 515050", {"status": "WARNING"}) == "Rs 515050"


# =====================================================================================
# CONTRACT 3: missing input -> GAP, no number, ever
# =====================================================================================
def test_every_answer_is_gap_with_no_number_when_every_source_is_missing():
    reports = {k: None for k in ap.SOURCE_FILES}
    answers = ap.build_answers(reports, {}, now=NOW)
    assert len(answers) == len(ap.ANSWER_SPECS)
    for a in answers:
        assert a["status"] == "GAP"
        assert a["short"].startswith("pata nahi - ")
        assert a["short"].endswith(" pending")
        assert ap.SOURCE_FILES[
            [k for k, v in ap.SOURCE_FILES.items() if v in a["short"]][0]
        ] in a["short"]
        # no digit anywhere in the GAP short (Rule #30 - never a number when unknown)
        assert not any(ch.isdigit() for ch in a["short"])


def test_one_missing_source_gaps_only_the_answers_that_depend_on_it():
    reports = _full_reports()
    reports["networth"] = None
    answers = {a["id"]: a for a in ap.build_answers(reports, {}, now=NOW)}
    assert answers["networth"]["status"] == "GAP"
    assert "pata nahi" in answers["networth"]["short"]
    assert answers["monthly_sip"]["status"] != "GAP"   # unaffected by networth being absent


def test_gap_answer_carries_the_source_it_is_waiting_on():
    reports = {k: None for k in ap.SOURCE_FILES}
    answers = {a["id"]: a for a in ap.build_answers(reports, {}, now=NOW)}
    nw = answers["networth"]
    assert nw["sources"] and nw["sources"][0]["file"] == "outputs/reports/networth.json"
    assert nw["sources"][0]["field"] == "total"


# =====================================================================================
# A real, honest, negated disclaimer must never crash the pack
# =====================================================================================
def test_the_real_live_guarantee_disclaimer_no_longer_crashes_the_pack():
    """dividend_salary_calendar.json's honesty.label contains the word 'GUARANTEE' inside a
    NEGATION ('NOT A guarantee'), which the guard must accept."""
    reports = _full_reports()
    reports["dividend_salary_calendar"]["honesty"]["label"] = \
        "PATTERN-BASED PROJECTION, NOT A GUARANTEE"
    answers = ap.build_answers(reports, {}, now=NOW)          # must not raise
    nd = next(a for a in answers if a["id"] == "next_dividend")
    assert nd["status"] != "BLOCKED"
    blob = " ".join([nd["short"], *nd["detail"]])
    assert not find_direction_claims(blob)
    assert "guarantee" not in blob.lower()             # reworded, not merely surviving by luck


def test_no_answer_builder_ever_emits_a_string_that_trips_the_honesty_guard():
    """Guard-sweep: build every answer from a fully-populated, realistic fixture and check
    EVERY emitted string. A future
    edit that reintroduces a trigger word must fail HERE, in CI, not silently in production."""
    answers = ap.build_answers(_full_reports(), {}, now=NOW)
    offenders = []
    for a in answers:
        for text in [a["short"], *a["detail"]]:
            hits = find_direction_claims(text)
            if hits:
                offenders.append((a["id"], text, hits))
    assert not offenders, f"answer_pack emitted guard-tripping text: {offenders}"


# =====================================================================================
# RESILIENCE: one bad upstream string degrades ONE answer, never the whole pack
# =====================================================================================
def test_a_banned_phrase_in_a_detail_line_is_dropped_but_the_number_still_shows():
    """This is the structural fix, not just the one-line wording fix: ANY of the 13 source
    files can change its prose under this module at any time . A banned phrase in a SUPPORTING detail line must not destroy the
    whole answer - the primary number (`short`) is unaffected, only the bad line is
    dropped, and the drop is disclosed via `guard_blocked` rather than silent."""
    reports = _full_reports()
    reports["system_health"]["honest_statement"] = "Nifty will rise sharply tomorrow."
    answers = ap.build_answers(reports, {}, now=NOW)          # must not raise
    by_id = {a["id"]: a for a in answers}
    df = by_id["data_fresh"]
    assert df["status"] in ("OK", "STALE")            # the NUMBER survives
    assert "91/100" in df["short"] or "GOOD" in df["short"]
    assert df.get("guard_blocked")                    # the drop is disclosed, not silent
    # the offending text may appear inside guard_blocked's own diagnostic preview (that is
    # the point - explain what/why), but must NEVER appear in what is actually rendered
    rendered = json.dumps({"short": df["short"], "detail": df["detail"]}).lower()
    assert "will rise" not in rendered
    for aid, a in by_id.items():                       # every other answer unaffected
        if aid != "data_fresh":
            assert a["status"] in ("OK", "STALE", "GAP")


def test_a_banned_phrase_in_the_short_field_blocks_the_whole_answer():
    """years_to_goal_25k's `short` is `headline_str`, copied straight from
    goal_timeline.json, which another engine writes. If ITS wording
    ever trips the guard, `short` - the primary rendered content - cannot simply drop a
    line the way `detail` can, so the WHOLE answer degrades to BLOCKED, loudly, and
    every other answer must still succeed."""
    reports = _full_reports()
    reports["goal_timeline"]["years_ledger"]["baseline"]["headline_str"] = \
        "Nifty will rise soon."
    answers = ap.build_answers(reports, {}, now=NOW)          # must not raise
    by_id = {a["id"]: a for a in answers}
    yg = by_id["years_to_goal_25k"]
    assert yg["status"] == "BLOCKED"
    assert yg.get("guard_blocked")
    rendered = json.dumps({"short": yg["short"], "detail": yg["detail"]}).lower()
    assert "will rise soon" not in rendered
    for aid, a in by_id.items():
        if aid != "years_to_goal_25k":
            assert a["status"] in ("OK", "STALE", "GAP")


def test_build_still_writes_a_real_artifact_when_one_answer_is_blocked(tmp_path):
    reports = _full_reports()
    reports["goal_timeline"]["years_ledger"]["baseline"]["headline_str"] = \
        "Nifty will rise soon."
    out = ap.build(write=False, reports=reports, now=NOW)
    assert out["counts"]["total"] == len(ap.ANSWER_SPECS)
    assert "years_to_goal_25k" in out.get("blocked_ids", [])
    assert out["counts"]["blocked"] == 1
    assert len(out["answers"]) == len(ap.ANSWER_SPECS)   # the pack still has all 9 rows


# =====================================================================================
# CONTRACT 4: two staleness clocks - source-artifact age AND pack-build age, both exposed
# =====================================================================================
def test_pack_freshness_is_a_distinct_top_level_clock_from_per_answer_freshness():
    out = ap.build(write=False, reports=_full_reports(), now=NOW)
    assert "pack_freshness" in out
    assert out["pack_freshness"]["generated"] == out["generated"]
    nw = next(a for a in out["answers"] if a["id"] == "networth")
    assert nw["freshness"]["file"] != out["pack_freshness"].get("file", "answer_pack.json")
    # the two clocks are independently meaningful: source freshness names its OWN file
    assert nw["freshness"]["as_of"] == "2026-08-27 09:00"


# =====================================================================================
# end-to-end build()
# =====================================================================================
def test_build_meta_block_and_counts(monkeypatch):
    out = ap.build(write=False, reports=_full_reports(), now=NOW)
    assert out["_meta"]["artifact_type"] == "derived"
    assert "answer_pack" in out["_meta"]["generated_by"]
    c = out["counts"]
    assert c["total"] == len(ap.ANSWER_SPECS)
    assert c["ok"] + c["stale"] + c["gap"] + len(out.get("blocked_ids", [])) == c["total"]


def test_build_sources_block_lists_every_registered_source_file():
    out = ap.build(write=False, reports=_full_reports(), now=NOW)
    assert out["sources"] == dict(ap.SOURCE_FILES)


# =====================================================================================
# REAL disk smoke test: build from whatever artifacts are on disk
# =====================================================================================
def test_build_against_the_real_repo_artifacts_does_not_raise_and_writes_a_file(tmp_path):
    """build() must not raise on the artifacts actually on disk. Writes to a throwaway path
    so this test never touches the real artifact."""
    reports = ap.load_reports()             # real repo data, read-only
    out = ap.build(write=False, reports=reports)   # must not raise
    assert out["counts"]["total"] == len(ap.ANSWER_SPECS)
    from shared.paths import write_json
    target = tmp_path / "answer_pack.json"
    write_json(str(target), out)
    assert target.exists()
    reloaded = json.loads(target.read_text(encoding="utf-8"))
    assert reloaded["counts"]["total"] == len(ap.ANSWER_SPECS)
    # and: nothing in the real, live-data build trips the guard either
    offenders = [(a["id"], t) for a in out["answers"] for t in [a["short"], *a["detail"]]
                if find_direction_claims(t)]
    assert not offenders, f"real repo data produced guard-tripping text: {offenders}"


# =====================================================================================
# EDGE_TRUTH FALSIFICATION: forward_test_verdict.json's own
# verdict.what_is_missing already discloses "FALSIFIED - a matched RANDOM entry beats
# this edge" in `detail`, but the `short` headline still called it "Ek hi maapa hua
# edge" (the one measured edge) with no hint of the falsification - the primary,
# phone-headline content silently omitted the most important fact about it.
# =====================================================================================
def test_edge_truth_headline_itself_says_falsified_not_just_the_detail():
    reports = {
        "dip_hold_oos": {"results": [
            {"target_pct": 3.0, "trades": 508,
             "full": {"win_rate_pct": 93.3, "trades": 508},
             "second_half": {"win_rate_pct": 89.0, "net_pct_per_trade": 0.586,
                            "avg_days_to_resolve": 11.0}}]},
        "forward_test_verdict": {"verdict": {"gate_met": False, "what_is_missing": [
            "dip_hold: FALSIFIED - OOS-falsified: a matched RANDOM entry beats this "
            "edge - dip net 0.865%/trade vs random 1.905%/trade (z -4.92, p 0.0, n 1382)."]}},
    }
    short, detail, _sources = ap._a_edge_truth(reports)
    assert "FALSIFIED" in short, f"the falsification must be in the HEADLINE, not just detail: {short!r}"


# =====================================================================================
# PREMIUM-TIER ANSWERS. Three engines that correspond to what paid apps
# CHARGE for lived only on the web dashboard and never reached the phone:
#   lookthrough_overlap - fund/direct-equity concentration + overlap
#   mf_leak             - Direct vs Regular expense leak
#   mf_rot_monitor       - per-fund divergence vs its own history + peers
# Same four rules as every other answer: source-cited, dual staleness (registry-sourced
# threshold, NOT the daily KPI_STALE_DAYS constant - these are weekly/monthly engines),
# missing -> pata nahi + no number, no recommendation language (Rule #65 - concentration
# is described, never acted on).
# =====================================================================================
def _overlap_artifact(now_str="2026-08-27 09:00", multi=True):
    cats = [{"category_label": "Equity Scheme - Small Cap Fund", "pct_of_mf_sleeve": 74.9,
            "fund_count": 2, "is_multi_fund": True}] if multi else []
    return {"generated": now_str[:10],
           "category_concentration": {"total_mf_value": 198294.35, "by_category": cats},
           "index_fund_overlap": [{"fund_key": "UTI_NIFTY_NEXT50", "status": "OK",
                                   "overlap_count": 7, "is_proxy": False}],
           "fund_pair_correlation": [{"is_proxy": True, "correlation": 0.94}]}


def _mf_leak_artifact(now_str="2026-08-27 20:35", n_regular=1, leak=420.0, unknown=None):
    return {"generated": now_str, "n_regular": n_regular, "n_unknown": 0,
           "annual_leak_now": leak, "lifetime_leak_20yr": (leak or 0) * 20,
           "value_unknown_funds": unknown or [],
           "headline": "%d Regular fund(s) leaking..." % n_regular}


def _mf_rot_artifact(now_str="2026-08-28 00:14", look=None):
    return {"generated": now_str, "coverage": "6 of 9 funds monitored.",
           "look_at_these": look if look is not None else ["Mirae Bluechip", "Invesco Midcap"],
           "attention_note": ("A high attention score means this fund is behaving "
                              "unusually versus its own history and its peers. It is a "
                              "prompt to look, not a reason to sell.")}


def _premium_reports(**over):
    r = _full_reports()
    r["lookthrough_overlap"] = _overlap_artifact()
    r["mf_leak"] = _mf_leak_artifact()
    r["mf_rot_monitor"] = _mf_rot_artifact()
    r.update(over)
    return r


# ------------------------------------------------------------------ overlap
def test_overlap_answer_states_the_concentration_percentage_and_fund_count():
    short, detail, sources = ap._a_overlap(_premium_reports())
    assert "74.9" in short and "2" in short
    assert sources and sources[0]["file"] == "outputs/reports/lookthrough_overlap.json"


def test_overlap_answer_mentions_the_real_index_overlap_when_present():
    short, detail, _s = ap._a_overlap(_premium_reports())
    blob = " ".join([short, *detail])
    assert "7" in blob and "UTI_NIFTY_NEXT50" in blob


def test_overlap_answer_never_presents_the_proxy_correlation_as_holdings():
    """The 0.94 correlation is a PROXY (fund_pair_correlation.is_proxy=True) - it must
    never appear in this compact phone answer at all, only the REAL findings do."""
    short, detail, _s = ap._a_overlap(_premium_reports())
    blob = " ".join([short, *detail]).lower()
    assert "0.94" not in blob and "correlation" not in blob


def test_overlap_answer_reports_no_concentration_honestly_when_none_exists():
    reports = _premium_reports()
    reports["lookthrough_overlap"] = _overlap_artifact(multi=False)
    reports["lookthrough_overlap"]["index_fund_overlap"] = []
    short, detail, _s = ap._a_overlap(reports)
    assert short is not None            # data exists - this is NOT a gap
    assert "74.9" not in short


def test_overlap_answer_is_a_gap_when_the_artifact_is_missing():
    reports = _premium_reports()
    reports["lookthrough_overlap"] = None
    short, detail, sources = ap._a_overlap(reports)
    assert short is None
    assert sources and sources[0]["file"] == "outputs/reports/lookthrough_overlap.json"


def test_overlap_answer_never_recommends_a_switch():
    short, detail, _s = ap._a_overlap(_premium_reports())
    blob = " ".join([short, *detail]).lower()
    for banned in ("switch", "sell", "exit", "recommend"):
        assert banned not in blob, "%r must not appear: %s" % (banned, blob)


# ------------------------------------------------------------------ mf_leak
def test_mf_leak_answer_states_the_regular_fund_count_and_leak():
    short, detail, sources = ap._a_mf_leak(_premium_reports())
    assert "1" in short
    assert sources and sources[0]["file"] == "outputs/reports/mf_leak.json"


def test_mf_leak_answer_says_zero_when_no_regular_funds():
    reports = _premium_reports()
    reports["mf_leak"] = _mf_leak_artifact(n_regular=0, leak=0.0)
    short, _d, _s = ap._a_mf_leak(reports)
    assert "0" in short or "no" in short.lower() or "koi" in short.lower()


def test_mf_leak_answer_shows_unknown_not_zero_when_value_unquantifiable():
    """A hypothetical shape: leak explicitly None with an unknown fund -> must say so."""
    reports = _premium_reports()
    reports["mf_leak"] = _mf_leak_artifact(n_regular=1, leak=None,
                                           unknown=["Invesco Liquid Fund"])
    short, detail, _s = ap._a_mf_leak(reports)
    blob = " ".join([short, *detail]).lower()
    assert "unknown" in blob or "pata nahi" in blob
    assert "invesco liquid" in blob


def test_mf_leak_answer_shows_unknown_not_a_misleading_zero_the_real_live_shape():
    """mf_leak.json's annual_leak_now sums only KNOWN-value regular funds, so it reads a
    clean 0.0, not None, even when a regular fund's value (and hence its leak) is unknown.
    The answer must not show 'fee-leak Rs 0/saal' next to 'could not quantify'."""
    reports = _premium_reports()
    reports["mf_leak"] = _mf_leak_artifact(n_regular=1, leak=0.0,
                                           unknown=["Invesco Liquid Fund"])
    short, detail, _s = ap._a_mf_leak(reports)
    assert "Rs 0" not in short, f"a misleading clean zero must not be the headline: {short!r}"
    blob = " ".join([short, *detail]).lower()
    assert "unknown" in blob
    assert "invesco liquid" in blob


def test_mf_leak_answer_shows_a_floor_when_some_funds_are_known_and_others_are_not():
    reports = _premium_reports()
    reports["mf_leak"] = _mf_leak_artifact(n_regular=2, leak=350.0,
                                           unknown=["Some Other Regular Fund"])
    short, _d, _s = ap._a_mf_leak(reports)
    assert "350" in short
    assert ">=" in short or "floor" in short.lower()


def test_mf_leak_answer_is_a_gap_when_missing():
    reports = _premium_reports()
    reports["mf_leak"] = None
    short, _d, sources = ap._a_mf_leak(reports)
    assert short is None
    assert sources[0]["file"] == "outputs/reports/mf_leak.json"


def test_mf_leak_answer_never_orders_a_switch_only_states_the_fact():
    """Rule #65: 'you are leaking money' is a fact; 'switch now' is an instruction this
    answer must not give - the decision stays the owner's."""
    short, detail, _s = ap._a_mf_leak(_premium_reports())
    blob = " ".join([short, *detail]).lower()
    assert "switch to direct" not in blob


# ------------------------------------------------------------------ mf_rot_monitor
def test_mf_rot_answer_names_the_funds_behaving_unusually():
    short, detail, sources = ap._a_mf_rot(_premium_reports())
    assert "Mirae Bluechip" in short and "Invesco Midcap" in short
    assert sources and sources[0]["file"] == "outputs/reports/mf_rot_monitor.json"


def test_mf_rot_answer_carries_the_engines_own_prompt_to_look_disclaimer():
    """Must relay the ARTIFACT's own attention_note, not a paraphrase that could drift
    from what the engine actually claims."""
    reports = _premium_reports()
    short, detail, _s = ap._a_mf_rot(reports)
    blob = " ".join([short, *detail])
    assert "prompt to look" in blob.lower()
    assert "not a reason to sell" in blob.lower()


def test_mf_rot_answer_says_nothing_unusual_when_the_list_is_empty():
    reports = _premium_reports()
    reports["mf_rot_monitor"] = _mf_rot_artifact(look=[])
    short, _d, _s = ap._a_mf_rot(reports)
    assert short is not None
    assert "Mirae" not in short


def test_mf_rot_answer_is_a_gap_when_missing():
    reports = _premium_reports()
    reports["mf_rot_monitor"] = None
    short, _d, sources = ap._a_mf_rot(reports)
    assert short is None
    assert sources[0]["file"] == "outputs/reports/mf_rot_monitor.json"


def test_mf_rot_answer_never_says_sell_or_buy():
    short, detail, _s = ap._a_mf_rot(_premium_reports())
    blob = " ".join([short, *detail]).lower()
    for banned in (" sell ", " buy ", "switch"):
        assert banned not in blob


# ------------------------------------------------------------------ registry-sourced staleness
def test_the_three_new_answers_use_registry_thresholds_not_the_daily_constant():
    """lookthrough_overlap is MONTHLY (warn_days=50) and mf_leak/mf_rot_monitor are
    WEEKLY (warn_days=16) - none of the three may be judged on KPI_STALE_DAYS=3, which
    would falsely flag them STALE within days of a normal run."""
    health = {"artifacts": {"detail": [
        {"file": "outputs/reports/lookthrough_overlap.json", "fresh_days": 35, "warn_days": 50},
        {"file": "outputs/reports/mf_leak.json", "fresh_days": 9, "warn_days": 16},
        {"file": "outputs/reports/mf_rot_monitor.json", "fresh_days": 9, "warn_days": 16},
    ]}}
    for key in ("lookthrough_overlap", "mf_leak", "mf_rot_monitor"):
        fr = ap.freshness(ap.SOURCE_FILES[key], {"generated": "2026-08-20"}, health, now=NOW)
        assert fr["threshold_source"] == "system_health"
        assert fr["warn_days"] >= 16, "%s must not fall back to a daily threshold" % key


# ------------------------------------------------------------------ full build() integration
def test_build_includes_all_three_premium_answers_and_stays_guard_clean():
    out = ap.build(write=False, reports=_premium_reports(), now=NOW)
    ids = {a["id"] for a in out["answers"]}
    assert {"overlap", "mf_leak", "mf_rot"} <= ids
    offenders = [(a["id"], t) for a in out["answers"] for t in [a["short"], *a["detail"]]
                if find_direction_claims(t)]
    assert not offenders


def test_build_against_real_repo_data_includes_the_three_premium_answers_honestly():
    """Smoke test against REAL files on disk: do these three
    engines' real current data now reach the phone contract cleanly?"""
    reports = ap.load_reports()
    out = ap.build(write=False, reports=reports)
    by_id = {a["id"]: a for a in out["answers"]}
    for aid in ("overlap", "mf_leak", "mf_rot"):
        assert aid in by_id, "%s answer missing from build()" % aid
        a = by_id[aid]
        assert a["status"] in ("OK", "STALE", "GAP", "BLOCKED")
