"""
Path helpers — safe, CWD-independent resolution for data + output files.

Engines historically used bare open('foo.json') which broke when run from a
different CWD (e.g. via cron, GitHub Actions, or `python engines/.../foo.py`).
This module anchors every read/write to the project root, regardless of CWD.

Usage:
    from shared.paths import data_path, output_path

    with open(data_path('portfolio_config.json')) as f: ...
    with open(output_path('signals.json'), 'w') as f: ...
"""

import json
import os
from pathlib import Path

# A1 write-time integrity gate. artifact_integrity is stdlib-only and imports nothing from
# this module, so the dependency stays one-way (paths -> artifact_integrity).
from shared.artifact_integrity import validate_artifact

# shared/paths.py -> shared/ -> <project root>
ROOT_DIR = Path(__file__).parent.parent

# Data files (portfolio_config.json, live_predictions.json, etc.) live at root
DATA_DIR = ROOT_DIR

# Generated outputs are organized under outputs/<subdir>/
OUTPUTS_DIR = ROOT_DIR / 'outputs'


def data_path(filename):
    """Resolve a data file (read or write) at the project root.

    Returns a pathlib.Path so callers can still str() it or pass to open().
    """
    return DATA_DIR / filename


def output_path(filename, subdir='signals'):
    """Resolve an output artifact under outputs/<subdir>/.

    Creates the subdir on demand so callers don't have to mkdir themselves.
    """
    target_dir = OUTPUTS_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / filename


def write_json(path, obj, *, indent=2, default=str, fsync=True,
               validate=True, required=None, allow_empty=None):
    """Atomically write `obj` as JSON to `path`, AFTER an integrity check (A1).

    Two guarantees:

    1. INTEGRITY (A1, 15-Jul-2026) — `obj` is validated BEFORE anything is written
       (`shared.artifact_integrity`): no NaN/Infinity, no empty/scalar top level, required
       fields present. On failure it raises ArtifactIntegrityError having written nothing,
       so the last known-good artifact survives. `json.dump` also runs with
       `allow_nan=False`, so even a bypassed validator can never emit the non-spec `NaN`
       token that silently round-tripped through our stack in the 11-Jul incident.
       Escape hatch: `validate=False` (use only for payloads that are legitimately odd).

    2. ATOMICITY — writes to a temp file IN THE SAME DIRECTORY then os.replace()s it over
       the target, so a crash/timeout mid-write leaves the ORIGINAL file intact — never a
       truncated/zeroed canonical KPI that the cron would then commit as truth. A failed
       write also removes its own .tmp so no half-written debris is left behind.

    `path` may be a str or Path. Returns the resolved str path written.
    Drop-in for `with open(p,"w") as f: json.dump(obj, f, indent=2, default=str)`.
    """
    path = str(path)
    if validate:
        # raises ArtifactIntegrityError before any I/O -> fail-closed, good file untouched
        validate_artifact(obj, path=path, required=required, allow_empty=allow_empty)
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=indent, default=default, allow_nan=False)
            f.flush()
            if fsync:
                os.fsync(f.fileno())  # durable against power-loss, not just crash
        os.replace(tmp, path)  # atomic on the same filesystem (Windows + POSIX)
    except Exception:
        try:
            os.remove(tmp)     # never leave partial debris next to a good artifact
        except OSError:
            pass
        raise
    return path


def read_json(path, default=None):
    """Read JSON from `path`, returning `default` if it is missing or unreadable.

    The sanctioned READER that mirrors write_json — context-managed, so it never leaks a
    file handle (unlike the `json.load(open(path))` idiom that raises ResourceWarning).
    New or touched engine code should use this instead of opening files inline.
    """
    path = str(path)
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default
