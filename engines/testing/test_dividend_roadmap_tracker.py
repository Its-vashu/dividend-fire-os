"""Ordering + null-safety regression tests for engines/scanning/dividend_roadmap_tracker.py.

THE DEFECT (found 11-Sep-2026). main() rendered a per-stock console table BEFORE it wrote
its canonical artifact. Two columns in that table formatted values that are legitimately
None — `div_per_share` and `yield_on_cost` are None for any holding whose dividend could not
be established (a delisted ticker, a network blip) — through bare `:>9.2f` / `:>6.2f` specs.
One such holding therefore raised

    TypeError: unsupported format string passed to NoneType.__format__

inside a *cosmetic print*, aborting the run with `write_json(OUTPUT_FILE, ...)` never
reached. outputs/reports/dividend_roadmap.json — the CANONICAL source of the monthly-dividend
KPI (Rule #67), the number the whole project is measured on and the one the daily brief
pushes to the owner's phone — silently froze at its last good value for 8 days while the
cron went red run after run.

Two invariants are locked here:
  1. ORDERING — the canonical write is upstream of all display. A print may never be able to
     cost us an artifact. (Tested behaviourally: force the display to blow up, assert the
     artifact is still on disk and current.)
  2. UNKNOWN STAYS UNKNOWN — a None renders as 'UNKNOWN', never as 0.00 and never as a
     crash (Rule #30: an unknown is never fabricated into a zero).

Network-free: every fetch is stubbed. No production code is changed by this file.
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import engines.scanning.dividend_roadmap_tracker as t


class _FakePrice:
    """Stub yfinance: only the last_price lookup calculate_current_state does."""
    class _T:
        def __init__(self, *_a):
            pass

        @property
        def fast_info(self):
            class _FI:
                last_price = 41.0
            return _FI()

    @staticmethod
    def Ticker(sym):
        return _FakePrice._T(sym)


def _run_main_isolated(monkeypatch, tmp_path, div=(None, None), symbol="DELISTED_DEMO"):
    """Run main() end-to-end against tmp artifact paths with every fetch stubbed.

    `div` is the (value, source) pair fetch_annual_dividend_per_share would return.
    Returns the path the canonical artifact should have been written to.
    """
    out = tmp_path / "dividend_roadmap.json"
    hist = tmp_path / "dividend_roadmap_history.json"
    monkeypatch.setattr(t, "OUTPUT_FILE", str(out))
    monkeypatch.setattr(t, "HISTORY_FILE", str(hist))
    monkeypatch.setattr(t, "yf", _FakePrice)
    value, source = div
    monkeypatch.setattr(t, "fetch_annual_dividend_per_share",
                        lambda sym: (value, source or t.SRC_UNVERIFIED))
    monkeypatch.setattr(t, "load_holdings",
                        lambda: ([{"symbol": symbol, "shares": 1, "avg_price": 55.25}],
                                 "stubbed holdings store"))
    # keep the optional net-worth lookup out of it (deterministic + no file/network reads)
    try:
        import shared.networth as nw
        monkeypatch.setattr(nw, "total_networth", lambda: None, raising=False)
    except Exception:
        pass
    t.main()
    return out


# ----------------------------------------------------------------- the regression itself

def test_artifact_is_still_written_when_a_dividend_is_unknown(monkeypatch, tmp_path):
    """THE regression. A holding with div_per_share None used to kill the run before the
    canonical write. The KPI must survive an unverifiable holding."""
    out = _run_main_isolated(monkeypatch, tmp_path, div=(None, t.SRC_UNVERIFIED))

    assert out.exists(), "canonical artifact was NOT written — the KPI just froze again"
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "current_state" in data and "monthly_dividend" in data["current_state"]
    assert data["_meta"]["artifact_type"] == "canonical"
    # the unknown must be visible in the artifact as an unknown, not as a measured zero
    row = data["current_state"]["per_stock"][0]
    assert row["div_per_share"] is None
    assert row["dividend_verified"] is False
    assert data["dividend_data_quality"]["unverified"] == 1
    assert data["dividend_data_quality"]["is_floor"] is True


def test_unknown_renders_as_the_word_unknown_not_as_zero(monkeypatch, tmp_path, capsys):
    """Rule #30 at the display boundary: absence of evidence must not print as 0.00."""
    _run_main_isolated(monkeypatch, tmp_path, div=(None, t.SRC_UNVERIFIED))
    table = capsys.readouterr().out.split("[DIVIDEND BY STOCK]")[1].split("[MILESTONES]")[0]
    assert "UNKNOWN" in table, f"an unverified dividend must read as UNKNOWN:\n{table}"
    assert "0.00" not in table, f"an unknown was rendered as a fabricated zero:\n{table}"


