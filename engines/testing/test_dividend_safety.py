"""
TEST — dividend safety score + cut radar.

Drives the PURE scorer + pure history/cyclicality/payout helpers OFFLINE (no network)
so the honesty + scoring contract is guarded:
  * score always int in [0,100]; label matches the band (>=70 SAFE / 45-69 MODERATE / <45 DANGER).
  * payout >100% -> DANGER-leaning + cut radar flagged (Rule #1 capital-preservation).
  * FCF negative / EPS declining / recent cut each independently trip the cut radar.
  * missing financials -> factor 'unknown', DROPPED from the weighted avg (never 0-filled,
    never fabricated — Rule #1/#66); confidence_pct reflects how much real data backed it.
  * promoter pledge is ALWAYS 'unknown (no source)' and weight 0 (the data gap is surfaced honestly).
  * no-dividend stock -> NO_DIVIDEND (not DANGER) via the network shell's basis check.
  * cyclical (metals/OMC) vs defensive (FMCG/IT) classification from sector/industry.
  * rising vs falling dividend (5y CAGR) moves the history sub-score the right way.
  * cut detection ignores interim/special-dividend TIMING noise (<15% wobble).
  * build()'s _meta is artifact_type='derived' + canonical_source (Rule #67); no canonical
    KPI leaked under a real field name.

Pytest-compatible + standalone runner (matches engines/testing/ convention).
"""
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from datetime import date

from engines.analysis import dividend_safety as E


# ----------------------------------------------------------------- offline yfinance .dividends stub
class _FakeIndex:
    """Minimal stand-in for a pandas DatetimeIndex: exposes .tz (None) so the engine's
    tz-strip branch is a no-op offline."""
    tz = None


class _FakeDivs:
    """Faithful stand-in for yfinance Ticker.dividends — just enough surface for the engine's
    _fetch_dividend_history: len(), .index.tz, and .items() yielding (date-like, value).
    rows = [(date, dps), ...]. Index items expose .date() (real date objects do)."""
    def __init__(self, rows):
        self._rows = list(rows)
        self.index = _FakeIndex()

    def __len__(self):
        return len(self._rows)

    def items(self):
        return iter(self._rows)


# ----------------------------------------------------------------- pure scorer: bands + bounds
def test_score_in_bounds_and_label_matches_band():
    """Across a spread of synthetic inputs, score is always an int in [0,100] and the
    label always matches its band (>=70 SAFE / 45-69 MODERATE / <45 DANGER)."""
    cases = [
        dict(payout_ratio=0.2, fcf_positive=True, eps_trend="GROWING",
             interest_coverage=40, debt_change_pct=1, cash_ok=True,
             years_paid=12, cut_in_last_2y=False, div_cagr_pct=15, cyclical="DEFENSIVE"),
        dict(payout_ratio=0.65, fcf_positive=True, eps_trend="FLAT",
             interest_coverage=8, cash_ok=True, years_paid=6,
             cut_in_last_2y=False, div_cagr_pct=3, cyclical="NEUTRAL"),
        dict(payout_ratio=1.5, fcf_positive=False, eps_trend="DECLINING",
             interest_coverage=0.8, debt_change_pct=200, cash_ok=False,
             years_paid=2, cut_in_last_2y=True, div_cagr_pct=-20, cyclical="CYCLICAL"),
        dict(payout_ratio=0.95, fcf_positive=False, eps_trend="FLAT",
             years_paid=4, cyclical="CYCLICAL"),
    ]
    for c in cases:
        r = E.score_safety(**c)
        s = r["score"]
        assert isinstance(s, int) and 0 <= s <= 100, (c, s)
        band = "SAFE" if s >= E.SAFE_MIN else ("MODERATE" if s >= E.MODERATE_MIN else "DANGER")
        assert r["label"] == band, (s, r["label"], band)


