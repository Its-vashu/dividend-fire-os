"""
run_engine.py — execute ONE engine command, append a STRUCTURED execution-log record,
and ALWAYS exit 0 so a single engine crash never aborts the best-effort daily cron.

This is the CAPTURE layer for Backlog Item #1 (29-Jun-2026). It replaces the bare `|| true`
masks that made engine crashes invisible. It records FACTS only — it contains NO business
rules (criticality lives in shared/engine_registry.py; the FRESH/WARNING/STALE/FAILED/UNKNOWN
verdict is computed later by engines/analysis/system_health.py, which is the source of truth).

Usage (from the workflow):
    python scripts/run_engine.py <engine_id> -- <command...>
e.g.
    python scripts/run_engine.py networth -- python shared/networth.py

It appends one record to $RUN_STATUS (default outputs/run_status.json):
    {"id", "started_at", "ended_at", "duration_s", "status": "ok"|"failed",
     "returncode", "exception"}
`status` joins back to the registry by `id`. Exit code is ALWAYS 0 (best-effort).
"""
from __future__ import annotations

import os
import sys
import json
import time
import subprocess
from datetime import datetime, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RUN_STATUS = os.environ.get("RUN_STATUS") or os.path.join(_ROOT, "outputs", "run_status.json")


def _load() -> dict:
    try:
        with open(RUN_STATUS, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("engines"), list):
            return d
    except Exception:
        pass
    return {"run_started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "engines": []}


def _save(d: dict) -> None:
    os.makedirs(os.path.dirname(RUN_STATUS), exist_ok=True)
    tmp = RUN_STATUS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, default=str)
    os.replace(tmp, RUN_STATUS)  # atomic, consistent with the repo's store hygiene


def main() -> int:
    argv = sys.argv[1:]
    if "--" not in argv:
        sys.stderr.write("usage: run_engine.py <engine_id> -- <command...>\n")
        return 0  # never break the cron over a bad invocation
    sep = argv.index("--")
    engine_id = " ".join(argv[:sep]).strip() or "unknown"
    cmd = argv[sep + 1:]
    if not cmd:
        return 0

    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    rc, exc = 0, None
    try:
        # stdin inherited (so a heredoc `python - <<PY` still feeds the child); stdout
        # inherited (progress still streams); stderr captured so we can record + re-echo it.
        proc = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
        rc = proc.returncode
        if rc != 0:
            err = (proc.stderr or "").strip()
            if err:
                sys.stderr.write(err + "\n")  # keep the Actions log readable
            exc = (err[-800:] if err else f"exit {rc}")
    except Exception as e:  # noqa: BLE001 — record, never raise
        rc, exc = 1, repr(e)[:800]

    rec = {
        "id": engine_id,
        "started_at": started.isoformat(timespec="seconds"),
        "ended_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(time.monotonic() - t0, 2),
        "status": "ok" if rc == 0 else "failed",
        "returncode": rc,
        "exception": exc,
    }
    try:
        d = _load()
        d["engines"].append(rec)
        _save(d)
    except Exception:
        pass  # logging the failure must itself never break the run

    return 0  # ALWAYS 0 — best-effort; failure lives in the log, not the exit code


if __name__ == "__main__":
    sys.exit(main())
