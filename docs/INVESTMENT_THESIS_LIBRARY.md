# 🧭 Investment Thesis Library — ARCHITECTURE / DESIGN ONLY

**Designed:** 25-Jun-2026 · **Status:** DESIGN (no code,
no engine). A permanent, per-holding thesis system: the system always knows *why you own each
company, what role it plays, and exactly what would invalidate ownership.*

## The one job
Make every HOLD/TRIM/REVIEW/EXIT decision flow from a **written, evidence-evolved thesis** — never
from a price move or a feeling. Exit = **thesis break** (never a profit-take, never panic). This is
the artifact that answers questions like *"XYZ Ltd is down, should I sell?"* and *"XYZ Ltd is up
and brokers say buy."* The answer is always: **is the thesis intact? what's the evidence?**

## Guardrails (impossible-to-violate by construction)
- **Rule #65** — a thesis is about **business value creation + dividend durability**, never a price
  or return forecast. "Why should this company keep creating value" = fundamentals. A break
  condition is a *business/dividend/governance* failure, **never a price level.**
- **Rule #57** — a thesis informs HOLD/REVIEW/TRIM/EXIT *reasoning*; it never emits BUY/SELL or
  trades. Everything is paper/journal.
- **Rule #66** — theses are keyed to **broker-truth holdings**; one file per real holding.
- **Rule #67** — **one canonical thesis file per holding** = the single source of truth for "why I
  own X." Versioned, `_meta`-typed, append-only history.
- **Confidence ≠ probability.** It is the quality of the *current thesis*, and it moves **only
  through evidence** (§ Confidence). It is never a chance-of-profit or a price view.

## Built to last 15 years
- **Plain markdown + YAML front-matter** — no proprietary format; any human or AI can read it in
  2041. - **Self-contained files** — change history lives *inside* the file. - **Every claim
  sourced + dated.** - **Evidence-only evolution** — no vibes, no price. - **One file = one holding
  = one truth.**

---

## 1. FOLDER STRUCTURE
All stock symbols and companies named in this document are examples only.

```
theses/                         (repo root — peer to holdings.json; the permanent library)
  _TEMPLATE.md                  canonical schema (the template every thesis follows)
  _ROLES.md                     the 9 Investment-Role definitions (one source of truth)
  _INDEX.md                     auto-readable list: symbol · role · confidence · status · next_review
  COALINDIA.md                  one file per broker-truth holding
  NTPC.md
  HDFCBANK.md
  …(one per holding; archived/ for fully-exited names, never deleted)…
  archived/                     exited holdings keep their thesis + final change-history (institutional memory)
```
Keyed off `holdings.json` (Rule #66). A holding with no thesis file is itself a flagged gap
("untheorised position"). An exited holding's thesis moves to `archived/` — **never deleted** (the
record of *why it was exited* is institutional memory).

---

