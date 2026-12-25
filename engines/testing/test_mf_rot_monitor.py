"""
Offline coverage for the MF rot/divergence monitor (engines/strategy/mf_rot_monitor.py).

Zero network: the AMFI feed and the mfapi history fetch are monkeypatched at the module
boundary, exactly as test_amfi_nav.py does. Everything else is a pure function tested
directly on hand-built series.

The three highest-value assertions here are the DEGRADE-HONESTLY paths, because they are
what stop a monitoring artifact from turning into a confident-looking lie:
  * AMFI unreachable      -> build() writes NOTHING and the previous artifact stays
                             byte-identical (copied from test_amfi_nav.py's fail-safe test);
  * scheme_code missing   -> the fund is REPORTED as "cannot evaluate", never dropped;
  * too few peers / too
    little history        -> status 'unranked' + a reason string, never a guessed percentile.
"""
import json
import os

import engines.strategy.mf_rot_monitor as rm


# --------------------------------------------------------------------- pure: categories
def test_normalise_category_merges_the_singular_and_plural_spellings():
    """AMFI emits both spellings for one SEBI category — an Invesco Midcap can sit under
    'Equity Scheme -' and an EDELWEISS Midcap under 'Equity Schemes -'. Without the merge each
    would be ranked against a different, smaller peer set."""
    a = rm.normalise_category("Open Ended Schemes(Equity Scheme - Mid Cap Fund)")
    b = rm.normalise_category("Open Ended Schemes(Equity Schemes - Mid Cap Fund)")
    assert a == b == "Equity Scheme - Mid Cap Fund"
    assert (rm.normalise_category("Open Ended Schemes(Equity Schemes - ELSS- Tax Saver Fund)")
            == rm.normalise_category("Open Ended Schemes(Equity Scheme - ELSS)"))


def test_infer_plan_option_falls_back_to_the_name_and_never_guesses():
    assert rm.infer_plan_option("Direct Plan", "Growth", "X") == ("Direct Plan", "Growth")
    assert rm.infer_plan_option("", "", "Uti Fund - Direct Plan - Growth") == (
        "Direct Plan", "Growth")
    # blank feed columns AND a silent name -> UNKNOWN, not a guess (this is real: code
    # 200108 prints blank plan/option in the live feed)
    assert rm.infer_plan_option("", "", "Tata Equity Long Term Value Fund") == ("", "")
    assert rm.is_direct_growth("", "", "Tata Equity Long Term Value Fund") is False
    assert rm.is_direct_growth("Direct Plan", "IDCW", "X") is False


def test_index_token_extracts_the_tracked_index():
    assert rm.index_token("Uti Nifty Next 50 Index Fund") == "Nifty Next 50"
    assert rm.index_token("DSP Nifty Next 50 Index Fund - Direct Plan - Growth") == "Nifty Next 50"
    assert rm.index_token("EDELWEISS Midcap Fund") is None


# --------------------------------------------------------------------- pure: series maths
def _series(dates, navs):
    return {"dates": dates, "navs": navs}


def test_percentile_rank_counts_peers_strictly_below():
    assert rm.percentile_rank(0.5, [0.1, 0.2, 0.3, 0.4]) == 100.0
    assert rm.percentile_rank(0.0, [0.1, 0.2, 0.3, 0.4]) == 0.0
    assert rm.percentile_rank(0.25, [0.1, 0.2, 0.3, 0.4]) == 50.0
    assert rm.percentile_rank(None, [0.1]) is None
    assert rm.percentile_rank(0.5, []) is None


def test_rank_slope_sign_and_units_are_percentile_points_per_year():
    """A fund that fell 40 pp over the last 252 sessions must read -40 pp/yr."""
    pts = [(0, 20.0), (63, 25.0), (126, 30.0), (189, 35.0), (252, 60.0)]
    assert rm.rank_slope(pts) < 0
    clean = [(0, 20.0), (63, 30.0), (126, 40.0), (189, 50.0), (252, 60.0)]
    assert rm.rank_slope(clean) == -40.0
    rising = [(0, 60.0), (63, 50.0), (126, 40.0), (189, 30.0), (252, 20.0)]
    assert rm.rank_slope(rising) == 40.0
    assert rm.rank_slope([(0, 10.0), (63, None)]) is None      # <3 usable points


def test_classify_trend_band_is_symmetric():
    """Symmetric on purpose: an improving fund gets a label too, so the classifier cannot
    be read as a buy signal on one side and a sell signal on the other."""
    assert rm.classify_trend(-15.1) == "DETERIORATING"
    assert rm.classify_trend(-15.0) == "DETERIORATING"
    assert rm.classify_trend(-14.9) == "STABLE"
    assert rm.classify_trend(0.0) == "STABLE"
    assert rm.classify_trend(14.9) == "STABLE"
    assert rm.classify_trend(15.0) == "IMPROVING"
    assert rm.classify_trend(None) == "UNKNOWN"


def test_decay_score_only_scores_downward_drift():
    assert rm.decay_score(-40.0) == 100.0
    assert rm.decay_score(-80.0) == 100.0          # capped
    assert rm.decay_score(-20.0) == 50.0
    assert rm.decay_score(+40.0) == 0.0            # improvement is not rot
    assert rm.decay_score(None) == 0.0


def test_self_divergence_fires_only_inside_the_bottom_quartile_of_own_history():
    hist = [i / 100.0 for i in range(400)]          # 0.00 .. 3.99
    assert rm.self_divergence_pct(hist, 3.99) == 99.8
    assert rm.divergence_score(rm.self_divergence_pct(hist, 3.99)) == 0.0   # top -> no flag
    p_low = rm.self_divergence_pct(hist, 0.20)      # ~5th percentile
    assert p_low is not None and p_low < rm.SELF_TAIL_PCT
    assert rm.divergence_score(p_low) > 0
    assert rm.divergence_score(rm.self_divergence_pct(hist, 1.20)) == 0.0   # 30th pct -> none
    # not enough history to place "today" at all -> no percentile, no score
    assert rm.self_divergence_pct([0.1, 0.2], 0.05) is None
    assert rm.divergence_score(None) == 0.0


def test_max_drawdown_on_a_hand_built_nav_path():
    assert rm.max_drawdown([100, 120, 60, 90]) == 50.0        # 120 -> 60
    assert rm.max_drawdown([100, 101, 102]) == 0.0            # monotonic
    assert rm.max_drawdown([100]) is None


