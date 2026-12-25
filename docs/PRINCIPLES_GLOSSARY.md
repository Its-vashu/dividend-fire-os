# Principles Glossary — decoding the "Rule #NN" tags

Code comments, docstrings, and UI text across this codebase cite short tags like `Rule #57` or
`Rule #65`. These index into an internal rulebook that grew incident-by-incident over the project's
life. A public reader does not need the rulebook — only what each recurring tag means. This page is
that decoder.

The readable, current form of these principles is the constitution,
[`OPERATING_PRINCIPLES.md`](OPERATING_PRINCIPLES.md) (the "Immutable Laws"). Where a Rule # and a Law
overlap, the constitution is the authoritative phrasing; the Rule # tags survive in code because they
are the names the modules were built under.

---

## The core tags

### Rule #1 — Verify prices live, never from memory
No price (or any number derived from one — quantities, targets, stops) may be quoted from memory or
training data. Fetch it live, show the source and timestamp. Born from a real incident where a
from-memory price was ~35% wrong. Constitution: Law 2 ("every price and critical fact is verified
live and cross-checked").

### Rule #10 — Local-first privacy; data never leaves the machine
Portfolio and personal data stay on the owner's machine (plus a private repo, if you run the engines on GitHub). No third-party service ever receives holdings, identity, or credentials. In code you will
see it guarding the login gate (`app/main.py`) and blocking any cloud AI path in the CFO adapter.
Often paired with **Rule #43** (cybersecurity hygiene: auth, lockouts, secrets kept out of the tree).

### Rule #23 — Consistent, honest display formatting
All displayed times are IST (DB stores naive UTC, converted at render); money uses Indian digit
grouping with two decimals; every data point carries its source and as-of timestamp. See `_ist()` and
`_money()` in `app/routes.py`.

### Rule #25 — Keep a decision journal
Every status the engines give is logged durably with its context and, later, its outcome — the
forward decision-and-outcome ledger is the project's compounding evidence asset (Law 15: "record the
future"). Implemented in `engines/analysis/decision_journal.py` and surfaced on `/advisor`; the DB
signal schema mirrors the journal format.

### Rule #30 — Never fabricate; no false-certainty language
Missing data is disclosed as missing ("not verified", "data unavailable"), never papered over with
"approximately". Certainty phrases ("guaranteed", "sure-shot", "100% confirmed") are banned outright —
`shared/honesty_guard.py` pattern-matches and rejects them.

### Rule #57 — Paper-only until a pre-registered forward-test gate passes
The hard safety rule. No real-money deployment of any signal until a pre-registered gate is met
(60%+ hit rate on 30+ *resolved live* signals — not backtest, not pending). **That gate has never
passed, and by design the system does not trade at all**: there is no order-placement code, and
"deploy" paths hard-assert paper mode. Constitution: Law 6. Everything the app shows is information, not advice.

### Rule #60 — Proactive news/stop guard on real holdings
Don't wait for a stop-loss to be hit — watch for sudden adverse news on actually-held positions and
raise a warning *before* the damage. Implemented as the hourly news-driven exit watch
(`app/news_exit.py`, scheduled 09:05–15:05 IST). It alerts; the human decides. It never sells.

### Rule #65 — Measure, don't predict
The identity of the system. No subsystem may emit a direction claim ("will rise", "upar jayega",
"bullish") or an up/down/target forecast; per-event messages must carry "Direction UNKNOWN".
`shared/honesty_guard.py` enforces this as a regex firewall over user-facing text, hardened by
tests that try to get past it. Corollary: **every accuracy claim must cite an out-of-sample artifact file** —
in-sample backtest numbers are never quoted as capability (the project retracted its own early
76.6%/95.3% claims when walk-forward testing showed about 50%). Constitution: Laws 1 and 5.

### Rule #66 — The broker is the authority for holdings; cross-check critical facts
What the broker app shows (quantity, average cost, splits already applied) is ground truth — no
third-party data record may override it. More generally, critical facts (prices, corporate actions,
fundamentals) require two or more *independent* sources before the system acts, and single-source
figures are labelled CLAIM, not FACT. Born from a real incident where a mis-flagged split record in a
free data source nearly rewrote a real loss into a fake profit. Constitution: Laws 2 and 3.

### Rule #67 — One canonical writer per KPI
Every headline KPI has exactly one canonical (file, field, writer), registered in
`shared/canonical.py` and published to `outputs/reports/canonical_registry.json`. Derived copies
declare their `artifact_type` (`canonical` / `projection` / `historical` / `deprecated`) in a `_meta`
block, and a hypothetical value may never ship under the same field name as a real one. Born from a
real incident where two files carried different values for the same KPI and the wrong one got read.
Constitution: Law 4.

---

## Reading tips

- **Higher numbers are newer.** The rulebook grew chronologically; #65–#67 are the late, hardened
  data-integrity rules and override older accuracy claims wherever they conflict.
- **Some old rules are explicitly superseded.** Comments referencing historical accuracy figures
  (e.g. "76.6%", "95.3%") exist only as retraction history; Rule #65 is the operative standard.
- **The spirit is uniform:** real money is at stake, so verify live, cross-check, disclose
  uncertainty, log every decision, and never let the system pretend it can predict prices.
