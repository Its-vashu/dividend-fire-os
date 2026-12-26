"""
TEST PORTFOLIO PAGE — the one screen the owner edits holdings on.

WHY THIS SUITE EXISTS
---------------------
/portfolio writes holdings.json, and holdings.json is the single source of truth
every other number in this system is built from (Rule #66). A defect here does not
show up as a broken page — it shows up months later as a dividend roadmap, a risk
report and a goal timeline all quietly computed from the wrong lots. Before this
file the page had exactly one HTTP-level test (an add/delete round-trip in
app/tests/test_smoke.py) and nothing at all covering rejection, the edit path, or
how an unpriced holding renders.

WHAT IT LOCKS
-------------
1. add  — creates ONE lot with the typed values (normalised, not mangled).
2. add  — is forgiving about how a phone pastes numbers: "₹1,234.00", " 12 ".
3. update — changes the fields asked for and NOTHING else (id, symbol and every
   other lot survive).
4. delete — removes exactly one lot, leaving its siblings alone. Deleting the
   wrong row, or two rows, is how a portfolio silently becomes wrong.
5. REJECTION IS SILENT NO LONGER — an empty symbol, a zero/negative/fractional
   qty, or a non-numeric price is refused, holdings.json is left BYTE-IDENTICAL,
   and the redirect carries a plain-English reason plus the typed values so
   the form can come back filled in. The old handlers swallowed the ValueError
   into a log line and redirected to a blank form: from the owner's side the
   button simply did nothing.
6. Rule #30 — a holding whose price we do not have renders UNKNOWN. Never ₹0,
   and never its buy price wearing a "value" label, and it is excluded from the
   headline totals rather than padding them with its cost.
7. Rule #57 — the page carries no control that trades.

Fully offline and deterministic: prices are monkeypatched, the holdings store is
redirected to tmp_path, and the route handlers are called directly (no TestClient,
no ASGI lifespan, no database, no scheduler).

Run: python -m pytest engines/testing/test_portfolio_page.py -q
"""
from __future__ import annotations

import os
import sys

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Must be bound before anything under `app.` is imported: app/config.py reads these at
# module-import time. setdefault, so a suite that already bound them (or CI's job-level
# env) wins. engines/testing has no conftest.py of its own.
os.environ.setdefault("SCHEDULER_ENABLED", "false")
os.environ.setdefault("AUTH_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./_test.db")

import pytest  # noqa: E402

from shared import holdings_store as hs  # noqa: E402
from shared import live_prices as lp  # noqa: E402

from app.tests.plain_wording import hindi_words, visible_text  # noqa: E402
from app.routes import (  # noqa: E402
    PORTFOLIO_ERRORS,
    page_portfolio,
    UNKNOWN,
    _local_time,
    _num_input,
    _portfolio_view,
    portfolio_add,
    portfolio_delete,
    portfolio_update,
    templates,
)


# ---------------------------------------------------------------------------
# isolation
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    """Redirect the holdings store into tmp_path and assert the real file is untouched.

    Every holdings_store function resolves `path or HOLDINGS_FILE` at CALL time and
    nothing imports HOLDINGS_FILE by value, so moving the module global is enough.
    The real file's bytes are captured and re-checked after each test — a code path
    that reaches past the redirect fails loudly here instead of silently editing the
    owner's actual portfolio.
    """
    real = hs.HOLDINGS_FILE
    before = open(real, "rb").read() if os.path.exists(real) else None

    sandbox = tmp_path / "holdings.json"
    monkeypatch.setattr(hs, "HOLDINGS_FILE", str(sandbox))
    yield sandbox

    after = open(real, "rb").read() if os.path.exists(real) else None
    assert before == after, (
        "a test wrote to the REAL holdings.json despite the sandbox redirect — "
        "find the code path that bypasses shared.holdings_store.HOLDINGS_FILE"
    )


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No price fetch in tests. Each test sets its own prices via `prices(...)`."""
    monkeypatch.setattr(lp, "get_cached_prices", lambda symbols=None, path=None: ({}, None))


def prices(monkeypatch, mapping, as_of="2026-09-11T10:00:00"):
    monkeypatch.setattr(
        lp, "get_cached_prices",
        lambda symbols=None, path=None: (dict(mapping), as_of))


def seed(*lots):
    """Write `lots` into the sandboxed store and return them as saved."""
    saved = []
    for l in lots:
        saved = hs.add_lot(saved, l)
    hs.save_lots(saved)
    return hs.load_lots()


def raw_bytes():
    p = hs.HOLDINGS_FILE
    return open(p, "rb").read() if os.path.exists(p) else None


def q(response) -> dict:
    """Query params of a RedirectResponse's Location header, as a plain dict."""
    from urllib.parse import urlparse, parse_qs
    loc = response.headers["location"]
    return {k: v[0] for k, v in parse_qs(urlparse(loc).query).items()}