def test_drawdown_score_only_fires_worse_than_the_category_median():
    assert rm.drawdown_score(100.0) == 100.0
    assert rm.drawdown_score(75.0) == 50.0
    assert rm.drawdown_score(50.0) == 0.0
    assert rm.drawdown_score(10.0) == 0.0
    assert rm.drawdown_score(None) == 0.0


def test_tracking_gap_bps_sign_and_index_score():
    assert rm.tracking_gap_bps(0.10, 0.12) == -200.0          # lagging the peer median
    assert rm.tracking_gap_bps(0.13, 0.12) == 100.0
    assert rm.tracking_gap_bps(None, 0.12) is None
    assert rm.index_attention_score(100.0) == 0.0             # ahead -> no attention
    assert rm.index_attention_score(-50.0) == 50.0
    assert rm.index_attention_score(-500.0) == 100.0          # capped


def test_nav_asof_refuses_to_carry_a_long_gap_forward():
    s = _series(["2026-01-01", "2026-06-01"], [100.0, 110.0])
    assert rm.nav_asof(s, "2026-06-03") == 110.0
    assert rm.nav_asof(s, "2026-05-01") is None               # 4 months stale, not carried
    assert rm.nav_asof(s, "2025-12-01") is None               # before inception
    assert rm.series_return(s, "2026-06-03", "2026-05-01") is None


def test_is_live_row_tolerates_the_one_day_equity_lag_but_drops_dead_rows():
    """The feed mixes dates — debt prices same-day, equity lands a day later. A row years
    behind (code 108467 still carries 24-Apr-2020) is what must be dropped."""
    assert rm.is_live_row("26-Aug-2026", "27-Aug-2026") is True
    assert rm.is_live_row("27-Aug-2026", "27-Aug-2026") is True
    assert rm.is_live_row("24-Apr-2020", "27-Aug-2026") is False
    assert rm.is_live_row("", "27-Aug-2026") is False


# --------------------------------------------------------------------- pure: the blend
def test_attention_weights_sum_to_one_and_a_clean_fund_scores_zero():
    assert abs(sum(rm.WEIGHTS.values()) - 1.0) < 1e-9
    assert rm.attention_score(0, 0, 0, 0) == 0.0
    assert rm.attention_score(100, 100, 100, 100) == 100.0
    # rank LEVEL is not an input at all — that is the Rule #65 point of the design
    assert rm.attention_score(100, 0, 0, 0) == 35.0
    assert rm.attention_score(0, 100, 0, 0) == 25.0
    assert rm.attention_score(0, 0, 100, 0) == 20.0
    assert rm.attention_score(0, 0, 0, 100) == 20.0


def test_diff_identity_reports_before_and_after_and_is_silent_on_a_first_run():
    before = {"category": "Equity Scheme - Value Fund", "scheme_name": "Demo Pure Value Fund"}
    after = {"category": "Equity Scheme - Value Fund", "scheme_name": "Demo Value Fund"}
    d = rm.diff_identity(before, after)
    assert d == [{"field": "scheme_name", "before": "Demo Pure Value Fund",
                  "after": "Demo Value Fund"}]
    assert rm.diff_identity(None, after) == []          # baseline run: nothing to compare


# --------------------------------------------------------------------- degrade honestly
SAMPLE_FEED = (
    "Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date\n"
    "Open Ended Schemes(Equity Scheme - Mid Cap Fund)\n"
    "Test Mutual Fund\n"
    "111111;INF1;-;Test Midcap Fund;Direct Plan;Growth;100.0;27-Aug-2026\n"
)


def test_build_writes_nothing_when_amfi_is_unreachable(monkeypatch, tmp_path):
    """The headline fail-safe, copied from test_amfi_nav.py: no fresh data means the
    PREVIOUS artifact survives byte-for-byte. A monitor that silently republishes itself
    with an empty fund list would read as 'nothing wrong', which is the lie to avoid."""
    art = tmp_path / "mf_rot_monitor.json"
    previous = {"generated": "2026-08-20 09:00", "monitored": 4, "funds": []}
    art.write_text(json.dumps(previous), encoding="utf-8")
    before = art.read_text(encoding="utf-8")

    monkeypatch.setattr(rm, "get_text", lambda *a, **k: None)
    monkeypatch.setattr(rm, "output_path", lambda *a, **k: str(art))
    monkeypatch.setattr(rm, "write_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote")))

    out = rm.build()
    assert out["ok"] is False and out["written"] is False
    assert "unreachable" in out["reason"]
    assert art.read_text(encoding="utf-8") == before      # byte-identical


def test_build_writes_nothing_when_the_feed_parses_to_too_few_rows(monkeypatch, tmp_path):
    """A garbled/blocked page that still returns 200 must not be treated as a real feed."""
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: SAMPLE_FEED)
    monkeypatch.setattr(rm, "write_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote")))
    out = rm.build()
    assert out["ok"] is False and out["written"] is False
    assert "refusing to write" in out["reason"]


def _big_feed(n=200, category="Open Ended Schemes(Equity Scheme - Mid Cap Fund)"):
    lines = ["Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date",
             category, "Test Mutual Fund"]
    for i in range(n):
        lines.append(f"{200000 + i};INF{i};-;Test Fund {i};Direct Plan;Growth;"
                     f"{100 + i}.0;27-Aug-2026")
    return "\n".join(lines) + "\n"


def _flat_series(points, end_nav=100.0, rate=1.0004):
    """A steadily rising NAV path ENDING at `end_nav`, `points` sessions long.

    Ending on the exact AMFI value matters: the engine's Rule #66 gate drops any scheme
    where the mfapi mirror disagrees with the AMFI anchor by >0.5%, so a fixture that
    ignores that would never reach the code it means to test.
    """
    from datetime import date, timedelta
    d0 = date(2026, 8, 26)
    dates = [(d0 - timedelta(days=points - 1 - i)).isoformat() for i in range(points)]
    navs = [end_nav * (rate ** (i - (points - 1))) for i in range(points)]
    return {"dates": dates, "navs": navs, "meta": {"fund_house": "Test Mutual Fund"}}


