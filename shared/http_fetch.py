"""
HTTP READ BOUNDARY — the single validated entry point for plain HTTP fetches.

WHY
---
`shared.artifact_integrity` stops corrupt numbers at the WRITE boundary; `shared.market_data`
stops them at the *bars* READ boundary. The remaining external I/O is plain HTTP: AMFI's NAV
feed (the MF sleeve can be a large part of net worth), the NSE equity master (the universe
list) and NSE's FII/DII endpoint. Each of those was hand-rolled per file with a different
timeout, no retry at all, and ad-hoc failure semantics — and NSE/AMFI routinely block cloud
IPs, so they degrade silently and differently in each engine.

CONTRACT
--------
* `get_text` / `get_json` NEVER raise. They return None when the fetch failed for ANY
  reason (network, timeout, non-200, empty body, truncated body, bad JSON).
* None means "no fresh data". This module has NO cache: it can only ever return a body it
  just read in full from the network. It will never hand back a stale or partial body
  dressed up as fresh. A gap stays a gap; the CALLER decides what to do with None (and
  for a KPI feed the right answer is almost always "leave the previous artifact untouched").
* Retries are BOUNDED and small (<= MAX_RETRIES == 2 extra attempts), with exponential
  backoff plus jitter. Hammering NSE looks like scraping and gets the IP blocked harder,
  so only transient statuses (429/5xx) and transport errors are retried — a 403/404 stops
  immediately.
* LOCAL-ONLY (Rule #10): the only network traffic is a direct GET to the URL the caller
  asked for (plus any cookie-warmup URL it names). No telemetry, no analytics, no
  third-party proxy/scraper service, no credentials, nothing uploaded anywhere.
* `requests` is imported lazily so this module stays cheap to import (CI import-smoke).

Usage:
    from shared.http_fetch import get_text, get_json

    text = get_text(URL, timeout=25, retries=1)
    if text is None:
        return                      # no fresh data -> leave the old artifact alone

    data = get_json(API, timeout=15, retries=1,
                    headers={"Referer": "https://www.nseindia.com/"},
                    warmup_urls=("https://www.nseindia.com/",))
"""
from __future__ import annotations

import json
import logging
import random
import time

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 20.0          # seconds; ALWAYS explicit — a hung socket is not "slow"
MAX_RETRIES = 2                 # hard cap on EXTRA attempts (see KNOWN RISK above)
BACKOFF_BASE = 1.0              # seconds before the 1st retry, doubled each time
BACKOFF_JITTER = 0.5            # + U(0, JITTER) so parallel engines don't sync up

# Transient only. A 403/404/451 is a decision by the far side; retrying it just makes an
# IP block worse, so those break out of the loop immediately.
RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})

DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}
JSON_ACCEPT = {"Accept": "application/json, text/plain, */*"}

# Module-level indirection so tests can neutralise the backoff without sleeping.
_sleep = time.sleep


def _backoff_delay(attempt: int) -> float:
    """Seconds to wait BEFORE retry `attempt` (1-based): 1s, 2s, ... + jitter."""
    return BACKOFF_BASE * (2 ** (max(1, attempt) - 1)) + random.uniform(0.0, BACKOFF_JITTER)


def _merge_headers(headers, extra=None) -> dict:
    merged = dict(DEFAULT_HEADERS)
    if extra:
        merged.update(extra)
    if headers:
        merged.update({k: v for k, v in headers.items() if v is not None})
    return merged


def _open_session(headers):
    """A `requests.Session` with `headers` applied, or None if requests is unavailable.

    A Session (not a bare get) because NSE only serves its APIs to a client that already
    holds the cookies handed out by the homepage — see `warmup_urls`.
    """
    try:
        import requests
    except Exception as e:                      # pragma: no cover - requests is a dep
        log.warning("http_fetch: requests unavailable (%s)", type(e).__name__)
        return None
    session = requests.Session()
    session.headers.update(headers)
    return session


def _close(session) -> None:
    try:
        session.close()
    except Exception:
        pass


def get_text(url: str, *, timeout: float = DEFAULT_TIMEOUT, retries: int = 1,
             headers: dict | None = None, params: dict | None = None,
             warmup_urls=()) -> str | None:
    """GET `url` and return the FULL response body as text, or None. Never raises.

    * `timeout`   — per-request socket timeout, always passed explicitly.
    * `retries`   — EXTRA attempts after the first, clamped to [0, MAX_RETRIES].
    * `headers`   — merged over DEFAULT_HEADERS (caller wins). Keep whatever
                    User-Agent/Referer handshake a given host is known to accept.
    * `params`    — query string, passed through to requests.
    * `warmup_urls` — GET these first on the same session to collect cookies (the NSE
                    handshake). Their failures are ignored; only `url` decides the result.

    Returns None on: transport error, timeout, non-200, empty body, truncated/undecodable
    body. It never returns a partial body and never falls back to a cached one.
    """
    retries = max(0, min(int(retries), MAX_RETRIES))
    session = _open_session(_merge_headers(headers))
    if session is None:
        return None

    last_err = "no attempt"
    try:
        for warm in warmup_urls or ():
            try:
                session.get(warm, timeout=timeout)
            except Exception as e:              # cookies are best-effort, never fatal
                log.debug("http_fetch: warmup %s failed (%s)", warm, type(e).__name__)

        for attempt in range(retries + 1):
            if attempt:
                _sleep(_backoff_delay(attempt))
            try:
                resp = session.get(url, timeout=timeout, params=params)
            except Exception as e:              # DNS/TCP/TLS/timeout — all retryable
                last_err = f"{type(e).__name__}"
                continue

            status = getattr(resp, "status_code", None)
            if status == 200:
                try:
                    body = resp.text                # raises if the body was truncated
                except Exception as e:
                    last_err = f"body_read:{type(e).__name__}"
                    continue
                if body:
                    return body
                last_err = "empty body"
                continue

            last_err = f"HTTP {status}"
            if status not in RETRY_STATUSES:
                break                               # deliberate refusal — stop knocking
    finally:
        _close(session)

    log.warning("http_fetch: %s -> no data (%s)", url, last_err)
    return None


def _reject_nonfinite(token):
    """json.loads hook: NaN/Infinity are NOT valid JSON and must not enter the process."""
    raise ValueError(f"non-finite JSON constant: {token}")


def get_json(url: str, *, timeout: float = DEFAULT_TIMEOUT, retries: int = 1,
             headers: dict | None = None, params: dict | None = None,
             warmup_urls=()):
    """GET `url` and return the parsed JSON body, or None. Never raises.

    Same semantics as `get_text`, plus: a body that is not valid JSON — including one
    carrying the non-spec `NaN`/`Infinity` tokens — is treated as NO DATA, not as a
    partially usable payload (mirrors the write gate, which rejects the same values).
    """
    body = get_text(url, timeout=timeout, retries=retries,
                    headers=_merge_headers(headers, JSON_ACCEPT),
                    params=params, warmup_urls=warmup_urls)
    if body is None:
        return None
    try:
        return json.loads(body, parse_constant=_reject_nonfinite)
    except Exception as e:
        log.warning("http_fetch: %s -> body is not usable JSON (%s)", url, type(e).__name__)
        return None
