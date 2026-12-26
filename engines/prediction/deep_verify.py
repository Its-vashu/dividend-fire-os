"""
DEEP-VERIFY: checks ONE stock against several sources, on demand.

WHY: every fact should be checked before real money goes in. The daily
deep_value_alert.py is a cheap SINGLE-SOURCE (yfinance) SCREEN — it can NOT see
news / fundamentals / a 2nd price source / a corp-action trap. This engine is the
reusable, code version of a manual deep check:
for ONE symbol it cross-checks, reads news + fundamentals, and lists downside, so
that nobody relies on a single yfinance number (Rule #66).

WHAT IT DOES (honest, Rule #65/#66):
  A. PRICE cross-check  : yfinance live  vs  jugaad-data NSE EOD  -> agree/disagree
                          + confidence; label FACT (2 src agree <1%) vs CLAIM (1 src).
  B. SPLIT discontinuity: yfinance split records are NOT trusted (the face-value trap,
                          Rule #66 #3). Raw-price test — a real N:1 split shows a ~Nx
                          drop on the ex-date; no drop = face-value mis-flag -> WARN.
                          Advisory only — NEVER re-bases the broker share count.
  C. NEWS scan          : news_catalyst_module (yfinance.news + Google RSS) +
                          news_exit CATASTROPHIC keywords (fraud/SEBI/probe/...) +
                          a SECTOR-HEADWIND keyword pass (LPG/under-recovery/margin
                          cut/Q1 weak) so it catches sector headwinds the price screen misses.
  D. FUNDAMENTALS       : yf.info PE/PB/ROE/yield/payout — each labeled CLAIM
                          (single-source; cross-check Screener for real money) +
                          yield-trap / payout>100% / below-book flags.
  E. DOWNSIDE markers   : 52W-low, 200-DMA distance, 60d swing-low, ATR bands —
                          plain price levels, NOT a bottom prediction (Rule #65). CMP is never assumed to be the floor.
  F. VERDICT            : CLEAN_LEAD / ADD_SMALL / WAIT / AVOID + a "what the daily
                          SCREEN could NOT see" section. The codes are internal;
                          the page shows them in plain words (shared/plain_words.py).

NOT a prediction, NOT a guarantee, makes NO direction/bottom call (Rule #65). Live
price = yfinance (Rule #1). Holdings/share-count = broker authority (Rule #66 #1).
This engine NEVER places an order.
ON-DEMAND only (the /verify route) — deliberately NOT in the unattended cron (news
RSS is flaky and must never block the daily job).

REUSES (one source of truth — does NOT reinvent):
  deep_value_alert: _assert_honest, conviction_for, yield_trap_veto, qty_for_fund,
                    compute_metrics, QUALITY_WHITELIST, UNPROVEN_ANCHOR, PENNY_FLOOR
  news_catalyst_module.calculate_news_score ; app.news_exit.CATASTROPHIC_KEYWORDS
"""
from __future__ import annotations

import os
import re
import sys
import json
from datetime import datetime, timedelta

import numpy as np
import yfinance as yf

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.market_data import fetch_history
from shared.plain_words import shown

# ---- reuse the daily engine's honest primitives (one source of truth) ----------
from engines.prediction.deep_value_alert import (
    _assert_honest, conviction_for, yield_trap_veto, qty_for_fund, compute_metrics,
    QUALITY_WHITELIST, UNPROVEN_ANCHOR, PENNY_FLOOR, _setup_base_rate, net_after_cost_pct,
)

# ---- constants ----------------------------------------------------------------
DEFAULT_FUND = 25000
PRICE_AGREE_PCT = 1.0          # <1% diff between 2 sources = FACT, else CLAIM
PRICE_MED_PCT = 3.0            # 1-3% = MED confidence, >3% = LOW (disagreement flag)
SPLIT_DROP_TOL = 0.20          # raw close must drop within 20% of 1/ratio for a "real" split
SWING_LOOKBACK = 60            # bars for the recent swing-low support marker

# Engine-boundary input validation (security, 28-Aug-2026).
#
# WHY THIS EXISTS: GET /verify/{symbol} (app/routes.py) validates the symbol before
# calling deep_verify() — but that validation lived ONLY at the route. Called directly
# (a future script, a second route, a REPL, a refactor that adds a caller), this
# function had no defence of its own. Proven exploitable: `deep_verify("..\\..\\..\\..\\
# holdings")` reached `write_json(output_path(f"deep_verify_{sym}.json", "signals"), ...)`
# unchanged (sym is only `.upper().strip()`'d — deep_verify.py's own historical bug,
# see below), which on Windows resolves outside outputs/signals/ entirely because a
# backslash is a path separator there though not in a URL.
#
# Same shape as the route's own check (app/routes.py page_verify) — real NSE/BSE tickers
# are uppercase alnum plus `&`, `.`, `-` (e.g. "M&M", "L&T", "BAJAJ-AUTO"), capped at 20
# chars. Kept as a SEPARATE copy deliberately: this is the engine's OWN defence, not a
# relay of the route's, so that it does not depend on any caller.
SAFE_SYMBOL_RE = re.compile(r"^[A-Z0-9&.\-]{1,20}$")
ATR_LOOKBACK = 14