def render(view) -> str:
    return templates.get_template("portfolio.html").render(request=None, view=view)


def text_of(html: str) -> str:
    import re
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def card_text(html: str, symbol: str) -> str:
    """Plain text of the ONE holding card for `symbol`.

    Selected on the card's data-symbol hook: the headline total tiles carry the same
    CSS classes, so a class-based split silently swallows them and any assertion
    about "what this card shows" becomes meaningless.
    """
    import re
    starts = [m.start() for m in re.finditer(r'<div class="[^"]*" data-lot-id=', html)]
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(html)
        chunk = html[start:end]
        if re.search(r'data-symbol="%s"' % re.escape(symbol), chunk):
            return text_of(chunk)
    raise AssertionError("no card rendered for %r" % symbol)


# The real HTTP path always supplies every form field (FastAPI fills the Form()
# defaults). Calling a handler in-process does not, so these helpers supply them —
# passing a bare Form(...) sentinel through would test a shape the app never sees.
def add(symbol="ITC", qty="1", buy_avg="10", broker="", buy_date="", gtt=""):
    return portfolio_add(symbol=symbol, qty=qty, buy_avg=buy_avg,
                         broker=broker, buy_date=buy_date, gtt=gtt)


def update(lot_id, qty="1", buy_avg="10", broker="", buy_date="", gtt=""):
    return portfolio_update(lot_id=lot_id, qty=qty, buy_avg=buy_avg,
                            broker=broker, buy_date=buy_date, gtt=gtt)


# ---------------------------------------------------------------------------
# 1. ADD
# ---------------------------------------------------------------------------
def test_add_creates_one_lot_with_the_typed_values():
    r = portfolio_add(symbol="recltd", qty="20", buy_avg="350.50",
                      broker="Paytm", buy_date="2026-02-10", gtt="450")
    assert r.status_code == 303

    lots = hs.load_lots()
    assert len(lots) == 1
    lot = lots[0]
    assert lot["symbol"] == "RECLTD"          # normalised, not mangled
    assert lot["qty"] == 20
    assert lot["buy_avg"] == 350.50
    assert lot["broker"] == "Paytm"
    assert lot["buy_date"] == "2026-02-10"
    assert lot["gtt"] == 450.0


def test_add_says_it_worked():
    """A redirect that says nothing is indistinguishable from a dead button."""
    r = add(symbol="ITC", qty="25", buy_avg="405.25", broker="Paytm")
    assert "ITC" in q(r)["ok"]
    assert "err" not in q(r)


def test_add_accepts_what_a_phone_actually_pastes():
    """'₹1,234.00' out of the broker app is a number, not a typo."""
    add(symbol=" naukri ", qty=" 3 ", buy_avg="₹1,234.00", broker="Paytm")
    lot = hs.load_lots()[0]
    assert lot["symbol"] == "NAUKRI"
    assert lot["qty"] == 3
    assert lot["buy_avg"] == 1234.00


def test_num_input_cleans_only_money_decoration():
    assert _num_input("₹1,234.00") == "1234.00"
    assert _num_input("Rs 350.50") == "350.50"
    assert _num_input(" 12 ") == "12"
    assert _num_input("abc") == "abc"      # junk stays junk -> store still rejects it
    assert _num_input(None) == ""