def test_safe_stock_scores_high_no_radar():
    r = E.score_safety(payout_ratio=0.36, fcf_positive=True, eps_trend="GROWING",
                       interest_coverage=35.5, debt_change_pct=2, cash_ok=True,
                       years_paid=10, cut_in_last_2y=False, div_cagr_pct=14.2,
                       cyclical="DEFENSIVE")
    assert r["label"] == "SAFE" and r["score"] >= 70
    assert r["cut_radar"]["flag"] is False and r["cut_radar"]["level"] == "none"
    assert r["confidence_pct"] == 100  # all 7 scorable factors present


def test_payout_over_100_pct_danger_and_radar():
    """payout >100% (paying more than it earns) -> DANGER label + payout sub-score in the
    DANGER band + cut radar flagged. This is the contract's #1 capital-preservation guarantee
    ("payout>100% -> DANGER"): a stock paying out more than it earns ALWAYS lands the headline
    LABEL in DANGER, trips the radar, and flags the payout factor 'danger' (regardless of the
    other factors)."""
    r = E.score_safety(payout_ratio=1.4, fcf_positive=True, eps_trend="FLAT",
                       interest_coverage=10, cash_ok=True, years_paid=8,
                       cut_in_last_2y=False, div_cagr_pct=2, cyclical="NEUTRAL")
    assert r["label"] == "DANGER"
    assert r["factors"]["payout_ratio"]["status"] == "danger"
    assert r["cut_radar"]["flag"] is True
    assert any("payout" in x for x in r["cut_radar"]["reasons"])


def test_payout_over_100_with_weak_fundamentals_yields_danger_label():
    """The realistic distress case the contract targets: payout >100% TOGETHER with the
    other durability signals weak (FCF negative, EPS declining, debt-stressed, recent cut)
    -> overall LABEL is DANGER (score <45) and the cut radar is 'elevated'. This is what a
    dividend-FIRE investor must be warned away from holding."""
    r = E.score_safety(payout_ratio=1.5, fcf_positive=False, eps_trend="DECLINING",
                       interest_coverage=0.8, debt_change_pct=200, cash_ok=False,
                       years_paid=2, cut_in_last_2y=True, div_cagr_pct=-20, cyclical="CYCLICAL")
    assert r["label"] == "DANGER" and r["score"] < E.MODERATE_MIN
    assert r["cut_radar"]["flag"] is True and r["cut_radar"]["level"] == "elevated"
    # all four radar conditions present -> at least the payout + fcf + eps + cut reasons
    assert len(r["cut_radar"]["reasons"]) >= 4


def test_payout_over_100_isolated_caps_to_danger():
    """CONTRACT GUARANTEE ("payout>100% -> DANGER"): a stock whose ONLY problem is a >100%
    payout — every OTHER factor excellent (FCF+, EPS growing, 40x interest coverage, 12y rising
    dividend) — STILL lands in the DANGER band. A company paying out MORE than it earns cannot
    fund its dividend from earnings; that is an unconditional capital-preservation flag, and the
    plain weighted average must NOT let a pristine balance sheet mask it. The engine therefore
    CAPS the safety score into the DANGER band, so:
      * label == DANGER (the human-facing verdict honours the contract), AND
      * score stays a coherent int in the DANGER band (score/label invariant preserved), AND
      * the cut RADAR fires on the payout condition (early-warning never silenced), AND
      * nothing is fabricated — payout >100% is a real, source-tagged signal."""
    r = E.score_safety(payout_ratio=1.4, fcf_positive=True, eps_trend="GROWING",
                       interest_coverage=40, debt_change_pct=1, cash_ok=True,
                       years_paid=12, cut_in_last_2y=False, div_cagr_pct=15,
                       cyclical="DEFENSIVE")
    assert r["factors"]["payout_ratio"]["status"] == "danger"   # factor flags regardless
    assert r["cut_radar"]["flag"] is True                       # radar NEVER silenced
    assert any("payout" in x for x in r["cut_radar"]["reasons"])
    # contract: payout >100% -> DANGER label, with score capped coherently into the band
    assert r["label"] == "DANGER"
    assert isinstance(r["score"], int) and r["score"] < E.MODERATE_MIN


