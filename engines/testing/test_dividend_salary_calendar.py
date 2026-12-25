"""
TEST — dividend salary calendar (12-month expected-income view).

Drives the PURE assembler offline (no network) so the honesty + reconciliation
contract is guarded:
  * Sigma(months[].amount) reconciles with the canonical annual basis (Rule #67).
  * months always == 12 in Jan..Dec order.
  * no-dividend holdings contribute Rs 0 and land in data_gaps (never invented, Rule #1).
  * amount-known-but-no-pay-month is spread evenly + flagged (still reconciles).
  * annual payer concentrates in its one historical month; light months are detected.
  * smoothing is a pure pattern-match for light months (informational, Rule #57).
  * _meta declares artifact_type='derived' + canonical_source (Rule #67).
  * all-zero / empty holdings: no divide-by-zero, honest empty state.

Pytest-compatible + standalone runner (matches engines/testing/ convention).
"""
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from datetime import date

from engines.scanning import dividend_salary_calendar as E


# ----------------------------------------------------------------- fixtures
def _sample_per_stock():
    return [
        # annual payer (RECLTD): all div lands in its one historical month
        {"symbol": "RECLTD", "shares": 20, "div_per_share": 19.6,
         "annual_dividend": 392.0, "div_source": "yfinance TTM (actual paid)"},
        # semi-annual payer (HINDALCO): split across two months
        {"symbol": "HINDALCO", "shares": 50, "div_per_share": 4.0,
         "annual_dividend": 200.0, "div_source": "yfinance TTM (actual paid)"},
        # amount known but NO pay-month history -> spread evenly + flag
        {"symbol": "MARICO", "shares": 6, "div_per_share": 1.5,
         "annual_dividend": 9.0, "div_source": "yfinance TTM (actual paid)"},
        # no dividend data -> Rs 0, data_gap
        {"symbol": "NAUKRI", "shares": 3, "div_per_share": 0.0,
         "annual_dividend": 0.0, "div_source": "no dividend data"},
    ]


def _sample_pay_months():
    return {
        "RECLTD": {8: 1.0},                 # annual: Aug
        "HINDALCO": {6: 0.5, 12: 0.5},     # semi-annual: Jun + Dec
        "MARICO": {},                          # no history
        # NAUKRI intentionally absent
    }


def _build_sample(today=date(2026, 6, 23)):
    return E.assemble(_sample_per_stock(), _sample_pay_months(), today=today)


# ----------------------------------------------------------------- tests
def test_month_distribution_pure():
    # annual payer (all dates in one month) -> {that_month: 1.0}
    d = E.month_distribution([date(2024, 8, 12), date(2025, 8, 10)])
    assert d == {8: 1.0}
    # semi-annual Jun/Dec across years -> normalized 0.5/0.5
    d2 = E.month_distribution([date(2024, 6, 1), date(2024, 12, 1),
                               date(2025, 6, 1), date(2025, 12, 1)])
    assert d2 == {6: 0.5, 12: 0.5}
    # empty -> {}
    assert E.month_distribution([]) == {}
    assert E.month_distribution(None) == {}


def test_month_distribution_weights_sum_to_one():
    d = E.month_distribution([date(2024, 3, 1), date(2024, 3, 5), date(2025, 5, 1)])
    assert abs(sum(d.values()) - 1.0) < 1e-9
    assert round(d[3], 3) == 0.667 and round(d[5], 3) == 0.333


def test_exactly_twelve_months_in_order():
    data = _build_sample()
    assert len(data["months"]) == 12
    assert [m["month"] for m in data["months"]] == E.MONTH_NAMES
    assert [m["month_num"] for m in data["months"]] == list(range(1, 13))


def test_reconciles_with_canonical_annual():
    """annual_expected (full-precision month sum) must equal the canonical annual
    basis to the paise (Rule #67) — this is the authoritative reconciliation that
    the annual_reconciles flag asserts. (The per-month DISPLAY amounts are rounded
    for the UI and may drift a few paise from the total — by design.)"""
    data = _build_sample()
    canonical = round(sum(s["annual_dividend"] for s in _sample_per_stock()), 2)
    assert abs(data["annual_expected"] - canonical) < 0.01, (data["annual_expected"], canonical)
    assert data["annual_reconciles"] is True
    # the rounded per-month displays still sum back to within a paise/holding of total
    month_sum = round(sum(m["amount"] for m in data["months"]), 2)
    assert abs(month_sum - canonical) < 0.50, (month_sum, canonical)