def test_second_lot_of_the_same_stock_is_kept_separate():
    """Same stock at two brokers is two real positions. Merging them would lie about
    where the shares are, and Groww shares cannot be sold from Paytm."""
    add(symbol="ITC", qty="25", buy_avg="405.25", broker="Paytm")
    add(symbol="ITC", qty="10", buy_avg="300.00", broker="Groww")
    lots = hs.load_lots()
    assert len(lots) == 2
    assert {l["broker"] for l in lots} == {"Paytm", "Groww"}
    assert lots[0]["id"] != lots[1]["id"]


# ---------------------------------------------------------------------------
# 2. UPDATE
# ---------------------------------------------------------------------------
def test_update_changes_only_the_intended_fields():
    lots = seed({"symbol": "RECLTD", "qty": 20, "buy_avg": 350.50, "broker": "Paytm",
                 "buy_date": "2026-02-10", "gtt": 450},
                {"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"})
    target, bystander = lots[0], dict(lots[1])

    r = portfolio_update(lot_id=target["id"], qty="17", buy_avg="350.50",
                         broker="Paytm", buy_date="2026-02-10", gtt="450")
    assert r.status_code == 303
    assert "err" not in q(r)

    after = hs.load_lots()
    assert len(after) == 2
    changed = [l for l in after if l["id"] == target["id"]][0]
    assert changed["qty"] == 17                      # the one field asked for
    assert changed["symbol"] == "RECLTD"             # id/symbol untouched
    assert changed["id"] == target["id"]
    assert changed["buy_avg"] == 350.50
    assert changed["buy_date"] == "2026-02-10"
    assert changed["gtt"] == 450.0

    assert [l for l in after if l["id"] == bystander["id"]][0] == bystander


def test_update_of_a_missing_lot_is_refused_and_says_so():
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25})
    before = raw_bytes()
    r = update(lot_id=9999, qty="1", buy_avg="1")
    assert q(r)["err"] == "missing"
    assert raw_bytes() == before


# ---------------------------------------------------------------------------
# 3. DELETE
# ---------------------------------------------------------------------------
def test_delete_removes_exactly_one_lot():
    lots = seed({"symbol": "RECLTD", "qty": 20, "buy_avg": 350.50, "broker": "Paytm"},
                {"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"},
                {"symbol": "ITC", "qty": 10, "buy_avg": 300.00, "broker": "Groww"})
    victim = lots[1]
    survivors = [dict(l) for l in lots if l["id"] != victim["id"]]

    r = portfolio_delete(lot_id=victim["id"])
    assert r.status_code == 303
    assert "ITC" in q(r)["ok"]

    after = hs.load_lots()
    assert len(after) == 2
    assert after == survivors          # the OTHER ITC lot is still there, unchanged


def test_delete_of_a_missing_lot_changes_nothing():
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25})
    before = raw_bytes()
    r = portfolio_delete(lot_id=4242)
    assert q(r)["err"] == "missing"
    assert raw_bytes() == before


def test_delete_confirms_with_enough_detail_to_identify_the_row(monkeypatch):
    """Two lots of the same stock differ only by broker/qty. A bare 'Delete ITC?'
    cannot tell the user which one is about to be destroyed."""
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"},
         {"symbol": "ITC", "qty": 10, "buy_avg": 300.00, "broker": "Groww"})
    prices(monkeypatch, {"ITC": 261.45})
    html = render(_portfolio_view())

    assert "onsubmit=\"return confirm(" in html, "delete must ask before it destroys"
    import re
    msgs = re.findall(r'data-confirm="([^"]*)"', html)
    assert len(msgs) == 2
    joined = " ".join(msgs)
    for token in ("25", "Paytm", "10", "Groww", "405.25", "300.00"):
        assert token in joined, f"confirm text does not identify the lot: {token!r} missing"
    assert all("for good" in m for m in msgs), "must say the delete is permanent"


