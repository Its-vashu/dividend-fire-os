"""
PHASED CONVICTION FUNNEL ENGINE — the capstone engine. Research ranking, NOT a sizing tool.

For 3 cap categories (LARGE/MID/SMALL, top ~50 each), run EVERY stock one-by-one
through a 12-phase FUNNEL. Each phase is a GATE (pass/fail) or a SCORE (0-100)
that bundles the tools already built. A stock must pass the gates to advance; the
score phases accumulate evidence. The final output per stock is:
  - a per-phase trail ("passed 1, then 2, then 3..."),
  - a research_score_pct — an ORDINAL ranking number (which names look strongest and
    why), NOT a calibrated win-probability and NOT a sizing input,
  - price-level facts (setup, targets) and informational flags — no rupee amount,
    no BUY/WAIT_FOR_DIP instruction.

REMOVED 28-Aug-2026 (after measuring five options): this engine used to anchor a real-money BUY_NOW /
WAIT_FOR_DIP verdict and a 25/50/100%-of-Rs5000 sizing band to "dip-hold has a
validated ~89-90% win rate". FALSIFIED 26-Jun-2026 — a matched random entry beats
it (dip_steelman.json n=1382 p=0.0, dip_clusterrobust.json 45/47 stocks p=0.0).
Before removal, some names got a real-money verdict from
20-name whitelist membership ALONE, zero real evidence; others had genuine per-stock evidence but an inflated SIZE from
blending toward the falsified prior. Worse: that "genuine per-stock evidence"
(engines.validation.edge_finder.backtest_dip_hold) is itself a dip-entry-only
backtest with NO random-entry control — the exact unvalidated SHAPE already
debunked at the aggregate level. So the honest line was not "which evidence tier
earns a verdict" — it is that we can RANK, we cannot SIZE. No replacement anchor
was invented: research_score_pct is the SAME 6-factor evidence composite
(technical/fundamental_div/macro/framework/institutional/news) that already
existed, used ordinally, with no new cap/prior/formula. Where the system's own
REAL paper-trading track record is shown, it now reads through wilson_lb_95 (a
field that already existed in hold_outcome_learner's data, unused) instead of the
raw realized_win_rate, so a 7-trade perfect record no longer reads as 90%
confidence — the same small-sample-honesty principle that killed the sized
verdict applies to every number still shown.

HONESTY (enforced): 8 prior tests proved short-term prediction has no durable edge.
The overfit "100%/never_loss" engines are EXCLUDED from scoring (reference-only).
Every price is live yfinance (Rule #1). Paper-only (Rule #57) — moot for sizing now
since there is no sizing, but still governs: nothing here places an order.

Reuses (defensively): precision_engine_v8.signal_v8, edge_finder.backtest_dip_hold,
daily_movers_attribution.get_caps, framework_consensus_engine.apply_27_frameworks,
market_regime_detector, news_catalyst_module, earnings_avoidance, fii_dii_module.
Any reuse that errors degrades to a neutral score so the funnel always completes.
"""
from __future__ import annotations

import os
import sys
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import numpy as np
import yfinance as yf

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.market_data import fetch_history
from shared.paths import write_json

OUTPUT = os.path.join(_ROOT, "outputs", "signals", "phased_conviction.json")

# A reference price ceiling for the scan (phase 1's liquidity/price gate) — NOT a sizing
# amount; there is no sizing any more. Kept at its long-standing value so the scan's
# universe (a small-portfolio-appropriate price range) does not silently change.
BUDGET = 5000

PRIMARY_TARGET_PCT = 3.0       # the dip-hold target the edge_winrate phase backtests against
SECONDARY_TARGET_PCT = 5.0     # informational only (full_sample_note), not scored

# Evidence weights (sum 1.0) — technical + fundamentals dominate (Rule #6 spirit). This is
# the ONLY thing research_score_pct is built from; edge_winrate (phase 4, per-stock dip-hold
# backtest) is deliberately EXCLUDED from these weights — it always was, even before 28-Aug —
# because it shares the unvalidated dip-entry-only shape the aggregate falsification exposed.
WEIGHTS = {
    "technical": 0.28, "fundamental_div": 0.22, "macro": 0.16,
    "framework": 0.14, "institutional": 0.10, "news": 0.10,
}