def test_a_fund_without_a_scheme_code_is_reported_not_silently_skipped(monkeypatch, tmp_path):
    """Rule #30 + the coverage constraint: a fund we cannot see must appear as a named
    gap with a reason, never as an absent row that reads like a clean bill of health."""
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: _big_feed())
    monkeypatch.setattr(rm.a, "load", lambda: {"mf": [
        {"id": 5, "key": "MIRAE_BLUECHIP", "name": "Mirae Bluechip", "scheme_code": None}]})
    monkeypatch.setattr(rm, "fetch_history", lambda code, use_cache=True: None)
    monkeypatch.setattr(rm, "_previous", lambda path=None: {})
    written = {}
    monkeypatch.setattr(rm, "write_json", lambda p, o: written.update(o))

    out = rm.build()
    assert out.get("written") is True and "reason" not in out
    row = out["funds"][0]
    assert row["key"] == "MIRAE_BLUECHIP"
    assert row["status"] == "unranked"
    assert "scheme_code is not set" in row["reason"]
    assert "rank_level" not in row and "attention_score" not in row
    assert out["monitored"] == 0
    assert out["coverage"].startswith("0 of 1 fund monitored")
    assert "Mirae Bluechip" in out["coverage"]          # named in the coverage line
    assert "cannot evaluate" in out["coverage"]         # ...WITH the reason


def test_too_short_a_history_is_unranked_with_a_reason_not_a_percentile(monkeypatch):
    """A percentile from 1 year of history would be a number with no meaning behind it."""
    feed = _big_feed()
    rich = rm.amfi_nav.parse_navall_rich(feed)
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(300, end_nav=100.0)}  # 300 sessions < MIN_SESSIONS (756)
    peers = [c for c in rich if c != "200000"][:30]
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "sessions of NAV history" in row["reason"]
    assert "rank_level" not in row and "rank_decay" not in row


def test_too_few_peers_is_unranked_with_a_reason_not_a_percentile(monkeypatch):
    feed = _big_feed()
    rich = rm.amfi_nav.parse_navall_rich(feed)
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0)}
    peers = ["200001", "200002", "200003"]             # 3 < MIN_PEERS (10)
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "eligible Direct/Growth peers" in row["reason"]
    assert row["peers_eligible"] == 3
    assert "rank_level" not in row


def test_a_dead_amfi_row_is_flagged_as_possible_merger_not_ranked():
    feed = ("Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date\n"
            "Open Ended Schemes(Equity Scheme - Mid Cap Fund)\n"
            "Test Mutual Fund\n"
            "300000;INF9;-;Dead Fund;Direct Plan;Growth;37.59;24-Apr-2020\n")
    rich = rm.amfi_nav.parse_navall_rich(feed)
    fund = {"id": 1, "key": "DEAD", "name": "Dead Fund", "scheme_code": "300000"}
    row = rm.analyse_fund(fund, rich, {"300000": _flat_series(1600, end_nav=37.59)}, [],
                          "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "merged/closed/recategorised" in row["reason"]


def test_nav_disagreement_between_amfi_and_mfapi_drops_the_fund(monkeypatch):
    """Rule #66: AMFI is the official anchor. If the history mirror disagrees at that
    anchor point, the scheme is dropped rather than silently used."""
    feed = _big_feed()
    rich = rm.amfi_nav.parse_navall_rich(feed)          # code 200000 -> AMFI NAV 100.0
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    s = _flat_series(1600, end_nav=100.0)
    s["navs"][-1] = 100.0 * 1.02                        # mirror is 2% off the anchor
    peers = [c for c in rich if c != "200000"][:30]
    row = rm.analyse_fund(fund, rich, {"200000": s}, peers, "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "disagree on today's NAV" in row["reason"]
    assert row["nav_cross_check"]["ok"] is False


def test_a_monitored_fund_emits_every_component_and_no_recommendation(monkeypatch):
    """Happy path: with enough peers and history the row carries all four components,
    rank level is marked weight 0 / descriptive only, and nothing reads as advice."""
    feed = _big_feed()
    rich = rm.amfi_nav.parse_navall_rich(feed)
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0, rate=1.0003)}
    peers = []
    for i in range(1, 21):                              # each peer grows at its own rate,
        code = f"{200000 + i}"                          # so the percentiles actually spread
        hist[code] = _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        peers.append(code)
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    assert row["status"] == "monitored"
    assert row["peers_eligible"] == 20
    assert row["rank_level"]["weight"] == 0
    assert row["rank_level"]["label"] == "descriptive only"
    assert set(row) >= {"rank_decay", "self_divergence", "relative_drawdown",
                        "identity_change", "attention_score"}
    assert row["identity_change"]["baseline"] is True   # no previous run
    # No verdict language anywhere in the row. The standing disclaimer is excluded from
    # the scan because it is the one place the words "reason to sell" legitimately appear —
    # as a prohibition, which is the opposite of a recommendation.
    row_no_disclaimer = {k: v for k, v in row.items() if k != "attention_note"}
    blob = json.dumps(row_no_disclaimer).lower()
    for banned in ("will outperform", "top-ranked", "best fund", "switch to", "better fund",
                   "recommend", " buy ", " sell ", "exit this", "book profit"):
        assert banned not in blob, f"{banned!r} must never appear in a fund row"


def test_the_artifact_carries_meta_framing_and_a_coverage_statement(monkeypatch, tmp_path):
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: _big_feed())
    monkeypatch.setattr(rm.a, "load", lambda: {"mf": [
        {"id": 5, "key": "X", "name": "Mirae Bluechip", "scheme_code": None},
        {"id": 7, "key": "L", "name": "Kotak Liquid", "scheme_code": None}]})
    monkeypatch.setattr(rm, "fetch_history", lambda code, use_cache=True: None)
    monkeypatch.setattr(rm, "_previous", lambda path=None: {})
    monkeypatch.setattr(rm, "write_json", lambda p, o: None)

    out = rm.build()
    # "derived" is outside the Rule #67 vocabulary in shared/canonical.py, and the engine
    # never opens mf_nav.json, so it must not claim it as canonical_source.
    assert out["_meta"]["artifact_type"] == "canonical-adjacent"
    assert out["_meta"]["generated_by"] == "engines/strategy/mf_rot_monitor.py"
    assert "canonical_source" not in out["_meta"]
    assert "0 of 2 funds monitored" in out["coverage"]
    assert "Kotak Liquid" in out["coverage"]           # the by-design exclusion is NAMED
    assert "risk/income allocator, not a return predictor" in out["framing"]
    # ...and the persistence note does not quote an unverified 0.00% to two decimals
    assert "0.00%" not in out["persistence_note"]
    assert "unverified" in out["persistence_note"].lower()
    assert "prompt to look, not a reason to sell" in out["attention_note"]
    assert "PROXY" in out["index_proxy_note"]
    blob = json.dumps(out).lower()
    for banned in ("will outperform", "top-ranked", "switch to", "better fund available"):
        assert banned not in blob


