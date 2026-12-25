"""
TEST FII/DII DIRECTION-AWARE LOGIC - Regression test for 12 Jun 2026 fix
Built: 12 Jun 2026

BUG PROVEN ON 10 Jun 2026 (outputs/cache/fii_dii_cache.json):
FII -4,566 Cr (heavy foreign selling) + DII +6,159 Cr = net +1,593
=> old logic labeled STRONG_BUYING (1.05x) while black_swan_predictor
treated the same FII selling as crash risk.

Run: python engines/testing/test_fii_dii_logic.py (from repo root)
Also pytest-compatible.
"""

import os
import sys

# Allow running from anywhere (repo root = two levels up)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engines.data.fii_dii_module import (
    classify_flow_sentiment, update_flow_history, compute_flow_trends,
    parse_nse_date, HISTORY_MAX_DAYS, TREND_DAYS)


def test_10jun_fii_selling_dii_absorbing():
    """The exact 10 Jun 2026 numbers must NOT be STRONG_BUYING anymore."""
    r = classify_flow_sentiment(-4566.03, 6159.48)
    assert r['sentiment'] == 'FII_SELLING_DII_ABSORBING', r
    assert r['signal_multiplier'] == 0.95, r
    assert r['sentiment'] != 'STRONG_BUYING'


def test_genuine_strong_buying():
    """Both FII and DII buying = real tailwind, unchanged behavior."""
    r = classify_flow_sentiment(2000, 1000)
    assert r['sentiment'] == 'STRONG_BUYING', r
    assert r['signal_multiplier'] == 1.05, r


def test_strong_buying_with_mild_fii_tolerance():
    """FII mildly negative (within -500 Cr tolerance) still STRONG_BUYING."""
    r = classify_flow_sentiment(-400, 2500)
    assert r['sentiment'] == 'STRONG_BUYING', r


def test_strong_buying_downgraded_to_positive():
    """FII -500 to -1500 Cr with strong net => downgrade to POSITIVE."""
    r = classify_flow_sentiment(-1000, 3000)
    assert r['sentiment'] == 'POSITIVE', r
    assert r['signal_multiplier'] == 1.05, r


def test_mild_positive_unchanged():
    r = classify_flow_sentiment(400, 400)
    assert r['sentiment'] == 'POSITIVE', r


def test_genuine_strong_selling():
    """Both selling = real headwind, unchanged behavior."""
    r = classify_flow_sentiment(-2000, -500)
    assert r['sentiment'] == 'STRONG_SELLING', r
    assert r['signal_multiplier'] == 0.85, r


def test_symmetric_dii_selling_fii_absorbing():
    """Mirror case: heavy FII buying absorbed by DII selling != strong sell."""
    r = classify_flow_sentiment(4566, -6159)
    assert r['sentiment'] == 'DII_SELLING_FII_ABSORBING', r
    assert r['signal_multiplier'] == 1.0, r
    assert r['sentiment'] != 'STRONG_SELLING'


def test_strong_selling_downgraded_to_negative():
    """FII +500 to +1500 Cr with strong negative net => downgrade to NEGATIVE."""
    r = classify_flow_sentiment(1000, -3000)
    assert r['sentiment'] == 'NEGATIVE', r


def test_neutral_band():
    r = classify_flow_sentiment(200, 100)
    assert r['sentiment'] == 'NEUTRAL', r
    assert r['signal_multiplier'] == 1.0, r


def test_downstream_label_safety():
    """New labels must not trip mega_top50_engine's 'BUYING' substring branch
    and must keep all output keys schema-compatible."""
    for fii, dii in [(-4566.03, 6159.48), (4566, -6159)]:
        r = classify_flow_sentiment(fii, dii)
        assert 'BUYING' not in r['sentiment']
        assert set(r.keys()) == {'sentiment', 'signal_multiplier', 'recommendation'}


# ---- Rolling history + 5D trend tests (ADDED 12 Jun 2026) ----
# Trends were always 0 because the cache stored only ONE day. History list
# {date, fii_net, dii_net} now feeds fii_trend_5d/dii_trend_5d (5-day SUM).

def test_history_append_idempotent_same_day():
    """Re-running on the same date must REPLACE, never duplicate."""
    h = update_flow_history([], '2026-06-12', -1000, 2000)
    h = update_flow_history(h, '2026-06-12', -1987.09, 4224.51)
    assert len(h) == 1, h
    assert h[0] == {'date': '2026-06-12', 'fii_net': -1987.09,
                    'dii_net': 4224.51}, h


def test_history_sorted_and_trimmed_to_max():
    """Out-of-order appends sort by date; cap at HISTORY_MAX_DAYS (oldest dropped)."""
    from datetime import date, timedelta
    start = date(2026, 5, 1)
    h = []
    for i in range(HISTORY_MAX_DAYS + 4, -1, -1):  # 35 days, newest first
        h = update_flow_history(h, (start + timedelta(days=i)).isoformat(), i, -i)
    assert len(h) == HISTORY_MAX_DAYS, len(h)
    dates = [e['date'] for e in h]
    assert dates == sorted(dates), dates
    assert dates[0] == (start + timedelta(days=5)).isoformat(), dates  # 5 oldest dropped
    assert dates[-1] == (start + timedelta(days=HISTORY_MAX_DAYS + 4)).isoformat(), dates