# Overfit engines that must NEVER drive scoring (reference-only, honesty).
OVERFIT_REFERENCE_ONLY = [
    "ultimate_100_pct_engine", "ultra_100_pct_trading_engine",
    "ultra_ultimate_100pct_engine", "never_loss_engine", "never_loss_predictor",
    "ultra_trading_v2", "ultra_high_conviction_engine", "mega_top50_engine",
]

FORBIDDEN_TOKENS = ["100%", "guaranteed", "sure shot", "sure-shot",
                    "no loss", "never loss", "certain"]

MACRO_TAILWIND = {"COALINDIA", "ONGC", "GAIL", "IOC", "BPCL", "HINDPETRO",
                  "HAL", "BEL", "BDL", "NTPC", "POWERGRID", "PFC", "RECLTD"}

PENNY_FLOOR = 50.0       # informational flag below this — penny/operator/manipulation risk
                         # (Rule #5); no longer a BUY-block, since there is no BUY to block


# ----------------------------------------------------------------- universe
def _universe(caps, top_n):
    """~top_n per cap (LARGE/MID/SMALL), merged from expanded + comprehensive sources."""
    pools = {"LARGE": [], "MID": [], "SMALL": []}
    try:  # primary: expanded_universe (NIFTY50 large, MIDCAP_KEY mid, SMALLCAP_KEY small)
        import engines.data.expanded_universe as U
        pools["LARGE"] = list(U.NIFTY_50)
        pools["MID"] = list(U.MIDCAP_KEY)
        pools["SMALL"] = list(U.SMALLCAP_KEY)
    except Exception:
        pass
    try:  # merge comprehensive caps for breadth (esp. SMALL) + dedupe
        from engines.analysis.daily_movers_attribution import get_caps
        cm = get_caps()
        for k in pools:
            pools[k] = list(dict.fromkeys(pools[k] + (cm.get(k) or [])))
    except Exception:
        pass
    out = []
    for cap in caps:
        for sym in (pools.get(cap) or [])[:top_n]:
            out.append((sym, cap))
    if out:
        return out
    # last-resort fallback: validated quality whitelist
    fallback = ["COALINDIA", "NTPC", "BEL", "PFC", "RECLTD", "BPCL", "IOC", "ONGC",
                "GAIL", "POWERGRID", "HAL", "ITC", "BHARTIARTL", "RELIANCE",
                "ICICIBANK", "TITAN", "MARUTI", "NESTLEIND", "SBIN", "PETRONET"]
    return [(s, "LARGE") for s in fallback]


# ----------------------------------------------------------------- market ctx
def _market_context() -> dict:
    ctx = {"regime": "UNKNOWN", "nifty_above_200ma": None, "regime_multiplier": 1.0}
    try:
        from engines.data.market_regime_detector import detect_nifty_regime
        r = detect_nifty_regime() or {}
        ctx["regime"] = r.get("regime", "UNKNOWN")
    except Exception:
        pass
    try:
        # index site: explicit ticker + suffix=None (no ".NS" on ^NSEI).
        # min_rows=200 == the 200-bar MA computed just below.
        h = fetch_history("^NSEI", ticker="^NSEI", suffix=None, period="1y",
                          required=("Close",), min_rows=200)
        if h is not None:
            c = h["Close"].values
            ctx["nifty_above_200ma"] = bool(c[-1] > np.mean(c[-200:]))
            if ctx["regime"] == "UNKNOWN":
                ctx["regime"] = "BULL" if ctx["nifty_above_200ma"] else "BEAR"
    except Exception:
        pass
    ctx["regime_multiplier"] = {"BULL": 1.05, "SIDEWAYS": 1.0, "MIXED": 1.0,
                                "CORRECTION": 0.92, "BEAR": 0.85}.get(ctx["regime"], 1.0)
    return ctx


