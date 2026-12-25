"""
Engine adapter — invokes the production engines in engines/ (phased_conviction,
dip_hold_scanner, profit_assured, plus the dividend/goal/risk/CFO chain) in-process
without modifying them.

Strategy: import as modules and call their entry-point functions IN-PROCESS so
exceptions surface to Sentry/logs (vs subprocess which only gives a return code +
stderr blob). Stdout is captured per-run for the SystemHealth row.

This keeps the existing engines (which are battle-tested per Rules #55-63) as the
source of truth — we just invoke them differently.
"""
from __future__ import annotations
import contextlib
import importlib
import io
import json
import logging
import sys
import traceback
from datetime import datetime, timezone
from typing import Any, Callable

from app.config import ROOT_DIR
from app.db import SessionLocal, Signal, SystemHealth
from shared.plain_words import shown

log = logging.getLogger(__name__)

# Ensure existing engines are importable
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


# =========================================================================
# In-process engine invocation
# =========================================================================

def _run_engine_callable(
    module_path: str,
    func_name: str,
) -> tuple[bool, str, str | None]:
    """
    Import an engine module and call its entry-point function in-process.

    Returns (success, stdout_summary, error_traceback_or_none).

    Why in-process (vs subprocess):
      - Exceptions propagate to Sentry/logging with full traceback
      - No 100-300ms subprocess spawn overhead per call
      - Shared imports cached (yfinance, pandas warmed once)
      - cwd is already ROOT_DIR (the FastAPI process starts there)
    """
    captured = io.StringIO()
    try:
        # Reload to pick up any in-place edits during dev; cheap in prod too.
        if module_path in sys.modules:
            module = importlib.reload(sys.modules[module_path])
        else:
            module = importlib.import_module(module_path)

        fn: Callable[[], Any] | None = getattr(module, func_name, None)
        if fn is None or not callable(fn):
            return False, "", f"{module_path}.{func_name} not callable"

        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            fn()

        out = captured.getvalue()[-2000:]  # last 2KB
        return True, out, None

    except Exception as e:  # noqa: BLE001 — we want ALL exceptions surfaced
        tb = traceback.format_exc()
        log.exception("Engine %s.%s failed", module_path, func_name)
        out = captured.getvalue()[-1500:]
        summary = f"{out}\n[EXCEPTION] {e}\n{tb[-1500:]}"
        return False, summary, tb


def _record_health(job_name: str, started: datetime, ok: bool, summary: str, err: str | None = None) -> None:
    """Insert a SystemHealth row."""
    finished = datetime.now(timezone.utc).replace(tzinfo=None)
    db = SessionLocal()
    try:
        db.add(SystemHealth(
            job_name=job_name,
            started_at=started,
            finished_at=finished,
            status="GREEN" if ok else "RED",
            duration_sec=(finished - started).total_seconds(),
            output_summary=summary[:5000],
            error=err,
        ))
        db.commit()
    except Exception:
        log.exception("Failed to record health")
        db.rollback()
    finally:
        db.close()


def _load_json(filename: str) -> Any:
    """Load a JSON file from project root, or return None."""
    p = ROOT_DIR / filename
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        log.exception("Failed to parse %s", filename)
        return None


def _persist_signals_from_json(json_filename: str, engine_name: str) -> int:
    """
    Read engine output JSON and upsert Signal rows.
    Returns number of new signals inserted.
    """
    data = _load_json(json_filename)
    if not data:
        return 0

    # Normalize: ultimate_100pct_signals.json / phased_conviction.json and
    # similar have a 'signals' or 'final_signals' key
    if isinstance(data, dict):
        candidates = data.get("final_signals") or data.get("signals") or []
    elif isinstance(data, list):
        candidates = data
    else:
        candidates = []

    if not isinstance(candidates, list):
        return 0

    inserted = 0
    db = SessionLocal()
    try:
        for s in candidates:
            if not isinstance(s, dict):
                continue
            symbol = s.get("symbol") or s.get("ticker") or s.get("stock")
            if not symbol:
                continue
            try:  # per-row guard: one malformed value must not drop the whole batch
                sig = Signal(
                    engine=engine_name,
                    symbol=str(symbol).upper(),
                    action=str(s.get("action", "BUY")).upper(),
                    tier=s.get("tier"),
                    entry_price=float(s.get("entry") or s.get("entry_price") or s.get("cmp") or 0) or None,
                    target_price=float(s.get("target") or s.get("target_price") or 0) or None,
                    stop_loss=float(s.get("stop") or s.get("stop_loss") or 0) or None,
                    qty=int(s.get("qty", 0)) or None,
                    confidence=float(s.get("confidence") or s.get("quality") or 0) or None,
                    timeframe_days=int(s.get("timeframe_days") or s.get("tf_days") or 30),
                    reasoning=json.dumps(s, default=str)[:5000],
                    status="ACTIVE",
                )
            except Exception:
                log.exception("Skipping malformed signal row for %s", symbol)
                continue
            db.add(sig)
            inserted += 1
        db.commit()
    except Exception:
        log.exception("Persist signals commit failed")
        db.rollback()
    finally:
        db.close()
    return inserted


