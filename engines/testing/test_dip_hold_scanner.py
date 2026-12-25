"""
Task #4 — deterministic OFFLINE coverage for the dip-hold scanner (best_effort, registry).
yfinance is monkeypatched to serve a synthetic 1y frame, so scan()'s dip-zone classification +
ranking is exercised with no live call.
"""
import pandas as pd
import engines.prediction.dip_hold_scanner as ds


def _patch_yf(monkeypatch, closes):
    idx = pd.date_range("2024-01-01", periods=len(closes))
    df = pd.DataFrame({"Close": [float(c) for c in closes],
                       "High": [float(c) for c in closes],
                       "Low": [float(c) for c in closes],
                       "Volume": [1000] * len(closes)}, index=idx)

    class FT:
        def history(self, **kwargs):
            return df

    # patch the module the A2 boundary imports lazily -> exercises fetch_history + clean_ohlcv
    import sys
    import types
    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda t: FT()
    monkeypatch.setitem(sys.modules, "yfinance", fake)


def test_scan_flags_dip_entry_zone(monkeypatch):
    # cmp 100, 20d-high 110 (dip -9%), 200MA ~92 -> in entry zone (>=5% dip, above 200MA)
    _patch_yf(monkeypatch, [90.0] * 190 + [110.0] * 19 + [100.0])
    cands, watch, rows = ds.scan()
    assert len(rows) == len(ds.UNIVERSE)               # every symbol classified
    assert cands and all(r["in_entry_zone"] for r in cands)
    r = cands[0]
    assert r["above_200ma"] is True
    assert r["dip_from_20d_high_pct"] <= -5.0
    assert r["shares_for_budget"] == int(ds.BUDGET // r["cmp"])


def test_scan_shallow_dip_goes_to_watch(monkeypatch):
    # cmp 109 vs 20d-high 110 = -0.9% dip -> NOT in zone, still above 200MA -> watchlist
    _patch_yf(monkeypatch, [90.0] * 190 + [110.0] * 19 + [109.0])
    cands, watch, rows = ds.scan()
    assert cands == []
    assert watch and all(r["above_200ma"] and not r["in_entry_zone"] for r in watch)


def test_scan_below_200ma_excluded(monkeypatch):
    # cmp 85 below the 200MA -> neither candidate nor watch
    _patch_yf(monkeypatch, [110.0] * 190 + [90.0] * 19 + [85.0])
    cands, watch, rows = ds.scan()
    assert cands == [] and watch == []
    assert all(r["above_200ma"] is False for r in rows)
