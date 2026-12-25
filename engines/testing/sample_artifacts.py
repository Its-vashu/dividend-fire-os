"""Made-up inputs for tests that need the app's own result files.

A fresh clone has no outputs/ folder and no private money files. `sample_root()` writes small
made-up ones into a temporary folder and points the engines at that folder, so the tests can
run the real loaders and the real writers without anybody's own data and without a network.

Every number here is invented.
"""
import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from engines.analysis import fire_projection, goal_timeline
from engines.scanning import dividend_roadmap_tracker as roadmap
from shared import (assets_store, canonical, capital_store, holdings_store, income_store,
                    live_prices, networth, paths)

LOTS = [
    {"id": 1, "symbol": "ITC", "qty": 100, "buy_avg": 300.0, "broker": "Demo", "buy_date": None},
    {"id": 2, "symbol": "TCS", "qty": 10, "buy_avg": 3000.0, "broker": "Demo", "buy_date": None},
]
PRICES = {"ITC": 400.0, "TCS": 3500.0}
DIVIDENDS = {"ITC": 14.0, "TCS": 76.0}          # rupees per share, one year

ASSETS = {
    "updated_at": "2026-01-01T09:00:00",
    "mf": [
        {"id": 1, "key": "DEMO_FLEXICAP", "name": "Demo Flexicap", "units": 1000.0,
         "buy_nav": 40.0, "nav": 50.0, "plan": "Direct", "sip_amount": 1000.0},
        {"id": 2, "key": "DEMO_MIDCAP", "name": "Demo Midcap", "units": 500.0,
         "buy_nav": 100.0, "nav": 125.0, "plan": "Direct", "sip_amount": 3000.0},
        {"id": 3, "key": "DEMO_SMALLCAP", "name": "Demo Smallcap", "units": 200.0,
         "buy_nav": 50.0, "nav": 60.0, "plan": "Direct", "sip_amount": 0.0,
         "sip_paused_until": "2027-02-28", "sip_amount_when_resumed": 1000.0},
    ],
    "us": [],
}
INCOME = {"updated_at": "2026-01-01T09:00:00", "history": [],
          "sip": {"amount": 4000.0, "stepup_pct": 10.0}}


class _NoFeed:
    """Stands in for yfinance: gives the made-up price, never touches the network."""

    @staticmethod
    def Ticker(name):
        class _Ticker:
            class fast_info:
                last_price = PRICES[name.replace(".NS", "")]
        return _Ticker()


@contextmanager
def sample_root(folder):
    """Point every store and engine at `folder`, filled with the made-up inputs above."""
    root = Path(folder)
    (root / "outputs" / "reports").mkdir(parents=True, exist_ok=True)
    (root / "assets.json").write_text(json.dumps(ASSETS), encoding="utf-8")
    (root / "income.json").write_text(json.dumps(INCOME), encoding="utf-8")
    (root / "holdings.json").write_text(json.dumps({"lots": LOTS}), encoding="utf-8")

    reports = root / "outputs" / "reports"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(paths, "OUTPUTS_DIR", root / "outputs")
        mp.setattr(assets_store, "ASSETS_FILE", str(root / "assets.json"))
        mp.setattr(income_store, "INCOME_FILE", str(root / "income.json"))
        mp.setattr(capital_store, "CAPITAL_FILE", str(root / "capital_store.json"))
        mp.setattr(holdings_store, "HOLDINGS_FILE", str(root / "holdings.json"))
        mp.setattr(live_prices, "get_cached_prices",
                   lambda symbols=None, path=None: (dict(PRICES), "2026-01-01T15:30:00"))
        mp.setattr(networth, "NETWORTH_FILE", str(reports / "networth.json"))
        mp.setattr(roadmap, "OUTPUT_FILE", str(reports / "dividend_roadmap.json"))
        mp.setattr(roadmap, "HISTORY_FILE", str(reports / "dividend_roadmap_history.json"))
        mp.setattr(roadmap, "yf", _NoFeed)
        mp.setattr(roadmap, "fetch_annual_dividend_per_share",
                   lambda symbol: (DIVIDENDS[symbol], roadmap.SRC_LIVE))
        for module in (canonical, goal_timeline, fire_projection):
            mp.setattr(module, "_ROOT", str(root))
        capital_store.save({"emergency": {"current": 10000.0, "floor": 20000.0},
                            "opportunity": {"balance": 5000.0, "target": 25000.0}})
        networth.build(write=True)
        yield root


def write_kpi_files():
    """Inside `sample_root()`: let the real writers produce the remaining KPI files."""
    roadmap.main()
    goal_timeline.build(write=True)