# =========================================================================
# Public API — called by scheduler & routes
# =========================================================================
# NOTE (11-Jul-2026, V1.0 M1): the overfit V8 signal lineage
# (master_daily_engine_v2, daily_signal_system) and the quarantined ultra_trading_v2
# no-op were REMOVED here and archived. The production signal path is
# phased_conviction + dip_hold_scanner + profit_assured (Rule #62/#65).

def run_realtime_alerts() -> dict:
    """
    Every 30 min during market hours — intraday PRICE watch on the owner's REAL
    positions (holdings.json GTT triggers + profit_assured paper stops/targets).
    Complements run_news_exit, which watches the same positions for NEWS.

    (F2, 20-Jul-2026) Calls `run()` directly rather than `main()` via the generic
    stdout-capturing runner, so the health row carries a structured summary
    (positions / watched / alerts / unpriced) instead of a stdout tail. `run()`
    prints nothing, so nothing leaks into the server log. Alert-only (Rule #57).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.realtime_alert_engine import run as _rt_run
        summary = _rt_run()
        ok, err = True, None
        out = (
            f"positions={summary.get('positions_total')} "
            f"watched={summary.get('positions_watched')} "
            f"alerts={len(summary.get('alerts') or [])} "
            f"unpriced={len(summary.get('prices_unavailable') or [])}"
        )
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
        summary = {"error": str(e)}
    _record_health("realtime_alerts", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err, "summary": summary.get("alerts")}


def run_news_exit() -> dict:
    """
    News-driven exit watch (Rule #60). For each ACTIVE position, scan latest
    news and fire a RED alert to exit/book profit BEFORE the stop is hit.
    App-layer engine — called in-process (no subprocess).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from app.news_exit import run as _news_exit_run
        summary = _news_exit_run()
        ok, err = True, None
        out = (
            f"scanned={summary.get('positions_scanned')} "
            f"alerts={summary.get('alerts_sent')} "
            f"actions={summary.get('actions')}"
        )
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
        summary = {"error": str(e)}
    _record_health("news_exit", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err, "summary": summary}


def run_portfolio_risk() -> dict:
    """
    Portfolio-level risk scan (Rule #40). Computes beta/Sharpe/drawdown/VaR +
    sector/stock concentration on the owner's REAL holdings, then fires a RED alert
    if any HIGH red flag exists (e.g. a stock >15% or a sector >35%).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.portfolio_risk_engine import run as _risk_run
        out_dict = _risk_run()
        flags = out_dict.get("red_flags", []) or []
        m = out_dict.get("metrics") or {}
        highs = [f for f in flags if f.get("severity") == "HIGH"]
        meds = [f for f in flags if f.get("severity") == "MEDIUM"]
        ok, err = (m != {} or "error" not in out_dict), out_dict.get("error")

        # Proactive alert (only when something needs attention — no spam).
        if flags:
            from app.telegram import send_alert
            level = "RED" if highs else ("YELLOW" if meds else "GREEN")
            body_lines = [
                f"Holdings: {m.get('num_holdings')}  Value: Rs {m.get('current_value')}",
                f"Beta {m.get('beta_vs_nifty')} | Sharpe {m.get('sharpe_ratio')} | "
                f"MaxDD {m.get('max_drawdown_pct')}% | VaR {m.get('var_95_daily_pct')}%",
                "",
                "Red flags:",
            ] + [f"• [{f.get('severity')}] {f.get('msg')}" for f in flags[:10]]
            if level in ("RED", "YELLOW"):
                send_alert(level, f"Portfolio risk: {len(highs)} HIGH / {len(meds)} MED", "\n".join(body_lines))

        out = f"flags={len(flags)} high={len(highs)} med={len(meds)} beta={m.get('beta_vs_nifty')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
        out_dict = {"error": str(e)}
    _record_health("portfolio_risk", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err, "summary": out_dict.get("red_flags")}


def run_dividend_roadmap() -> dict:
    """
    Dividend-FIRE goal tracker (Rule #20). Reads REAL holdings + REAL yfinance
    dividends (fixed 15 Jun 2026 — the old version silently used a hardcoded
    sample), writes outputs/reports/dividend_roadmap.json with honest progress to
    the Rs 25K/month goal + a data-quality breakdown (live vs estimated).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    ok, out, err = _run_engine_callable(
        "engines.scanning.dividend_roadmap_tracker",
        "main",
    )
    summary = out
    try:
        import json as _json
        from shared.paths import output_path
        d = _json.loads(output_path("dividend_roadmap.json", "reports").read_text(encoding="utf-8"))
        st = d.get("current_state", {})
        dq = d.get("dividend_data_quality", {})
        summary = (f"monthly Rs {st.get('monthly_dividend')} = {d.get('progress_pct')}% of goal "
                   f"| {dq.get('live_yfinance')} live / {dq.get('table_estimate')} est dividends")
    except Exception:
        pass
    _record_health("dividend_roadmap", started, ok, summary, err)
    return {"ok": ok, "output": summary[-400:], "error": err}


def run_dividend_safety() -> dict:
    """
    Dividend SAFETY score + CUT RADAR (capital preservation).
    Per REAL holding: a 0-100 durability score + SAFE/MODERATE/DANGER label + a cut-radar
    flag (payout>100% / FCF<1 / EPS down / recent cut). Reuses earnings_quality.json +
    canonical dividend_roadmap.json (run AFTER both). Diagnostic for your own review, not
    a trade (Rule #57) and not a price forecast (Rule #65). Surfaced on /risk.
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.dividend_safety import build as _ds_build
        d = _ds_build(write=True)
        ok, err = True, None
        danger = d.get("danger", []) or []
        radar = d.get("cut_radar", []) or []

        # Proactive alert only when a holding is on cut-watch (no spam).
        if danger or radar:
            from app.telegram import send_alert
            level = "RED" if danger else "YELLOW"
            lines = []
            if danger:
                lines.append(f"DANGER (dividend at risk): {', '.join(danger)}")
            if radar:
                lines.append(f"Cut-radar (cut risk increasing): {', '.join(radar[:12])}")
            lines.append("")
            lines.append("A check of public numbers. Not advice, no prediction, no orders.")
            send_alert(level, f"Dividend safety: {len(danger)} DANGER / {len(radar)} on cut-radar",
                       "\n".join(lines))
        out = f"count={d.get('count')} danger={len(danger)} cut_radar={len(radar)}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
        d = {"error": str(e)}
    _record_health("dividend_safety", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err, "summary": d.get("cut_radar")}


def run_money_cockpit() -> dict:
    """Money Cockpit (target arch 7.1) — unified financial view. Reads canonical KPIs +
    capital buckets + income, writes outputs/reports/money_cockpit.json. Zero AI, no network."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.cockpit.money_cockpit import build as _mc
        d = _mc(write=True)
        ok, err = True, None
        out = f"net_worth={d.get('net_worth')} dividend={d.get('monthly_dividend')} flags={d.get('counts')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("money_cockpit", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_capital_allocation() -> dict:
    """Capital Allocation (target arch 7.4) — the rupee router (SIP->emergency->opportunity
    ->reinvest). Writes outputs/reports/capital_allocation.json. Deterministic, no prediction."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.allocation.capital_allocation import build as _ca
        d = _ca(write=True)
        ok, err = True, None
        out = f"available={d.get('this_month',{}).get('available')} plan={len(d.get('this_month',{}).get('plan',[]))}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("capital_allocation", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_opportunity_fund() -> dict:
    """Opportunity Fund (target arch 7.5) — 3-bucket deploy framework. Rule #57: deploys are
    PAPER-only until the forward-test gate passes; never emits an order. Writes opportunity_fund.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.allocation.opportunity_fund import build as _of
        d = _of(write=True)
        ok, err = True, None
        out = f"gate_met={d.get('gate_met')} deploy_allowed={d.get('deploy_allowed')} counts={d.get('counts')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("opportunity_fund", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_cfo() -> dict:
    """CFO core (target arch 7.3) — deterministic Chief Financial Officer brief synthesized
    from cockpit + allocation + opportunity + advisor. Runs with ZERO AI (the durable layer).
    Writes outputs/reports/cfo_advice.json. Run AFTER the cockpit/allocation/opportunity steps."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.advisor.cfo_core import build as _cfo
        d = _cfo(write=True)
        ok, err = True, None
        out = f"top_focus={str(d.get('top_focus'))[:120]}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("cfo", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_dividend_growth() -> dict:
    """DIVIDEND GROWTH tracker — YoC progression + per-stock dividend CAGR (complete years) +
    grower/shrinker mix. History math, not a forecast (Rule #65). Fetches yfinance dividend
    history (slow). Writes outputs/reports/dividend_growth.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.scanning.dividend_growth import build as _dg
        d = _dg(write=True)
        ok, err = True, None
        out = f"port_cagr={d.get('portfolio_dividend_cagr_pct')}% mix={d.get('mix')} shrinkers={d.get('shrinkers')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("dividend_growth", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_goal_velocity() -> dict:
    """GOAL VELOCITY tracker — blended monthly-dividend progress rate + honest years-to-goal at
    that pace (straight-line, not a forecast, Rule #65). Reads dividend_roadmap_history snapshots.
    Writes outputs/reports/dividend_goal_velocity.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.scanning.goal_velocity import build as _gv
        d = _gv(write=True)
        ok, err = True, None
        out = (f"status={d.get('status')} velocity={d.get('velocity_per_month')}/mo "
               f"years_to_goal={d.get('years_to_goal')} on_track_20y={d.get('on_track_20y')}")
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("goal_velocity", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_goal_timeline() -> dict:
    """GOAL TIMELINE ENGINE (P0.1) — the CANONICAL years-to-goal RECALC (det + 10k Monte-Carlo),
    constraint map, allocation search (incl global/US + gold/silver, premium-trap flagged), the
    pre-registered ladder kill-criterion, and total-pot milestone dates. Reads networth + income
    store + dip_hold_oos (Rule #67 canonical). Recalculation, NOT prediction (Rule #65); paper-only
    (Rule #57). Writes outputs/reports/goal_timeline.json + goal_timeline_history.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.goal_timeline import build as _gt
        d = _gt(write=True)
        ok, err = True, None
        y = d.get("years_to_goal", {})
        k = d.get("ladder_subreport", {}).get("kill_criterion_result", {})
        out = (f"p50_years={y.get('p50')} det={y.get('deterministic_years')} "
               f"needed={y.get('needed_corpus')} ladder_is_plan={k.get('ladder_is_plan')}")
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("goal_timeline", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_position() -> dict:
    """POSITION ENGINE (one rule-check result per holding). Combines holdings + holding_action +
    drawdown + dividend_safety/cut-radar + earnings_quality + deep_verify + opportunity_fund +
    capital + risk into ONE verdict (ADD/HOLD/TRIM/REPLACE/EXIT/WATCH) with evidence. Advisory
    only, never auto-trades; ADD is paper-gated (Rule #57). Run AFTER its inputs. Writes
    outputs/reports/position_engine.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.position.position_engine import build as _pe
        d = _pe(write=True)
        ok, err = True, None
        out = f"n={d.get('n')} counts={d.get('counts')}"
        # proactive alert only when there is a capital-preservation action (no spam)
        exits = [p["symbol"] for p in d.get("positions", []) if p["verdict"] == "EXIT"]
        repl = [p["symbol"] for p in d.get("positions", []) if p["verdict"] == "REPLACE"]
        if exits or repl:
            try:
                from app.telegram import send_alert
                lines = []
                if exits:
                    lines.append(f"{shown('EXIT')}: {', '.join(exits)}")
                if repl:
                    lines.append(f"{shown('REPLACE')}: {', '.join(repl[:12])}")
                lines.append("")
                lines.append("The reasons are on /risk. Not advice, no orders.")
                send_alert("RED" if exits else "YELLOW",
                           f"Rule check: {len(exits) + len(repl)} holding(s) flagged", "\n".join(lines))
            except Exception:
                pass
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("position_engine", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_passive_benchmark() -> dict:
    """PASSIVE BENCHMARK — portfolio trailing-window total return vs a Nifty index fund
    (NIFTYBEES). A decision-quality measurement (is active selection justified?), NOT a
    prediction (Rule #65), no BUY/SELL (Rule #57). Fetches yfinance history (slow). Writes
    outputs/reports/benchmark.json."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.passive_benchmark import build as _bm
        d = _bm(write=True)
        ok, err = True, None
        out = (f"portfolio={d.get('portfolio_return_pct')}% vs {d.get('benchmark_symbol')}="
               f"{d.get('benchmark_return_pct')}% alpha={d.get('alpha_pct')}%")
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("passive_benchmark", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_market_intelligence() -> dict:
    """MARKET INTELLIGENCE — awareness layer. Maps PUBLIC events (event_radar + dividend
    cut-radar + per-holding material news + FII/DII flow) to MY holdings/watchlist/sectors
    with a relevance level + an honest action verb (Review/Monitor/No Action/Verify/Needs
    Attention). NEVER predicts direction (Rule #65), never BUY/SELL (Rule #57). Reuses
    existing engines (no duplicate fetches). Writes outputs/reports/market_intelligence.json.
    Run AFTER event_radar + dividend_safety."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.intelligence.market_intelligence import build as _mi
        d = _mi(write=True)
        ok, err = True, None
        out = f"events={d.get('events_count')} actions={d.get('action_counts')}"
        # proactive alert ONLY for capital-preservation 'Needs Attention' items (no spam)
        alerts = d.get("brief", {}).get("risk_alerts", [])
        if alerts:
            try:
                from app.telegram import send_alert
                lines = [f"• {a['symbol'] or '-'} {a['category']}: {a['why']}" for a in alerts[:8]]
                lines.append("")
                lines.append("Awareness only — review/verify; no prediction, no auto-trade (Rule #65/#57).")
                send_alert("YELLOW", f"Market Intelligence: {len(alerts)} item(s) need attention",
                           "\n".join(lines))
            except Exception:
                pass
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("market_intelligence", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_walkforward() -> dict:
    """
    Weekly TRUE out-of-sample walk-forward validation (Rule #58, anti-overfitting).
    Compares honest OOS accuracy to the in-sample backtest and alerts if the gap
    is large (overfitting) or accuracy has degraded (regime shift).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.validation.walkforward_validator import run as _wf_run
        d = _wf_run()
        avg = d.get("avg_hit_rate", 0)
        gap = d.get("overfitting_gap")
        total = d.get("total_signals", 0)
        ok, err = ("error" not in d), d.get("error")

        # Need a real sample before judging. 0 signals = INCONCLUSIVE, not "0% — degraded".
        MIN_SAMPLE = 20
        level = None
        if ok and total >= MIN_SAMPLE:
            if avg < 50:
                level = "RED"     # engine degraded below coin-flip-ish — stop trusting it
            elif gap is not None and gap > 20:
                level = "YELLOW"  # big in-sample vs OOS gap = overfitting risk
        if level:
            from app.telegram import send_alert
            send_alert(
                level,
                f"Walk-forward: {avg}% OOS (gap {gap}, n={total})",
                f"In-sample {d.get('claimed_backtest')}% vs out-of-sample {avg}% over {total} signals.\n"
                f"Per-TF: {d.get('metrics')}\n"
                f"{'Engine degraded — pause trusting signals.' if level=='RED' else 'Overfitting risk — recalibrate (Rule #58).'}",
            )
        conc = "inconclusive(few signals)" if (ok and total < MIN_SAMPLE) else "ok"
        out = f"avg_oos={avg}% gap={gap} n={total} stocks={d.get('stocks_tested')} [{conc}]"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
        d = {"error": str(e)}
    _record_health("walkforward", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err, "summary": d.get("metrics")}


def run_edge_finder() -> dict:
    """
    Monthly refresh of the per-stock backtest table that profit_assured uses to sort its
    paper-test entries. These rates were never compared with random entries. Slow (~min).
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.validation.edge_finder import run as _edge_run
        d = _edge_run()
        wl = d.get("deploy_whitelist", []) or []
        ok, err = True, None
        if wl:
            from app.telegram import send_alert
            top = wl[:6]
            body = "Highest rates in the backtest table (60% or more, at least 10 trades; not compared with random entries):\n" + "\n".join(
                f"• {c['stock']} {c['strategy']} {c['win_rate']}% (n={c['trades']})" for c in top
            )
            send_alert("GREEN", f"Backtest table refreshed: {len(wl)} rows", body)
        out = f"whitelist={len(wl)} signal_cells={d.get('signal_engine_cells')} hold_cells={d.get('hold_cells')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("edge_finder", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_mover_scan() -> dict:
    """
    Daily scan for unusual activity (move_attribution.scan_setups): high volume, a breakout
    and fresh news. It describes today; what happens next day is close to a coin flip.
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.move_attribution import scan_setups
        d = scan_setups()
        cands = d.get("candidates", []) or []
        highs = [c for c in cands if c.get("conviction") == "HIGH"]
        ok, err = True, None
        if highs:
            from app.telegram import send_alert
            body = "High volume, a breakout and fresh news today:\n" + "\n".join(
                f"• {c['symbol']} @ Rs {c['price']} score {c['score']} "
                f"(vol {c['vol_vs_20d']}x, RSI {c['rsi']:.0f}, news {c['news']})"
                for c in highs[:5]
            ) + "\n\nThis describes today. In our test the next day was close to a coin flip."
            send_alert("YELLOW", f"Unusual activity: {len(highs)} stock(s)", body)
        out = f"universe={d.get('universe')} high={len(highs)} top={cands[0]['symbol'] if cands else None}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("mover_scan", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_daily_movers() -> dict:
    """
    Post-market: capture top movers + losers across LARGE/MID/SMALL caps, attribute
    each move (market/volume/oversold/gap/breakout), and APPEND to the date-stamped
    training store (outputs/data/move_history.jsonl). Builds the dataset over time.
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.analysis.daily_movers_attribution import analyze_day
        d = analyze_day()
        ok, err = True, None
        out = f"date={d.get('date')} rows_stored={d.get('rows_stored')} caps={d.get('caps')}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("daily_movers", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_profit_assured() -> dict:
    """
    POST-CLOSE entries for the dip-hold paper test (falsified idea, see docs/DIP_HOLD_GENERALIZATION.md).
    Runs after 15:30 so that the paper entries use the OFFICIAL daily close.
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.prediction.profit_assured_engine import generate
        d = generate()
        ok, err = True, None
        sigs = d.get("signals", []) or []
        if sigs:
            from app.telegram import send_alert
            body = "New entries of the dip-hold paper test, at today's close. Random days did better in our test, so this is only tracked, not advice:\n" + "\n".join(
                f"• {s['symbol']} @ Rs {s['entry']}" for s in sigs[:5]
            )
            send_alert("GREEN", f"Paper test: {len(sigs)} new entries", body)
        out = f"count={d.get('count')} picks={[s['symbol'] for s in sigs]}"
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    _record_health("profit_assured", started, ok, out, err)
    return {"ok": ok, "output": out[-400:], "error": err}


def run_phased_conviction() -> dict:
    """
    POST-CLOSE 12-phase conviction funnel across LARGE/MID/SMALL caps.
    It ranks names by research score only: no probability and no amount.
    Writes outputs/signals/phased_conviction.json; persists BUY picks to the DB signals log.
    """
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        from engines.prediction.phased_conviction_engine import run as _run
        d = _run()
        ok, err = True, None
        c = d.get("universe_counts", {})
        out = (f"scanned={c.get('scanned')} actionable={c.get('actionable')} "
               f"regime={d.get('market_context', {}).get('regime')}")
    except Exception as e:  # noqa: BLE001
        import traceback
        ok, err = False, traceback.format_exc()
        out = f"[EXCEPTION] {e}"
    n = _persist_signals_from_json("outputs/signals/phased_conviction.json", "phased_conviction") if ok else 0
    _record_health("phased_conviction", started, ok, f"signals_inserted={n}\n{out}", err)
    return {"ok": ok, "signals_inserted": n, "output": out[-400:], "error": err}


def latest_signals(engine: str | None = None, limit: int = 20) -> list[Signal]:
    """Fetch most recent signals (optionally filtered by engine)."""
    db = SessionLocal()
    try:
        q = db.query(Signal).order_by(Signal.created_at.desc())
        if engine:
            q = q.filter(Signal.engine == engine)
        return q.limit(limit).all()
    finally:
        db.close()


def latest_health() -> list[SystemHealth]:
    """Most recent health record per job."""
    db = SessionLocal()
    try:
        return db.query(SystemHealth).order_by(SystemHealth.started_at.desc()).limit(40).all()
    finally:
        db.close()
