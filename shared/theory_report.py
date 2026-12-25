"""
THEORY REPORT CARD — curated conclusions of the 17-Jun-2026 timing-theory check.

This is the CHECK RESULT (a historical conclusion), not a live computation. The
numbers behind every verdict were measured from real data (yfinance: S&P ^GSPC
1985+, Nifty ^NSEI 2007+, BTC-USD) and cross-checked a second time. See /scorecard for the still-LIVE momentum / presidential / valuation compute.

Honest spirit (Rule #65): this checks whether timing theories ACTUALLY worked. It is
not a predictor and must never be used to time trades. Genuine weak effects are
labelled honestly; junk is labelled junk.

Pure data + tally helpers — no I/O, no network.
"""
from __future__ import annotations

# ---- Benner 1875 chart: every marker, audited vs real history ----
# row: A=panic, B=high prices, C=low prices. verdict: HIT / HIT* / HIT (clean) / PARTIAL /
# MISS / UNCERTAIN. (HIT* = real but with an asterisk; see note.)
BENNER_MARKERS = [
    {"year": 1924, "row": "C", "said": "low year",   "happened": "Roaring-20s rally started", "verdict": "PARTIAL"},
    {"year": 1926, "row": "B", "said": "high year",  "happened": "+13.9%; bull ran 3 more years to 1929", "verdict": "MISS"},
    {"year": 1927, "row": "A", "said": "panic",      "happened": "+38% best year; crash came 1929", "verdict": "MISS"},
    {"year": 1931, "row": "C", "said": "low year",    "happened": "-52.7% worst year; bottom 18mo away", "verdict": "MISS"},
    {"year": 1935, "row": "B", "said": "high year",  "happened": "+24.8%; rally +70% into 1937", "verdict": "MISS"},
    {"year": 1942, "row": "C", "said": "low year",    "happened": "bottomed Apr-1942, +87% to V-J Day", "verdict": "HIT"},
    {"year": 1945, "row": "A/B", "said": "panic+high", "happened": "+26% up year; hedged double-label", "verdict": "PARTIAL"},
    {"year": 1951, "row": "C", "said": "low year",    "happened": "mid-bull, prices rising not low", "verdict": "PARTIAL"},
    {"year": 1953, "row": "B", "said": "high year",  "happened": "-1% then 1954 +45-52% (biggest move)", "verdict": "MISS"},
    {"year": 1958, "row": "C", "said": "low year",    "happened": "1957 bear made it cheap; record snapback", "verdict": "HIT"},
    {"year": 1962, "row": "B", "said": "high year",  "happened": "Kennedy Slide CRASH (-22.5%), not a top", "verdict": "PARTIAL"},
    {"year": 1965, "row": "A", "said": "panic",      "happened": "+12.5% mid-bull, no panic", "verdict": "MISS"},
    {"year": 1969, "row": "C", "said": "low year",    "happened": "START of a bear (-34% into 1970)", "verdict": "MISS"},
    {"year": 1972, "row": "B", "said": "high year",  "happened": "record high -> 1973-74 bear (-45%)", "verdict": "HIT"},
    {"year": 1978, "row": "C", "said": "low year",    "happened": "flat +1.1%; base-rate up-leg", "verdict": "PARTIAL"},
    {"year": 1980, "row": "B", "said": "high year",  "happened": "+25.8% best year; missed ~26%", "verdict": "MISS"},
    {"year": 1981, "row": "A", "said": "panic",      "happened": "Volcker bear (-27%), rates ~19-20%", "verdict": "HIT"},
    {"year": 1985, "row": "C", "said": "low year",    "happened": "+14.6/+16.9/+31.4 but mid-bull (mislabel)", "verdict": "PARTIAL"},
    {"year": 1989, "row": "B", "said": "high year",  "happened": "-6.6 then a decade-long bull", "verdict": "MISS"},
    {"year": 1996, "row": "C", "said": "low year",    "happened": "+31/+66/+98 but melt-up, not low (mislabel)", "verdict": "PARTIAL"},
    {"year": 1999, "row": "A/B", "said": "panic+high", "happened": "-10.1/-21.9/-40.1 dot-com bust", "verdict": "HIT*"},
    {"year": 2005, "row": "C", "said": "low year",    "happened": "+13.6/+17.6/-27.6; GFC wiped 3yr; mid-bull", "verdict": "PARTIAL"},
    {"year": 2007, "row": "B", "said": "high year",  "happened": "S&P -38.5; Nifty -51.8; GFC", "verdict": "HIT (clean)"},
    {"year": 2012, "row": "C", "said": "low year",    "happened": "+29.6/+44.4/+43.3 but calm mid-bull", "verdict": "PARTIAL"},
    {"year": 2016, "row": "B", "said": "high year",  "happened": "+19.4/+12.0/+44.3; Nifty +28.6/+32.7/+48.7", "verdict": "MISS"},
    {"year": 2019, "row": "A", "said": "panic",      "happened": "YoY +16.3% UP; COVID was 2020 intra-year", "verdict": "MISS"},
    {"year": 2023, "row": "C", "said": "low year",    "happened": "+23.3/+43.5/+57.5 but AI rebound, not low", "verdict": "PARTIAL"},
    {"year": 2026, "row": "B", "said": "high year",  "happened": "future — no data", "verdict": "UNCERTAIN"},
]

