# Security Policy

## Supported Versions

Only the latest commit on the `main` branch is supported. Fixes land on `main`,
not on older releases.

| Version       | Supported |
| ------------- | --------- |
| latest `main` | Yes       |
| anything else | No        |

## Reporting a Vulnerability

Please report vulnerabilities through
**GitHub's private vulnerability reporting** on this repository
(*Security → Report a vulnerability*). If that is unavailable to you, open a
regular GitHub issue — but keep exploit details out of the public issue and
note that you have a sensitive report; the maintainer will follow up.

There is no security contact email.

**Response expectation:** this is a solo-maintainer project. Reports are
handled on a best-effort basis; there is no guaranteed SLA. Clear reports with
reproduction steps will be triaged fastest.

## Scope and Threat Model

This project is a **local-first, paper-only** portfolio measurement and
alerting system. It never places trades and makes no return predictions.
Relevant properties:

- **Local-first by default.** The FastAPI dashboard binds to `127.0.0.1`
  unless explicitly overridden via the `HOST` environment variable
  (see `app/config.py`). LAN exposure is an explicit opt-in.
- **Auth-gated dashboard.** All dashboard routes sit behind a password gate
  (`app/security.py`, enforced via middleware in `app/main.py`). Auth is on
  by default; `AUTH_ENABLED=false` exists only for headless CI/tests.
- **Secrets are never committed.** The local password hash and session secret
  live in an untracked `.app_secrets.json`. Automation credentials (e.g.
  Telegram) are supplied exclusively through environment variables and
  GitHub Actions Secrets (`.github/workflows/autonomous_daily.yml`).
- **Personal data stays local.** Holdings and other personal data files are
  local artifacts, not a hosted service.

### In scope

- Auth-gate bypasses or session handling flaws in the FastAPI app (`app/`)
- Secret leakage into tracked files, logs, or report artifacts
- Code execution or injection via untrusted external data
  (market-data APIs, RSS/news feeds) processed by the engines
- Vulnerabilities in the GitHub Actions workflows (secret exfiltration,
  untrusted-input command injection)

### Out of scope

- Attacks requiring an already-compromised local machine or user account
- Correctness of market data returned by third-party sources
- Denial of service against a localhost-only instance
- Vulnerabilities in third-party dependencies with no demonstrated impact
  here (report those upstream, though a heads-up is welcome)