def test_propose_codes_offers_candidates_but_never_writes(monkeypatch):
    """Rule #66: the engine proposes a scheme code for owner confirmation; it must never
    modify assets.json, and a blank-plan row must be labelled undetermined, not 'Direct'."""
    feed = ("Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date\n"
            "Open Ended Schemes(Equity Scheme - Value Fund)\n"
            "Tata Equity Long Term Mutual Fund\n"
            "200108;INF1;-;Tata Equity Long Term Value Fund;;;158.435;27-Aug-2026\n"
            "200112;INF2;-;Tata Equity Long Term Value Fund;Regular Plan;GROWTH;139.4;27-Aug-2026\n")
    rich = rm.amfi_nav.parse_navall_rich(feed)
    cands = rm.propose_codes("Tata Equity Value", rich)
    assert [c["scheme_code"] for c in cands] == ["200108", "200112"]
    assert "UNDETERMINED" in cands[0]["plan_option"]
    assert cands[1]["plan_option"] == "not Direct/Growth"
    monkeypatch.setattr(rm.a, "save",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote assets")))
    assert rm.propose_codes("Tata Equity Value", rich)      # still no write


def test_no_user_facing_string_reads_as_a_recommendation():
    """The honesty constraints are part of the contract. Every string this engine can put
    in front of the owner is checked, so a future edit that softens one fails here.

    Scoped to the user-facing CONSTANTS rather than the whole file on purpose: the module
    docstring legitimately contains these phrases inside its own prohibitions ('no "better
    fund available"'), and a naive source grep would flag the disclaimer itself."""
    facing = " ".join([rm.FRAMING, rm.PERSISTENCE_NOTE, rm.ATTENTION_NOTE,
                       rm.INDEX_PROXY_NOTE, rm.LINEAGE_NOTE,
                       rm.EXCLUDE_LIQUID_REASON]).lower()
    for banned in ("will outperform", "top-ranked", "top ranked", "best fund",
                   "better fund available", "switch to", "hit rate", "win rate"):
        assert banned not in facing, f"{banned!r} must not appear in a user-facing string"


def test_the_module_mentions_no_tax_machinery():
    """Tax is out of scope for this monitor: it only compares a fund with its category."""
    src = open(rm.__file__, encoding="utf-8").read().lower()
    for banned in ("ltcg", "stcg", "tax-efficient", "tax efficient", "exit load",
                   "capital gain"):
        assert banned not in src, f"{banned!r} is out of scope for this monitor"


# =====================================================================================
# REGRESSIONS
# =====================================================================================

# --------------------------------------------------------------- feed date
def test_one_malformed_date_cannot_crash_the_feed_date_derivation():
    """gather() used max(..., key=strptime) over ~14,290 externally-supplied date strings.
    A single junk value there raises ValueError and takes the whole engine down."""
    rich = {"1": {"date": "26-Aug-2026"}, "2": {"date": "27-Aug-2026"},
            "3": {"date": "not-a-date"}, "4": {"date": ""}, "5": {}}
    feed_date, bad = rm.newest_feed_date(rich)
    assert feed_date == "27-Aug-2026"
    assert bad == 1                       # only the junk string counts; blank/absent do not


def test_a_feed_with_no_parseable_date_at_all_refuses_rather_than_guessing():
    feed_date, bad = rm.newest_feed_date({"1": {"date": "garbage"}, "2": {"date": "??"}})
    assert feed_date == "" and bad == 2


def test_gather_refuses_to_write_when_the_feed_date_is_unusable(monkeypatch):
    feed = _big_feed().replace("27-Aug-2026", "NOT-A-DATE")
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: feed)
    monkeypatch.setattr(rm, "write_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote")))
    out = rm.build()
    assert out["ok"] is False and out["written"] is False
    assert "date" in out["reason"].lower()


# --------------------------------------------------- one stable peer set
def _mixed_hist(long_codes, short_codes, long_pts=1600, short_pts=400):
    hist = {}
    for i, c in enumerate(long_codes):
        hist[c] = _flat_series(long_pts, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
    for i, c in enumerate(short_codes):
        hist[c] = _flat_series(short_pts, end_nav=150.0 + i, rate=1.0003 + i * 0.00001)
    return hist


def test_rank_decay_regresses_one_stable_peer_set_not_five_different_ones():
    """Five percentiles measured against five DIFFERENT peer universes can manufacture
    'decay' out of pure universe churn. Every point must share one peer set."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed(n=40))
    fund = {"id": 1, "key": "T", "name": "Test Fund 0", "scheme_code": "200000"}
    long_codes = [f"{200000 + i}" for i in range(13)]           # fund + 12 long peers
    short_codes = [f"{200013 + i}" for i in range(20)]          # 1y-only peers
    hist = _mixed_hist(long_codes, short_codes)
    hist["200000"] = _flat_series(1600, end_nav=100.0, rate=1.0003)
    row = rm.analyse_fund(fund, rich, hist, long_codes[1:] + short_codes, "27-Aug-2026", {})
    rd = row["rank_decay"]
    assert rd["peer_set_stable"] is True
    assert rd["peers_used"] == 12
    assert {p["peers"] for p in rd["points"]} == {12}, "every point must use the SAME peers"


def test_rank_decay_refuses_to_score_when_too_few_peers_span_the_whole_year():
    """If the stable set is thinner than MIN_PEERS the slope is not measurable - it must
    come back UNKNOWN with a reason, not as a number computed off a shifting universe."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed(n=40))
    fund = {"id": 1, "key": "T", "name": "Test Fund 0", "scheme_code": "200000"}
    long_codes = [f"{200000 + i}" for i in range(6)]            # fund + only 5 long peers
    short_codes = [f"{200006 + i}" for i in range(25)]
    hist = _mixed_hist(long_codes, short_codes)
    hist["200000"] = _flat_series(1600, end_nav=100.0, rate=1.0003)
    row = rm.analyse_fund(fund, rich, hist, long_codes[1:] + short_codes, "27-Aug-2026", {})
    rd = row["rank_decay"]
    assert rd["peer_set_stable"] is False
    assert rd["slope_pp_per_year"] is None
    assert rd["score"] == 0.0 and rd["trend"] == "UNKNOWN"
    assert "stable" in (rd.get("reason") or "").lower()


# ------------------------------------------------- 1Y percentile needs 1Y peers
# 200 rows because gather() refuses a feed under 100 rows; only the first 30 codes are
# given NAV history, so the peer arithmetic below is set by HISTORY, not by feed size:
#   200000            the owned fund          (1600 sessions)
#   200001..200012    12 long peers           (1600 sessions -> cover 1y AND 3y)
#   200013..200029    17 short peers          ( 400 sessions -> cover 1y only)
#   200030..200199    no history at all       (dropped before ranking)
def _gather_with(monkeypatch, n_feed=200, long_n=13, short_pts=400, hist_n=30,
                 max_peers=500):
    long_codes = {f"{200000 + i}" for i in range(long_n)}
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: _big_feed(n=n_feed))
    monkeypatch.setattr(rm.a, "load", lambda: {"mf": [
        {"id": 1, "key": "T", "name": "Test Fund 0", "scheme_code": "200000"}]})
    monkeypatch.setattr(rm, "_previous", lambda path=None: {})
    monkeypatch.setattr(rm, "MAX_PEERS", max_peers)

    def _fh(code, use_cache=True):
        i = int(code) - 200000
        if i >= hist_n:
            return None
        if code == "200000":
            return _flat_series(1600, end_nav=100.0, rate=1.0003)
        if code in long_codes:
            return _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        return _flat_series(short_pts, end_nav=100.0 + i, rate=1.0003)
    monkeypatch.setattr(rm, "fetch_history", _fh)
    return rm.gather(use_cache=False)