BENNER_NOTES = [
    "Only 2007 is a clean, no-asterisk hit (Nifty -51.8%).",
    "1999 is real but 1yr late (top was Mar-2000) AND sits on two opposite rows (panic+high) = unfalsifiable labelling.",
    "2019 'COVID hit' is a window-trick: year-over-year the market was UP +16%; the 2020 dip recovered within 2020.",
    "Sell-calls (the real test) hit ~3/10 = 30%, worse than a coin flip.",
    "Buy-call 'hits' are mostly just 'markets rise 2/3 of years' = SIP, not Benner.",
    "You CANNOT tell a real hit from a false one in advance — same row, same label, different outcome.",
]

# ---- every major timing theory, ranked strongest -> junk ----
# bucket: weak (real-but-weak, context only) / noise / junk (unfalsifiable or fails)
THEORY_CARD = [
    {"theory": "Valuation / Shiller CAPE", "cycle": "valuation level", "testable": "Yes",
     "evidence": "US: starting CAPE predicts 10yr returns. India: P/E vs next-3yr return corr +0.11 (~zero)",
     "india": "Barely — too weak/slow", "verdict": "REAL-BUT-WEAK", "bucket": "weak"},
    {"theory": "Sell-in-May / seasonality", "cycle": "annual", "testable": "Yes",
     "evidence": "US: winter +7.3% vs summer +2.9% (mild). India: summer +6.4% vs winter +3.4%",
     "india": "REVERSED — actively misleading", "verdict": "REAL-BUT-WEAK (US) / FAILS (India)", "bucket": "weak"},
    {"theory": "Dow Theory (2-index confirm)", "cycle": "trend", "testable": "Yes",
     "evidence": "Slow momentum proxy; only payoff is sitting out bears; decays OOS, shrinks after costs",
     "india": "Largely untested", "verdict": "REAL-BUT-WEAK", "bucket": "weak"},
    {"theory": "Momentum / 12-mo trend (Asness)", "cycle": "trend", "testable": "Yes",
     "evidence": "US: matched buy-hold return, halved drawdown. India: 5.3% vs 10.7% buy-hold — FAILED",
     "india": "NO — failed in India", "verdict": "REAL abroad / FAILED India", "bucket": "weak"},
    {"theory": "Coppock Curve", "cycle": "long-term momentum", "testable": "Yes",
     "evidence": "A lagging monthly-momentum buy indicator; mild, late signals",
     "india": "Untested", "verdict": "REAL-BUT-WEAK (lagging)", "bucket": "weak"},
    {"theory": "Fred Harrison 18-yr real-estate", "cycle": "18 years", "testable": "Partly",
     "evidence": "Loose support for property cycles (Hoyt 1933); imprecise; about real estate not stocks",
     "india": "Property only", "verdict": "REAL-BUT-WEAK (property)", "bucket": "weak"},
    {"theory": "US Presidential 4-yr cycle", "cycle": "4 years", "testable": "Yes",
     "evidence": "S&P n~10: post-elec +17.1%, mid +2.9%, pre +16.4%, elec +6.0%. Weak, US-only",
     "india": "No synced cycle", "verdict": "NOISE / US-only", "bucket": "noise"},
    {"theory": "January Barometer", "cycle": "annual", "testable": "Yes (mechanical)",
     "evidence": "US 68% — but markets rise ~73% of years anyway. India 33% — worse than coin flip",
     "india": "Anti-signal in India", "verdict": "NOISE", "bucket": "noise"},
    {"theory": "Bitcoin 4-yr halving", "cycle": "4 years", "testable": "Barely (n=3)",
     "evidence": "12mo-after: +360% / +295% / +55% — only 3 points ever, decaying fast",
     "india": "N/A (global asset)", "verdict": "TINY-SAMPLE / DECAYING", "bucket": "noise"},
    {"theory": "Decennial (year last-digit)", "cycle": "10 years", "testable": "No (n=4-5)",
     "evidence": "Spread -6.2% to +24.8% at n=4-5 = pure noise; digit-5 failed OOS 2005 & 2015",
     "india": "Untestable", "verdict": "NOISE", "bucket": "noise"},
    {"theory": "Kondratiev Wave", "cycle": "50-60 years", "testable": "No (~3 cycles ever)",
     "evidence": "Only 3-4 cycles in all recorded history -> cannot be statistically validated",
     "india": "Untestable", "verdict": "UNFALSIFIABLE in practice", "bucket": "noise"},
    {"theory": "Lunar / Sunspot 11-yr", "cycle": "lunar / solar", "testable": "No",
     "evidence": "Lunar edge dies after costs; sunspot r ~ -0.02 (~zero); ~11 solar cycles ever",
     "india": "Over-fit, untestable", "verdict": "NOISE", "bucket": "noise"},
    {"theory": "Hindenburg Omen", "cycle": "breadth crash signal", "testable": "NYSE-wired",
     "evidence": "~75-80% false positives, no usable timing, one-sided recall",
     "india": "No credible Indian test", "verdict": "NOISE", "bucket": "noise"},
    {"theory": "Benner 1875 cycle", "cycle": "fixed dated", "testable": "Yes — and it FAILS",
     "evidence": "6/28 markers, only 1 clean, 0 exact panic hits, missed 1987 & 2008",
     "india": "No", "verdict": "JUNK", "bucket": "junk"},
    {"theory": "Martin Armstrong ECM (8.6yr)", "cycle": "8.6 years (pi)", "testable": "No",
     "evidence": "Proprietary, claims re-stated after the fact; no falsifiable public test",
     "india": "No", "verdict": "UNFALSIFIABLE", "bucket": "junk"},
    {"theory": "Elliott Wave", "cycle": "fractal waves", "testable": "No",
     "evidence": "Wave counts re-labelled after price moves; any outcome 'fits'",
     "india": "No", "verdict": "UNFALSIFIABLE", "bucket": "junk"},
    {"theory": "W.D. Gann (angles / squaring time)", "cycle": "geometric / astro", "testable": "No",
     "evidence": "Mystical, infinitely flexible, no testable claim",
     "india": "No", "verdict": "PSEUDOSCIENCE", "bucket": "junk"},
]

