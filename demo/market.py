"""
Made-up market for the demo: eight invented companies and one index.

Nothing here is a real share price, dividend or company. The numbers are worked out from
fixed rules, so every demo run shows the same picture, and the dates follow today's date so
that the calendar always has something coming up.
"""
from __future__ import annotations

import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd

TZ = "Asia/Kolkata"
YEARS = 8
CRORE = 1e7

# price:    last price in rupees
# drift:    average price growth per year
# vol:      how much the price swings per year
# beta:     how strongly it follows the index
# div:      [(month, day, rupees per share)] for the current year
# growth:   dividend growth per year
# cut:      years ago when the dividend was cut (None = never)
# eps:      profit per share, last full year
# profit:   net profit in crore for the last four years, newest first
COMPANIES = {
    "DEMOPOWER": dict(name="Demo Power Grid", sector="Utilities", industry="Utilities - Regulated Electric",
                      price=310.0, drift=0.13, vol=0.20, beta=0.7, div=[(2, 5, 5.0), (8, 19, 6.0)],
                      growth=0.08, cut=None, eps=19.0, profit=[4100, 3800, 3500, 3300], debt=0.9),
    "DEMOGAS": dict(name="Demo City Gas", sector="Utilities", industry="Utilities - Regulated Gas",
                    price=420.0, drift=0.10, vol=0.24, beta=0.8, div=[(3, 9, 6.0), (9, 16, 8.0)],
                    growth=0.06, cut=None, eps=31.0, profit=[1750, 1650, 1500, 1420], debt=0.2),
    "DEMOBANK": dict(name="Demo Gramin Bank", sector="Financial Services", industry="Banks - Regional",
                     price=840.0, drift=0.12, vol=0.22, beta=1.1, div=[(6, 11, 16.0)],
                     growth=0.10, cut=None, eps=62.0, profit=[9200, 8300, 7400, 6500], debt=0.0),
    "DEMOSOAP": dict(name="Demo Soap and Tea", sector="Consumer Defensive", industry="Household & Personal Products",
                     price=1250.0, drift=0.08, vol=0.17, beta=0.5, div=[(5, 12, 18.0), (11, 12, 14.0)],
                     growth=0.07, cut=None, eps=45.0, profit=[2300, 2200, 2050, 1900], debt=0.05),
    "DEMOSOFT": dict(name="Demo Software Works", sector="Technology", industry="Information Technology Services",
                     price=1480.0, drift=0.11, vol=0.25, beta=0.9, div=[(1, 8, 15.0), (7, 15, 25.0)],
                     growth=0.09, cut=None, eps=68.0, profit=[5600, 5200, 4900, 4500], debt=0.05),
    "DEMOPHARMA": dict(name="Demo Pharma Labs", sector="Healthcare", industry="Drug Manufacturers - Specialty & Generic",
                       price=960.0, drift=0.09, vol=0.23, beta=0.6, div=[(7, 29, 11.0), (12, 10, 1.0)],
                       growth=0.05, cut=None, eps=41.0, profit=[1300, 1240, 1100, 1060], debt=0.15),
    "DEMOSTEEL": dict(name="Demo Steel Mills", sector="Basic Materials", industry="Steel",
                      price=138.0, drift=0.03, vol=0.36, beta=1.4, div=[(6, 25, 2.0)],
                      growth=0.04, cut=2, eps=4.2, profit=[1900, 3100, 4200, 3900], debt=1.2),
    "DEMOTYRES": dict(name="Demo Tyres", sector="Consumer Cyclical", industry="Auto Parts",
                      price=505.0, drift=0.10, vol=0.28, beta=1.1, div=[(4, 9, 5.0), (10, 15, 4.0)],
                      growth=0.06, cut=None, eps=33.0, profit=[980, 900, 760, 700], debt=0.35),
}

INDEX = {"^NSEI": dict(price=25000.0, drift=0.10, vol=0.14)}


def _seed(text: str) -> int:
    """Same number on every computer, unlike hash()."""
    return zlib.crc32(text.encode("utf-8"))


def last_session(today: date | None = None) -> date:
    """Latest weekday on or before `today`."""
    day = today or date.today()
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def symbol_of(ticker: str) -> str:
    return ticker.upper().removesuffix(".NS").removesuffix(".BO")