def test_trend_5day_sum_correctness():
    """Trend = SUM of last TREND_DAYS entries only (6th day excluded)."""
    h = []
    for day, (fii, dii) in enumerate(
            [(999999, 999999),  # day 1: outside 5D window, must be excluded
             (-4440.47, 6003.53), (821.75, 3856.88), (-8362.92, 9589.32),
             (-4566.03, 6159.48), (-1987.09, 4224.51)], start=1):
        h = update_flow_history(h, f'2026-06-{day:02d}', fii, dii)
    fii_5d, dii_5d = compute_flow_trends(h)
    assert fii_5d == -18534.76, fii_5d
    assert dii_5d == 29833.72, dii_5d
    assert len(h) == TREND_DAYS + 1


def test_trend_fallback_under_two_days():
    """<2 days of history => trends are exactly 0 (old behavior)."""
    assert compute_flow_trends([]) == (0, 0)
    assert compute_flow_trends(None) == (0, 0)
    one = update_flow_history([], '2026-06-12', -1987.09, 4224.51)
    assert compute_flow_trends(one) == (0, 0)


def test_trend_with_partial_window():
    """2-4 days available => sum over what exists (no fallback)."""
    h = update_flow_history([], '2026-06-10', -4566.03, 6159.48)
    h = update_flow_history(h, '2026-06-12', -1987.09, 4224.51)
    fii_5d, dii_5d = compute_flow_trends(h)
    assert fii_5d == round(-4566.03 + -1987.09, 2), fii_5d
    assert dii_5d == round(6159.48 + 4224.51, 2), dii_5d


def test_parse_nse_date():
    """NSE '12-Jun-2026' -> ISO; junk -> None (caller falls back to today)."""
    assert parse_nse_date('12-Jun-2026') == '2026-06-12'
    assert parse_nse_date(' 25-May-2026 ') == '2026-05-25'
    assert parse_nse_date('garbage') is None
    assert parse_nse_date(None) is None


# ---- HTTP + bars go through the shared boundaries ----
# Every test below patches module attributes by hand (no pytest fixtures) so this file
# still runs standalone via `python engines/testing/test_fii_dii_logic.py`.

import contextlib

from engines.data import fii_dii_module as F


@contextlib.contextmanager
def _patched(**attrs):
    """Temporarily replace attributes on fii_dii_module; always restored."""
    old = {k: getattr(F, k) for k in attrs}
    for k, v in attrs.items():
        setattr(F, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(F, k, v)


def test_parse_nse_data_valid_payload():
    rows = F.parse_nse_data([
        {'category': 'FII/FPI *', 'date': '12-Jun-2026',
         'buyValue': '10000.5', 'sellValue': '11987.59', 'netValue': '-1987.09'},
        {'category': 'DII **', 'date': '12-Jun-2026',
         'buyValue': 9000, 'sellValue': 4775.49, 'netValue': 4224.51},
    ])
    assert len(rows) == 2
    assert rows[0]['net_value'] == -1987.09 and rows[1]['net_value'] == 4224.51
    assert rows[0]['date'] == '12-Jun-2026'


def test_parse_nse_data_rejects_unusable_payloads():
    """No data must stay NO DATA — never a fabricated zero flow."""
    assert F.parse_nse_data(None) is None
    assert F.parse_nse_data([]) is None
    assert F.parse_nse_data({'error': 'blocked'}) is None       # wrong shape (dict)
    assert F.parse_nse_data(['<html>Access Denied</html>']) is None
    assert F.parse_nse_data([{'category': 'FII', 'netValue': 'n/a'}]) is None


def test_fetch_nse_fii_dii_uses_boundary_with_warmup_and_low_retries():
    seen = {}

    def _fake_get_json(url, **kw):
        seen['url'] = url
        seen.update(kw)
        return [{'category': 'FII/FPI *', 'date': '12-Jun-2026',
                 'buyValue': 1, 'sellValue': 2, 'netValue': -1987.09}]

    with _patched(get_json=_fake_get_json):
        rows = F.fetch_nse_fii_dii()
    assert rows[0]['net_value'] == -1987.09
    assert seen['url'] == F.NSE_FII_DII_URL
    assert seen['timeout'] == F.NSE_TIMEOUT
    assert 0 <= seen['retries'] <= 2                    # KNOWN RISK: don't hammer NSE
    assert seen['warmup_urls'] == (F.NSE_HOME_URL,)     # cookie handshake preserved
    assert seen['headers']['Referer'] == 'https://www.nseindia.com/'


def test_fetch_nse_fii_dii_none_when_blocked():
    with _patched(get_json=lambda *a, **k: None):
        assert F.fetch_nse_fii_dii() is None


def test_fetch_alternate_source_uses_market_data_boundary():
    seen = {}
    import pandas as pd

    def _fake_fetch_history(symbol, **kw):
        seen['symbol'] = symbol
        seen.update(kw)
        idx = pd.date_range('2026-06-08', periods=5)
        return pd.DataFrame({'Close': [1.0] * 5,
                             'Volume': [100, 100, 100, 100, 500]}, index=idx)

    with _patched(fetch_history=_fake_fetch_history):
        alt = F.fetch_alternate_source()
    assert seen['symbol'] == '^NSEI' and seen['suffix'] is None   # index takes no .NS
    assert seen['min_rows'] == 2 and 'Volume' in seen['required']
    assert alt['recent_nifty_volume'] == 500.0
    assert alt['avg_nifty_volume'] == 180.0
    assert alt['volume_signal'] == 'HIGH'


def test_fetch_alternate_source_none_when_bars_untrustworthy():
    """fetch_history returns None for missing/short/NaN data -> no proxy, no guess."""
    with _patched(fetch_history=lambda *a, **k: None):
        assert F.fetch_alternate_source() is None


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith('test_') and callable(fn)]
    failed = 0
    print("=" * 60)
    print("FII/DII DIRECTION-AWARE LOGIC TESTS")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
    print("-" * 60)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
