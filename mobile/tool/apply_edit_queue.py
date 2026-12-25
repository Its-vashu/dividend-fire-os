"""Apply a holdings-edit queue exported from the phone to holdings.json.

Run from the repo root, after pulling the queue file off the phone:
    adb exec-out cat "<path the app shows under Holdings -> Export karo>" > queue_export.json
    python mobile/tool/apply_edit_queue.py queue_export.json
    python mobile/tool/apply_edit_queue.py queue_export.json --dry-run   # preview only

THIS IS THE ONLY SCRIPT THAT WRITES holdings.json FOR THIS FEATURE (Rule #66/#67).
The phone never sees or edits holdings.json directly -- it only ever writes REQUESTS to
its own local queue file. Every request is resolved against the REAL, CURRENT lots here,
on the laptop, using the same shared/holdings_store.py the dashboard itself uses -- so an
edit made from the phone is validated exactly as strictly as one made from the /portfolio
page, never more loosely.

WHOLE-BATCH ATOMICITY, ON PURPOSE. Every entry in the queue is applied to an in-memory
copy of the lots first; holdings.json is written ONCE, only if every single entry in the
batch succeeded. One malformed or ambiguous entry refuses the WHOLE file rather than
silently applying the rest -- there is no such thing as "mostly applying" a set of
portfolio edits, and guessing which of several matching lots someone meant would be
exactly the kind of invented fact Rule #30 forbids.

update/delete are requests, not direct lot references: the phone never sees a lot's
internal id (only an aggregated view like "12 shares", which may sum several lots across
brokers -- see mobile/lib/src/models/edit_queue.dart's own banner for why). So this script
resolves "update/delete SYMBOL[/BROKER]" against the CURRENT lots by symbol (normalised
the same way the store already does) and, if given, broker. Zero matches or more than one
unresolved match -> refuse, name the candidates, and change nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_MOBILE = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_MOBILE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import holdings_store as hs  # noqa: E402


class QueueApplyError(Exception):
    """A queue file (or one entry in it) could not be applied. The whole batch is
    refused -- see the module docstring on why partial application is never attempted."""


def _load_queue(path: str) -> list:
    if not os.path.isfile(path):
        raise QueueApplyError(f"queue file not found: {path}")
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    if not raw.strip():
        raise QueueApplyError(f"queue file is empty: {path}")
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        raise QueueApplyError(f"queue file is not valid JSON: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise QueueApplyError(
            "queue file does not have the expected {\"entries\": [...]} shape")
    return doc["entries"]


def _validate_entry_shape(i: int, e) -> dict:
    """Structural check ONLY (types/required-by-op presence). The real field-level
    validation (qty > 0, buy_avg >= 0, ...) happens later via holdings_store._clean_lot --
    two layers, same as the phone's own form check + this script's authoritative one."""
    if not isinstance(e, dict):
        raise QueueApplyError(f"entry #{i}: not an object")
    op = e.get("op")
    if op not in ("add", "update", "delete"):
        raise QueueApplyError(f"entry #{i}: op must be add/update/delete, got {op!r}")
    symbol = e.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        raise QueueApplyError(f"entry #{i} ({op}): symbol is required")
    if op in ("add", "update"):
        if not isinstance(e.get("qty"), (int, float)):
            raise QueueApplyError(f"entry #{i} ({op}, {symbol}): qty is required")
        if not isinstance(e.get("buy_avg"), (int, float)):
            raise QueueApplyError(f"entry #{i} ({op}, {symbol}): buy_avg is required")
    reason = e.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise QueueApplyError(f"entry #{i} ({op}, {symbol}): reason is required")
    return e


def _resolve_target(lots: list, symbol: str, broker: str | None, op: str, idx: int) -> dict:
    """Find the ONE lot an update/delete request means. Refuses on 0 or >1 matches."""
    norm = hs.normalize_symbol(symbol)
    candidates = [l for l in lots if hs.normalize_symbol(l.get("symbol", "")) == norm]
    if broker:
        by_broker = [l for l in candidates
                     if str(l.get("broker", "")).strip().lower() == broker.strip().lower()]
        if by_broker:
            candidates = by_broker
    if not candidates:
        raise QueueApplyError(
            f"entry #{idx} ({op}, {symbol}): no matching lot found in holdings.json "
            f"(broker={broker!r}) -- refusing rather than guessing. Nothing changed.")
    if len(candidates) > 1:
        listing = "; ".join(
            f"id={l.get('id')} {l.get('symbol')} {l.get('qty')}sh@{l.get('buy_avg')} "
            f"({l.get('broker')})" for l in candidates)
        raise QueueApplyError(
            f"entry #{idx} ({op}, {symbol}): {len(candidates)} lots match, ambiguous -- "
            f"specify \"broker\" in the queue entry to pick one. Candidates: {listing}. "
            f"Nothing changed.")
    return candidates[0]


def apply_queue(entries: list, lots: list) -> tuple[list, list]:
    """PURE: (final_lots, change_log_lines). Raises QueueApplyError on the first problem,
    with NO mutation of the caller's `lots` (a plain list is never touched in place)."""
    lots = list(lots)
    log = []
    for i, raw in enumerate(entries):
        e = _validate_entry_shape(i, raw)
        op, symbol, broker, reason = e["op"], e["symbol"], e.get("broker"), e["reason"]
        try:
            if op == "add":
                lots = hs.add_lot(lots, {
                    "symbol": symbol, "qty": e["qty"], "buy_avg": e["buy_avg"],
                    "broker": broker, "buy_date": e.get("buy_date"),
                })
                log.append(f"ADD    {symbol.upper()} qty={e['qty']} buy_avg={e['buy_avg']} "
                          f"broker={broker or 'Unknown'} -- {reason}")
            elif op == "update":
                target = _resolve_target(lots, symbol, broker, op, i)
                # `or`, not `.get(..., default)`: the phone always sends the key (its JSON
                # always has "buy_date"), just null when the owner left it blank on an
                # update. A null there means "didn't touch it", not "clear it" -- falling
                # through on any falsy value keeps the lot's existing date in that case.
                lots = hs.update_lot(lots, target["id"], {
                    "qty": e["qty"], "buy_avg": e["buy_avg"], "broker": broker or target.get("broker"),
                    "buy_date": e.get("buy_date") or target.get("buy_date"),
                })
                log.append(f"UPDATE {symbol.upper()} (id={target['id']}) "
                          f"{target.get('qty')}@{target.get('buy_avg')} -> "
                          f"{e['qty']}@{e['buy_avg']} -- {reason}")
            else:  # delete
                target = _resolve_target(lots, symbol, broker, op, i)
                lots = hs.delete_lot(lots, target["id"])
                log.append(f"DELETE {symbol.upper()} (id={target['id']}, was "
                          f"{target.get('qty')}@{target.get('buy_avg')} {target.get('broker')}) "
                          f"-- {reason}")
        except ValueError as ve:  # from _clean_lot / add_lot / update_lot / delete_lot
            raise QueueApplyError(f"entry #{i} ({op}, {symbol}): {ve}. Nothing changed.")
    return lots, log


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("queue_file", help="path to the queue file pulled off the phone")
    p.add_argument("--dry-run", action="store_true",
                   help="print what would change; never write holdings.json")
    p.add_argument("--holdings-file", default=None,
                   help="override the holdings.json path (mainly for tests)")
    args = p.parse_args(argv)

    try:
        entries = _load_queue(args.queue_file)
        if not entries:
            print("Queue is empty -- nothing to apply.")
            return 0
        try:
            current = hs.load_strict(args.holdings_file)
        except hs.HoldingsCorruptError as ce:
            raise QueueApplyError(str(ce))
        final_lots, log = apply_queue(entries, current.get("lots", []))
    except QueueApplyError as err:
        print(f"REFUSED: {err}", file=sys.stderr)
        return 1

    print(f"{len(entries)} queue entr{'y' if len(entries) == 1 else 'ies'} would apply:")
    for line in log:
        print(f"  {line}")

    if args.dry_run:
        print("\n--dry-run: holdings.json NOT written.")
        return 0

    hs.save_lots(final_lots, args.holdings_file)
    print(f"\nWrote {args.holdings_file or hs.HOLDINGS_FILE} "
         f"({len(current.get('lots', []))} -> {len(final_lots)} lots) at "
         f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