# ----------------------------------------------------------------- fetch
def _fetch_bundle(sym, cap):
    # per-symbol site: the default ".NS" suffix path. min_rows=210 keeps the old inline
    # `len(h) < 210` guard, which is >= the longest lookback computed here (the 200-bar MA;
    # signal_v8 downstream also needs 200 bars + a 90-bar volume window).
    h = fetch_history(sym, period="2y", required=("Close", "High", "Volume"), min_rows=210)
    if h is None:
        return None
    try:
        try:
            info = yf.Ticker(f"{sym}.NS").info or {}
        except Exception:
            info = {}
        c = h["Close"].values.astype(float)
        v = h["Volume"].values.astype(float)
        hi = h["High"].values.astype(float)
        cmp_ = float(c[-1])
        return {
            "symbol": sym, "cap": cap, "history": h, "info": info,
            "close": c, "high": hi, "volume": v, "cmp": cmp_,
            "ma20": float(np.mean(c[-20:])), "ma50": float(np.mean(c[-50:])),
            "ma200": float(np.mean(c[-200:])),
            "high20": float(np.max(hi[-21:-1])), "high30": float(np.max(c[-30:])),
            "vol20": float(np.mean(v[-20:])),
            "sector": info.get("sector", ""),
        }
    except Exception:
        return None


# ----------------------------------------------------------------- gates/scores
def _gate_liquidity_budget(b) -> tuple[bool, str]:
    turnover = b["vol20"] * b["cmp"]
    if b["cmp"] > BUDGET:
        return False, f"price {b['cmp']:.0f} > budget {BUDGET}"
    if turnover < 1_00_00_000:  # < Rs 1 cr/day
        return False, f"illiquid (turnover {turnover/1e7:.2f}cr)"
    return True, "tradable"


def _gate_dip_trend(b) -> tuple[str, str]:
    dip = (b["cmp"] / b["high20"] - 1) * 100
    above200 = b["cmp"] > b["ma200"]
    if not above200:
        return "FAIL", f"below 200MA ({(b['cmp']/b['ma200']-1)*100:.1f}%)"
    if dip <= -5.0:
        return "DIP_READY", f"dip {dip:.1f}%, above 200MA"
    if dip <= -2.0:
        return "NEAR", f"shallow dip {dip:.1f}%"
    return "FAIL", f"extended ({dip:.1f}% from 20D high)"


def _score_technical(b) -> tuple[float, dict]:
    """Prefer precision_engine_v8 quality; else self-contained fallback."""
    extra = {}
    try:
        from engines.prediction.precision_engine_v8 import signal_v8
        sig = signal_v8(b["history"], b["info"], b["symbol"], 30)
        if sig:
            extra = {"stock_type": sig["stock_type"], "v8_target": sig["target"],
                     "v8_stop": sig["stop"]}
            return min(100.0, float(sig["quality_score"])), extra
    except Exception:
        pass
    # fallback (dip names often fail v8's momentum filter — don't drop them)
    c = b["close"]
    mom30 = (b["cmp"] / c[-30] - 1) * 100 if len(c) >= 30 else 0
    s = 0.0
    s += 25 if b["cmp"] > b["ma200"] else 0
    s += 15 if b["cmp"] > b["ma50"] else 0
    s += 20 if -12 <= (b["cmp"]/b["high20"]-1)*100 <= -2 else 0  # healthy dip
    s += 12 if -5 < mom30 < 20 else 0
    return float(min(100, s)), extra


