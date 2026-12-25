"""
WATCHLIST STORE — your own price rules, kept between runs.

Built: 15 Jun 2026.

The conviction funnel surfaces WAIT_FOR_DIP names, but they evaporate after each
run, forcing the user to re-decide daily (decision fatigue, Rule #12). This store
remembers "buy SYMBOL if it drops to TARGET" and the dashboard / brief flag it the
moment the price reaches the target — turning the dip-hold approach (buy a quality
dividend stock on a dip, hold to +3%) into a low-effort, set-and-forget watch.
~~The ONE validated edge~~: dip-hold was FALSIFIED 26-Jun-2026 — a matched random entry
beats it (dip_steelman.json p=0.0, dip_clusterrobust.json p=0.0). This store still
saves decision fatigue on WHEN to buy a name you already want; it does not confer an
edge on WHETHER the dip itself is worth timing.

SCHEMA (watchlist.json):
  {"updated_at": "...", "items": [
     {"id": 1, "symbol": "RECLTD", "target_price": 330.0,
      "note": "dip-hold", "added_at": "2026-06-15"}]}

Pure stdlib + json, atomic writes. CRUD + the at-target check are pure functions
(unit-tested offline). Mirrors shared/holdings_store.py conventions.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from shared.holdings_store import normalize_symbol
from shared.paths import data_path, write_json

WATCHLIST_FILE = str(data_path("watchlist.json"))


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ----------------------------------------------------------------- I/O
def load(path: str = None) -> dict:
    p = path or WATCHLIST_FILE
    if not os.path.exists(p):
        return {"updated_at": None, "items": []}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except Exception:
        pass
    return {"updated_at": None, "items": []}


def load_items(path: str = None) -> list:
    return load(path).get("items", [])


def save_items(items: list, path: str = None) -> None:
    p = path or WATCHLIST_FILE
    payload = {"updated_at": _now(), "items": [_clean_item(i) for i in items]}
    write_json(p, payload)


# ----------------------------------------------------------------- pure CRUD
def _clean_item(item: dict) -> dict:
    sym = normalize_symbol(str(item.get("symbol", "")))
    if not sym:
        raise ValueError("symbol required")
    try:
        target = float(item.get("target_price"))
    except (TypeError, ValueError):
        raise ValueError("target_price must be a number")
    if target <= 0:
        raise ValueError("target_price must be positive")
    # buy_amount = how many rupees to deploy when the dip hits (optional). It turns
    # a passive "dip alert" into an actionable rule: at target -> buy N shares.
    amt = item.get("buy_amount")
    if amt in (None, "", "None"):
        buy_amount = None
    else:
        try:
            buy_amount = round(float(amt), 2)
        except (TypeError, ValueError):
            raise ValueError("buy_amount must be a number")
        if buy_amount <= 0:
            buy_amount = None
    return {
        "id": int(item["id"]) if str(item.get("id", "")).strip() not in ("", "None") else None,
        "symbol": sym,
        "target_price": round(target, 2),
        "buy_amount": buy_amount,
        "note": str(item.get("note") or "").strip(),
        "added_at": str(item.get("added_at") or _now())[:10],
    }


def _next_id(items: list) -> int:
    return max([int(i.get("id") or 0) for i in items], default=0) + 1


def add_item(items: list, item: dict) -> list:
    """PURE: append a validated watch (fresh id). De-dupes by symbol — a second
    watch on the same symbol UPDATES the existing target instead of duplicating."""
    clean = _clean_item({**item, "id": _next_id(items)})
    existing = next((i for i in items if normalize_symbol(i.get("symbol", "")) == clean["symbol"]), None)
    if existing:
        return [({**i, "target_price": clean["target_price"], "note": clean["note"],
                  "buy_amount": clean["buy_amount"]}
                 if i is existing else i) for i in items]
    return list(items) + [clean]


def suggested_qty(buy_amount, cmp) -> int:
    """PURE: shares to buy with `buy_amount` rupees at price `cmp` (ROUND DOWN so we
    never exceed the budget, Rule #23). 0 if either is missing/non-positive."""
    try:
        if buy_amount and cmp and float(buy_amount) > 0 and float(cmp) > 0:
            return int(float(buy_amount) // float(cmp))
    except (TypeError, ValueError):
        pass
    return 0


def update_item(items: list, item_id, fields: dict) -> list:
    out, found = [], False
    for i in items:
        if str(i.get("id")) == str(item_id):
            out.append(_clean_item({**i, **fields, "id": i.get("id")}))
            found = True
        else:
            out.append(i)
    if not found:
        raise ValueError(f"watch id {item_id} not found")
    return out


def delete_item(items: list, item_id) -> list:
    out = [i for i in items if str(i.get("id")) != str(item_id)]
    if len(out) == len(items):
        raise ValueError(f"watch id {item_id} not found")
    return out


# ----------------------------------------------------------------- at-target check
def at_or_below_target(items: list, prices: dict) -> list:
    """PURE: items whose current price has reached (<=) their dip target.

    prices: {SYMBOL: cmp}. Items with no known price are skipped (not fired —
    never alert on missing data, Rule #30). Returns enriched dicts with cmp +
    pct_from_target, sorted by how far below target (deepest first).
    """
    hits = []
    for i in items:
        sym = normalize_symbol(i.get("symbol", ""))
        cmp = prices.get(sym)
        if cmp is None:
            continue
        target = i.get("target_price")
        if target and cmp <= target:
            q = suggested_qty(i.get("buy_amount"), cmp)
            hits.append({**i, "cmp": round(float(cmp), 2),
                         "pct_from_target": round((cmp / target - 1) * 100, 2),
                         "suggested_qty": q,
                         "buy_value": round(q * cmp, 2) if q else None})
    hits.sort(key=lambda x: x["pct_from_target"])
    return hits


def with_status(items: list, prices: dict) -> list:
    """PURE: every item enriched with cmp + distance-to-target + at_target flag
    (for the dashboard table). Missing price -> cmp None, at_target False."""
    out = []
    for i in items:
        sym = normalize_symbol(i.get("symbol", ""))
        cmp = prices.get(sym)
        target = i.get("target_price")
        dist = round((cmp / target - 1) * 100, 2) if (cmp is not None and target) else None
        q = suggested_qty(i.get("buy_amount"), cmp)
        out.append({**i, "cmp": round(float(cmp), 2) if cmp is not None else None,
                    "dist_pct": dist, "at_target": bool(cmp is not None and target and cmp <= target),
                    "suggested_qty": q,
                    "buy_value": round(q * float(cmp), 2) if (q and cmp is not None) else None})
    # at-target first, then nearest-to-target
    out.sort(key=lambda x: (not x["at_target"], x["dist_pct"] if x["dist_pct"] is not None else 1e9))
    return out


# ----------------------------------------------------------------- funnel seed
def seed_from_conviction(items: list, conviction_data: dict) -> list:
    """PURE: add WAIT_FOR_DIP names from a phased_conviction.json dict that aren't
    already watched, using the engine's suggested entry as the target. Existing
    watches are left untouched (the user's targets win)."""
    have = {normalize_symbol(i.get("symbol", "")) for i in items}
    out = list(items)
    for r in (conviction_data or {}).get("candidates", []):
        if not isinstance(r, dict) or r.get("verdict") != "WAIT_FOR_DIP":
            continue
        sym = normalize_symbol(r.get("symbol", ""))
        target = (r.get("action") or {}).get("entry") or r.get("entry")
        if not sym or sym in have or not target:
            continue
        try:
            out = add_item(out, {"symbol": sym, "target_price": target,
                                 "note": "added from the ranking page"})
            have.add(sym)
        except ValueError:
            continue
    return out
