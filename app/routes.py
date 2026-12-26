"""
HTTP routes — HTMX-friendly server-rendered HTML + a small JSON API.

Pages:
  GET  /           → redirect to /cockpit (cron-fresh landing)
  GET  /portfolio  → current portfolio snapshot (from holdings.json via shared.holdings_store)
  GET  /alerts     → Telegram alerts log
  GET  /health     → engine status + last-run timestamps

API:
  GET  /api/signals       → JSON list of signals
  GET  /api/health        → JSON health
  POST /api/run/{job}     → manually trigger an engine (paper only)
"""
from __future__ import annotations
import io
import json
import os
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import DEMO_MODE, TEMPLATES_DIR, ROOT_DIR
from app.db import get_session, Alert
from app.engines import (
    latest_signals, latest_health,
    run_realtime_alerts, run_news_exit,
    run_portfolio_risk, run_walkforward, run_edge_finder, run_mover_scan,
    run_daily_movers, run_profit_assured, run_phased_conviction,
    run_dividend_roadmap, run_dividend_safety,
    run_money_cockpit, run_capital_allocation, run_opportunity_fund, run_cfo,
    run_position, run_dividend_growth, run_goal_velocity, run_market_intelligence,
    run_passive_benchmark, run_goal_timeline,
)
from app.scheduler import list_jobs
from shared.plain_words import shown, shown_counts
from app.security import (
    is_password_set, set_password, verify_password, lockout_seconds_remaining,
    MIN_PASSWORD_LEN, logout_everywhere_now,
)

log = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Rule #23: ALL displayed times in IST. DB datetimes are naive UTC (datetime.utcnow),
# so treat tz-naive values as UTC, then convert to Asia/Kolkata for display.
IST = ZoneInfo("Asia/Kolkata")


def _ist(dt, fmt: str = "%d-%b %H:%M") -> str:
    if not dt:
        return ""
    if getattr(dt, "tzinfo", None) is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime(fmt)


templates.env.filters["ist"] = _ist
templates.env.globals["demo_mode"] = DEMO_MODE
templates.env.filters["shown"] = shown
templates.env.filters["shown_counts"] = shown_counts


# ---------- Auth (Rule #10 + #43) ----------

@router.get("/ping", include_in_schema=False)
def ping():
    """Public liveness check — leaks nothing sensitive (no job/portfolio data)."""
    return {"status": "ok"}


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    """No icon asset — return 204 so browsers stop logging a 404 on every page."""
    return Response(status_code=204)


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_form(request: Request):
    # If already logged in, go home.
    if request.session.get("authed") is True:
        return RedirectResponse(url="/cockpit", status_code=303)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "setup_mode": not is_password_set(),
            "min_len": MIN_PASSWORD_LEN,
            "error": None,
            "lockout": lockout_seconds_remaining(),
        },
    )


@router.post("/login", response_class=HTMLResponse, include_in_schema=False)
def login_submit(
    request: Request,
    password: str = Form(...),
    confirm: str = Form(default=""),
):
    setup_mode = not is_password_set()

    def _render(error: str):
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "setup_mode": not is_password_set(),
                "min_len": MIN_PASSWORD_LEN,
                "error": error,
                "lockout": lockout_seconds_remaining(),
            },
            status_code=200,
        )

    # First run: create the password.
    if setup_mode:
        if password != confirm:
            return _render("Passwords do not match.")
        try:
            set_password(password)
        except ValueError as e:
            return _render(str(e))
        log.info("App password created (first run)")
        # Auto-login after setup.
        request.session["authed"] = True
        request.session["last_seen"] = datetime.now(timezone.utc).timestamp()
        return RedirectResponse(url="/cockpit", status_code=303)

    # Normal login.
    remaining = lockout_seconds_remaining()
    if remaining > 0:
        return _render(f"Too many attempts. Try again in {remaining}s.")

    if verify_password(password):
        request.session["authed"] = True
        request.session["last_seen"] = datetime.now(timezone.utc).timestamp()
        log.info("Login success")
        return RedirectResponse(url="/cockpit", status_code=303)

    log.warning("Login failed")
    return _render("Wrong password.")


@router.get("/logout", include_in_schema=False)
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@router.post("/security/logout-everywhere", include_in_schema=False)
def security_logout_everywhere(request: Request):
    """Kill every session (session_epoch bump — instant, no restart needed) — the
    lost-phone response. Deliberately at THIS path, not /logout-all: that would fall
    inside the /logout entry in _PUBLIC_PREFIXES and become reachable with no session
    at all, i.e. a denial-of-service button anyone on the LAN could hit. This path is
    outside every public prefix, so it requires an active session — the same bar every
    other mutating route already has.

    Relays app.security.logout_everywhere_now()'s message VERBATIM — that function owns
    the exact wording (kills sessions; does NOT change the password; does not stop
    anyone who knows the password from logging back in) precisely so this route can
    never soften it into something that reads as more reassurance than it is.
    """
    result = logout_everywhere_now(request)
    return templates.TemplateResponse(request, "login.html", {
        "setup_mode": not is_password_set(),
        "min_len": MIN_PASSWORD_LEN,
        "error": None,
        "lockout": lockout_seconds_remaining(),
        "notice": result["message"],
    })


# ---------- Pages ----------

@router.get("/", include_in_schema=False)
def root():
    # Land on /cockpit — the unified Money Cockpit + CFO brief (target architecture 7.1).
    # It builds live from canonical sources (network-free), so it is fresh even when the
    # laptop scheduler is off (the cloud cron writes the artifacts it reads).
    return RedirectResponse(url="/cockpit")


