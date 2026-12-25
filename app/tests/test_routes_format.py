"""Lock the browser-tested fixes: Indian number format, IST time, favicon 204."""
from datetime import datetime, timezone

from app.routes import _money, _ist


def test_money_indian_lakh_grouping():
    assert _money(123456) == "1,23,456.00"      # lakh grouping, not 123,456
    assert _money(13584900) == "1,35,84,900.00"  # crore grouping
    assert _money(54321) == "54,321.00"
    assert _money(321.75) == "321.75"
    assert _money(-4321.05) == "-4,321.05"


def test_money_passes_non_numbers():
    assert _money("FREE_BONUS_INFINITE") == "FREE_BONUS_INFINITE"
    assert _money(None) == "—"
    assert _money(True) is True  # bool is not a money value


def test_ist_converts_utc_to_kolkata():
    # 10:15 UTC -> 15:45 IST (+5:30)
    utc = datetime(2026, 6, 3, 10, 15, 0)  # naive == UTC by our convention
    assert _ist(utc, "%H:%M") == "15:45"
    aware = datetime(2026, 6, 3, 10, 15, 0, tzinfo=timezone.utc)
    assert _ist(aware, "%H:%M") == "15:45"
    assert _ist(None) == ""


def test_favicon_returns_204():
    import os
    os.environ["AUTH_ENABLED"] = "false"
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        r = c.get("/favicon.ico")
    assert r.status_code == 204
