"""
HOLDING ACTION ENGINE — the daily check of every holding.

WHY: the daily flow stopped at "health
shown on a page". This gives every held stock ONE state per day from fixed rules, so
nothing is overlooked:

  REVIEW        — catastrophic news OR deep below the 200-DMA (falling knife): look NOW
  DIVIDEND-HOLD — ex-date within the window
  TRIM          — single-stock weight over the concentration cap (risk)
  HOLD          — no flag

The codes are internal; people see them in plain words (shared/plain_words.py). They are
never an auto-sell, never advice and never a price/direction call (Rule #65/#57). Holdings come from the
broker-truth store (Rule #66). Reuses data the system already produces (live price,
200-DMA, ex-date). Pure decide_action() is unit-tested; build() is the network shell.
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import output_path, write_json
from shared.plain_words import shown, shown_counts

TRIM_PCT = 15.0          # single-stock weight over this = concentration risk -> TRIM
KNIFE_PCT = -25.0        # this far below the 200-DMA = falling knife -> REVIEW
DIV_WINDOW = 7           # ex-date within this many days -> DIVIDEND-HOLD
MIN_BARS = 30            # fewest clean bars before we will price a holding at all
MA200_BARS = 200         # a "200-DMA" means 200 bars. Fewer -> no MA, never a short mean.


# ----------------------------------------------------------------- pure core
def decide_action(*, weight_pct, below_200ma, pct_vs_200ma, catastrophic,
                  ex_date_days, trim_pct: float = TRIM_PCT, knife_pct: float = KNIFE_PCT,
                  div_window: int = DIV_WINDOW) -> tuple[str, list]:
    """PURE. ONE verdict per holding from rule-based hygiene (no prediction, Rule #65).
    Priority: REVIEW(danger) > DIVIDEND-HOLD > TRIM > HOLD."""
    reasons = []
    catastrophic = catastrophic or []
    if catastrophic:
        reasons.append("catastrophic news: " + ", ".join(catastrophic))
        return "REVIEW", reasons
    if below_200ma and pct_vs_200ma is not None and pct_vs_200ma <= knife_pct:
        reasons.append(f"{abs(pct_vs_200ma):.1f}% below its 200-day average (limit: {abs(knife_pct):g}%)")
        return "REVIEW", reasons
    if ex_date_days is not None and 0 <= ex_date_days <= div_window:
        reasons.append(f"ex-date in {ex_date_days} days: shares held before it get the dividend")
        if weight_pct and weight_pct > trim_pct:
            reasons.append(f"weight {weight_pct:.1f}% is also above the {trim_pct:g}% limit for one stock")
        return "DIVIDEND-HOLD", reasons
    if weight_pct and weight_pct > trim_pct:
        reasons.append(f"weight {weight_pct:.1f}% is above the {trim_pct:g}% limit for one stock")
        return "TRIM", reasons
    if below_200ma:
        reasons.append(f"{abs(pct_vs_200ma):.1f}% below its 200-day average, no other flag")
        return "HOLD", reasons
    reasons.append("above its 200-day average, no flag")
    return "HOLD", reasons


def summarize(rows: list) -> dict:
    """PURE. Counts + the action list, REVIEW/TRIM first (the actionable bit)."""
    order = {"REVIEW": 0, "DIVIDEND-HOLD": 1, "TRIM": 2, "HOLD": 3}
    rows = sorted(rows, key=lambda r: order.get(r.get("action"), 9))
    counts = {}
    for r in rows:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    return {"counts": counts, "n": len(rows),
            "n_actionable": sum(1 for r in rows if r.get("action") in ("REVIEW", "TRIM")),
            "rows": rows}


# ----------------------------------------------------------------- network shell
def _ex_days(sym: str, today_iso: str):
    """Days to the next ex-dividend date via the deep_verify helper (.calendar), or None."""
    try:
        from engines.prediction.deep_verify import _ex_dividend_date
        ex = _ex_dividend_date(sym, {})
        if ex:
            d = (datetime.strptime(ex, "%Y-%m-%d") - datetime.strptime(today_iso, "%Y-%m-%d")).days
            return d
    except Exception:
        pass
    return None


def _catastrophic_for(sym: str) -> list:
    """Catastrophic-keyword hits from the (already-produced) news-exit alerts file, if any.
    We do NOT scan RSS per-holding here (too slow for the cron) — news_exit owns that."""
    try:
        p = os.path.join(_ROOT, "outputs", "alerts", "news_driven_exit_alerts.json")
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            for a in (d.get("alerts") or d.get("results") or []):
                if isinstance(a, dict) and str(a.get("symbol", "")).upper() == sym and a.get("catastrophic"):
                    return list(a.get("catastrophic") or ["news flag"])
    except Exception:
        pass
    return []


def build(write: bool = True) -> dict:
    """Network entrypoint: read broker-truth holdings, fetch price + 200-DMA, decide one
    action per holding, write outputs/reports/holding_actions.json."""
    from shared import holdings_store as hs
    holds = hs.as_holdings()
    today = datetime.now().strftime("%Y-%m-%d")
    data, total, missing = {}, 0.0, []
    for h in holds:
        sym, shares = h.get("symbol"), h.get("shares")
        if not sym or not shares:
            continue
        # Bars through the validated read boundary. `Close` is the only
        # column consumed (last price + 200-DMA), so that is the whole `required` contract.
        # None = no trustworthy price -> covered as REVIEW below, never silently dropped.
        hist = fetch_history(sym, period="1y", required=("Close",), min_rows=MIN_BARS)
        if hist is None:
            missing.append(sym)
            continue
        close = hist["Close"].values.astype(float)
        cmp_ = float(close[-1])
        # A 200-DMA needs 200 bars. The old code fell back to mean(ALL bars) for shorter
        # series — a 40-bar average LABELLED "ma200", which then decided below_200ma /
        # falling-knife / pct_vs_200ma. That silent short mean is gone: fewer than 200
        # clean bars means NO moving average (None), and the row says so.
        ma200 = float(np.mean(close[-MA200_BARS:])) if len(close) >= MA200_BARS else None
        data[sym] = {"cmp": round(cmp_, 2),
                     "ma200": round(ma200, 2) if ma200 is not None else None,
                     "bars": int(len(close)), "shares": shares, "value": cmp_ * shares}
        # the holding's VALUE is a real fact even when its trend is unreadable, so it
        # still counts toward the total (weights of the others stay honest).
        total += cmp_ * shares
    rows = []
    for sym, d in data.items():
        weight = round(d["value"] / total * 100, 1) if total else 0.0
        exd = _ex_days(sym, today)
        if d["ma200"] is None:
            rows.append({"symbol": sym, "action": "REVIEW", "weight_pct": weight,
                         "cmp": d["cmp"], "pct_vs_200ma": None, "ex_date_days": exd,
                         "reasons": [f"only {d['bars']} clean bars — a true {MA200_BARS}-day MA "
                                     "cannot be computed, so no trend read (verify manually)"]})
            continue
        below = d["cmp"] < d["ma200"]
        pct200 = round((d["cmp"] / d["ma200"] - 1) * 100, 1)
        action, reasons = decide_action(weight_pct=weight, below_200ma=below,
                                        pct_vs_200ma=pct200, catastrophic=_catastrophic_for(sym),
                                        ex_date_days=exd)
        rows.append({"symbol": sym, "action": action, "weight_pct": weight, "cmp": d["cmp"],
                     "pct_vs_200ma": pct200, "ex_date_days": exd, "reasons": reasons})
    # never silently drop a holding: no-price symbols (delisted/suspended) -> REVIEW
    for sym in missing:
        rows.append({"symbol": sym, "action": "REVIEW", "weight_pct": 0.0, "cmp": None,
                     "pct_vs_200ma": None, "ex_date_days": None,
                     "reasons": ["no price data — possibly delisted/suspended, verify on broker"]})
    try:
        from shared.canonical import meta_block
        _meta = meta_block("canonical-adjacent", "engines/analysis/holding_action_engine.py",
                           canonical_source="holdings.json")
    except Exception:
        _meta = {"artifact_type": "canonical-adjacent",
                 "generated_by": "engines/analysis/holding_action_engine.py"}
    out = {"_meta": _meta,
           "sources": ["holdings.json (broker=authority, Rule #66)", "live price cache + 200-DMA",
                       "holdings ex-date calendar"],
           "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "portfolio_value": round(total, 2), **summarize(rows),
           "disclaimer": ("States from fixed rules, not advice to trade and not a prediction. Nothing is ever "
                          "ordered. Your broker is the authority on what you own.")}
    if write:
        write_json(output_path("holding_actions.json", "reports"), out)
    return out


def _print(out: dict) -> None:
    print(f"HOLDING ACTIONS ({out['generated']} IST) — portfolio Rs {out.get('portfolio_value', 0):,.0f}")
    print(f"{shown_counts(out.get('counts'))} | to look at: {out.get('n_actionable')}")
    for r in out.get("rows", []):
        pct = r.get("pct_vs_200ma")
        pcts = f"{pct:>6}%" if pct is not None else "   n/a "
        print(f"  {shown(r['action']):22} {r['symbol']:12} wt {r.get('weight_pct', 0):>5}% vs200 {pcts}  "
              + "; ".join(r["reasons"]))


if __name__ == "__main__":
    _print(build())
