# 📒 EVIDENCE LEDGER — Every Hypothesis Tested (Permanent Constitution-Evidence)

**Closed:** 03-Jul-2026 (P3.2 — Research Program Closure). This is the permanent record of every
hypothesis the research program tested, its final verdict, artifact, and status. Statuses:
**ADOPTED** (in policy) · **DO-NOT-RETEST** (killed, no retest without new OOS data) · **PARKED**
(not pursued — cost/benefit or data) · **DATA-INCOMPLETE** (untested, not killed) · **INFRA** (machine).

Benchmark note: index buy-hold controls use the **Nifty PRICE index (^NSEI, is_tri=0; TRI absent from DB)**. Kill verdicts conservative — true TRI benchmark bar is approximately +1.3%/yr higher.

Governing rules: measured-not-predicted (#65), two-source (#66), one-canonical-KPI (#67), paper-only (#57).

**Amended 08-Jul-2026:** row **B4v2** appended (B4 re-run under an owner-approved amended evidence standard). Still DATA-INCOMPLETE — RBI does NOT publish a Nifty P/E series, so the amended standard's named independent 2nd source does not exist; v1's structural blocker is confirmed, not overcome. Count: 40 → **41**; DATA-INCOMPLETE 3 → 4. No verdict on any other row changed.

**Re-certified 09-Jul-2026 (post-queue-exhaustion):** the 3-Jul P3.2 closure was HISTORICALLY TRUE AT TIME but PREMATURE re: the pre-closure queue (the queue had been stopped early, not finished). The queue was then reconstructed and COMPLETED — B4v2, P1.1v2, P1.6, P1.7, P1.8 all recorded after the original closure. Planned-research queue remaining = **0**. Final closure is now **re-certified from the exhausted queue**, not the earlier misunderstanding. No historical text rewritten; no measured verdict changed; row_count **45**; operate_mode remains **true**. (See `research_program_closure.json` → `final_recertification`.)

**Amended 09-Jul-2026 (P1.7 + P1.8 — smart-money queue exhausted):** the 2 genuinely-unexecuted smart-money-queue signals executed. **P1.7 bulk/block-deals** (authentic NSE historicalOR CSV, 63,746 deals 2019-2023, 4,440 net-buy events) → **KILLED** (beats random but underperforms real NIFTY +29% every holding; frozen buy-hold bar was a −6.71% survivor-biased junk-universe artifact). **P1.8 promoter pledge-revoke** (NSE corporates-pit, 11,217 obs / 234 symbols / 953 revoke events) → **KILLED** (fails net-CAGR≥buy-hold+1 at all holdings). Both DISTINCT (not subsumed), gates PASSED, preregs locked pre-data. IDs are bookkeeping labels assigned post-reconstruction. Count: 43 → **45**; KILLED-DNR 13 → 15. Closure/operate-mode UNCHANGED.

**Amended 09-Jul-2026 (P1.6):** row **P1.6** appended — options-positioning completeness test EXECUTED (was a frozen-roadmap STUB, never run). Roadmap froze no binding thresholds → ONE fresh prereg locked BEFORE data (`515207760c137c55`). Authentic NSE F&O bhavcopy ingested (2019-2023, 1230 trading dates, PIT PCR+max-pain, 10-date spot check PASS); gate **PASSED**; harness backtest of both frozen signals = net-NEGATIVE every sub-period, far below buy-hold → **KILLED**. Count: 42 → **43**; KILLED-DNR 12 → 13. Closure/operate-mode UNCHANGED.

**Amended 09-Jul-2026:** row **P1.1v2** appended (P1.1 insider-cluster FINAL RETRY). The authentic NSE **per-symbol** corporates-pit historical source WAS found (2015-2026; 17,435 disclosures / 392 symbols; disclosure-date PIT), the data gate **PASSED**, and the FROZEN original P1.1 economic prereg (hash `863eb337c184c215`, unchanged) was measured through the P0.2 harness on 752 clusters and **KILLED** (beats random but fails C1 net-CAGR≥buy-hold+1 at all holdings; survivor-optimistic; source-scope hash `141d89a552b06f1a`). The original **P1.1 row stays DATA-INCOMPLETE (historical, not mutated)**. Count: 41 → **42**; KILLED-DNR 11 → 12. No verdict on any other row changed.

## A. Rs 50k/mo path — 21-hypothesis tournament
Artifact: `checkpoint_tournament_results.json` (2-Jul-2026).

| # | Hypothesis | Verdict | One-line reason | Status |
|---|-----------|---------|-----------------|--------|
| H0 | Stock-selection alpha (own results) | KILLED | best walk-forward bucket net −0.54%/trade; live paper 22.5%/111; falsifications understated the negative | DO-NOT-RETEST |
| H1 | Aggressive allocation tinkering | KILLED | ~0y saved; allocation is not the lever | DO-NOT-RETEST |
| H2 | Factor tilt (momentum/lowvol index funds) | MINOR | +0.3y max; only via low-cost index funds | ADOPTED-MINOR |
| H3 | REIT/InvIT terminal architecture | KEEP-TERMINAL | +0.9y; terminal income only, NOT during accumulation | ADOPTED-TERMINAL |
| H4 | Option income | KILLED | ruin risk; no free premium | DO-NOT-RETEST |
| H5 | Leverage (2x) | KILLED | median unchanged, ruin ×3 | DO-NOT-RETEST |
| H6 | Selection alpha (2nd angle) | KILLED | same as H0 — no edge net of costs | DO-NOT-RETEST |
| H7 | Global/international sleeve | NEUTRAL | ~0y (de-risk only); NEVER at premium (MON100 +21% over iNAV) | PARKED |
| H8 | Tax architecture (87A/LTCG/HUF) | KEEP | +0.4y | ADOPTED |
| H9 | Career income → Rs 1-2L/mo | KEEP — THE LEVER | ~2.5y+; income dominates portfolio technique by 18-43× | ADOPTED-PRIMARY |
| H10 | Remote USD freelance income | KEEP | +1.0y | ADOPTED |
| H11 | Business/side income | MINOR | +0.2y | PARKED-MINOR |
| H12 | Direct real estate | KILLED | illiquid, lumpy, no edge for this capital | DO-NOT-RETEST |
| H13 | Withdrawal architecture | NEUTRAL | ~0-0.3y, overlaps H3 | PARKED |
| H14 | Robustness kit (insurance/buffer) | MINOR | +0.1y; catastrophic-tail insurance ~Rs 6-8k/yr | ADOPTED-MINOR |
| H15 | Neglected-asset sweep (P2P/MLD/staking/chit) | KILLED | risk-adjusted losers | DO-NOT-RETEST |
| X1.1 | Second household income | KEEP | +0.6y; double 87A/1.25L LTCG | ADOPTED |
| X1.2 | Hybrid goal architecture (low-hour income into the 50k) | PARTIAL | +2.5y but GOAL REDEFINITION — needs user YES/NO | PARKED-PENDING-USER |
| X1.3 | Overseas work stint | KEEP | +0.7y optional | ADOPTED-OPTIONAL |
| X1.4 | Referral-first job funnel | SUPPORT | execution engineering for H9 | ADOPTED-SUPPORT |
| X2.1 | Expense-floor engineering | MINOR | +0.45y (lower fixed-expense band) | ADOPTED-MINOR |

**Tournament theorem:** income (H9) >> all portfolio technique; alpha ceiling +3%/yr saves only 1-2y and cannot close an 18-43× contribution gap. 5y impossible, 7y tail-only, 9-11y realistic via the income stack.

## B. Research infrastructure + edge tests (P-series)

| # | Test | Verdict | One-line reason | Status | Artifact |
|---|------|---------|-----------------|--------|----------|
| P0.1 | Goal Timeline Engine | BUILT | canonical years_to_goal recalc (det + 10k MC); not a predictor | INFRA/ADOPTED | outputs/reports/goal_timeline.json |
| P0.2 | Edge-Test Harness + research DB | BUILT | the standardized walk-forward + 2-control machine every edge must clear | INFRA/ADOPTED | outputs/reports/harness_acceptance.json |
| P1.1 | Insider / promoter-buying clusters | DATA-INCOMPLETE | no free 2015+ structured SEBI-PIT feed (NSE empty shell / BSE HTML) | DATA-INCOMPLETE | outputs/reports/insider_cluster_test.json |
| P1.1v2 | Insider clusters — FINAL RETRY (09-Jul-2026) | KILLED | authentic NSE PER-SYMBOL corporates-pit source FOUND (2015-2026, 17,435 disclosures/392 symbols); gate PASSED; frozen prereg 863eb337c184c215 measured on 752 clusters → beats random but fails C1 (holdout net CAGR ≥ buy-hold+1) at all 3 holdings, inconsistent sub-periods, survivor-optimistic | DO-NOT-RETEST (this signal/thresholds on NSE-PIT survivor universe) | outputs/reports/insider_cluster_retry.json |
| P1.2 | PEAD / earnings-surprise (SUE) | KILLED | gate passed (219 stocks ≥8q); holdout net CAGR 0.4-2.66% << Nifty 10.31%, no edge vs random | DO-NOT-RETEST (same panel) | outputs/reports/pead_test.json |
| P1.3 | Delivery% / volume microstructure | KILLED | gate passed (91% cov); B_63 beats random but net CAGR +0.90/yr < BH+1 bar | DO-NOT-RETEST (same panel) | outputs/reports/delivery_micro_test.json |
| P1.4 | FII/DII flow (v1, NSE cash) | DATA-INCOMPLETE | NSE cash FII/DII API recent-only; no historical archive | DATA-INCOMPLETE | outputs/reports/fii_flow_test.json |
| P1.4v2 | FII/DII flow (v2, NSDL/SEBI) | PARKED | official day-wise sources EXIST (NSDL Daily Trends + SEBI bulletins); parked on COST-BENEFIT | PARKED | outputs/reports/fii_flow_test.json → v2_nsdl |
| P1.5 | Sector rotation (top-2 momentum) | PARKED-ADVERSE (INVALID-DATA) | prereg required NSE sector TRI; run used price proxies (is_tri=0) → verdict invalid; DD/consistency adverse robust (bar exceeded 1.59-1.91× vs 1.2×) | PARKED-ADVERSE | outputs/reports/sector_rotation_test.json |
| P1.6 | Options-positioning (PCR/max-pain → Nifty timing) | KILLED | roadmap STUB → fresh prereg 515207760c137c55; authentic NSE F&O bhavcopy 2019-2023 (1230 dates, PIT PCR+max-pain, 10-date spot check PASS); gate PASSED; both frozen signals (PCR<1.0, spot<max-pain) net-NEGATIVE every sub-period, holdout CAGR ~15pp below buy-hold+1 → C1 fails | DO-NOT-RETEST (this signal/underlying) | outputs/reports/options_positioning_test.json |
| P1.7 | Bulk/block deals (net-buy → outperformance) | KILLED | smart-money queue signal, scanner-only, never measured → fresh prereg e3afa62de09fac8f; authentic NSE historicalOR CSV (63,746 deals 2019-2023, 4,440 net-buy events, PIT spot check PASS); gate PASSED; beats random but UNDERPERFORMS real NIFTY (+29%) every holding — the frozen "beat buy-hold+1" passed only vs a −6.71% survivor-biased junk-universe bar | DO-NOT-RETEST (survivor micro-cap universe) | outputs/reports/bulk_block_test.json |
| P1.8 | Promoter pledge-change (revoke → bullish) | KILLED | smart-money queue signal + P1.1 excluded-noise, never measured → fresh prereg eb0e890f7284babe; authentic NSE corporates-pit (11,217 promoter pledge obs / 234 symbols / 953 revoke events 2015-2026, PIT spot check PASS); gate PASSED; fails net-CAGR≥buy-hold+1 at all holdings, random beats at 3m | DO-NOT-RETEST (this signal/universe) | outputs/reports/pledge_change_test.json |
| P3.2 | Research program closure | CLOSURE | this ledger + corrections + attribution (not a hypothesis) | CLOSURE | outputs/reports/research_program_closure.json |

## C. Capital & risk policies (A-series)

| # | Policy | Verdict | One-line reason | Status | Artifact |
|---|--------|---------|-----------------|--------|----------|
| A1 | Capital allocation policy | ADOPTED | growth-heavy split (index 70 / global 25 / ladder 5) by measured terminal-income | ADOPTED | outputs/reports/allocation_policy.json |
| A2 | Position sizing policy | ADOPTED | Kelly-degenerate → caps; ruin guards on the measured edge | ADOPTED | outputs/reports/position_sizing_policy.json |
| A3 | Exit framework validation | KEEP-UNVALIDATED | only valuation_excess price-testable; generic diversification, not timing → kept (cuts concentration), not validated | KEEP-UNVALIDATED | outputs/reports/exit_framework_validation.json |
| A4 | Profit-booking policy | ADOPTED | quick-book BAN (measured −0.6%/trade); ladder-only booking | ADOPTED | outputs/reports/profit_booking_policy.json |
| A5 | Cash management policy | ADOPTED | freed capital, ladder idle @liquid, segregated buckets, no-hoarding | ADOPTED | outputs/reports/cash_management_policy.json |
| A6 | Tax implementation checklist | ADOPTED | H8 formalization; date-window brief reminders | ADOPTED | outputs/reports/tax_checklist.json |

## D. Overlays (B-series)

| # | Overlay | Verdict | One-line reason | Status | Artifact |
|---|---------|---------|-----------------|--------|----------|
| B1 | Vol-targeting overlay | KILLED | STCG + cost drag over 19y flips a small gross gain to a net loss | DO-NOT-RETEST | outputs/reports/vol_targeting_test.json |
| B2 | Risk-budget calibration | ADOPTED | "normal DD" bands + crash playbook, zero market-timing | ADOPTED | outputs/reports/risk_budget_policy.json |
| B3 | Regime-guard (macro-stress exit) | KILLED | cuts crash DD gross but STCG+cost costs 2.15%/yr → whole "exit-on-macro-stress" class DO-NOT-RETEST (cite B1+B3) | DO-NOT-RETEST | outputs/reports/regime_guard_test.json |
| B4 | Valuation-band SIP tilt | DATA-INCOMPLETE | Nifty trailing P/E has a single publisher + 2021 basis break → no 2-source series | DATA-INCOMPLETE | outputs/reports/valuation_tilt_test.json |
| B4v2 | Valuation-band SIP tilt (re-run under amended standard, 08-Jul-2026) | DATA-INCOMPLETE | amended standard named RBI as independent 2nd source — but RBI publishes NO Nifty P/E (verified: 431pp Handbook + live DBIE, "price earnings ratio"→0 records); NSE daily P/E also un-scrapable → v1's structural blocker confirmed, not overcome | DATA-INCOMPLETE | outputs/reports/valuation_tilt_v2.json |

## Pre-program foundational findings (context, not counted in the 45)
- **Dip-edge FALSIFIED** — the old "only validated edge" (dip-hold +3%) is drift+survivorship, not mean-reversion (random entry beats dip). See `docs/DIP_HOLD_GENERALIZATION.md` / dip_generalization_experiment.json.
- **Factor ablation** — multi-factor selection is a RISK/INCOME allocator, not a predictor (wins on income+Sharpe, loses on raw return).

## Normalized taxonomy (machine-readable; source of truth = research_program_closure.json)
Fixed vocabulary: ADOPTED · ADOPTED-MINOR · KILLED-DNR · PARKED · PARKED-ADVERSE · DATA-INCOMPLETE · INFRA · CLOSURE

```taxonomy
H0=KILLED-DNR
H1=KILLED-DNR
H2=ADOPTED-MINOR
H3=ADOPTED
H4=KILLED-DNR
H5=KILLED-DNR
H6=KILLED-DNR
H7=PARKED
H8=ADOPTED
H9=ADOPTED
H10=ADOPTED
H11=PARKED
H12=KILLED-DNR
H13=PARKED
H14=ADOPTED-MINOR
H15=KILLED-DNR
X1.1=ADOPTED
X1.2=PARKED
X1.3=ADOPTED
X1.4=ADOPTED-MINOR
X2.1=ADOPTED-MINOR
P0.1=INFRA
P0.2=INFRA
P1.1=DATA-INCOMPLETE
P1.1v2=KILLED-DNR
P1.2=KILLED-DNR
P1.3=KILLED-DNR
P1.4=DATA-INCOMPLETE
P1.4v2=PARKED
P1.5=PARKED-ADVERSE
P1.6=KILLED-DNR
P1.7=KILLED-DNR
P1.8=KILLED-DNR
P3.2=CLOSURE
A1=ADOPTED
A2=ADOPTED
A3=ADOPTED
A4=ADOPTED
A5=ADOPTED
A6=ADOPTED
B1=KILLED-DNR
B2=ADOPTED
B3=KILLED-DNR
B4=DATA-INCOMPLETE
B4v2=DATA-INCOMPLETE
```

**Headline tally (computed from the 45 rows): ADOPTED 13 · ADOPTED-MINOR 4 · KILLED-DNR 15 · PARKED 5 · PARKED-ADVERSE 1 · DATA-INCOMPLETE 4 · INFRA 2 · CLOSURE 1 · SUM=45**

**Constitutional conclusion:** across 45 tests, NO portfolio timing/selection edge survived out-of-sample net of Indian costs+STCG on the survivor panel; returns come from broad market drift + contributions; the goal moves on INCOME (H9) + SIP, not alpha. (The whole smart-money signal queue is now measured: insider P1.1/P1.1v2, FII/DII P1.4/P1.4v2, options P1.6, bulk/block P1.7, pledge P1.8 — every one KILLED, PARKED, or DATA-INCOMPLETE; each beats random at best but never the real market net of costs.) Research program remains CLOSED; reopening requires a new source class or new goal + fresh pre-registration.

---

## E. ALPHA FORGE — separate reopened program (10-Jul-2026)
The owner reopened a SEPARATE alpha/capital-compounding program ("Alpha Forge") with a NEW-SOURCE-CLASS + fresh-prereg mandate. These rows are logged separately and do NOT alter the 45-row Dividend-FIRE constitution tally. Canonical machine copy: `outputs/reports/alpha_forge_scoreboard.json`. Registry: `docs/research/ALPHA_FORGE_HYPOTHESIS_REGISTRY.md`.

| # | Test | Prereg hash | Verdict | One-line reason | Artifact |
|---|------|-------------|---------|-----------------|----------|
| AF0 | Capital-compounding flywheel simulator | — | ANSWERED-NEGATIVE | Rs 25k active sleeve saves 0.0y realistic / ≤1.0y even at overfit fantasy 16.9% on the Rs50k/mo goal; sleeve ≈1% of needed corpus; corroborates ladder kill P(25k→4L by yr10)=0% | capital_compounding_simulator.json |
| AF1 | Overnight vs intraday decomposition | 936b7e7c9f243dec | KILLED-DNR (index) | overnight deeply negative net of daily-turnover cost, worse Sharpe than intraday, 0/3 subperiods positive on 4 indices; stock-level ticket NOT earned | overnight_intraday_test.json |
| AF2 | Nifty-50 index-ADDITION run-up | 6cb6e1d82fe3adf3 | KILLED-DNR | 2-source event list (23 events); mean run-up net excess −0.006%, bootstrap p vs random 0.47, 47.8% positive, no post-inclusion reversal; index-effect arbitraged away | index_reconstitution_test.json |
| AF6 | Turn-of-month / SIP-flow calendar | d65ca1a0629cb5d5 | WEAK / MINOR (cost-free only) | ^NSEI TOM +12.6 bps/day vs rest, robust across 4 indices BUT decayed 19.6→7.1 bps (SIP-era weaker → NOT SIP-caused) and tradeable version cost-killed (−1.34% vs +9.36% BH). Value = cost-free SIP-deployment-day micro-tilt, NOT a lever | turn_of_month_test.json |
| AF7 | Nifty-50 index-DELETION reversal | ffa3b880e5dee1f2 | KILLED-DNR | pre-registered collapse filter (0 bound); 21 events; mean post-deletion net excess −1.53%, p vs random 0.77 (worse than random); deleted names underperform, no oversold bounce | index_deletion_test.json |
| AF2v2 | Index-ADDITION run-up THROUGH the P0.2 harness | 54f88f3c230d5605 | KILLED-DNR | owner-directed upgrade: walk-forward train/validate/untouched-HOLDOUT + feasible-window matched-random + buy-hold + STCG; announcement-window entry (eff-15, primary-validated niftyindices press releases). HOLDOUT (7 ev): strategy net −1.18%/trade vs matched-random +2.27% (random beats by 3.45pp); BOUNDS survivorship overstates -> true edge worse | harness_af2v2_index_reconstitution.json |
| AF3 | Buyback tender-arb (model) | model (real anchors) | superseded by AF3v2 | explicit grid model; superseded by the measured AF3v2 below | buyback_arb_test.json |
| AF3v2 | Buyback tender-arb "MEASURED" | 83bf5d4e6926c8a5 | **INVALID-DATA** (KILLED-DNR RETRACTED 11-Jul on re-check) | A re-check found 0/7 events have an EXACT traceable post-facto SMALL-SHAREHOLDER acceptance ratio: values were narrative "~100%" (TCS 2018/20), the OVERALL-category ~24-35% mis-used as retail (TCS 2022/23), range-midpoints (Wipro 0.40/0.50), and an EX-ANTE EXPECTATION (Bajaj "expected 4-13%"→0.10); categories MIXED; 4/7 record dates unverified. Also the tax formula omits Sec 46A capital-loss + models the wrong (30%) investor. Numbers preserved historical-invalid; verdict retracted. → AF3 reverts to DATA-INCOMPLETE | buyback_arb_measured.json + af3_forensic_audit.json |
| AF8 | Dividend ex-date capture | 81ab41e5da79b7d3 | **CANDIDATE (original prereg)** — scientific claim UNCONFIRMED [WEAK was a VOIDED post-hoc change, 11-Jul] | 1110 events/28 stocks; passed the ONLY binding prereg criteria K1 (mean +0.30% > 0) & K2 (> random +0.09%) → original-prereg verdict = CANDIDATE. Scientific claim UNCONFIRMED: +0.21pp edge over random is NON-SIGNIFICANT (p=0.26), trivial. The earlier WEAK label came from a significance gate ADDED AFTER observing p=0.2595 → protocol violation, VOIDED. Legitimate downgrade/kill needs a FRESH significance-gated prereg (not run). | dividend_capture_test.json + af3_forensic_audit.json |
| AF9 | F&O expiry-week seasonality | 22c4266d96801b8a | WEAK/ADOPTED-MINOR | tested (DISTINCT from P1.6 = positioning-levels; AF9 = calendar/flow). Robust −3.97 bps/day expiry-week UNDERperformance, sign-consistent both eras; tradeable long-only cost-killed (−7.29% vs +9.31% BH) → cost-free "avoid deploying in expiry week" tilt only | expiry_week_test.json |
| I1 | INTERACTION turn-of-month × MIDCAP | (in artifact) | WEAK/ADOPTED-MINOR | mechanism CONFIRMED: midcap TOM gap 51.2 bps/day vs large-cap 12.5 (4× stronger; rest-of-month ~flat) — SIP over-weights mid/small. BUT tradeable midcap-TOM cost-killed (12.32% vs 16.58% BH) → cost-free midcap-SIP-deployment-day tilt, not a lever | interaction_ensemble_frontier.json |
| I2 | INTERACTION PEAD × small-cap illiquidity | — | DATA-BLOCKED | distinct (limits-to-arb, NEW universe — not a P1.2 same-panel retest); missing source = small-cap PIT earnings + DELISTED price series; retry when acquired | interaction_ensemble_frontier.json |
| I3 | INTERACTION FII-flow × sector | — | DATA-BLOCKED | needs sector-wise daily FII flow (NSDL/SEBI, P1.4 domain); retry when ingested | interaction_ensemble_frontier.json |
| I4 | INTERACTION regime × dip-hold | — | FORBIDDEN-RETEST (subsumed) | dip-hold FALSIFIED (random beats it); conditioning a dead signal on regime is re-mining, no independent info | interaction_ensemble_frontier.json |
| I5 | INTERACTION valuation × calendar | — | DATA-BLOCKED | needs 2-source Nifty P/E (B4/B4v2 DATA-INCOMPLETE); retry if a 2nd independent series appears | interaction_ensemble_frontier.json |
| ENS | ENSEMBLE of Alpha-Forge signals | — | NOT-CONSTRUCTIBLE (proven precondition failure) | every deployable-net component mean ≤ 0 except AF8 (+0.30%, NON-significant); convex combo of non-positive means is non-positive; diversification cuts variance not mean → cannot lift a return/timeline objective (risk-allocator value already A1) | interaction_ensemble_frontier.json |

**AF0 corrected (paired CRN, monthly):** flywheel months SAVED on the ~31-32y goal, 100% sweep, mean [95% CI]: Rs25k -> no_edge 0.86 [0,8], ladder 0.66 [0,6], alpha_ceiling 1.40 [0,13], fantasy 2.80 [0,23]; Rs1L @ fantasy 11.29 [0,62]. Realistic edges: median 0, P(faster)~0.20 (small positive mean is an idio-tail artifact). Single-digit MONTHS at most; not a lever. `capital_compounding_simulator.json` (v2).

> **11-Jul corrections:** the earlier check was incomplete on AF8 prereg chronology, AF9 expiry-calendar reconstruction, I1 common-sample inference, ensemble dimensional validity, and tax assumptions. Rulings: AF8 = CANDIDATE (original prereg) / scientific UNCONFIRMED (post-hoc WEAK voided); AF9 = INVALID-METHOD → corrective AF9c = KILLED-DNR (7.93% expiry-date mismatch); I1 mechanism CONFIRMED (cross-index difference +19.4 bps/mo, p≈0, survives FDR@54); ENSEMBLE = PROOF-INVALID/UNTESTED (units non-commensurable, not "NOT-CONSTRUCTIBLE"); the tax slab is an input, not assumed. Exact-ID counts machine-derived in `alpha_forge_id_registry.json` (guarded by `test_alpha_forge_registry.py`).
>
> **CORRECTION (11-Jul-2026):** AF3v2 KILLED-DNR was RETRACTED to **INVALID-DATA** on re-check (`af3_forensic_audit.json`) — its acceptance-ratio inputs were not exact/traceable (overall-vs-retail category mix, ranges→midpoints, an ex-ante expectation) and its tax formula omitted the Sec 46A capital-loss. **AF3 reverts to DATA-INCOMPLETE.** The "fully resolved / frontier exhausted" claim below is therefore **RETRACTED**: Alpha Forge is **NOT fully exhausted** — AF3 is an open data-blocked item (exact per-event small-shareholder acceptance ratios + verified record dates from company post-buyback filings / NSE-BSE-SEBI, ≥15 events, not yet fetched). All OTHER verdicts stand (AF1/AF2/AF2v2/AF7 KILLED valid; AF6/AF8/AF9/I1 WEAK; I4 FORBIDDEN-RETEST; ENSEMBLE NOT-CONSTRUCTIBLE; flywheel sim independent of AF3).

### Run of 11-Jul-2026 — AF8 confirmation + ensemble feasibility + data-path probe

| # | Test | Prereg hash | Verdict | One-line reason | Artifact |
|---|------|-------------|---------|-----------------|----------|
| AF8c | Dividend ex-date capture — OOS CONFIRMATION on a DISJOINT universe | fbb98b33452d1933 | **KILLED-DNR (OOS)** | Genuinely-untouched universe (59 dividend payers, DISJOINT from the touched original 28); significance gate declared INSIDE the hashed prereg (fixes the original post-hoc violation). n=1565 events (>> 300 power floor): mean capture net +0.50% vs matched-random +0.81% → edge **−0.31pp** (reversed); K2 (mean ≤ random) fired → KILLED-DNR. Survivorship works AGAINST the null yet still killed → robust. **AF8 original CANDIDATE is OOS-FALSIFIED.** | af8_confirm_disjoint.json |
| ENS | ENSEMBLE feasibility — MEASURED (replaces the invalid scalar proof) | — | **FEASIBILITY-NEGATIVE** | Synchronized daily NET streams (AF1 overnight, AF6 TOM, AF9c expiry, I1 midcap-TOM; common 4578 days). Correlations GENUINELY LOW (0.005–0.24 — confirming the old convex-combo scalar proof WAS invalid). BUT no equal-weight combo clears BOTH positive net return AND Sharpe>best-single: EW-all4 −28.4%/yr (AF1 drag); calendar-trio +3.17%/yr but Sharpe 0.197 ≪ single & far below index buy-hold. AF8 kill left 0 positive-net components → NOT-WORTH-WEIGHTED-PREREG. | ensemble_feasibility.json |

**Data-path probe (11-Jul):** **AF3** — lawful primary path now **PROVEN**: the reserved-category acceptance IS in each company's Post-Buyback Public Announcement (verified extractable on Infosys Dec-2025, reserved 181.27% response, pypdf text). Blocker downgraded to enumeration (≥15 events; no machine index; BSE API WAF-blocked) + OCR for scanned filings. Stays DATA-INCOMPLETE but **LOW-EV-DEFERRED** (capacity-trivial, ~0 goal impact). **I3** — daily-by-sector FII flow is **DATA-INFEASIBLE** (does not exist at any primary source; NSE daily FII is aggregate-only; only FORTNIGHTLY sector-wise exists, NSDL/CDSL since 2014, acquirable only via Playwright + ~300-page scrape).

**Registry after this run** (`alpha_forge_id_registry.json`, guarded by `test_alpha_forge_registry.py`): TOTAL_EXACT_IDS 18, MTF-family 55, KILLED-DNR 6, CANDIDATE **0**, SCIENTIFICALLY-UNCONFIRMED **0**, WEAK 2, DATA-BLOCKED-OPEN 4, PROOF-INVALID 0, OOS-SURVIVORS **0**, GENUINELY-OPEN **4** (I5, I3, AF3, I2 — all data-blocked/capacity-trivial). Frontier machine copy: `open_frontier.json`. Stopping point reached (0 candidate edges, 0 OOS survivors, 0 deployable; every open item data-blocked or capacity-trivial with an explicit retry condition).

**Alpha Forge FRONTIER conclusion (11-Jul, after corrections):** MOSTLY resolved, NOT fully exhausted. **KILLED-DNR (valid, measured OOS):** AF1 overnight, AF2 + AF2v2 index-add (AF2v2 through the standardized P0.2 harness — walk-forward + untouched holdout + both controls + STCG), AF7 index-delete. **INVALID-DATA → DATA-INCOMPLETE (retracted 11-Jul):** AF3 buyback tender-arb (acceptance-ratio inputs not exact/traceable; tax formula defective). **CANDIDATE (original prereg, scientific claim UNCONFIRMED):** AF8 dividend-capture (K1/K2 passed; the WEAK label was a VOIDED post-hoc significance gate; needs a fresh significance-gated confirmation). **WEAK/ADOPTED-MINOR** (real but cost-free-tilt-only): AF6 turn-of-month, AF9 expiry-week, I1 TOM×midcap. **DATA-BLOCKED:** I2/I3/I5 + AF3. **FORBIDDEN-RETEST:** I4 (falsified dip). **NOT-CONSTRUCTIBLE (proven, ≤1 marginally-positive component):** ENSEMBLE. Corrected paired-CRN monthly flywheel (independent of AF3): a Rs 25k active sleeve saves 0.86-2.80 MONTHS (median 0 realistic); not a lever. **0 OOS survivors / 0 CONFIRMED-deployable edges; 0 CANDIDATEs** (AF8 was OOS-FALSIFIED by AF8c on 11-Jul — see the overnight-run section above). Alpha Forge is **NOT fully exhausted** — I5/I3/AF3/I2 remain open (4), all data-blocked or capacity-trivial with explicit retry conditions and documented low expected goal-value. Paper-only (Rule #57); nothing deployed. The measured lever for Rs 50k/mo remains INCOME (H9) + SIP, OUTSIDE this frontier.