BOTTOM_LINE = [
    "Almost every famous timing cycle was discovered on US data; the few that are real "
    "(valuation, momentum, sell-in-May) weaken, vanish, or REVERSE on Indian markets.",
    "India's history is too short (Sensex 1979, Nifty 1996) to validate decade-scale cycles "
    "— you get 3-4 observations, which is noise by definition.",
    "No calendar / lunar / digit / chart-geometry signal reliably beats simply staying invested in India.",
    "What compounds wealth: automate a SIP, stay invested, kill cost & tax, and grow your INCOME "
    "(the one 'edge' with zero overfitting risk). No trade edge is validated: dip-hold +3% was falsified (random entry beats it).",
]


def benner_tally(markers=BENNER_MARKERS):
    """Count HIT / PARTIAL / MISS / UNCERTAIN across the Benner markers. PURE."""
    t = {"hit": 0, "partial": 0, "miss": 0, "uncertain": 0, "total": len(markers)}
    for m in markers:
        v = m["verdict"].upper()
        if v.startswith("HIT"):
            t["hit"] += 1
        elif v.startswith("PARTIAL"):
            t["partial"] += 1
        elif v.startswith("MISS"):
            t["miss"] += 1
        elif v.startswith("UNCERTAIN"):
            t["uncertain"] += 1
    return t


def theories_grouped(card=THEORY_CARD):
    """Group the report card into weak / noise / junk buckets (order preserved). PURE."""
    out = {"weak": [], "noise": [], "junk": []}
    for row in card:
        out.setdefault(row["bucket"], []).append(row)
    return out