@router.get("/cockpit", response_class=HTMLResponse)
def page_cockpit(request: Request):
    """MONEY COCKPIT + CFO brief (target architecture 7.1 + 7.3) — the home page.

    Builds live (write=False, network-free): unified view of net worth + dividend +
    emergency + opportunity + SIP + investable cash, the deterministic CFO brief
    (synthesized from cockpit + allocation + opportunity), this month's capital
    allocation, and the Opportunity-Fund deploy state. The CFO text passes through the
    model-agnostic adapter (default provider 'none' => deterministic; Rule #65/#10/#57).
    Degrades gracefully — a missing piece just renders empty."""
    cockpit = cfo = advice = allocation = fund = None
    try:
        from engines.cockpit import money_cockpit as mc
        from engines.allocation import capital_allocation as ca
        from engines.allocation import opportunity_fund as of
        from engines.advisor import cfo_core as cc
        from engines.advisor import cfo_adapter as cad
        from engines.advisor import cfo_questions as cq
        cockpit = mc.build(write=False)
        allocation = ca.build(write=False)
        fund = of.build(write=False)
        advisor = {}
        try:
            from engines.analysis import system_advisor as sa
            advisor = sa.build(write=False)
        except Exception:
            pass
        cfo = cc.build_cfo(cockpit, allocation, fund, advisor)
        # The 10-question answer sheet, each answer naming its source file.
        cfo["questions"] = cq.answer_questions(
            cc._load_reports(), {**cfo["cfo_state"], "top_focus": cfo["top_focus"]})
        advice = cad.advise(cfo["cfo_state"], cc.deterministic_text(cfo))
    except Exception as e:
        log.exception("cockpit build failed")
        if cockpit is None:
            cockpit = {"error": f"cockpit build failed: {e}"}

    # Market Intelligence awareness panel: prefer the cron-built artifact (fast); if absent,
    # do a NETWORK-FREE build (skip news/flow fetch) so the page never blocks. Rule #65/#57.
    intel = None
    try:
        import json as _json
        from shared.paths import output_path as _op
        _p = str(_op("market_intelligence.json", "reports"))
        with open(_p, encoding="utf-8") as _f:
            intel = _json.load(_f)
    except Exception:
        try:
            from engines.intelligence import market_intelligence as _mi
            intel = _mi.build(write=False, news_by_symbol={}, flow={})
        except Exception:
            log.exception("market intelligence panel build failed")

    # Holdings staleness guard (Rule #66 safety) — cheap, no network.
    stale = None
    try:
        from shared import holdings_store as _hs
        stale = _hs.staleness()
    except Exception:
        log.exception("staleness check failed")

    # Passive benchmark (decision-quality measurement) — read the cron artifact (no network here).
    benchmark = None
    try:
        import json as _json
        from shared.paths import output_path as _op
        with open(str(_op("benchmark.json", "reports")), encoding="utf-8") as _f:
            benchmark = _json.load(_f)
    except Exception:
        benchmark = None

    return templates.TemplateResponse(request, "cockpit.html",
                                      {"cockpit": cockpit, "cfo": cfo, "advice": advice,
                                       "allocation": allocation, "fund": fund, "intel": intel,
                                       "stale": stale, "benchmark": benchmark})


def _money(x):
    """Indian lakh-grouped number string (1,23,456.00) per Rule #23; pass non-numbers through."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return x if x not in (None, "") else "—"
    neg = x < 0
    intp = int(abs(x))
    frac = f"{abs(x) - intp:.2f}"[2:]
    s = str(intp)
    if len(s) > 3:  # last 3 digits, then group the rest in pairs (Indian system)
        s = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", s[:-3]) + "," + s[-3:]
    return ("-" if neg else "") + s + "." + frac


# ---------------------------------------------------------------- portfolio page
# This page is the ONE place where holdings are edited, and holdings.json is
# the single source of truth every other number in the system is built from
# (Rule #66). Two rules shape the code below:
#
#   Rule #30 — an unknown price is UNKNOWN. It is never 0, and it is never quietly
#   replaced by the cost price. The old version set `value = invested` for an
#   unpriced lot and added that into the headline "Current value", so a stale or
#   missing quote silently claimed "this holding is worth exactly what I paid".
#
#   Forgiving input — the user may not be a developer and may type on a phone, often
#   pasting straight out of the broker app ("Rs 1,234.00"). The HTTP layer cleans
#   that up; the store's validation stays strict. A rejected value comes back with a
#   plain-English reason AND the typed values — never a silent redirect that looks
#   like the button is broken.

UNKNOWN = "UNKNOWN"

# Plain-English reasons, keyed by a short code carried in the redirect URL. Codes
# (not free text) travel in the URL so nothing user-supplied is ever echoed back as
# a message, and so tests can assert on a stable key.
PORTFOLIO_ERRORS = {
    "symbol":  "The stock symbol is empty. Type one, for example RECLTD, ITC or COALINDIA.",
    "number":  "Use numbers only for the shares and the price. Shares must be a whole number "
               "(20, not 20.5), and a price looks like 350.50.",
    "qty":     "You need at least 1 share. Zero and negative numbers do not work.",
    "price":   "The buy price cannot be negative. For free or bonus shares, type 0.",
    "date":    "Write the buy date as year-month-day, like 2026-05-21, or leave it empty.",
    "gtt":     "Use only a number for the GTT, for example 450, or leave it empty.",
    "missing": "This holding is not in the list. It may be deleted already, so reload the page.",
    "corrupt": "holdings.json cannot be read, so nothing was saved, to keep your data safe. "
               "Restore the file first. No change can be saved until then.",
    "other":   "This entry was not saved. What you typed is still in the form, so correct it "
               "and save again.",
}


def _portfolio_err_code(exc) -> str:
    """Map a holdings_store ValueError onto one of PORTFOLIO_ERRORS' codes."""
    m = str(exc).lower()
    if "symbol required" in m:
        return "symbol"
    if "must be an integer" in m:
        return "number"
    if "positive integer" in m:
        return "qty"
    if "buy_avg must be" in m:
        return "price"
    if "buy_date" in m:
        return "date"
    if "gtt" in m:
        return "gtt"
    if "not found" in m:
        return "missing"
    return "other"


def _num_input(s):
    """Clean ONE number the owner typed or pasted: 'Rs 1,234.00' -> '1234.00'.

    Strips only currency marks, separators and spaces. Junk stays junk, so the
    store still rejects it — this makes a paste from the broker app work, it does
    NOT make validation lenient.
    """
    t = str(s or "").strip()
    # the last two entries are a plain space and a NON-BREAKING space (U+00A0) —
    # broker apps and web pages both copy the latter, and it is invisible in the field.
    for junk in ("₹", "Rs.", "RS.", "rs.", "Rs", "RS", "rs", ",", " ", " "):
        t = t.replace(junk, "")
    return t


def _portfolio_as_of(raw):
    """'2026-09-10T14:30:41' -> '10-Sep 14:30' (a raw ISO string is hard to read)."""
    if not raw:
        return ""
    try:
        return datetime.strptime(str(raw)[:19], "%Y-%m-%dT%H:%M:%S").strftime("%d-%b %H:%M")
    except (TypeError, ValueError):
        return str(raw)


def _local_time(raw) -> str:
    """'2026-09-11T10:27:52+00:00' -> '11-Sep 15:57' on a computer set to Indian time."""
    try:
        return datetime.fromisoformat(str(raw)).astimezone().strftime("%d-%b %H:%M")
    except ValueError:
        return str(raw or "")