## 2. CANONICAL SCHEMA (`_TEMPLATE.md`)
A thesis file = a machine-readable YAML header + a human-readable body + an append-only history.
```markdown
---
symbol: COALINDIA
company: Coal India Ltd
thesis_version: 1.0.0            # semver — see §Versioning
role: Cyclical Income Generator  # from _ROLES.md (exactly one primary; optional secondary)
status: ACTIVE                   # ACTIVE | UNDER_REVIEW | WEAKENING | BROKEN | EXITED
confidence: MEDIUM               # HIGH | MEDIUM | LOW | UNDER_REVIEW  (quality, not probability)
opened: YYYY-MM-DD
last_review: YYYY-MM-DD
next_review: YYYY-MM-DD          # quarterly default; sooner if event-driven
canonical_source: holdings.json  # Rule #67 / #66
_meta: { artifact_type: thesis, schema_version: 1 }
---

## 1. Business Summary
   (what the company does, in 3–4 plain lines — durable facts, not the share price)

## 2. Investment Role        → why it sits in THIS bucket (see _ROLES.md)

## 3. Primary Investment Thesis
   Why should this company CONTINUE to create value? (business fundamentals; no price claim)

## 4. Key Drivers            (each tagged to an Economic-KB-V2 Family for the macro link)
   - Revenue · Margins · Dividend Policy · Capital Allocation · Government Policy
   - Commodity Exposure · Demand Drivers · Competitive Advantage   [tag: EKB Family #]

## 5. Risk Factors
   - Dividend Cut · Debt · Regulation · Management · Technology · Competition
   - Capital Allocation · Governance   [each: severity + which engine is its sensor]

## 6. Thesis-Break Conditions   (the heart of the file — Rule #57 EXIT trigger)
   Exactly what would INVALIDATE ownership. Each condition is observable + sourced, e.g.:
   - Dividend suspended, or a STRUCTURAL (non-cyclical) multi-year payout decline
   - Capital misallocation into value-destructive diversification
   - Structural industry decline that caps volume on a firm timeline
   - Governance failure / loss of competitive advantage
   (NEVER "price falls X%" — that is not a break condition.)

## 7. Evidence Ledger
   Strengthens: … (sourced, dated)   |   Weakens: … (sourced, dated)   |   Neutral: … (noise/bonus)

## 8. Connection Map         (how this thesis wires to each engine — see §8)

## 9. Review Schedule        Monthly / Quarterly / Annual / Event-driven (see §6)

## 10. Confidence            Current tier + the EVIDENCE that would move it up or down

---
## CHANGE HISTORY (append-only — Rule #1/#67)
| Date | Ver | Trigger | Evidence cited | What changed | Confidence |
| YYYY-MM-DD | 1.0.0 | thesis opened | dividend_safety SAFE / 5y CAGR falling | initial | MEDIUM |
```

---