def _wilson_lb_pct(wins: int, trades: int, z: float = 1.96) -> float:
    """Small-sample honesty: WILSON 95% LOWER BOUND of the true win-rate (0-100).

    A raw 8/8 = 100% is statistically WEAKER evidence than 80/88 = 90.9%, yet the
    raw rate ranks it higher. The Wilson lower bound fixes that:
        LB = (p + z^2/2n - z*sqrt((p*(1-p) + z^2/4n)/n)) / (1 + z^2/n),  z = 1.96
    e.g. 8/8 -> 67.6, 80/88 -> 83.1 (so big honest samples now outrank tiny perfect
    ones). Bayesian shrinkage toward the 89.4% dip-hold prior (10 pseudo-trades) was
    REJECTED: with so high a prior it still ranks 8/8 (94.1) above 80/88 (90.8);
    Wilson penalizes tiny n properly."""
    if trades <= 0:
        return 0.0
    p = wins / trades
    centre = p + z * z / (2 * trades)
    margin = z * ((p * (1 - p) + z * z / (4 * trades)) / trades) ** 0.5
    lb = (centre - margin) / (1 + z * z / trades)
    return round(max(0.0, min(100.0, lb * 100)), 1)



def _score_edge(b) -> dict:
    """Per-stock recent dip-hold win-rate (the calibration anchor).
    `score` = Wilson 95% lower bound (shrunk for sample size); `win_rate` = raw."""
    try:
        from engines.validation.edge_finder import backtest_dip_hold
        r = backtest_dip_hold(b["history"], target_pct=PRIMARY_TARGET_PCT, max_hold_days=180)
        trades = int(r.get("trades", 0))
        win_rate = float(r.get("win_rate", 0.0))
        wins = int(r.get("wins", round(win_rate / 100.0 * trades)))
        return {"win_rate": win_rate, "trades": trades, "wins": wins,
                "score": _wilson_lb_pct(wins, trades),
                "avg_days": r.get("avg_days_to_win", 0)}
    except Exception:
        return {"win_rate": 0.0, "trades": 0, "wins": 0, "score": 0.0, "avg_days": 0}


def _num(info, *keys, default=0.0):
    for k in keys:
        v = info.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return default


def _score_fundamental_div(b) -> tuple[float, dict]:
    info = b["info"]
    pe = _num(info, "trailingPE")
    roe = _num(info, "returnOnEquity") * 100
    de = _num(info, "debtToEquity") / 100
    fcf = _num(info, "freeCashflow")
    mcap = _num(info, "marketCap", default=1)
    dy = _num(info, "dividendYield")
    dy = dy if dy > 1 else dy * 100  # normalize fraction->percent
    payout = _num(info, "payoutRatio") * 100

    F = 0.0
    F += 25 if roe > 15 else 12 if roe > 10 else 0
    F += 15 if 0 < pe < 18 else 8 if 0 < pe < 35 else 0
    F += 15 if 0 < de < 0.5 else 8 if de < 1.5 else 0
    F += 10 if (fcf > 0 and mcap > 0 and fcf / mcap * 100 > 4) else 0  # FCF yield
    D = 0.0
    D += 20 if dy >= 5 else 12 if dy >= 3 else 6 if dy >= 1.5 else 0
    D += 15 if (0 < payout < 70) else 0
    score = min(100.0, F + D)
    return score, {"pe": round(pe, 1), "roe": round(roe, 1), "de": round(de, 2),
                   "div_yield": round(dy, 2), "payout": round(payout, 1)}


def _score_macro(b, ctx) -> float:
    base = {"BULL": 70, "SIDEWAYS": 55, "MIXED": 50, "CORRECTION": 45,
            "BEAR": 35, "UNKNOWN": 50}.get(ctx["regime"], 50)
    m = base + (12 if b["symbol"] in MACRO_TAILWIND else 0)
    return float(max(0, min(100, m)))


def _score_institutional(b) -> float:
    """Score FII and DII SEPARATELY (the module's net-sentiment label has a bug: it
    nets FII+DII so a big foreign-sell / domestic-buy divergence wrongly reads NEUTRAL).
    Raw fii_net / dii_net are correct — use those. DII (domestic) weighted higher for
    Indian-market support; both in Rs cr."""
    try:
        from engines.data.fii_dii_module import get_flow_sentiment
        fs = get_flow_sentiment() or {}
        fii = float(fs.get("fii_net", 0) or 0)
        dii = float(fs.get("dii_net", 0) or 0)
        s = 50.0
        s += 18 if dii > 500 else 8 if dii > 0 else -18 if dii < -500 else -8 if dii < 0 else 0
        s += 12 if fii > 500 else 5 if fii > 0 else -12 if fii < -500 else -5 if fii < 0 else 0
        return max(0.0, min(100.0, s))
    except Exception:
        return 50.0


