# USER MANUAL — Dividend FIRE Operating System (V2.0)

> **In this repository:** `archive/` is named in this document but is not included. `outputs/` holds only six research result files until you run the engines.
> `outputs/` is created on your machine when the engines run. The workflow
> `.github/workflows/autonomous_daily.yml` has no schedule here, so wherever the text says "the cron",
> read "a run of that workflow".

This is your private dividend operating system. Fixed rules answer 10 standing questions about
your own money, and every answer names the file it came from. It is not investment advice.

---

## What this is (and is not)
- **Is:** a mini-Aladdin for a dividend investor — risk control, capital allocation, dividend tracking,
  timeline honesty, and an answer sheet that shows what your own rules found and *why*, with the source.
- **Is NOT:** a stock predictor or a trading bot. It never predicts prices, never times the market, and
  never places an order. Everything is **paper-only** — you execute manually in your broker.
- **The one truth it keeps repeating:** your ₹50k/month dividend goal moves on **income + SIP**, not on
  trading. Research found **zero** reliable trading edge on free data, and the pages say so.

## The 30-second daily routine
1. Open **`/cockpit`** (the home). The **TODAY hero** shows ONE status + ONE action. If it says
   "Nothing urgent", your only job is your SIP — rest.
2. Want the full read? Open **"Ten questions about your money"**. Every answer has a **📄 source** —
   that's the evidence file, so you can trust it.
3. Or just read the **Telegram brief** (sent only if you set up Telegram and run the workflow).

## The 10 questions (all on /cockpit, each with its source)
| # | Question | Where the answer comes from |
|---|---|---|
| 1 | What should I do today? | system_advisor |
| 2 | Where should this month's money go? | sip_allocation (your SIP split by your own filter) |
| 3 | How close am I to ₹50,000/month? | dividend_roadmap + goal_timeline |
| 4 | What is slowing my timeline? | OPERATING_PRINCIPLES (income is the lever) |
| 5 | Which actions give the highest improvement? | system_advisor + income lever |
| 6 | What risks require attention? | portfolio_risk + dividend_safety + income_risk |
| 7 | What dividends are expected? | holdings_calendar / salary calendar |
| 8 | What tax actions are due? | tax_checklist |
| 9 | Which allocations drifted? | allocation_drift |
| 10 | Which stocks match my filter? | deep_value + opportunity_fund (on paper only) |

## The pages you'll actually use
- **/cockpit** — home: net worth, dividend, emergency, SIP, the CFO answer sheet, today's action.
- **/goal** — progress to ₹25k→₹50k/mo, years-to-goal, and the Rule #66 dividend verifier.
- **/risk** — portfolio risk + dividend cut-radar + one status per holding (for example "No flags" or "Outside your limits").
- **/income** — log your monthly income + SIP. **This is the #1 lever — keep it updated.**
- **/portfolio** — your holdings (the source of truth; keep it matching your broker).
- **/dividends** — log dividends you actually received (the real goal metric).
- **/opportunities** — stocks far below their 52-week high that match the filter (a screen, not advice).
  **/verify/<stock>** = a ~10s live check of one stock.
- **/advisor** — what the rules found today + the decision journal (every status change is logged).
- **More menu** — funds, tranches, calendar, tax, and the honest research pages (strategy/scorecard/valuation/theories).

## Weekly (Sat, ~10 min) & Monthly (~30 min)
- **Weekly:** skim the CFO report (what changed) + **/risk** (any flags? income-at-risk? drift?).
- **Monthly:** **/goal** (timeline) → **/income** (log income) → **/portfolio** (reconcile with broker) →
  **/dividends** (log received).

## Honesty guarantees (what it will NEVER do)
- Never quote a price from memory — always verified live (Rule #1).
- Never predict direction or time the market (Rule #65).
- Never place a trade — paper-only until a real, measured live gate passes (Rule #57).
- Never leak your data — everything stays local/private (Rule #10).
- Every statement **names its source** — if you can't see the evidence, don't trust it.

## When in doubt
- A page looks empty? It tells you *why* + *which engine* fills it. Check **/selfcheck** for system health.
- A number looks off? Holdings = your **broker is the authority** (Rule #66). Reconcile on **/portfolio**.
