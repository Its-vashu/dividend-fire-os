"""
Offline stand-in for the yfinance package, used only by the demo.

scripts/demo.py puts this folder first on PYTHONPATH, so `import yfinance` finds this file and
the engines read the made-up market in market.py. Only the calls this project uses are here.
A ticker that is not in the made-up market gives empty data, like an unknown ticker does.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd

import market

__version__ = "demo"

_DAYS = {"d": 1, "wk": 7, "mo": 30.5, "y": 365.25}


def _start_of(period: str, end: pd.Timestamp) -> pd.Timestamp | None:
    """First day of a yfinance period such as '6mo'. None means the whole history."""
    if period == "ytd":
        return pd.Timestamp(year=end.year, month=1, day=1, tz=end.tz)
    for unit in ("wk", "mo", "d", "y"):
        if period.endswith(unit) and period[:-len(unit)].isdigit():
            return end - timedelta(days=int(period[:-len(unit)]) * _DAYS[unit])
    return None


def _day(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize(market.TZ) if stamp.tzinfo is None else stamp.tz_convert(market.TZ)


class Ticker:
    def __init__(self, ticker: str, *args, **kwargs):
        self.ticker = ticker
        self._symbol = market.symbol_of(ticker)
        self._row = market.COMPANIES.get(self._symbol)

    # ---- prices
    def history(self, period="1mo", interval="1d", start=None, end=None, **kwargs):
        frame = market.price_history(self.ticker)
        if frame.empty:
            return frame
        if start is not None:
            frame = frame[frame.index >= _day(start)]
        elif period:
            first = _start_of(period, frame.index[-1])
            if period.endswith("d") and period[:-1].isdigit():
                frame = frame.tail(int(period[:-1]))      # "5d" means five sessions
            elif first is not None:
                frame = frame[frame.index >= first]
        if end is not None:
            frame = frame[frame.index < _day(end)]
        if interval in ("1wk", "1mo"):
            rule = {"1wk": "W-MON", "1mo": "MS"}[interval]
            frame = frame.resample(rule, label="left", closed="left").agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last",
                 "Volume": "sum", "Dividends": "sum", "Stock Splits": "sum"}).dropna()
        return frame

    @property
    def fast_info(self):
        frame = market.price_history(self.ticker)
        if frame.empty:
            raise KeyError(f"{self.ticker} is not part of the demo market")
        year = frame["Close"].tail(252)
        return SimpleNamespace(last_price=float(frame["Close"].iloc[-1]),
                               previous_close=float(frame["Close"].iloc[-2]),
                               year_high=float(year.max()), year_low=float(year.min()),
                               currency="INR")

    # ---- dividends and events
    @property
    def dividends(self):
        return market.dividends(self.ticker)

    @property
    def splits(self):
        return pd.Series(dtype=float, name="Stock Splits",
                         index=pd.DatetimeIndex([], tz=market.TZ, name="Date"))

    @property
    def calendar(self):
        coming = market.next_dividend(self._symbol)
        if coming is None:
            return {}
        today = datetime.now().date()
        return {"Ex-Dividend Date": coming[0],
                "Dividend Date": coming[0] + timedelta(days=20),
                "Earnings Date": [d for d in market.result_dates(self._symbol) if d >= today][:1]}

    def get_earnings_dates(self, limit=12, **kwargs):
        days = sorted(market.result_dates(self._symbol), reverse=True)[:limit]
        index = pd.DatetimeIndex([pd.Timestamp(d, tz=market.TZ) + timedelta(hours=17) for d in days],
                                 name="Earnings Date", tz=market.TZ)
        return pd.DataFrame({"EPS Estimate": None, "Reported EPS": None, "Surprise(%)": None}, index=index)

    @property
    def news(self):
        return []

    # ---- company facts
    @property
    def info(self):
        row = self._row
        if row is None:
            return {}
        coming = market.next_dividend(self._symbol)
        equity = row["profit"][0] / 0.17
        year = market.price_history(self.ticker)["Close"].tail(252)
        rate = sum(rupees for _, _, rupees in row["div"])
        return {
            "symbol": self.ticker, "longName": row["name"], "shortName": row["name"],
            "sector": row["sector"], "industry": row["industry"], "currency": "INR",
            "currentPrice": row["price"], "regularMarketPrice": row["price"],
            "fiftyTwoWeekHigh": float(year.max()), "fiftyTwoWeekLow": float(year.min()),
            "trailingEps": row["eps"], "trailingPE": round(row["price"] / row["eps"], 2),
            "returnOnEquity": 0.17, "profitMargins": 0.14, "debtToEquity": row["debt"] * 100,
            "marketCap": row["profit"][0] / row["eps"] * row["price"] * market.CRORE,
            "beta": row["beta"], "totalCash": equity * 0.15 * market.CRORE,
            "dividendRate": rate, "dividendYield": round(rate / row["price"] * 100, 2),
            "payoutRatio": round(rate / row["eps"], 3),
            "lastDividendValue": coming[1], "exDividendDate": int(pd.Timestamp(coming[0]).timestamp()),
        }

    def get_info(self):
        return self.info

    def _statement(self, rows: dict) -> pd.DataFrame:
        """yfinance layout: one row per item, one column per year, newest first."""
        if self._row is None:
            return pd.DataFrame()
        last = datetime.now().year - (1 if datetime.now().month < 6 else 0)
        years = [pd.Timestamp(year=last - i, month=3, day=31) for i in range(4)]
        return pd.DataFrame({y: {k: v[i] * market.CRORE for k, v in rows.items()}
                             for i, y in enumerate(years)})

    @property
    def income_stmt(self):
        if self._row is None:
            return pd.DataFrame()
        profit = self._row["profit"]
        interest = [p * self._row["debt"] * 0.35 + 5 for p in profit]
        return self._statement({"Net Income": profit, "Interest Expense": interest,
                                "EBIT": [p * 1.33 + i for p, i in zip(profit, interest)],
                                "Total Revenue": [p / 0.14 for p in profit]})

    @property
    def cashflow(self):
        if self._row is None:
            return pd.DataFrame()
        profit = self._row["profit"]
        return self._statement({"Operating Cash Flow": [p * 1.2 for p in profit],
                                "Free Cash Flow": [p * 0.7 for p in profit]})

    @property
    def balance_sheet(self):
        if self._row is None:
            return pd.DataFrame()
        equity = [p / 0.17 for p in self._row["profit"]]
        debt = equity[0] * self._row["debt"]
        return self._statement({"Stockholders Equity": equity,
                                "Total Debt": [debt * (0.97 ** i) for i in range(4)]})


def download(tickers, group_by="column", **kwargs):
    """Many tickers in one frame, with the ticker as the outer or the inner column level."""
    names = tickers.split() if isinstance(tickers, str) else list(tickers)
    kwargs = {k: v for k, v in kwargs.items() if k in ("period", "interval", "start", "end")}
    frames = {t: Ticker(t).history(**kwargs) for t in names}
    frames = {t: f.drop(columns=["Dividends", "Stock Splits"]) for t, f in frames.items() if len(f)}
    if not frames:
        return pd.DataFrame()
    joined = pd.concat(frames, axis=1)
    return joined if group_by == "ticker" else joined.swaplevel(axis=1).sort_index(axis=1)