def _score_news(b) -> tuple[float, bool]:
    """Returns (score 0-100, catastrophic_veto)."""
    try:
        from engines.data.news_catalyst_module import calculate_news_score
        r = calculate_news_score(b["symbol"], b["info"])
        raw = r.get("score") if isinstance(r, dict) else (r if isinstance(r, (int, float)) else 0)
        raw = raw or 0
        return float(max(0, min(100, 50 + raw))), bool(raw <= -30)
    except Exception:
        return 50.0, False


def _score_framework(b) -> float:
    """Real 27-framework consensus (defensive) blended with inline mentor panel."""
    fc = None
    try:
        from engines.analysis.framework_consensus_engine import apply_27_frameworks
        r = apply_27_frameworks(b["symbol"])
        if isinstance(r, dict):
            fc = r.get("final_score_100")
    except Exception:
        fc = None
    mentors = _mentor_panel(b["info"])
    if fc is not None:
        return float((fc + mentors) / 2)
    return float(mentors)


def _mentor_panel(info) -> float:
    """8-mentor BUY count from info (inline, no refetch)."""
    pe = _num(info, "trailingPE")
    roe = _num(info, "returnOnEquity") * 100
    de = _num(info, "debtToEquity") / 100
    beta = _num(info, "beta", default=1.0)
    sector = info.get("sector", "")
    rev_g = _num(info, "revenueGrowth") * 100
    eg = _num(info, "earningsGrowth") * 100
    peg = (pe / eg) if eg > 0 else (pe / 15 if pe else 99)
    buys = 0
    buys += roe > 15 and de < 0.5 and 0 < pe < 25            # Buffett
    buys += 0 < peg < 1.5                                     # Lynch
    buys += 0 < pe < 15                                       # Marks
    buys += de < 0.5                                          # Dalio
    buys += sector in ("Technology", "Communication Services")  # Cathie
    buys += beta < 1 and de < 0.5                             # Taleb
    buys += roe > 15 and rev_g > 10                           # Mukherjea
    buys += sector in ("Consumer Cyclical", "Consumer Defensive",
                       "Financial Services", "Industrials")   # Jhunjhunwala
    return buys / 8.0 * 100.0


def _research_score(scores: dict) -> float:
    """PURE. The ranking number — a straight pass-through of the SAME 6-factor weighted
    composite (technical/fundamental_div/macro/framework/institutional/news) that already
    existed as `evidence` before 28-Aug-2026. No cap, no floor, no prior, no new formula:
    each phase score is already 0-100 and WEIGHTS sums to 1.0, so the composite is bounded
    by construction. This is an ORDINAL ranking value (which names look strongest and why),
    not a calibrated win-probability and not a sizing input — see module docstring."""
    return round(sum(scores[k] * w for k, w in WEIGHTS.items()), 1)


def _learned_display(learned) -> dict | None:
    """The system's own REAL paper-trading track record for this stock, shown honestly.

    Reads wilson_lb_95 — a field hold_outcome_learner.py already computes and stores,
    genuinely independent of the falsified 89.4% dip-hold prior (unlike shrunk_win_rate,
    which is Bayesian-shrunk TOWARD that prior — deliberately not used here). Returns None
    (never a fabricated bound) when the data is absent or predates this field existing
    (the pre-12-Jun flat format has realized_win_rate but no wilson_lb_95)."""
    if not learned or "wilson_lb_95" not in learned:
        return None
    return {"win_rate_pct": learned["wilson_lb_95"], "trades": learned.get("trades", 0),
           "avg_days_to_win": learned.get("avg_days_to_win"),
           "note": "system's own real paper-trading record, Wilson 95% lower bound "
                   "(small-sample honest)"}


