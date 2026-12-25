# Dip-Hold Generalization — Definitive Scientific Validation (research report)

**Date:** 2026-06-26 · **artifact_type:** research · **status:** definitive · **no production/user-facing change**
**Engine under test:** `engines/validation/dip_hold_oos.py` (the project's only "validated edge").
**Artifacts:** `outputs/reports/dip_generalization_experiment.json`, `dip_steelman.json`, `dip_clusterrobust.json`.
**Method note:** every dip-hold number uses the production `backtest()`; a mirror trade-collector
was HARD-ASSERTED to reproduce the engine on the original 20 (92.5% / +1.265% / 518 trades) before any
control was trusted. Controls/stats are research-only. yfinance, 5y, cost 0.66% round-trip, hold ≤ 180 sessions.

---

## Question
Is the measured dip-hold edge a real **mean-reversion / dip-timing edge**, or is it **drift / PSU-concentration /
survivorship / luck**? Does it generalize beyond the original 20-stock universe?

## Design
- **Held-out universe:** 47 quality dividend stocks, asserted **NONE in the original 20** (24 PSU + 23 private, 14 sectors).
- **Random-entry control:** identical exit logic (+target or 180-session timeout), matched trade count per stock,
  non-overlapping, uniform-random entry days, 3 seeds (42/7/99). Tests H2 ("it's just drift").
- **Uptrend-random control:** random entry but only when `close > MA200` (no dip). Isolates the MA200 filter's value.
- **Sector-neutral:** equal-weight each sector (removes PSU concentration).
- **Steelman:** repeated at targets 3% / 5% / 8% (does a cheaper dip-entry pay for bigger moves?).
- **Clustering-robust:** each stock collapsed to ONE paired number (dip net − random net); sign + Wilcoxon across
  47 independent stocks (immune to intra-stock autocorrelation).

## Results (target 3% unless noted)

| Condition | n | win% | Wilson95 | net%/trade | avg hold | maxDD% |
|---|---|---|---|---|---|---|
| ORIG20 (baseline) | 518 | 92.5 | [89.9, 94.4] | +1.265 | 22.9 | 87.8 |
| **HELD-OUT (dip)** | 1382 | 93.1 | [91.6, 94.3] | **+0.865** | 21.5 | 100.0 |
| HELD-OUT PSU | 869 | 94.2 | [92.5, 95.6] | +0.919 | 18.3 | 99.8 |
| HELD-OUT private | 513 | 91.0 | [88.2, 93.2] | +0.774 | 27.1 | 95.5 |
| **HELD-OUT random** | 1382 | **97.1** | [96.2, 98.0] | **+1.905** | 10.6 | 80.9 |
| HELD-OUT uptrend-random | 1382 | 95.6 | [94.6, 96.7] | +1.514 | 13.4 | 95.8 |
| HELD-OUT sector-neutral | — | 90.1 | (eq-wt sector) | **+0.288** | — | — |

**Steelman (dip vs random, both controls beat dip at every target; deficit GROWS):**

| target | dip net | random net | dip − random | p (naive) |
|---|---|---|---|---|
| 3% | +0.865 | +1.905 | **−1.04** | <0.001 |
| 5% | +1.907 | +3.385 | **−1.48** | 0.0001 |
| 8% | +3.345 | +5.418 | **−2.07** | 0.0002 |

**Clustering-robust (stock-level paired, n = 47 independent stocks):**

| target | dip beats random | median diff | sign-test p | Wilcoxon z, p |
|---|---|---|---|---|
| 3% | **2 / 47** | −0.852 | ~0 | −5.59, ~0 |
| 5% | **4 / 47** | −1.310 | ~0 | −5.71, ~0 |
| 8% | **3 / 47** | −1.781 | ~0 | −5.56, ~0 |

## Objections checked
- **Control fairness** — claimed greedy-fill bias. **Rejected:** faster random resolution (10.6 vs 21.5d) is the
  *effect* (dip enters at weakness, climbs back slower), not a sampling bias; shuffle is uniform and outcome-blind.
- **Survivorship asymmetry** — real mechanism, but **confirms** the verdict: "dip underperforms in trending markets" =
  underperforms always, since the MA200 filter only ever trades uptrends. (Also confirmed the universe was not
  cherry-picked: held-out mean return 157.7% < orig 234.8%.)
- **Clustering / effective-N** — the only serious objection; would soften the naive p. **Settled** by the stock-level
  paired test above (n=47 independent): random beats dip in 43–45/47 stocks, p≈0. Clustering does not flip the sign.
- **Attribution** — no flaw; honest attribution = "market drift + uptrend-membership"; dip-timing is subtractive.

## Edge-source attribution

| Candidate source | Contribution | Evidence |
|---|---|---|
| **Mean reversion (dip-timing)** | **NEGATIVE — FALSIFIED** | dip < random in 43–45/47 stocks, all targets, p≈0 |
| **Market drift** | **PRIMARY** | random entry alone wins 97%; uptrend-membership alone wins 95.6% |
| **Survivorship/selection of universe** | Large (inflates absolute win rates) | every entry wins ~95% on stocks known to have risen; cancels in dip-vs-random |
| **PSU concentration** | Carries ~67% of pooled NET | sector-neutral net collapses +0.865 → +0.288 |
| **Dividend/quality factor** | Embedded in the drift (low-vol up-drift) | not separately isolated |
| **Random luck** | Ruled out | replicated 3 seeds × 3 targets × 47 stocks, p≈0 |

## Falsification verdict
**D — the edge is mostly market drift** (with **C** secondary: PSU concentration carries the net).
**The mean-reversion / dip-timing hypothesis is FALSIFIED, high confidence.** Buying on a dip is *mildly
counterproductive* versus buying at a random moment, and the disadvantage grows with target size.

The engine's own docstring already said *"This is ownership-of-quality, not a trading 'edge' — high win-rate via
patience is expected."* This experiment makes that admission rigorous: the **patience/ownership (drift) is real and
positive; the dip-timing adds nothing and slightly subtracts.**

## Honest caveats
1. The strategy remains **net-positive** (+0.3% to +3.3%/trade) — but that is **drift + survivorship**, not a timing edge.
2. Absolute win rates (90–97%) are **survivorship-inflated** (the universe is stocks known to have risen). Forward,
   non-survivor win rate is unknown and lower. The clean inference is the *relative* dip < random.
3. Tested over one 5y window with a net-up bias; a full bear cycle lowers all numbers (consistent with the earlier
   59% decay finding) — but does not rescue dip vs random.
4. Conclusion covers liquid **quality-dividend** names; not small/illiquid/non-dividend/extreme-yield.

## Implications
- The project's "only validated edge" (dip-hold) is, on rigorous out-of-universe + control testing, **not a
  timing/selection edge.** Strictly, the system has **zero validated timing edge**; what works is *being invested in
  quality dividend stocks* (beta/drift) — which requires no engine and no dip-timing.
- This **vindicates Rule #57** (the paper gate correctly never passed — there is no edge to deploy) and **Rule #65**
  (measured reality overrides the claim; the system's own honesty caught what this now proves).
- For real money / Opportunity Fund: there is **no dip-timing alpha to compress the timeline.** Just SIP into quality
  and hold. **Lever-2 (income → SIP) remains the only real accelerator.**
- Suggested language change (future, gated): describe dip-hold as *patient quality-ownership (drift)*, and note that
  *dip-entry ≤ random-entry* — so the "buy the dip" framing on the opportunities surface is not an edge.
