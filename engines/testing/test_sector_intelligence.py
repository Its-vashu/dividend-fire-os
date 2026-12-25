"""Unit tests for Sector Intelligence (taxonomy + exposure + developments)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.intelligence.sector_intelligence import (
    all_sectors, symbol_sectors, sector_exposure, build_sector_intel,
    SECTOR_SYMBOLS,
)


def test_taxonomy_has_core_sectors():
    s = all_sectors()
    for must in ("Banking", "Power", "IT", "Pharma", "Defence", "Metals"):
        assert must in s, f"missing sector {must}"


def test_symbol_sector_lookup():
    assert "Banking" in symbol_sectors("HDFCBANK")
    assert "Power" in symbol_sectors("NTPC")
    assert "Defence" in symbol_sectors("BEL")


def test_coalindia_mapped_via_extra():
    # COALINDIA isn't in the cap buckets' sector lists; EXTRA_SECTOR maps it to Power.
    assert "Power" in symbol_sectors("COALINDIA")


def test_unmapped_symbol_is_empty_not_fabricated():
    assert symbol_sectors("NOTASTOCK123") == []


def test_sector_exposure_counts_and_weight():
    exp = sector_exposure("Banking", holdings={"HDFCBANK", "ICICIBANK", "NTPC"},
                           watchlist={"AXISBANK"}, weights={"HDFCBANK": 5.0, "ICICIBANK": 3.0})
    assert exp["holdings_count"] == 2          # NTPC is not Banking
    assert exp["portfolio_weight_pct"] == 8.0
    assert "AXISBANK" in exp["watchlist"]


def test_build_sector_intel_attaches_developments():
    impacts = [
        {"symbol": "NTPC", "category": "EX_DIVIDEND", "impact_level": "LOW",
         "action": "Monitor", "headline": "h", "affected_sector": "Power"},
        {"symbol": "HDFCBANK", "category": "NEWS", "impact_level": "HIGH",
         "action": "Needs Attention", "headline": "h", "affected_sector": "Banking"},
    ]
    out = build_sector_intel(impacts, holdings={"NTPC", "HDFCBANK"}, watchlist=set(),
                             weights={"NTPC": 10, "HDFCBANK": 5})
    power = next(s for s in out["sectors"] if s["sector"] == "Power")
    banking = next(s for s in out["sectors"] if s["sector"] == "Banking")
    assert power["events_count"] == 1 and banking["events_count"] == 1
    assert banking["developments"][0]["impact_level"] == "HIGH"


def test_unmapped_holdings_surfaced():
    # A held name with no sector must appear in unmapped_holdings (Rule #30 honesty),
    # never silently dropped and never given a fake sector.
    out = build_sector_intel([], holdings={"NTPC", "DEMOFIN"}, watchlist=set(),
                             weights={"NTPC": 10, "DEMOFIN": 0.5})
    assert "DEMOFIN" in out["unmapped_holdings"]
    assert "NTPC" not in out["unmapped_holdings"]      # NTPC maps to Power
    assert out["unmapped_count"] == 1
    assert out["unmapped_weight_pct"] == 0.5


def test_no_unmapped_when_all_mapped():
    out = build_sector_intel([], holdings={"NTPC", "HDFCBANK"}, watchlist=set())
    assert out["unmapped_holdings"] == [] and out["unmapped_count"] == 0


def test_sectors_with_holdings_sort_first():
    impacts = []
    out = build_sector_intel(impacts, holdings={"NTPC"}, watchlist=set(), weights={"NTPC": 10})
    # Power (held) should rank ahead of an empty sector
    held_idx = next(i for i, s in enumerate(out["sectors"]) if s["sector"] == "Power")
    empty_idx = next(i for i, s in enumerate(out["sectors"]) if s["holdings_count"] == 0)
    assert held_idx < empty_idx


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