def test_a_verified_dividend_still_renders_as_a_number(monkeypatch, tmp_path, capsys):
    """The guard must not turn real figures into UNKNOWN — only Nones."""
    out = _run_main_isolated(monkeypatch, tmp_path, div=(19.70, t.SRC_LIVE), symbol="RECLTD")
    table = capsys.readouterr().out.split("[DIVIDEND BY STOCK]")[1].split("[MILESTONES]")[0]
    assert "19.70" in table and "UNKNOWN" not in table
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["current_state"]["annual_dividend"] == 19.70


# ----------------------------------------------------------------- the ordering invariant

def test_display_failure_cannot_destroy_the_artifact(monkeypatch, tmp_path):
    """The structural fix, tested behaviourally: break the display outright and the
    canonical artifact must STILL be on disk and complete. Any future cosmetic fault —
    not just the None one we already know about — is then survivable."""
    def _boom(*_a, **_k):
        raise TypeError("unsupported format string passed to NoneType.__format__")
    monkeypatch.setattr(t, "_fmt_num", _boom)

    out = _run_main_isolated(monkeypatch, tmp_path, div=(19.70, t.SRC_LIVE), symbol="RECLTD")

    assert out.exists(), "a broken print destroyed the canonical KPI artifact"
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["current_state"]["annual_dividend"] == 19.70
    assert data["target_monthly"] == t.TARGET_MONTHLY


def test_history_snapshot_is_also_written_before_display(monkeypatch, tmp_path):
    """save_history_snapshot feeds the trajectory KPI; it was downstream of the table too."""
    def _boom(*_a, **_k):
        raise TypeError("boom")
    monkeypatch.setattr(t, "_fmt_num", _boom)
    _run_main_isolated(monkeypatch, tmp_path, div=(19.70, t.SRC_LIVE), symbol="RECLTD")
    hist = tmp_path / "dividend_roadmap_history.json"
    assert hist.exists(), "history snapshot lost to a display fault"
    assert json.loads(hist.read_text(encoding="utf-8"))["snapshots"], "history written empty"


def test_canonical_write_appears_before_display_in_source():
    """Belt-and-braces against a future refactor quietly moving the write back down."""
    import inspect
    body = inspect.getsource(t.main)
    assert "write_json(OUTPUT_FILE" in body, "main() no longer writes the canonical artifact"
    assert "_display(" in body, "display is expected to live in its own function"
    assert body.index("write_json(OUTPUT_FILE") < body.index("_display("), \
        "the canonical write must stay UPSTREAM of the display call"
    assert "save_history_snapshot(" in body and \
        body.index("save_history_snapshot(") < body.index("_display("), \
        "the history snapshot must stay UPSTREAM of the display call"


# ----------------------------------------------------------------- the formatter itself

def test_fmt_num_renders_unknown_at_full_column_width():
    assert t._fmt_num(None, 9) == "  UNKNOWN"          # width 9, right-aligned
    assert len(t._fmt_num(None, 9)) == 9
    assert t._fmt_num(None, 7, suffix="%") == "UNKNOWN"
    assert len(t._fmt_num(None, 7, suffix="%")) == 7


def test_fmt_num_matches_the_original_numeric_layout():
    # exactly what the old bare specs produced for real numbers — column layout unchanged
    assert t._fmt_num(19.7, 9) == f"{19.7:>9.2f}"
    assert t._fmt_num(5.795, 7, suffix="%") == f"{5.795:>6.2f}%"


def test_fmt_num_never_turns_a_real_zero_into_unknown():
    """A measured zero (feed answered: this company paid nothing) is EVIDENCE and must
    keep printing as 0.00 — only None is unknown."""
    assert t._fmt_num(0.0, 9) == f"{0.0:>9.2f}"
    assert "UNKNOWN" not in t._fmt_num(0.0, 9)


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            if fn.__code__.co_argcount:
                continue   # needs pytest fixtures
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} (excl. fixture tests) passed")
    sys.exit(0 if q == n else 1)