def test_the_one_year_percentile_is_ranked_against_one_year_peers(monkeypatch):
    """MIN_SESSIONS (3y) was applied to the PEER set for EVERY window, so 'percentile_1y'
    silently excluded every peer younger than three years - it was not a 1Y percentile."""
    g = _gather_with(monkeypatch)
    row = [f for f in g["funds"] if f.get("scheme_code") == "200000"][0]
    assert row["status"] == "monitored"
    rl = row["rank_level"]
    assert rl["peers_1y"] == 29, "all live 1y-capable peers belong in the 1y percentile"
    assert rl["peers_3y"] == 12, "only 3y-capable peers belong in the 3y percentile"
    assert rl["peers_1y"] > rl["peers_3y"]


# ------------------------------------------- disclose the survivorship bias
def test_self_divergence_discloses_its_survivorship_bias(monkeypatch):
    """It cannot be corrected on free data - dead funds are simply absent from AMFI. So it
    must be stated on the factor that carries it (weight 0.25), not left implicit."""
    g = _gather_with(monkeypatch)
    row = [f for f in g["funds"] if f.get("scheme_code") == "200000"][0]
    sb = row["self_divergence"]["survivorship_bias"]
    assert sb["present"] is True
    assert "survivor" in json.dumps(sb).lower()
    assert sb["peers_now"] >= 1
    assert "direction" in sb and sb["direction"]


def test_the_artifact_lists_survivorship_among_its_known_limitations():
    limits = json.dumps(rm.KNOWN_LIMITATIONS).lower()
    assert "survivorship" in limits
    assert "self_divergence" in limits or "self-divergence" in limits


# --------------------------------------- drawdown over an aligned date window
def test_relative_drawdown_uses_a_calendar_window_not_a_positional_slice(monkeypatch):
    """navs[-756:] means 'the last 756 PRINTS', which is a different calendar span for a
    fund that prints less often or launched later - peers were compared over misaligned
    windows. The window must be dates, and peers that do not cover it are excluded."""
    g = _gather_with(monkeypatch)
    row = [f for f in g["funds"] if f.get("scheme_code") == "200000"][0]
    dd = row["relative_drawdown"]
    assert dd["window_start"] and dd["window_end"]
    assert dd["window_start"] < dd["window_end"]
    assert dd["peers"] == 12, "the 1y-only peers cannot cover a 3y drawdown window"
    assert dd["peers_excluded_short_history"] == 17


# ------------------------------------------------ sampling, not an age filter
def test_peer_sampling_is_not_an_age_filter():
    """AMFI codes are issued chronologically, so sorted(out)[:MAX_PEERS] kept the OLDEST
    funds and called it a sample."""
    codes = [str(100000 + i) for i in range(300)]
    sample, truncated = rm.peer_sample(codes, 60)
    assert truncated is True and len(sample) == 60
    assert sample != sorted(codes)[:60], "that is an age filter, not a sample"
    assert sample == rm.peer_sample(codes, 60)[0], "must be deterministic across runs"
    assert max(int(c) for c in sample) > 100200, "the newest cohort must be reachable"
    assert min(int(c) for c in sample) < 100100, "the oldest cohort must be reachable too"
    assert rm.peer_sample(codes[:20], 60) == (sorted(codes[:20]), False)


def test_a_truncated_peer_pool_is_disclosed_not_silent(monkeypatch):
    """Rule #30 / no-silent-caps: if we sampled, the row has to say so."""
    g = _gather_with(monkeypatch, max_peers=5)
    row = [f for f in g["funds"] if f.get("scheme_code") == "200000"][0]
    ps = row["peer_pool"]
    assert ps["eligible_in_category"] == 199, "the WHOLE pool must be counted, then sampled"
    assert ps["sampled"] is True and ps["sample_size"] == 5
    assert "sample" in ps["note"].lower()


# ---------------------------------------- the remaining SEBI category splits
def test_category_key_merges_the_three_remaining_sebi_spelling_splits():
    """The NAVAll feed spells some SEBI categories two ways. Each must map to one peer key,
    or its funds are ranked against a fraction of their real peer group."""
    k = rm.category_key
    # 1. Hybrid multi-asset: 90 rows under one spelling, 56 under the other
    assert k("Open Ended Schemes(Hybrid Scheme - Multi Asset Allocation)") == \
           k("Open Ended Schemes(Hybrid Schemes - Multi Asset Allocation Fund)")
    # 2. Balanced advantage / dynamic asset allocation: 108 vs 46, same SEBI category
    assert k("Open Ended Schemes(Hybrid Scheme - Dynamic Asset Allocation or Balanced Advantage)") == \
           k("Open Ended Schemes(Hybrid Schemes - Balanced Advantage Fund/ Dynamic Asset Allocation)")
    # 3. Retirement: the '**' footnote marker made a second key, 88 vs 18
    assert k("Open Ended Schemes(Solution Oriented Scheme - Retirement Fund)") == \
           k("Open Ended Schemes(Solution Oriented Schemes ** - Retirement Fund)")


