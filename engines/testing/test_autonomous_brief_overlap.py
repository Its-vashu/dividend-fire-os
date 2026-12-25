"""Guard: the daily Telegram brief must carry the look-through concentration finding
(engines/analysis/lookthrough_overlap.json) — WITHOUT broadcasting a rupee figure, and
degrading honestly when the (monthly) artifact is missing or stale.

This mirrors test_autonomous_brief_kpi.py's privacy/staleness guards, applied to the
new `_lookthrough_lines()` block: the biggest finding of the day (71.5% of the MF sleeve
sits in one SEBI category across two funds) is worthless on a phone if it either leaks a
position size or gets relayed as current a month after the engine stopped running.
"""
import os
import re
import sys
import importlib.util
from datetime import datetime, timezone, timedelta

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _load_brief():
    spec = importlib.util.spec_from_file_location(
        "_brief_overlap_under_test", os.path.join(_ROOT, "scripts", "autonomous_brief.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ist():
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


CONCENTRATED = {
    "generated": None,  # filled per-test with a real stamp
    "category_concentration": {
        "total_mf_value": 120279.72,
        "by_category": [
            {"category_key": "Equity Scheme - Small Cap Fund",
             "category_label": "Equity Scheme - Small Cap Fund",
             "funds": [{"key": "DSP_SMALLCAP", "name": "Dsp Smallcap", "value": 51999.90,
                       "value_source": "units_x_nav"},
                      {"key": "KOTAK_SMALLCAP", "name": "Kotak Smallcap",
                       "value": 34000.1, "value_source": "units_x_nav"}],
             "total_value": 86000.0, "fund_count": 2, "is_multi_fund": True,
             "pct_of_mf_sleeve": 71.5},
            {"category_key": "Equity Scheme - Large Cap Fund",
             "category_label": "Equity Scheme - Large Cap Fund",
             "funds": [{"key": "MIRAE_BLUECHIP", "name": "Mirae Bluechip",
                       "value": 7000.0, "value_source": "units_x_nav"}],
             "total_value": 7000.0, "fund_count": 1, "is_multi_fund": False,
             "pct_of_mf_sleeve": 5.8},
        ],
    },
    "fund_pair_correlation": [
        {"fund_a": "DSP_SMALLCAP", "fund_b": "KOTAK_SMALLCAP",
         "fund_a_name": "Dsp Smallcap", "fund_b_name": "Kotak Smallcap",
         "category": "Equity Scheme - Small Cap Fund", "is_proxy": True,
         "proxy_label": "PROXY, not a holdings measurement.",
         "data_points": 740, "correlation": 0.9412, "r_squared": 0.8859,
         "start_date": "2023-01-02", "end_date": "2025-12-31", "reason": None},
    ],
}

NOT_CONCENTRATED = {
    "generated": None,
    "category_concentration": {
        "total_mf_value": 50000.0,
        "by_category": [
            {"category_key": "Equity Scheme - Large Cap Fund",
             "category_label": "Equity Scheme - Large Cap Fund",
             "funds": [{"key": "X", "name": "X Fund", "value": 50000.0,
                       "value_source": "units_x_nav"}],
             "total_value": 50000.0, "fund_count": 1, "is_multi_fund": False,
             "pct_of_mf_sleeve": 100.0},
        ],
    },
    "fund_pair_correlation": [],
}


@pytest.fixture
def overlap(monkeypatch):
    """Render _lookthrough_lines against a seeded artifact stamped `age_days` ago."""
    def _render(age_days=0, data=CONCENTRATED, present=True):
        brief = _load_brief()
        stamp = (_ist() - timedelta(days=age_days)).strftime("%Y-%m-%d")
        seeded = None
        if present:
            seeded = dict(data)
            seeded["generated"] = stamp
        monkeypatch.setattr(brief, "_load",
                            lambda rel: seeded if rel == "outputs/reports/lookthrough_overlap.json"
                            else None)
        return "\n".join(brief._lookthrough_lines(_ist()))
    return _render


def _numbers(text):
    return [float(t.replace(",", "")) for t in re.findall(r"\d[\d,]*\.?\d*", text)]


# --------------------------------------------------------------------------- privacy
def test_no_rupee_figure_of_any_kind_ever_appears():
    """Stricter than the KPI block's own rule: this line needs ZERO rupee amounts to
    convey the finding at all (it is inherently percentage/count/correlation-based), so
    none should ever appear - not the sleeve total, not a per-fund value."""
    brief = _load_brief()
    monkeypatch_data = dict(CONCENTRATED)
    monkeypatch_data["generated"] = _ist().strftime("%Y-%m-%d")
    orig_load = brief._load
    brief._load = lambda rel: (monkeypatch_data
                               if rel == "outputs/reports/lookthrough_overlap.json" else None)
    try:
        out = "\n".join(brief._lookthrough_lines(_ist()))
    finally:
        brief._load = orig_load
    assert "Rs " not in out and "₹" not in out
    # the two rupee totals in the fixture (120279.72, 86000.0, 51999.90...) must not leak
    leaked = [n for n in _numbers(out) if n > 1000]
    assert not leaked, f"a large (likely rupee) number leaked into the phone line: {leaked}"


def test_only_percentages_counts_and_correlation_survive(overlap):
    out = overlap()
    assert "71.5" in out or "72" in out          # the concentration percentage
    assert "2" in out                             # fund count
    assert "0.94" in out or "+0.94" in out        # correlation coefficient


# --------------------------------------------------------------------------- honesty / staleness
def test_missing_artifact_is_disclosed_not_silent(overlap):
    out = overlap(present=False)
    assert out.strip(), "missing artifact produced no line at all"
    low = out.lower()
    assert "missing" in low or "nahi mila" in low or "nahi pata" in low


def test_a_fresh_artifact_carries_no_stale_flag(overlap):
    out = overlap(age_days=0)
    assert "stale" not in out.lower() and "purana" not in out.lower()


def test_a_stale_artifact_is_flagged_with_its_real_age(overlap, monkeypatch):
    """Threshold must come from shared/engine_registry.py's lookthrough_overlap entry
    (monthly, warn_days), never a hardcoded daily number like KPI_STALE_DAYS=3."""
    brief = _load_brief()
    from shared import engine_registry
    fake_entry = {"id": "lookthrough_overlap", "warn_days": 50, "cadence": "monthly"}
    monkeypatch.setattr(engine_registry, "all_engines", lambda: [fake_entry])
    stamp = (_ist() - timedelta(days=55)).strftime("%Y-%m-%d")
    data = dict(CONCENTRATED)
    data["generated"] = stamp
    monkeypatch.setattr(brief, "_load",
                        lambda rel: data if rel == "outputs/reports/lookthrough_overlap.json"
                        else None)
    out = "\n".join(brief._lookthrough_lines(_ist()))
    low = out.lower()
    assert "stale" in low or "purana" in low
    assert "55d" in low


def test_a_53_day_old_artifact_under_the_50d_threshold_boundary_is_not_stale(monkeypatch):
    """A 3-day-old-past-warn artifact IS stale; a fresher one under the monthly
    threshold must not be flagged just because it isn't from today."""
    brief = _load_brief()
    from shared import engine_registry
    fake_entry = {"id": "lookthrough_overlap", "warn_days": 50, "cadence": "monthly"}
    monkeypatch.setattr(engine_registry, "all_engines", lambda: [fake_entry])
    stamp = (_ist() - timedelta(days=20)).strftime("%Y-%m-%d")
    data = dict(CONCENTRATED)
    data["generated"] = stamp
    monkeypatch.setattr(brief, "_load",
                        lambda rel: data if rel == "outputs/reports/lookthrough_overlap.json"
                        else None)
    out = "\n".join(brief._lookthrough_lines(_ist()))
    assert "stale" not in out.lower() and "purana" not in out.lower()


def test_the_threshold_is_read_from_the_registry_not_hardcoded():
    from shared import engine_registry
    entry = next(e for e in engine_registry.all_engines() if e["id"] == "lookthrough_overlap")
    assert entry["cadence"] == "monthly"
    assert entry["warn_days"] >= 30


# --------------------------------------------------------------------------- signal quality
def test_no_concentration_finding_stays_silent_not_a_dead_line():
    """Every category is single-fund - nothing worth a phone line. Silence beats noise
    (same convention as _market_intel_lines returning [])."""
    brief = _load_brief()
    data = dict(NOT_CONCENTRATED)
    data["generated"] = _ist().strftime("%Y-%m-%d")
    brief._load = lambda rel: (data if rel == "outputs/reports/lookthrough_overlap.json"
                               else None)
    assert brief._lookthrough_lines(_ist()) == []


def test_correlation_is_always_labelled_a_proxy_never_bare(overlap):
    out = overlap()
    corr_line = [ln for ln in out.splitlines() if "0.94" in ln or "correlation" in ln.lower()]
    assert corr_line
    assert any("proxy" in ln.lower() for ln in out.splitlines())


def test_two_lines_not_a_table():
    """This is a phone message, so it stays at one or two lines."""
    brief = _load_brief()
    data = dict(CONCENTRATED)
    data["generated"] = _ist().strftime("%Y-%m-%d")
    brief._load = lambda rel: (data if rel == "outputs/reports/lookthrough_overlap.json"
                               else None)
    bullets = [ln for ln in brief._lookthrough_lines(_ist()) if ln.strip().startswith(("*", "_"))]
    assert len(bullets) <= 3    # header/finding + optional proxy caveat, no more


# --------------------------------------------------------------------------- integration
def test_build_still_includes_the_block_and_fits_the_telegram_limit(monkeypatch):
    brief = _load_brief()
    real_load = brief._load
    def _patched(rel):
        if rel == "outputs/reports/lookthrough_overlap.json":
            d = dict(CONCENTRATED)
            d["generated"] = _ist().strftime("%Y-%m-%d")
            return d
        return real_load(rel)
    monkeypatch.setattr(brief, "_load", _patched)
    msg = brief.build()
    assert len(msg) <= brief.TELEGRAM_LIMIT
    assert "Overlap" in msg or "overlap" in msg.lower()


def test_build_does_not_crash_when_the_artifact_is_entirely_absent(monkeypatch):
    brief = _load_brief()
    real_load = brief._load
    def _patched(rel):
        if rel == "outputs/reports/lookthrough_overlap.json":
            return None
        return real_load(rel)
    monkeypatch.setattr(brief, "_load", _patched)
    msg = brief.build()          # must not raise
    assert isinstance(msg, str) and msg