# Sector / earnings headwind keywords — the bit the daily screen is blind to
# (e.g. OMC LPG under-recovery). Lower-cased match.
HEADWIND_KEYWORDS = [
    "under-recovery", "under recovery", "lpg", "marketing margin", "margin cut",
    "margin pressure", "q1 weak", "weak quarter", "profit fall", "profit drop",
    "profit decline", "guidance cut", "cut guidance", "downgrade", "windfall tax",
    "duty hike", "price cut", "subsidy", "loss in", "demand slump", "inventory loss",
]

# Positive corporate-action / catalyst keywords to track
# (buyback = company buying own shares = generally bullish / EPS-accretive; bonus,
# special dividend, big order win, capex, stake hike). INFO/positive flag — NOT a
# guaranteed edge (Rule #65). Buyback is the one people know least about.
POSITIVE_CATALYST_KEYWORDS = [
    "buyback", "buy-back", "buy back", "share repurchase", "bonus issue", "bonus share",
    "special dividend", "interim dividend", "stock split", "order win", "bags order",
    "wins order", "new order", "capex", "capacity expansion", "stake increase",
    "promoter buying", "record date", "rights issue", "upgrade to buy", "target raised",
]


# ----------------------------------------------------------------- pure fns (testable)
def price_reconcile(yf_px, nse_px, agree_pct: float = PRICE_AGREE_PCT,
                    med_pct: float = PRICE_MED_PCT) -> dict:
    """PURE. Cross-check two independent prices -> confidence + FACT/CLAIM label
    (Rule #66 #2). FACT only when both sources exist AND agree within agree_pct."""
    if yf_px is None and nse_px is None:
        return {"diff_pct": None, "confidence": "NONE", "label": "NO PRICE",
                "agree": False, "note": "neither source has a price"}
    if yf_px is None or nse_px is None:
        have = "yfinance" if yf_px is not None else "NSE EOD (jugaad)"
        return {"diff_pct": None, "confidence": "LOW", "label": "CLAIM (1 source)",
                "agree": False, "note": f"only {have} has a price, there is no second source"}
    yf_px, nse_px = float(yf_px), float(nse_px)
    base = (yf_px + nse_px) / 2.0
    diff = abs(yf_px - nse_px) / base * 100 if base else 0.0
    if diff < agree_pct:
        conf, label = "HIGH", "FACT (2 sources agree)"
    elif diff < med_pct:
        conf, label = "MED", "CLAIM (small disagreement)"
    else:
        conf, label = "LOW", "CLAIM (sources DISAGREE — verify)"
    return {"diff_pct": round(diff, 2), "confidence": conf, "label": label,
            "agree": diff < agree_pct,
            "note": f"yfinance {yf_px:.2f} vs NSE-EOD {nse_px:.2f} ({diff:.2f}% apart)"}


def split_is_suspect(ratio, prev_close, split_close, tol: float = SPLIT_DROP_TOL) -> bool:
    """PURE. Rule #66 #3 raw-price discontinuity test. A real N:1 split makes the raw
    close drop to ~prev/ratio on the ex-date. If the close did NOT drop ~Nx (it stayed
    near prev), the 'split' is likely a FACE-VALUE change mis-flagged as a price split —
    suspect (do NOT re-base holdings). Returns True = suspect."""
    try:
        ratio = float(ratio); prev = float(prev_close); cur = float(split_close)
    except (TypeError, ValueError):
        return False
    if ratio <= 1.0 or prev <= 0 or cur <= 0:
        return False
    expected = prev / ratio                      # where a REAL split should land
    # suspect if the actual close is far ABOVE the expected post-split level
    # (i.e. no ~Nx drop happened) -> closer to prev than to expected
    return cur > expected * (1 + tol) and abs(cur - prev) / prev < tol