def test_category_key_still_separates_genuinely_different_categories():
    """The merge must not become a blunt instrument - these are distinct SEBI categories."""
    k = rm.category_key
    distinct = ["Open Ended Schemes(Equity Scheme - Large Cap Fund)",
                "Open Ended Schemes(Equity Scheme - Large & Mid Cap Fund)",
                "Open Ended Schemes(Equity Scheme - Mid Cap Fund)",
                "Open Ended Schemes(Equity Scheme - Multi Cap Fund)",
                "Open Ended Schemes(Equity Scheme - Flexi Cap Fund)",
                "Open Ended Schemes(Debt Scheme - Medium Duration Fund)",
                "Open Ended Schemes(Debt Scheme - Medium to Long Duration Fund)",
                "Open Ended Schemes(Debt Scheme - Long Duration Fund)",
                "Close Ended Schemes(ELSS)",
                "Open Ended Schemes(Equity Scheme - ELSS)"]
    keys = [k(c) for c in distinct]
    assert len(set(keys)) == len(keys), f"over-merged: {keys}"


def test_the_previously_fixed_spelling_merges_still_hold():
    k = rm.category_key
    assert k("Open Ended Schemes(Equity Scheme - Mid Cap Fund)") == \
           k("Open Ended Schemes(Equity Schemes - Mid Cap Fund)")
    assert k("Open Ended Schemes(Equity Schemes - Sectoral Fund)") == \
           k("Open Ended Schemes(Equity Schemes - Thematic Fund)") == \
           k("Open Ended Schemes(Equity Scheme - Sectoral/ Thematic)")
    assert k("Open Ended Schemes(Equity Schemes - ELSS- Tax Saver Fund)") == \
           k("Open Ended Schemes(Equity Scheme - ELSS)")
    assert k("Open Ended Schemes(Hybrid Scheme - Equity Savings)") == \
           k("Open Ended Schemes(Hybrid Schemes - Equity Savings Fund)")


def test_residual_category_splits_are_reported_so_they_cannot_hide_again():
    """A diagnostic, not a merge: any two raw headers whose keys still differ but whose
    words are identical get listed, so the next split surfaces instead of silently
    halving a peer set."""
    rich = {"1": {"category": "Open Ended Schemes(Debt Scheme - Gilt Fund)",
                  "date": "27-Aug-2026"},
            "2": {"category": "Open Ended Schemes(Income/Debt Oriented Schemes - Gilt Fund)",
                  "date": "27-Aug-2026"}}
    splits = rm.detect_category_splits(rich)
    assert splits, "an unmerged same-words pair must be reported"
    assert any("Gilt" in json.dumps(s) for s in splits)



# =====================================================================================
# Feed-date guards, plan matching and peer-pool edge cases
# =====================================================================================

# ------------------------------- a robust feed date, not max()
def test_a_single_future_dated_row_cannot_hijack_the_feed_date():
    """A bare max() would let ONE typo row dated in the future become the feed date - then
    every real row fails is_live_row and every owned fund is reported as
    'merged/closed/recategorised'."""
    rich = {str(i): {"date": "26-Aug-2026"} for i in range(150)}
    rich["typo"] = {"date": "27-Aug-2062"}
    fd, diag = rm.newest_feed_date(rich, today="2026-08-27")
    assert fd == "26-Aug-2026"
    assert diag["future_dated"] == 1


def test_a_lone_row_carrying_a_valid_but_isolated_date_does_not_set_the_feed_date():
    """A date inside the valid range but carried by a single row
    is a typo, not the feed's date. The feed genuinely mixes dates (debt prices same-day,
    equity a day later), so the rule is 'newest date that a real block of rows agrees on'."""
    rich = {str(i): {"date": "26-Aug-2026"} for i in range(150)}
    rich["typo"] = {"date": "27-Aug-2026"}
    fd, _ = rm.newest_feed_date(rich, today="2026-08-27", min_rows=10)
    assert fd == "26-Aug-2026"


def test_the_real_mixed_date_feed_still_resolves_to_its_newest_real_date():
    """The guard must not break the normal case: on the live feed hundreds of debt/liquid
    rows price same-day while equity lands a day later, and the newest REAL date wins."""
    rich = {str(i): {"date": "26-Aug-2026"} for i in range(300)}
    rich.update({"d%d" % i: {"date": "27-Aug-2026"} for i in range(200)})
    fd, diag = rm.newest_feed_date(rich, today="2026-08-27", min_rows=10)
    assert fd == "27-Aug-2026"
    assert diag["unparseable"] == 0 and diag["future_dated"] == 0


def test_a_feed_dated_entirely_in_the_future_is_refused_rather_than_used():
    """If nothing survives the guards there is no honest date to publish."""
    rich = {str(i): {"date": "27-Aug-2062"} for i in range(150)}
    fd, diag = rm.newest_feed_date(rich, today="2026-08-27")
    assert fd == ""
    assert diag["future_dated"] == 150


def test_newest_feed_date_still_returns_a_two_tuple_for_its_existing_callers():
    """The unparseable count is published as feed_dates_unparseable; the diagnostics
    object must still read as that number."""
    fd, diag = rm.newest_feed_date({"1": {"date": "27-Aug-2026"}, "2": {"date": "N.A."}},
                                   today="2026-08-27", min_rows=1)
    assert fd == "27-Aug-2026"
    assert int(diag) == 1                     # still reads as the old bad-row count
    assert diag["unparseable"] == 1


# ------------------------------ the owned fund's plan must match
def test_plan_class_names_the_plan_and_option_pair_and_never_guesses():
    assert rm.plan_class("Direct Plan", "Growth", "X") == "Direct/Growth"
    assert rm.plan_class("Regular Plan", "Growth Option", "X") == "Regular/Growth"
    assert rm.plan_class("Direct Plan", "IDCW", "X") == "Direct/IDCW"
    assert rm.plan_class("", "", "Some Fund - Direct Plan - Growth") == "Direct/Growth"
    assert rm.plan_class("", "", "Tata Equity Long Term Value Fund") == ""


