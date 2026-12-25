"""
Made-up money files for the demo: holdings, funds, income, cash, dividends received, watchlist.

They have the same shape as the *.example.json files in the project root. The dates follow
today's date, and the dividends received match the made-up holdings and payouts in market.py.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import market

# symbol, shares, average price, broker, bought how many days ago
LOTS = [
    ("DEMOPOWER", 300, 215.0, "Broker A", 1100),
    ("DEMOGAS", 160, 335.0, "Broker A", 820),
    ("DEMOBANK", 90, 690.0, "Broker A", 760),
    ("DEMOSOAP", 40, 1120.0, "Broker B", 610),
    ("DEMOSOFT", 45, 1240.0, "Broker A", 540),
    ("DEMOPHARMA", 45, 890.0, "Broker B", 430),
    ("DEMOSTEEL", 250, 152.0, "Broker B", 400),
    ("DEMOTYRES", 80, 430.0, "Broker A", 320),
]


def holdings(today: date) -> dict:
    return {"lots": [
        {"id": i, "symbol": sym, "qty": qty, "buy_avg": avg, "broker": broker,
         "buy_date": (today - timedelta(days=ago)).isoformat(), "gtt": None}
        for i, (sym, qty, avg, broker, ago) in enumerate(LOTS, 1)]}


def assets() -> dict:
    return {
        "mf": [
            {"id": 1, "key": "DEMO_INDEX", "name": "Demo Index Fund", "units": 1400.0, "buy_nav": 92.0,
             "nav": 125.0, "plan": "Direct", "sip_amount": 7000.0, "scheme_code": None},
            {"id": 2, "key": "DEMO_MIDCAP", "name": "Demo Midcap Fund", "units": 800.0, "buy_nav": 78.0,
             "nav": 110.0, "plan": "Direct", "sip_amount": 5000.0, "scheme_code": None},
        ],
        "us": [
            {"id": 1, "symbol": "DEMO", "label": "Demo US Company", "qty": 2.0,
             "value_usd": 200.0, "value_inr": 17000.0},
        ],
    }


def income(today: date) -> dict:
    months, first = [], today.replace(day=1)
    for i in range(6):
        months.append({"month": first.strftime("%Y-%m"), "salary": 60000.0,
                       "freelance": 5000.0 if i % 2 else 0.0, "note": "made-up"})
        first = (first - timedelta(days=1)).replace(day=1)
    return {"history": months[::-1], "sip": {"amount": 12000.0, "stepup_pct": 10.0}}


def capital() -> dict:
    return {"emergency": {"current": 160000.0, "floor": 150000.0},
            "opportunity": {"balance": 15000.0, "target": 40000.0}}


def dividend_ledger(today: date) -> dict:
    """Every payout of the last two years on shares that were already held."""
    entries = []
    for sym, qty, _avg, _broker, ago in LOTS:
        bought = today - timedelta(days=ago)
        for ex_date, amount in market.dividend_plan(sym, today):
            paid = ex_date + timedelta(days=20)
            if bought < ex_date and today - timedelta(days=730) < paid <= today:
                entries.append((paid, sym, round(qty * amount, 2)))
    return {"entries": [
        {"id": i, "symbol": sym, "pay_date": paid.isoformat(), "rs_received": rupees, "note": "made-up"}
        for i, (paid, sym, rupees) in enumerate(sorted(entries), 1)][::-1]}


def watchlist(today: date) -> dict:
    return {"items": [
        {"id": 1, "symbol": "DEMOBANK", "target_price": 780.0, "buy_amount": 5000.0,
         "note": "made-up", "added_at": today.isoformat()},
        {"id": 2, "symbol": "DEMOSOAP", "target_price": 1150.0, "buy_amount": None,
         "note": "made-up", "added_at": today.isoformat()},
    ]}


def write_all(folder: Path, today: date | None = None) -> list[str]:
    """Write all six files into `folder`. An existing file is never replaced."""
    today = today or date.today()
    files = {
        "holdings.json": holdings(today),
        "assets.json": assets(),
        "income.json": income(today),
        "capital_store.json": capital(),
        "dividend_ledger.json": dividend_ledger(today),
        "watchlist.json": watchlist(today),
    }
    stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    for name, content in files.items():
        with open(Path(folder) / name, "x", encoding="utf-8") as f:
            json.dump({"updated_at": stamp, **content}, f, indent=2)
    return list(files)
