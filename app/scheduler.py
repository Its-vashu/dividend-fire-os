"""
APScheduler wiring — LOCAL DEV MIRROR ONLY (default OFF; SCHEDULER_ENABLED=false).

The production runner is the GitHub Actions cron (.github/workflows/autonomous_daily.yml);
this in-process scheduler is an optional local mirror so a left-running laptop app can refresh
signals. The overfit V8 signal jobs (master_daily_engine_v2 @09:30, daily_verification @15:45)
were REMOVED on 11-Jul-2026 (V1.0 M1) and archived — the production signal path is
phased_conviction + dip_hold + profit_assured (Rule #62/#65).

Jobs (Asia/Kolkata), all default-off:
  - 09:20  mover_scan               (high-conviction up-setup candidates)
  - 09:15–15:45 :15/:45  realtime_alert_engine  (price proximity to a REAL position's
                          GTT trigger / paper stop-target — repointed off the retired
                          live_predictions log in F2, 20-Jul-2026)
  - 09:05–15:05 hourly  news_exit  (news-driven exit-before-stop, Rule #60)
  - 15:50  profit_assured           (POST-CLOSE buy-and-hold picks, official close)
  - 15:55  phased_conviction        (12-phase conviction funnel)
  - 16:00  portfolio_risk           (concentration/beta/VaR, Rule #40)
  - 16:30  daily_movers             (multi-cap movers/losers -> training store)
  - Sat 10:00  walkforward          (out-of-sample anti-overfitting, Rule #58)
  - 1st Sat 11:00  edge_finder      (refresh deploy whitelist win-rates)

Mon-Fri jobs run on weekdays; validators run Saturday (market closed).
"""
from __future__ import annotations
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from pytz import timezone

from app.config import TIMEZONE, SCHEDULER_ENABLED
from app.engines import (
    run_realtime_alerts,
    run_news_exit,
    run_portfolio_risk,
    run_walkforward,
    run_edge_finder,
    run_mover_scan,
    run_daily_movers,
    run_profit_assured,
    run_phased_conviction,
)
from app.telegram import send_alert

log = logging.getLogger(__name__)
IST = timezone(TIMEZONE)

_scheduler: AsyncIOScheduler | None = None


def _wrap(job_name: str, fn):
    """Wrap a job so failures notify via Telegram and never crash scheduler."""
    def runner():
        try:
            log.info("Scheduler: starting %s", job_name)
            result = fn()
            if not result.get("ok", True):
                send_alert("RED", f"Job failed: {job_name}", result.get("output", "")[:500])
            else:
                n = result.get("signals_inserted")
                if n:
                    send_alert(
                        "GREEN",
                        f"{job_name}: {n} new signals",
                        f"View on dashboard /cockpit",
                    )
            log.info("Scheduler: finished %s ok=%s", job_name, result.get("ok"))
        except Exception as e:  # noqa: BLE001
            log.exception("Scheduler job %s crashed", job_name)
            send_alert("RED", f"Job CRASHED: {job_name}", str(e)[:500])
    return runner


def start_scheduler() -> AsyncIOScheduler | None:
    """Start the scheduler (idempotent)."""
    global _scheduler
    if not SCHEDULER_ENABLED:
        log.info("SCHEDULER_ENABLED=false — local scheduler off (cloud cron is the runner)")
        return None
    if _scheduler is not None:
        return _scheduler

    sched = AsyncIOScheduler(timezone=IST)

    # 09:20 IST Mon-Fri — daily high-conviction up-setup scan (move_attribution).
    # Runs just before the signal engines so the candidate list is ready early.
    sched.add_job(
        _wrap("mover_scan", run_mover_scan),
        CronTrigger(day_of_week="mon-fri", hour=9, minute=20, timezone=IST),
        id="mover_scan",
        replace_existing=True,
    )

    # (V8 signal jobs master_daily_v2 @09:30 + daily_verification @15:45 REMOVED
    #  11-Jul-2026 V1.0 M1 — overfit lineage archived, Rule #62/#65)

    # Every 30 min 09:15–15:45 IST Mon-Fri — intraday PRICE watch on REAL positions.
    # Cheap by construction: only positions carrying a level (GTT trigger / paper
    # stop-target) are priced, so the call count tracks the levels actually set, not
    # the size of the portfolio. news_exit (hourly, above) is the NEWS half of the pair.
    sched.add_job(
        _wrap("realtime_alerts", run_realtime_alerts),
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute="15,45", timezone=IST),
        id="realtime_alerts",
        replace_existing=True,
    )

    # 15:50 IST Mon-Fri — POST-CLOSE buy-and-hold picks anchored to the official
    # close (correct base for next-day 1D/2D targets). Dip-hold OOS ~89-93%.
    sched.add_job(
        _wrap("profit_assured", run_profit_assured),
        CronTrigger(day_of_week="mon-fri", hour=15, minute=50, timezone=IST),
        id="profit_assured",
        replace_existing=True,
    )

    # 15:55 IST Mon-Fri — POST-CLOSE 12-phase conviction funnel (LARGE/MID/SMALL).
    # Runs after profit_assured so it also anchors to the official close.
    sched.add_job(
        _wrap("phased_conviction", run_phased_conviction),
        CronTrigger(day_of_week="mon-fri", hour=15, minute=55, timezone=IST),
        id="phased_conviction",
        replace_existing=True,
    )

    # Hourly 09:05–15:05 IST Mon-Fri — news-driven exit watch (Rule #60).
    # Heavier than price alerts (network per position) so hourly, not 30-min.
    sched.add_job(
        _wrap("news_exit", run_news_exit),
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute=5, timezone=IST),
        id="news_exit",
        replace_existing=True,
    )

    # 16:30 IST Mon-Fri — capture multi-cap movers/losers + attribution into the
    # training store (builds the dataset over time). Post-market, after risk.
    sched.add_job(
        _wrap("daily_movers", run_daily_movers),
        CronTrigger(day_of_week="mon-fri", hour=16, minute=30, timezone=IST),
        id="daily_movers",
        replace_existing=True,
    )

    # 16:00 IST Mon-Fri — portfolio-level risk scan (Rule #40), post-market.
    # Concentration changes only when holdings change, so once daily is enough.
    sched.add_job(
        _wrap("portfolio_risk", run_portfolio_risk),
        CronTrigger(day_of_week="mon-fri", hour=16, minute=0, timezone=IST),
        id="portfolio_risk",
        replace_existing=True,
    )

    # Saturday 10:00 IST — weekly walk-forward validation (Rule #58, slow + heavy).
    # Market closed, so a long out-of-sample sweep won't compete with live jobs.
    sched.add_job(
        _wrap("walkforward", run_walkforward),
        CronTrigger(day_of_week="sat", hour=10, minute=0, timezone=IST),
        id="walkforward",
        replace_existing=True,
    )

    # 1st Saturday of the month, 11:00 IST — refresh the deploy whitelist
    # (per-stock OOS win rates) that profit_assured ranks on. Drifts slowly.
    sched.add_job(
        _wrap("edge_finder", run_edge_finder),
        CronTrigger(day_of_week="sat", day="1-7", hour=11, minute=0, timezone=IST),
        id="edge_finder",
        replace_existing=True,
    )

    sched.start()
    _scheduler = sched
    log.info("Scheduler started with %d jobs", len(sched.get_jobs()))
    return sched


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def list_jobs() -> list[dict]:
    if _scheduler is None:
        return []
    return [
        {
            "id": j.id,
            "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
            "trigger": str(j.trigger),
        }
        for j in _scheduler.get_jobs()
    ]