# ---------------------------------------------------------------------------
# 4. REJECTION — the old silent-failure path
# ---------------------------------------------------------------------------
BAD_ADDS = [
    # (label, kwargs, expected error code)
    ("empty symbol",      dict(symbol="", qty="12", buy_avg="350.50"), "symbol"),
    ("blank symbol",      dict(symbol="   ", qty="12", buy_avg="350.50"), "symbol"),
    ("zero qty",          dict(symbol="ITC", qty="0", buy_avg="350.50"), "qty"),
    ("negative qty",      dict(symbol="ITC", qty="-5", buy_avg="350.50"), "qty"),
    ("fractional qty",    dict(symbol="ITC", qty="12.5", buy_avg="350.50"), "number"),
    ("non-numeric qty",   dict(symbol="ITC", qty="abc", buy_avg="350.50"), "number"),
    ("non-numeric price", dict(symbol="ITC", qty="12", buy_avg="abc"), "number"),
    ("empty price",       dict(symbol="ITC", qty="12", buy_avg=""), "number"),
    ("negative price",    dict(symbol="ITC", qty="12", buy_avg="-1"), "price"),
    ("bad date",          dict(symbol="ITC", qty="12", buy_avg="10", buy_date="21/05/2026"), "date"),
    ("bad gtt",           dict(symbol="ITC", qty="12", buy_avg="10", gtt="soon"), "gtt"),
]


@pytest.mark.parametrize("label,kwargs,code", BAD_ADDS, ids=[b[0] for b in BAD_ADDS])
def test_invalid_add_is_rejected_and_holdings_is_left_untouched(label, kwargs, code):
    seed({"symbol": "RECLTD", "qty": 20, "buy_avg": 350.50, "broker": "Paytm"})
    before = raw_bytes()

    r = portfolio_add(**{"broker": "", "buy_date": "", "gtt": "", **kwargs})

    assert r.status_code == 303
    assert raw_bytes() == before, f"{label}: holdings.json was modified by a REJECTED add"
    assert len(hs.load_lots()) == 1
    assert q(r)["err"] == code, f"{label}: wrong reason code"


@pytest.mark.parametrize("label,kwargs,code", BAD_ADDS, ids=[b[0] for b in BAD_ADDS])
def test_every_rejection_reason_is_a_sentence_the_user_can_act_on(label, kwargs, code):
    assert code in PORTFOLIO_ERRORS
    msg = PORTFOLIO_ERRORS[code]
    assert len(msg) > 25
    # a traceback fragment or a field name is not an instruction
    for jargon in ("Traceback", "ValueError", "buy_avg", "qty must be", "None"):
        assert jargon not in msg, f"{code}: reason reads like a stack trace ({jargon})"


def test_a_rejected_add_gives_the_typed_values_back():
    """Losing everything typed is what made the page feel like it did nothing."""
    r = portfolio_add(symbol="RECLTD", qty="abc", buy_avg="350.50",
                      broker="Paytm", buy_date="2026-02-10", gtt="450")
    p = q(r)
    assert p["err"] == "number"
    assert p["f_symbol"] == "RECLTD"
    assert p["f_qty"] == "abc"
    assert p["f_buy_avg"] == "350.50"
    assert p["f_broker"] == "Paytm"


def test_the_error_and_the_typed_values_are_rendered_back_into_the_form(monkeypatch):
    view = _portfolio_view(err="number", form={"symbol": "RECLTD", "qty": "abc",
                                               "buy_avg": "350.50", "broker": "Paytm"})
    html = render(view)
    assert PORTFOLIO_ERRORS["number"] in text_of(html)
    import re
    add_form = html[html.index('action="/portfolio/add"'):]
    add_form = add_form[:add_form.index("</form>")]
    values = dict(re.findall(r'name="(\w+)"[^>]*?value="([^"]*)"', add_form))
    assert values["symbol"] == "RECLTD"
    assert values["qty"] == "abc"
    assert values["buy_avg"] == "350.50"
    assert values["broker"] == "Paytm"


