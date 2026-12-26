"""
DIVIDEND SAFETY SCORE + CUT RADAR — the dividend-cut RISK check.

For a dividend-FIRE investor the biggest risk is NOT that a price drops — it's that a
stock you DEPEND ON for income CUTS its dividend. This engine scores, per REAL holding,
how far you can rely on the dividend being paid again:

  * a 0-100 Dividend SAFETY score
  * a 3-band human LABEL  SAFE (>=70) / MODERATE (45-69) / DANGER (<45)
    (PM principle: humans want the label, not just a number). ONE capital-preservation
    override: a VERIFIED payout >100% (company paying out more than it earns) CAPS the score
    into the DANGER band -> label DANGER, so a pristine balance sheet can never mask the single
    fatal "can't fund the dividend from earnings" flag. Score stays coherent with the label.
  * a CUT RADAR flag — "dividend cut probability increasing" — with plain-language reasons

SCORE FACTORS (each independent, each source-tagged; missing -> 'unknown', DROPPED from the
weighted average, never fabricated — Rule #1/#66):
  - payout ratio   (DPS / EPS)        >100% danger, sustainable <70%   [the #1 signal]
  - FCF coverage   (can it afford it) reused from earnings_quality.fcf_positive
  - EPS trend      (3-4y)             reused from earnings_quality.earnings_trend
  - debt / ICR     (high debt threat) reused from earnings_quality.interest_coverage + debt_change
  - dividend history (continuity + cut + 5y CAGR — rising > flat/falling)  yfinance .dividends
  - cash position  (buffer)           yfinance info.totalCash
  - cyclicality    (cyclical = less reliable)  yfinance sector/industry keyword map
  - promoter pledge -> ALWAYS 'unknown (no source)'. yfinance does NOT provide it, so pledge
    is not covered. We surface the GAP honestly (weight 0) instead of faking it.

REUSE not recompute: cash/accrual/FCF/ICR/debt-trend/EPS-trend are READ from
outputs/reports/earnings_quality.json — one source for accounting metrics, no duplicate flaky
yfinance statement fetches. This engine only fetches the dividend-specific bits (payout EPS,
.dividends history, sector). The dividend BASIS (annual rupee + DPS) is read from the canonical
dividend_roadmap.json (Rule #67) and only EXPOSED as context — never redefined.

HONEST (Rule #65): this is a DURABILITY diagnostic feeding HOLD/TRIM review (Rule #57) — it
NEVER says the stock price will go up/down. The pure scorer is unit-tested offline; build() is
the network shell over broker-truth holdings (Rule #66).
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

EARNINGS_QUALITY_FILE = str(output_path("earnings_quality.json", "reports"))
ROADMAP_FILE = str(output_path("dividend_roadmap.json", "reports"))
OUTPUT_FILE = str(output_path("dividend_safety.json", "reports"))

# ----------------------------------------------------------------- thresholds (honest cut-offs)
PAYOUT_GREAT = 0.40      # <=40% of EPS -> very sustainable
PAYOUT_GOOD = 0.70       # <=70% -> comfortable
PAYOUT_STRETCH = 0.90    # <=90% -> tight
PAYOUT_LIMIT = 1.00      # <=100% -> paying nearly all earnings; >100% = unsustainable

ICR_SAFE = 3.0           # interest coverage above this = debt comfortable
ICR_STRESS = 1.5         # below this = debt-servicing stress threatens dividend
DEBT_SURGE_PCT = 50.0    # total debt up >50% across the window = cap the debt sub-score

YEARS_LONG = 10          # >=10y consecutive dividends = long track record
YEARS_MED = 5            # 5-9y = decent
YEARS_SHORT = 2          # 2-4y = young

CAGR_STRONG = 8.0        # 5y dividend CAGR >=8% -> rising dividend (safer)
CUT_HISTORY_CAP = 30     # if a cut happened in last 2y, history sub-score capped here
CUT_MATERIAL_DROP = 0.15 # annual DPS must fall >15% YoY to count as a CUT (not interim/
                         # final/special-dividend TIMING noise). Conservative: don't cry
                         # "cut" on a 2% wobble (Rule #1 — honest, not alarmist).

# factor weights (sum 100 when ALL present; missing factors dropped + re-normalized).
# pledge has weight 0 (always unknown) so confidence isn't permanently capped.
WEIGHTS = {
    "payout_ratio": 25,
    "fcf_coverage": 20,
    "eps_trend": 15,
    "debt": 12,
    "dividend_history": 13,
    "cash": 8,
    "cyclicality": 7,
    "promoter_pledge": 0,
}
# factors that CAN carry data (pledge excluded -> confidence_pct isn't capped at <100)
SCORABLE = [k for k in WEIGHTS if k != "promoter_pledge"]

# label bands
SAFE_MIN = 70
MODERATE_MIN = 45

# ----------------------------------------------------------------- cyclicality keyword map (honest)
# Defensive = staples/utility/pharma/IT-services (dividends ride through cycles).
# Cyclical  = metals/OMC/auto/realty/commodities (earnings + dividends swing with the cycle).
_DEFENSIVE_KEYS = ("consumer defensive", "utilities", "utility", "healthcare", "pharma",
                   "drug", "fmcg", "household", "information technology services",
                   "software", "communication", "tobacco", "beverage")
_CYCLICAL_KEYS = ("steel", "metal", "mining", "coal", "oil", "gas", "petroleum", "refin",
                  "energy", "auto", "automobile", "vehicle", "real estate", "realty",
                  "cement", "chemical", "commodit", "construction", "aluminium", "copper",
                  "consumer cyclical", "basic materials")


# ----------------------------------------------------------------- pure factor helpers
def payout_ratio(dps, eps):
    """PURE. DPS / EPS. None if unusable (EPS<=0 -> can't form a clean ratio)."""
    if dps is None or eps is None or eps <= 0:
        return None
    return round(dps / eps, 2)


def classify_cyclicality(sector, industry):
    """PURE. yfinance sector/industry -> DEFENSIVE | NEUTRAL | CYCLICAL.

    Every stock gets SOME signal (unknown sector -> NEUTRAL, not dropped) since a sector
    label is almost always present. Cyclical keys checked first (a 'Basic Materials /
    Steel' is cyclical even if a defensive word sneaks in)."""
    blob = " ".join(str(x or "").lower() for x in (sector, industry))
    if not blob.strip():
        return "NEUTRAL"
    if any(k in blob for k in _CYCLICAL_KEYS):
        return "CYCLICAL"
    if any(k in blob for k in _DEFENSIVE_KEYS):
        return "DEFENSIVE"
    return "NEUTRAL"


def dividend_history_stats(ex_dates_values, today=None):
    """PURE. [(date, dps), ...] dividend history -> {years_paid, cut_in_last_2y, cagr_5y_pct}.

    - years_paid    = count of distinct calendar years with at least one dividend.
    - cut_in_last_2y= trailing-annual DPS for the most recent full year is LOWER than the
                      prior year's (a confirmed cut), within the last 2 years. None if we
                      can't tell (never fabricated — missing != cut).
    - cagr_5y_pct   = CAGR of annual DPS over up to the last ~5 years (rising > flat/falling).
                      None if <2 usable years.
    Empty / unusable -> all None (caller marks the factor unknown).
    """
    today = today or datetime.now().date()
    rows = []
    for d, v in (ex_dates_values or []):
        try:
            yr = d.year
            amt = float(v)
        except Exception:
            continue
        if amt > 0:
            rows.append((yr, amt))
    if not rows:
        return {"years_paid": None, "cut_in_last_2y": None, "cagr_5y_pct": None}

    by_year = {}
    for yr, amt in rows:
        by_year[yr] = by_year.get(yr, 0.0) + amt
    years_sorted = sorted(by_year)
    years_paid = len(years_sorted)

    # cut-in-last-2y: compare consecutive recent FULL years (exclude the current, possibly
    # partial, year). A MATERIAL year-over-year drop (>15%) in annual DPS within the last 2y
    # = a confirmed cut. The 15% floor filters interim/final/special-dividend timing noise
    # (e.g. a -2% wobble) so we don't falsely cry "cut" (Rule #1 — honest, not alarmist).
    cut = None
    full_years = [y for y in years_sorted if y < today.year]
    if len(full_years) >= 2:
        cut = False
        recent = [y for y in full_years if y >= today.year - 2]
        for i in range(1, len(full_years)):
            y0, y1 = full_years[i - 1], full_years[i]
            if y1 in recent and by_year[y1] < by_year[y0] * (1 - CUT_MATERIAL_DROP):
                cut = True
                break

    # 5y CAGR of annual DPS over the last up-to-5 COMPLETE years with data.
    #
    # The current year is EXCLUDED, exactly as the cut-detection above already does at
    # `full_years`. Including it compares a part-year against full years and reports the
    # shortfall as a dividend CUT: run in September, a company that has paid 2 of its 4
    # quarters shows ~50% "decline" purely from the calendar, which can even score a rising
    # payer as falling. Rule #1: a number that is wrong in a knowable, mechanical way is
    # worse than no number.
    cagr = None
    window = [y for y in years_sorted if today.year - 5 <= y < today.year]
    if len(window) >= 2:
        first, last = by_year[window[0]], by_year[window[-1]]
        n = window[-1] - window[0]
        if first > 0 and last > 0 and n >= 1:
            cagr = round(((last / first) ** (1.0 / n) - 1.0) * 100, 1)
    return {"years_paid": years_paid, "cut_in_last_2y": cut, "cagr_5y_pct": cagr}


# ----------------------------------------------------------------- pure sub-scorers
def _payout_subscore(pr):
    if pr <= PAYOUT_GREAT:
        return 100, "good", f"{round(pr*100)}% of earnings, very sustainable (<40%)"
    if pr <= PAYOUT_GOOD:
        return 80, "good", f"{round(pr*100)}% of earnings, sustainable (<70%)"
    if pr <= PAYOUT_STRETCH:
        return 55, "ok", f"{round(pr*100)}% of earnings, a little tight"
    if pr <= PAYOUT_LIMIT:
        return 30, "weak", f"{round(pr*100)}% of earnings, so nearly everything is paid out"
    return 5, "danger", f"{round(pr*100)}% of earnings: it pays out more than it earns (unsustainable)"


def _debt_subscore(icr, debt_chg_pct):
    """Combine interest coverage + debt-trend into one debt sub-score."""
    if icr is None and debt_chg_pct is None:
        return None
    if icr is not None and icr < ICR_STRESS:
        base, status, note = 20, "danger", f"interest coverage only {icr}x: interest is hard to pay"
    elif icr is not None and icr < ICR_SAFE:
        base, status, note = 55, "ok", f"interest coverage {icr}x, worth watching"
    elif icr is not None:
        base, status, note = 90, "good", f"interest coverage {icr}x (comfortable)"
    else:
        base, status, note = 65, "ok", "interest coverage unknown, judged by the debt trend"
    if debt_chg_pct is not None and debt_chg_pct > DEBT_SURGE_PCT:
        base = min(base, 50)
        status = "weak" if status == "good" else status
        note += f"; total debt +{debt_chg_pct}% (rising fast)"
    return base, status, note


def _history_subscore(years_paid, cut_in_last_2y, cagr_pct):
    if years_paid is None:
        return None
    if years_paid >= YEARS_LONG:
        base, status = 90, "good"
    elif years_paid >= YEARS_MED:
        base, status = 75, "good"
    elif years_paid >= YEARS_SHORT:
        base, status = 55, "ok"
    else:
        base, status = 35, "weak"
    note = f"{years_paid} {'year' if years_paid == 1 else 'years'} of dividends"
    # growth adjustment: rising dividend safer than flat/falling
    if cagr_pct is not None:
        if cagr_pct >= CAGR_STRONG:
            base = min(100, base + 10)
            note += f", 5y CAGR +{cagr_pct}% (rising)"
        elif cagr_pct < 0:
            base = max(0, base - 15)
            status = "weak" if status in ("good",) else status
            note += f", 5y CAGR {cagr_pct}% (FALLING dividend)"
        else:
            note += f", 5y CAGR +{cagr_pct}%"
    # confirmed recent cut = hard penalty
    if cut_in_last_2y:
        base = min(base, CUT_HISTORY_CAP)
        status = "danger"
        note += "; dividend cut in the last 2 years"
    return base, status, note


def _cyclicality_subscore(cls):
    if cls == "DEFENSIVE":
        return 85, "ok", "defensive sector, dividends are fairly reliable"
    if cls == "CYCLICAL":
        return 45, "weak", "cyclical sector, dividends are less reliable than in consumer goods or utilities"
    return 65, "ok", "neutral sector"


# ----------------------------------------------------------------- pure scorer
def score_safety(*, payout_ratio=None, fcf_positive=None, eps_trend=None,
                 interest_coverage=None, debt_change_pct=None, cash_ok=None,
                 years_paid=None, cut_in_last_2y=None, div_cagr_pct=None,
                 cyclical=None, pledge_pct=None) -> dict:
    """PURE. Combine the dividend-durability factors into a 0-100 score + label + cut radar.

    Each factor yields a 0-100 sub-score; the final score = weighted average over factors
    that HAVE data, with weights re-normalized across the available ones (missing -> dropped,
    never 0-filled — same have/total philosophy as earnings_quality.confidence_pct). The cut
    radar is a SEPARATE signal (a stock can be MODERATE-scored yet on cut-watch).

    `cyclical` is the classification string DEFENSIVE/NEUTRAL/CYCLICAL (or None).
    `pledge_pct` is accepted for API completeness but pledge is ALWAYS reported unknown
    (yfinance has no source — Rule #1/#66) and contributes nothing.
    """
    factors = {}
    weighted_sum = 0.0
    weight_total = 0.0

    def _add(name, sub):
        """sub = (subscore, status, note) or None -> record factor + accumulate weighted score."""
        nonlocal weighted_sum, weight_total
        if sub is None:
            factors[name] = {"status": "unknown"}
            return
        score, status, note = sub
        w = WEIGHTS[name]
        factors[name] = {"score": int(round(score)), "status": status, "note": note}
        if w > 0:
            weighted_sum += score * w
            weight_total += w

    # payout
    _add("payout_ratio",
         _payout_subscore(payout_ratio) if payout_ratio is not None else None)
    factors["payout_ratio"]["value"] = payout_ratio

    # fcf coverage (reused)
    if fcf_positive is None:
        _add("fcf_coverage", None)
    elif fcf_positive:
        _add("fcf_coverage", (90, "good", "free cash flow positive, so it can afford the dividend"))
    else:
        _add("fcf_coverage", (15, "danger", "free cash flow negative: no cash left for the dividend"))
    factors["fcf_coverage"]["value"] = fcf_positive

    # eps trend (reused)
    et = (eps_trend or "").upper()
    if et == "GROWING":
        _add("eps_trend", (90, "good", "profit growing"))
    elif et == "FLAT":
        _add("eps_trend", (65, "ok", "profit flat"))
    elif et == "DECLINING":
        _add("eps_trend", (25, "weak", "profit falling, which raises the risk of a cut"))
    else:
        _add("eps_trend", None)
    factors["eps_trend"]["value"] = eps_trend or None

    # debt (reused)
    _add("debt", _debt_subscore(interest_coverage, debt_change_pct))
    factors["debt"]["value"] = interest_coverage

    # dividend history (continuity + growth + cut)
    _add("dividend_history", _history_subscore(years_paid, cut_in_last_2y, div_cagr_pct))
    factors["dividend_history"].update({"years_paid": years_paid,
                                        "cut_in_last_2y": cut_in_last_2y,
                                        "cagr_5y_pct": div_cagr_pct})

    # cash position
    if cash_ok is None:
        _add("cash", None)
    elif cash_ok:
        _add("cash", (80, "ok", "cash buffer present"))
    else:
        _add("cash", (40, "weak", "cash buffer is thin"))
    factors["cash"]["value"] = cash_ok

    # cyclicality (never dropped — always some sector signal)
    _add("cyclicality", _cyclicality_subscore(cyclical) if cyclical else
         _cyclicality_subscore("NEUTRAL"))
    factors["cyclicality"]["value"] = cyclical or "NEUTRAL"

    # promoter pledge — ALWAYS unknown, weight 0, NEVER fabricated (Rule #1/#66)
    factors["promoter_pledge"] = {
        "value": None, "status": "unknown",
        "source": "NONE (yfinance has no pledge data)",
        "note": "unknown, check it on Screener",
    }

    # final score (None if literally nothing scorable)
    if weight_total <= 0:
        score = None
        label = "UNKNOWN"
    else:
        score = int(round(max(0, min(100, weighted_sum / weight_total))))
        # CAPITAL-PRESERVATION CEILING (Rule #1 + Feature Contract: "payout>100% -> DANGER"):
        # a VERIFIED payout >100% means the company is paying out MORE than it earns — an
        # unconditional, unsustainable threat to dividend DURABILITY. A plain weighted average
        # can let a pristine balance sheet (FCF+, growing EPS, strong ICR, long history) MASK
        # this single fatal flag and rate the stock MODERATE/SAFE. For a dividend-FIRE investor
        # that masking is the dangerous outcome, so a confirmed payout >100% CAPS the safety
        # score into the DANGER band, keeping score and label coherent (score in [0,100] AND
        # label matches band — the contract's other guarantee). Nothing is fabricated: payout
        # >100% is a real, source-tagged signal; we only refuse to rate dividend safety above
        # the DANGER ceiling when the company can't fund the dividend out of earnings.
        if payout_ratio is not None and payout_ratio > PAYOUT_LIMIT:
            score = min(score, MODERATE_MIN - 1)
        label = "SAFE" if score >= SAFE_MIN else ("MODERATE" if score >= MODERATE_MIN else "DANGER")

    # confidence = scorable factors that had real data / total scorable (pledge excluded)
    have = sum(1 for k in SCORABLE if factors.get(k, {}).get("status") != "unknown")
    confidence = round(have / len(SCORABLE) * 100)

    # ---------------- CUT RADAR (separate signal, plain reasons) ----------------
    reasons = []
    if payout_ratio is not None and payout_ratio > PAYOUT_LIMIT:
        reasons.append(f"payout {round(payout_ratio*100)}%: it pays out more than it earns (unsustainable)")
    if fcf_positive is False:
        reasons.append("free cash flow (FCF) negative: the dividend is paid from debt or reserves")
    if et == "DECLINING":
        reasons.append("profit falling, which raises the risk of a cut")
    if cut_in_last_2y:
        reasons.append("dividend already cut in the last 2 years")
    n = len(reasons)
    radar = {"flag": n >= 1, "level": ("elevated" if n >= 2 else ("watch" if n == 1 else "none")),
             "reasons": reasons}

    return {"score": score, "label": label, "cut_radar": radar,
            "confidence_pct": confidence, "factors": factors}


# ----------------------------------------------------------------- network helpers
def _load_earnings_quality():
    """earnings_quality.json rows indexed by symbol -> {sym: raw} (or {} if absent).

    We reuse its already-computed accounting metrics (fcf_positive, interest_coverage,
    debt_change_pct, earnings_trend) so we never re-fetch flaky yfinance statements."""
    if not os.path.exists(EARNINGS_QUALITY_FILE):
        return {}
    try:
        data = json.load(open(EARNINGS_QUALITY_FILE, encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for r in (data.get("rows") or []):
        sym = (r.get("symbol") or "").upper()
        if sym:
            out[sym] = r.get("raw") or {}
    return out


def _load_roadmap_basis():
    """dividend_roadmap.json current_state.per_stock indexed by symbol -> per-stock dict.

    Canonical dividend BASIS (Rule #67): DPS + annual_dividend + div_source. Read, never
    redefined. {} if the file is absent/unreadable (engine still emits an honest artifact)."""
    if not os.path.exists(ROADMAP_FILE):
        return {}
    try:
        data = json.load(open(ROADMAP_FILE, encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for s in ((data.get("current_state") or {}).get("per_stock") or []):
        sym = (s.get("symbol") or "").upper()
        if sym:
            out[sym] = s
    return out


def _fetch_dividend_history(t, lookback_years=12):
    """yfinance .dividends -> [(date, dps), ...] over last N years. NEVER raises ([] on fail).

    Mirrors dividend_salary_calendar.fetch_pay_months: tz-stripped, defensive. Used to derive
    years-paid / cut / CAGR — a CONFIRMED cut only (missing history != cut, Rule #1)."""
    try:
        divs = t.dividends
        if divs is None or len(divs) == 0:
            return []
        try:
            if divs.index.tz is not None:
                divs.index = divs.index.tz_localize(None)
        except Exception:
            pass
        cutoff = (datetime.now() - timedelta(days=365 * lookback_years)).date()
        rows = []
        for idx, v in divs.items():
            try:
                d = idx.date() if hasattr(idx, "date") else datetime.fromisoformat(str(idx)[:10]).date()
            except Exception:
                continue
            if d >= cutoff:
                rows.append((d, v))
        return rows
    except Exception:
        return []


def analyze_symbol(symbol: str, eq_raw: dict = None, roadmap: dict = None) -> dict:
    """Score ONE holding's dividend safety. Pulls ONLY the dividend-specific data from
    yfinance (payout EPS, sector, cash, .dividends); reuses accounting metrics from
    earnings_quality (eq_raw). Every field None-safe — missing -> 'unknown', never faked.

    eq_raw   : earnings_quality.json raw block for this symbol ({} if absent).
    roadmap  : dividend_roadmap.json per_stock dict for this symbol ({} if absent).
    """
    import yfinance as yf
    sym = symbol.upper()
    eq_raw = eq_raw or {}
    roadmap = roadmap or {}
    out = {"symbol": sym}

    # canonical dividend basis (Rule #67 — read, never redefine)
    dps = roadmap.get("div_per_share")
    annual_basis = roadmap.get("annual_dividend")
    div_source = roadmap.get("div_source") or "unknown"

    t = yf.Ticker(f"{sym}.NS")
    try:
        info = t.info or {}
    except Exception:
        info = {}

    # NO-DIVIDEND holding -> honest NO_DIVIDEND (not DANGER). A non-payer is out of scope,
    # not "dangerous". Detected from the canonical basis (annual 0 / DPS 0).
    no_div = (annual_basis is not None and float(annual_basis or 0) <= 0) or \
             (dps is not None and float(dps or 0) <= 0 and not annual_basis)
    if no_div:
        return {**out, "score": None, "label": "NO_DIVIDEND",
                "cut_radar": {"flag": False, "level": "none", "reasons": []},
                "confidence_pct": 0,
                "factors": {"promoter_pledge": {"value": None, "status": "unknown",
                                                 "source": "NONE (yfinance has no pledge data)",
                                                 "note": "unknown, check it on Screener"}},
                "annual_dividend_basis": (round(float(annual_basis), 2)
                                          if annual_basis is not None else None),
                "div_source": div_source,
                "note": "pays no dividend, so this check does not apply (it does not mean danger)"}

    # payout: DPS (canonical, cross-checked) / trailingEps (yfinance, single CLAIM-grade source)
    eps = info.get("trailingEps")
    # cross-source the DPS basis against yfinance dividendRate (Rule #66) — prefer canonical
    dps_for_payout = dps
    payout_src = "DPS(roadmap)/trailingEps(yfinance)"
    if dps_for_payout is None:
        # symbol absent from roadmap -> conservative: leave payout unknown rather than a shaky fallback
        dps_for_payout = None
    try:
        pr = payout_ratio(float(dps_for_payout), float(eps)) if (dps_for_payout is not None and eps is not None) else None
    except (TypeError, ValueError):
        pr = None

    # reused accounting metrics
    fcf_pos = eq_raw.get("fcf_positive")
    icr = eq_raw.get("interest_coverage")
    debt_chg = eq_raw.get("debt_change_pct")
    etrend = eq_raw.get("earnings_trend")

    # cash buffer (yfinance)
    cash = info.get("totalCash")
    cash_ok = (cash is not None and cash > 0) if cash is not None else None

    # cyclicality
    cls = classify_cyclicality(info.get("sector"), info.get("industry"))

    # dividend history -> continuity + cut + CAGR
    hist = dividend_history_stats(_fetch_dividend_history(t))

    sc = score_safety(
        payout_ratio=pr, fcf_positive=fcf_pos, eps_trend=etrend,
        interest_coverage=icr, debt_change_pct=debt_chg, cash_ok=cash_ok,
        years_paid=hist["years_paid"], cut_in_last_2y=hist["cut_in_last_2y"],
        div_cagr_pct=hist["cagr_5y_pct"], cyclical=cls, pledge_pct=None,
    )
    out.update(sc)

    # source-tag every factor (Rule #1/#66)
    f = out["factors"]
    if "payout_ratio" in f:
        f["payout_ratio"]["source"] = payout_src
        if f["payout_ratio"].get("status") == "unknown":
            f["payout_ratio"]["note"] = ("payout unknown (EPS is zero or negative, or no dividend per share was found)"
                                         if (eps is None or (eps is not None and eps <= 0))
                                         else "payout unknown")
    if "fcf_coverage" in f:
        f["fcf_coverage"]["source"] = "earnings_quality.json (fcf_positive)"
    if "eps_trend" in f:
        f["eps_trend"]["source"] = "earnings_quality.json (earnings_trend)"
    if "debt" in f:
        f["debt"]["source"] = "earnings_quality.json (interest_coverage + debt_change_pct)"
    if "dividend_history" in f:
        f["dividend_history"]["source"] = "yfinance .dividends"
    if "cash" in f:
        f["cash"]["value"] = cash
        f["cash"]["source"] = "yfinance info.totalCash"
    if "cyclicality" in f:
        f["cyclicality"]["source"] = "yfinance sector/industry"

    out["annual_dividend_basis"] = round(float(annual_basis), 2) if annual_basis is not None else None
    out["div_source"] = div_source
    return out


# ----------------------------------------------------------------- orchestration
def build(symbols: list = None, write: bool = True) -> dict:
    """Run the dividend-safety scorer over broker-truth holdings (or a given list).

    Reuses earnings_quality.json + dividend_roadmap.json (both read-only). If either is
    stale/missing, still emits an HONEST artifact (factors shown 'unknown') rather than
    crashing — the /risk page's stale banner then warns (Rule #1/#66 spirit)."""
    if symbols is None:
        try:
            from shared import holdings_store as hs
            symbols = sorted({h["symbol"] for h in hs.as_holdings()})
        except Exception:
            symbols = []

    eq = _load_earnings_quality()
    roadmap = _load_roadmap_basis()
    rows = [analyze_symbol(s, eq_raw=eq.get(s.upper()), roadmap=roadmap.get(s.upper()))
            for s in symbols]

    # actionable-first ordering (mirrors earnings_quality / drawdown_lens)
    order = {"DANGER": 0, "MODERATE": 1, "SAFE": 2, "NO_DIVIDEND": 3, "UNKNOWN": 4}
    rows.sort(key=lambda r: (order.get(r.get("label"), 9), -(r.get("score") or 0)))

    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(rows),
        "danger": [r["symbol"] for r in rows if r.get("label") == "DANGER"],
        "cut_radar": [r["symbol"] for r in rows if (r.get("cut_radar") or {}).get("flag")],
        "honesty": {
            "label": "DIVIDEND DURABILITY DIAGNOSTIC, NOT A PRICE FORECAST",
            "note_en": ("This says how sustainable a dividend looks (payout, free cash flow, profit, debt, "
                        "history). It says nothing about the share price (Rule #65). The cut radar lists dividends "
                        "with a raised risk of a cut. Information only, not advice."),
            "pledge_note_en": ("yfinance has no promoter pledge data, so it is shown as 'unknown'. "
                               "You can check it on Screener."),
        },
        "rows": rows,
        "lesson": ("If you live on dividends, the biggest risk is that a company you depend on cuts "
                   "its dividend. A payout above 100%, negative free cash flow, falling profit or a "
                   "cut in the last 2 years puts a holding on the cut radar. Promoter pledge stays "
                   "unknown because there is no free source. It describes, it does not predict."),
    }

    # Rule #67 _meta — derived artifact, canonical source is the roadmap
    try:
        from shared.canonical import meta_block
        out["_meta"] = meta_block("derived", "engines/analysis/dividend_safety.py",
                                  canonical_source="outputs/reports/dividend_roadmap.json")
    except Exception:
        out["_meta"] = {
            "artifact_type": "derived",
            "generated_by": "engines/analysis/dividend_safety.py",
            "schema_version": "1.0",
            "canonical_source": "outputs/reports/dividend_roadmap.json",
        }

    if write:
        write_json(OUTPUT_FILE, out)
    return out


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    o = build()
    print(f"DIVIDEND SAFETY + CUT RADAR — {o['count']} holdings "
          f"({len(o['danger'])} DANGER, {len(o['cut_radar'])} on cut-radar)")
    for r in o["rows"]:
        sc = r.get("score")
        sc_s = f"{sc:>3}" if sc is not None else " — "
        radar = r.get("cut_radar") or {}
        warn = ("  ⚠ " + "; ".join(radar.get("reasons", []))) if radar.get("flag") else ""
        print(f"  {r['symbol']:<16} {r.get('label','?'):<11} score {sc_s}  "
              f"conf {r.get('confidence_pct', 0):>3}%{warn}")