def _risk_veto(b, fund) -> tuple[bool, str]:
    info = b["info"]
    payout = fund.get("payout", 0)
    dy = fund.get("div_yield", 0)
    yr_ret = None
    try:
        c = b["close"]
        if len(c) >= 252:
            yr_ret = (b["cmp"] / c[-252] - 1) * 100
    except Exception:
        pass
    if payout > 100:
        return True, "payout >100% (unsustainable)"
    if dy > 10 and yr_ret is not None and yr_ret < -30:
        return True, "yield trap (yield>10% + 1y<-30%)"
    # NOTE: no earnings-avoidance veto — this is a buy-and-HOLD strategy (you hold
    # through earnings; the validated dip-hold base rate did NOT exclude earnings).
    return False, "ok"


# ----------------------------------------------------------------- per stock
def _analyse(b, ctx) -> dict:
    trail = []
    sym = b["symbol"]

    ok, why = _gate_liquidity_budget(b)
    trail.append({"n": 1, "name": "liquidity_budget", "type": "gate", "passed": ok, "detail": why})
    if not ok:
        return _skip(b, trail, "liquidity_budget", why)

    setup, why = _gate_dip_trend(b)
    passed = setup in ("DIP_READY", "NEAR")
    trail.append({"n": 2, "name": "trend_dip", "type": "gate", "passed": passed,
                  "detail": why, "setup": setup})
    if not passed:
        return _skip(b, trail, "trend_dip", why)

    tech, tx = _score_technical(b)
    trail.append({"n": 3, "name": "technical", "type": "score", "score": round(tech, 1)})

    edge = _score_edge(b)
    # score = Wilson 95% lower bound (see _wilson_lb_pct) so 8/8 no longer shows 100.
    # Shown for transparency ONLY — this is a dip-entry-only backtest with no random-entry
    # control, the same unvalidated shape the aggregate falsification already debunked. It
    # is deliberately excluded from WEIGHTS/research_score_pct (always was).
    trail.append({"n": 4, "name": "edge_winrate", "type": "score",
                  "score": edge["score"], "trades": edge["trades"], "avg_days": edge["avg_days"],
                  "caveat": "per-stock dip-entry backtest, NOT random-control-tested"})

    fund_s, fund = _score_fundamental_div(b)
    trail.append({"n": 5, "name": "fundamental_div", "type": "score", "score": round(fund_s, 1)})

    inst = _score_institutional(b)
    trail.append({"n": 6, "name": "institutional", "type": "score", "score": round(inst, 1)})

    news, news_veto = _score_news(b)
    trail.append({"n": 7, "name": "news", "type": "score", "score": round(news, 1)})

    macro = _score_macro(b, ctx)
    trail.append({"n": 8, "name": "macro_regime", "type": "score", "score": round(macro, 1)})

    vetoed, vreason = _risk_veto(b, fund)
    if news_veto:
        vetoed, vreason = True, "catastrophic negative news"
    trail.append({"n": 9, "name": "risk_blackswan", "type": "gate",
                  "passed": not vetoed, "detail": vreason})
    if vetoed:
        return _skip(b, trail, "risk_blackswan", vreason)

    framework = _score_framework(b)
    trail.append({"n": 10, "name": "framework_consensus", "type": "score", "score": round(framework, 1)})

    # Phase 11: aggregate into the research ranking score (see _research_score docstring —
    # unchanged math from before 28-Aug-2026, just no longer blended with a dip-hold anchor)
    scores = {"technical": tech, "fundamental_div": fund_s, "macro": macro,
              "framework": framework, "institutional": inst, "news": news}
    research_score_pct = _research_score(scores)

    # The system's OWN real paper-trading track record, shown informationally (Wilson-LB —
    # see _learned_display). Does NOT feed research_score_pct: it is disclosure, not a
    # second anchor under a new name.
    learned_track_record = _learned_display((ctx.get("learned") or {}).get(sym))

    trail.append({"n": 11, "name": "research_score", "type": "aggregate",
                  "score": research_score_pct})

    note = _research_note(b, setup, edge)
    trail.append({"n": 12, "name": "research_note", "type": "build", "flags": note["flags"]})

    return {
        "symbol": sym, "cap": b["cap"], "cmp": round(b["cmp"], 2),
        "setup": setup, "stock_type": tx.get("stock_type", "GENERAL"),
        "phase_trail": trail, "phase_scores": {k: round(v, 1) for k, v in scores.items()},
        "research_score_pct": research_score_pct,
        "learned_track_record": learned_track_record,
        "full_sample_note": "full-sample dip-hold +3% = 92.6%, +5% = 88.9% (context only, "
                            "NOT random-control-tested — see module docstring)",
        "fundamentals": fund, "note": note,
        "honesty": {
            "never_claims": "100% / guaranteed / sure-shot / a rupee amount to deploy",
            "caveat": "This is a RANKING of names against each other on real, independent "
                      "evidence (technical/fundamentals/institutional/news/framework/macro). "
                      "It is not a win-probability and not a sizing instruction — no "
                      "evidence surviving a random-entry control currently justifies either "
                      "(Rule #65). Research only.",
        },
    }