def _rebuild_state() -> dict:
    """What the page shows about the LAST/CURRENT plan rebuild. Reads only.

    `running` comes from the orchestrator's own lock file, so a rebuild started ANYWHERE
    (this button, the CLI, the cron) shows up here - not only the ones this process
    started. The page must never block on a rebuild, so nothing here waits.
    """
    from engines.orchestration import rebuild_after_edit as rb

    try:
        lock = rb.read_lock()
    except Exception:
        lock = None
    try:
        with io.open(os.path.join(ROOT_DIR, rb.ARTIFACT_REL), encoding="utf-8") as fh:
            last = json.load(fh)
    except Exception:
        last = None

    failed = []
    if isinstance(last, dict):
        failed = [st.get("id") for st in (last.get("steps") or [])
                  if isinstance(st, dict) and st.get("status") == "failed"]
    return {
        "running": bool(lock),
        "started_at": (lock or {}).get("started_at"),
        "last": last,
        "last_at": _local_time(last.get("ended_at") or last.get("started_at")) if isinstance(last, dict) else "",
        "failed_ids": failed,
    }


def _portfolio_view(ok: str = "", err: str = "", form: dict = None):
    """Build the editable portfolio view from the holdings store + cached prices.

    Lots are the source of truth (holdings.json); CMP comes from the price cache
    (refreshed on demand) so the page renders instantly and prices are honestly
    timestamped. Value/P&L are computed at render — never stored stale.

    An unpriced lot carries value/pnl as None and is EXCLUDED from the headline
    totals, which are therefore labelled as covering the priced holdings only
    (Rule #30 — a number we do not have is not a number we may invent).
    """
    from shared import holdings_store as hs
    from shared import live_prices as lp

    lots = hs.load_lots()
    symbols = sorted({l["symbol"] for l in lots if l.get("symbol")})
    prices, as_of = lp.get_cached_prices(symbols)

    rows, t_inv, t_val, t_inv_priced, n_priced = [], 0.0, 0.0, 0.0, 0
    unpriced = []
    for l in lots:
        sym = l["symbol"]
        qty = l.get("qty", 0)
        avg = l.get("buy_avg", 0)
        cmp = prices.get(sym)
        invested = qty * avg
        t_inv += invested
        if cmp is not None:
            n_priced += 1
            value = qty * cmp
            pnl = value - invested
            pnl_pct = (cmp / avg - 1) * 100 if avg else 0
            t_val += value
            t_inv_priced += invested
        else:
            # Rule #30: no price -> no value and no P&L. NOT cost, NOT zero.
            value = pnl = pnl_pct = None
            unpriced.append(sym)
        rows.append({
            "id": l["id"], "symbol": sym, "broker": l.get("broker") or "Unknown",
            "qty": qty, "buy_avg": _money(avg), "buy_avg_raw": avg,
            "buy_date": l.get("buy_date") or "",
            "gtt": l.get("gtt"),
            "cmp": _money(cmp) if cmp is not None else UNKNOWN,
            "cmp_known": cmp is not None,
            "invested": _money(invested),
            "value": _money(value) if value is not None else UNKNOWN,
            # sort key ONLY — an unpriced lot sorts on what it cost, the only size we
            # honestly know about it. It is never rendered as that lot's value.
            "value_num": value if value is not None else invested,
            "pnl": _money(pnl) if pnl is not None else UNKNOWN,
            "pnl_pct": (round(pnl_pct, 2) if pnl_pct is not None else UNKNOWN),
            "pnl_positive": bool(pnl is not None and pnl > 0),
            "pnl_negative": bool(pnl is not None and pnl < 0),
        })
    rows.sort(key=lambda x: x["value_num"], reverse=True)
    t_pnl = t_val - t_inv_priced
    return {
        "rebuild": _rebuild_state(),
        "lots": rows,
        "totals": {
            "invested": _money(t_inv),
            "invested_priced": _money(t_inv_priced),
            "value": _money(t_val),
            "pnl": _money(t_pnl),
            "pnl_pct": round((t_val / t_inv_priced - 1) * 100, 2) if t_inv_priced else 0,
            "pnl_positive": t_pnl >= 0,
            "n_lots": len(rows), "n_holdings": len(symbols),
        },
        "prices_as_of": _portfolio_as_of(as_of),
        # priced/total are BOTH counted in lots. They used to be lots-over-symbols,
        # which rendered the nonsense "12/10 priced" on a 12-lot portfolio.
        "n_priced": n_priced, "n_total": len(rows),
        "n_unpriced": len(unpriced),
        "unpriced_symbols": ", ".join(sorted(set(unpriced))),
        "ok": ok,
        "error": PORTFOLIO_ERRORS.get(err, "") if err else "",
        "form": form or {},
    }


def _portfolio_redirect(ok: str = "", err: str = "", form: dict = None):
    """PRG redirect back to /portfolio, carrying the outcome + the typed values.

    On rejection the typed values ride along so the form comes back filled in.
    Throwing the input away and showing nothing would make this page feel broken.
    """
    q = {}
    if ok:
        q["ok"] = ok
    if err:
        q["err"] = err
        for k, v in (form or {}).items():
            if str(v or "").strip():
                q["f_" + k] = str(v)[:40]
    url = "/portfolio" + ("?" + urlencode(q) if q else "")
    return RedirectResponse(url=url, status_code=303)


@router.get("/portfolio", response_class=HTMLResponse)
def page_portfolio(request: Request):
    qp = request.query_params
    form = {k[2:]: qp[k] for k in qp if k.startswith("f_")}
    view = _portfolio_view(ok=qp.get("ok", ""), err=qp.get("err", ""), form=form)
    return templates.TemplateResponse(request, "portfolio.html", {"view": view})


@router.post("/portfolio/add", include_in_schema=False)
def portfolio_add(symbol: str = Form(...), qty: str = Form(...), buy_avg: str = Form(...),
                  broker: str = Form(default=""), buy_date: str = Form(default=""),
                  gtt: str = Form(default="")):
    from shared import holdings_store as hs
    typed = {"symbol": symbol, "qty": qty, "buy_avg": buy_avg,
             "broker": broker, "buy_date": buy_date, "gtt": gtt}
    lot = {**typed, "qty": _num_input(qty), "buy_avg": _num_input(buy_avg),
           "gtt": _num_input(gtt)}
    try:
        hs.save_lots(hs.add_lot(hs.load_lots(), lot))
    except hs.HoldingsCorruptError as e:
        log.error("portfolio add blocked (corrupt store): %s", e)
        return _portfolio_redirect(err="corrupt", form=typed)
    except ValueError as e:
        log.warning("portfolio add rejected: %s", e)
        return _portfolio_redirect(err=_portfolio_err_code(e), form=typed)
    return _portfolio_redirect(ok="%s added" % hs.normalize_symbol(symbol))


