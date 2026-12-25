# ALPHA FORGE — System Map & Program State

**Mode:** research (paper-only, Rule #57) · **Canonical machine-readable copy:** `outputs/reports/alpha_forge_system_map.json`

## 1. What this program is

The owner reopened a **separate** research program — *Alpha Forge* — to hunt lawful, net-of-cost market-prediction and capital-compounding edge, with realized profits swept into the Dividend-FIRE core. The Dividend-FIRE core + its 45-row evidence ledger remain protected and separate.

The method is pre-registration, walk-forward, matched controls, holdout and no p-hacking (Rule #57/#65/#66/#67). The frontier is **not wide open**: the repo's evidence ledger shows most candidate families were already tested, as listed below.

## 2. The single most important finding

This is **not a greenfield**. The repo already ran a **45-row pre-registered evidence ledger** through the P0.2 walk-forward harness (with two mandatory controls: matched-random + buy-hold). It covers these families, on **authentic NSE PIT data**, not yfinance:

| Family | Ledger result | Data used |
|---|---|---|
| PEAD / earnings surprise | **KILLED** (P1.2) | 219 stocks ≥8q |
| Delivery% microstructure | **KILLED** (P1.3) | sec-bhavdata 91% cov |
| Options PCR / max-pain | **KILLED** (P1.6) | NSE F&O bhavcopy 2019-23 |
| Bulk / block deals | **KILLED** (P1.7) | NSE CSV 63,746 deals |
| Promoter pledge | **KILLED** (P1.8) | NSE corporates-pit 11,217 obs |
| Insider clusters | **KILLED** (P1.1v2) | NSE per-symbol PIT 17,435 disc |
| Vol-targeting / regime exit | **KILLED** (B1/B3) | index + STCG model |
| Leverage / options income | **KILLED** (H5/H4) | MC ruin |
| Factor tilt | **MINOR** +0.3y (H2) | index funds only |
| FII/DII flow | **DATA-INCOMPLETE/PARKED** (P1.4/v2) | NSDL/SEBI exist, cost |
| Valuation-band tilt | **DATA-INCOMPLETE** (B4/v2) | no 2-source Nifty P/E |
| Sector rotation | **PARKED-ADVERSE** (P1.5) | needed sector TRI |

**Tally:** 15 KILLED-DNR · 13 ADOPTED · 4 ADOPTED-MINOR · 5 PARKED · 1 PARKED-ADVERSE · 4 DATA-INCOMPLETE · 2 INFRA · 1 CLOSURE = **45**. **Zero** timing/selection edge survived OOS net of Indian cost + STCG.

The ledger's reopening bar is **a NEW SOURCE CLASS or a NEW GOAL + fresh pre-registration**. Re-running or parameter-tweaking killed families is forbidden.

## 3. Data reality

- `research.db` (the 16 MB PIT store every kill relied on) is **gitignored and NOT on disk**. Regenerable, but the base regen uses yfinance (delivery% recorded MISSING); authentic-NSE families need direct archive fetches the ledger repeatedly flags as intermittently un-scrapable.
- **Binding constraint is not compute or model class.** It is (a) PIT data-acquisition cost for the ~2 remaining new-source-class families, and (b) **Indian turnover cost + STCG**, which has killed every measured signal.

## 4. What Alpha Forge added

1. **Capital-compounding flywheel simulator** (`capital_compounding_simulator.py`) — answers the owner's central question directly (§5).
2. **AF1 overnight/intraday** — a genuinely-new mechanism (not a ledger duplicate), pre-registered (`936b7e7c9f243dec`) and measured at index level → **KILLED**: net of realistic daily-turnover cost the overnight component is deeply negative, worse Sharpe than intraday, 0/3 sub-periods positive. Same turnover-cost lesson as B1/quick-book. Stock-level acquisition **not** justified.
3. The three required maps + scoreboard + checkpoint + registry.

## 5. The owner's flywheel — quantified answer

Simulated across sleeve sizes {₹10k, 25k, 50k, 100k} × sweep {100/75/50%} × edge scenarios grounded in **measured** artifacts. Headline (₹25k, 100% sweep, timeline saved vs SIP-only):

| Edge scenario (evidence) | Real return | Years saved on the ₹50k/mo goal |
|---|---|---|
| no_edge (45 kills) | 6.0% | **0.0** |
| ladder_honest (dip_hold_oos, *under*-performs index) | 4.8% | **0.0** |
| alpha_ceiling (tournament +3%/yr, no strategy reaches it) | 9.0% | ≤1.0 |
| fantasy (overfit naive 16.9%) | 16.9% | ≤1.0 |

A ₹25k sleeve is ~1% of the ₹1.5 cr needed corpus; **no realistic edge moves a ₹50k/mo goal by even a year.** This corroborates the pre-registered ladder kill (P(₹25k→₹4L by yr10) = 0.0% honest / 1.6% overfit). **The binding lever is contribution/income, not sleeve alpha.**

## 6. The narrow open frontier (ranked)

Only **two** legitimate reopenings remain (both NEW SOURCE CLASS, both data-costly), and both have low goal-impact:

- **AF2 — index-reconstitution mechanical flow** (Nifty semi-annual review + F&O add/drop). Best of the open set; needs NSE circular ingestion.
- **AF3 — buyback tender acceptance-ratio arb.** Plausible per-event, but capacity caps goal-impact near zero.

`AF4` (short-term reversal) and `AF5` (FII/DII v2) are low-prior/parked. Full ranking + expected value: `hypothesis_frontier.json`.

## 7. Honest program state

State **E** (goal dominated by contributions) + **C/D** (frontier narrow / data-blocked), reached with probability distributions — not a casual "impossible." The loop is **paused at an owner-decision gate**, not declared closed by fiat: pursuing AF2/AF3 means paying real data-acquisition cost for a *fraction-of-a-year* maximum payoff, which is an owner cost-benefit call. Meanwhile the primary path stays what the whole evidence base says it is: **SIP + income (H9)**, operate-mode, paper-only.