def _research_note(b, setup, edge) -> dict:
    """PURE. Price-level FACTS and informational FLAGS only — no shares, no capital, no
    BUY/WAIT_FOR_DIP instruction (removed 28-Aug-2026, see module docstring). target_3pct/
    target_5pct are plain arithmetic off the live price (cmp * 1.03 / 1.05) — a price LEVEL,
    not a claim it will be reached."""
    cmp_ = round(b["cmp"], 2)
    t3 = round(cmp_ * 1.03, 2)
    t5 = round(cmp_ * 1.05, 2)
    timeline = int(edge["avg_days"]) if edge.get("avg_days") else 21

    flags = []
    if cmp_ < PENNY_FLOOR:
        # SAFETY (Rule #5 manipulation defense) — an informational flag now, not a BUY-block;
        # there is no BUY left to block, but the risk itself is real and worth surfacing.
        flags.append(f"penny/speculative price < Rs {PENNY_FLOOR:.0f} — manipulation risk (Rule #5)")
    if setup == "NEAR":
        flags.append("shallow dip, not yet at the -5% setup depth — watch for confirmation")

    return {"setup": setup, "cmp": cmp_, "target_3pct": t3, "target_5pct": t5,
           "stop_rule": f"daily close < 200MA (~Rs {b['ma200']:.1f})",
           "typical_hold_days": timeline, "flags": flags}


def _skip(b, trail, where, reason) -> dict:
    return {"symbol": b["symbol"], "cap": b["cap"], "cmp": round(b["cmp"], 2),
            "phase_trail": trail, "conviction_pct": 0.0, "verdict": "SKIP",
            "dropped_at": where, "stop_reason": reason}


# ----------------------------------------------------------------- orchestrate
def run(caps=("LARGE", "MID", "SMALL"), top_n=50, max_workers=8, write=True) -> dict:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M IST")
    pairs = _universe(caps, top_n)
    ctx = _market_context()
    try:  # the system's own learned per-stock win-rates from real paper outcomes
        from engines.learning.hold_outcome_learner import load_learned
        ctx["learned"] = load_learned()
    except Exception:
        ctx["learned"] = {}

    bundles = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_fetch_bundle, s, c): (s, c) for s, c in pairs}
        for f in as_completed(futs):
            b = f.result()
            if b:
                bundles.append(b)

    results = [_analyse(b, ctx) for b in bundles]
    # candidates = everything that cleared the gates (research_score_pct present, not
    # SKIPped), ranked by research_score_pct so the strongest-looking names surface first
    # even on a dry day. No BUY/WATCH split any more -- see module docstring: we rank, we
    # do not size, so there is nothing left to distinguish "actionable" from "not".
    candidates = [r for r in results if "research_score_pct" in r]
    candidates.sort(key=lambda r: r["research_score_pct"], reverse=True)
    skipped = [r for r in results if r.get("verdict") == "SKIP"]

    counts = {
        "scanned": len(pairs), "fetched": len(bundles),
        "passed_liquidity": sum(1 for r in results if r["phase_trail"][0]["passed"]),
        "passed_dip_trend": sum(1 for r in results if len(r["phase_trail"]) > 1 and r["phase_trail"][1]["passed"]),
        "ranked": len(candidates),
    }

    out = {
        "generated": ts, "primary_target_pct": PRIMARY_TARGET_PCT,
        "market_context": ctx, "universe_counts": counts,
        "candidates": candidates, "skipped_sample": skipped[:15],
        "overfit_reference_only": OVERFIT_REFERENCE_ONLY,
        "disclaimer": ("RESEARCH RANKING, not a trade instruction. research_score_pct compares "
                      "names with each other; it is not a win-probability and implies no "
                      "rupee amount. The dip idea was tested and falsified: a random entry "
                      "did better. Paper-only (Rule #57)."),
    }
    _assert_honest(out)
    if write:
        os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
        write_json(OUTPUT, out)
    return out


