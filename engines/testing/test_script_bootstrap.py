"""
Guard — every engine the cron runs as a SCRIPT must import cleanly that way.

The cron invokes engines as `python engines/<area>/<name>.py`. Python then puts the
SCRIPT'S OWN DIRECTORY on sys.path[0] — NOT the repo root — so a module-level
`from shared...` / `from engines...` import fails with ModuleNotFoundError unless the file
first inserts the repo root itself.

This has broken twice, and both times the normal test suite stayed green because
pytest already has the repo root on sys.path:
  * `from shared.paths import write_json` was added to ~55 modules, 13 of which imported it
    before (or without) their bootstrap;
  * `from shared.market_data import ...` and `shared.holdings_store` were added to more.
A `python -c "...exec_module..."` check does NOT catch it either, because `python -c` puts
CWD on sys.path. Only a static check (or a real script run) does.
"""
import ast
import glob
import os

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PKGS = ("shared", "engines", "app")


def _scan(rel):
    """(first module-level package-import line, first sys.path bootstrap line, is_script)."""
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as f:
        src = f.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None, None, False
    first_import = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.col_offset == 0 and node.module:
            if node.module.split(".")[0] in _PKGS:
                if first_import is None or node.lineno < first_import:
                    first_import = node.lineno
    boot = None
    for i, line in enumerate(src.split("\n"), 1):
        if "sys.path.insert" in line or "sys.path.append" in line:
            boot = i
            break
    return first_import, boot, ("__main__" in src)


def _candidates():
    out = []
    for pat in ("engines/**/*.py", "shared/*.py", "scripts/*.py"):
        for p in glob.glob(os.path.join(_ROOT, pat), recursive=True):
            rel = os.path.relpath(p, _ROOT).replace("\\", "/")
            if "/archive/" in rel or "/testing/" in rel or rel.endswith("__init__.py"):
                continue
            out.append(rel)
    return sorted(out)


def test_runnable_modules_bootstrap_before_package_imports():
    """Any file with a __main__ block (i.e. runnable via `python <file>.py`) that imports
    shared/engines at module level MUST insert the repo root on sys.path first."""
    offenders = []
    for rel in _candidates():
        first_import, boot, is_script = _scan(rel)
        if first_import is None or not is_script:
            continue
        if boot is None:
            offenders.append(f"{rel}: package import at L{first_import}, NO sys.path bootstrap")
        elif boot > first_import:
            offenders.append(f"{rel}: package import at L{first_import} precedes bootstrap at L{boot}")
    assert not offenders, (
        "these run as scripts in the cron and would die with ModuleNotFoundError:\n"
        + "\n".join(offenders))


def test_bootstrap_points_at_the_repo_root():
    """A bootstrap that resolves to the wrong depth is worse than none — it silently
    puts a subdirectory on sys.path and the import still fails."""
    wrong = []
    for rel in _candidates():
        first_import, boot, is_script = _scan(rel)
        if not is_script or boot is None or first_import is None:
            continue
        depth = rel.count("/")                       # engines/a/b.py -> 2, shared/x.py -> 1
        with open(os.path.join(_ROOT, rel), encoding="utf-8") as f:
            head = "\n".join(f.read().split("\n")[:boot + 2])
        if "dirname(__file__)" not in head and "dirname(_os.path.abspath(__file__))" not in head:
            continue                                  # non-standard form; skip rather than guess
        if head.count('".."') + head.count("'..'") != depth:
            wrong.append(f"{rel}: bootstrap climbs the wrong number of levels (needs {depth})")
    assert not wrong, "mis-levelled sys.path bootstraps:\n" + "\n".join(wrong)