def news_flags(news: dict, catastrophic: list, headwind: list, positive: list = None) -> dict:
    """PURE. From a calculate_news_score() dict, surface hard-veto + headwind + POSITIVE
    catalyst hits (buyback/bonus/order-win/special-dividend)
    over the recent headlines (the bit the daily SCREEN is blind to)."""
    news = news or {}
    positive = POSITIVE_CATALYST_KEYWORDS if positive is None else positive
    heads = [str(h.get("title", "")) for h in (news.get("recent_news") or [])]
    blob = " ".join(heads).lower()
    return {
        "sentiment": news.get("sentiment", "NEUTRAL"),
        "score": news.get("score", 0),
        "news_count": news.get("news_count", 0),
        "catastrophic": sorted({k for k in catastrophic if k in blob}),
        "sector_headwind": sorted({k for k in headwind if k in blob}),
        "positive_catalysts": sorted({k for k in positive if k in blob}),
        "top_headlines": heads[:5],
    }


def upcoming_dividend(ex_date_iso, amount, today_iso) -> dict:
    """PURE. Dividend ex-date awareness. HONEST framing
    (Rule #65): a calendar = entitlement + income timing + 'don't sell before record
    date', NOT a buy-before/sell-after profit edge (ex-date drops the price by ~the
    dividend mechanically)."""
    if not ex_date_iso:
        return {"ex_date": None, "days_to": None, "amount": amount, "status": "unknown",
                "note": "no ex-date found"}
    try:
        ex = datetime.strptime(str(ex_date_iso)[:10], "%Y-%m-%d")
        td = datetime.strptime(str(today_iso)[:10], "%Y-%m-%d")
    except ValueError:
        return {"ex_date": str(ex_date_iso)[:10], "days_to": None, "amount": amount,
                "status": "unknown", "note": ""}
    days = (ex - td).days
    if days >= 0:
        note = (f"ex-date in {days} days. Shares held before that date get the dividend (record-date "
                "rule). On the ex-date the price usually drops by about the same amount.")
        status = "upcoming"
    else:
        note = f"the ex-date was {abs(days)} days ago"
        status = "past"
    return {"ex_date": str(ex_date_iso)[:10], "days_to": days,
            "amount": round(float(amount), 2) if amount else None, "status": status, "note": note}


def fundamentals_flags(info: dict) -> dict:
    """PURE. yf.info fundamentals as labeled CLAIMs (single-source) + risk flags.
    Never presented as FACT — cross-check Screener for a real-money decision (Rule #66)."""
    info = info or {}

    def g(*keys):
        for k in keys:
            v = info.get(k)
            if isinstance(v, (int, float)):
                return float(v)
        return None

    pe = g("trailingPE")
    pb = g("priceToBook")
    roe = g("returnOnEquity")
    dy = g("dividendYield")
    payout = g("payoutRatio")
    de = g("debtToEquity")
    # yfinance dividendYield is sometimes a fraction (0.05) and sometimes a percent (5.0)
    dy_pct = (dy * 100 if dy is not None and dy < 1 else dy) if dy is not None else None
    payout_pct = (payout * 100 if payout is not None and payout < 5 else payout) if payout is not None else None
    roe_pct = (roe * 100 if roe is not None and abs(roe) < 5 else roe) if roe is not None else None
    flags = []
    if pb is not None and pb < 1:
        flags.append("below book (P/B<1) — value cushion")
    if payout_pct is not None and payout_pct > 100:
        flags.append(f"payout {payout_pct:.0f}% > 100% — dividend unsustainable")
    if de is not None and de > 150:
        flags.append(f"high debt (D/E {de:.0f})")
    return {
        "pe": round(pe, 2) if pe is not None else None,
        "pb": round(pb, 2) if pb is not None else None,
        "roe_pct": round(roe_pct, 1) if roe_pct is not None else None,
        "div_yield_pct": round(dy_pct, 2) if dy_pct is not None else None,
        "payout_pct": round(payout_pct, 0) if payout_pct is not None else None,
        "debt_to_equity": round(de, 0) if de is not None else None,
        "flags": flags,
        "label": "CLAIM (yfinance only, so compare with Screener before you rely on it)",
    }


