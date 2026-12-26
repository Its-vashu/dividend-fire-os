# Dividend FIRE Operating System

**Track the dividends of your Indian stocks on your own computer.**

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)

![The cockpit page with the made-up demo portfolio](docs/screenshots/demo_cockpit.png)

It shows what your shares pay you, month by month, how far you are from a monthly income goal, which dividends look at risk, and your net worth with mutual funds and US stocks. Your numbers stay in files on your computer.

> **This is not investment advice.** The software measures and shows your own numbers. It places no orders, and every decision to buy or sell is yours. Tax rates and dates in the code can be out of date, so check the current rules.

## Try the demo

You need Python 3.11 or newer.

```bash
git clone https://github.com/Its-vashu/dividend-fire-os.git
cd dividend-fire-os
python3 -m venv .venv && source .venv/bin/activate        # Windows: py -m venv .venv, then .venv\Scripts\activate
pip install -r requirements-web.txt -r requirements.txt

make demo                                                 # or: python scripts/demo.py
```

After less than a minute the dashboard opens in your browser with eight invented companies. A banner on every page says that the companies, prices and portfolio are made up. Press Ctrl+C to stop.

The demo needs no internet once the packages are installed. It runs in its own temporary folder, so it never reads or changes your files, and the folder is removed when you stop it.

![Expected dividends for each month of the year, demo data](docs/screenshots/demo_dividend_calendar.png)

The dashboard is in English. Event notes, the optional Telegram brief and the mobile app still mix in some Hinglish (Hindi in Latin letters).

## Use it with your own numbers

```bash
# Seed your private data files from the tracked examples
cp holdings.example.json holdings.json            # your broker holdings (lots)
cp income.example.json income.json                # income / contribution capacity
cp assets.example.json assets.json                # mutual funds + US stocks
cp dividend_ledger.example.json dividend_ledger.json
cp watchlist.example.json watchlist.json
cp portfolio_config.example.json portfolio_config.json   # optional: older format, read only if holdings.json cannot be

# Run the dashboard
uvicorn app.main:app --port 8001
```

Open <http://localhost:8001> — the first visit asks you to set a password (PBKDF2-hashed, stored locally, never transmitted).

You can also add, change and delete holdings on the portfolio page instead of editing `holdings.json`:

![The portfolio page with the form to add a holding, demo data](docs/screenshots/demo_portfolio.png)

The pages start mostly empty: they show results the engines wrote to `outputs/`, and a fresh clone has only six research result files there. Run single engines to fill them (they download free market data), for example:

```bash
python shared/networth.py                                  # net worth from the files above
python engines/scanning/dividend_roadmap_tracker.py        # dividend goal progress
```

[docs/OPERATOR_MANUAL.md](docs/OPERATOR_MANUAL.md) lists the rest in order.

Prefer containers or a shortcut?

```bash
docker compose up      # containerized dashboard; private data mounted at runtime, never baked in
make run               # shortcut for the local uvicorn run
```

## Features

| Feature | What it does |
| --- | --- |
| **Money Cockpit + ten questions** | One home page with the numbers that matter, plus fixed rules that answer 10 standing questions about your own money ("Am I on track?", "What income is at risk?") — every answer cites the artifact it came from |
| **Dividend goal, safety & calendar** | Progress toward a target monthly dividend income, a per-holding dividend-cut radar (0–100 durability score, missing data shown as *unknown*, never fabricated), an ex-date calendar and a 12-month dividend "salary calendar" |
| **One status per holding** | Each holding gets one neutral status, such as "No flags", "Outside your limits" or "Needs a look", with the rule that caused it. A status states what a rule found; it is not a price forecast and not a call to buy or sell |
| **Risk + income-at-risk** | Portfolio-level risk metrics, concentration flags, and how much of your dividend income is exposed if flagged payers cut |
| **Edge checks** | The one trading idea that looked good (buy a dip, hold for +3%) was tested against random entries and **falsified**: random entries did better. The dip test itself is in `engines/validation/dip_hold_oos.py` |
| **Event radar + width-only bands** | Known-event alerts (earnings, ex-dates, policy) and next-day volatility *width* bands with **no direction** — a honesty guard bans direction-claim phrasing at the code level |
| **System self-check** | `/selfcheck` renders registry-driven freshness and health for all 68 engines; a failed or stale core engine fails the workflow run loudly instead of rotting silently |

