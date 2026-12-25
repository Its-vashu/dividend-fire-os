"""
Task #4 — deterministic OFFLINE coverage for the next-day paper tracker (best_effort, registry).
report()/ingest() are pure file-logic (paths redirected to tmp); _resolve() is driven by a
monkeypatched market-data boundary. No live call, and the real committed artifacts are never
touched.

The tracker fetches through shared.market_data.fetch_history
(the validated read boundary) instead of a raw yfinance call, so the fixtures patch
nt.fetch_history. The tests also lock the honesty rule that matters most here — a fetch that
returns None must leave the pick OPEN/PENDING, never LOSS and never EXPIRED. Writing a
fabricated outcome into this ledger would corrupt the very live-forward-test evidence the
Rule #57 gate (60%+ on 30+ RESOLVED signals) is read from.
"""
import json
import pandas as pd
import engines.validation.next_day_paper_tracker as nt


def test_report_computes_per_tf_winrate(monkeypatch, tmp_path):
    monkeypatch.setattr(nt, "REPORT", str(tmp_path / "rep.json"))
    rows = [
        {"tf": "1D", "entry": 100.0, "target": 103.0, "stop": 98.0, "status": "WIN"},
        {"tf": "1D", "entry": 100.0, "target": 103.0, "stop": 98.0, "status": "WIN"},
        {"tf": "1D", "entry": 100.0, "target": 103.0, "stop": 98.0, "status": "LOSS"},
        {"tf": "2D", "entry": 100.0, "target": 105.0, "stop": 97.0, "status": "OPEN"},
    ]
    out = nt.report(rows)
    assert out["total"] == 4
    d = out["by_tf"]["1D"]
    assert d["WIN"] == 2 and d["LOSS"] == 1 and d["resolved"] == 3
    assert d["win_rate_pct"] == 66.7
    assert d["net_after_cost_pct"] == round(3.0 - nt.COST_ROUNDTRIP, 2)
    assert out["by_tf"]["2D"]["win_rate_pct"] is None      # nothing decided yet
    assert (tmp_path / "rep.json").exists()


def test_ingest_appends_and_dedupes(monkeypatch, tmp_path):
    plan = {"generated": "2026-07-10T15:45:00", "all_plans": [
        {"symbol": "COALINDIA", "entry": 400.0, "all_qualifying_tfs": [
            {"tf": "1D", "target_price": 412.0, "stop_price": 392.0, "hold_days": 1}]}]}
    pf = tmp_path / "plan.json"
    pf.write_text(json.dumps(plan), encoding="utf-8")
    led = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(nt, "PLAN_FILE", str(pf))
    monkeypatch.setattr(nt, "LEDGER", str(led))
    assert nt.ingest() == 1
    assert nt.ingest() == 0                                # same (date,symbol,tf) not re-added
    lines = [json.loads(x) for x in led.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines) == 1
    assert lines[0]["symbol"] == "COALINDIA" and lines[0]["status"] == "OPEN"


def _fake_frame(monkeypatch, hi, lo):
    """Patch the validated read boundary with a 2-session frame, capturing the kwargs."""
    idx = pd.date_range("2026-07-11", periods=2)
    df = pd.DataFrame({"High": [hi, hi], "Low": [lo, lo], "Close": [hi, hi]}, index=idx)
    seen = {}

    def fake_fetch(symbol, **kw):
        seen["symbol"] = symbol
        seen.update(kw)
        return df
    monkeypatch.setattr(nt, "fetch_history", fake_fetch)
    return seen


def test_resolve_win(monkeypatch):
    rec = {"symbol": "X", "plan_date": "2026-07-10", "entry": 100.0,
           "target": 103.0, "stop": 98.0, "hold_days": 2}
    _fake_frame(monkeypatch, hi=104.0, lo=101.0)          # high 104 >= 103 target
    assert nt._resolve(rec)["status"] == "WIN"


def test_resolve_loss_checked_first(monkeypatch):
    rec = {"symbol": "X", "plan_date": "2026-07-10", "entry": 100.0,
           "target": 103.0, "stop": 98.0, "hold_days": 2}
    _fake_frame(monkeypatch, hi=102.0, lo=97.0)           # low 97 <= 98 stop (conservative = LOSS)
    assert nt._resolve(rec)["status"] == "LOSS"


# ------------------------------------------------------------- M5: boundary contract
def test_resolve_declares_high_low_close_required(monkeypatch):
    """A window walked for TARGET and STOP touches must declare High/Low/Close required,
    so a bar that is NaN in any of them is dropped at the boundary rather than silently
    read as 'target not touched' / 'stop not touched'."""
    rec = {"symbol": "X", "plan_date": "2026-07-10", "entry": 100.0,
           "target": 103.0, "stop": 98.0, "hold_days": 2}
    seen = _fake_frame(monkeypatch, hi=104.0, lo=101.0)
    nt._resolve(rec)
    assert set(seen["required"]) == {"High", "Low", "Close"}
    assert seen["min_rows"] >= 1
    assert seen["symbol"] == "X"


def test_resolve_returns_none_when_fetch_fails(monkeypatch):
    """M5 CORE HONESTY RULE: fetch_history returning None => UNRESOLVED (None), never a
    fabricated LOSS/EXPIRED. An unfetchable symbol is not a losing trade."""
    rec = {"symbol": "X", "plan_date": "2026-07-10", "entry": 100.0,
           "target": 103.0, "stop": 98.0, "hold_days": 2}
    monkeypatch.setattr(nt, "fetch_history", lambda *a, **k: None)
    assert nt._resolve(rec) is None


def test_check_leaves_pick_open_when_fetch_fails(monkeypatch, tmp_path):
    """End-to-end: an outage during check() must leave the ledger row OPEN and must not
    add a WIN/LOSS/EXPIRED to the evidence counts."""
    led = tmp_path / "ledger.jsonl"
    led.write_text(json.dumps({
        "plan_date": "2026-07-10", "symbol": "X", "tf": "1D", "entry": 100.0,
        "target": 103.0, "stop": 98.0, "hold_days": 1, "status": "OPEN"}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr(nt, "LEDGER", str(led))
    monkeypatch.setattr(nt, "REPORT", str(tmp_path / "rep.json"))
    monkeypatch.setattr(nt, "fetch_history", lambda *a, **k: None)

    out = nt.check()
    row = json.loads(led.read_text(encoding="utf-8").strip())
    assert row["status"] == "OPEN"
    assert "exit_date" not in row and "ret_pct" not in row
    d = out["by_tf"]["1D"]
    assert d["OPEN"] == 1
    assert d["WIN"] == 0 and d["LOSS"] == 0 and d["EXPIRED"] == 0
    assert d["win_rate_pct"] is None            # nothing decided => no win-rate claim
