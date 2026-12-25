"""
F1 guard — `multi_source_data_engine` stays archived.

WHAT WAS DONE (19-Jul-2026)
---------------------------
`shared/multi_source_data_engine.py` (353 lines, 2 raw `yf.Ticker(...).history(...)`
fetches at lines 215 and 254, 13 broad `except Exception` handlers and 0 bare `except:`)
had ZERO runtime importers: the only two references in the tree were `shared/__init__.py`'s
own docstring — the module list and the import-convention example — never an actual import.
It was absent from `shared/engine_registry.py`, `ci.yml`'s import smoke and
`autonomous_daily.yml`. It was moved to `archive/shared/`, matching the convention already
set by `holiday_auto_updater` and `smart_data_fetcher`.

(`docs/RELEASE_CHECKLIST.md` claims "bare `except:` ... (7)" in this module. Measured on the
archived file: 0 bare `except:`, 13 `except Exception`.)

WHY THIS TEST EXISTS (it is not ceremony — it closes a live loophole)
---------------------------------------------------------------------
`test_no_raw_market_fetch.py` is a pure ratchet whose ALLOWLIST still carries
`"shared/multi_source_data_engine.py": 2`. That entry is harmless by design while the file
is gone (a missing file cannot contain a call), and the C2 migration owns cleaning it up.
But it is a *cap keyed on a path*: restoring the module at that exact path would bring back
its 2 raw fetches and the ratchet would pass them. This test makes the resurrection itself
the failure, so the boundary (`shared/market_data.py`) stays the only door regardless of
when that allowlist entry is pruned.

WHY THE ARCHIVE ASSERTION IS GATED
----------------------------------
This repository has no `archive/` folder: retired code stays in the author's private tree. The
archive check therefore runs only where `archive/` exists. The other two assertions hold in
both trees and stay unconditional.
"""
import os

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

_LIVE = "shared/multi_source_data_engine.py"
_ARCHIVED = "archive/shared/multi_source_data_engine.py"


def test_module_is_not_in_the_live_tree():
    """Resurrecting it under shared/ re-opens a raw-fetch path the C2 allowlist still caps."""
    assert not os.path.exists(os.path.join(_ROOT, _LIVE)), (
        f"{_LIVE} is back in the live tree. It was archived because it had zero importers "
        f"and 2 raw yf.Ticker().history() calls. If it is genuinely needed again, route its "
        f"bar fetches through shared.market_data.fetch_history and drop the stale "
        f"'{_LIVE}' entry from test_no_raw_market_fetch.ALLOWLIST — do not rely on that cap."
    )


def test_module_was_archived_not_deleted():
    """The repo's convention is archive-don't-delete; the history must stay readable."""
    if not os.path.isdir(os.path.join(_ROOT, "archive")):
        pytest.skip(
            "no archive/ folder in this checkout; retired code stays in the "
            "author's private tree"
        )
    assert os.path.exists(os.path.join(_ROOT, _ARCHIVED)), (
        f"{_ARCHIVED} is missing — the module should have been MOVED to archive/shared/, "
        f"not hard-deleted (same convention as holiday_auto_updater / smart_data_fetcher)."
    )


def test_shared_package_docstring_no_longer_advertises_it():
    """`shared/__init__.py` was the module's only two references; both had to go, otherwise
    the next raw-fetch search keeps rediscovering a module that does not exist."""
    with open(os.path.join(_ROOT, "shared", "__init__.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert "multi_source_data_engine" not in src
    assert "get_sector_momentum" not in src