def test_a_regular_plan_holding_is_ranked_against_regular_plan_peers():
    """A Regular holding carries roughly 1%/yr more TER than a Direct peer group.
    That gap can be worth a full decile of percentile: a structural handicap that would
    read as fund behaviour."""
    feed = ("Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date\n"
            "Open Ended Schemes(Equity Scheme - Mid Cap Fund)\n"
            "Test Mutual Fund\n"
            "200000;INF0;-;Test Fund 0;Regular Plan;Growth;100.0;27-Aug-2026\n")
    for i in range(1, 30):
        feed += ("%d;INF%d;-;Test Fund %d;Direct Plan;Growth;%d.0;27-Aug-2026\n"
                 % (200000 + i, i, i, 100 + i))
    for i in range(30, 45):
        feed += ("%d;INF%d;-;Test Fund %d;Regular Plan;Growth;%d.0;27-Aug-2026\n"
                 % (200000 + i, i, i, 100 + i))
    rich = rm.amfi_nav.parse_navall_rich(feed)
    cat = rm.category_key("Open Ended Schemes(Equity Scheme - Mid Cap Fund)")
    direct = rm._peer_universe(rich, cat, "27-Aug-2026", want_plan="Direct/Growth")
    regular = rm._peer_universe(rich, cat, "27-Aug-2026", want_plan="Regular/Growth")
    assert len(direct) == 29 and len(regular) == 16
    assert "200000" in regular and "200000" not in direct


def test_a_monitored_row_records_the_plan_class_it_was_ranked_against():
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0, rate=1.0003)}
    peers = []
    for i in range(1, 15):
        code = "%d" % (200000 + i)
        hist[code] = _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        peers.append(code)
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    assert row["status"] == "monitored"
    assert row["plan_class"] == "Direct/Growth"
    assert row["peer_plan_class"] == "Direct/Growth"


def test_a_fund_whose_plan_the_feed_leaves_blank_is_unranked_not_guessed():
    """~41% of live rows leave Plan/Option blank - including code 200108.
    Guessing there silently decides which peer group a fund is measured against, so an unknown plan must stop the ranking, not be filled in."""
    feed = _big_feed().replace(
        "200000;INF0;-;Test Fund 0;Direct Plan;Growth;100.0;27-Aug-2026",
        "200000;INF0;-;Test Fund 0;;;100.0;27-Aug-2026")
    rich = rm.amfi_nav.parse_navall_rich(feed)
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0)}
    peers = []
    for i in range(1, 15):
        code = "%d" % (200000 + i)
        hist[code] = _flat_series(1600, end_nav=100.0 + i)
        peers.append(code)
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "plan" in row["reason"].lower()
    assert "rank_level" not in row


def test_a_plan_disagreement_between_assets_json_and_the_feed_is_flagged():
    """Rule #66. assets.json is the owner's record of what is held; the AMFI row is what
    that scheme code actually IS. If they disagree the code is suspect, and the row must
    say so rather than quietly ranking against the feed's plan."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())     # code 200000 = Direct/Growth
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000",
            "plan": "Regular"}
    hist = {"200000": _flat_series(1600, end_nav=100.0, rate=1.0003)}
    peers = []
    for i in range(1, 15):
        code = "%d" % (200000 + i)
        hist[code] = _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        peers.append(code)
    row = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})
    pm = row["plan_mismatch"]
    assert pm["mismatch"] is True
    assert pm["assets_json"] == "Regular" and pm["amfi_feed"] == "Direct Plan"


# ------------------ no memory-quoted statistic props up a factor
def test_rank_decay_does_not_borrow_the_survival_statistic_as_its_justification():
    """Rule #65 / Rule #1: The survival evidence concerns rank LEVEL, which this
    engine deliberately gives weight 0. Using it to justify rank DECAY - the heaviest
    scored factor at 0.35 - is a non-sequitur, and every figure in it was quoted from
    memory with no URL, no access date and no artifact path."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0, rate=1.0003)}
    peers = []
    for i in range(1, 15):
        code = "%d" % (200000 + i)
        hist[code] = _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        peers.append(code)
    note = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})["rank_decay"]["note"]
    low = note.lower()
    assert "25%" not in low and "merged" not in low and "liquidated" not in low
    assert "no evidence is offered" in low


def test_no_user_facing_statistic_is_quoted_to_a_decimal_without_an_artifact():
    """Rule #1 forbids answering from memory on anything checkable; Rule #65 wants
    an artifact path for any efficacy claim. Neither exists for the S&P figures, so the
    invented precision goes and what remains is labelled unverified."""
    for invented in ("0.00%", "0.8-5.3%", "6.25%", "25% of bottom-quartile",
                     "against 7% of top-quartile"):
        assert invented not in rm.PERSISTENCE_NOTE
    assert "unverified" in rm.PERSISTENCE_NOTE.lower()
    # the one persistence claim that IS backed locally must keep citing its artifact
    assert "factor_ablation.json" in rm.FRAMING


def test_the_module_quotes_no_external_statistic_from_memory():
    src = open(rm.__file__, encoding="utf-8").read()
    for invented in ("0.00% were still top-quartile", "6.25% coin-flip",
                     "25% of bottom-quartile", "recategorisation deadline was 26-Aug-2026"):
        assert invented not in src, "%r is a memory-quoted external fact" % invented


