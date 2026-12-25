"""
Tests for scripts/backup_local.py (Backup & Recovery).

Verifies the snapshot copies every present irreplaceable file, skips absent ones without
error, preserves content, and writes a MANIFEST — using a temp source root (no real data
touched). Deterministic via an injected timestamp.
"""
import os
import sys
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_SCRIPTS = os.path.join(_ROOT, "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import backup_local  # noqa: E402


def test_backup_copies_present_skips_absent(tmp_path):
    src = tmp_path / "repo"
    src.mkdir()
    (src / "holdings.json").write_text('{"lots": 1}', encoding="utf-8")
    (src / ".app_secrets.json").write_text("hash", encoding="utf-8")  # the never-in-git file
    # capital_store.json / assets.json / etc. intentionally absent

    dest = backup_local.make_backup(
        root=str(src), backup_dir=str(tmp_path / "backups"),
        now=datetime(2026, 7, 1, 12, 0, 0))

    assert dest.endswith("2026-07-01_120000")
    assert os.path.isfile(os.path.join(dest, "holdings.json"))
    # .app_secrets.json must NOT be copied: backup_local deliberately refuses to write a
    # credential store into a plain dated folder (scripts/backup_local.py EXCLUDED). This
    # assertion used to demand the opposite and was left behind when that changed — a test
    # that would have failed the moment the safer behaviour shipped.
    assert not os.path.isfile(os.path.join(dest, ".app_secrets.json"))
    assert os.path.isfile(os.path.join(dest, "MANIFEST.txt"))
    # absent files must NOT be created (and must not raise)
    assert not os.path.isfile(os.path.join(dest, "capital_store.json"))
    # content preserved byte-for-byte
    assert open(os.path.join(dest, "holdings.json"), encoding="utf-8").read() == '{"lots": 1}'
    # manifest records both saved and missing
    man = open(os.path.join(dest, "MANIFEST.txt"), encoding="utf-8").read()
    assert "holdings.json" in man and "capital_store.json" in man
    # and the skip is DISCLOSED, not silent — the reader must be able to see that the
    # secret store was left out on purpose rather than lost (Rule #30).
    assert ".app_secrets.json" in man


def test_backup_empty_source_still_writes_manifest(tmp_path):
    dest = backup_local.make_backup(
        root=str(tmp_path / "empty"), backup_dir=str(tmp_path / "b"),
        now=datetime(2026, 7, 1, 0, 0, 0))
    assert os.path.isfile(os.path.join(dest, "MANIFEST.txt"))
    assert not os.path.isfile(os.path.join(dest, "holdings.json"))