def test_annual_payer_concentrates_in_one_month():
    data = _build_sample()
    by_month = {m["month_num"]: m["amount"] for m in data["months"]}
    # RECLTD 392.0 all in Aug (8); plus MARICO even-spread share (9.0/12 = 0.75)
    assert by_month[8] >= 392.0
    # contributors of Aug include RECLTD
    aug = next(m for m in data["months"] if m["month_num"] == 8)
    assert any(c["symbol"] == "RECLTD" and abs(c["amount"] - 392.0) < 0.01
               for c in aug["contributors"])


def test_semiannual_split_across_two_months():
    data = _build_sample()
    jun = next(m for m in data["months"] if m["month_num"] == 6)
    dec = next(m for m in data["months"] if m["month_num"] == 12)
    # HINDALCO 200 -> 100 Jun + 100 Dec
    assert any(c["symbol"] == "HINDALCO" and abs(c["amount"] - 100.0) < 0.01
               for c in jun["contributors"])
    assert any(c["symbol"] == "HINDALCO" and abs(c["amount"] - 100.0) < 0.01
               for c in dec["contributors"])


def test_no_dividend_holding_is_zero_and_flagged():
    """NAUKRI (no dividend) contributes Rs 0 everywhere + is in data_gaps (Rule #1)."""
    data = _build_sample()
    for m in data["months"]:
        assert all(c["symbol"] != "NAUKRI" for c in m["contributors"])
    assert any("NAUKRI" in g for g in data["data_gaps"])
    assert data["data_quality"]["no_dividend_data"] == 1


def test_amount_known_no_paymonth_spread_evenly_and_flagged():
    """MARICO has a TTM amount but no pay-month history -> spread evenly + flagged,
    so the annual still reconciles and nothing is silently dropped."""
    data = _build_sample()
    vbl_total = 0.0
    flagged = False
    for m in data["months"]:
        for c in m["contributors"]:
            if c["symbol"] == "MARICO":
                vbl_total += c["amount"]
                if c["low_confidence"]:
                    flagged = True
                assert "spread evenly" in c["pay_month_source"]
    # spread across 12 months; rounding each 0.75 piece for DISPLAY can drift up
    # to ~0.005 x 12 = 0.06, so allow a small band (full-precision total is exact).
    assert abs(vbl_total - 9.0) < 0.15      # spread across 12, rounding-tolerant
    assert flagged
    assert data["data_quality"]["no_pay_month_history"] == 1
    assert any("MARICO" in g for g in data["data_gaps"])


def test_light_months_detected_and_no_divide_by_zero():
    data = _build_sample()
    # months with (near) zero income must be flagged light
    assert isinstance(data["light_months"], list)
    for m in data["months"]:
        assert "is_light" in m and "is_zero" in m and "pct_of_avg" in m
    # a month with essentially nothing should be light
    light_set = set(data["light_months"])
    assert any(mn in light_set for mn in range(1, 13))


def test_smoothing_only_for_light_months_informational():
    """Smoothing surfaces ONLY candidates that pay in a light month; carries the
    informational disclaimer and NO buy/qty/price fields (Rule #57)."""
    data = _build_sample()
    light = set(data["light_months"])
    # NTPC pays in a couple of light months (whatever they resolved to), pick one
    target_light = next(iter(light)) if light else 1
    candidates = [{"symbol": "NTPC", "pay_months": {target_light: 1.0}, "in_portfolio": False}]
    sug = E._smoothing_suggestions(candidates, data["light_months"])
    assert sug and sug[0]["symbol"] == "NTPC"
    assert target_light in sug[0]["pays_in_light_months"]
    # informational only — no buy/qty/price field leaked
    for k in ("qty", "price", "entry", "stop", "target_price", "buy"):
        assert k not in sug[0]
    # a candidate that pays ONLY in a non-light (heavy) month is NOT suggested
    heavy = next((mn for mn in range(1, 13) if mn not in light), None)
    if heavy is not None:
        none = E._smoothing_suggestions(
            [{"symbol": "ZZ", "pay_months": {heavy: 1.0}, "in_portfolio": False}],
            data["light_months"])
        assert none == []