def test_cut_radar_levels():
    """0 triggers -> none/False; exactly 1 -> watch; 2+ -> elevated."""
    none = E.score_safety(payout_ratio=0.4, fcf_positive=True, eps_trend="GROWING",
                          years_paid=10, cyclical="DEFENSIVE")
    assert none["cut_radar"]["level"] == "none" and none["cut_radar"]["flag"] is False
    watch = E.score_safety(payout_ratio=0.4, fcf_positive=True, eps_trend="DECLINING",
                           years_paid=10, cyclical="DEFENSIVE")
    assert watch["cut_radar"]["level"] == "watch" and len(watch["cut_radar"]["reasons"]) == 1
    elevated = E.score_safety(payout_ratio=1.2, fcf_positive=False, eps_trend="DECLINING",
                              years_paid=3, cut_in_last_2y=True, cyclical="CYCLICAL")
    assert elevated["cut_radar"]["level"] == "elevated"
    assert len(elevated["cut_radar"]["reasons"]) >= 2


def test_each_radar_trigger_independent():
    fcf = E.score_safety(payout_ratio=0.5, fcf_positive=False, eps_trend="GROWING",
                         years_paid=8, cyclical="NEUTRAL")
    assert fcf["cut_radar"]["flag"] and any("FCF" in r for r in fcf["cut_radar"]["reasons"])
    eps = E.score_safety(payout_ratio=0.5, fcf_positive=True, eps_trend="DECLINING",
                         years_paid=8, cyclical="NEUTRAL")
    assert eps["cut_radar"]["flag"] and any("profit falling" in r for r in eps["cut_radar"]["reasons"])
    cut = E.score_safety(payout_ratio=0.5, fcf_positive=True, eps_trend="GROWING",
                         years_paid=8, cut_in_last_2y=True, cyclical="NEUTRAL")
    assert cut["cut_radar"]["flag"] and any("CUT" in r or "cut" in r for r in cut["cut_radar"]["reasons"])


# ----------------------------------------------------------------- missing-data honesty
def test_missing_factors_dropped_not_fabricated():
    """A factor with no data is status='unknown' and DROPPED from the weighted average
    (never 0-filled). With only payout+history+cyclicality present the score is still a
    valid int in [0,100] and confidence_pct is reduced (not 100)."""
    r = E.score_safety(payout_ratio=0.5, years_paid=6, div_cagr_pct=5, cyclical="NEUTRAL")
    assert isinstance(r["score"], int) and 0 <= r["score"] <= 100
    assert r["factors"]["fcf_coverage"]["status"] == "unknown"
    assert r["factors"]["eps_trend"]["status"] == "unknown"
    assert r["factors"]["debt"]["status"] == "unknown"
    assert r["factors"]["cash"]["status"] == "unknown"
    assert r["confidence_pct"] < 100          # missing data lowers confidence honestly
    # an unknown factor must NOT carry a fabricated sub-score
    assert "score" not in r["factors"]["fcf_coverage"]


def test_pledge_always_unknown_weight_zero():
    """Promoter pledge is ALWAYS unknown, value None, source NONE — and contributes nothing
    to the score (data gap surfaced honestly, never fabricated — Rule #1/#66)."""
    a = E.score_safety(payout_ratio=0.4, fcf_positive=True, eps_trend="GROWING",
                       interest_coverage=20, cash_ok=True, years_paid=10,
                       div_cagr_pct=10, cyclical="DEFENSIVE")
    p = a["factors"]["promoter_pledge"]
    assert p["status"] == "unknown" and p["value"] is None
    assert "NONE" in p["source"] and "Screener" in p["note"]
    # passing a pledge_pct must NOT move the score (weight 0)
    b = E.score_safety(payout_ratio=0.4, fcf_positive=True, eps_trend="GROWING",
                       interest_coverage=20, cash_ok=True, years_paid=10,
                       div_cagr_pct=10, cyclical="DEFENSIVE", pledge_pct=55)
    assert a["score"] == b["score"]
    # confidence is NOT capped by the always-unknown pledge
    assert a["confidence_pct"] == 100