def reconcile_fundamentals(yf_f: dict, sc_f: dict, tol_pct: float = 15.0) -> dict:
    """PURE. Cross-check yfinance fundamentals against Screener (Rule #66 — yfinance
    free is flaky; e.g. dividendYield often None). For each shared metric: 2-source
    agree (<=tol%) -> FACT (averaged); disagree -> prefer Screener (authoritative
    fundamentals) + flag; only-one -> that source CLAIM. ROCE comes only from Screener.
    Recomputes the risk flags from the MERGED values."""
    yf_f = dict(yf_f or {})
    sc_f = sc_f or {}
    merged = dict(yf_f)
    cross = []
    for k in ("pe", "pb", "roe_pct", "div_yield_pct"):
        a, b = yf_f.get(k), sc_f.get(k)
        if a is not None and b is not None:
            base = (abs(a) + abs(b)) / 2 or 1.0
            if abs(a - b) / base * 100 <= tol_pct:
                merged[k] = round((a + b) / 2, 2)
                cross.append(f"{k}: 2-source agree (yf {a} / screener {b})")
            else:
                merged[k] = b
                cross.append(f"{k}: DISAGREE yf {a} vs screener {b} -> using Screener")
        elif b is not None:
            merged[k] = b
            cross.append(f"{k}: only Screener ({b})")
        elif a is not None:
            cross.append(f"{k}: only yfinance ({a})")
    if sc_f.get("roce_pct") is not None:
        merged["roce_pct"] = sc_f["roce_pct"]
    # recompute flags from merged values (pb/payout/debt)
    flags = []
    if merged.get("pb") is not None and merged["pb"] < 1:
        flags.append("below book (P/B<1) — value cushion")
    if merged.get("payout_pct") is not None and merged["payout_pct"] > 100:
        flags.append(f"payout {merged['payout_pct']:.0f}% > 100% — dividend unsustainable")
    if merged.get("debt_to_equity") is not None and merged["debt_to_equity"] > 150:
        flags.append(f"high debt (D/E {merged['debt_to_equity']:.0f})")
    if sc_f.get("pledge_flag"):
        merged["pledge_flag"] = True
        merged["pledge_note"] = sc_f.get("pledge_note", "")
        flags.append(merged["pledge_note"] or "high promoter pledge — value-trap risk")
    else:
        merged["pledge_flag"] = False
    merged["flags"] = flags
    merged["cross_check"] = cross
    merged["two_source"] = bool(sc_f.get("_raw_count"))
    merged["label"] = ("FACT (yfinance + Screener cross-checked, Rule #66)" if sc_f.get("_raw_count")
                       else "CLAIM (yfinance single-source — Screener fetch failed; cross-check manually)")
    return merged


def downside_markers(close, high, low=None) -> dict:
    """PURE. Accumulate-on-weakness markers — NOT a bottom prediction (Rule #65)."""
    close = np.asarray(close, dtype=float)
    high = np.asarray(high, dtype=float)
    cmp_ = float(close[-1])
    low_52w = float(np.min(close[-252:])) if len(close) >= 252 else float(np.min(close))
    ma200 = float(np.mean(close[-200:])) if len(close) >= 200 else float(np.mean(close))
    swing_low = float(np.min(close[-SWING_LOOKBACK:])) if len(close) >= SWING_LOOKBACK else low_52w
    # simple ATR (true range avg) for volatility-scaled watch bands
    atr = None
    if low is not None and len(close) > ATR_LOOKBACK:
        low = np.asarray(low, dtype=float)
        tr = np.maximum(high[1:] - low[1:],
                        np.maximum(np.abs(high[1:] - close[:-1]),
                                   np.abs(low[1:] - close[:-1])))
        atr = float(np.mean(tr[-ATR_LOOKBACK:]))
    return {
        "cmp": round(cmp_, 2),
        "low_52w": round(low_52w, 2),
        "dist_to_52w_low_pct": round((cmp_ / low_52w - 1) * 100, 1) if low_52w else None,
        "ma200": round(ma200, 2),
        "dist_to_200ma_pct": round((cmp_ / ma200 - 1) * 100, 1) if ma200 else None,
        "swing_low_60d": round(swing_low, 2),
        "atr_band_1": round(cmp_ - atr, 2) if atr else None,
        "atr_band_2": round(cmp_ - 2 * atr, 2) if atr else None,
        "note": "past price levels; the price can fall below all of them",
    }


def rsi14(close, period: int = 14):
    """PURE. Classic RSI over the last `period` bars (simple gain/loss average). None if
    not enough data. avg_loss==0 -> 100. INFO ONLY — RSI-timing is directional (~50% OOS,
    Rule #65), never a standalone buy/sell signal here."""
    close = np.asarray(close, dtype=float)
    if len(close) < period + 1:
        return None
    d = np.diff(close[-(period + 1):])
    gain = float(d[d > 0].sum()) / period
    loss = float(-d[d < 0].sum()) / period
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    rs = gain / loss
    return round(100 - 100 / (1 + rs), 1)


def rsi_info(close) -> dict:
    """PURE. RSI value + zone, framed honestly as INFO (not a signal)."""
    r = rsi14(close)
    if r is None:
        return {"rsi": None, "zone": "n/a", "note": "not enough data"}
    if r >= 70:
        zone, base = "overbought", "RSI>70 — extended up"
    elif r <= 30:
        zone, base = "oversold", "RSI<30 — beaten down"
    else:
        zone, base = "neutral", "RSI neutral"
    return {"rsi": r, "zone": zone,
            "note": f"{base} (information only: trading on RSI did no better than a coin flip in our test)"}