def test_empty_holdings_honest_zero_state():
    """No holdings -> all months Rs 0, no divide-by-zero, reconciles trivially."""
    data = E.assemble([], {}, today=date(2026, 6, 23))
    assert len(data["months"]) == 12
    assert data["annual_expected"] == 0.0
    assert data["avg_month"] == 0.0
    assert all(m["amount"] == 0.0 and m["is_zero"] and m["is_light"] for m in data["months"])
    assert data["annual_reconciles"] is True   # 0 == 0


def test_scheduled_ex_date_cross_source_annotation():
    """A holdings_calendar ex-date in the current/next month annotates the contributor
    (Rule #66 cross-source), without changing the rupee amount."""
    today = date(2026, 6, 23)   # current month Jun(6), next Jul(7)
    events = [{"type": "ex_dividend", "symbol": "HINDALCO", "date": "2026-06-28"}]
    data = E.assemble(_sample_per_stock(), _sample_pay_months(),
                      calendar_events=events, today=today)
    jun = next(m for m in data["months"] if m["month_num"] == 6)
    ts = next(c for c in jun["contributors"] if c["symbol"] == "HINDALCO")
    assert ts["scheduled_ex_date"] == "2026-06-28"
    # a month outside the cur/next window carries no scheduled date
    dec = next(m for m in data["months"] if m["month_num"] == 12)
    ts_dec = next(c for c in dec["contributors"] if c["symbol"] == "HINDALCO")
    assert ts_dec["scheduled_ex_date"] is None


def test_build_writes_meta_derived(tmp_path=None):
    """End-to-end build() stamps a Rule #67 _meta block (artifact_type='derived'
    + canonical_source). Runs WITHOUT network if the roadmap basis exists; otherwise
    still produces an honest artifact. We only assert the contract on _meta + shape."""
    data = E.build(write=False)
    assert data["_meta"]["artifact_type"] == "derived"
    assert "dividend_roadmap.json" in data["_meta"]["canonical_source"]
    # never exposes a canonical KPI under its real field name (Rule #67)
    assert "monthly_dividend" not in data and "annual_dividend" not in data
    assert "annual_expected" in data and "avg_month" in data
    assert len(data["months"]) == 12


# ----------------------------------------------------------------- edge cases
def test_once_a_year_payer_full_amount_in_single_month():
    """A pure annual payer must place its ENTIRE annual dividend in its one historical
    month and nowhere else; the per-stock month-sum == its annual basis (Rule #67)."""
    ps = [{"symbol": "RECLTD", "shares": 20, "div_per_share": 19.6,
           "annual_dividend": 392.0, "div_source": "yfinance TTM (actual paid)"}]
    data = E.assemble(ps, {"RECLTD": {8: 1.0}}, today=date(2026, 6, 23))
    aug = next(m for m in data["months"] if m["month_num"] == 8)
    assert any(c["symbol"] == "RECLTD" and abs(c["amount"] - 392.0) < 0.01
               for c in aug["contributors"])
    # appears in exactly one month
    months_with_recltd = [m["month_num"] for m in data["months"]
                          if any(c["symbol"] == "RECLTD" for c in m["contributors"])]
    assert months_with_recltd == [8]
    assert abs(data["annual_expected"] - 392.0) < 0.01
    assert data["annual_reconciles"] is True


def test_per_stock_month_sums_equal_per_stock_annual():
    """For EVERY holding, Sum over months of its contributor amounts must equal that
    stock's canonical annual dividend (nothing silently dropped/duplicated)."""
    data = _build_sample()
    expected = {s["symbol"]: s["annual_dividend"] for s in _sample_per_stock()
                if s["annual_dividend"] > 0}
    got = {}
    for m in data["months"]:
        for c in m["contributors"]:
            got[c["symbol"]] = got.get(c["symbol"], 0.0) + c["amount"]
    for sym, ann in expected.items():
        # rounded display amounts may drift a few paise from the exact annual
        assert abs(got.get(sym, 0.0) - ann) < 0.15, (sym, got.get(sym), ann)
    # NAUKRI (no dividend) must never appear as a contributor
    assert "NAUKRI" not in got