The dashboard serves 25+ pages in total — `/cockpit`, `/goal`, `/risk`, `/income`, `/networth`, `/calendar`, `/opportunities`, `/valuation`, `/selfcheck` and more — all rendered server-side with FastAPI + HTMX, no build step, no CDN.

## How it works

Small Python programs in `engines/` read your files and free market data and write JSON results to `outputs/`. The dashboard in `app/` shows those results. The [project layout](docs/PROJECT_LAYOUT.md) shows the picture and the folders, and [docs/INDEX.md](docs/INDEX.md) lists all documents.

## Why this exists

- **Retail investing fails on discipline, not information.** The boring parts — dividend tracking, cut warnings, exit discipline, concentration checks — are exactly the parts humans skip. This system makes them automatic, auditable and impossible to ignore.
- **The honest finding is the foundation.** Months of walk-forward research on free market data found **no retail-copyable prediction edge**: in walk-forward tests the direction signals were right 45–72% of the time depending on the holding period, on only 58 trades each (`walkforward_results.json`); in the live paper test the short-term signals won 21% of 108 trades (`forward_test_verdict.json`); and buying dips did worse than buying on random days (`dip_steelman.json`). Instead of hiding that, the system was rebuilt around it: discipline, risk and income instead of forecasts. That honesty *is* the feature.
- **Local-first and private.** Your holdings stay in local files that git ignores. They leave your machine only if you turn on the optional Telegram brief or run the workflow in your own GitHub repository. The dashboard binds locally behind a password gate, uses only free public data sources (Yahoo Finance, NSE, AMFI, RSS), and stores everything as plain JSON you can read and diff.
- **Built to be maintained by one person for years.** Flat JSON result files, one workflow that runs every engine in order, a single engine registry, and 2,000+ tests.

## Honesty principles

These are enforced in code and tests, not just documented — see [docs/PRINCIPLES_GLOSSARY.md](docs/PRINCIPLES_GLOSSARY.md) and [docs/OPERATING_PRINCIPLES.md](docs/OPERATING_PRINCIPLES.md).

- **Paper-only, by design.** There is no order placement anywhere in the codebase. The only broker connection is optional and read-only: `engines/data/sync_paytm.py` compares your Paytm Money holdings with `holdings.json`. The system measures, tracks and alerts; the final tap is always a human in their own broker app.
- **No direction predictions.** `shared/honesty_guard.py` bans direction-claim phrasing ("will go up", and its many paraphrases) in user-facing output, and tests enforce the ban. The system emits volatility widths, event awareness and risk scores — never a forecast of where a price is headed.
- **One canonical writer per KPI.** `shared/canonical.py` maintains a registry mapping every headline number to exactly one file and field. Derived copies must label themselves as derived. Two unlabeled values for the same KPI is treated as a bug of the worst kind.
- **The broker is the holdings authority.** Third-party data (splits, corporate actions, quantities) never overrides the broker statement; critical facts are cross-checked across independent sources before they can drive an alert.
- **Claims cite artifacts.** Any accuracy or performance statement must name the out-of-sample result file under `outputs/reports/` it comes from. Six of those files are in this repository (listed in [docs/PROJECT_LAYOUT.md](docs/PROJECT_LAYOUT.md)); other figures in `docs/` were measured by the author and their files are not included. Most of the engines behind them are in `engines/validation/` and `engines/research/`, so you can measure again; the script for the random-entry comparison is not included.

## Testing

```bash
pip install -r requirements-dev.txt              # pytest and the test-only packages
python -m pytest app/tests engines/testing -q    # full suite (about 2,100 tests)
python -m pytest -q                              # quick: app suite only
```

On a fresh clone no test should fail. About 30 tests skip themselves until you add your own data files and the engines have written their results to `outputs/`.

CI runs the app suite plus the curated engine suites on every push — see [.github/workflows/ci.yml](.github/workflows/ci.yml).

## Contributing & license

Contributions are welcome — please read [CONTRIBUTING.md](CONTRIBUTING.md) first, especially the honesty constraints (no prediction features, no trading integrations — they will not be merged).

Released under the [MIT License](LICENSE).
