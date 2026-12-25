"""
Tests for shared.paths.write_json — the atomic JSON writer (Backlog Item #2).

The whole point: a crash/timeout mid-write must leave the ORIGINAL file intact, never a
truncated/zeroed canonical KPI that the cron would then commit as truth.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import write_json


def test_roundtrip(tmp_path):
    p = tmp_path / "x.json"
    write_json(p, {"a": 1, "b": [1, 2, 3]})
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": 1, "b": [1, 2, 3]}


def test_creates_parent_dir(tmp_path):
    p = tmp_path / "sub" / "deep" / "y.json"
    write_json(p, {"ok": True})
    assert p.exists()


def test_overwrite_is_clean(tmp_path):
    p = tmp_path / "z.json"
    write_json(p, {"v": 1})
    write_json(p, {"v": 2})
    assert json.loads(p.read_text(encoding="utf-8")) == {"v": 2}
    # no leftover temp
    assert not (tmp_path / "z.json.tmp").exists()


def test_default_str_serializes_nonjson(tmp_path):
    from datetime import date
    p = tmp_path / "d.json"
    write_json(p, {"d": date(2026, 6, 29)})
    assert "2026-06-29" in p.read_text(encoding="utf-8")


def test_atomic_original_intact_on_crash(tmp_path, monkeypatch):
    """The decisive test: if os.replace fails (simulating a crash AFTER the temp write
    but BEFORE the atomic swap), the original file must be UNCHANGED — not half-written."""
    p = tmp_path / "kpi.json"
    write_json(p, {"monthly_dividend": "original_correct_value"})

    def boom(src, dst):
        raise OSError("simulated crash before atomic replace")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write_json(p, {"monthly_dividend": "CORRUPT_HALF_WRITE"})

    # original KPI is intact — never the corrupt value
    assert json.loads(p.read_text(encoding="utf-8")) == {"monthly_dividend": "original_correct_value"}
