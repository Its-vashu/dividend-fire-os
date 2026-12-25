"""
ENGINE REGISTRY — the single source of truth for engine METADATA.

WHY (Backlog Item #1, 29-Jun-2026): engine criticality and freshness thresholds used to
live hardcoded inside the workflow YAML (which engine is "core") and inside system_health
(`WATCHED_ARTIFACTS`). That embedded business rules in two places and forced a YAML edit
every time an engine was reclassified. This module centralises that metadata so that
HEALTH (system_health), the cron FAIL-LOUD GATE, and — in future — SCHEDULING, DOCS and
DEPENDENCY-MAPPING all DERIVE from one place. Mirrors the established `shared/canonical.py`
KPI_REGISTRY pattern (one registry, plain dicts, helper lookups).

This is METADATA only — it does NOT run anything (that stays in autonomous_daily.yml). It is
pure data + lookups: no network, no side effects, safe to import anywhere.

Field reference (per engine):
  id           short stable key. MUST match the label passed to scripts/run_engine.py so the
               execution log (run_status.json) joins back to this registry.
  module       dotted import path / script (forward-looking: future dispatcher + docs).
  artifact     committed output JSON used for freshness, or None for run-only engines
               (health then comes from the execution log alone). Paths verified against the
               workflow auto-commit list so freshness is meaningful in the cloud.
  label        human label (dashboard / docs).
  criticality  "core"  -> a FAILED/STALE here fails the cron loudly + alerts.
               "best_effort" -> surfaced on the dashboard, never pages (network-flaky etc.).
  cadence      "daily" | "weekly" (forward-looking scheduling; informs the freshness window).
  fresh_days   <= this age (days) => FRESH.
  warn_days    <= this age => WARNING; beyond => STALE. (== the OLD system_health max_days,
               so the STALE boundary is unchanged = backward compatible.)
  reads        dependency hints (engine ids / inputs) for future dependency-mapping. Advisory.

A SECOND, smaller registry lives below the engine list: EVIDENCE_ARTIFACTS -- frozen research
artifacts with no producer and no cadence (nothing regenerates them) that a decision engine
nonetheless depends on. They are monitored by EXISTENCE + SHAPE rather than by age, and are
intentionally excluded from watched() so they can never be reported as stale.
"""
from __future__ import annotations

