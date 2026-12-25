"""
Deterministic OFFLINE coverage for the AMFI NAV fetcher (best_effort, registry).
The HTTP feed is monkeypatched; the pure parser + the fail-safe guards are tested directly.

It also covers the http boundary: `shared.http_fetch.get_text` returns None on a
block, and the money-critical assertion is that a None response leaves BOTH the stored NAVs
and the previous mf_nav.json byte-for-byte untouched. A zeroed NAV set would badly understate
reported net worth.
"""
import json
import os

import engines.data.amfi_nav as an

SAMPLE = (
    "Scheme Code;ISIN Div Payout;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date\n"
    "Open Ended Schemes(Debt Scheme)\n"
    "119551;INF209K01VD9;INF209K01VE7;Some Fund - Direct;123.4567;08-Jul-2026\n"
    "120503;INF109K012P9;-;Another Fund;45.10;08-Jul-2026\n"
    ";;;garbage row;;\n"
    "ABCDEF;;;non-digit code;99.9;08-Jul-2026\n"
    "120504;;;Bad NAV Fund;notanumber;08-Jul-2026\n"
)


def _raise(*a, **k):
    raise RuntimeError("blocked")


def test_parse_navall_keeps_only_valid_rows():
    navs = an.parse_navall(SAMPLE)
    assert navs["119551"] == 123.4567
    assert navs["120503"] == 45.10
    assert "ABCDEF" not in navs      # non-digit scheme code skipped
    assert "120504" not in navs      # non-numeric NAV skipped
    assert len(navs) == 2


def test_refresh_navs_fetch_failure_is_safe(monkeypatch):
    monkeypatch.setattr(an, "fetch_navall", _raise)
    res = an.refresh_navs()
    assert res["ok"] is False and res["updated"] == 0
    assert "fetch_failed" in res["error"]


def test_refresh_navs_too_few_navs_refuses_to_overwrite(monkeypatch):
    saved = []
    monkeypatch.setattr(an, "fetch_navall", lambda: "119551;;;X;12.5;08-Jul-2026\n")
    monkeypatch.setattr(an.a, "save", lambda store: saved.append(store))
    res = an.refresh_navs(min_navs=100)
    assert res["ok"] is False and "refusing to overwrite" in res["error"]
    assert saved == []               # fail-safe: store never written on a thin/garbled feed


def test_refresh_navs_none_response_leaves_previous_mf_nav_untouched(monkeypatch, tmp_path):
    """D2 headline: an HTTP block (get_text -> None) must NOT zero the NAV set.

    Both artifacts have to survive intact — the assets_store rows AND the previous
    mf_nav.json. A stale-but-real NAV plus a skip message beats a fresh zero, because
    mf_value feeds the net-worth KPI.
    """
    cache = tmp_path / "mf_nav.json"
    previous = {"generated": "2026-07-18T09:00:00", "schemes_in_feed": 12345,
                "rows_updated": 3, "mf_value_now": 98765.0}
    cache.write_text(json.dumps(previous), encoding="utf-8")
    before = cache.read_text(encoding="utf-8")

    store = {"mf": [{"scheme_code": "119551", "nav": 123.4567}]}
    saved = []
    monkeypatch.setattr(an, "get_text", lambda *a, **k: None)   # the boundary says "blocked"
    monkeypatch.setattr(an.a, "load", lambda: store)
    monkeypatch.setattr(an.a, "save", lambda s: saved.append(s))
    monkeypatch.setattr(an, "CACHE", str(cache))

    res = an.refresh_navs()
    assert res["ok"] is False and res["updated"] == 0
    assert "fetch_failed" in res["error"]
    assert saved == []                                     # assets_store never written
    assert store["mf"][0]["nav"] == 123.4567               # stored NAV untouched
    assert cache.read_text(encoding="utf-8") == before     # mf_nav.json byte-identical
    assert json.loads(cache.read_text(encoding="utf-8"))["mf_value_now"] == 98765.0


def test_refresh_navs_none_response_does_not_create_a_cache_file(monkeypatch, tmp_path):
    """First-ever run under a block: write nothing at all rather than an empty NAV set."""
    cache = tmp_path / "mf_nav.json"
    monkeypatch.setattr(an, "get_text", lambda *a, **k: None)
    monkeypatch.setattr(an.a, "load", lambda: {"mf": []})
    monkeypatch.setattr(an.a, "save", lambda s: (_ for _ in ()).throw(AssertionError("saved")))
    monkeypatch.setattr(an, "CACHE", str(cache))
    assert an.refresh_navs()["ok"] is False
    assert not os.path.exists(cache)


def test_refresh_navs_empty_body_is_treated_as_no_data(monkeypatch):
    """An empty/blank body is NOT a feed with zero schemes — it is no data."""
    monkeypatch.setattr(an, "get_text", lambda *a, **k: "")
    monkeypatch.setattr(an.a, "save", lambda s: (_ for _ in ()).throw(AssertionError("saved")))
    res = an.refresh_navs()
    assert res["ok"] is False and "fetch_failed" in res["error"]