def test_missing_ex_month_spread_evenly_reconciles_exactly():
    """A holding with a real amount but a MISSING pay-month (empty dist) is spread
    evenly over 12 and flagged — the annual still reconciles, nothing dropped."""
    ps = [{"symbol": "MARICO", "shares": 6, "div_per_share": 1.5,
           "annual_dividend": 9.0, "div_source": "yfinance TTM (actual paid)"}]
    data = E.assemble(ps, {"MARICO": {}}, today=date(2026, 6, 23))
    # full-precision annual reconciles exactly
    assert abs(data["annual_expected"] - 9.0) < 0.01
    assert data["annual_reconciles"] is True
    # present in all 12 months, each flagged low_confidence + spread-evenly source
    appear = 0
    for m in data["months"]:
        for c in m["contributors"]:
            if c["symbol"] == "MARICO":
                appear += 1
                assert c["low_confidence"] is True
                assert "spread evenly" in c["pay_month_source"]
    assert appear == 12
    assert data["data_quality"]["no_pay_month_history"] == 1
    assert any("MARICO" in g for g in data["data_gaps"])


def test_data_source_missing_is_honest_zero_not_fabricated():
    """A holding with NO dividend data (annual 0) must contribute Rs 0 everywhere,
    appear in NO month, and be listed in data_gaps — never an invented amount (Rule #1)."""
    ps = [{"symbol": "NODATA", "shares": 5, "div_per_share": 0.0,
           "annual_dividend": 0.0, "div_source": "no dividend data"}]
    data = E.assemble(ps, {}, today=date(2026, 6, 23))
    assert data["annual_expected"] == 0.0
    assert all(c["symbol"] != "NODATA" for m in data["months"] for c in m["contributors"])
    assert any("NODATA" in g for g in data["data_gaps"])
    assert data["data_quality"]["no_dividend_data"] == 1
    assert data["data_quality"]["with_pay_month"] == 0


def test_all_light_months_when_income_is_evenly_thin():
    """An even-spread (all months equal) is NOT light (each == avg). But a portfolio
    whose income is a single small month makes the other 11 light — and all-zero income
    (no holdings) makes every month light without divide-by-zero."""
    # single small month -> 11 light + the 1 paying month not light
    ps = [{"symbol": "A", "shares": 1, "div_per_share": 10,
           "annual_dividend": 10.0, "div_source": "yf"}]
    data = E.assemble(ps, {"A": {6: 1.0}}, today=date(2026, 6, 23))
    assert 6 not in data["light_months"]
    assert sorted(data["light_months"]) == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12]
    # all-zero portfolio -> every month light, no crash
    z = E.assemble([], {}, today=date(2026, 6, 23))
    assert z["light_months"] == list(range(1, 13))
    assert z["avg_non_zero_month"] == 0.0


def test_even_spread_has_no_light_months():
    """When every month carries the identical amount, none is below 25% of avg, so
    light_months is empty (sanity check on the _classify_light threshold)."""
    ps = [{"symbol": "E", "shares": 1, "div_per_share": 12,
           "annual_dividend": 12.0, "div_source": "yf"}]
    data = E.assemble(ps, {"E": {}}, today=date(2026, 6, 23))
    assert data["light_months"] == []
    assert all(abs(m["amount"] - 1.0) < 0.01 for m in data["months"])


def test_malformed_weights_do_not_silently_drop_money():
    """If a stock's pay-month weights are malformed (don't sum to 1.0), the engine must
    NOT silently swallow the discrepancy — it flips annual_reconciles False and records a
    'reconciliation drift' gap (honest, Rule #67), rather than fabricating a clean total."""
    ps = [{"symbol": "M", "shares": 1, "div_per_share": 10,
           "annual_dividend": 100.0, "div_source": "yf"}]
    # weights sum to 1.5 -> 150 expected, canonical basis 100 -> drift must surface
    data = E.assemble(ps, {"M": {3: 0.5, 6: 0.5, 9: 0.5}}, today=date(2026, 6, 23))
    assert data["annual_reconciles"] is False
    assert any("reconciliation drift" in g for g in data["data_gaps"])


def test_garbage_shares_coerced_not_crashed():
    """Non-numeric shares must coerce to 0 (never raise); the rupee amount comes from
    annual_dividend (broker-confirmed basis) so it is unaffected."""
    ps = [{"symbol": "C", "shares": "bad", "div_per_share": 10,
           "annual_dividend": 12.0, "div_source": "yf"}]
    data = E.assemble(ps, {"C": {3: 1.0}}, today=date(2026, 6, 23))
    c = next(c for m in data["months"] for c in m["contributors"] if c["symbol"] == "C")
    assert c["shares"] == 0
    assert abs(c["amount"] - 12.0) < 0.01


