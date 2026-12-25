# ALPHA FORGE — Hypothesis Registry

Every Alpha Forge hypothesis, its family, mechanism, prereg hash, and status. Prior 45 tests live in `EVIDENCE_LEDGER.md`; this registry covers the *new* program. Statuses: **TESTED-KILLED** · **WEAK/MINOR** · **OPEN-PREREG-PENDING** · **PARKED** · **CANDIDATE** · **PAPER-FORWARD** · **DEPLOYABLE**.

| ID | Family | Mechanism | New src class | Prereg hash | Prior | Status |
|----|--------|-----------|:---:|-------------|:---:|--------|
| **AF0** | simulation | small-sleeve compounding + profit-sweep flywheel | — | — | — | **ANSWERED-NEGATIVE** — ₹25k sleeve saves 0.0y realistic / ≤1.0y at fantasy 16.9%; income is the lever. `capital_compounding_simulator.json` |
| **AF1** | price-path / microstructure | overnight (close→open) premium vs intraday | no | `936b7e7c9f243dec` | 0.08 | **TESTED-KILLED** (index): overnight deeply negative net of daily turnover cost, worse Sharpe, 0/3 subperiods. `overnight_intraday_test.json` |
| **AF2** | mechanical forced-flow | Nifty-50 ADDITION forced index-fund buying → run-up | yes | `6cb6e1d82fe3adf3` | 0.15 | **TESTED-KILLED**: 23 events (2-source), mean run-up net excess −0.006%, p vs random 0.47, no reversal. `index_reconstitution_test.json` |
| **AF6** | calendar / participant-flow | turn-of-month SIP-flow bid | no | `d65ca1a0629cb5d5` | 0.12 | **WEAK/MINOR**: ^NSEI TOM +12.6 bps/day (robust) BUT decaying (19.6→7.1 bps) + tradeable cost-killed. Value = cost-free SIP-deployment-day tilt only, NOT a lever. `turn_of_month_test.json` |
| **AF7** | mechanical forced-flow (sell side) | Nifty-50 DELETION forced selling → reversal | yes | `ffa3b880e5dee1f2` | 0.12 | **TESTED-KILLED**: 21 events (collapse-filtered), mean post net excess −1.53%, p vs random 0.77 (worse than random); deleted names underperform. `index_deletion_test.json` |
| **AF2v2** | mechanical forced-flow | index-ADDITION run-up THROUGH the P0.2 harness (walk-forward+holdout+controls+STCG) | yes | `54f88f3c230d5605` | 0.15 | **TESTED-KILLED**: holdout (7 ev) strategy net −1.18%/trade vs matched-random +2.27% (random beats by 3.45pp); prereg criteria fail; BOUNDS overstates. `harness_af2v2_index_reconstitution.json` |
| **AF3** | corporate-action mechanics | buyback tender acceptance-ratio arb | yes | model | 0.20 | **REJECTED-EV + full-OOS DATA-BLOCKED**: real ARs 17-24% + post-Oct-2024 slab tax → base net/event −0.46% (0-slab); optimistic sleeve excess −2.1%/yr; full OOS needs costly per-event registrar AR panel. `buyback_arb_test.json` |
| **AF8** | corporate-action / tax | dividend ex-date capture | no | pending | 0.06 | **PARKED** — tax angle not counted; classic no-free-lunch otherwise. |
| **AF-ENS** | portfolio / ensemble | combine low-corr weak signals | no | — | 0.05 | **NOT-CONSTRUCTIBLE** — no positive-net component after 49 tests (only AF6 non-negative, and it's cost-free-only). |
| **AF9** | derivatives calendar | expiry-week pinning / drift | no | pending | 0.05 | **PARKED** — borderline duplicate of P1.6 (KILLED) + AF1 cost profile. |

**Multiple-testing family size:** 49 (45 ledger + AF1/AF2/AF6/AF7). BH-FDR applied to any positive claim; none survives as a tradeable positive.

**Result:** 4 new mechanism-first India-specific families tested → 3 KILLED-DNR + 1 WEAK (cost-free calendar tilt). The new program reproduces the constitutional exhaustion from its own evidence. Every remaining open family is capacity-trivial, tax-neutral, non-constructible, or data-blocked.

**Registry rule:** no ID advances past OPEN without a hash locked *before* data; no ID reaches CANDIDATE without beating both controls in holdout across subperiods; no ID reaches DEPLOYABLE without the Rule #57 live gate + owner sign-off. Nothing auto-trades. **Do-not-retest:** all TESTED-KILLED rows.