def test_no_available_weight_yields_none_score():
    """Guard: if literally no scorable factor has data (and no cyclical signal), the pure
    scorer returns score=None / UNKNOWN without dividing by zero."""
    r = E.score_safety(cyclical=None) if False else None
    # cyclical defaults to a NEUTRAL signal, so to truly exercise the divide-by-zero guard
    # we monkey the weights to make cyclicality weightless for this call only.
    saved = E.WEIGHTS.copy()
    try:
        for k in E.WEIGHTS:
            E.WEIGHTS[k] = 0
        r = E.score_safety(payout_ratio=0.5, cyclical="NEUTRAL")
    finally:
        E.WEIGHTS.clear()
        E.WEIGHTS.update(saved)
    assert r["score"] is None and r["label"] == "UNKNOWN"


# ----------------------------------------------------------------- rising vs falling dividend
def test_rising_dividend_scores_higher_than_falling():
    """Same years_paid: a GROWING (positive CAGR) dividend must score >= a FALLING one
    (a rising dividend is safer than a flat/falling one, per the contract)."""
    common = dict(payout_ratio=0.5, fcf_positive=True, eps_trend="FLAT",
                  interest_coverage=10, cash_ok=True, years_paid=8, cyclical="NEUTRAL")
    rising = E.score_safety(div_cagr_pct=15, **common)
    falling = E.score_safety(div_cagr_pct=-15, **common)
    assert rising["score"] > falling["score"]
    assert rising["factors"]["dividend_history"]["score"] > falling["factors"]["dividend_history"]["score"]


def test_cyclical_flag_lowers_score_vs_defensive():
    """The cyclical flag must be reflected in the score: a CYCLICAL sector (metals/OMC)
    carries a lower cyclicality sub-score than a DEFENSIVE one (FMCG/utility), and — all
    else equal — drags the overall safety score down. (Cyclicality is never dropped: even
    an unknown sector resolves to a NEUTRAL signal in between the two.)"""
    common = dict(payout_ratio=0.5, fcf_positive=True, eps_trend="FLAT",
                  interest_coverage=10, cash_ok=True, years_paid=8, div_cagr_pct=3)
    defensive = E.score_safety(cyclical="DEFENSIVE", **common)
    neutral = E.score_safety(cyclical="NEUTRAL", **common)
    cyclical = E.score_safety(cyclical="CYCLICAL", **common)
    # sub-score ordering: DEFENSIVE > NEUTRAL > CYCLICAL
    assert (defensive["factors"]["cyclicality"]["score"]
            > neutral["factors"]["cyclicality"]["score"]
            > cyclical["factors"]["cyclicality"]["score"])
    assert cyclical["factors"]["cyclicality"]["value"] == "CYCLICAL"
    assert cyclical["factors"]["cyclicality"]["status"] == "weak"
    # cyclical drags the overall score below defensive
    assert defensive["score"] > cyclical["score"]


def test_recent_cut_caps_history_subscore():
    base = dict(payout_ratio=0.5, fcf_positive=True, eps_trend="GROWING",
                interest_coverage=10, cash_ok=True, years_paid=12, div_cagr_pct=10,
                cyclical="DEFENSIVE")
    no_cut = E.score_safety(cut_in_last_2y=False, **base)
    with_cut = E.score_safety(cut_in_last_2y=True, **base)
    assert with_cut["factors"]["dividend_history"]["score"] <= E.CUT_HISTORY_CAP
    assert with_cut["score"] < no_cut["score"]
    assert with_cut["cut_radar"]["flag"] is True


# ----------------------------------------------------------------- pure helpers
def test_payout_ratio_pure():
    assert E.payout_ratio(19.6, 50.0) == 0.39
    assert E.payout_ratio(60, 40) == 1.5
    # EPS<=0 -> unusable (can't form a clean ratio)
    assert E.payout_ratio(10, 0) is None
    assert E.payout_ratio(10, -5) is None
    assert E.payout_ratio(None, 50) is None


