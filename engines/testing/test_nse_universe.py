"""Network-free tests for engines/data/nse_universe.py pure parsers + the D2 fetch path.

The parsers stay PURE (fed a saved CSV string, never the network). The fetch path is
exercised with `shared.http_fetch.get_text` monkeypatched, and the nsepython fallback with
a fake module in sys.modules — so nothing here can touch NSE.
"""
import os
import sys
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import engines.data.nse_universe as nu
from engines.data.nse_universe import parse_equity_csv, recent_listings

CSV = ("SYMBOL, NAME OF COMPANY, SERIES, DATE OF LISTING\n"
       "RELIANCE, Reliance Industries, EQ, 29-NOV-1995\n"
       "NEWCO, New Listed Co, EQ, 15-Jun-2026\n"
       ", Blank Symbol, EQ, 01-JAN-2020\n")


def test_parse_equity_csv():
    recs = parse_equity_csv(CSV)
    assert len(recs) == 2                       # blank-symbol row dropped
    assert recs[0]["symbol"] == "RELIANCE" and recs[0]["series"] == "EQ"
    assert recs[1]["symbol"] == "NEWCO" and recs[1]["listing_date"] == "15-Jun-2026"


def test_parse_empty():
    assert parse_equity_csv("") == []


def test_recent_listings_flags_new():
    recs = parse_equity_csv(CSV)
    rec = recent_listings(recs, "2026-06-22", days=120)
    syms = [r["symbol"] for r in rec]
    assert "NEWCO" in syms and "RELIANCE" not in syms   # only the new listing


def test_recent_listings_window_excludes_old():
    recs = parse_equity_csv(CSV)
    assert recent_listings(recs, "2026-06-22", days=5) == []   # NEWCO is 7d old > 5d


# ------------------------------------------------------- D2: fetch through the boundary
def _fake_nsepython(monkeypatch, symbols=None, raises=False):
    mod = types.ModuleType("nsepython")

    def _syms():
        if raises:
            raise RuntimeError("nsepython blocked")
        return symbols or []

    mod.nse_eq_symbols = _syms
    monkeypatch.setitem(sys.modules, "nsepython", mod)


def test_fetch_master_uses_boundary_with_bounded_retries(monkeypatch):
    seen = {}

    def _fake_get_text(url, **kw):
        seen["url"] = url
        seen.update(kw)
        return CSV

    monkeypatch.setattr(nu, "get_text", _fake_get_text)
    recs, source = nu.fetch_nse_master()
    assert source == "nse_archives_equity_l" and len(recs) == 2
    assert seen["url"] == nu.NSE_EQUITY_CSV
    assert seen["timeout"] == nu.HTTP_TIMEOUT
    assert 0 <= seen["retries"] <= 2                     # KNOWN RISK: never hammer NSE
    assert seen["headers"] == nu.NSE_CSV_HEADERS         # the handshake that works, kept


def test_fetch_master_none_body_falls_back_to_nsepython(monkeypatch):
    monkeypatch.setattr(nu, "get_text", lambda *a, **k: None)
    _fake_nsepython(monkeypatch, symbols=["RELIANCE", "ITC"])
    recs, source = nu.fetch_nse_master()
    assert source == "nsepython_fallback"
    assert [r["symbol"] for r in recs] == ["RELIANCE", "ITC"]


def test_fetch_master_all_sources_down_is_empty_not_partial(monkeypatch):
    monkeypatch.setattr(nu, "get_text", lambda *a, **k: None)
    _fake_nsepython(monkeypatch, raises=True)
    assert nu.fetch_nse_master() == ([], "none")


def test_build_does_not_overwrite_master_when_every_source_is_down(monkeypatch):
    """No records -> no write, so the previous nse_equity_master.json survives a block."""
    monkeypatch.setattr(nu, "get_text", lambda *a, **k: None)
    _fake_nsepython(monkeypatch, raises=True)
    monkeypatch.setattr(nu, "write_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote")))
    out = nu.build(write=True)
    assert out["count"] == 0 and out["source"] == "none" and out["equities"] == []


def test_build_writes_when_the_csv_is_real(monkeypatch):
    wrote = {}
    monkeypatch.setattr(nu, "get_text", lambda *a, **k: CSV)
    monkeypatch.setattr(nu, "write_json", lambda p, o, **k: wrote.update(path=str(p), obj=o))
    out = nu.build(write=True)
    assert out["count"] == 2 and out["source"] == "nse_archives_equity_l"
    assert wrote["obj"]["count"] == 2 and "nse_equity_master.json" in wrote["path"]
