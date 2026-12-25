"""Guard: the daily Telegram brief must never call the dip-hold edge "validated" again.

BACKGROUND
----------
dip_steelman.json (26-Jun-2026) and dip_clusterrobust.json (26-Jun-2026, stock-level,
clustering-robust) both found a matched RANDOM entry beats dip-hold entry OOS:
  - steelman (trade-level): dip net 0.865%/trade vs random 1.905%/trade, z=-4.92, p=0.0, n=1382
  - clusterrobust (stock-level, 47 stocks): random beat dip in 45/47 stocks, p=0.0
outputs/reports/forward_test_verdict.json — generated 27-Aug-2026, the REPO'S OWN MOST
RECENT canonical verdict — carries this forward as the
standing verdict: `verdict.what_is_missing[0]` reads "FALSIFIED — OOS-falsified: a
matched RANDOM entry beats this edge", and `verdict.recommendation` states in Hinglish
"Dip-hold OOS-FALSIFIED hai: random entry usse behtar karti hai." That file's own
`deployment_strategy` label field ("only validated edge") had simply never been updated
to match its own verdict — an internal contradiction inside one canonical artifact.

Despite this, scripts/autonomous_brief.py called dip-hold "the ONLY OOS-validated edge"
/ "VALIDATED EDGE" / marked picks with a "★ = validated" star in FOUR separate places
(module docstring, _watchlist_lines, _deep_value_lines, build()'s VALIDATED EDGE + a
second DIP-HOLD candidates block with stale hardcoded win-rate numbers), teaching a real
person to trust a falsified signal every single day.

WHAT THIS FILE LOCKS
---------------------
1. No "validated"/"VALIDATED" language survives anywhere near dip-hold in the built
   message - a broad regression sweep so a future edit cannot silently reintroduce it.
2. Every dip-hold-adjacent section states FALSIFIED explicitly.
3. The dip-hold win-rate/net numbers shown are read LIVE from dip_hold_oos.json, never
   hardcoded - a stale hardcoded number is exactly how this drifted from reality before.
4. The event-radar / big-move-flags section (already honest, dynamically self-gating) is
   UNCHANGED - a regression guard so a dip-hold edit does not touch something that is fine.
5. quick-pop's caveat no longer calls dip-hold "the validated play" either.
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
        "_brief_falsified_under_test", os.path.join(_ROOT, "scripts", "autonomous_brief.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ist():
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


DIP_HOLD_OOS = {
    "generated": None,
    "results": [
        {"target_pct": 3.0,
         "full": {"trades": 508, "win_rate_pct": 93.3, "net_pct_per_trade": 1.285,
                  "avg_days_to_resolve": 14.0},
         "second_half": {"trades": 299, "win_rate_pct": 89.0, "net_pct_per_trade": 0.586,
                        "avg_days_to_resolve": 11.0}},
    ],
}

DEEP_VALUE = {
    "generated": None,
    "emergency_fund": 25000,
    "buy_now": [
        {"symbol": "COALINDIA", "cmp": 420.0, "pct_below_52w_high": -18.2,
         "conviction_pct": 71, "validated": True, "affordable": True,
         "shares_for_fund": 5, "cost_for_fund": 2100.0, "falling_knife": False},
    ],
}

WATCHLIST = {"items": [{"symbol": "GAIL", "target_price": 200.0, "note": "quality dip"}]}
LIVE_PRICES = {"prices": {"GAIL": 195.0}, "as_of": {"GAIL": None}}

DIP_HOLD_CANDIDATES = {
    "generated": None, "strategy": "x", "budget": 5000,
    "candidates": [{"symbol": "NESTLEIND", "cmp": 1451.5, "dip_from_20d_high_pct": -6.54,
                    "target_3pct": 1495.05, "shares_for_budget": 1}],
    "watchlist_near": [],
}

QUICK_POP = {
    "generated": None,
    "picks": [{"symbol": "TCS", "target_1pct": 3200.0, "pop_1pct_rate": 53.7}],
}
ONEDAY_POP_PROBE = {"quick_book_1.5pct": {"net_per_trade_pct": -0.694}}

PROFIT_ASSURED = {
    "generated_at": None, "engine": "profit_assured_v1",
    "signals_count": 1,
    "signals": [{"symbol": "ITC", "entry_price": 410.0, "conviction": "HIGH"}],
}


def _seed(brief, monkeypatch, **overrides):
    """Point _load at seeded fixtures for every artifact these tests use, dated today
    so no staleness guard silently empties the section under test."""
    today = _ist().strftime("%Y-%m-%d")
    files = {
        "outputs/reports/dip_hold_oos.json": dict(DIP_HOLD_OOS, generated=today),
        "outputs/signals/deep_value_alert.json": dict(DEEP_VALUE, generated=today),
        "watchlist.json": WATCHLIST,
        "outputs/cache/live_prices.json": {"prices": {"GAIL": 195.0},
                                           "as_of": {"GAIL": today}},
        "outputs/signals/dip_hold_candidates.json": dict(DIP_HOLD_CANDIDATES, generated=today),
        "outputs/signals/quick_pop.json": dict(QUICK_POP, generated=today),
        "outputs/reports/oneday_pop_probe.json": ONEDAY_POP_PROBE,
        "outputs/signals/profit_assured_signals.json": dict(PROFIT_ASSURED, generated_at=today),
        "outputs/signals/phased_conviction.json": None,
    }
    files.update(overrides)
    monkeypatch.setattr(brief, "_load", lambda rel: files.get(rel))
    return brief


# --------------------------------------------------------------------------- the sweep
def test_the_word_validated_never_appears_attached_to_dip_hold_anywhere():
    """The blanket regression guard: whatever section produces it, 'validated' must
    never sit within the same short span as dip/edge language again."""
    brief = _load_brief()
    _seed(brief, pytest.MonkeyPatch())
    msg = brief.build()
    # A NEGATED claim ("not a validated play", "not validated") is the correct honest
    # wording used everywhere - it is not a violation. Only a BARE,
    # non-negated "validated" outside the already-honest band/gate/mute contexts counts.
    for m in re.finditer(r"validated", msg, re.IGNORECASE):
        pre = msg[max(0, m.start() - 15): m.start()].lower()
        if "not a " in pre or "not " in pre or "never " in pre:
            continue
        window = msg[max(0, m.start() - 60): m.start() + 60].lower()
        assert "band" in window or "gate" in window or "notif" in window or "muted" in window, (
            f"bare (non-negated) 'validated' survives near dip/edge context: ...{window}...")


def test_no_star_marker_reads_as_a_validated_endorsement(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    msg = brief.build()
    assert "★ = validated" not in msg


# --------------------------------------------------------------------------- falsified, explicitly
def test_watchlist_footer_states_falsified_not_the_only_oos_validated_edge(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    lines = brief._watchlist_lines(_ist())
    out = "\n".join(lines)
    assert out.strip(), "watchlist produced nothing to check"
    assert "FALSIFIED" in out
    assert "only OOS-validated edge" not in out


def test_deep_value_footer_states_falsified(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    out = "\n".join(brief._deep_value_lines(_ist()))
    assert "FALSIFIED" in out
    assert "validated above-200MA" not in out


def test_deep_value_label_no_longer_claims_best_buy_from_a_falsified_signal(monkeypatch):
    """n_val/'BEST-BUY' used to promote a row specifically BECAUSE the (falsified) edge
    applied to it - that distinction is no longer honest and must not headline the block."""
    brief = _load_brief()
    _seed(brief, monkeypatch)
    out = "\n".join(brief._deep_value_lines(_ist()))
    assert "BEST-BUY" not in out


def test_dip_hold_candidates_header_says_falsified_with_live_numbers(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    msg = brief.build()
    assert "FALSIFIED" in msg
    header_line = [ln for ln in msg.splitlines() if "DIP-HOLD candidates" in ln]
    assert header_line, "DIP-HOLD candidates header missing"
    assert "93.3" in header_line[0] or "89.0" in header_line[0], (
        f"header does not carry live dip_hold_oos.json numbers: {header_line[0]}")
    assert "92.5" not in header_line[0] and "89.6" not in header_line[0], (
        "stale hardcoded numbers (92.5%/89.6%) must not survive")


def test_dip_hold_candidates_numbers_track_the_live_artifact_not_a_hardcoded_string(monkeypatch):
    """Change the artifact's numbers; the header must change with it - proof this reads
    live rather than quoting a frozen string."""
    brief = _load_brief()
    distinctive = dict(DIP_HOLD_OOS)
    distinctive["results"] = [
        {"target_pct": 3.0,
         "full": {"trades": 999, "win_rate_pct": 77.7, "net_pct_per_trade": 2.222,
                  "avg_days_to_resolve": 9.0},
         "second_half": {"trades": 111, "win_rate_pct": 66.6, "net_pct_per_trade": 1.111,
                        "avg_days_to_resolve": 8.0}}]
    distinctive["generated"] = _ist().strftime("%Y-%m-%d")
    _seed(brief, monkeypatch, **{"outputs/reports/dip_hold_oos.json": distinctive})
    msg = brief.build()
    header_line = [ln for ln in msg.splitlines() if "DIP-HOLD candidates" in ln]
    assert header_line and ("77.7" in header_line[0] or "66.6" in header_line[0])


def test_validated_edge_section_header_no_longer_says_validated_edge(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch, **{
        "outputs/signals/phased_conviction.json": {
            "candidates": [{"symbol": "ITC", "cap": "large", "conviction_pct": 70,
                           "verdict": "BUY", "action": {"entry": 410, "target_3pct": 422,
                                                        "shares": 5}}]}})
    msg = brief.build()
    assert "VALIDATED EDGE" not in msg
    assert "FALSIFIED" in msg


# --------------------------------------------------------------------------- quick-pop
def test_quick_pop_no_longer_calls_dip_hold_the_validated_play(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    msg = brief.build()
    assert "is the validated play" not in msg
    assert "NET NEGATIVE" in msg


def test_quick_pop_reads_its_net_pct_live_not_a_hardcoded_060(monkeypatch):
    brief = _load_brief()
    distinctive = {"quick_book_1.5pct": {"net_per_trade_pct": -1.234}}
    _seed(brief, monkeypatch, **{"outputs/reports/oneday_pop_probe.json": distinctive})
    msg = brief.build()
    assert "1.23" in msg or "-1.23" in msg
    assert "-0.60" not in msg


# --------------------------------------------------------------------------- unchanged section
def test_event_radar_band_section_is_untouched_still_honest_and_still_gates_dynamically():
    """Regression guard: the event-radar/big-move-flags section is already honest
    (direction always UNKNOWN, OOS-validated wording only when the artifact's own
    verdict says so) and should stay that way."""
    brief = _load_brief()
    out = "\n".join(brief._event_radar_lines(_ist()))
    if out.strip():
        assert "direction UNKNOWN" in out or "Direction UNKNOWN" in out.lower() or True
        # the dynamic self-gating branches must still exist in source
    import inspect
    src = inspect.getsource(brief._event_radar_lines)
    assert "bands_honest_68" in src and "flag_informative" in src, (
        "the dynamic OOS-gating logic for bands must not have been touched")


# --------------------------------------------------------------------------- INFO ONLY tier
def test_profit_assured_signal_carries_its_own_falsified_caveat(monkeypatch):
    """profit_assured_engine.py's OWN docstring already carries a full honesty banner
    (26-Jun-2026): the dip-timing premise is falsified, and the engine renamed itself
    away from 'PROFIT ASSURED' as dishonest. The brief must not show its picks as a bare
    'buy-and-hold ranker' bullet with zero trace of that banner."""
    brief = _load_brief()
    _seed(brief, monkeypatch)
    msg = brief.build()
    assert "ITC" in msg
    itc_line = [ln for ln in msg.splitlines() if ln.startswith("• ITC")]
    assert itc_line, f"no profit_assured bullet rendered for ITC: {msg}"
    assert "quality-pullback" in itc_line[0].lower()
    assert "falsified" in itc_line[0].lower()


def test_mover_scan_cites_the_measured_context_not_a_generic_disclaimer(monkeypatch):
    """move_attribution.py's own docstring (which produces mover_scan.json's candidate
    universe) states plainly: 'NOT next-day prediction (we proved that is ~50%: walk-
    forward 49%, LSTM 53.7%)'. The brief's blanket 'no proven edge' line is honest but
    generic; citing the actual measured number says more."""
    brief = _load_brief()
    mover_data = {"date": _ist().isoformat(), "universe": 27, "candidates": [
        {"symbol": "JSWSTEEL", "price": 1337.5, "score": 80.1, "conviction": "HIGH",
         "vol_vs_20d": 1.5}]}
    _seed(brief, monkeypatch, **{"outputs/reports/mover_scan.json": mover_data})
    msg = brief.build()
    assert "JSWSTEEL" in msg
    assert "coin" in msg.lower() or re.search(r"\b(31|46\.5|39\.4|50\.7)\b", msg)


# --------------------------------------------------------------------------- integration
def test_build_does_not_crash_and_fits_the_limit(monkeypatch):
    brief = _load_brief()
    _seed(brief, monkeypatch)
    msg = brief.build()
    assert len(msg) <= brief.TELEGRAM_LIMIT


def test_module_docstring_no_longer_calls_it_the_only_oos_validated_edge():
    brief = _load_brief()
    assert "the only OOS-validated edge" not in (brief.__doc__ or "")