@router.post("/portfolio/update/{lot_id}", include_in_schema=False)
def portfolio_update(lot_id: int, qty: str = Form(...), buy_avg: str = Form(...),
                     broker: str = Form(default=""), buy_date: str = Form(default=""),
                     gtt: str = Form(default="")):
    from shared import holdings_store as hs
    typed = {"qty": qty, "buy_avg": buy_avg, "broker": broker,
             "buy_date": buy_date, "gtt": gtt}
    fields = {**typed, "qty": _num_input(qty), "buy_avg": _num_input(buy_avg),
              "gtt": _num_input(gtt)}
    try:
        hs.save_lots(hs.update_lot(hs.load_lots(), lot_id, fields))
    except hs.HoldingsCorruptError as e:
        log.error("portfolio update blocked (corrupt store): %s", e)
        return _portfolio_redirect(err="corrupt", form=typed)
    except ValueError as e:
        log.warning("portfolio update rejected: %s", e)
        return _portfolio_redirect(err=_portfolio_err_code(e), form=typed)
    return _portfolio_redirect(ok="Change saved")


@router.post("/portfolio/delete/{lot_id}", include_in_schema=False)
def portfolio_delete(lot_id: int):
    from shared import holdings_store as hs
    try:
        lots = hs.load_lots()
        gone = next((l for l in lots if str(l.get("id")) == str(lot_id)), None)
        hs.save_lots(hs.delete_lot(lots, lot_id))
    except hs.HoldingsCorruptError as e:
        log.error("portfolio delete blocked (corrupt store): %s", e)
        return _portfolio_redirect(err="corrupt")
    except ValueError as e:
        log.warning("portfolio delete rejected: %s", e)
        return _portfolio_redirect(err=_portfolio_err_code(e))
    return _portfolio_redirect(ok="%s deleted" % ((gone or {}).get("symbol") or "Holding"))


@router.post("/portfolio/rebuild", include_in_schema=False)
def portfolio_rebuild():
    """Re-run every holdings-dependent engine after an edit, in the BACKGROUND.

    A full rebuild is ~36 engine steps and takes minutes, so it cannot run inside the
    request: the browser would hang, time out mid-way, and leave artifacts half-written
    with nothing on screen to say so. This thread is fire-and-forget; progress is read
    back from the orchestrator's lock file and outputs/reports/last_rebuild.json.

    Double submission needs no check here - rebuild() takes its own lock and reports
    'busy' rather than starting a second interleaved run.
    """
    import threading

    from engines.orchestration import rebuild_after_edit as rb

    def _run():
        try:
            rb.rebuild(reason="portfolio edit")
        except Exception:  # pragma: no cover - the artifact records real step failures
            log.exception("background rebuild crashed")

    threading.Thread(target=_run, name="portfolio-rebuild", daemon=True).start()
    return _portfolio_redirect(ok="Updating the other pages. The status is below.")


@router.post("/portfolio/refresh-prices", include_in_schema=False)
def portfolio_refresh_prices():
    from shared import holdings_store as hs
    from shared import live_prices as lp
    symbols = sorted({l["symbol"] for l in hs.load_lots() if l.get("symbol")})
    lp.refresh_prices(symbols)
    return RedirectResponse(url="/portfolio", status_code=303)


@router.get("/alerts", response_class=HTMLResponse)
def page_alerts(request: Request, db: Session = Depends(get_session)):
    alerts = db.query(Alert).order_by(Alert.created_at.desc()).limit(50).all()
    return templates.TemplateResponse(request, "alerts.html", {"alerts": alerts},
    )


def _mark_stale(data, *, date_key="generated", max_age_days=1):
    """Stamp data['is_stale'] / ['stale_age_days'] / ['stale_generated'] from an
    artifact's embedded date, mirroring the buzz/calendar guard. High-stakes pages
    (conviction, opportunities, goal, risk) must WARN when the cron hasn't refreshed
    instead of presenting stale analysis as today's (Rule #1/#66 spirit). Robust to
    'YYYY-MM-DD HH:MM IST' and ISO 'YYYY-MM-DDTHH:MM:SS' shapes."""
    if not isinstance(data, dict):
        return data
    raw = data.get(date_key)
    try:
        s = str(raw).replace("IST", "").replace("Z", "").strip()
        gen = datetime.fromisoformat(s[:19] if "T" in s else s[:16])
        age = (datetime.now(timezone.utc).replace(tzinfo=None) - gen).days
        data["is_stale"] = age > max_age_days
        data["stale_age_days"] = age
        data["stale_generated"] = raw
    except Exception:
        data["is_stale"] = False
        data["stale_age_days"] = None
    return data


@router.get("/conviction", response_class=HTMLResponse)
def page_conviction(request: Request):
    """The 12-phase conviction funnel view (reads the engine's JSON output)."""
    data = None
    p = ROOT_DIR / "outputs" / "signals" / "phased_conviction.json"
    if p.exists():
        try:
            data = _mark_stale(json.loads(p.read_text(encoding="utf-8")), date_key="generated", max_age_days=1)
        except Exception:
            data = {"error": "Failed to parse phased_conviction.json"}
    return templates.TemplateResponse(request, "conviction.html", {"data": data},
    )


@router.get("/opportunities", response_class=HTMLResponse)
def page_opportunities(request: Request):
    """Deep-value screen: stocks far below their 52-week high and near or below the 200-day
    average. The dip idea behind it was tested and FALSIFIED (a matched random entry beats
    it; see docs/DIP_HOLD_GENERALIZATION.md), so the page lists facts and gives no advice.
    Reads the deep_value_alert engine's JSON."""
    data = None
    p = ROOT_DIR / "outputs" / "signals" / "deep_value_alert.json"
    if p.exists():
        try:
            data = _mark_stale(json.loads(p.read_text(encoding="utf-8")), date_key="generated", max_age_days=1)
        except Exception:
            data = {"error": "Failed to parse deep_value_alert.json"}
    return templates.TemplateResponse(request, "opportunities.html", {"data": data},
    )


@router.get("/verify/{symbol}", response_class=HTMLResponse)
def page_verify(request: Request, symbol: str):
    """On-demand MULTI-SOURCE deep-verify for ONE pick — the tier-2 handoff from
    /opportunities (the daily list is a cheap single-source SCREEN). Cross-checks price
    (yfinance vs NSE EOD), scans news (catastrophic + sector-headwind), pulls fundamentals
    as CLAIMs, runs the split discontinuity test, and lists downside markers (Rule #66/#65).
    Slow (live network) by design — runs only when the user explicitly opens it.

    SECURITY: `symbol` ends up in a path join. Unvalidated,
    GET /verify/..\\..\\..\\..\\holdings returns 200 and OVERWRITES holdings.json. A
    backslash is not a URL separator but IS a Windows one, so testing only the
    forward-slash forms (which 404) misses it. It is a GET, so SameSite=Lax does not
    help: one clicked link while logged in is enough. Whitelist the symbol shape before
    it can reach any filesystem path."""
    if not re.fullmatch(r"[A-Za-z0-9&.\-]{1,20}", symbol or ""):
        raise HTTPException(status_code=404)
    try:
        from engines.prediction.deep_verify import deep_verify
        data = deep_verify(symbol)
    except Exception as e:
        data = {"error": f"deep-verify failed: {e}", "symbol": (symbol or "").upper()}
    return templates.TemplateResponse(request, "verify.html", {"data": data})