def reference_links(sym: str) -> dict:
    """External free chart/reference deep-links for the symbol (TradingView for charts,
    Chartink for technical screening, Screener for fundamentals, NSE official)."""
    return {
        "tradingview": f"https://www.tradingview.com/chart/?symbol=NSE:{sym}",
        "chartink": f"https://chartink.com/stocks/{sym}.html",
        "screener": f"https://www.screener.in/company/{sym}/consolidated/",
        "nse": f"https://www.nseindia.com/get-quote/equity?symbol={sym}",
        "tickertape": f"https://www.tickertape.in/stocks/?s={sym}",
    }


def classify_verdict(price: dict, news: dict, funda: dict, *, above_200ma: bool,
                     in_whitelist: bool, falling_knife: bool) -> tuple[str, list]:
    """PURE. Combine the checks into a verdict + the honest 'why' bullets. Conservative:
    any catastrophic news = AVOID; sector headwind or sources-disagree = WAIT."""
    why = []
    if news.get("catastrophic"):
        why.append(f"catastrophic news: {', '.join(news['catastrophic'])}")
        return "AVOID", why
    if price.get("confidence") == "LOW":
        why.append("the price sources disagree or the second one is missing")
        verdict = "WAIT"
    elif news.get("sector_headwind"):
        why.append(f"sector/earnings headwind: {', '.join(news['sector_headwind'])}")
        verdict = "WAIT"
    elif falling_knife:
        why.append("far below its 200-day average, high risk")
        verdict = "ADD_SMALL"
    elif in_whitelist and above_200ma:
        why.append("on the 20-name list and above its 200-day average")
        verdict = "CLEAN_LEAD"
    elif in_whitelist:
        why.append("on the 20-name list, below its 200-day average")
        verdict = "ADD_SMALL"
    else:
        why.append("not on the 20-name list")
        verdict = "WAIT"
    if news.get("sentiment") in ("STRONG_NEGATIVE",):
        why.append("news sentiment strongly negative")
        if verdict == "CLEAN_LEAD":
            verdict = "ADD_SMALL"
    for f in funda.get("flags", []):
        if "unsustainable" in f:
            why.append(f)
            verdict = "WAIT"
    return verdict, why


# ----------------------------------------------------------------- network helpers
def _yf_live_price(sym: str):
    try:
        return float(yf.Ticker(f"{sym}.NS").fast_info.last_price)
    except Exception:
        return None


def _nse_eod_close(sym: str):
    """Independent NSE EOD close via jugaad-data (depository-fed). nse_eq (live) is
    unreliable in cloud/foreign IPs (Rule #66) — jugaad EOD is the genuine 2nd source."""
    try:
        from jugaad_data.nse import stock_df
        end = datetime.now().date()
        start = end - timedelta(days=10)
        df = stock_df(symbol=sym, from_date=start, to_date=end, series="EQ")
        if df is not None and len(df):
            return float(df.iloc[-1]["CLOSE"])
    except Exception:
        pass
    return None


def _yf_history(sym: str):
    """Validated history for the split discontinuity test + downside markers.

    Two flags here matter and must stay explicit (M4):
      * auto_adjust=False — the split/dividend discontinuity test (Rule #66 #3) and the
        rupee-level downside markers must see the vendor's own OHLC. Letting this default
        to True would silently dividend-back-adjust every close and re-price every
        number this engine shows.
      * actions=True — keeps the 'Dividends' and 'Stock Splits' columns that
        `_split_check` reads. They are deliberately NOT in `required`: a 0.0 dividend
        on an ordinary day is the normal case, not corrupt data, so no row may be
        dropped because of them, and clean_ohlcv only ever drops ROWS — never columns.
    min_rows=200: every consumer that computes anything off this frame needs >=200 bars
    (MA200 / 52W low / RSI / 1y return). Below that there is nothing to compute.
    """
    return fetch_history(sym, period="5y", required=("Close",), min_rows=200,
                         auto_adjust=False, actions=True)


def _yf_info(sym: str) -> dict:
    try:
        return yf.Ticker(f"{sym}.NS").info or {}
    except Exception:
        return {}


def _ex_dividend_date(sym: str, info: dict):
    """Ex-dividend date — prefer yfinance .calendar (reliable) over the flaky
    .info['exDividendDate']. Returns 'YYYY-MM-DD' or None."""
    try:
        cal = yf.Ticker(f"{sym}.NS").calendar
        ex = None
        if isinstance(cal, dict):
            ex = cal.get("Ex-Dividend Date")
        elif cal is not None and "Ex-Dividend Date" in getattr(cal, "index", []):
            ex = cal.loc["Ex-Dividend Date"][0]
        if ex:
            return str(ex)[:10]
    except Exception:
        pass
    ex_ts = (info or {}).get("exDividendDate")
    if ex_ts:
        try:
            return datetime.utcfromtimestamp(int(ex_ts)).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError, OverflowError):
            return str(ex_ts)[:10] if isinstance(ex_ts, str) else None
    return None