def test_missing_div_source_labelled_unknown_not_blank():
    """A contributor with no div_source carries the honest literal 'unknown' (never an
    empty/None source) so the artifact is never silently sourceless (Rule #1/#66)."""
    ps = [{"symbol": "B", "shares": 1, "annual_dividend": 12.0}]   # no div_source
    data = E.assemble(ps, {"B": {3: 1.0}}, today=date(2026, 6, 23))
    c = next(c for m in data["months"] for c in m["contributors"] if c["symbol"] == "B")
    assert c["div_source"] == "unknown"


def test_data_quality_counts_partition_all_holdings():
    """with_pay_month + no_pay_month_history + no_dividend_data must exactly account for
    every holding (the three buckets partition the input, no holding lost or double-counted)."""
    data = _build_sample()
    dq = data["data_quality"]
    assert dq["with_pay_month"] + dq["no_pay_month_history"] + dq["no_dividend_data"] == dq["stocks"]
    assert dq["stocks"] == len(_sample_per_stock())
    # sample: RECLTD+HINDALCO have pay-months(2), MARICO amount-no-month(1), NAUKRI no-div(1)
    assert dq["with_pay_month"] == 2
    assert dq["no_pay_month_history"] == 1
    assert dq["no_dividend_data"] == 1


def test_meta_block_offline_via_stubbed_fetch(monkeypatch=None):
    """build() end-to-end WITHOUT network: stub the only network call (fetch_pay_months)
    so we exercise the real basis-load + _meta stamping deterministically and fast.
    Asserts artifact_type='derived', canonical_source points at the roadmap, no KPI leak."""
    orig = E.fetch_pay_months
    E.fetch_pay_months = lambda sym, lookback_years=E.PAY_MONTH_LOOKBACK_YEARS: {}
    try:
        data = E.build(write=False)
    finally:
        E.fetch_pay_months = orig
    assert data["_meta"]["artifact_type"] == "derived"
    assert data["_meta"]["generated_by"].endswith("dividend_salary_calendar.py")
    assert "dividend_roadmap.json" in data["_meta"]["canonical_source"]
    # Rule #67: never expose a canonical KPI under its real field name
    assert "monthly_dividend" not in data and "annual_dividend" not in data
    assert "annual_expected" in data and "avg_month" in data
    assert len(data["months"]) == 12
    assert data["annual_reconciles"] is True   # stubbed -> all spread-evenly, still reconciles


def test_assemble_does_not_stamp_meta():
    """The pure assembler must NOT stamp _meta (that is build()'s job). Keeps the
    canonical/derived contract owned by the orchestrator, not the pure core."""
    data = _build_sample()
    assert "_meta" not in data


def test_honesty_strings_present_and_not_buy_framed():
    """Every artifact must carry the Rule #65 'not a guarantee' + Rule #57 'not a buy'
    disclaimers verbatim, and the smoothing block must never imply a buy."""
    data = _build_sample()
    h = data["honesty"]
    assert "NOT A GUARANTEE" in h["label"]
    assert "not guaranteed" in h["note_en"]
    assert "Rule #57" in h["smoothing_note_en"] and "no signal to trade" in h["smoothing_note_en"]
    assert "NOT a recommendation to buy" in data["smoothing"]["disclaimer"]


def test_zero_weight_and_out_of_range_months_ignored():
    """Weights <=0 or month numbers outside 1..12 must be ignored (defensive), and a
    weight-0 month must not create a phantom Rs 0 contributor."""
    ps = [{"symbol": "Z", "shares": 1, "div_per_share": 10,
           "annual_dividend": 50.0, "div_source": "yf"}]
    # 0-weight Mar, out-of-range 13/0, real 50 in Jun
    data = E.assemble(ps, {"Z": {3: 0.0, 13: 1.0, 0: 1.0, 6: 1.0}}, today=date(2026, 6, 23))
    appearing = [m["month_num"] for m in data["months"]
                 if any(c["symbol"] == "Z" for c in m["contributors"])]
    assert appearing == [6]
    assert abs(data["annual_expected"] - 50.0) < 0.01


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
