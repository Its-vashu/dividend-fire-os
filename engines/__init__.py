"""
engines/ — package marker for the investment engine modules.

There is NO run_* facade here. The live FastAPI app drives engines through the
adapter in `app/engines.py` (run_master_daily_v2, run_phased_conviction, …), and
the cloud cron (.github/workflows/autonomous_daily.yml) invokes each engine's own
`python engines/<area>/<module>.py` entry point directly. Import the specific
engine module you need, e.g.:

    from engines.prediction import phased_conviction_engine
    from engines.validation import dip_hold_oos

History: a generic `run_*` facade lived here until 22-Jun-2026. It was removed —
it was imported by nothing AND three of its lazy loaders pointed at modules that
no longer exist in the live tree (mega_top50_engine / never_loss_predictor /
conviction_ranker now live only under archive/, as quarantined overfit code). A
future caller is the single source of truth: use app/engines.py, not a facade.
"""