def test_fetch_navall_goes_through_the_boundary_with_bounded_retries(monkeypatch):
    """No hand-rolled requests call: explicit timeout + a low, bounded retry count."""
    seen = {}

    def _fake_get_text(url, **kw):
        seen["url"] = url
        seen.update(kw)
        return "body"

    monkeypatch.setattr(an, "get_text", _fake_get_text)
    assert an.fetch_navall() == "body"
    assert seen["url"] == an.NAVALL_URL
    assert seen["timeout"] == an.HTTP_TIMEOUT
    assert 0 <= seen["retries"] <= 2
    assert "portfoliosync" in seen["headers"]["User-Agent"]


def test_refresh_navs_success_updates_matching_rows(monkeypatch, tmp_path):
    feed = "\n".join(f"{100000 + i};;;Fund {i};{10 + i}.5;08-Jul-2026" for i in range(150))
    store = {"mf": [{"scheme_code": "100005", "nav": 1.0},
                    {"scheme_code": "999999", "nav": 2.0},   # not in feed -> untouched
                    {"name": "no scheme code"}]}
    monkeypatch.setattr(an, "fetch_navall", lambda: feed)
    monkeypatch.setattr(an.a, "load", lambda: store)
    monkeypatch.setattr(an.a, "save", lambda s: None)
    monkeypatch.setattr(an.a, "mf_value", lambda s: 12345.0)
    monkeypatch.setattr(an, "CACHE", str(tmp_path / "mf_nav.json"))
    res = an.refresh_navs(min_navs=100)
    assert res["ok"] is True
    assert res["updated"] == 1                       # only 100005 matched a feed code
    assert store["mf"][0]["nav"] == 15.5             # 10 + 5 + 0.5
    assert store["mf"][1]["nav"] == 2.0              # unmatched row untouched
    assert (tmp_path / "mf_nav.json").exists()


# --------------------------------------------------------------------- 8-column layout
# Plan and Option are separate columns here, so the NAV sits at index 6, not 4. A parser
# reading index 4 gets "Direct Plan", skips every row and leaves stored NAVs stale while
# they are still reported as the MF sleeve value.
SAMPLE_8COL = (
    "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;"
    "Net Asset Value;Date\n"
    " \n"
    "Open Ended Schemes(Equity Scheme - Small Cap Fund)\n"
    "DSP Mutual Fund\n"
    "200101;INF000A01AA3;-;DSP SMALL CAP FUND;Direct Plan;Growth;184.2051;26-Aug-2026\n"
    "200111;INF000A01AA4;-;DSP SMALL CAP FUND;Direct Plan;IDCW;98.1234;26-Aug-2026\n"
    "Open Ended Schemes(Equity Scheme - Value Fund)\n"
    "Tata Equity Long Term Mutual Fund\n"
    "200108;INF000C01CC5;-;Tata Equity Long Term Value Fund;;;158.435;26-Aug-2026\n"
    ";;;garbage row;;;;\n"
    "ABCDEF;;;non-digit code;Direct Plan;Growth;99.9;26-Aug-2026\n"
    "120504;;;Bad NAV Fund;Direct Plan;Growth;notanumber;26-Aug-2026\n"
)


def test_parse_navall_reads_nav_from_the_new_eight_column_layout():
    navs = an.parse_navall(SAMPLE_8COL)
    assert navs["200101"] == 184.2051        # index 6, NOT the "Direct Plan" at index 4
    assert navs["200108"] == 158.435         # blank plan/option row still parses
    assert "ABCDEF" not in navs
    assert "120504" not in navs
    assert len(navs) == 3


def test_parse_navall_still_reads_the_legacy_six_column_layout():
    """Back-compat: the old layout must keep working, so a revert cannot break us either."""
    assert an.parse_navall(SAMPLE)["119551"] == 123.4567


def test_parse_navall_rich_attaches_the_right_category_and_fund_house():
    rich = an.parse_navall_rich(SAMPLE_8COL)
    assert rich["200101"]["category"] == "Open Ended Schemes(Equity Scheme - Small Cap Fund)"
    assert rich["200101"]["fund_house"] == "DSP Mutual Fund"
    assert rich["200101"]["plan"] == "Direct Plan" and rich["200101"]["option"] == "Growth"
    # the header AFTER the DSP rows must not leak backwards onto them
    assert rich["200108"]["category"] == "Open Ended Schemes(Equity Scheme - Value Fund)"
    assert rich["200108"]["fund_house"] == "Tata Equity Long Term Mutual Fund"
    assert rich["200101"]["date"] == "26-Aug-2026"


def test_parse_navall_rich_passes_blank_plan_option_through_without_guessing():
    """~41% of live rows have blank Plan/Option.
    The parser reports the blank; inferring Direct/Growth is the caller's decision."""
    rich = an.parse_navall_rich(SAMPLE_8COL)
    assert rich["200108"]["plan"] == "" and rich["200108"]["option"] == ""
    assert rich["200108"]["name"] == "Tata Equity Long Term Value Fund"
    assert set(an.parse_navall_rich(SAMPLE_8COL)) == set(an.parse_navall(SAMPLE_8COL))