def test_a_corrupt_store_blocks_the_write_and_explains_itself(monkeypatch):
    """holdings.json present-but-unreadable must never be overwritten (that is how
    a sync once wiped every non-Paytm holding). It also must not 500 the page —
    HoldingsCorruptError is not a ValueError, so the old handlers did not catch it."""
    open(hs.HOLDINGS_FILE, "w", encoding="utf-8").write("<<<<<<< HEAD\nnot json\n")
    before = raw_bytes()

    r = add(symbol="ITC", qty="1", buy_avg="10")

    assert r.status_code == 303
    assert q(r)["err"] == "corrupt"
    assert raw_bytes() == before
    assert "restore" in PORTFOLIO_ERRORS["corrupt"].lower()


# ---------------------------------------------------------------------------
# 5. RULE #30 — an unknown price is UNKNOWN
# ---------------------------------------------------------------------------
def test_an_unpriced_holding_renders_unknown_never_zero(monkeypatch):
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"},
         {"symbol": "DELISTED_DEMO", "qty": 1, "buy_avg": 55.25, "broker": "Paytm"})
    prices(monkeypatch, {"ITC": 261.45})          # DELISTED_DEMO deliberately absent

    view = _portfolio_view()
    row = [r for r in view["lots"] if r["symbol"] == "DELISTED_DEMO"][0]
    assert row["cmp"] == UNKNOWN
    assert row["value"] == UNKNOWN
    assert row["pnl"] == UNKNOWN
    assert row["pnl_pct"] == UNKNOWN
    assert row["cmp_known"] is False

    card = card_text(render(view), "DELISTED_DEMO")
    assert card.count("UNKNOWN") >= 2, card       # today's price AND value
    assert "₹0" not in card.replace(" ", ""), card
    assert "0.00" not in card, card
    # the buy price is a fact and may show; it must not be dressed up as the value
    assert "55.25" in card


def test_an_unpriced_holding_is_excluded_from_the_headline_totals(monkeypatch):
    """The old view set value = invested for an unpriced lot and added it to
    'Current value' — a missing quote silently claimed the holding is worth cost."""
    seed({"symbol": "ITC", "qty": 10, "buy_avg": 100.00, "broker": "Paytm"},
         {"symbol": "DEADCO", "qty": 1, "buy_avg": 55.25, "broker": "Paytm"})
    prices(monkeypatch, {"ITC": 150.00})

    view = _portfolio_view()
    t = view["totals"]
    assert t["value"] == "1,500.00"          # 10 x 150 ONLY. Not 1,555.25.
    assert t["invested"] == "1,055.25"       # money actually put in: all lots
    assert t["invested_priced"] == "1,000.00"
    assert t["pnl"] == "500.00"              # 1500 - 1000, priced basis
    assert view["n_unpriced"] == 1
    assert "DEADCO" in view["unpriced_symbols"]

    body = text_of(render(view))
    assert "not in this total" in body   # the exclusion is stated, not hidden
    assert "DEADCO" in body


def test_priced_counter_compares_like_with_like(monkeypatch):
    """It once read '12/10 priced': priced LOTS over unique SYMBOLS."""
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"},
         {"symbol": "ITC", "qty": 10, "buy_avg": 300.00, "broker": "Groww"},
         {"symbol": "DEADCO", "qty": 1, "buy_avg": 55.25, "broker": "Paytm"})
    prices(monkeypatch, {"ITC": 261.45})

    view = _portfolio_view()
    assert view["n_total"] == 3               # lots, matching n_priced's unit
    assert view["n_priced"] == 2
    assert view["n_priced"] <= view["n_total"]
    assert view["totals"]["n_holdings"] == 2  # unique symbols, labelled separately


def test_no_holdings_at_all_renders_without_dividing_by_zero():
    view = _portfolio_view()
    assert view["lots"] == []
    assert view["totals"]["pnl_pct"] == 0
    body = text_of(render(view))
    assert "No holdings yet" in body


def test_price_timestamp_is_human_readable(monkeypatch):
    seed({"symbol": "ITC", "qty": 1, "buy_avg": 1.0})
    prices(monkeypatch, {"ITC": 2.0}, as_of="2026-09-10T14:30:41")
    view = _portfolio_view()
    assert view["prices_as_of"] == "10-Sep 14:30"      # not the raw ISO string