@router.get("/strategy", response_class=HTMLResponse)
def page_strategy(request: Request):
    """Strategy lab — a MEASURED OOS scorecard per strategy
    (VALIDATED / UNPROVEN / WEAK / FAILED / NET-NEGATIVE), reading our walk-forward +
    live-paper artifacts. The honest answer to paid algo platforms: same analysis, free,
    and truthful about what fails. No auto-execution (Rule #57) — informs, never trades."""
    from shared import strategy_lab as sl
    return templates.TemplateResponse(request, "strategy.html", {"data": sl.build_scorecard()})


@router.get("/income", response_class=HTMLResponse)
def page_income(request: Request):
    """The honest #1 lever: how each income level + the SIP it supports
    changes years-to-Rs25k/mo. Pure cashflow/compounding, no market prediction (Rule #65).
    Now uses the REAL consolidated net worth (equity+MF+US) as the starting corpus, not a
    hardcoded default — so years-to-goal reflects the whole balance sheet."""
    from engines.strategy import income_lever_engine as il
    from shared import income_store as ins
    try:
        from shared import networth as nw
        p0 = nw.total_networth() or il.P0
    except Exception:
        p0 = il.P0
    store = ins.load()
    cur_income = ins.latest_income(store) or 10000.0
    data = il.build(write=False, p0=p0)
    x = {
        "current_income": cur_income,
        "income_trend": ins.income_trend(store),
        "sip_plan": ins.get_sip(store),
        "marginal": il.marginal_sensitivity(cur_income, p0=p0),
        "milestones": il.milestone_ladder(cur_income, p0=p0),
        "p0": round(p0),
    }
    return templates.TemplateResponse(request, "income.html", {"data": data, "x": x})


@router.post("/income/log", include_in_schema=False)
def income_log(month: str = Form(default=""), salary: str = Form(...),
               freelance: str = Form(default="0"), note: str = Form(default="")):
    """Log a month's actual income (the #1 lever, now tracked)."""
    from shared import income_store as ins
    try:
        ins.save(ins.add_income(ins.load(), {"month": month, "salary": salary,
                                             "freelance": freelance, "note": note}))
    except ValueError as e:
        log.warning("income log rejected: %s", e)
    return RedirectResponse(url="/income", status_code=303)


@router.post("/income/sip", include_in_schema=False)
def income_sip(amount: str = Form(...), stepup_pct: str = Form(default="0")):
    """Set the actual SIP amount + annual step-up % (feeds the years-to-goal math)."""
    from shared import income_store as ins
    try:
        ins.save(ins.set_sip(ins.load(), amount, stepup_pct))
    except ValueError as e:
        log.warning("income sip rejected: %s", e)
    return RedirectResponse(url="/income", status_code=303)


@router.get("/networth", response_class=HTMLResponse)
def page_networth(request: Request):
    """Consolidated net worth across ALL assets — equity + mutual funds + US — so the
    whole corpus is finally visible (MFs were ~half the wealth and invisible before).
    MF NAVs are live from the free AMFI feed; equity from the live price cache."""
    from shared import networth as nw
    return templates.TemplateResponse(request, "networth.html", {"data": nw.build(write=False)})


@router.get("/overlap", response_class=HTMLResponse)
def page_overlap(request: Request):
    """Look-through overlap: is the fund sleeve + direct-equity book actually diversified,
    or one bet wearing several hats? Reads engines/analysis/lookthrough_overlap.json (a
    monthly engine) — never recomputed here (Rule #67).

    Two different trust levels are on this page and must never be visually merged: REAL
    findings (same-SEBI-category fund concentration, an index fund's exact overlap with
    the direct book, official NSE tier membership) come from the artifact's real/`is_proxy:
    false` blocks; the fund-pair correlation is a PROXY (NAV return correlation, not a
    holdings measurement) and is rendered in its own separately-boxed section using the
    artifact's own `proxy_label` verbatim — never re-worded here.
    """
    import json as _json
    from shared.paths import output_path
    from shared import engine_registry
    data = None
    try:
        with open(output_path("lookthrough_overlap.json", "reports"), encoding="utf-8") as f:
            data = _json.load(f)
    except Exception:
        data = None
    if data:
        _entry = next((e for e in engine_registry.all_engines()
                       if e["id"] == "lookthrough_overlap"), None)
        data = _mark_stale(data, date_key="generated",
                           max_age_days=(_entry or {}).get("warn_days", 50))
    return templates.TemplateResponse(request, "overlap.html", {"data": data})


@router.get("/funds", response_class=HTMLResponse)
def page_funds(request: Request):
    """Mutual funds + the Direct-vs-Regular expense-leak check — the cleanest honest
    Rs-saver (a Regular plan quietly costs ~1%/yr = lakhs over 20yr). Mark each fund's
    plan; Regular/Unknown funds show the switch-to-Direct saving. No prediction (Rule #65).

    Also renders the weekly MF rot/divergence monitor (engines/strategy/mf_rot_monitor.py)
    — monitoring only, no recommendation, no claim any fund will outperform."""
    from engines.strategy import mf_leak, mf_rot_monitor
    from shared import engine_registry
    # rot monitor is READ from its weekly artifact, never rebuilt here — build() does an
    # AMFI feed read plus one mfapi call per uncached peer (~70), which has no business
    # running inside a page render.
    #
    # STALENESS GUARD: a bare `generated` date does not show that the report is old.
    # This is a WEEKLY engine (registry: mf_rot_monitor, warn_days 16), so the threshold is
    # read from the registry rather than hardcoded here.
    rot = mf_rot_monitor.load_report()
    if rot:
        _entry = next((e for e in engine_registry.all_engines()
                       if e["id"] == "mf_rot_monitor"), None)
        rot = _mark_stale(rot, date_key="generated",
                          max_age_days=(_entry or {}).get("warn_days", 16))
    return templates.TemplateResponse(request, "funds.html",
                                      {"data": mf_leak.build(write=False), "rot": rot})


@router.post("/funds/plan/{mf_id}", include_in_schema=False)
def funds_set_plan(mf_id: int, plan: str = Form(...)):
    """Mark a fund Direct/Regular/Unknown so the leak check is accurate (Rule #66: user confirms)."""
    from shared import assets_store as a
    try:
        a.save(a.update_mf(a.load(), mf_id, {"plan": plan}))
    except ValueError as e:
        log.warning("funds set_plan rejected: %s", e)
    return RedirectResponse(url="/funds", status_code=303)


