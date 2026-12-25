# ⏪ Historical Replay & Evidence Repository — DESIGN ONLY (no code yet)

**Designed:** 25-Jun-2026 · **Type:** design. Complements [Institutional Memory] (forward evidence)
by **back-filling** it from past public events — to **calibrate** the deterministic engines and
build **historical context**, never to train a predictor.

## THE ONE LINE THAT GOVERNS THIS WHOLE THING
**Replay ≠ train.** We do **not** fit any parameter to make past prices "predictable" — that is the
exact overfitting that produced the discredited 76.6% / 95.3% claims (live reality: 49–56% / 14.7%).
Historical Replay only:
1. **Calibrates** the *deterministic* diagnostics (Dividend Safety, EKB relationships, thesis-break,
   Market-Intel relevance) against *labelled past outcomes*, and
2. Builds **historical context** for the similarity engine.
It **never** forecasts a price/return (Rule #65) and **never** trades (Rule #57).

## The asymmetry that makes replay honest (read this twice)
**Replay is strong at DISPROVING, weak at PROVING.**
- If a diagnostic **fails even in-sample** on history → it is *definitely* bad (a strong, cheap kill).
- If a diagnostic **passes** on history → that proves **almost nothing** (look-ahead + survivorship +
  overfit). Passing replay is a *hypothesis to test live*, **never** a validated edge.
- **Only the live-forward OOS gate (Rule #57: 60%+ on 30+ resolved LIVE signals) can validate.**
  Replay can raise a YELLOW subsystem to "worth live-testing" — it can **never** make it GREEN.

---

## 1. DATA SOURCES (with quality + survivorship + licensing flags)
| Source | Use | Honest caveat |
|---|---|---|
| **yfinance / Yahoo** | prices, dividends, splits, history | **survivorship-biased** (delisted/dead names dropped); corporate-action errors (a face-value split was once mis-flagged as a price split, see Rule #66); shallow depth for old events |
| **NSE / BSE** (bhavcopy, corp-actions, board meetings) | official India equity history | bulk/commercial use has terms; format changes over years |
| **RBI** (policy dates + decisions, DBIE) | repo/rate cycle events | authoritative, free, attribute |
| **Union Budget docs / PIB** | budget events, allocations, PSU dividend/DIPAM | authoritative, free |
| **MOSPI / RBI** (CPI/WPI), **FRED** (global: crude, USD) | macro series (incl. **inflation** for the real-terms goal) | free; FRED is global, India from MOSPI/RBI |
| **Screener / Moneycontrol** | cross-check dividend/fundamental history | scraping is against ToS — **manual cross-check only** |
| **Curated event calendar** (hand-built) | the major event dates (below) | the *only* reliable way to date "PSU policy change" / "dividend cut" type events |

**The big honest one — survivorship:** free price data shows you *today's* survivors. Replaying
"your portfolio in 2008/COVID" is **fiction** — you didn't hold these names then, and the names that
*died* (the real lessons) aren't in the dataset. Every replay result must carry this caveat.

**Curated event set (the public events worth replaying):** COVID crash (Mar-2020) · GFC (Sep-2008) ·
Dot-com (2000) · Demonetisation (Nov-2016) · 2022 steel export-duty + Nov-2022 rollback · RBI
hike/cut cycles (incl. 2022–23) · Union Budget days · named dividend cuts on names in your sector ·
PSU dividend/DIPAM policy changes · AGR-2019 · fuel deregulation (2014).

---

## 2. CANONICAL SCHEMA (Rule #67 typed; point-in-time to kill look-ahead)
**`historical_event`** (immutable, append-only — like an Institutional-Memory event, past-dated):
```
{ event_id, family (EKB F1–F9), date, type, description,
  source (attributed), regime_tag (e.g. pre/post-2014-deregulation, pre/post-HDFC-merger),
  _meta: { artifact_type: replay_event, schema_version } }
```
**`replay_result`** (one per historical_event × engine × holding):
```
{ event_id, engine (dividend_safety | ekb | thesis_break | market_intel),
  symbol,
  as_of_flag:        what the DETERMINISTIC engine WOULD have flagged using ONLY data
                     known AS OF event date (point-in-time — no look-ahead),
  actual_outcome:    { dividend_event: cut|raise|maintained|na,
                       thesis_status: materialized|not_triggered,
                       price_move_obs: { pct, "HISTORICAL FACT — not extrapolable" } },
  match:             did the flag align with the outcome? (calibration unit)
  # --- mandatory honesty flags ---
  evidence_tier:     REPLAY            # ALWAYS weaker than LIVE_FORWARD
  look_ahead_controlled: bool          # was as_of_flag built point-in-time?
  survivorship_caveat:   bool          # is the name a survivor (dead peers excluded)?
  held_at_time:          bool          # did you ACTUALLY hold this then? (usually false = hypothetical)
  regime_tag, _meta }
```
There is **no field** for a future price, a target, or a buy/sell — the forbidden value is
unrepresentable (same firewall as Institutional Memory).

---

## 3. REPLAY WORKFLOW (point-in-time; no look-ahead)
```
1. Curate the event (date, family, regime_tag).
2. Snapshot POINT-IN-TIME data — ONLY what was public AS OF that date (no future data leaks in).
3. Run the DETERMINISTIC engines as-of that date → record as_of_flag (what they'd have said).
4. Pull the ACTUAL forward outcome from history (30/90/180/365d: dividend/thesis) → label.
5. Compare flag vs outcome → a calibration unit (with all honesty flags attached).
6. Aggregate across events → a calibration scorecard + a similarity corpus.
   NEVER emit a price/return forecast. NEVER fit parameters to improve the match.
```
**Look-ahead is the silent killer** — step 2 must be rigorous: using today's EKB knowledge or a
later split-adjusted price to "score" a 2008 event is cheating, and it manufactures false skill.

---

## 4. EVIDENCE LABELING
- Every result tagged `evidence_tier: REPLAY` — **explicitly below LIVE_FORWARD** in the
  Institutional-Memory hierarchy (Raw → Validated-LIVE → Lesson → Meta). REPLAY feeds the corpus but
  is **down-weighted** and can **never** trip the Rule #57 deploy gate.
- Per result: `strengthens | weakens | neutral` for the relevant EKB relationship or diagnostic —
  **with the asymmetry applied:** a *weakens/fails* result counts strongly (disproof); a *strengthens*
  result counts weakly (hypothesis only).
- Base-rate + survivorship + regime flags (from the Institutional-Memory hardening §8) are mandatory,
  so replay can't manufacture a pattern from survivors or pooled regimes.

---

## 5. SIMILARITY SEARCH
Reuse the Institutional-Memory **deterministic** matcher (no ML): given a *current* event, filter to
the same EKB family, score by attribute overlap (trigger, sector, driver, exposure band), rank top-K
*historical* analogues, and show **what happened to the dividend/thesis** in each — as **historical
context**, ending with "history, not a forecast — direction UNKNOWN," guard-checked. It shows a
**distribution of past outcomes**, never an extrapolated "so it will…".

---

## 6. LICENSING CONSIDERATIONS
- **Personal / self-use (Rule #10, local):** yfinance/NSE/RBI/Budget/MOSPI/FRED are all usable for
  your own analysis — fine today.
- **yfinance/Yahoo + scraping (Moneycontrol/Screener):** ToS restricts redistribution/commercial use
  → fine for self-use, **a real problem if ever launched**. A launched
  product needs **licensed market data** (paid) — another reason "launch" is a far bigger commitment
  than it looks (on top of SEBI/RIA registration requirements).
- **Govt sources (RBI/Budget/MOSPI):** public, attribute. **NSE/BSE bulk:** commercial use needs a
  data licence.

---

## 7. INTEGRATION (where replay plugs in — no new runtime engine)
- **Institutional Memory** — replay **back-fills** the episode ledger (tagged REPLAY), so calibration
  doesn't have to wait 5 years; live forward episodes still rank above replay ones.
- **Economic KB V2** — a replay episode is *evidence* for/against an EKB relationship's tier — but
  (asymmetry) it can *lower* a tier strongly and *raise* it only weakly.
- **Dividend Safety / Thesis Library** — replay tests whether a "DANGER" flag or a thesis-break
  condition *historically* preceded the actual dividend/thesis outcome (calibration of the rule).
- **Market Intelligence** — the similarity corpus gives an alert its "we've seen N like this; here's
  what happened" historical context.
- **Validation Matrix** — replay can move a YELLOW diagnostic to **"worth live-testing,"** never to
  GREEN (only the live OOS gate does that).

---

## 8. GUARDS (impossible-to-violate)
1. **No predictor training** — replay only *tests/calibrates* deterministic engines + builds context;
   no parameter is ever fit to history. (The overfit firewall.)
2. **Look-ahead controlled** — point-in-time snapshots; flagged per result.
3. **Survivorship/regime/base-rate flags mandatory** — inherited from Institutional-Memory hardening.
4. **evidence_tier=REPLAY < LIVE** — replay can never trip the Rule #57 real-money gate.
5. **Honesty guard on every emitted string** + "history, not a forecast — direction UNKNOWN" (Rule #65).
6. **No execution path** (Rule #57); **multi-source cross-check** (Rule #66); **canonical _meta** (Rule #67).

---

## Honest footnote
This is the *best* version of "use the data we already have" — and it's genuinely useful: it can
**cheaply DISPROVE** a weak diagnostic and seed calibration faster than waiting years. But three
honest limits stay: (a) it can **disprove, not prove** — passing history ≠ working live; (b) free
data is **survivorship-biased** and your current book is **fiction** in 2008/COVID (you didn't hold
it); (c) it does **not** move the dividend goal — that is still SIP +
income. It remains a **design under the freeze**; build it only if/when the manual journal + live
evidence prove insufficient — and even then, it can only **replay, calibrate, explain** — never
predict or train an edge.
```
