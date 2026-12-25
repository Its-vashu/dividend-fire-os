r"""
Regression tests: GET /verify/{symbol} must not be able to overwrite holdings.json —
the single source of truth for the whole portfolio (Rule #66).

Both the route (app/routes.py page_verify) and deep_verify() itself check the symbol.

--------------------------------------------------------------------------------
THE ATTACK, without validation
--------------------------------------------------------------------------------
1. app/routes.py  GET /verify/{symbol} takes the path segment with NO validation.
2. Forward-slash traversal is blocked by routing — `/verify/../../../../holdings` and
   its %2F / %2e%2e encodings all return 404, because a path param is single-segment.
   BUT BACKSLASH IS NOT A URL SEPARATOR, so `/verify/..\..\..\..\holdings` returns 200
   and the handler receives the string intact. On Windows, backslash IS a path
   separator — that is the whole bug.
3. deep_verify.py  sym = symbol.upper().strip() — uppercasing is the only filtering.
4. deep_verify.py  write_json(output_path(f"deep_verify_{sym}.json", "signals"), out)
   resolves to  <repo>\HOLDINGS.json  which on a case-insensitive filesystem IS
   holdings.json.
5. deep_verify() RETURNS NORMALLY for a nonsense symbol (the price fetch fails soft), so
   it reaches the write. The try/except in the route does not save it.

WHY A LOGIN DOES NOT PROTECT: it is a GET, and SameSite=Lax deliberately allows cookies
on top-level navigation. Any link the owner clicks while logged in fires it. There is no
CSRF token on any route (measured: zero occurrences of "csrf" in app/).

IMPACT: not disclosure — destruction. holdings.json is what every engine, the dividend
and risk numbers, and the cockpit read. It is also TRACKED in git, so the damage commits.

THE CHECK (app/routes.py, in page_verify, before calling deep_verify):
    import re
    if not re.fullmatch(r"[A-Za-z0-9&.\-]{1,20}", symbol or ""):
        raise HTTPException(status_code=404)
That allows every real NSE/BSE ticker and nothing that can leave the folder.

These tests never write: write_json is intercepted and the target path is asserted.
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# Backslashes are literal here — this is exactly what a browser sends.
TRAVERSAL = "..\\..\\..\\..\\holdings"


@pytest.fixture(autouse=True)
def captured_writes(monkeypatch):
    """Intercept deep_verify's writer for EVERY test in this module.

    Autouse on purpose: without interception a live-route call could overwrite
    holdings.json. A test that reproduces a destructive bug must never be able to perform it.
    """
    import engines.prediction.deep_verify as dv
    seen: list[str] = []
    monkeypatch.setattr(dv, "write_json", lambda path, obj, **kw: seen.append(str(path)))
    return seen


@pytest.fixture
def guard_holdings():
    """Second belt: fail loudly if holdings.json changes during a test."""
    from pathlib import Path
    p = Path(_ROOT) / "holdings.json"
    before = p.read_bytes() if p.exists() else None
    yield
    after = p.read_bytes() if p.exists() else None
    if before != after:
        if before is not None:
            p.write_bytes(before)  # restore before failing
        raise AssertionError("A test in this module modified the REAL holdings.json.")


@pytest.fixture
def client(monkeypatch, guard_holdings):
    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", False)  # isolate the route, not the gate
    return TestClient(m.app)


def _resolve(path: str) -> str:
    return os.path.normpath(os.path.abspath(path)).lower()


# app/routes.py page_verify whitelists the symbol shape before it can reach any path join.
def test_verify_rejects_backslash_traversal(client):
    """A traversal symbol must not reach the handler at all."""
    r = client.get(f"/verify/{TRAVERSAL}", follow_redirects=False)
    assert r.status_code == 404, (
        "GET /verify/..\\..\\..\\..\\holdings was ACCEPTED — this overwrites holdings.json"
    )


# deep_verify() also validates the symbol itself (engines/prediction/deep_verify.py
# SAFE_SYMBOL_RE), so safety does not depend on the HTTP route being the only caller.
#
# Without that check, `dv.deep_verify(TRAVERSAL)` reaches `write_json` with a target that
# resolves to `<repo>\HOLDINGS.json`, i.e. holdings.json (case-insensitive). With it,
# `deep_verify()` returns an error dict before any network call or write.
def test_verify_call_never_reaches_the_write_for_a_traversal_symbol(captured_writes):
    """The concrete damage this closes: deep_verify() must refuse before touching disk."""
    import engines.prediction.deep_verify as dv

    result = dv.deep_verify(TRAVERSAL)

    assert "error" in result, f"a traversal symbol was NOT rejected: {result}"
    assert captured_writes == [], (
        f"deep_verify wrote despite rejecting the symbol: {captured_writes}"
    )


def test_verify_rejects_traversal_regardless_of_caller(captured_writes):
    """Defence-in-depth: the engine refuses even when called directly, bypassing the
    HTTP route's own (separate) validation entirely."""
    import engines.prediction.deep_verify as dv

    for payload in (TRAVERSAL, "../../../../holdings", "ONGC/../../../../holdings",
                    "a" * 21, "", "DROP TABLE signals", "ONGC; rm -rf"):
        result = dv.deep_verify(payload)
        assert "error" in result, f"{payload!r} was NOT rejected: {result}"
    assert captured_writes == [], f"a rejected symbol still wrote: {captured_writes}"


# ---- Defences that already hold and must keep passing. ----

def test_forward_slash_traversal_is_blocked_by_routing(client):
    """Routing rejects multi-segment params, so forward-slash tests alone would miss the bug."""
    for payload in (
        "../../../../holdings",
        "..%2F..%2F..%2F..%2Fholdings",
        "%2e%2e%2f%2e%2e%2f%2e%2e%2f%2e%2e%2fholdings",
        "ONGC/../../../../holdings",
    ):
        r = client.get(f"/verify/{payload}", follow_redirects=False)
        assert r.status_code == 404, f"{payload!r} unexpectedly routed -> {r.status_code}"


def test_ordinary_symbol_still_writes_where_it_should(captured_writes, monkeypatch):
    """Regression guard for the fix: a legitimate symbol must keep working."""
    import engines.prediction.deep_verify as dv

    dv.deep_verify("ONGC")

    assert captured_writes
    target = _resolve(captured_writes[0])
    allowed = _resolve(os.path.join(_ROOT, "outputs", "signals"))
    assert target.startswith(allowed)
    assert target.endswith("deep_verify_ongc.json")
