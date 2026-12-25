"""
EVENT UNIVERSE — single source of truth for "watchlist + holdings" symbols.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system.

The event radar and probability-band engines must agree on WHICH stocks they
cover. This module merges:
  1. HOLDINGS  — parsed live from portfolio_config.json (real Paytm/Groww/Dhan
     positions), normalized to NSE tickers via HOLDING_SYMBOL_MAP.
  2. WATCHLIST — the dip-hold quality whitelist (~~the only OOS-validated edge's
     universe~~ — dip-hold was FALSIFIED 26-Jun-2026, a matched random entry beats it
     (dip_steelman.json p=0.0, dip_clusterrobust.json p=0.0); this is the measured-base-rate
     universe, mirrored from engines/prediction/dip_hold_scanner.py).

Honesty rule (Rule #30): a holding whose NSE ticker we have NOT verified goes to
`excluded` with a reason — we never guess a ticker and silently fetch the wrong
stock's history. Pure stdlib + json, no network at import time.
"""
from __future__ import annotations

import json

from shared.paths import data_path

# Portfolio-config key -> verified NSE symbol (only where they differ).
# TMPV/TMCV are the two Tata Motors tickers after the demerger; plain TATAMOTORS.NS is dead.
# A "_GROWW" suffix needs no entry here: normalize_holding_key() strips it.
HOLDING_SYMBOL_MAP = {
    "REC": "RECLTD",              # NSE ticker is RECLTD
    "TATAMOTORS_PV": "TMPV",      # post-demerger passenger-vehicle entity
    "TATAMOTORS_CV": "TMCV",      # post-demerger commercial-vehicle entity
}

# Holdings we deliberately skip (reason shown in radar output, never silent).
EXCLUDED_HOLDINGS = {
    "DELISTED_DEMO": "example of a delisted share — no live data",
}

# SINGLE source of the 20-name whitelist = dip_hold_scanner.UNIVERSE — import,
# don't hand-copy (copies in 4 files would drift apart). Fallback only if import fails.
try:
    from engines.prediction.dip_hold_scanner import UNIVERSE as WATCHLIST
except Exception:  # pragma: no cover - defensive
    WATCHLIST = [
        "COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC", "GAIL",
        "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE", "ICICIBANK",
        "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET",
    ]

_STOCK_SECTION_PREFIXES = ("paytm_stocks", "groww_stocks", "dhan_stocks")


def normalize_holding_key(key: str):
    """portfolio_config key -> NSE symbol, or None if excluded/unmappable."""
    if key.startswith("_"):
        return None
    if key in EXCLUDED_HOLDINGS:
        return None
    if key in HOLDING_SYMBOL_MAP:
        return HOLDING_SYMBOL_MAP[key]
    if key.endswith("_GROWW"):
        return key[: -len("_GROWW")]
    return key


def load_holdings(config: dict = None) -> list:
    """NSE symbols of real holdings (sorted, deduped).

    Source of truth = the editable holdings store (shared.holdings_store), which
    the user edits live from the cockpit and which reconciles every broker
    (Rule #66). Falls back to the legacy portfolio_config.json only if the store
    is empty/unavailable, or when a config dict is passed explicitly (tests).
    The store already stores normalized NSE tickers, so no per-key remap needed.
    """
    if config is None:
        try:
            from shared import holdings_store as hs
            syms = sorted({h["symbol"] for h in hs.as_holdings()
                           if h.get("symbol") and h["symbol"] not in EXCLUDED_HOLDINGS})
            if syms:
                return syms
        except Exception:
            pass
        with open(data_path("portfolio_config.json"), encoding="utf-8") as f:
            config = json.load(f)
    symbols = set()
    for section, rows in config.items():
        if not section.startswith(_STOCK_SECTION_PREFIXES) or not isinstance(rows, dict):
            continue
        for key, row in rows.items():
            if not isinstance(row, dict):
                continue  # "_note..." strings etc.
            sym = normalize_holding_key(key)
            if sym:
                symbols.add(sym)
    return sorted(symbols)


def get_universe(config: dict = None) -> dict:
    """Merged event-coverage universe.

    Returns {symbols, holdings, watchlist_only, excluded} where `symbols` is the
    sorted union and `excluded` carries the honest skip-reasons.
    """
    holdings = load_holdings(config)
    merged = sorted(set(holdings) | set(WATCHLIST))
    return {
        "symbols": merged,
        "holdings": holdings,
        "watchlist_only": sorted(set(WATCHLIST) - set(holdings)),
        "excluded": dict(EXCLUDED_HOLDINGS),
    }


def yf_symbol(symbol: str) -> str:
    """NSE symbol -> yfinance ticker."""
    return f"{symbol}.NS"
