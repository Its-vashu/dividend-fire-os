"""
Tests for the demo (scripts/demo.py): the made-up data is complete, a demo run fills the main
pages without touching the project folder, every page is in English and no page tells the reader
to buy or sell.
"""
import ast
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.tests.plain_wording import hindi_words, trade_wording, visible_text
from engines.scanning.holdings_calendar import HORIZON_DAYS
from shared.plain_words import SHOWN

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def demo_data(monkeypatch):
    """The demo's own modules, as scripts/demo.py imports them."""
    monkeypatch.syspath_prepend(str(ROOT / "demo"))
    import market
    import stores
    return market, stores


def test_the_made_up_files_have_the_shape_of_the_example_files(demo_data, tmp_path):
    market, stores = demo_data
    for name in stores.write_all(tmp_path):
        made_up = json.loads((tmp_path / name).read_text(encoding="utf-8"))
        example = ROOT / name.replace(".json", ".example.json")
        if not example.exists():
            continue
        example = json.loads(example.read_text(encoding="utf-8"))
        assert set(made_up) == set(example), name
        for key, rows in example.items():
            if isinstance(rows, list):
                assert set(made_up[key][0]) == set(rows[0]), f"{name}: {key}"
    assert {row[0] for row in stores.LOTS} == set(market.COMPANIES)


def test_an_existing_file_is_never_replaced(demo_data, tmp_path):
    _, stores = demo_data
    mine = tmp_path / "holdings.json"
    mine.write_text("mine", encoding="utf-8")
    with pytest.raises(FileExistsError):
        stores.write_all(tmp_path)
    assert mine.read_text(encoding="utf-8") == "mine"


def test_the_calendar_has_a_coming_dividend_on_every_day(demo_data):
    market, _ = demo_data
    for i in range(731):
        day = date(2027, 1, 1) + timedelta(days=i)
        coming = min(market.next_dividend(sym, day)[0] for sym in market.COMPANIES)
        assert (coming - day).days <= HORIZON_DAYS, day


def _pages() -> list:
    """Every address of the app that opens as a page without a parameter."""
    from app.main import app
    no_page = ("/api", "/static", "/docs", "/redoc", "/openapi", "/logout")
    return sorted({r.path for r in app.routes
                   if "GET" in (getattr(r, "methods", None) or ()) and "{" not in r.path
                   and not r.path.startswith(no_page)})


def _project_files() -> dict:
    skip = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"}
    found = {}
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in names:
            info = os.stat(os.path.join(folder, name))
            found[os.path.join(folder, name)] = (info.st_size, info.st_mtime_ns)
    return found


@pytest.mark.skipif(os.name == "nt", reason="stops the demo with a POSIX signal")
def test_a_demo_run_fills_the_main_pages_and_leaves_the_project_alone(tmp_path):
    before = _project_files()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "demo.log"
    work = tmp_path / "work"
    work.mkdir()
    with open(log, "w", encoding="utf-8") as out:
        demo = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "demo.py"),
                                 "--no-browser", "--port", str(port)],
                                stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "TMPDIR": str(work)})
    try:
        end = time.monotonic() + 240
        while "Demo is ready: " not in log.read_text(encoding="utf-8"):
            assert demo.poll() is None and time.monotonic() < end, log.read_text(encoding="utf-8")
            time.sleep(0.5)
        text = log.read_text(encoding="utf-8")
        assert "no demo data" not in text, text
        url = text.split("Demo is ready: ")[1].split()[0]
        for page, expected in {
            "/cockpit": "Rs 750,500",             # net worth of the made-up portfolio
            "/goal": "DEMOPOWER",
            "/calendar": "upcoming",
            "/salary-calendar": "Expected for the year",
            "/risk": "DEMOSTEEL",
            "/networth": "750,500",
        }.items():
            html = urllib.request.urlopen(url + page, timeout=60).read().decode("utf-8")
            assert 'id="demo-banner"' in html and "are made up" in html, page
            assert expected in html, page
        pages = _pages()
        assert len(pages) >= 25, pages
        for page in pages:
            reply = urllib.request.urlopen(url + page, timeout=60)
            if "text/html" not in reply.headers.get("Content-Type", ""):
                continue
            html = reply.read().decode("utf-8")
            assert "Dividend FIRE" in html, page
            assert trade_wording(visible_text(html)) == [], page
            assert hindi_words(visible_text(html)) == [], page
    finally:
        demo.send_signal(signal.SIGTERM)
        demo.wait(timeout=30)
    assert list(work.iterdir()) == [], "the temporary folder was not removed"
    assert _project_files() == before


def test_no_template_tells_the_reader_to_trade():
    """The demo cannot fill every part of every page, so the templates are read as well."""
    templates = sorted((ROOT / "app" / "templates").rglob("*.html"))
    assert len(templates) > 25
    found = {t.name: trade_wording(visible_text(t.read_text(encoding="utf-8"))) for t in templates}
    assert {name: words for name, words in found.items() if words} == {}
    assert trade_wording("\n".join(SHOWN.values())) == []


def test_every_template_is_in_english():
    templates = sorted((ROOT / "app" / "templates").rglob("*.html"))
    found = {t.name: hindi_words(visible_text(t.read_text(encoding="utf-8"))) for t in templates}
    assert {name: words for name, words in found.items() if words} == {}


@pytest.mark.parametrize("engine", [
    "engines/analysis/dividend_safety.py",        # reasons on /risk
    "engines/analysis/earnings_quality.py",       # strengths and concerns on /lessons
    "engines/intelligence/portfolio_impact.py",   # "why" lines on the home page
    "engines/prediction/deep_verify.py",          # source notes on /verify
])
def test_the_reasons_from_the_engines_are_in_english(engine):
    """The demo shows only some of the reasons, so all texts in the code are read."""
    tree = ast.parse((ROOT / engine).read_text(encoding="utf-8"))
    texts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert len(texts) > 50
    assert {t: hindi_words(t) for t in texts if hindi_words(t)} == {}


def test_the_language_check_finds_hindi_and_lets_english_pass():
    assert hindi_words("Yeh entry save nahi hui") == ["nahi", "yeh"]
    assert hindi_words("Type 0 for bonus shares, or ask me to do it") == []


@pytest.mark.parametrize("text", [
    "ITC: BUY", "EXIT 3 holdings", "Sell now", "Buy the dip", "Strong buy", "3 buy signals today",
    "You should sell", "Conviction 89%", "89% conviction", "the validated dip edge", "abhi le lo",
])
def test_the_wording_check_finds_trade_calls(text):
    assert trade_wording(text)


@pytest.mark.parametrize("text", [
    "18% below its 52-week high", "Matches your filter", "Buy date", "Average buy price",
    "Awareness only, never a buy/sell or direction call", "buy-and-hold index fund",
    "There is no validated edge", "Outside your limits",
])
def test_the_wording_check_lets_facts_pass(text):
    assert trade_wording(text) == []


def test_the_banner_is_only_for_the_demo():
    from fastapi.testclient import TestClient
    from app.main import app
    assert "demo-banner" not in TestClient(app).get("/login").text
