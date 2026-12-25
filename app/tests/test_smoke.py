"""
Phase 1 smoke tests — verifies the foundation slice works end-to-end
without depending on the 217 existing engines.

Run:
    pip install pytest httpx
    pytest app/tests -q
"""
import os
os.environ.setdefault("SCHEDULER_ENABLED", "false")  # don't start scheduler in tests
os.environ.setdefault("AUTH_ENABLED", "false")        # CI can't log in (Rule #43 flag)
os.environ.setdefault("DATABASE_URL", "sqlite:///./_test.db")

from fastapi.testclient import TestClient

from app.main import app
from app.db import init_db, SessionLocal, Signal


def setup_module(_):
    init_db()


def test_health_ok():
    with TestClient(app) as c:
        r = c.get("/api/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert "now" in data


def test_signals_empty_then_populated():
    # Insert a synthetic signal
    db = SessionLocal()
    try:
        db.add(Signal(
            engine="master_v2", symbol="COALINDIA", action="BUY",
            tier=1, entry_price=468.25, target_price=475.27, stop_loss=455.00,
            qty=10, confidence=88.0, timeframe_days=15,
            reasoning='{"tailwind":"Energy crisis"}',
        ))
        db.commit()
    finally:
        db.close()

    with TestClient(app) as c:
        r = c.get("/api/signals")
        assert r.status_code == 200
        sigs = r.json()
        assert any(s["symbol"] == "COALINDIA" for s in sigs)


def test_goal_page_renders():
    """The dividend-goal page must render even with no JSON (graceful)."""
    with TestClient(app) as c:
        r = c.get("/goal")
        assert r.status_code == 200
        assert "Dividend Goal" in r.text


def test_risk_page_renders():
    with TestClient(app) as c:
        r = c.get("/risk")
        assert r.status_code == 200
        assert "Portfolio Risk" in r.text


def test_tax_page_renders():
    """The LTCG/tax-timing page renders (graceful even with no buy dates set)."""
    with TestClient(app) as c:
        r = c.get("/tax")
        assert r.status_code == 200
        assert "LTCG" in r.text


def test_seasonality_page_renders():
    """Seasonality page renders 200 (graceful even if the Nifty fetch fails)."""
    with TestClient(app) as c:
        r = c.get("/seasonality")
        assert r.status_code == 200
        assert "Seasonality" in r.text


def test_valuation_page_renders():
    """Valuation page renders 200 (graceful even if the NSE P/E fetch fails)."""
    with TestClient(app) as c:
        r = c.get("/valuation")
        assert r.status_code == 200
        assert "Valuation" in r.text


def test_scorecard_page_renders():
    """Theory scorecard renders 200 (graceful even if index fetch fails)."""
    with TestClient(app) as c:
        r = c.get("/scorecard")
        assert r.status_code == 200
        assert "Scorecard" in r.text


def test_buzz_page_renders():
    """The known-event radar page renders (graceful even if no artifact exists)."""
    with TestClient(app) as c:
        r = c.get("/buzz")
        assert r.status_code == 200
        assert "Buzz" in r.text
        assert "UNKNOWN" in r.text or "No radar data yet" in r.text  # honesty framing or empty state


def test_theories_page_renders():
    """The curated theory report card renders (static data, no fetch)."""
    with TestClient(app) as c:
        r = c.get("/theories")
        assert r.status_code == 200
        assert "Theory Report Card" in r.text
        assert "Benner" in r.text


def test_calendar_page_renders():
    """Holdings dividend/results calendar renders (graceful even if no artifact)."""
    with TestClient(app) as c:
        r = c.get("/calendar")
        assert r.status_code == 200
        assert "Calendar" in r.text


def test_watchlist_page_renders_and_crud():
    """The price watchlist renders and add/delete persist (store-backed)."""
    from shared import watchlist_store as ws
    before = len(ws.load_items())
    with TestClient(app) as c:
        r = c.get("/watchlist")
        assert r.status_code == 200 and "Price Watchlist" in r.text
        c.post("/watchlist/add", data={"symbol": "SMOKEWL", "target_price": "50", "note": "t"})
        items = ws.load_items()
        assert len(items) == before + 1
        wid = [i["id"] for i in items if i["symbol"] == "SMOKEWL"][0]
        c.post(f"/watchlist/delete/{wid}")
        assert len(ws.load_items()) == before


def test_dividend_roadmap_job_registered():
    """Fix #4: the goal tracker is wired into the runnable job registry."""
    from app.routes import _JOBS
    assert "dividend_roadmap" in _JOBS


def test_portfolio_page_renders_editable():
    """The editable portfolio cockpit renders (add form + refresh + lots table)."""
    with TestClient(app) as c:
        r = c.get("/portfolio")
        assert r.status_code == 200
        assert "Portfolio" in r.text
        assert "Add a holding" in r.text and "Refresh prices" in r.text


def test_portfolio_add_then_delete_roundtrip():
    """Adding a lot via the route persists it; deleting removes it (store-backed)."""
    from shared import holdings_store as hs
    before = len(hs.load_lots())
    with TestClient(app) as c:
        c.post("/portfolio/add", data={"symbol": "SMOKETEST", "qty": "1",
                                       "buy_avg": "10", "broker": "Test"})
        lots = hs.load_lots()
        assert len(lots) == before + 1
        tid = [l["id"] for l in lots if l["symbol"] == "SMOKETEST"][0]
        c.post(f"/portfolio/delete/{tid}")
        assert len(hs.load_lots()) == before


def test_unknown_job_404():
    with TestClient(app) as c:
        r = c.post("/api/run/does_not_exist")
        assert r.status_code == 404


import pytest


@pytest.mark.parametrize("path", [
    "/cockpit", "/alerts", "/conviction", "/opportunities", "/strategy",
    "/income", "/advisor", "/selfcheck", "/health", "/networth", "/funds", "/dividends",
    "/lessons",
])
def test_engine_pages_render(path):
    """HTTP test for the GET pages: without it an engine output-shape or
    template change could 500 in prod while CI (pure-function tests only) stays green.
    Each must render 200 (graceful even with missing/partial artifacts).

    Redirects must not be followed here (see app/tests/conftest.py). `TestClient.get()`
    follows them by default. If AUTH_ENABLED is bound to True (module-level env reads bind
    once, at import time, so import order matters), every request is redirected to /login
    and the LOGIN PAGE'S 200 is what gets asserted, not the page under test. That can hide
    a real 500, such as funds.html formatting a None value on GET /funds.

    Two independent checks guard against that failure:
    `follow_redirects=False` means a stray redirect fails LOUDLY (303 != 200) instead of
    being silently followed to a 200 login page, and the content check below fails even
    if some future public-prefix change served the login form without a redirect at all.
    """
    with TestClient(app) as c:
        r = c.get(path, follow_redirects=False)
        assert r.status_code == 200, f"{path} -> {r.status_code}"
        assert 'name="confirm"' not in r.text, (
            f"{path} rendered the LOGIN page, not the real page — AUTH_ENABLED binding "
            f"regression (see app/tests/conftest.py)"
        )


def test_verify_page_renders(monkeypatch):
    """/verify/{symbol} route + template render without hitting the live network.
    The handler does a fresh `from engines.prediction.deep_verify import deep_verify`
    each call, so patching the module attribute is picked up at call time."""
    import engines.prediction.deep_verify as dv
    monkeypatch.setattr(dv, "deep_verify",
                        lambda s: {"symbol": s.upper(), "error": "mocked (no network in test)"})
    with TestClient(app) as c:
        r = c.get("/verify/TESTSYM")
        assert r.status_code == 200
        assert "TESTSYM" in r.text