def test_the_identity_note_makes_no_claim_about_a_regulatory_deadline():
    """The identity note asserted a specific SEBI deadline date on every monitored
    fund whether or not anything had changed - a date quoted from memory (Rule #1)."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0)}
    # a PREVIOUS identity is required, or the baseline branch is taken and the note under
    # test is never produced
    previous = {"TEST": {"identity": {"category": "Equity Scheme - Mid Cap Fund",
                                      "scheme_name": "Test Fund 0", "plan": "Direct Plan",
                                      "option": "Growth", "fund_house": "Test Mutual Fund"}}}
    row = rm.analyse_fund(fund, rich, hist, [], "27-Aug-2026", previous)
    note = row["identity_change"]["note"]
    assert row["identity_change"]["baseline"] is False, "the baseline branch was taken"
    assert "26-Aug-2026" not in note and "SEBI" not in note
    assert "before/after" in note


# --------------------------------------------------------------------- smaller checks
def _stub_build(monkeypatch, mf=(), hist=None):
    monkeypatch.setattr(rm, "get_text", lambda *a, **k: _big_feed())
    monkeypatch.setattr(rm.a, "load", lambda: {"mf": list(mf)})
    monkeypatch.setattr(rm, "fetch_history", hist or (lambda code, use_cache=True: None))
    monkeypatch.setattr(rm, "_previous", lambda path=None: {})
    monkeypatch.setattr(rm, "write_json", lambda p, o: None)
    return rm.build()


def test_meta_uses_a_vocabulary_artifact_type_and_claims_no_false_provenance(monkeypatch):
    """Rule #67: 'derived' is outside the vocabulary in shared/canonical.py, and
    canonical_source pointed at outputs/reports/mf_nav.json - a refresh log this engine
    never opens and from which none of its numbers come."""
    out = _stub_build(monkeypatch)
    assert out["_meta"]["artifact_type"] in {
        "canonical", "projection", "historical", "deprecated", "canonical-adjacent"}
    assert "canonical_source" not in out["_meta"]
    ups = " ".join(out["_meta"]["upstream_sources"]).lower()
    assert "amfiindia" in ups and "mfapi" in ups


def test_the_artifact_states_that_its_weights_and_cutoffs_are_uncalibrated(monkeypatch):
    """A one-decimal 0-100 score plus a named shortlist reads as calibrated. The
    weights, DECAY_FULL_PP, SELF_TAIL_PCT, BAND_PP and the >=25 cutoff are all judgement
    calls fitted to nothing."""
    out = _stub_build(monkeypatch)
    assert out["look_at_these_cutoff"] == 25
    cal = out["calibration_note"].lower()
    assert "not fitted" in cal and "sort key" in cal


def test_rank_decay_publishes_its_endpoints_and_flags_the_overlapping_windows():
    """LOOKBACKS = (0, 63, 126, 189, 252): consecutive points share ~75% of their
    return window, so a 'pp/yr' rate invites an extrapolation the fit cannot support."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    hist = {"200000": _flat_series(1600, end_nav=100.0, rate=1.0003)}
    peers = []
    for i in range(1, 15):
        code = "%d" % (200000 + i)
        hist[code] = _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
        peers.append(code)
    rd = rm.analyse_fund(fund, rich, hist, peers, "27-Aug-2026", {})["rank_decay"]
    assert rd["overlapping_windows"] is True
    assert set(rd["endpoints"]) == {"a_year_ago", "today"}
    assert "descriptive of this window only" in rd["note"].lower()


def test_a_source_conflict_never_sorts_as_the_calmest_row():
    """The AMFI-vs-mfapi disagreement branch was the ONLY unranked path that left
    attention_score at its initialised 0.0, so the most suspicious data state a Rule #66
    check can produce sorted to the very bottom of the artifact and of /funds."""
    rich = rm.amfi_nav.parse_navall_rich(_big_feed())
    fund = {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000"}
    s = _flat_series(1600, end_nav=100.0)
    s["navs"][-1] = 100.0 * 1.02
    peers = [c for c in rich if c != "200000"][:30]
    row = rm.analyse_fund(fund, rich, {"200000": s}, peers, "27-Aug-2026", {})
    assert row["status"] == "unranked"
    assert "disagree on today's NAV" in row["reason"]
    assert row["attention_score"] > 0


def test_the_module_states_its_outbound_traffic_honestly():
    """'everything stays on this machine. Nothing is uploaded' understated ~117
    outbound GETs per cold run to api.mfapi.in - a third-party community mirror that is
    not on Rule #10's allowed-source list, carrying codes of funds actually held."""
    src = open(rm.__file__, encoding="utf-8").read()
    assert "everything stays on this machine. Nothing is uploaded." not in src
    low = src.lower()
    assert "scheme codes leave the machine" in low
    assert "no holdings" in low and "amounts" in low


def test_the_artifact_reports_whether_anything_automated_refreshes_it(monkeypatch):
    """The engine is in neither shared/engine_registry.py nor the cron workflow, so
    nothing refreshes its artifact and /funds shows a bare date with no staleness guard.
    The wiring lives outside this module, so the honest move from here is to DETECT it and
    say so - which also self-corrects on the day it is wired in."""
    out = _stub_build(monkeypatch)
    auto = out["automation"]
    assert set(auto) >= {"in_engine_registry", "in_daily_cron", "refresh"}
    assert isinstance(auto["in_engine_registry"], bool)
    assert isinstance(auto["in_daily_cron"], bool)
    if not (auto["in_engine_registry"] and auto["in_daily_cron"]):
        assert "manual" in auto["refresh"].lower()


def test_open_close_and_interval_ended_schemes_are_never_pooled_into_one_peer_set():
    """_CAT_FAMILY_DROP discards OPEN/CLOSE/INTERVAL, so the structure has to be part of
    the key. Different structures are not each other's peers."""
    o = rm.category_key("Open Ended Schemes(Income)")
    c = rm.category_key("Close Ended Schemes(Income)")
    i = rm.category_key("Interval Fund Schemes(Income)")
    assert len({o, c, i}) == 3
    # ...while the spelling merges must still hold
    assert (rm.category_key("Open Ended Schemes(Hybrid Scheme - Multi Asset Allocation)")
            == rm.category_key(
                "Open Ended Schemes(Hybrid Schemes - Multi Asset Allocation Fund)"))


def test_the_whole_built_artifact_is_scanned_for_recommendation_language(monkeypatch):
    """The old honesty test scanned six module constants only. It did not scan the
    inline factor notes, known_limitations, the artifact-level note, or _print's literals -
    so 'enforced by two tests' overstated the cover those tests gave."""
    def _hist(code, use_cache=True):
        i = int(code) - 200000
        return _flat_series(1600, end_nav=100.0 + i, rate=1.0002 + i * 0.00002)
    out = _stub_build(monkeypatch, mf=[
        {"id": 1, "key": "TEST", "name": "Test Fund 0", "scheme_code": "200000",
         "plan": "Direct"}], hist=_hist)
    assert out["monitored"] == 1, "fixture must actually reach the monitored path"
    blob = json.dumps(out).replace(rm.ATTENTION_NOTE, "").lower()
    for banned in ("will outperform", "top-ranked", "top ranked", "best fund",
                   "better fund available", "switch to", "hit rate", "win rate",
                   "we recommend", "you should", "exit this", "book profit"):
        assert banned not in blob, "%r must not appear anywhere in the artifact" % banned