@router.get("/dividends", response_class=HTMLResponse)
def page_dividends(request: Request):
    """Dividend-RECEIVED ledger — the LITERAL goal metric (Rs25k/MONTH received). Logs
    actual cash credited, shows FY total + trailing-12m realised run-rate + % of goal.
    Measures cash already in hand — no estimate, no prediction (Rule #65)."""
    from shared import dividend_ledger as dl
    store = dl.load()
    return templates.TemplateResponse(request, "dividends.html",
                                      {"store": store, "summary": dl.summary(store)})


@router.post("/dividends/add", include_in_schema=False)
def dividends_add(symbol: str = Form(...), rs_received: str = Form(...),
                  pay_date: str = Form(default=""), note: str = Form(default="")):
    from shared import dividend_ledger as dl
    try:
        dl.save(dl.add_entry(dl.load(), {"symbol": symbol, "rs_received": rs_received,
                                         "pay_date": pay_date, "note": note}))
    except ValueError as e:
        log.warning("dividend add rejected: %s", e)
    return RedirectResponse(url="/dividends", status_code=303)


@router.post("/dividends/delete/{eid}", include_in_schema=False)
def dividends_delete(eid: int):
    from shared import dividend_ledger as dl
    try:
        dl.save(dl.delete_entry(dl.load(), eid))
    except ValueError as e:
        log.warning("dividend delete rejected: %s", e)
    return RedirectResponse(url="/dividends", status_code=303)


@router.get("/lessons", response_class=HTMLResponse)
def page_lessons(request: Request):
    """DIP vs VALUE-TRAP lens over the holdings.
    Not every falling stock is a dip — if EARNINGS are falling it's a trap.
    Diagnostic only, no prediction (Rule #65)."""
    import json as _json
    from shared.paths import output_path
    data = quality = None
    try:
        with open(output_path("drawdown_lens.json", "reports"), encoding="utf-8") as f:
            data = _json.load(f)
    except Exception:
        data = None
    try:
        with open(output_path("earnings_quality.json", "reports"), encoding="utf-8") as f:
            quality = _json.load(f)
    except Exception:
        quality = None
    return templates.TemplateResponse(request, "lessons.html", {"data": data, "quality": quality})


@router.get("/advisor", response_class=HTMLResponse)
def page_advisor(request: Request):
    """Self-suggesting System Advisor — a daily, deterministic 'what to do / improve next'
    list from live system state (stale edge, holdings to review, ex-dates, opportunities,
    the income lever, the real-money gate). Suggestions, not predictions (Rule #65)."""
    from engines.analysis import system_advisor as sa
    # Decision journal (Rule #25) — the durable log of recommendations made, surfaced so it is
    # actually reviewed. Read-only; degrades to None.
    journal = None
    jp = ROOT_DIR / "outputs" / "reports" / "decision_journal.json"
    if jp.exists():
        try:
            journal = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            journal = None
    return templates.TemplateResponse(request, "advisor.html",
                                      {"data": sa.build(write=False), "journal": journal})


@router.get("/selfcheck", response_class=HTMLResponse)
def page_selfcheck(request: Request):
    """System self-verification — 'har cheez par nazar': every engine wired? every artifact
    fresh? edge + gate healthy? Machine-counted capability ledger (no hype). Facts only.
    (Distinct from /health, which is the scheduler job/run monitor.)"""
    from engines.analysis import system_health as sh
    return templates.TemplateResponse(request, "selfcheck.html", {"data": sh.build(write=False)})


@router.get("/goal", response_class=HTMLResponse)
def page_goal(request: Request):
    """Dividend-FIRE goal progress (reads the now-honest dividend_roadmap.json) PLUS the
    dividend-GROWTH trajectory (dividend_growth.json: YoC progression + per-stock CAGR) and
    GOAL VELOCITY (dividend_goal_velocity.json: honest years-to-goal at the current blended pace).
    All cron-written artifacts (dividend_growth fetches yfinance, so it is NOT built live here)."""
    def _read(name, date_key):
        p = ROOT_DIR / "outputs" / "reports" / name
        if not p.exists():
            return None
        try:
            return _mark_stale(json.loads(p.read_text(encoding="utf-8")), date_key=date_key, max_age_days=3)
        except Exception:
            return {"error": f"Failed to parse {name}"}
    data = _read("dividend_roadmap.json", "timestamp")
    growth = _read("dividend_growth.json", "generated")
    velocity = _read("dividend_goal_velocity.json", "generated")
    fire = _read("fire_projection.json", "generated")
    timeline = _read("goal_timeline.json", "generated")
    # Rule #66 independent dividend verifier (cross-checks the roadmap headline number). Read raw
    # (its stamp lives in _meta.last_verified, not a top-level date key). Degrades to None.
    verification = None
    vp = ROOT_DIR / "outputs" / "reports" / "holdings_dividend_verification.json"
    if vp.exists():
        try:
            verification = json.loads(vp.read_text(encoding="utf-8"))
        except Exception:
            verification = None
    return templates.TemplateResponse(request, "goal.html",
                                      {"data": data, "growth": growth, "velocity": velocity,
                                       "fire": fire, "timeline": timeline, "verification": verification})


@router.get("/risk", response_class=HTMLResponse)
def page_risk(request: Request):
    """Portfolio-level risk + concentration (portfolio_risk.json) PLUS per-holding
    dividend SAFETY + CUT RADAR (dividend_safety.json) — dividend-cut risk IS capital-
    preservation risk for a dividend-FIRE investor, so it lives next to concentration."""
    data = None
    p = ROOT_DIR / "outputs" / "reports" / "portfolio_risk.json"
    if p.exists():
        try:
            data = _mark_stale(json.loads(p.read_text(encoding="utf-8")), date_key="timestamp", max_age_days=2)
        except Exception:
            data = {"error": "Failed to parse portfolio_risk.json"}
    safety = None
    sp = ROOT_DIR / "outputs" / "reports" / "dividend_safety.json"
    if sp.exists():
        try:
            safety = _mark_stale(json.loads(sp.read_text(encoding="utf-8")), date_key="generated", max_age_days=2)
        except Exception:
            safety = {"error": "Failed to parse dividend_safety.json"}
    # POSITION ENGINE: one rule-check result per holding (built live, network-free). The
    # template shows the codes in plain words. Degrades to None on any error.
    positions = None
    try:
        from engines.position import position_engine as pe
        positions = pe.build(write=False)
    except Exception:
        log.exception("position_engine build failed")
    return templates.TemplateResponse(request, "risk.html",
                                      {"data": data, "safety": safety, "positions": positions})


