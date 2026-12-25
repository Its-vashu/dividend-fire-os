"""
ARTIFACT INTEGRITY — the write-time gate that keeps corrupt data out of money-grade artifacts.

WHY THIS EXISTS (incident, 11-Jul-2026)
--------------------------------------
A single NaN close from yfinance flowed through `np.mean()` into `dip_hold_oos.json` —
the dip-hold result file — as the JSON token `NaN`. That token is NOT valid JSON per
spec, but Python is permissive on both ends:

    >>> json.dumps({"x": float("nan")})      # allow_nan=True is the DEFAULT
    '{"x": NaN}'
    >>> json.loads('{"x": NaN}')             # and json.load accepts it straight back
    {'x': nan}

So the corruption round-tripped silently inside our own stack: the cron committed it,
`goal_timeline`'s ladder and `position_sizing_policy` consumed `nan`, produced `nan`, and
crashed. Nothing noticed, because nothing was looking at VALUES:

    system_health  -> checks artifact FRESHNESS      (was fresh: it had just been written)
    canonical      -> checks a KPI FIELD EXISTS      (it existed: its value was nan)
    honesty_guard  -> checks for DIRECTION claims    (unrelated)
    ...            -> nobody checked the numbers were finite.

This module is that missing check.

DESIGN: FAIL-CLOSED
-------------------
`validate_artifact()` raises BEFORE a single byte is written, so a rejected payload leaves
the last known-good artifact on disk untouched. The engine then dies loudly — `run_engine.py`
records FAILED, `system_health` surfaces it, and the cron's fail-loud gate pages. That loud
failure is exactly the signal that was missing during the incident: a stale-but-correct
artifact plus an alarm is always better than a fresh-but-corrupt one in silence.

Stdlib-only and dependency-free on purpose (shared.paths imports THIS; never the reverse).
"""
from __future__ import annotations

import logging
import math
import numbers
import os
import sys

log = logging.getLogger(__name__)


class ArtifactIntegrityError(ValueError):
    """Raised when a payload is unsafe to persist. Caller must NOT overwrite the good file."""


# Required top-level keys for money-grade artifacts. Verified present in the live artifacts
# (15-Jul-2026). A write missing these is a degraded/partial run, not a valid artifact —
# rejecting it keeps the previous good copy instead of silently truncating the KPI surface.
REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "dip_hold_oos.json": ("generated", "results"),          # the dip-hold result file
    "networth.json": ("generated", "total"),
    "portfolio_risk.json": ("timestamp", "metrics"),
    "goal_timeline.json": ("generated",),
    "forward_test_verdict.json": ("generated", "gate_definition"),
    "dividend_safety.json": ("generated", "count"),
    "canonical_registry.json": ("kpis",),
    "system_health.json": ("generated", "verdict"),
}

# Artifacts that may legitimately serialize as an empty container (nothing to report yet).
ALLOW_EMPTY = {"news_driven_exit_alerts.json"}

_MAX_REPORT = 12


def find_invalid_numbers(obj, max_report: int = _MAX_REPORT) -> list[str]:
    """PURE. Return human-readable locations of non-finite numbers (NaN / +-Infinity).

    Iterative (never recurses) so a deeply nested payload can't raise RecursionError inside
    the guard itself. Uses numbers.Real so numpy scalars (np.float32/64) are caught too —
    the incident value arrived from numpy, not from a plain Python float.
    """
    bad: list[str] = []
    stack: list[tuple[str, object]] = [("$", obj)]
    while stack and len(bad) < max_report:
        path, node = stack.pop()
        if isinstance(node, bool):
            continue                                   # bool is an int subclass; never non-finite
        if isinstance(node, numbers.Real):
            try:
                val = float(node)
            except (TypeError, ValueError, OverflowError):
                bad.append(f"{path} = <un-floatable {type(node).__name__}>")
                continue
            if math.isnan(val):
                bad.append(f"{path} = NaN")
            elif math.isinf(val):
                bad.append(f"{path} = {'Infinity' if val > 0 else '-Infinity'}")
        elif isinstance(node, dict):
            for k, v in node.items():
                stack.append((f"{path}.{k}", v))
        elif isinstance(node, (list, tuple)):
            for i, v in enumerate(node):
                stack.append((f"{path}[{i}]", v))
    return bad


def check_artifact(obj, *, path: str | None = None, required=None,
                   allow_empty: bool | None = None) -> list[str]:
    """PURE. Return a list of integrity problems ([] == safe to persist).

    `required` overrides the built-in REQUIRED_KEYS lookup for this payload.
    """
    name = os.path.basename(str(path)) if path else None
    if required is None and name:
        required = REQUIRED_KEYS.get(name)
    if allow_empty is None:
        allow_empty = bool(name and name in ALLOW_EMPTY)

    problems: list[str] = []

    # 1. structural: a JSON artifact is an object or an array, never a bare scalar/None.
    if not isinstance(obj, (dict, list)):
        problems.append(f"top-level must be a JSON object or array, got {type(obj).__name__}")
        return problems                                 # nothing else is meaningful

    # 2. an empty top-level container is the classic "the run produced nothing" corruption.
    if not allow_empty and len(obj) == 0:
        problems.append("top-level container is EMPTY (a failed or no-op run)")

    # 3. THE incident check: no NaN / Infinity anywhere in the payload.
    bad = find_invalid_numbers(obj)
    if bad:
        problems.append("non-finite number(s): " + "; ".join(bad))

    # 4. required fields present (money-grade artifacts must not silently lose their shape).
    if required and isinstance(obj, dict):
        missing = [k for k in required if k not in obj]
        if missing:
            problems.append(f"missing required field(s): {missing}")

    return problems


def validate_artifact(obj, *, path: str | None = None, required=None,
                      allow_empty: bool | None = None) -> None:
    """Fail-closed gate: raise ArtifactIntegrityError if `obj` must not be persisted.

    Logs the failure clearly BEFORE raising — to the logger AND to stderr, because engines
    run as bare `python engines/x.py` in the cron with no logging config, and this failure
    must be visible in the run log.
    """
    problems = check_artifact(obj, path=path, required=required, allow_empty=allow_empty)
    if not problems:
        return
    target = path or "<unnamed artifact>"
    msg = (f"ARTIFACT INTEGRITY FAILURE for {target}: " + " | ".join(problems)
           + " -- refusing to write; the last known-good artifact is left untouched.")
    log.error(msg)
    print(msg, file=sys.stderr, flush=True)
    raise ArtifactIntegrityError(msg)


def is_valid(obj, **kwargs) -> bool:
    """Non-raising convenience wrapper (for callers that want to branch, not crash)."""
    return not check_artifact(obj, **kwargs)
