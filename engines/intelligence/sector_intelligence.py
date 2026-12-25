"""
SECTOR INTELLIGENCE — per-NSE-sector public-developments + MY exposure.

Builds a clean sector taxonomy from engines.data.comprehensive_universe.UNIVERSE
(no second hand-maintained list — one source of truth, Rule #67) and, for each
sector, reports:
  * recent important PUBLIC developments (events mapped to that sector)
  * the watchlist names in that sector
  * portfolio exposure (held names + count + weight %)
  * count of major public events

PURE: callers pass holdings / watchlist / weights / events. NEVER predicts a sector's
direction (Rule #65) — it only aggregates what is publicly known.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

try:
    from engines.data.comprehensive_universe import UNIVERSE
except Exception:                       # pragma: no cover - defensive
    UNIVERSE = {}

# Clean NSE sector -> which UNIVERSE category buckets compose it. Only sector buckets
# are used (NOT cap buckets like LARGE_CAP_*), so a symbol maps to its business sector.
SECTOR_CATS = {
    "Power": ["POWER"],
    "Oil & Gas": ["ENERGY_OIL"],
    "Banking": ["BANKING_PVT", "BANKING_PSU"],
    "IT": ["IT_SERVICES"],
    "Pharma": ["PHARMA"],
    "FMCG": ["FMCG"],
    "Chemicals": ["CHEMICALS"],
    "Metals": ["METALS"],
    "Infrastructure": ["INFRA"],
    "Telecom": ["TELECOM"],
    "Real Estate": ["REALTY"],
    "Automobile": ["AUTO"],
    "Defence": ["DEFENSE"],
    "Consumer": ["CONSUMER_DURABLES", "LUXURY_PREMIUM"],
}
# Sub-groups / names the cap-bucket lists miss — explicit so we never fabricate a
# sector (Rule #30). Holdings that match NO sector are NOT given a fake sector; they
# are surfaced verbatim in build_sector_intel()'s `unmapped_holdings` list so the gap
# is visible, never hidden.
EXTRA_SECTOR = {
    "Cement": ["ULTRACEMCO", "SHREECEM", "AMBUJACEM", "ACC", "JKCEMENT"],
    "Power": ["COALINDIA"],   # coal PSU — thermal-power feedstock
}


def _build_maps():
    """-> (sector_symbols: {sector: set(sym)}, symbol_sectors: {sym: [sector,...]})."""
    sector_symbols: dict[str, set] = {}
    for sector, cats in SECTOR_CATS.items():
        syms = set()
        for c in cats:
            syms.update(s.upper() for s in UNIVERSE.get(c, []))
        sector_symbols[sector] = syms
    for sector, extra in EXTRA_SECTOR.items():
        sector_symbols.setdefault(sector, set()).update(s.upper() for s in extra)

    symbol_sectors: dict[str, list] = {}
    for sector, syms in sector_symbols.items():
        for s in syms:
            symbol_sectors.setdefault(s, [])
            if sector not in symbol_sectors[s]:
                symbol_sectors[s].append(sector)
    return sector_symbols, symbol_sectors


SECTOR_SYMBOLS, SYMBOL_SECTORS = _build_maps()


def symbol_sectors(symbol: str) -> list:
    """PURE: the clean sector(s) a symbol belongs to (empty list if unmapped)."""
    return list(SYMBOL_SECTORS.get((symbol or "").upper(), []))


def all_sectors() -> list:
    return sorted(SECTOR_SYMBOLS.keys())


def sector_exposure(sector: str, holdings: set, watchlist: set,
                    weights: dict | None = None) -> dict:
    """PURE: MY exposure to one sector. weights: {SYM: weight_pct} (optional)."""
    syms = SECTOR_SYMBOLS.get(sector, set())
    held = sorted(s for s in holdings if s in syms)
    watched = sorted(s for s in watchlist if s in syms)
    weights = weights or {}
    weight_pct = round(sum(float(weights.get(s, 0) or 0) for s in held), 2)
    return {
        "sector": sector,
        "holdings": held,
        "holdings_count": len(held),
        "watchlist": watched,
        "watchlist_count": len(watched),
        "portfolio_weight_pct": weight_pct,
    }


def build_sector_intel(events_impacts: list, holdings: set, watchlist: set,
                       weights: dict | None = None) -> dict:
    """PURE: full per-sector view.

    events_impacts: list of impact dicts (from portfolio_impact) — each already has
    'affected_sector'. Returns {'generated_for_sectors': n, 'sectors': [ ... ],
    'unmapped_holdings': [...], 'unmapped_count': n, 'unmapped_weight_pct': x} sorted
    so sectors with portfolio exposure (and developments) come first.
    """
    by_sector: dict[str, list] = {}
    for imp in events_impacts:
        sec = imp.get("affected_sector")
        if sec:
            by_sector.setdefault(sec, []).append(imp)

    rows = []
    for sector in all_sectors():
        exp = sector_exposure(sector, holdings, watchlist, weights)
        devs = by_sector.get(sector, [])
        exp["events_count"] = len(devs)
        exp["developments"] = [
            {"symbol": d.get("symbol"), "category": d.get("category"),
             "impact_level": d.get("impact_level"), "action": d.get("action"),
             "headline": d.get("headline")}
            for d in devs[:6]
        ]
        rows.append(exp)

    rows.sort(key=lambda r: (-(r["holdings_count"] > 0), -r["events_count"],
                             -r["portfolio_weight_pct"], r["sector"]))

    # Honesty (Rule #30): held names that match NO sector are surfaced explicitly,
    # never silently dropped and never given a fabricated sector.
    weights = weights or {}
    unmapped = sorted(s for s in holdings if not SYMBOL_SECTORS.get((s or "").upper()))
    unmapped_weight = round(sum(float(weights.get(s, 0) or 0) for s in unmapped), 2)
    return {
        "generated_for_sectors": len(rows),
        "sectors": rows,
        "unmapped_holdings": unmapped,
        "unmapped_count": len(unmapped),
        "unmapped_weight_pct": unmapped_weight,
    }