def test_cyclicality_classification():
    # cyclical sectors
    assert E.classify_cyclicality("Basic Materials", "Steel") == "CYCLICAL"
    assert E.classify_cyclicality("Energy", "Oil & Gas Refining & Marketing") == "CYCLICAL"
    assert E.classify_cyclicality("Consumer Cyclical", "Auto Manufacturers") == "CYCLICAL"
    # defensive sectors
    assert E.classify_cyclicality("Consumer Defensive", "Household & Personal Products") == "DEFENSIVE"
    assert E.classify_cyclicality("Healthcare", "Drug Manufacturers") == "DEFENSIVE"
    # unknown sector -> NEUTRAL (never dropped — every stock has some signal)
    assert E.classify_cyclicality("", "") == "NEUTRAL"
    assert E.classify_cyclicality(None, None) == "NEUTRAL"


def test_dividend_history_stats_pure():
    """years_paid, a CONFIRMED material cut, and a 5y CAGR derived from annual DPS."""
    today = date(2026, 6, 24)
    # rising dividend, no cut: 2021..2025 growing
    hist = [(date(y, 8, 1), v) for y, v in
            [(2021, 8.0), (2022, 9.0), (2023, 10.0), (2024, 11.0), (2025, 12.0)]]
    s = E.dividend_history_stats(hist, today=today)
    assert s["years_paid"] == 5
    assert s["cut_in_last_2y"] is False
    assert s["cagr_5y_pct"] is not None and s["cagr_5y_pct"] > 0

    # material cut in last full year (2024 -> 2025 down 30%)
    cut_hist = [(date(y, 8, 1), v) for y, v in
                [(2022, 10.0), (2023, 11.0), (2024, 12.0), (2025, 8.4)]]
    sc = E.dividend_history_stats(cut_hist, today=today)
    assert sc["cut_in_last_2y"] is True

    # timing noise (-2%) is NOT a cut (Rule #1 — don't cry cut on a wobble)
    noise = [(date(y, 8, 1), v) for y, v in
             [(2023, 12.5), (2024, 12.5), (2025, 12.25)]]
    sn = E.dividend_history_stats(noise, today=today)
    assert sn["cut_in_last_2y"] is False

    # empty -> all None (never fabricated)
    empty = E.dividend_history_stats([], today=today)
    assert empty == {"years_paid": None, "cut_in_last_2y": None, "cagr_5y_pct": None}


def test_missing_history_does_not_trip_radar():
    """A stock with NO usable dividend history (cut_in_last_2y=None) must NOT trip the cut
    radar on the cut condition — only a CONFIRMED cut does (missing != cut, Rule #1)."""
    r = E.score_safety(payout_ratio=0.5, fcf_positive=True, eps_trend="GROWING",
                       cut_in_last_2y=None, cyclical="NEUTRAL")
    # no triggers -> no flag
    assert r["cut_radar"]["flag"] is False


# ----------------------------------------------------------------- network shell (no-dividend)
def test_no_dividend_holding_is_no_dividend_not_danger(monkeypatch=None):
    """A non-dividend holding (annual basis 0) -> label NO_DIVIDEND, score None — NOT DANGER.
    Driven through analyze_symbol with a stubbed yfinance so it stays offline + deterministic."""
    import types

    class _FakeTicker:
        def __init__(self, *a, **k):
            self.info = {"trailingEps": 30, "sector": "Technology", "totalCash": 1e9}
            self.dividends = None
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = _FakeTicker
    sys.modules["yfinance"] = fake
    try:
        # roadmap basis says it pays no dividend
        r = E.analyze_symbol("NAUKRI", eq_raw={}, roadmap={"div_per_share": 0.0,
                             "annual_dividend": 0.0, "div_source": "no dividend data"})
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    assert r["label"] == "NO_DIVIDEND"
    assert r["score"] is None
    assert r["cut_radar"]["flag"] is False
    # pledge factor still present + honest
    assert r["factors"]["promoter_pledge"]["status"] == "unknown"


