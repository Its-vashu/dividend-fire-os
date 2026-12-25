# ALPHA FORGE — Method

**Paper-only (Rule #57). Measure-not-predict (#65). Two-source (#66). One-canonical-KPI (#67).**

## Non-negotiable scientific rule
Optimize **expected out-of-sample information gain + expected economic value**, never "probability of finding a passing backtest." No running families until one passes. Every family is registered *before* its result is seen.

## The loop
1. Read the evidence frontier (`EVIDENCE_LEDGER.md` + `hypothesis_frontier.json`).
2. Generate candidates from the market-edge ontology (cross-sectional, price-path/microstructure, event-driven, fundamental-inflection, sector-structure, participant-behavior, derivatives, ensemble, India-structural, invented).
3. **Dedup against the 45 tested rows.** Drop any semantic duplicate of a KILLED family. Retest requires a NEW source class or materially different mechanism.
4. Score each: prior P(useful), economic value to the ₹50k/mo goal, data readiness, research cost, owner-capital suitability, independence.
5. Select one (or a small pre-registered batch) by expected value.
6. **Pre-register before computing** (hash the prereg dict; `verify_prereg` guards post-hoc mutation).
7. Acquire/validate PIT data (data_capability_matrix). No proxy without a *separate* pre-registered proxy study. Never a future-known constituent list. Never price where TRI is required without labeling.
8. Run the P0.2 harness: walk-forward + **matched-random control** + **buy-hold control**. An "edge" must beat BOTH.
9. Multiple-testing: BH-FDR across the family (now 46 tests).
10. Record result + WHY it passed/failed (raw signal? cost? tax? drawdown? instability? capacity? data? wrong mechanism?).
11. A failure may inspire a *different* mechanism — but parameter tweaking on the same sample is **not** a new hypothesis.

## Kill / promote gates
- **KILL** unless holdout net-of-cost portfolio CAGR ≥ buy-hold + 1%/yr **and** it beats matched-random across sub-periods.
- **PROMOTE to paper-forward** only after holdout + controls + FDR + robustness + capacity all pass.
- **DEPLOYABLE** only after the Rule #57 live-paper gate (≥60% on ≥30 resolved live signals) — and even then, owner sign-off; nothing auto-trades.

## Self-check (before any positive conclusion)
"If this result is false, why?" Inspect: leakage, stale/future constituents, delisting/survivorship, revised fundamentals, publication-date errors, corporate-action/split errors, price-vs-TRI confusion, overlapping events, pseudo-replication, correlated trials, parameter mining, benchmark mismatch, slippage, capacity, tax-lot realism, circuit-limit execution impossibility, illiquidity, regime concentration. **A spectacular backtest gets MORE skepticism, not less** (this is exactly how Rules #62/#65 caught the old 95.3%/76.6% overfits).

## Dormant harness tickets (must be built before any switching-class ADOPT)
- **T1** proper tax-lot accounting with FY loss set-off (current flat STCG haircut overstates drag).
- **T2** random control matched to strategy *switch count* for rotation/switching tests.