## 3. INVESTMENT ROLES (`_ROLES.md`) — one source of truth
| Role | Means | Dip behaviour (with Opportunity Fund) |
|---|---|---|
| **Income Generator** | High current yield is the point; growth secondary | dip ≠ auto-add (cyclical names can dip for real reasons) |
| **Dividend Compounder** | Rising dividend over years (the 20-yr core) | intact-thesis dip = prime accumulate candidate |
| **Core Compounder** | Quality franchise, total-value compounding | intact-thesis dip = accumulate |
| **Defensive Holding** | Stability / drawdown cushion | hold through noise |
| **Deep Value** | Bought below worth; re-rating thesis | dip strengthens IF thesis intact, not if value-trap |
| **Opportunity Position** | Small position from the price filter (paper only) | tracked on paper (Rule #57); the dip idea itself was falsified |
| **Cyclical** | Earnings/dividend swing with a cycle | NOT a forever-core; dips are not automatic adds |
| **Turnaround** | Broken-but-mending; conditional | tight break conditions; small size |
| **Special Situation** | Spin-off/monopoly/event-specific | thesis is the specific situation, not the sector |

**Role-mapping (example names only, to show the format; confirm each role at that file's first review):**
| Example holding | Provisional role |
|---|---|
| POWERGRID | Core Compounder / Defensive Income (regulated utility) |
| COALINDIA, ONGC | Cyclical Income Generator |
| RECLTD | Income Generator (financier: book growth + cyclicality) |
| ITC | Dividend Compounder / Defensive |

*(A name that can't be placed honestly is tagged "to classify at first review". Never fabricate a role.)*

---

## 4. WORKED EXAMPLE — `COALINDIA.md` (demonstrates the schema, Rule-#65 clean)
*Illustrative only: the scores and judgements below are made up to show the format.*

- **Business Summary:** India's dominant coal producer (state-owned); supplies the majority of
  domestic coal — the baseload feedstock for thermal power. Administered FSA pricing + an e-auction
  swing portion.
- **Role:** Cyclical Income Generator (high yield is the point; **not** a compounder — the war/oil
  premium of 2026 was a *bonus, not the thesis*).
- **Primary Thesis:** India's power demand keeps growing; coal remains the baseload fuel through a
  **multi-decade** transition; administered pricing + e-auction realisations fund a high dividend
  from durable cash flows. *(business reasoning — no price claim.)*
- **Key Drivers:** power demand `[EKB F4]` · coal price / e-auction realisations `[EKB F3]` · PSU
  dividend policy & govt ownership `[EKB F5]` · offtake/volume · mining policy `[EKB F7]`.
- **Risk Factors:** structural energy transition (solar/green-H₂) → multi-decade demand decline
  (sensor: EKB F3/F4 + Market Intelligence) · dividend cyclicality, **5y CAGR FALLING**
  (sensor: Dividend Safety) · govt-directed capex / capital allocation · mining regulation.
- **Thesis-Break Conditions:** (a) a **structural** (non-cyclical) multi-year payout decline; (b) a
  **firm, accelerated** coal phase-out timeline that structurally caps volume; (c) value-destructive
  diversification; (d) governance failure. **Not** any price level.
- **Evidence Ledger:** *Weakens* — falling 5y dividend CAGR (Dividend Safety, YYYY-MM-DD); the
  accelerating solar/green-H₂ build-out. *Strengthens* — stable FSA, growing power
  demand, e-auction strength, maintained payout. *Neutral* — short-term coal-price swings, war
  premiums (bonus, not thesis).
- **Connection Map:** Dividend Safety = the cut sensor (now SAFE-but-FALLING); EKB F3/F4/F5/F7
  explain macro hits; Market Intelligence flags relevant events to *these* drivers; Institutional
  Memory tracks each dividend episode; Opportunity Fund — role=Cyclical ⇒ **a dip is NOT an
  auto-add**; Position Engine = HOLD while thesis intact, REVIEW as dividend trend weakens.
- **Review:** Quarterly (declarations + e-auction); Event-driven (any govt transition/mining
  policy, dividend change); Annual full re-confirm.
- **Confidence: MEDIUM** — the thesis is coherent and evidence-complete, **but** an *unresolved
  weakening trend* (falling dividend CAGR) + a long-horizon structural risk (the transition) cap it
  below HIGH. Rises with stabilising-dividend evidence; falls with accelerating-transition evidence.
  *(Confidence is in the thesis QUALITY, never a price/profit probability.)*

---

## 5. REVIEW WORKFLOW (the only way a thesis changes)
| Cadence | What happens | Output |
|---|---|---|
| **Monthly** (light) | any *unresolved weakening* evidence? status still right? | a one-line history entry if anything moved |
| **Quarterly** (post-earnings) | re-check Key Drivers + Dividend Policy vs the latest results | evidence ledger updated; confidence may move |
| **Annual** (full) | is the **Primary Thesis still true**? is the **role** still right? rewrite if not | MAJOR version bump or confirmation |
| **Event-driven** | a Market-Intelligence *Needs Attention*, a Dividend-Safety *DANGER*, or a met break-condition triggers an **immediate** review | status flip (→ UNDER_REVIEW / WEAKENING / BROKEN) + history entry |
A review **must** cite evidence; "I feel" is not an input. Every review appends to Change History.

---

## 6. EVIDENCE LIFECYCLE (ties to Institutional Memory)
```
Evidence arrives (engine flag OR manual)
   → classified  STRENGTHENS | WEAKENS | NEUTRAL   (sourced + dated, attached to a thesis field)
   → at review, weighed against the Break Conditions
   → thesis confidence/status updated (evidence-only)
   → the update is logged as an Institutional-Memory episode
```
- **Strengthens** → raises confidence (only if sourced).  **Weakens** → an *unresolved* weaken lowers
  it; enough confirmed weakens meeting a **break condition** ⇒ status **BROKEN** ⇒ the Position
  Engine's EXIT reasoning fires (paper, Rule #57 — exit = thesis break).  **Neutral** (price swings,
  geopolitical premiums) → logged, **moves nothing.**
- Institutional Memory closes the loop: it records whether the break conditions you wrote were
  *well-calibrated* (did the breaks you defined actually precede problems?) — so the thesis library
  itself improves on evidence.

---

## 7. CONFIDENCE MODEL (quality, not probability)
Confidence = quality of the **current** thesis, a function of five evidence factors **only**:
1. **Completeness** — are all sections filled with *sourced* evidence?
2. **Consistency** — do role + drivers + risks cohere?
3. **Recency** — how fresh is the supporting evidence (it **decays** if stale)?
4. **Calibration** — have this thesis's past break-conditions been well-chosen (Institutional Memory)?
5. **Contradiction load** — how much *unresolved weakening* evidence is outstanding?

| Tier | Meaning |
|---|---|
| **HIGH** | complete, consistent, fresh, low contradiction, well-calibrated |
| **MEDIUM** | coherent but with an unresolved weaken or a long-horizon structural risk (e.g., the worked example) |
| **LOW** | material unresolved contradictions or stale/incomplete evidence |
| **UNDER_REVIEW** | a break-condition signal is open and unresolved (e.g., a governance red flag) |

**What moves confidence:** a new *sourced* fact, a resolved/created contradiction, the passage of
time (decay), or a calibration update. **What NEVER moves it:** the share price, a broker rating,
sentiment, a tip, or fear. *(This is the Rule #65 firewall for confidence.)*

---

## 8. CONNECTION MAP (how the thesis wires to each engine)
| Engine | Relationship |
|---|---|
| **Position Engine** | the thesis **defines** what "thesis-break" means — its EXIT becomes principled (exit on a *met break condition*, not a price move). HOLD = thesis intact. |
| **Dividend Safety** | its DANGER/cut-radar flag is **evidence against** an Income/Compounder thesis; it is the sensor for the "dividend cut" break condition. |
| **Economic KB V2** | each Key Driver / Risk tags an **EKB Family**, so a macro event's *relevance to this specific thesis* is explainable (not generic). |
| **Institutional Memory** | every review is an **episode**; break-condition outcomes feed the calibration scorecard that grades the thesis's own quality over years. |
| **Market Intelligence** | an event on a holding is routed to **which driver/risk** it touches → strengthening / weakening / neutral *for this thesis* (thesis-aware alerts). |
| **Opportunity Fund** | the **Role** gates dip behaviour: a dip on an intact Core-Compounder = accumulate candidate; a dip on a **broken** thesis = **not** a buy (stops averaging down a value trap). |
| **Money Cockpit** | a read-only **thesis-health** column per holding: ACTIVE / UNDER_REVIEW / WEAKENING / BROKEN + confidence — the whole book's discipline at a glance. |

---

## 9. VERSIONING & CHANGE HISTORY
- **Semver per thesis:** **MAJOR** = thesis rewritten / role changed / a break-condition met;
  **MINOR** = a driver or risk updated; **PATCH** = evidence added, no structural change.
- **Change history is append-only and lives inside the file** (date · version · trigger · evidence
  cited · what changed · confidence before→after). Nothing is edited or erased — a wrong thesis is
  *superseded* with the reasoning preserved (Rule #1/#67). In 15 years you can read the entire
  evolution of *why you owned this* from one self-contained file.

---

## Footnote (honest)
This is the **behavioural + capital-preservation backbone**, not an edge. Its value is that it makes
your decisions *boring and principled*: you hold a winner because the thesis is intact (not sell it
in fear), and you exit a loser because the thesis **broke** (not average down in hope). It guards
against panic selling and rating chasing.

It does **not** move the ₹25k needle (that is SIP + income). It will not predict anything (Rule #65),
never trades (Rule #57), and evolves only on sourced evidence. **Start manual:** write theses for the
~10 largest holdings first (a paragraph each is enough), keep them in `theses/`, update only at
reviews. Automate (an index, a cockpit column) **only if** the habit sticks — until then it's a
design under the freeze. The point is not the software; it's that, 15 years from now, the system —
and you — can still answer *"why do I own this, and what would change my mind?"*
