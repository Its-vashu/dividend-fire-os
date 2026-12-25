# The Free-Data Dividend Operating System — Final Research Architecture

**Date:** 2026-06-26 · **artifact_type:** research (capstone)
**Premise:** publication-grade *historical* validation is impossible on free
data — survivorship, no point-in-time fundamentals, no delisted names, no institutional datasets, no long
dividend-index history. This document does **not** try to buy past those limits. It defines the strongest
**scientifically defensible** system buildable on free public data, designed to stay useful for 20 years.

> Governing realism: **no data — free or paid — predicts the future.** Therefore the OS's value must rest on
> *facts and proven principles* (which free data establishes), not on *forecasts* (which nothing establishes).

---

## 1–2. Permanent limitations (never overcome without commercial data) and what they materially affect

| # | Permanent limitation (free data) | Capital Preservation | Dividend Growth | Decision Quality |
|---|----------------------------------|:--------------------:|:---------------:|:----------------:|
| L1 | **Survivorship** — only living tickers; delisted/merged/bankrupt names gone | ✓ understates blow-up/cut risk | ✓ overstates growth persistence | ✓ inflates every backtest |
| L2 | **No point-in-time fundamentals** — only today's snapshot, not as-known-then | ✓ can't validate safety screens | ✓ can't validate growth predictors | ✓ can't validate quality/value |
| L3 | **No long dividend-index history** — no clean strategy benchmark | – | – | ✓ no clean outperformance test |
| L4 | **No institutional datasets** (granular flows, PIT ownership, alt-data) | – | – | ~– (mostly prediction inputs, already Rule #65-dead) |
| L5 | **Forward returns unknowable** (universal — paid data doesn't fix it either) | – | – | ✓ caps all prediction permanently |
| L6 | **India corporate-action gaps** (bonus/demerger/special-div in free sources) | minor | ✓ dividend-measurement accuracy | minor |
| L7 | **Short/small survivorship-free clean history** (~5-15y, few bears) | ✓ no bear-tested preservation proof | ✓ low power | ✓ low statistical power |

**Read:** the limits cripple *validation* (L1, L2, L7) and *prediction* (L5) — but they do **not** touch the
*present-state facts* free data measures directly, nor the *principles* external literature already proves.

---

## 3. Classification

### A — Scientifically PROVEN using free data (the bedrock)
*Deterministic present-state FACTS + mathematically/externally proven principles. No backtest needed — true by measurement or by theorem.*
- **A1 Diversification reduces single-stock variance** (Markowitz 1952) — present-state portfolio math.
- **A2 Present-state risk facts** — concentration %, realized volatility, drawdown, beta. Measured, not forecast.
- **A3 Present-state income facts** — current yield, payout ratio, coverage from *current* financials, actual dividend-paid record (for survivors). Facts.
- **A4 Payout > 100% is unsustainable** — arithmetic theorem.
- **A5 Liquidity floor → never a forced seller** (Klarman; arithmetic of forced liquidation) — preservation.
- **A6 Turnover/cost discipline raises net return** (Barber-Odean 2000; arithmetic). 
- **A7 Mechanical exit removes disposition error** (Odean 1998) — behavioral fact.
- **A8 Multi-source data cross-check prevents acting on wrong data** (Rule #66; the face-value-split incident) — process fact.

### B — Strongly supported, not fully provable on free data → **Evidence Collection**
*Strong external evidence; free data cannot validate in-system (L1/L2). Validate forward, over years.*
- **B1 Quality/accruals screen avoids blow-ups** (Piotroski 2000, Sloan 1996, Beneish 1999, Novy-Marx 2013).
- **B2 Dividend-safety screen avoids cuts** (Ned Davis: cutters lag).
- **B3 Low-vol / low-drawdown reduces forward risk-adjusted loss** (Baker-Bradley-Wurgler 2011).
- **B4 Valuation guardrail — don't overpay** (Fama-French; droughty).
- **B5 The composite (quality+safety+low-vol) improves capital preservation** — the system hypothesis.

### C — Impossible to validate on free data → **Archive (knowledge-mined, not deleted)**
- **C1** Any fundamental-factor historical backtest (needs PIT fundamentals).
- **C2** Any survivorship-corrected backtest including dead names.
- **C3** Real long-horizon dividend-index outperformance.
- **C4** Multi-decade, multi-regime factor validation.

### D — Never worth pursuing → **Permanently rejected**
- **D1** Price-direction / next-day / timing prediction (falsified + Rule #65).
- **D2** Macro / sector / cycle timing (measured-dead, reverses in India).
- **D3** "Buy-the-dip" as an *edge* (falsified 26-Jun — drift, not mean-reversion).
- **D4** Alt-data / HFT / institutional-flow chasing on a small retail book (irrelevant + Rule #65).
- **D5** Accuracy-chasing to "100%" / overfit multi-factor scores (the 154-engine graveyard).
- **D6** Kelly/edge-based sizing on a non-existent edge.

---

## 4 & 8. The redesign — FINAL free-data architecture (built on Category A)

A **deterministic Dividend Operating System** whose job is to *measure facts, enforce proven rules, and record
the future* — never to predict.

```
 LAYER 0 — DATA INTEGRITY (Rule #66)         free multi-source cross-check; the foundation of every number
        │
 LAYER 1 — PRESENT-STATE FACT ENGINE         deterministic, free-data-verifiable FACTS:
        │   (Category A2/A3/A4)                yield · payout · current coverage/debt · dividend-paid record ·
        │                                      concentration % · volatility · drawdown · valuation-vs-own-history
        │
 LAYER 2 — PROVEN-RULE ENFORCEMENT            mathematically/behaviorally proven, no forecast:
        │   (Category A1/A4-A8)                diversification caps · payout>100% disqualifier · liquidity floor ·
        │                                      turnover/cost discipline · mechanical thesis-break exit
        │
 LAYER 3 — EVIDENCE COLLECTION (Category B)   record today's screen-flags → measure forward outcomes
        │   the survivorship-FREE forward test  (cuts, drawdowns, income). Time, not money, validates B.
        │
 LAYER 4 — GOVERNANCE (Rule #65/#57/#67)      no direction claims · paper-gated · canonical KPIs · artifact typing
```

**What the user sees:** a dashboard of *present-state facts* + *rule-flags* + an *accumulating forward-evidence
scorecard* — **not** a buy-signal generator. Output verbs are MEASURE / FLAG / RECORD, never PREDICT.

## 5. Category B → Evidence Collection (the key move)
Free data cannot backtest B (survivorship/PIT). But **forward data is survivorship-free by construction.**
So B is validated by *recording decisions today and observing outcomes over years* — the decision journal + the
Rule #57 gate, generalized: "stocks flagged DANGER vs SAFE today → did they actually cut over the next N years?"
**This is the one validation path that needs time, not money.**

## 6. Category C → Archive
Take out of the live code with a note: *"requires institutional PIT/delisted data — re-open only if a vendor is acquired."*
Knowledge-mined (the lessons stay in the Economic KB), code dormant. Not deleted (Rule #65 history).

## 7. Category D → Permanent rejection
Hard-locked as do-not-rebuild (Rule #65). No future trigger re-opens D.

---

## 9. Maximum scientific confidence achievable on free data — *ever*

| Layer | Ceiling | Why |
|-------|---------|-----|
| **A (facts + proven principles)** | **90–95%** | measured facts + theorems + settled external literature — not predictions |
| **B (screens actually help), after years of forward evidence** | **~60–70%** | survivorship/PIT bar a clean backtest; forward proof is slow (decades for bear-tested power) |
| **System-as-a-whole "it adds value vs alternatives"** | **~60%** | bounded by the inability to do survivorship-free multi-regime validation |

**Honest ceiling: ~60–65% system confidence, sitting on a 90%+ fact/principle layer.** That is *sufficient* for a
preservation/income/discipline OS — you do not need 95% to avoid blowing up and stay invested. You only need 95%
for prediction, which is rejected. **Design consequence:** anchor all of the system's *value* in the 90% layer
(facts + discipline); treat the 60% layer (factor edges) as a bonus under evidence collection, never as load-bearing.

## 10. Future improvements that require institutional-quality data vendors
*(Unlock Category C only; nothing in A/B/D needs them.)*
1. **Survivorship-free historical universe with delisted names** (India: CMIE Prowess / Capitaline; global: CRSP).
2. **Point-in-time fundamentals** (Prowess / Capitaline / Bloomberg / Refinitiv) — to backtest the fundamental factors.
3. **Long dividend-index total-return history** — a clean strategy benchmark.
4. **Granular PIT institutional flows / ownership** — marginal value; mostly Rule #65-dead anyway.

---

## The 20-year design principle (the one insight that makes this last)

Money buys you a clean **past**; time buys you a clean **future**. Free data denies the past — so **stop
backtesting history (impossible) and start rigorously recording the future (survivorship-free by construction).**
The free-data system's compounding asset is its **forward decision-and-outcome ledger**: by year 20 it becomes a
real, survivorship-free, multi-regime track record that no purchased backtest could ever equal. The architecture is
therefore deliberately **fact-anchored, prediction-free, and evidence-accumulating** — useful on day 1 (facts +
discipline) and *more* trustworthy every year (Category B converging) without ever needing a vendor.
```
FINAL VERDICT: build A. collect B. archive C. reject D. measure facts, enforce proven rules, record the future.
Max free-data confidence ≈ 60–65% (on a 90% fact base) — and that is enough, because the goal is preservation +
income + discipline, not prediction.
```