def _screener_fundamentals(sym: str) -> dict:
    """Independent fundamentals from Screener.in public company page (Rule #66 2nd
    source — yfinance.info routinely returns None for yield/ROCE). Parses the
    top-ratios block (Stock P/E, Book Value, Dividend Yield, ROCE, ROE, Current Price)
    and derives P/B. Defensive: any failure -> {} (deep_verify keeps the yfinance CLAIM)."""
    out, html = {}, ""
    try:
        import re
        import requests
        for path in ("consolidated/", ""):
            url = f"https://www.screener.in/company/{sym}/{path}"
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (deep-verify research)"}, timeout=12)
            if r.status_code != 200:
                continue
            html = r.text
            pairs = re.findall(
                r'<span class="name">\s*([^<]+?)\s*</span>.*?<span class="number">\s*([\d.,]+)\s*</span>',
                html, re.S)
            for name, num in pairs:
                out.setdefault(name.strip(), num.replace(",", ""))
            if out:
                break
    except Exception:
        return {}

    def f(*keys):
        for k in keys:
            if k in out:
                try:
                    return float(out[k])
                except ValueError:
                    return None
        return None

    # promoter-pledge veto (value-trap killer): Screener pre-computes a
    # "high pledged promoter holding" CON when it's notable — that phrase is the reliable
    # signal (Rule #66: don't fabricate an exact % we can't trust). Most PSU/large-cap
    # whitelist names are pledge-free, so this rarely fires but is a real safety net.
    import re as _re
    low = (html or "").lower()
    pledge_flag = "high pledg" in low
    pledge_note = ""
    if pledge_flag:
        m = _re.search(r'pledg\w*[^0-9%]{0,25}([\d.]+)\s*%', low)
        pledge_note = (f"Screener: HIGH pledged promoter holding (~{m.group(1)}%) — value-trap risk"
                       if m else "Screener: HIGH pledged promoter holding — value-trap risk")

    cp, bv = f("Current Price"), f("Book Value")
    return {
        "pe": f("Stock P/E"),
        "pb": round(cp / bv, 2) if (cp and bv) else None,
        "book_value": bv,
        "div_yield_pct": f("Dividend Yield"),
        "roce_pct": f("ROCE"),
        "roe_pct": f("ROE"),
        "current_price": cp,
        "pledge_flag": pledge_flag,
        "pledge_note": pledge_note,
        "_raw_count": len(out),
    }


def _split_check(h) -> dict:
    """Run the raw-price discontinuity test over any splits in the history window."""
    suspects = []
    try:
        if h is None or "Stock Splits" not in h:
            return {"suspect": False, "splits": [], "note": "no split data"}
        sp = h["Stock Splits"]
        sp = sp[sp > 0]
        close = h["Close"]
        for dt, ratio in sp.items():
            loc = close.index.get_loc(dt)
            if isinstance(loc, slice) or loc < 1:
                continue
            prev_c = float(close.iloc[loc - 1])
            cur_c = float(close.iloc[loc])
            if split_is_suspect(ratio, prev_c, cur_c):
                suspects.append({"date": str(dt)[:10], "ratio": float(ratio),
                                 "prev_close": round(prev_c, 2), "split_close": round(cur_c, 2)})
    except Exception:
        pass
    return {
        "suspect": bool(suspects),
        "splits": suspects,
        "note": ("yfinance split record SUSPECT (no ~Nx raw-price drop = likely face-value "
                 "split mis-flag). NSE corp-actions pe verify; broker share-count = authority "
                 "(Rule #66 #1) — engine NEVER re-bases holdings."
                 if suspects else "splits look like real price splits (or none)"),
    }