# ----------------------------------------------------------------- the registry
ENGINES: list[dict] = [
    # ---- CORE: deterministic KPI / source-of-truth / gate engines (a silent failure
    # here is genuinely dangerous; they are local/deterministic so STALE/FAILED is real,
    # not a network blip). These are wrapped by run_engine.py in the cron. ----
    {"id": "dividend_roadmap_tracker", "module": "engines.scanning.dividend_roadmap_tracker",
     "artifact": "outputs/reports/dividend_roadmap.json", "label": "dividend goal (KPI)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["holdings"]},
    {"id": "networth", "module": "shared.networth",
     "artifact": "outputs/reports/networth.json", "label": "consolidated net worth (KPI)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 3,
     "reads": ["holdings", "amfi_nav", "assets"]},
    {"id": "canonical", "module": "shared.canonical",
     "artifact": "outputs/reports/canonical_registry.json", "label": "canonical KPI registry (Rule 67)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "forward_test_verdict", "module": "engines.validation.forward_test_verdict",
     "artifact": "outputs/reports/forward_test_verdict.json", "label": "real-money gate (Rule 57)",
     "criticality": "core", "cadence": "daily", "fresh_days": 1, "warn_days": 3,
     "reads": ["hold_tracker"]},
    {"id": "dividend_safety", "module": "engines.analysis.dividend_safety",
     "artifact": "outputs/reports/dividend_safety.json", "label": "dividend cut radar",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["holdings"]},
    {"id": "money_cockpit", "module": "engines.cockpit.money_cockpit",
     "artifact": "outputs/reports/money_cockpit.json", "label": "money cockpit (home KPIs)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["canonical", "networth", "dividend_roadmap_tracker"]},
    {"id": "position_engine", "module": "engines.position.position_engine",
     "artifact": "outputs/reports/position_engine.json", "label": "state per holding",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["dividend_safety", "portfolio_risk_engine"]},
    {"id": "dip_hold_oos", "module": "engines.validation.dip_hold_oos",
     "artifact": "outputs/reports/dip_hold_oos.json", "label": "dip-hold test (weekly OOS)",
     "criticality": "core", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": []},
    # B1 (20-Jul-2026): the universe-wide FETCH-OUTAGE alarm. Without it a total yfinance
    # outage is indistinguishable from a quiet market day — every engine skips every symbol,
    # writes an empty-but-valid artifact, and health stays green. CORE because a day whose
    # data never arrived must page, not pass. Runs FIRST in the cron (before any other
    # fetching engine) so the verdict explains every downstream empty artifact in that run.
    {"id": "data_coverage", "module": "engines.validation.data_coverage_monitor",
     "artifact": "outputs/reports/data_coverage.json", "label": "data coverage (fetch-outage alarm)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["holdings"]},

    # ---- CORE, freshness-tracked. The two DAILY engines here (portfolio_risk_engine,
    # holding_action_engine) are now ALSO run-wrapped in the cron (same-run FAILED detection);
    # the WEEKLY validators below remain freshness-only (a multi-day staleness still pages). ----
    {"id": "portfolio_risk_engine", "module": "engines.analysis.portfolio_risk_engine",
     "artifact": "outputs/reports/portfolio_risk.json", "label": "portfolio risk",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["holdings"]},
    {"id": "holding_action_engine", "module": "engines.analysis.holding_action_engine",
     "artifact": "outputs/reports/holding_actions.json", "label": "portfolio actions",
     # 27-Jul-2026: was fresh 1 / warn 2 — the ONE daily-core outlier (every sibling is 2/4).
     # It only refreshes on the weekday post-close cron, so a normal Fri->Mon weekend (3 calendar
     # days market-closed) tripped STALE and false-failed the cron every Monday morning (see the
     # 27-Jul & 20-Jul runs — both Mondays). Aligned to the daily-core fleet norm (2/4) so a
     # 3-4 day market-closed gap stays WARNING, while a genuine >4d stall (2+ missed trading
     # days) still pages.
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["dividend_safety"]},
    {"id": "edge_health_monitor", "module": "engines.validation.edge_health_monitor",
     "artifact": "outputs/reports/edge_health.json", "label": "edge decay watchdog",
     "criticality": "core", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": ["dip_hold_oos"]},
    {"id": "walkforward_validator", "module": "engines.validation.walkforward_validator",
     "artifact": "outputs/reports/walkforward_results.json", "label": "walk-forward (anti-overfit)",
     "criticality": "core", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": []},
    {"id": "edge_finder", "module": "engines.validation.edge_finder",
     "artifact": "outputs/reports/edge_finder.json", "label": "win-rate whitelist",
     "criticality": "core", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": []},

    # ---- BEST-EFFORT: network/RSS/discovery engines. Surfaced on the dashboard for awareness,
    # but a transient yfinance/NSE/RSS blip must NEVER page (anti-fatigue). Freshness only. ----
    {"id": "dip_hold_scanner", "module": "engines.prediction.dip_hold_scanner",
     "artifact": "outputs/signals/dip_hold_candidates.json", "label": "dip-hold candidates",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "phased_conviction_engine", "module": "engines.prediction.phased_conviction_engine",
     "artifact": "outputs/signals/phased_conviction.json", "label": "research ranking",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "deep_value_alert", "module": "engines.prediction.deep_value_alert",
     "artifact": "outputs/signals/deep_value_alert.json", "label": "deep-value scan",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 1, "warn_days": 2, "reads": []},
    {"id": "deep_verify", "module": "engines.prediction.deep_verify",
     "artifact": "outputs/signals/deep_verify_top.json", "label": "deep-verify (top pick)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 1, "warn_days": 2, "reads": []},
    {"id": "event_radar", "module": "engines.data.event_radar",
     "artifact": "outputs/reports/event_radar.json", "label": "event radar",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 1, "warn_days": 3, "reads": []},
    {"id": "system_advisor", "module": "engines.analysis.system_advisor",
     "artifact": "outputs/reports/system_advisor.json", "label": "advisor",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 1, "warn_days": 2, "reads": []},
    {"id": "decision_journal", "module": "engines.analysis.decision_journal",
     "artifact": "outputs/reports/decision_journal.json", "label": "decision journal (Rule 25)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["position_engine", "deep_value_alert"]},
    # ---- V2.0 CFO decision engines (paper-only, cite their artifacts) ----
    {"id": "income_risk", "module": "engines.analysis.income_risk",
     "artifact": "outputs/reports/income_risk.json", "label": "income concentration + income-at-risk",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["dividend_roadmap_tracker", "dividend_safety"]},
    {"id": "allocation_drift", "module": "engines.allocation.allocation_drift",
     "artifact": "outputs/reports/allocation_drift.json", "label": "allocation drift vs target",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["networth", "goal_timeline"]},
    {"id": "sip_allocator", "module": "engines.allocation.sip_allocator",
     "artifact": "outputs/reports/sip_allocation.json", "label": "monthly SIP split",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["income", "dividend_safety", "deep_value_alert"]},
    {"id": "cfo_report", "module": "engines.advisor.cfo_report",
     "artifact": "outputs/reports/cfo_report.json", "label": "weekly/monthly CFO report",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["cfo_core", "income_risk", "allocation_drift"]},
    {"id": "dividend_salary_calendar", "module": "engines.scanning.dividend_salary_calendar",
     "artifact": "outputs/reports/dividend_salary_calendar.json", "label": "12-month dividend salary calendar",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 3, "warn_days": 7,
     "reads": ["holdings_calendar", "dividend_roadmap_tracker"]},
    {"id": "goal_timeline", "module": "engines.analysis.goal_timeline",
     "artifact": "outputs/reports/goal_timeline.json", "label": "years-to-goal (canonical GTE)",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["networth", "income", "dip_hold_oos"]},
    {"id": "amfi_nav", "module": "engines.data.amfi_nav",
     "artifact": "outputs/reports/mf_nav.json", "label": "MF NAV (AMFI)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "mf_leak", "module": "engines.strategy.mf_leak",
     "artifact": "outputs/reports/mf_leak.json", "label": "MF Direct/Regular leak",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": ["amfi_nav"]},
    # best_effort, WEEKLY: ~117 outbound mfapi GETs (peer NAV history) — network-flaky on a
    # cloud runner, and slow enough that daily would be waste on a monthly-moving signal.
    # Monitoring only: it never picks a fund and rank LEVEL is weighted 0.0 (Rule #65).
    {"id": "mf_rot_monitor", "module": "engines.strategy.mf_rot_monitor",
     "artifact": "outputs/reports/mf_rot_monitor.json", "label": "MF rot/divergence monitor",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16,
     "reads": ["amfi_nav", "assets"]},
    {"id": "drawdown_lens", "module": "engines.analysis.drawdown_lens",
     "artifact": "outputs/reports/drawdown_lens.json", "label": "price fall vs profit",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "earnings_quality", "module": "engines.analysis.earnings_quality",
     "artifact": "outputs/reports/earnings_quality.json", "label": "earnings-quality rot detector",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "nse_universe", "module": "engines.data.nse_universe",
     "artifact": "nse_equity_master.json", "label": "NSE universe master",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 8, "warn_days": 10, "reads": []},
    {"id": "market_regime", "module": "engines.data.market_regime_detector",
     "artifact": "outputs/cache/market_regime.json", "label": "market regime (bull/bear)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "fire_projection", "module": "engines.analysis.fire_projection",
     "artifact": "outputs/reports/fire_projection.json", "label": "FIRE projection (goal calculator)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["networth"]},

    # ---- CRON-ACTIVE BEST-EFFORT engines registered 13-Jul-2026 (Task #2 — close the
    # health blind spot). Each already runs in autonomous_daily.yml via `|| true` and writes a
    # COMMITTED single-JSON artifact carrying a system_health-parseable date field, so freshness
    # is REAL (not mtime-guessed). All best_effort (behaviour-preserving: they run `|| true`, so a
    # transient failure/staleness must never page — only surface on /selfcheck). Registering them
    # makes system_health._entries() (which derives from watched()) monitor them automatically. ----

    # daily
    {"id": "move_attribution", "module": "engines.analysis.move_attribution",
     "artifact": "outputs/reports/mover_scan.json", "label": "mover scan (up-setup candidates)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "hold_tracker", "module": "engines.validation.hold_tracker",
     "artifact": "outputs/reports/hold_tracker_report.json", "label": "hold tracker (days-held/progress)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["profit_assured_engine"]},
    {"id": "hold_outcome_learner", "module": "engines.learning.hold_outcome_learner",
     "artifact": "outputs/learning/learned_winrates.json", "label": "outcome learning loop",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["hold_tracker"]},
    {"id": "next_day_paper_tracker", "module": "engines.validation.next_day_paper_tracker",
     "artifact": "outputs/reports/next_day_paper_report.json", "label": "next-day paper-test report",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["next_day_target_generator"]},
    {"id": "probability_bands", "module": "engines.analysis.probability_bands",
     "artifact": "outputs/reports/probability_bands.json", "label": "next-day width bands (no direction)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["event_radar"]},
    {"id": "big_move_flag", "module": "engines.analysis.big_move_flag",
     "artifact": "outputs/reports/big_move_flags.json", "label": "big-move flags",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "band_calibration_tracker", "module": "engines.validation.band_calibration_tracker",
     "artifact": "outputs/reports/band_calibration_report.json", "label": "band calibration tracker",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["probability_bands"]},
    {"id": "holdings_dividend_verifier", "module": "engines.analysis.holdings_dividend_verifier",
     "artifact": "outputs/reports/holdings_dividend_verification.json", "label": "dividend verifier (Rule 66)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["dividend_roadmap_tracker"]},
    {"id": "holdings_calendar", "module": "engines.scanning.holdings_calendar",
     "artifact": "outputs/reports/holdings_calendar.json", "label": "holdings dividend/ex-date calendar",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["holdings"]},
    {"id": "dividend_growth", "module": "engines.scanning.dividend_growth",
     "artifact": "outputs/reports/dividend_growth.json", "label": "dividend growth (YoC/CAGR)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 3, "warn_days": 5,
     "reads": ["dividend_roadmap_tracker"]},
    {"id": "goal_velocity", "module": "engines.scanning.goal_velocity",
     "artifact": "outputs/reports/dividend_goal_velocity.json", "label": "dividend goal velocity",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["dividend_roadmap_tracker"]},
    # 11-Sep-2026: the SECOND artifact of the dividend_roadmap_tracker engine -- the append-only
    # daily snapshot series that goal_velocity and cfo_report read as their trajectory input. It
    # was UNREGISTERED, so its freeze was invisible: when the tracker died in its console tail
    # (03 -> 11 Sep 2026) nothing watched this file, and the 8-day hole in the series was only
    # inferable INDIRECTLY, through its parent dividend_roadmap.json. The two can also freeze
    # INDEPENDENTLY (the history append and the parent write are separate steps of one run), and
    # that is precisely the case no other registry row can cover. Same producer => same cadence
    # and thresholds as dividend_roadmap_tracker (daily, 2/4): one engine, one freshness contract.
    #
    # best_effort, NOT core, and deliberately so: this file carries NO top-level date field (it is
    # `{"snapshots": [...]}` and nothing else), so system_health._age falls back to FILE MTIME --
    # honest on a local/scheduler run, but reading as "today" on every cloud run because the git
    # checkout rewrites mtime. A criticality that PAGES has to rest on a signal that can actually
    # fire; until the producer stamps a top-level date (or health learns to read
    # snapshots[-1].date), this row is dashboard visibility, not an alarm. Promote it to "core"
    # in one edit the day that stamp lands.
    {"id": "dividend_roadmap_history", "module": "engines.scanning.dividend_roadmap_tracker",
     "artifact": "outputs/reports/dividend_roadmap_history.json",
     "label": "dividend goal history (daily snapshot series)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["holdings"]},
    # CORE, and deliberately so: this is the paused-SIP watchdog. Its ONLY job is to raise a
    # dated alarm before a paused SIP is due to resume (nothing else in the repo would resume it)
    # and to catch the income.json-vs-reality drift that overstates contributions.
    # A silent failure here is the exact failure it was built to prevent, and it is pure
    # local arithmetic over two stores — so STALE/FAILED is real, never a network blip.
    # warn_days 4 (not 2) so a Friday run does not false-fail on Monday (the 27-Jul lesson).
    {"id": "contribution_ledger", "module": "engines.analysis.contribution_ledger",
     "artifact": "outputs/reports/contribution_ledger.json", "label": "SIP contribution ledger + paused-SIP watchdog",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["assets", "income"]},
    # CORE: the goal is "Rs 25,000/month RECEIVED", and this is the only engine that measures
    # RECEIVED rather than entitlement. Local, deterministic, no network.
    {"id": "dividend_reconcile", "module": "engines.analysis.dividend_reconcile",
     "artifact": "outputs/reports/dividend_reconcile.json", "label": "dividend entitlement -> cash reconciliation",
     "criticality": "core", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["holdings_calendar", "dividend_ledger"]},
    {"id": "capital_allocation", "module": "engines.allocation.capital_allocation",
     "artifact": "outputs/reports/capital_allocation.json", "label": "monthly capital allocation",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["money_cockpit"]},
    {"id": "opportunity_fund", "module": "engines.allocation.opportunity_fund",
     "artifact": "outputs/reports/opportunity_fund.json", "label": "opportunity-fund deploy gate",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["forward_test_verdict", "deep_value_alert"]},
    {"id": "allocation_policy", "module": "engines.allocation.allocation_policy",
     "artifact": "outputs/reports/allocation_policy.json", "label": "allocation policy (locked)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": ["goal_timeline"]},
    {"id": "position_sizing_policy", "module": "engines.allocation.position_sizing_policy",
     "artifact": "outputs/reports/position_sizing_policy.json", "label": "position-sizing policy",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["allocation_policy", "dip_hold_oos"]},
    {"id": "profit_booking_policy", "module": "engines.allocation.profit_booking_policy",
     "artifact": "outputs/reports/profit_booking_policy.json", "label": "profit-booking policy",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["position_sizing_policy"]},
    {"id": "cash_management_policy", "module": "engines.allocation.cash_management_policy",
     "artifact": "outputs/reports/cash_management_policy.json", "label": "cash-management policy",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    {"id": "tax_checklist", "module": "engines.allocation.tax_checklist",
     "artifact": "outputs/reports/tax_checklist.json", "label": "tax checklist (15G/LTCG)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 3, "warn_days": 7, "reads": ["mf_leak"]},
    {"id": "cfo_core", "module": "engines.advisor.cfo_core",
     "artifact": "outputs/reports/cfo_advice.json", "label": "CFO brief (deterministic)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["money_cockpit", "capital_allocation", "opportunity_fund"]},
    {"id": "market_intelligence", "module": "engines.intelligence.market_intelligence",
     "artifact": "outputs/reports/market_intelligence.json", "label": "market intelligence (awareness)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["event_radar", "dividend_safety"]},
    {"id": "system_health", "module": "engines.analysis.system_health",
     "artifact": "outputs/reports/system_health.json", "label": "system health self-check",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4, "reads": []},
    # Pre-rendered answer pack for the phone app (28-Aug-2026): computes NOTHING itself, only
    # copies + stamps freshness on numbers already canonical elsewhere, so it inherits their
    # thresholds rather than defining new truth. best_effort: only the phone app reads this,
    # so a stale or failed run must never gate the cron.
    {"id": "answer_pack", "module": "engines.advisor.answer_pack",
     "artifact": "outputs/reports/answer_pack.json", "label": "pre-rendered answer pack (phone app)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 2, "warn_days": 4,
     "reads": ["networth", "dividend_roadmap_tracker", "goal_timeline", "holding_action_engine",
               "position_engine", "dividend_salary_calendar", "holdings_calendar",
               "dip_hold_oos", "forward_test_verdict", "system_health"]},

    # weekly (validators / slow-moving overlays)
    {"id": "passive_benchmark", "module": "engines.analysis.passive_benchmark",
     "artifact": "outputs/reports/benchmark.json", "label": "passive benchmark (vs Nifty)",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": ["holdings"]},
    {"id": "oneday_pop_probe", "module": "engines.validation.oneday_pop_probe",
     "artifact": "outputs/reports/oneday_pop_probe.json", "label": "quick-book net-negative probe",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": []},
    {"id": "band_walkforward", "module": "engines.validation.band_walkforward",
     "artifact": "outputs/reports/band_walkforward_oos.json", "label": "band walk-forward OOS",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": ["probability_bands"]},
    {"id": "black_swan_predictor", "module": "engines.scanning.black_swan_predictor",
     "artifact": "black_swan_alert.json", "label": "black-swan risk overlay",
     "criticality": "best_effort", "cadence": "weekly", "fresh_days": 9, "warn_days": 16, "reads": []},
    # MONTHLY (28-Aug-2026): real inputs (NSE index constituent lists, AMC category
    # membership) reconstitute at most quarterly, so monthly is the honest cadence, not a
    # compromise. best_effort: fetches NSE index CSVs (network-flaky) and is a diversification
    # AWARENESS check, not a KPI/gate — a stale month here should not fail-loud the cron.
    # fresh/warn scaled for a ~30-day cadence (weekly uses 9/16 -> roughly 1.3x/2.3x cadence
    # length; here 35/50 gives room for the cron's own intraday delay window without false-WARN).
    {"id": "lookthrough_overlap", "module": "engines.analysis.lookthrough_overlap",
     "artifact": "outputs/reports/lookthrough_overlap.json", "label": "fund/direct-equity look-through overlap",
     "criticality": "best_effort", "cadence": "monthly", "fresh_days": 35, "warn_days": 50,
     "reads": ["portfolio_risk_engine", "amfi_nav"]},

    # ---- MARKET CONTEXT cache artifacts (Task #3, 13-Jul-2026): pre-built by the daily cron
    # (engines.analysis.market_context) so /valuation /seasonality /scorecard are READ-ONLY
    # (no request-time fetch). All best_effort — valuation uses nsepython/NSE which often blocks
    # on cloud IPs (lenient window so a block doesn't flap STALE); the last-good file persists. ----
    {"id": "valuation", "module": "engines.analysis.market_context",
     "artifact": "outputs/cache/valuation.json", "label": "Nifty valuation context (/valuation)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 4, "warn_days": 10, "reads": []},
    {"id": "seasonality", "module": "engines.analysis.market_context",
     "artifact": "outputs/cache/seasonality.json", "label": "Nifty seasonality (/seasonality)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 3, "warn_days": 7, "reads": []},
    {"id": "scorecard", "module": "engines.analysis.market_context",
     "artifact": "outputs/cache/scorecard.json", "label": "timing-theory scorecard (/scorecard)",
     "criticality": "best_effort", "cadence": "daily", "fresh_days": 3, "warn_days": 7, "reads": []},
]


# ------------------------------------------------- frozen evidence artifacts (11-Sep-2026)
# Committed research artifacts that are TERMINAL: a one-off out-of-sample run produced them,
# NOTHING in this repo regenerates them, and a decision engine now depends on their CONTENT.
#
# They are deliberately NOT in ENGINES. An ENGINES row promises (a) an importable producer
# module and (b) a cron step that rewrites the file, and it asserts health by AGE. None of that
# is true here, and giving a frozen file a cadence would park it at permanently "STALE" on the
# dashboard -- a false alarm, not a signal (and alarm fatigue is how real alarms get ignored).
# The honest monitor for a frozen artifact is EXISTENCE + SHAPE, which
# engines/testing/test_engine_registry_sync.py enforces from this list.
#
# WHY THIS LIST EXISTS: dip_steelman.json is the SOLE evidence behind falsification veto 1 on
# the real-money gate (engines/validation/forward_test_verdict.FALSIFICATION_EVIDENCE). That veto
# is DERIVED from the file, never hardcoded -- by design, so a new passing OOS artifact lifts it
# with no code edit. The price of that design is that DELETING the file also removes the veto's
# evidence: the gate then reports UNCHECKED instead of vetoed (correct per Rule #30, but quiet).
# Nothing watched the file itself. This is the registration half of closing that hole; the
# alerting half is a separate change.
#
# Field reference (per evidence artifact):
#   id             stable key, unique across ENGINES ids too.
#   artifact       repo-relative committed path.
#   label          human label.
#   cadence        always "frozen" -- age is NOT a decay signal here. Do NOT add
#                  fresh_days/warn_days, and do NOT put these in watched().
#   frozen_on      the date the artifact was generated (from its own `generated` field). A NEWER
#                  regeneration is fine; going backwards or blank is drift.
#   producer       None -- no module in this repo regenerates it (verified 11-Sep-2026: every
#                  reference to the path is a reader or a doc comment).
#   consumed_by    files that must keep reading it; if a consumer silently stops, say so.
#   required_keys  top-level keys the consumers depend on.
#   row_keys       keys every row in `rows` must carry (the exact fields the veto reads).
EVIDENCE_ARTIFACTS: list[dict] = [
    {"id": "dip_steelman",
     "artifact": "outputs/reports/dip_steelman.json",
     "label": "dip-hold falsification evidence (real-money gate veto 1)",
     "cadence": "frozen", "frozen_on": "2026-06-26", "producer": None,
     "consumed_by": ["engines/validation/forward_test_verdict.py", "shared/strategy_lab.py"],
     "required_keys": ["generated", "rows"],
     "row_keys": ["target", "dip_beats_random"],
     "why": ("trade-level paired test of the dip entry against a matched RANDOM entry; "
             "forward_test_verdict reads rows[*].dip_beats_random to decide veto 1. The guard "
             "checks the file is present and correctly shaped -- never what it concludes: "
             "pinning a conclusion into a test would freeze a scientific result that only new "
             "out-of-sample evidence may overturn (Rule #65).")},
]


# ----------------------------------------------------------------- lookups
def all_engines() -> list[dict]:
    """The full registry (list of metadata dicts)."""
    return list(ENGINES)


def by_id(engine_id: str) -> dict | None:
    return next((e for e in ENGINES if e["id"] == engine_id), None)


def core_ids() -> set[str]:
    return {e["id"] for e in ENGINES if e.get("criticality") == "core"}


def watched() -> list[dict]:
    """Engines that have a committed artifact whose freshness we track (for system_health)."""
    return [e for e in ENGINES if e.get("artifact")]


def evidence_artifacts() -> list[dict]:
    """Frozen evidence artifacts (see EVIDENCE_ARTIFACTS).

    Deliberately NOT part of all_engines()/watched(): they have no producer and no cadence, so
    they are existence/shape-monitored, never aged. Keeping them out of watched() is what stops a
    frozen file from showing up as a permanent STALE row in system_health.
    """
    return list(EVIDENCE_ARTIFACTS)


def evidence_by_id(evidence_id: str) -> dict | None:
    return next((e for e in EVIDENCE_ARTIFACTS if e["id"] == evidence_id), None)