# ---------------------------------------------------------------------------
# 6. The page's own promises
# ---------------------------------------------------------------------------
def test_page_says_plainly_that_this_file_is_what_everything_is_built_from(monkeypatch):
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"})
    prices(monkeypatch, {"ITC": 261.45})
    body = text_of(render(_portfolio_view()))
    assert "holdings.json" in body
    assert "built on this list" in body


def test_every_holding_shows_symbol_qty_avg_value_and_broker(monkeypatch):
    seed({"symbol": "RECLTD", "qty": 20, "buy_avg": 350.50, "broker": "Groww"})
    prices(monkeypatch, {"RECLTD": 402.15})
    card = card_text(render(_portfolio_view()), "RECLTD")
    assert "RECLTD" in card
    assert "20" in card                        # qty
    assert "350.50" in card                    # avg
    assert "8,043.00" in card                  # 20 x 402.15, current value
    assert "Groww" in card                     # which broker holds it


def test_add_and_edit_controls_are_labelled_not_just_placeholders(monkeypatch):
    """Bare inputs in a row are unreadable to a non-developer; every box needs a label."""
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm"})
    prices(monkeypatch, {"ITC": 261.45})
    html = render(_portfolio_view())
    for label in ("Stock symbol", "How many shares", "Average price per share",
                  "Broker", "Buy date"):
        assert label in html, f"unlabelled field: {label}"


def test_add_form_is_open_not_hidden_behind_a_disclosure(monkeypatch):
    """It used to be collapsed behind '+ Add a holding (lot)', which reads as a heading."""
    prices(monkeypatch, {})
    html = render(_portfolio_view())
    i = html.index('action="/portfolio/add"')
    opening = html.rindex("<details", 0, i)
    tag = html[opening:html.index(">", opening)]
    assert " open" in tag, "the add form must be expanded on arrival"


def test_page_never_offers_to_trade():
    """Rule #57: this system does not trade. Every button here edits a local file."""
    html = render(_portfolio_view())
    lowered = html.lower()
    for word in ("place order", "sell now", "buy now", "execute trade", "place gtt",
                 "broker api", "square off"):
        assert word not in lowered, f"a trading control appeared on /portfolio: {word!r}"
    import re
    for action in re.findall(r'<form[^>]*action="([^"]*)"', html):
        assert action.startswith("/portfolio/"), f"form posts outside the page: {action}"


def test_the_page_and_its_messages_are_in_english(monkeypatch):
    """Everyone who opens the page should be able to read it, in every state it can be in."""
    empty = render(_portfolio_view())
    seed({"symbol": "ITC", "qty": 25, "buy_avg": 405.25, "broker": "Paytm", "buy_date": "2026-02-10", "gtt": 450},
         {"symbol": "DEADCO", "qty": 1, "buy_avg": 55.25})
    prices(monkeypatch, {"ITC": 261.45})
    view = _portfolio_view(err="qty")
    view["rebuild"] = {"running": False, "last": {"ended_at": "2026-09-11", "counts": {"ok": 1, "failed": 1, "skipped": 1}},
                       "failed_ids": ["networth"]}
    filled = render(view)
    view["rebuild"] = {"running": True, "last": None, "failed_ids": []}
    running = render(view)

    for page in (empty, filled, running):
        assert hindi_words(visible_text(page)) == []
    for code, message in PORTFOLIO_ERRORS.items():
        assert hindi_words(message) == [], code


def test_the_time_of_the_last_update_is_easy_to_read():
    from datetime import datetime, timezone
    raw = "2026-09-11T10:27:52+00:00"
    here = datetime(2026, 9, 11, 10, 27, tzinfo=timezone.utc).astimezone()
    assert _local_time(raw) == here.strftime("%d-%b %H:%M")      # the reader's own clock, not UTC
    assert _local_time(None) == ""
    assert _local_time("not a time") == "not a time"


def test_one_share_is_not_called_shares(monkeypatch):
    seed({"symbol": "ITC", "qty": 1, "buy_avg": 100}, {"symbol": "INFY", "qty": 2, "buy_avg": 100})
    prices(monkeypatch, {"ITC": 110, "INFY": 110})
    html = render(_portfolio_view())
    assert "ITC — 1 share @" in html and "INFY — 2 shares @" in html