@router.get("/tranches", response_class=HTMLResponse)
def page_tranches(request: Request):
    """Deep-value fund tranche ledger — each leg logged, running average + remaining
    reserve. Discipline view: deploy in legs (average DOWN), never all at once."""
    from shared import tranche_store as tr
    items = tr.load_tranches()
    return templates.TemplateResponse(request, "tranches.html",
                                      {"items": items, "summary": tr.summary(items, tr.get_fund())})


@router.post("/tranches/add", include_in_schema=False)
def tranches_add(symbol: str = Form(...), qty: str = Form(...), price: str = Form(...),
                 date: str = Form(default=""), note: str = Form(default="")):
    from shared import tranche_store as tr
    try:
        tr.save(tr.add_tranche(tr.load_tranches(),
                               {"symbol": symbol, "qty": qty, "price": price,
                                "date": date, "note": note}), tr.get_fund())
    except ValueError as e:
        log.warning("tranche add rejected: %s", e)
    return RedirectResponse(url="/tranches", status_code=303)


@router.post("/tranches/delete/{tid}", include_in_schema=False)
def tranches_delete(tid: int):
    from shared import tranche_store as tr
    try:
        tr.save(tr.delete_tranche(tr.load_tranches(), tid), tr.get_fund())
    except ValueError as e:
        log.warning("tranche delete rejected: %s", e)
    return RedirectResponse(url="/tranches", status_code=303)


@router.get("/watchlist", response_class=HTMLResponse)
def page_watchlist(request: Request):
    """Dip-target watchlist — get flagged the moment a name reaches your entry."""
    from shared import watchlist_store as ws
    from shared import live_prices as lp
    items = ws.load_items()
    symbols = sorted({i["symbol"] for i in items if i.get("symbol")})
    prices, as_of = lp.get_cached_prices(symbols)
    rows = ws.with_status(items, prices)
    n_at = sum(1 for r in rows if r["at_target"])
    return templates.TemplateResponse(request, "watchlist.html", {
        "rows": rows, "n_at": n_at, "prices_as_of": as_of, "n_total": len(symbols)})


@router.post("/watchlist/add", include_in_schema=False)
def watchlist_add(symbol: str = Form(...), target_price: str = Form(...),
                  buy_amount: str = Form(default=""), note: str = Form(default="")):
    from shared import watchlist_store as ws
    try:
        ws.save_items(ws.add_item(ws.load_items(),
                                  {"symbol": symbol, "target_price": target_price,
                                   "buy_amount": buy_amount, "note": note}))
    except ValueError as e:
        log.warning("watchlist add rejected: %s", e)
    return RedirectResponse(url="/watchlist", status_code=303)


@router.post("/watchlist/update/{item_id}", include_in_schema=False)
def watchlist_update(item_id: int, target_price: str = Form(...),
                     buy_amount: str = Form(default=""), note: str = Form(default="")):
    from shared import watchlist_store as ws
    try:
        ws.save_items(ws.update_item(ws.load_items(), item_id,
                                     {"target_price": target_price,
                                      "buy_amount": buy_amount, "note": note}))
    except ValueError as e:
        log.warning("watchlist update rejected: %s", e)
    return RedirectResponse(url="/watchlist", status_code=303)


@router.post("/watchlist/delete/{item_id}", include_in_schema=False)
def watchlist_delete(item_id: int):
    from shared import watchlist_store as ws
    try:
        ws.save_items(ws.delete_item(ws.load_items(), item_id))
    except ValueError as e:
        log.warning("watchlist delete rejected: %s", e)
    return RedirectResponse(url="/watchlist", status_code=303)


@router.post("/watchlist/seed", include_in_schema=False)
def watchlist_seed():
    """Pull WAIT_FOR_DIP names from the conviction funnel into the watchlist."""
    from shared import watchlist_store as ws
    conviction = None
    p = ROOT_DIR / "outputs" / "signals" / "phased_conviction.json"
    if p.exists():
        try:
            conviction = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            conviction = None
    if conviction:
        ws.save_items(ws.seed_from_conviction(ws.load_items(), conviction))
    return RedirectResponse(url="/watchlist", status_code=303)


@router.post("/watchlist/refresh-prices", include_in_schema=False)
def watchlist_refresh_prices():
    from shared import watchlist_store as ws
    from shared import live_prices as lp
    lp.refresh_prices(sorted({i["symbol"] for i in ws.load_items() if i.get("symbol")}))
    return RedirectResponse(url="/watchlist", status_code=303)


@router.get("/tax", response_class=HTMLResponse)
def page_tax(request: Request):
    """LTCG/STCG timing helper — when each lot crosses 12 months + Rs 1.25L exemption."""
    from shared import holdings_store as hs
    from shared import live_prices as lp
    from shared import tax_helper as tx
    from shared.market_calendar import now_ist

    today = now_ist().date()
    lots = hs.load_lots()
    symbols = sorted({l["symbol"] for l in lots if l.get("symbol")})
    prices, as_of = lp.get_cached_prices(symbols)
    classified = [tx.classify_lot(l, cmp=prices.get(l.get("symbol")), today=today) for l in lots]
    summary, waiting = tx.summarize(classified, today=today)
    # display order: dated lots by soonest-to-LTCG, then missing-date lots
    dated = sorted([c for c in classified if c.get("has_date")],
                   key=lambda c: c.get("days_to_ltcg", 10**9))
    missing = [c for c in classified if not c.get("has_date")]
    return templates.TemplateResponse(request, "tax.html", {
        "summary": summary, "waiting": waiting[:8],
        "lots": dated + missing, "n_missing": len(missing),
        "prices_as_of": as_of, "today": today.isoformat(),
    })


def _read_market_cache(name: str):
    """READ a cron-built market-context artifact from outputs/cache/<name> (Task #3).

    The /valuation, /seasonality and /scorecard pages are pure readers now: the daily cron
    (engines.analysis.market_context) computes + writes these artifacts, so the page NEVER
    does a request-time yfinance/nsepython fetch. Graceful fallback: returns None if the
    artifact is absent/unparseable — the templates already render a "not available yet"
    state, and a stale-but-present artifact is served as-is (last-good), never recomputed."""
    p = ROOT_DIR / "outputs" / "cache" / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


@router.get("/seasonality", response_class=HTMLResponse)
def page_seasonality(request: Request):
    return templates.TemplateResponse(request, "seasonality.html",
                                      {"data": _read_market_cache("seasonality.json")})


@router.get("/valuation", response_class=HTMLResponse)
def page_valuation(request: Request):
    return templates.TemplateResponse(request, "valuation.html",
                                      {"data": _read_market_cache("valuation.json")})


@router.get("/scorecard", response_class=HTMLResponse)
def page_scorecard(request: Request):
    return templates.TemplateResponse(request, "scorecard.html",
                                      {"data": _read_market_cache("scorecard.json")})


