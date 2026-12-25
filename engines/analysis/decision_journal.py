"""
DECISION JOURNAL (Rule #25) — the durable, auto-appended record of every actionable
recommendation the system makes, so decisions are never lost and can be reviewed for
calibration later.

WHY: the "empty decision journal" was the single biggest process gap — recommendations were
generated (position_engine verdicts, deep-value buy-now) but never logged, so there was no
honest track record. This engine closes that: every daily run it reads the day's recommendation
artifacts and APPENDS any NEW decision to a committed JSON ledger.

WHY JSON, not the DB: investment_ai.db is gitignored + ephemeral in the cloud cron, so a DB row
would vanish. The ledger is a committed artifact (like dividend_ledger) → it actually persists.

HONEST (Rule #65): it records RECOMMENDATIONS (EXIT/TRIM/ADD/BUY advisories), not predictions,
and never an executed trade (Rule #57 paper-only). Dedup by (date, source, symbol, action) so a
re-run on the same day never double-logs. artifact_type = canonical-adjacent (a log over the
canonical position_engine + deep_value artifacts, not itself a KPI — Rule #67).
"""
from __future__ import annotations

import os
import sys
import json
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

try:
    from shared.canonical import meta_block
except Exception:  # pragma: no cover - defensive
    def meta_block(artifact_type, generated_by, canonical_source=None):
        return {"artifact_type": artifact_type, "generated_by": generated_by,
                "canonical_source": canonical_source, "schema_version": "1.0"}

LEDGER = "decision_journal.json"
# position verdicts worth journalling (capital-preservation + deploy actions; HOLD/WATCH are
# non-actions and would just be noise).
_ACTIONABLE_VERDICTS = {"EXIT", "REPLACE", "TRIM", "ADD"}


def _load(rel: str):
    p = os.path.join(_ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as _f:
            return json.load(_f)
    except Exception:
        return None


def _key(d: dict) -> str:
    return f"{d.get('date')}|{d.get('source')}|{d.get('symbol')}|{d.get('action')}"


# ----------------------------------------------------------------- pure extraction
def extract_decisions(position: dict | None, deepvalue: dict | None, today: str) -> list:
    """PURE. Today's actionable recommendations from the position-engine verdicts + the
    deep-value buy-now list. Returns a list of decision dicts (no IO)."""
    out = []
    for p in (position or {}).get("positions", []) or []:
        v = str(p.get("verdict", "")).upper()
        if v in _ACTIONABLE_VERDICTS:
            reasons = p.get("reasons") or []
            out.append({
                "date": today, "source": "position_engine", "symbol": p.get("symbol"),
                "action": v, "paper_only": True,
                "detail": "; ".join(str(r) for r in reasons[:2]) if reasons else "",
            })
    for b in (deepvalue or {}).get("buy_now", []) or []:
        if not isinstance(b, dict):
            continue
        sym = b.get("symbol") or b.get("ticker")
        if not sym:
            continue
        price = b.get("price") or b.get("cmp") or b.get("entry")
        qty = b.get("qty") or b.get("shares")
        detail = " ".join(x for x in [
            f"@Rs{price}" if price else "", f"x{qty}" if qty else "",
            str(b.get("reason") or b.get("why") or "")[:80]] if x).strip()
        out.append({
            "date": today, "source": "deep_value", "symbol": sym,
            "action": "BUY", "paper_only": True, "detail": detail,
        })
    return out


def merge(existing: list, todays: list) -> tuple:
    """PURE. Append only NEW decisions (dedup by date|source|symbol|action). Returns
    (merged_list, n_new)."""
    seen = {_key(d) for d in existing}
    fresh = [d for d in todays if _key(d) not in seen]
    return existing + fresh, len(fresh)


# ----------------------------------------------------------------- build
def record(write: bool = True) -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    prev = _load("outputs/reports/decision_journal.json") or {}
    entries = prev.get("entries", []) if isinstance(prev, dict) else []

    position = _load("outputs/reports/position_engine.json")
    deepvalue = _load("outputs/signals/deep_value_alert.json")
    todays = extract_decisions(position, deepvalue, today)
    for d in todays:
        d["logged_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    merged, n_new = merge(entries, todays)

    out = {
        "_meta": meta_block("canonical-adjacent", "engines/analysis/decision_journal.py",
                            canonical_source="outputs/reports/position_engine.json"),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "rule": "Rule #25: every status is logged. Rule #57: paper only. Rule #65: no prediction.",
        "total_entries": len(merged),
        "new_today": n_new,
        "counts_by_action": _count_by(merged, "action"),
        "recent": list(reversed(merged[-25:])),
        "entries": merged,
    }
    if write:
        write_json(output_path(LEDGER, "reports"), out)
    return out


def _count_by(rows: list, field: str) -> dict:
    c: dict = {}
    for r in rows:
        c[r.get(field)] = c.get(r.get(field), 0) + 1
    return c


def _print(out: dict) -> None:
    print(f"DECISION JOURNAL ({out['generated']}) — {out['new_today']} new today / "
          f"{out['total_entries']} total  {out['counts_by_action']}")
    for d in out["recent"][:8]:
        print(f"  {d['date']} [{d['source']:14}] {d['action']:7} {d['symbol']:12} {d.get('detail','')[:60]}")


if __name__ == "__main__":
    _print(record())