# ----------------------------------------------------------------- orchestrator
def deep_verify(symbol: str, fund: float = DEFAULT_FUND) -> dict:
    """Network entrypoint: multi-source deep-verify ONE symbol. Degrades gracefully —
    a dead source becomes a CLAIM/None + note, never a crash (Rule #30).

    SECURITY: `sym` is validated against SAFE_SYMBOL_RE before anything else runs — no
    network call, no write — so this function is safe to call directly, not only
    through the (already-validated) HTTP route. See the constant's docstring above for
    the incident this closes. Returns the same graceful `{"error": ...}` shape
    app/routes.py's own except-wrapper uses, rather than raising, matching this
    function's existing Rule #30 "never crash the caller" contract.
    """
    sym = (symbol or "").upper().strip().replace(".NS", "")
    if not SAFE_SYMBOL_RE.fullmatch(sym):
        return {"error": f"invalid symbol: {symbol!r}", "symbol": sym}
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    yf_px = _yf_live_price(sym)
    nse_px = _nse_eod_close(sym)
    price = price_reconcile(yf_px, nse_px)

    h = _yf_history(sym)
    split = _split_check(h)
    info = _yf_info(sym)
    funda = reconcile_fundamentals(fundamentals_flags(info), _screener_fundamentals(sym))

    # news (the traders-grade catalyst scan)
    try:
        from engines.data.news_catalyst_module import calculate_news_score
        raw_news = calculate_news_score(sym, info)
    except Exception:
        raw_news = {}
    try:
        from app.news_exit import CATASTROPHIC_KEYWORDS
    except Exception:
        CATASTROPHIC_KEYWORDS = ["fraud", "scam", "probe", "default", "delisting"]
    news = news_flags(raw_news, CATASTROPHIC_KEYWORDS, HEADWIND_KEYWORDS)

    # dividend ex-date awareness (entitlement/timing — NOT a capture edge, Rule #65)
    dividend = upcoming_dividend(_ex_dividend_date(sym, info), info.get("lastDividendValue"), ts[:10])

    # metrics / downside / conviction (reuse the daily engine's honest math)
    cmp_ = yf_px
    above_200ma = False
    falling_knife = False
    downside = {}
    metrics = {}
    rsi = {"rsi": None, "zone": "n/a", "note": "not enough data"}
    if h is not None and len(h) >= 200:
        close = h["Close"].values.astype(float)
        high = h["High"].values.astype(float)
        low = h["Low"].values.astype(float) if "Low" in h else None
        metrics = compute_metrics(close, high)
        cmp_ = metrics["cmp"]
        above_200ma = metrics["above_200ma"]
        falling_knife = metrics["pct_vs_200ma"] < -25.0
        downside = downside_markers(close, high, low)
        rsi = rsi_info(close)

    in_wl = sym in QUALITY_WHITELIST
    conv = conviction_for(sym, {}, _setup_base_rate(), QUALITY_WHITELIST, above_200ma=above_200ma)

    # yield-trap veto (reuse) using yf yield + 1y return
    ret_1y = None
    if h is not None and len(h) >= 252:
        try:
            ret_1y = round((float(h["Close"].iloc[-1]) / float(h["Close"].iloc[-252]) - 1) * 100, 1)
        except Exception:
            ret_1y = None
    vetoed, vreason = yield_trap_veto(funda.get("div_yield_pct"), ret_1y)

    verdict, why = classify_verdict(price, news, funda, above_200ma=above_200ma,
                                    in_whitelist=in_wl, falling_knife=falling_knife)
    if vetoed:
        verdict, why = "AVOID", [vreason] + why
    # promoter-pledge veto: a beaten-down stock + rising pledge = classic
    # value trap. Downgrade any positive verdict to WAIT (never lead with a pledged name).
    if funda.get("pledge_flag") and verdict != "AVOID":
        why.insert(0, funda.get("pledge_note") or "high promoter pledge — value-trap risk")
        if verdict in ("CLEAN_LEAD", "ADD_SMALL"):
            verdict = "WAIT"

    shares, cost = qty_for_fund(fund, cmp_) if cmp_ else (0, 0.0)

    what_screen_missed = []
    if news.get("catastrophic") or news.get("sector_headwind"):
        what_screen_missed.append("NEWS: " + ", ".join(news.get("catastrophic", []) + news.get("sector_headwind", [])))
    if funda.get("flags"):
        what_screen_missed.append("FUNDAMENTALS: " + "; ".join(funda["flags"]))
    if price.get("confidence") in ("LOW", "MED"):
        what_screen_missed.append("PRICE: " + price.get("note", ""))
    if split.get("suspect"):
        what_screen_missed.append("SPLIT: " + split["note"])
    if news.get("positive_catalysts"):
        what_screen_missed.append("POSITIVE catalyst: " + ", ".join(news["positive_catalysts"]))
    if dividend.get("status") == "upcoming" and dividend.get("days_to") is not None:
        what_screen_missed.append(f"DIVIDEND: ex-date in {dividend['days_to']} days")
    if not what_screen_missed:
        what_screen_missed.append("nothing new: news, fundamentals and price check are clean")

    out = {
        "symbol": sym,
        "generated": ts,
        "fund": fund,
        "cmp": cmp_,
        "verdict": verdict,
        "why": why,
        "conviction_pct": conv["conviction_pct"],
        "validated_setup": conv["validated"],
        "in_whitelist": in_wl,
        "above_200ma": above_200ma,
        "falling_knife": falling_knife,
        "price": price,
        "split_check": split,
        "news": news,
        "fundamentals": funda,
        "downside": downside,
        "dividend": dividend,
        "rsi": rsi,
        "references": reference_links(sym),
        "ret_1y_pct": ret_1y,
        "qty_for_fund": shares,
        "cost_for_fund": cost,
        "net_after_cost_pct": net_after_cost_pct(3.0),
        "what_screen_missed": what_screen_missed,
        "sources": {"price": "yfinance + jugaad-data NSE EOD", "news": "yfinance.news + Google RSS",
                    "fundamentals": "yfinance.info (CLAIM, cross-check Screener)"},
        "honesty": {"no_direction_claim_rule65": True, "broker_is_holdings_authority_rule66": True,
                    "paper_only_rule57": True, "multi_source_rule66": price.get("agree", False)},
        "disclaimer": ("A check of public data, not advice, not a prediction and not a guarantee. A clean "
                       "result only means that these checks found nothing. Fundamentals come from one "
                       "free source, so compare them with the company's filings. Your broker is the "
                       "authority on how many shares you own."),
    }
    _assert_honest(out)
    write_json(output_path(f"deep_verify_{sym}.json", "signals"), out)
    return out