def test_analyze_symbol_healthy_stock_is_safe(monkeypatch=None):
    """Full network-shell path: a healthy defensive payer (low payout, FCF positive, EPS
    growing, comfortable debt, long rising dividend history, cash buffer) -> label SAFE,
    score >=70, NO cut radar. The cyclical factor reflects the DEFENSIVE sector, and pledge
    stays honestly unknown."""
    import types
    from datetime import date

    class _FakeTicker:
        def __init__(self, *a, **k):
            self.info = {"trailingEps": 50.0, "sector": "Consumer Defensive",
                         "industry": "Beverages - Non-Alcoholic", "totalCash": 5e9}
            # 10 years of a rising dividend, no cut
            self.dividends = _FakeDivs([(date(y, 8, 1), 8.0 + (y - 2016)) for y in range(2016, 2026)])
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = _FakeTicker
    sys.modules["yfinance"] = fake
    try:
        r = E.analyze_symbol("HEALTHYCO",
                             eq_raw={"fcf_positive": True, "earnings_trend": "GROWING",
                                     "interest_coverage": 35.0, "debt_change_pct": 2.0},
                             roadmap={"div_per_share": 10.0, "annual_dividend": 50.0,
                                      "div_source": "yfinance TTM (actual paid)"})
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    assert r["label"] == "SAFE" and r["score"] >= 70
    assert r["cut_radar"]["flag"] is False and r["cut_radar"]["level"] == "none"
    assert r["factors"]["cyclicality"]["value"] == "DEFENSIVE"
    assert r["factors"]["payout_ratio"]["status"] == "good"   # 10/50 = 20%
    assert r["factors"]["promoter_pledge"]["status"] == "unknown"
    assert r["confidence_pct"] == 100   # every scorable factor had data


def test_analyze_symbol_missing_financials_unknown_not_fabricated(monkeypatch=None):
    """Full network-shell path: when earnings_quality has NO row for the symbol (eq_raw={}),
    the reused accounting factors (fcf/eps/debt) must be 'unknown' and DROPPED — never
    fabricated with a fake sub-score. The payout/cyclicality/history factors that DO have
    data still produce a valid bounded score, and confidence_pct drops below 100 honestly."""
    import types

    class _FakeTicker:
        def __init__(self, *a, **k):
            self.info = {"trailingEps": 40.0, "sector": "Consumer Defensive",
                         "industry": "Household Products", "totalCash": 3e9}
            self.dividends = None   # no history either
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = _FakeTicker
    sys.modules["yfinance"] = fake
    try:
        r = E.analyze_symbol("NOEQ", eq_raw={},   # <- missing financials
                             roadmap={"div_per_share": 8.0, "annual_dividend": 40.0,
                                      "div_source": "yfinance TTM (actual paid)"})
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    # the three reused-accounting factors are unknown + carry NO fabricated sub-score
    for k in ("fcf_coverage", "eps_trend", "debt"):
        assert r["factors"][k]["status"] == "unknown", k
        assert "score" not in r["factors"][k], k
    # but a real score still comes out of the factors that DID have data
    assert isinstance(r["score"], int) and 0 <= r["score"] <= 100
    assert r["confidence_pct"] < 100   # missing data lowers confidence, honestly
    # pledge remains the always-unknown data gap
    assert r["factors"]["promoter_pledge"]["value"] is None