def _buzz_data():
    """Surface the latest event-radar artifact on a web page.

    The known-event radar (earnings/board/ex-div/corporate-actions/RBI/Fed) was
    only visible in the Telegram brief — which is now blocked in India. This reads
    outputs/reports/event_radar.json and renders it. AWARENESS ONLY: direction is
    always UNKNOWN (Rule #65). Marks events on stocks the user actually holds.
    """
    from datetime import date
    path = ROOT_DIR / "outputs" / "reports" / "event_radar.json"
    if not path.exists():
        return None
    try:
        radar = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    # which radar symbols are in the user's portfolio (so we can star them)
    held = set()
    try:
        from shared import holdings_store as hs
        from shared.event_universe import HOLDING_SYMBOL_MAP
        for lot in hs.load_lots():
            s = (lot.get("symbol") or "").upper()
            if s:
                held.add(s)
                held.add(HOLDING_SYMBOL_MAP.get(s, s))
    except Exception:
        pass
    for e in radar.get("stock_events") or []:
        e["held"] = (e.get("symbol") or "").upper() in held
    try:
        today = date.fromisoformat(
            datetime.now(timezone.utc).replace(tzinfo=None).date().isoformat())
        fday = str(radar.get("for_trading_day") or "")[:10]
        radar["is_stale"] = bool(fday) and fday < today.isoformat()
    except Exception:
        radar["is_stale"] = False
    radar["held_count"] = sum(1 for e in (radar.get("stock_events") or []) if e.get("held"))
    return radar


@router.get("/buzz", response_class=HTMLResponse)
def page_buzz(request: Request):
    return templates.TemplateResponse(request, "buzz.html", {"data": _buzz_data()})


def _calendar_data(max_age_days: int = 2):
    """Upcoming dividends / ex-dates / results for YOUR holdings (~35 days).

    Reads the holdings_calendar engine artifact (outputs/reports/holdings_calendar
    .json). A forward calendar, so a holding is not sold just before its ex-date.
    Awareness only (Rule #65): it says WHAT is scheduled, never buy/sell/direction.
    """
    path = ROOT_DIR / "outputs" / "reports" / "holdings_calendar.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    try:
        gen = datetime.fromisoformat(str(data.get("generated"))[:19])
        data["is_stale"] = (datetime.now(timezone.utc).replace(tzinfo=None) - gen).days > max_age_days
    except Exception:
        data["is_stale"] = False
    return data


@router.get("/calendar", response_class=HTMLResponse)
def page_calendar(request: Request):
    return templates.TemplateResponse(request, "calendar.html", {"data": _calendar_data()})


@router.get("/salary-calendar", response_class=HTMLResponse)
def page_salary_calendar(request: Request):
    """12-month dividend 'salary slip' from REAL holdings — which months are light +
    an informational income-smoothing list. Pattern-based projection, NOT a guarantee
    (Rule #65); smoothing is informational, not a buy signal (Rule #57). Reads the
    dividend_salary_calendar.json artifact (degrades gracefully if absent/stale)."""
    data = None
    p = ROOT_DIR / "outputs" / "reports" / "dividend_salary_calendar.json"
    if p.exists():
        try:
            data = _mark_stale(json.loads(p.read_text(encoding="utf-8")),
                               date_key="generated", max_age_days=2)
        except Exception:
            data = {"error": "Failed to parse dividend_salary_calendar.json"}
    return templates.TemplateResponse(request, "salary_calendar.html", {"data": data})


@router.get("/theories", response_class=HTMLResponse)
def page_theories(request: Request):
    """Curated full report card: Benner 28-marker audit + every timing theory.
    Static check results (no live fetch) — see shared/theory_report.py."""
    from shared import theory_report as tr
    return templates.TemplateResponse(request, "theories.html", {
        "markers": tr.BENNER_MARKERS,
        "benner_tally": tr.benner_tally(),
        "benner_notes": tr.BENNER_NOTES,
        "grouped": tr.theories_grouped(),
        "bottom_line": tr.BOTTOM_LINE,
    })


@router.get("/health", response_class=HTMLResponse)
def page_health(request: Request):
    health = latest_health()
    jobs = list_jobs()
    return templates.TemplateResponse(request, "health.html", {"health": health, "jobs": jobs, "now": datetime.now(timezone.utc).replace(tzinfo=None)},
    )


# ---------- JSON API ----------

@router.get("/api/signals")
def api_signals(engine: str | None = None, limit: int = 20):
    sigs = latest_signals(engine=engine, limit=limit)
    return JSONResponse([
        {
            "id": s.id,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "engine": s.engine,
            "symbol": s.symbol,
            "action": s.action,
            "tier": s.tier,
            "entry_price": s.entry_price,
            "target_price": s.target_price,
            "stop_loss": s.stop_loss,
            "qty": s.qty,
            "confidence": s.confidence,
            "timeframe_days": s.timeframe_days,
            "status": s.status,
        }
        for s in sigs
    ])


@router.get("/api/health")
def api_health():
    """UptimeRobot pings this — keep it cheap and always-200 when alive."""
    return {
        "status": "ok",
        "now": datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + "Z",
        "jobs": list_jobs(),
        "last_runs": [
            {
                "job": h.job_name,
                "started_at": h.started_at.isoformat() if h.started_at else None,
                "status": h.status,
                "duration_sec": h.duration_sec,
            }
            for h in latest_health()[:10]
        ],
    }


_JOBS = {
    "realtime_alerts": run_realtime_alerts,
    "news_exit": run_news_exit,
    "portfolio_risk": run_portfolio_risk,
    "walkforward": run_walkforward,
    "edge_finder": run_edge_finder,
    "mover_scan": run_mover_scan,
    "daily_movers": run_daily_movers,
    "profit_assured": run_profit_assured,
    "phased_conviction": run_phased_conviction,
    "dividend_roadmap": run_dividend_roadmap,
    "dividend_safety": run_dividend_safety,
    "money_cockpit": run_money_cockpit,
    "capital_allocation": run_capital_allocation,
    "opportunity_fund": run_opportunity_fund,
    "cfo": run_cfo,
    "position_engine": run_position,
    "dividend_growth": run_dividend_growth,
    "goal_velocity": run_goal_velocity,
    "goal_timeline": run_goal_timeline,
    "market_intelligence": run_market_intelligence,
    "passive_benchmark": run_passive_benchmark,
}


@router.post("/api/run/{job}")
def api_run_job(job: str):
    """Manually trigger a job — paper only, per Rule #57."""
    fn = _JOBS.get(job)
    if fn is None:
        raise HTTPException(404, f"Unknown job: {job}. Choose from {list(_JOBS)}")
    return fn()