def verify_top(n: int = 3, fund: float = DEFAULT_FUND) -> dict | None:
    """Deep-verify the TOP N picks from deep_value_alert.json (buy_now first, then watch)
    and write outputs/signals/deep_verify_top.json = {generated, from_screen, picks:[...]},
    so the brief relays a MULTI-SOURCE check for EVERY stock it names, not just the first
    (otherwise picks #2-N reach the phone SINGLE-SOURCE yfinance = Rule #66
    gap). Cron-safe: caller wraps in '|| true'."""
    dv_path = os.path.join(_ROOT, "outputs", "signals", "deep_value_alert.json")
    try:
        dv = json.load(open(dv_path, encoding="utf-8"))
    except Exception:
        return None
    seen, syms = set(), []
    for p in (dv.get("buy_now") or []) + (dv.get("watch") or []):
        s = p.get("symbol")
        if s and s not in seen:
            seen.add(s)
            syms.append(s)
        if len(syms) >= n:
            break
    if not syms:
        return None
    picks = [deep_verify(s, fund) for s in syms]
    doc = {"generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "from_screen": syms, "picks": picks}
    write_json(output_path("deep_verify_top.json", "signals"), doc)
    return doc


def _print(out: dict) -> None:
    print("=" * 92)
    print(f"DEEP-VERIFY {out['symbol']}  (live {out['generated']} IST)  fund Rs {out['fund']:,.0f}")
    print("=" * 92)
    p = out["price"]
    print(f"PRICE   : Rs {out.get('cmp')}  [{p['label']}, {p['confidence']}]  {p['note']}")
    print(f"RESULT  : {shown(out['verdict'])}")
    for w in out["why"]:
        print(f"   - {w}")
    n = out["news"]
    print(f"NEWS    : {n['sentiment']} (score {n['score']}, {n['news_count']} items)"
          + (f"  CATASTROPHIC={n['catastrophic']}" if n["catastrophic"] else "")
          + (f"  HEADWIND={n['sector_headwind']}" if n["sector_headwind"] else ""))
    f = out["fundamentals"]
    print(f"FUNDA   : PE {f['pe']} | PB {f['pb']} | ROE {f['roe_pct']}% | yield {f['div_yield_pct']}% "
          f"| payout {f['payout_pct']}%  ({f['label']})")
    if f["flags"]:
        print(f"   flags: {'; '.join(f['flags'])}")
    if out["split_check"]["suspect"]:
        print(f"SPLIT   : ⚠ {out['split_check']['note']}")
    d = out.get("downside") or {}
    if d:
        print(f"DOWNSIDE: 52W-low {d.get('low_52w')} | vs200MA {d.get('dist_to_200ma_pct')}% | "
              f"60d swing-low {d.get('swing_low_60d')}  ({d['note']})")
    print(f"QTY     : {out['qty_for_fund']} sh ~Rs {out['cost_for_fund']:,.0f} (round-down)")
    print("SCREEN MISSED:", "; ".join(out["what_screen_missed"]))
    print("\n" + out["disclaimer"])


def main():
    args = sys.argv[1:]
    if args and args[0] in ("--top", "top"):
        doc = verify_top()
        if doc and doc.get("picks"):
            for p in doc["picks"]:
                _print(p)
        else:
            print("deep-verify --top: no pick in deep_value_alert.json")
        return
    sym = args[0] if args else "ONGC"
    _print(deep_verify(sym))


if __name__ == "__main__":
    main()
