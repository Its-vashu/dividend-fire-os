# 🏛️ Institutional Memory — Experience Repository (ARCHITECTURE / DESIGN ONLY)

**Designed:** 25-Jun-2026 · **Status:** DESIGN. **No code, no AI, no prediction.** This is the
blueprint for the layer that turns isolated events into permanent organizational learning. It is
the principled, scoped version of the "event timeline" deferred earlier — it
stays **frozen** until evidence-from-use justifies building it (then explanation-only, never a predictor).

## North star (and the honest limit it is built around)
The hardest limit: for a small retail book of a few dozen holdings, the *predictive* subsystems
can **never** reach statistical significance — dividend cuts/policy shocks are too rare. The only
honest path is to **capture every event with its multi-horizon outcome and accumulate a labeled
record over years.** So this layer's job is **remember · compare · explain · improve** — *never*
predict. Its output for years will be **qualitative, low-n, directional evidence** (n stated on
every claim), not a statistically-powered model. Designing it to overclaim would itself be the bug.

## What it is / is NOT
- ✅ Remembers (append-only ledger of every event + what actually happened).
- ✅ Compares (deterministic similarity — "have we seen this before? what happened?").
- ✅ Explains (historical context, attached to today's alert).
- ✅ Improves (per-event lessons → meta-principles → updates the Economic Knowledge Base).
- ❌ Never forecasts a price/return (Rule #65). ❌ Never BUY/SELL/deploy (Rule #57). ❌ No ML/AI
  (deterministic attribute matching only). ❌ No execution path (read/remember only).

---

## 1. EXPERIENCE REPOSITORY — architecture

**Three append-only artifacts (Rule #67 typed `_meta`), local-only (Rule #10):**

| Artifact | Role | Mutability |
|---|---|---|
| `outputs/memory/events.jsonl` | Raw event ledger — one immutable row per captured event | **append-only** (corrections = new superseding row, never edit) |
| `outputs/memory/lessons.json` | Per-event lessons (written once an event's outcomes resolve) | append + status flips (ACTIVE/RESOLVED/SUPERSEDED) |
| `outputs/memory/principles.json` | Meta-principles (aggregated, evidence-tiered, falsifiable) | versioned; a principle is **retired**, never silently changed |

**Why append-only + JSONL:** an audit trail is the point (Rule #1 honesty). You must be able to
ask "what did the system *see* and *when*, and what did I *do*" years later. Editing history would
destroy the only thing that makes it institutional memory. Corrections supersede; nothing is erased.

**Entry points (who writes a Raw Event):** Market Intelligence (primary — every flagged event),
Dividend Safety (cut-radar flags), Position Engine (verdict changes), or a manual journal entry.
Capture is **idempotent** — same event re-seen on a later day updates `last_seen`, never duplicates
(dedupe key = Event ID).

**Clock & resolution:** the daily cron fills the 30/90/180/365-day outcome fields as each horizon
date arrives (the same resolution mechanism the live-prediction paper log already uses) — so
outcomes are recorded as *facts on the date they became true*, not guessed up front.

---

## 2. THE EVENT RECORD (schema + Rule-#65 safety per field)

Every event row carries all 18 fields. Fields that touch "outcome" are **typed HISTORICAL
OBSERVATION** — a recorded fact, explicitly *not extrapolable* to the future.

| # | Field | Type / vocabulary | Rule-#65/#57 safety |
|---|---|---|---|
| 1 | **Event ID** | `{family}:{trigger}:{YYYY-MM-DD}:{seq}` | deterministic dedupe key |
| 2 | **Event Family** | FK → one of the 9 Economic-KB-V2 families | links to the explanation layer |
| 3 | **Date** | ISO (detected) | — |
| 4 | **Trigger Source** | `event_radar / dividend_safety / news_catalyst / fii_dii / manual` | attributed evidence source |
| 5 | **Engines Triggered** | list | record of which engines fired |
| 6 | **Holdings Affected** | symbols (broker-truth, Rule #66) | — |
| 7 | **Portfolio Exposure** | weight % snapshot at event time | factual snapshot |
| 8 | **Expected Review** | enum `{No Action, Monitor, Review, Verify, Needs Attention}` ONLY | the honest verb set — **no BUY/SELL field exists** |
| 9 | **Action Taken (or No Action)** | enum `{No Action, Reviewed, Held, Trimmed(paper), Added(paper), Exited(paper)}` + free note | **past-tense factual log** of the user's paper decision — never a recommendation; "paper" tag enforces Rule #57 |
| 10–13 | **30 / 90 / 180 / 365-Day Outcome** | structured HISTORICAL OBSERVATION (below) | recorded facts; the similarity/meta layers are **forbidden to extrapolate them** |
| 14 | **Lesson Learned** | guard-checked text | must pass `honesty_guard` |
| 15 | **System Weakness Found** | text | feeds the un-freeze evidence bar |
| 16 | **Improvement Suggested** | text | candidate fix (not auto-applied) |
| 17 | **Confidence After Review** | HIGH/MED/LOW — trust in the *signal/relationship* after seeing the outcome | calibration of the SIGNAL, **not** a price probability |

**The Outcome sub-record (fields 10–13) — Rule-#65-safe by structure:**
```
outcome_30d = {
  dividend_event:   none | cut | raise | maintained,      # the GOAL-relevant truth (primary)
  thesis_status:    not_triggered | partially | materialized | resolved,
  price_move_obs:   { pct: <float>, note: "HISTORICAL FACT — not a forecast, not extrapolable" },
  recorded_on:      <ISO date the horizon resolved>
}
```
The **primary** outcome is the dividend/thesis (did the flagged risk actually happen?) — that is
what serves the dividend-FIRE goal. `price_move_obs` is a *neutral historical observation* kept for
context only; it is **never** an input to any "what will happen next" statement. There is **no field
anywhere** for a future price, a target, or a recommendation — the forbidden thing is *unrepresentable*.

---

## 3. SIMILARITY ENGINE (documentation only — deterministic, no AI)

**Trigger:** a new event is captured.
**Process (deterministic feature overlap — explainable, no ML):**
1. **Filter** the ledger to the same **Event Family** (hard gate).
2. **Score** each past event by weighted attribute overlap:
   `score = w₁·same_trigger_source + w₂·sector_overlap + w₃·same_driver_direction
            + w₄·exposure_band_match + w₅·same_holdings`  (fixed weights — KISS, no learned model).
3. **Rank** top-K most similar past events.
4. **Explain** each match: *which attributes matched* (so the user sees WHY it's similar).

**Output (HISTORICAL CONTEXT only):**
> "You've seen **N** events like this (same family/driver). In those: dividend outcome was
> *maintained ×4, cut ×1*; your action was *Held ×3, Trimmed ×2*; the eventual lesson was *…*.
> **This is history, not a forecast — the direction of this event is UNKNOWN.**"

**Hard prohibitions (the firewall):**
- It shows the **distribution of what happened**, never a single extrapolated "so it will…".
- It **aggregates dividend/thesis outcomes**, not price, into the summary; `price_move_obs` may be
  shown only as a labeled historical range, never as a signal.
- Every rendered string passes `honesty_guard.assert_no_direction_claims` + must carry the
  "history, not a forecast — direction UNKNOWN" disclaimer (the same proven firewall as `event_radar`).

---

## 4. META-LEARNING LAYER (aggregate → reusable evidence-backed principles)

When **≥K** resolved events share a family, a **Principle** is synthesised. A principle is a
remember/explain statement, never a rule about the future.

**Principle record:**
```
{
  principle_id, family,
  statement:        guard-checked text (e.g. "Across observed RBI-hike episodes in OUR book,
                    deposit-funded bank holdings' dividends were uninterrupted"),
  n_episodes:       <int>,          # ALWAYS shown — the honesty governor
  evidence_tier:    E1 | E2 | E3,   # same tiers as Economic-KB-V2, now backed by OUR n
  confidence:       HIGH/MED/LOW (of the RELATIONSHIP, never a price)
  supporting_event_ids: [...],
  counter_episodes: [...],          # events that contradicted it
  falsification:    "this principle is RETIRED if X happens" (pre-registered — scientific honesty),
  status:           ACTIVE | RETIRED,
  last_updated, _meta
}
```

**Honest construction rules:**
- **n is mandatory and prominent.** "n=3" principles are explicitly low-power; no principle is ever
  stated without its episode count. For a small retail book, n grows slowly — principles stay *directional
  qualitative evidence*, never statistically-powered claims.
- **Pre-registered falsification** (matches the evidence-collection plan): every principle names the
  condition that retires it, so it can be *disproven*, not just confirmed (anti-confirmation-bias).
- **Counter-episodes are kept, not hidden** — a principle that's been contradicted shows its misses.
- **Examples it would accumulate** (all phrased as memory, never forecast): RBI decisions · Union
  Budgets · Dividend cuts · Oil shocks · PSU dividend policy · Elections · Tax changes — each a
  family bucket whose principle reads "in N observed cases, the *dividend/thesis* outcome was …".

---

## 5. EVIDENCE LIFECYCLE (the engine that makes events into learning)

```
RAW EVENT            captured append-only the moment a trigger fires (Market Intel / cut-radar / manual)
   │  gate: event recorded with all context fields
   ▼
VALIDATED OUTCOME    cron fills 30/90/180/365-day outcome as each horizon date resolves (facts, dated)
   │  gate: ≥1 horizon resolved (dividend_event + thesis_status known)
   ▼
LESSON LEARNED       at 365-day resolution: Lesson + System-Weakness + Improvement + Confidence-After-Review
   │  gate: outcome fully resolved; lesson guard-checked
   ▼
META LESSON          when ≥K family lessons exist → a Principle (n, tier, falsification); updated as more arrive
   │  gate: ≥K resolved lessons in the family
   ▼
INSTITUTIONAL MEMORY the durable, versioned principle set + searchable event ledger (the permanent asset)
```
Each arrow has an explicit **gate** — nothing advances on a guess; a stage only progresses when its
evidence exists. This is what converts "isolated events" into "organizational learning," slowly and honestly.

---

## 6. INTEGRATION (how it plugs into what already exists)

- **Economic Knowledge Base V2** — *two-way, the core loop.* The event's **Family** and the
  principle's relationship use the **same taxonomy**. Each resolved episode becomes **evidence
  attached to an EKB relationship**: enough confirming episodes can *raise* an EKB confidence tier;
  a counter-episode adds a real **counterfactual**. EKB *explains*; the Experience Repository
  *proves/disproves over time*. (The EKB stops being static textbook and becomes evidence-updated.)
- **Market Intelligence** — *writer + reader.* MI writes a Raw Event for every flag; the Similarity
  Engine attaches "you've seen N like this; here's what happened" as **historical context** on the
  alert. This closes the "is this flag new, or the same one re-firing for 10 days?" gap
  without any prediction.
- **Money Cockpit** — a read-only **Institutional Memory panel** (on the *existing* page, not a new
  dashboard): open lessons, active principles, and "events awaiting outcome resolution" (so the user
  sees the learning accruing). Explanation only.
- **CFO Framework** — cites the relevant **meta-principle** in its narrative ("historically, on this
  family, OUR book's dividends did X over N episodes — context, not a forecast"), strengthening the
  *why* behind the monthly focus.
- **Position Engine** — an EXIT/HOLD/REVIEW verdict can cite the matching principle as **evidence in
  its `why`** (e.g., "cut-radar flags on cyclicals: materialized ×M / didn't ×N within 365d") — pure
  historical context feeding a HOLD/REVIEW *thesis*, **never** a price call.

---

## 7. RULE #57 & #65 — IMPOSSIBLE TO VIOLATE (the firewall)

Four independent layers, so a violation requires breaking all four:

1. **Unrepresentable by schema.** There is **no field** for a future price, a target, or a
   buy/sell recommendation. `Expected Review` is the 5 honest verbs only; `Action Taken` is a
   past-tense, paper-tagged factual log. You **cannot store a forecast or an order** — the forbidden
   value has nowhere to live.
2. **Outcome fields typed HISTORICAL + non-extrapolation invariant.** Outcomes are recorded facts;
   the Similarity and Meta layers are contractually forbidden from converting them into a future
   direction — they emit *distributions of what happened*, always with "direction UNKNOWN."
3. **Every emitted string passes `honesty_guard.assert_no_direction_claims`** and carries the
   mandatory "history, not a forecast" disclaimer — the same stress-tested firewall
   (`test_market_intel_no_prediction` pattern) already proven on event_radar / probability_bands.
4. **No execution path (Rule #57).** Read / remember / compare / explain only — no order API, no
   deploy, paper-only. Append-only + `_meta` typed (Rule #67); local-only (Rule #10).

**When (if) built**, a regression test feeds hostile test events whose `price_move_obs` are extreme
±moves and asserts **zero** direction claims in any Similarity/Meta output — making the rule a tested
invariant, not a promise.

---

## 8. DESIGN HARDENING — anti-bias safeguards
*Without these, an "experience repository" doesn't just fail to help,
it actively MANUFACTURES false confidence, which for real money is worse than no memory.*

- **8.1 Base-rate control (the most important addition).** A principle like "in 5 episodes the
  dividend was maintained ×4" is **meaningless without the base rate** — how often is that dividend
  maintained *anyway*, in NON-event windows? Every principle must carry a **control column**: the
  same dividend/thesis outcome over matched windows with **no** event. If the event-window outcome
  ≈ the base rate, the "lesson" is **noise**, and the principle is labelled `NO SIGNAL VS BASE RATE`.
  This is the single safeguard that stops the repository from inventing patterns out of randomness.
- **8.2 Survivorship / false-negative ledger.** The repository would only see *flagged* events — so
  it can never learn from the cuts that happened with **no prior flag** (exactly the Yes-Bank/DHFL
  governance misses). Add a separate **`unflagged_outcomes` intake**:
  when a real dividend cut / thesis break is later discovered that the system did **not** flag, it is
  recorded as a false-negative episode. Meta-lessons MUST read both ledgers, or they are
  survivorship-biased toward what the system already catches (and silently blind to its own gaps).
- **8.3 Regime tagging — no pooling across structural breaks.** Episodes from different regimes are
  not comparable (e.g., OMC behaviour pre- vs post-2014 fuel deregulation; pre- vs post-merger
  HDFC). Each episode carries a **regime tag**; the meta-layer **must not pool across a known
  structural break** and recency-weights episodes. A principle spanning a regime change is split or
  flagged `REGIME MIXED`.
- **8.4 No hindsight editing (pre-registration).** `Expected Review` and the originating confidence
  are **locked at capture**, before any outcome is known (append-only enforces this). You cannot
  rewrite what the system "expected" after seeing what happened — that's the only way the lessons
  stay honest rather than self-flattering.

## 9. CALIBRATION SCORECARD — the one honest accuracy metric this layer can produce
Aggregating `Expected Review` (locked at capture) against the resolved `Outcome` over many events
yields a **calibration scorecard per engine**: when Dividend Safety said *Needs Attention*, how often
did the dividend/thesis risk **actually materialise** (precision), and of the risks that materialised,
how many had a prior flag (recall)? **This is exactly the precision/recall the Validation Matrix
marked UNMEASURED** — and it is Rule-#65-safe because it scores the **reliability of a flag against a
recorded outcome**, never a price forecast. It is therefore the **bridge that lets a YELLOW
diagnostic earn GREEN** — slowly, on real labelled episodes, with base-rate and false-negative
corrections applied. (Honest limit: on a small book this scorecard stays low-n for years; it is
read as *directional calibration*, never a significance claim.)

## 10. MINIMUM VIABLE START
The honest first version is **not** this whole architecture. It is the **manual decision journal**
(the highest-value *unused* habit): for the next handful of real events, write
the Event row + fill the outcomes as they resolve, by hand. Build the automated repository / similarity
/ meta layers **only when** (a) the journal habit has actually stuck for ~3-6 months, and (b)
hand-maintenance becomes the bottleneck. Building the full layer before the habit exists is
premature plumbing for a problem you don't yet have — it stays a **design under the freeze**.

## Honest footnote
This is the *right* long-game design — it's the only path that can ever move a YELLOW diagnostic to
GREEN (by accumulating labeled outcomes). But: (a) it yields slowly (a handful of resolved episodes
a year on a small book), (b) its principles stay low-n/qualitative for years — and the design
makes that honesty mandatory (n on every claim, falsification pre-registered), and (c) it does
**not** move the ₹25k needle — that's still SIP + income. Its value is **disciplined memory and
calibration**, never an edge. It remains a **design** under the feature freeze; build it only when
evidence-from-use shows the manual journal isn't enough — and even then, it can only remember,
compare, explain, and improve. Never predict.
