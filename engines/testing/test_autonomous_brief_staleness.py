"""Guard: the daily brief must never fire a 'buy-target HIT' on a stale price.

Why: without a freshness check, _watchlist_lines would compare cmp<=target on whatever
is in the live-price cache, unlike every sibling relay. A yfinance IP-block on the post-close
refresh leaves days-old prices in the cache; the brief could then emit an actionable BUY
nudge on a price the stock may have already recovered from (Rule #1 real-money risk).
"""
import os
import sys
import json
import importlib.util
from datetime import datetime, timezone, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _load_brief():
    spec = importlib.util.spec_from_file_location(
        "_brief_under_test", os.path.join(_ROOT, "scripts", "autonomous_brief.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _seed(tmp_path, monkeypatch, cmp_price, as_of_date):
    """Point the brief's _load at a tmp cache + watchlist with one at-target name."""
    brief = _load_brief()
    wl = {"items": [{"symbol": "ITC", "target_price": 278.0, "note": "dip"}]}
    cache = {"updated_at": f"{as_of_date}T15:00:00", "prices": {"ITC": cmp_price},
             "as_of": {"ITC": f"{as_of_date}T15:00:00"}}
    files = {"watchlist.json": wl, "outputs/cache/live_prices.json": cache}
    monkeypatch.setattr(brief, "_load", lambda rel: files.get(rel))
    return brief


def test_fresh_hit_is_shown(tmp_path, monkeypatch):
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    today = ist.strftime("%Y-%m-%d")
    brief = _seed(tmp_path, monkeypatch, 275.55, today)   # below target, priced TODAY
    out = "\n".join(brief._watchlist_lines(ist))
    assert "price wahan pahunch gaya" in out and "ITC" in out


def test_stale_hit_is_suppressed(tmp_path, monkeypatch):
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    stale = (ist - timedelta(days=8)).strftime("%Y-%m-%d")
    brief = _seed(tmp_path, monkeypatch, 275.55, stale)   # below target but 8 days old
    out = "\n".join(brief._watchlist_lines(ist))
    assert "price wahan pahunch gaya" not in out, "a stale price must never be shown as a hit"
    assert "aaj ke prices nahi mile" in out, "and the staleness must be disclosed, not silently dropped"
