# Documentation Index

Curated map of `docs/`. If two documents disagree about how the system runs **today**,
`docs/ARCHITECTURE.md` wins (it says so itself); for the V1.0+ **target**, `docs/PRODUCTION_ARCHITECTURE.md` wins.

---

## Start here

| Doc | What it is |
|---|---|
| [`../README.md`](../README.md) | Project front page — what the system is, the demo, and how to start it with your own numbers. |
| [`PROJECT_LAYOUT.md`](PROJECT_LAYOUT.md) | How the parts fit together and what each folder holds. |
| [`USER_MANUAL.md`](USER_MANUAL.md) | The owner-facing manual for V2.0 "Personal CFO" — what the system is (and is not), and the 10 standing questions it answers daily with cited evidence. |
| [`OPERATOR_MANUAL.md`](OPERATOR_MANUAL.md) | How to run and maintain the system for whoever maintains it: boot, cron, artifacts, recovery. |
| [`README_WEB.md`](README_WEB.md) | The web-app layer specifically — FastAPI + HTMX dashboard wrapping the live engines into one always-on service. |
| [`API.md`](API.md) | HTTP surface reference — every page route and the small JSON API. |

## Architecture

| Doc | What it is |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | **Authority for the current state** — how app/, engines/, shared/ and the workflow fit together today. |
| [`PRODUCTION_ARCHITECTURE.md`](PRODUCTION_ARCHITECTURE.md) | **Authority for the target** — the V1.0 productization plan: 10-domain consolidation map, migration plan, release roadmap. |
| [`DEPENDENCY_GRAPH.md`](DEPENDENCY_GRAPH.md) | Machine-verified module dependency map (liveness computed by cross-grepping app/engines/shared/scripts/workflows) — used to prove archival was safe. |
| [`FREE_DATA_ARCHITECTURE.md`](FREE_DATA_ARCHITECTURE.md) | Research capstone: the strongest scientifically defensible system buildable on free public data, and the validation limits free data imposes. |

## Principles & governance

| Doc | What it is |
|---|---|
| [`OPERATING_PRINCIPLES.md`](OPERATING_PRINCIPLES.md) | **The constitution.** The five settlements (proven / hypothesis / disproven), the Immutable Laws (20, amended to 25 by the Constitutional Court ruling), success metrics, and the 10 things that will never be built. Every feature must satisfy it. |
| [`PRINCIPLES_GLOSSARY.md`](PRINCIPLES_GLOSSARY.md) | Decoder for the internal "Rule #NN" shorthand that appears in code comments and the UI. |
| [`FEATURE_FREEZE.md`](FEATURE_FREEZE.md) | The declared freeze (24-Jun-2026): evidence-collection mode — bug fixes and lean-up allowed, new features are not. |
| [`BACKUP_RESTORE.md`](BACKUP_RESTORE.md) | How to back up your private files and restore them. |

## Research record

The permanent, honest record of what was tested and what the verdicts were. Kill verdicts are final
("DO-NOT-RETEST") unless new out-of-sample data appears.

| Doc | What it is |
|---|---|
| [`research/EVIDENCE_LEDGER.md`](research/EVIDENCE_LEDGER.md) | **The 45-row evidence ledger** — every hypothesis the research program tested, its verdict, artifact, and status (ADOPTED / DO-NOT-RETEST / PARKED / DATA-INCOMPLETE / INFRA). Closed 03-Jul-2026. |
| [`research/ALPHA_FORGE_METHOD.md`](research/ALPHA_FORGE_METHOD.md) | Method of the (separate) Alpha Forge research program: pre-registration, walk-forward, matched controls, no p-hacking. |
| [`research/ALPHA_FORGE_HYPOTHESIS_REGISTRY.md`](research/ALPHA_FORGE_HYPOTHESIS_REGISTRY.md) | Every Alpha Forge hypothesis with its prereg hash and status (all tested families killed or weak/minor). |
| [`research/ALPHA_FORGE_SYSTEM_MAP.md`](research/ALPHA_FORGE_SYSTEM_MAP.md) | Program state map for Alpha Forge, including the correction of its own founding premise against the evidence ledger. |
| [`FACTOR_ABLATION.md`](FACTOR_ABLATION.md) | Research report: multi-factor selection loses on raw return but wins on income, drawdown, and Sharpe — it is a risk/income allocator, not a predictor. |
| [`DIP_HOLD_GENERALIZATION.md`](DIP_HOLD_GENERALIZATION.md) | Definitive experiment that falsified the project's one "validated edge": dip-hold's win rate is drift + survivorship; random entry beats it. |
| [`ECONOMIC_KNOWLEDGE_BASE.md`](ECONOMIC_KNOWLEDGE_BASE.md) | Static explanation-only reference: how public events flow through the economy to stocks, with confidence/evidence levels per relationship. |
| [`HISTORICAL_REPLAY.md`](HISTORICAL_REPLAY.md) | Design (no code): back-filling the evidence repository from past public events to calibrate — never to train a predictor. |
| [`INSTITUTIONAL_MEMORY.md`](INSTITUTIONAL_MEMORY.md) | Design (no code): the experience-repository layer that turns isolated events into permanent organizational learning. |
| [`INVESTMENT_THESIS_LIBRARY.md`](INVESTMENT_THESIS_LIBRARY.md) | Design (no code): per-holding written theses — why each name is owned and what would invalidate ownership. |

## Subsystem docs

| Doc | What it is |
|---|---|
| [`CFO_COCKPIT.md`](CFO_COCKPIT.md) | CFO Framework + Money Cockpit — the cash layer that feeds the portfolio (emergency fund, opportunity bucket, SIP); works with zero AI. |
| [`POSITION_ENGINE.md`](POSITION_ENGINE.md) | Position Engine + Exit Framework — one status per holding from fixed rules; a price move alone never causes a flag. |
| [`MARKET_INTELLIGENCE.md`](MARKET_INTELLIGENCE.md) | The awareness layer: public events mapped to held-stock relevance (Review / Monitor / Verify), no prediction. |
| [`PAYTM_SYNC_SETUP.md`](PAYTM_SYNC_SETUP.md) | One-time setup for the read-only broker holdings sync (the broker is the holdings authority). |

## Release

| Doc | What it is |
|---|---|
| [`RELEASE_NOTES_V2.0.md`](RELEASE_NOTES_V2.0.md) | V2.0 "Personal CFO" release notes (2026-07-13) — deterministic CFO answering 10 standing questions, each answer citing its evidence artifact. |
| [`RELEASE_CHECKLIST.md`](RELEASE_CHECKLIST.md) | The RC1 release checklist: green-proof, secret guard, module completeness, accepted non-blocking warnings. |