def test_analyze_symbol_cyclical_sector_flagged(monkeypatch=None):
    """Full network-shell path: a metals/OMC holding is classified CYCLICAL from its
    yfinance sector/industry and the cyclicality factor is source-tagged."""
    import types

    class _FakeTicker:
        def __init__(self, *a, **k):
            self.info = {"trailingEps": 25.0, "sector": "Basic Materials",
                         "industry": "Steel", "totalCash": 1e9}
            self.dividends = None
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = _FakeTicker
    sys.modules["yfinance"] = fake
    try:
        r = E.analyze_symbol("STEELCO",
                             eq_raw={"fcf_positive": True, "earnings_trend": "FLAT"},
                             roadmap={"div_per_share": 4.0, "annual_dividend": 20.0,
                                      "div_source": "yfinance TTM (actual paid)"})
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    assert r["factors"]["cyclicality"]["value"] == "CYCLICAL"
    assert "sector" in r["factors"]["cyclicality"]["source"]


def test_analyze_symbol_missing_eps_payout_unknown(monkeypatch=None):
    """EPS missing/<=0 -> payout factor 'unknown' (not a garbage ratio), dropped from score."""
    import types

    class _FakeTicker:
        def __init__(self, *a, **k):
            self.info = {"trailingEps": 0, "sector": "Utilities", "totalCash": 5e8}
            self.dividends = None
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = _FakeTicker
    sys.modules["yfinance"] = fake
    try:
        r = E.analyze_symbol("POWERGRID", eq_raw={"fcf_positive": True, "earnings_trend": "FLAT",
                             "interest_coverage": 3.1, "debt_change_pct": 15.2},
                             roadmap={"div_per_share": 9.0, "annual_dividend": 45.0,
                                      "div_source": "yfinance TTM (actual paid)"})
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    assert r["factors"]["payout_ratio"]["status"] == "unknown"
    assert "EPS" in r["factors"]["payout_ratio"]["note"]
    # the rest still scores
    assert isinstance(r["score"], int) and 0 <= r["score"] <= 100
    assert r["annual_dividend_basis"] == 45.0


# ----------------------------------------------------------------- build() contract (offline-stubbed)
def test_build_meta_and_no_kpi_leak(monkeypatch=None):
    """build() end-to-end with a stubbed network so it runs offline + fast. Asserts the
    Rule #67 contract: _meta artifact_type='derived' + canonical_source, no canonical KPI
    leaked under a real field name, rows ordered actionable-first."""
    import types

    class _FakeTicker:
        def __init__(self, sym, *a, **k):
            self.info = {"trailingEps": 30, "sector": "Energy",
                         "industry": "Oil & Gas", "totalCash": 1e10}
            self.dividends = None
    saved = sys.modules.get("yfinance")
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda s, *a, **k: _FakeTicker(s)
    sys.modules["yfinance"] = fake
    try:
        data = E.build(symbols=["RECLTD", "NAUKRI"], write=False)
    finally:
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]
    meta = data["_meta"]
    assert meta["artifact_type"] == "derived"
    assert meta["generated_by"].endswith("dividend_safety.py")
    assert "dividend_roadmap.json" in meta["canonical_source"]
    # the full Rule #67 _meta stamp is present (not just artifact_type)
    for k in ("artifact_type", "generated_by", "schema_version", "last_verified", "canonical_source"):
        assert k in meta, k
    # Rule #67: never expose a canonical KPI under its real field name
    assert "monthly_dividend" not in data and "annual_dividend" not in data
    assert "rows" in data and data["count"] == 2
    # honesty strings present (Rule #65 + pledge gap)
    assert "NOT A PRICE FORECAST" in data["honesty"]["label"]
    assert "Rule #65" in data["honesty"]["note_en"]
    assert "pledge" in data["honesty"]["pledge_note_en"].lower()


def test_build_empty_holdings_no_crash():
    """No holdings -> count 0, empty rows + danger/cut_radar lists, honest _meta — no crash."""
    data = E.build(symbols=[], write=False)
    assert data["count"] == 0
    assert data["rows"] == []
    assert data["danger"] == [] and data["cut_radar"] == []
    assert data["_meta"]["artifact_type"] == "derived"


def _run():
    n = p = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn()
                p += 1
                print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}")
    print(f"\n{p}/{n} passed")
    return p == n


if __name__ == "__main__":
    sys.exit(0 if _run() else 1)
