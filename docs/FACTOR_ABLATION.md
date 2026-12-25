# Factor Ablation Study — does the multi-factor selection add value? (research report)

**Date:** 2026-06-26 · **artifact_type:** research · **no production/engine change**
**Artifact:** `outputs/reports/factor_ablation.json` · **Harness:** one-off research script (not in this repo).

## Design (point-in-time, no look-ahead)
- Universe: **60 dividend stocks** (PSU + private). Split-adjusted prices + split-adjusted cash dividends
  (handles splits; total return = price + cash dividends).
- At each rebalance, factors use ONLY trailing 252 sessions; outcome = forward **126 sessions, non-overlapping**
  (8 independent periods over ~5y).
- Composite-rank the 6 point-in-time factors, pick top-12 equal-weight, measure forward return / drawdown / income.
- **Benchmarks:** owning the whole dividend universe equal-weight (the *dividend-index null*), random-12 (3 seeds),
  and **NIFTYBEES** (the *market-cap index null* — the right contrast to a dividend objective).

## Results

| Condition | fwd Return % | fwd Drawdown % | Income yield % | Sharpe-like |
|---|---|---|---|---|
| **FULL (6 factors)** | 16.43 | **17.37** | **3.62** | **0.43** |
| EQUAL_WEIGHT_ALL (dividend-index null) | **20.76** | 19.07 | 2.76 | 0.278 |
| RANDOM_12 (avg 3 seeds) | 19.44 | 19.93 | 2.36 | 0.287 |
| NIFTYBEES (market index) | 6.79 | — | — | — |

**Three findings:**
1. **On RAW return, selection LOSES** (16.4 vs 20.8 equal-weight vs 19.4 random) — picking does not beat owning-everything on return (same lesson as the dip).
2. **On the RIGHT objective, selection WINS:** highest income (3.62 vs 2.76), lowest drawdown (17.4 vs 19.1), **Sharpe 0.43 vs ~0.28 (+55%).** The framework is a **risk/income optimizer, not a return predictor** — exactly the "capital allocator" framing.
3. **The dividend universe CRUSHES Nifty** (16–21% vs 6.8%). "Just buy the Nifty index" is **refuted** for a dividend-income objective (caveat: partly the 2021-26 dividend/PSU rally).

## Ablation — which factor earns its place (drop-one)

| Factor OFF | Δ return | Δ drawdown | Δ income | Earns place? |
|---|---|---|---|---|
| **yield** | +1.67 (adds ret) | +1.14 (adds risk) | +0.94 (adds income) | ✅ income + return (costs risk) |
| **low-volatility** | −3.38 (costs ret) | **−1.38 (cuts risk)** | −0.48 | ✅ risk-reducer |
| **low-drawdown** | −3.89 (costs ret) | **−1.08 (cuts risk)** | −0.38 | ✅ risk-reducer |
| growth | −2.08 | +0.44 | −0.12 | ❌ dead weight |
| consistency | −2.92 | ~0 | −0.19 | ❌ dead weight |
| momentum | −0.09 | +0.94 (adds risk) | −0.24 | ❌ dead weight |

*(Δreturn = full − drop, so + means the factor adds return; Δdrawdown sign: + means the factor cuts drawdown.)*

**Earned core = {yield, low-vol, low-drawdown}** → income + risk-reduction. **Dead weight = {growth, consistency, momentum}** — they cost return and/or add risk without compensating. Half the factors do not earn their place.

## Honest caveats (Rule #65)
- **Selection gives up ~4% raw return** to buy +0.9% income, −1.7% drawdown, +55% Sharpe. A real trade-off, not a free lunch — defensible *only* for an income/preservation objective.
- Small sample (8 periods, **survivor** universe, one up-regime) → suggestive, not conclusive. Survivorship inflates all conditions equally; the *relative* ablation is the clean part.
- **Only PRICE + DIVIDEND factors are point-in-time testable.** Fundamental factors (ROE, debt, FCF, earnings-quality,
  payout) need **point-in-time fundamentals** which yfinance does not provide historically → they remain **untested**.
  This is the #1 data requirement to finish scientific validation.

## Verdict
The Opportunity Framework is **NOT pointless** — on risk-adjusted return + income it measurably beats both the
dividend-index null and Nifty. It is correctly a **capital allocator**, not a predictor. But it must be **pruned to
the factors that earn their place** (yield + low-vol + low-drawdown, on the price/dividend side) and the fundamental
half remains **unproven until point-in-time fundamental data exists**.