def test_the_messages_after_a_save_are_in_english():
    messages = [q(add(symbol="ITC", qty="5", buy_avg="100"))["ok"]]
    lot = hs.load_lots()[0]["id"]
    messages.append(q(update(lot, qty="6", buy_avg="100"))["ok"])
    messages.append(q(portfolio_delete(lot))["ok"])
    assert messages == ["ITC added", "Change saved", "ITC deleted"]


# ---------------------------------------------------------------------------
# 7. The rebuild button
# ---------------------------------------------------------------------------
def test_rebuild_button_posts_to_the_pipeline_when_idle():
    """The closed loop: edit holdings -> press this -> plan rebuilds.

    It was a deliberately inert placeholder while the pipeline was still being built;
    this test asserted that inertness. It is now wired, so the assertion is inverted
    rather than deleted -- a button that silently does nothing is worse than no button,
    and that is still exactly what must never regress.
    """
    html = render(_portfolio_view())
    i = html.index('id="rebuild-slot"')
    slot = html[i:html.index("</div>", html.index("</form>", i))]
    assert '<form method="post" action="/portfolio/rebuild"' in slot
    assert "disabled" not in slot, "an idle rebuild button must be pressable"


def test_rebuild_button_is_not_offered_while_a_rebuild_is_already_running():
    """While the pipeline holds its lock, the page reports progress instead of offering
    a second run. rebuild() would refuse a concurrent run anyway ('busy'), but showing a
    live button and then ignoring the press is the silent-failure pattern this whole page
    exists to avoid."""
    view = _portfolio_view()
    view["rebuild"] = {"running": True, "started_at": "2026-09-11T10:16:31+00:00",
                       "last": None, "failed_ids": []}
    html = render(view)
    i = html.index('id="rebuild-slot"')
    slot = html[i:html.index("</div>", i)]
    assert 'action="/portfolio/rebuild"' not in slot
    assert "Updating the other pages" in slot


def test_a_failed_rebuild_step_is_named_not_just_counted():
    """'2 failed' is not something the user can act on; 'goal_timeline, networth' is. And the
    consequence has to be stated: those pages keep their OLD numbers (Rule #30)."""
    view = _portfolio_view()
    view["rebuild"] = {
        "running": False,
        "started_at": None,
        "last": {"ended_at": "2026-09-11T10:27:52+00:00",
                 "counts": {"ok": 34, "failed": 2, "skipped": 0}},
        "failed_ids": ["goal_timeline", "networth"],
    }
    html = render(view)
    i = html.index('id="rebuild-slot"')
    slot = html[i:html.index("</div>", html.index("</form>", i))]
    assert "goal_timeline" in slot and "networth" in slot
    assert "old numbers" in slot, "must say the stale consequence, not just the failure"


def test_the_page_reads_the_outcome_and_the_sticky_values_out_of_the_url():
    """The add/update/delete handlers hand their result back through a PRG redirect;
    this is the other half of that contract. A typo in the `f_` prefix parsing would
    silently drop the typed input again, with every other test still green."""
    from starlette.requests import Request

    scope = {
        "type": "http", "method": "GET", "path": "/portfolio", "root_path": "",
        "headers": [], "query_string": b"err=qty&f_symbol=RECLTD&f_qty=0&f_broker=Groww",
    }
    resp = page_portfolio(Request(scope))
    view = resp.context["view"]

    assert view["error"] == PORTFOLIO_ERRORS["qty"]
    assert view["form"] == {"symbol": "RECLTD", "qty": "0", "broker": "Groww"}
    assert view["ok"] == ""


def test_an_unknown_error_code_in_the_url_shows_no_banner_rather_than_a_raw_code():
    """A hand-edited or stale URL must not paint a scary empty red box."""
    from starlette.requests import Request

    scope = {"type": "http", "method": "GET", "path": "/portfolio", "root_path": "",
             "headers": [], "query_string": b"err=not_a_real_code"}
    view = page_portfolio(Request(scope)).context["view"]
    assert view["error"] == ""
    assert "Not saved" not in text_of(render(view))