def _cap_tier(cap):
    return {"LARGE": 1, "MID": 2, "SMALL": 3}.get(cap, 2)


def _assert_honest(out):
    """Guard: no forbidden token in CLAIM fields; conviction never > ceiling.
    Declaration fields (which deliberately name the forbidden tokens to say we never
    use them) are stripped before the scan so they don't trip the guard."""
    import copy
    safe = copy.deepcopy(out)
    for k in ("overfit_reference_only", "full_sample_note", "disclaimer"):
        safe.pop(k, None)
    for r in safe.get("candidates", []):
        if isinstance(r, dict):
            if isinstance(r.get("honesty"), dict):
                r["honesty"].pop("never_claims", None)
            r.pop("full_sample_note", None)
    blob = json.dumps(safe, default=str).lower()
    for tok in FORBIDDEN_TOKENS:
        if tok in blob:
            raise AssertionError(f"forbidden token leaked into output: {tok!r}")
    for r in out.get("candidates", []):
        if isinstance(r, dict):
            # research_score_pct is a plain 0-100 composite (WEIGHTS sums to 1.0, every
            # phase score is already 0-100) — no cap constant to check against any more,
            # but still worth a defensive bound in case a future phase score misbehaves.
            assert 0 <= r.get("research_score_pct", 0) <= 100.01, "research_score_pct out of range"
            assert "shares" not in r and "capital" not in r, \
                "a real-money sizing field leaked back into the output"


def main():
    out = run()
    c = out["universe_counts"]
    print("=" * 78)
    print(f"RESEARCH RANKING — {out['generated']}")
    print("=" * 78)
    print(f"Regime: {out['market_context']['regime']} (x{out['market_context']['regime_multiplier']})")
    print(f"Funnel: scanned {c['scanned']} -> fetched {c['fetched']} -> "
          f"liquidity {c['passed_liquidity']} -> dip/trend {c['passed_dip_trend']} -> "
          f"ranked {c['ranked']}")
    print("-" * 78)
    print(f"{'STOCK':12}{'CAP':6}{'CMP':>9}{'SETUP':>10}{'SCORE':>7}{'LEARNED':>10}{'FLAGS':>6}")
    for r in out["candidates"][:20]:
        n = r["note"]
        lt = r.get("learned_track_record")
        learned_s = f"{lt['win_rate_pct']:.0f}%(n={lt['trades']})" if lt else "-"
        flags = "!" if n["flags"] else ""
        print(f"{r['symbol']:12}{r['cap']:6}{r['cmp']:>9}{r['setup']:>10}"
              f"{r['research_score_pct']:>7}{learned_s:>10}{flags:>6}")
    print("\nresearch_score_pct RANKS names on real evidence; it is not a win-probability")
    print("and implies no rupee amount. See each candidate's 'note'/'flags' for context.")
    print("Paper-only (Rule #57). Research only, not investment advice.")


if __name__ == "__main__":
    main()