def _index_returns(n: int) -> np.ndarray:
    row = INDEX["^NSEI"]
    rng = np.random.default_rng(_seed("index"))
    return rng.normal(row["drift"] / 252, row["vol"] / 252 ** 0.5, n)


def price_history(ticker: str, today: date | None = None) -> pd.DataFrame:
    """Daily prices for the last few years, ending at the price in the table above."""
    sym = symbol_of(ticker)
    row = COMPANIES.get(sym) or INDEX.get(sym)
    if row is None:
        return pd.DataFrame()
    end = last_session(today)
    days = pd.bdate_range(end=end, periods=YEARS * 261, tz=TZ)
    market = _index_returns(len(days))
    if sym in INDEX:
        steps = market
    else:
        rng = np.random.default_rng(_seed(sym))
        own_vol = max(row["vol"] ** 2 - (row["beta"] * INDEX["^NSEI"]["vol"]) ** 2, 0.0001) ** 0.5
        own = rng.normal(0, own_vol / 252 ** 0.5, len(days))
        steps = row["beta"] * (market - market.mean()) + own - own.mean() + row["drift"] / 252
    close = np.exp(np.cumsum(steps))
    close = close / close[-1] * row["price"]

    rng = np.random.default_rng(_seed(sym + "-range"))
    spread = np.abs(rng.normal(0, row["vol"] / 252 ** 0.5, (2, len(days))))
    opening = np.concatenate([[close[0]], close[:-1]])
    frame = pd.DataFrame({
        "Open": opening,
        "High": np.maximum(opening, close) * (1 + spread[0] / 2),
        "Low": np.minimum(opening, close) * (1 - spread[1] / 2),
        "Close": close,
        "Volume": rng.integers(400_000, 1_600_000, len(days)),
    }, index=days).round({"Open": 2, "High": 2, "Low": 2, "Close": 2})
    frame.index.name = "Date"
    paid = dividends(ticker, today)
    frame["Dividends"] = paid.reindex(days).fillna(0.0) if len(paid) else 0.0
    frame["Stock Splits"] = 0.0
    return frame


def _ex_date(year: int, month: int, day: int) -> date:
    """The planned day, or the next weekday."""
    d = date(year, month, day)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d


def _amount(row: dict, rupees: float, years_ago: int) -> float:
    amount = rupees / (1 + row["growth"]) ** years_ago
    if row["cut"] is not None and years_ago >= row["cut"]:
        amount *= 2.0          # the dividend was twice as high before the cut
    return round(amount * 20) / 20


def dividend_plan(sym: str, today: date | None = None) -> list[tuple[date, float]]:
    """[(ex-date, rupees per share)] from the first year up to the end of next year."""
    row = COMPANIES.get(sym)
    if row is None:
        return []
    this_year = (today or date.today()).year
    out = []
    for year in range(this_year - YEARS + 1, this_year + 2):
        for month, day, rupees in row["div"]:
            out.append((_ex_date(year, month, day), _amount(row, rupees, max(this_year - year, 0))))
    return sorted(out)


def dividends(ticker: str, today: date | None = None) -> pd.Series:
    """Dividends whose ex-date has passed."""
    end = last_session(today)
    rows = [(d, a) for d, a in dividend_plan(symbol_of(ticker), today) if d <= end]
    index = pd.DatetimeIndex([pd.Timestamp(d, tz=TZ) for d, _ in rows], name="Date", tz=TZ)
    return pd.Series([a for _, a in rows], index=index, dtype=float, name="Dividends")


def next_dividend(sym: str, today: date | None = None) -> tuple[date, float] | None:
    day = today or date.today()
    return next(((d, a) for d, a in dividend_plan(sym, today) if d >= day), None)


def result_dates(sym: str, today: date | None = None) -> list[date]:
    """Quarterly result days: the last three years and the next two quarters."""
    if sym not in COMPANIES:
        return []
    day = today or date.today()
    offset = list(COMPANIES).index(sym) * 3
    out = []
    for year in range(day.year - 3, day.year + 2):
        for month in (1, 4, 7, 10):
            out.append(_ex_date(year, month, 12) + timedelta(days=offset))
    out = [d + timedelta(days=(7 - d.weekday()) % 7 if d.weekday() > 4 else 0) for d in out]
    past = [d for d in out if d < day]
    coming = [d for d in out if d >= day][:2]
    return past + coming
