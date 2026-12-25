"""
HOLDINGS STORE — the ONE clean source of truth for equity holdings.

Built: 15 Jun 2026 | The keystone of the editable portfolio cockpit.

WHY THIS EXISTS:
  portfolio_config.json stored holdings in a messy per-broker schema with
  hardcoded cmp/value/pnl baked in — which went stale (once found 24 days old)
  and forced hand-editing of JSON. This store keeps ONLY immutable lots
  (symbol, qty, buy_avg, broker, buy_date) — live prices are fetched at RENDER
  time, never stored — so the portfolio can never go stale and can be edited
  from the dashboard UI with zero manual file editing.

SCHEMA (holdings.json):
  {
    "updated_at": "2026-06-15T16:00:00",
    "lots": [
      {"id": 1, "symbol": "RECLTD", "qty": 20, "buy_avg": 350.50,
       "broker": "Paytm", "buy_date": "2026-02-10"},  # buy_date may be null
      ...
    ]
  }

A "lot" is one buy. Same stock across brokers = multiple lots (honest — matches
how the user actually holds them). buy_date is optional (null) and feeds the
future LTCG/tax helper once filled.

Pure stdlib + json. Atomic writes. The CRUD core is unit-testable offline.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from shared.paths import data_path, write_json

HOLDINGS_FILE = str(data_path("holdings.json"))
LEGACY_CONFIG = str(data_path("portfolio_config.json"))

# Broker suffixes / messy tickers (mirror portfolio_risk_engine so migration is consistent).
_BROKER_SUFFIXES = ("_GROWW", "_PAYTM", "_DHAN", "_INDMONEY", "_ZERODHA")
_SYMBOL_FIX = {
    "REC": "RECLTD",
    "TATAMOTORS_PV": "TMPV", "TATAMOTORS_CV": "TMCV",
}


def normalize_symbol(sym: str) -> str:
    s = (sym or "").upper().strip()
    for suf in _BROKER_SUFFIXES:
        if s.endswith(suf):
            s = s[: -len(suf)]
    return _SYMBOL_FIX.get(s, s)


def parse_gtt(category: str):
    """Extract a GTT trigger price from a legacy category note, or None.

    'KEEP_GTT_100_NOTE' -> 100.0 ; 'HOLD_GTT_200' -> 200.0 ;
    'GTT_PENDING' -> None (no number after GTT_). Used to backfill GTT notes
    into the store.
    """
    m = re.search(r"GTT_(\d+(?:\.\d+)?)", str(category or "").upper())
    return float(m.group(1)) if m else None


# ----------------------------------------------------------------- I/O
def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


class HoldingsCorruptError(Exception):
    """holdings.json is PRESENT on disk but not parseable as a valid store.

    This is deliberately distinct from "file absent" (a legitimately empty store).
    A present-but-unreadable authority file (Rule #66) means we cannot see the real
    lots, so no WRITE path may proceed against it -- overwriting would destroy data
    we could not read (git-merge-conflict markers, a half-written file, an encoding
    fault). Fail closed and keep the bytes for recovery.
    """


def _read_store(p: str):
    """(store_dict_or_None, present: bool). None store with present=True == corrupt."""
    if not os.path.exists(p):
        return None, False
    with open(p, encoding="utf-8") as f:
        raw = f.read()
    if raw.strip() == "":
        return {"updated_at": None, "lots": []}, True    # empty file == empty store
    try:
        d = json.loads(raw)
    except Exception:
        return None, True
    if isinstance(d, dict) and isinstance(d.get("lots"), list):
        return d, True
    return None, True                                    # present but wrong shape == corrupt


def load(path: str = None) -> dict:
    """Whole store dict {updated_at, lots}. Empty store if file absent/corrupt.

    Lenient by design: READ/display callers must not crash on a bad file. WRITE
    callers must NOT use this -- they go through save_lots (which fails closed) or
    load_strict (which raises). See HoldingsCorruptError.
    """
    d, _present = _read_store(path or HOLDINGS_FILE)
    return d if d is not None else {"updated_at": None, "lots": []}


def load_strict(path: str = None) -> dict:
    """Like load(), but RAISES HoldingsCorruptError on a present-but-unreadable file.

    Use this on any path that will mutate holdings (sync, migrations) so a corrupt
    authority file aborts the operation loudly instead of being coerced to empty and
    then overwritten.
    """
    p = path or HOLDINGS_FILE
    d, present = _read_store(p)
    if d is None and present:
        raise HoldingsCorruptError(
            f"{p} exists but is not a readable holdings store -- refusing to read it as "
            f"empty. Restore the file (git checkout / .bak) before syncing or editing.")
    return d if d is not None else {"updated_at": None, "lots": []}


def load_lots(path: str = None) -> list:
    return load(path).get("lots", [])


# ----------------------------------------------------------------- staleness guard
# holdings.json is the single source of truth (Rule #66). If it isn't re-confirmed against the
# broker for a long time, SILENT stale data can invalidate every downstream decision. This guard
# surfaces the age so the user is warned to reconcile — it is a SAFETY check, not a feature.
STALE_AFTER_DAYS = 45


def _parse_ts(ts):
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(ts)[:len("2026-06-25T00:00:00" if "T" in fmt else "2026-06-25")], fmt)
        except (TypeError, ValueError):
            continue
    return None


def staleness(max_age_days: int = STALE_AFTER_DAYS, path: str = None) -> dict:
    """PURE-ish: how old is holdings.json. Returns {updated_at, age_days, is_stale, unknown,
    max_age_days}. `unknown` (no/garbled timestamp) is itself treated as a warn condition."""
    d = load(path)
    ts = d.get("updated_at")
    last = _parse_ts(ts) if ts else None
    age = (datetime.now() - last).days if last else None
    return {
        "updated_at": ts,
        "age_days": age,
        "max_age_days": max_age_days,
        "unknown": age is None,
        "is_stale": bool(age is not None and age > max_age_days),
    }


def save_lots(lots: list, path: str = None) -> None:
    """Atomic write of the lots list (tmp + os.replace, Windows-safe).

    Fail-closed guard (Rule #66): if the destination already exists but is not a
    readable store, REFUSE to overwrite it -- a caller that loaded it leniently as
    empty and is now about to persist would otherwise erase lots it never saw
    (this is exactly how `sync_paytm --apply` against a merge-conflicted file wiped
    every non-Paytm holding). The clean payload is built BEFORE the guard so a bad
    lot still raises ValueError first.
    """
    p = path or HOLDINGS_FILE
    payload = {"updated_at": _now(), "lots": [_clean_lot(l) for l in lots]}
    _d, present = _read_store(p)
    if _d is None and present:
        raise HoldingsCorruptError(
            f"refusing to overwrite {p}: it exists but is unreadable, so persisting now "
            f"would destroy lots that could not be loaded. Restore it first.")
    write_json(p, payload)


# ----------------------------------------------------------------- pure CRUD core
def _clean_lot(lot: dict) -> dict:
    """Validate/normalize one lot -> canonical dict, or raise ValueError."""
    sym = normalize_symbol(str(lot.get("symbol", "")))
    if not sym:
        raise ValueError("symbol required")
    try:
        qty = int(lot.get("qty"))
        buy_avg = float(lot.get("buy_avg"))
    except (TypeError, ValueError):
        raise ValueError("qty must be an integer and buy_avg a number")
    if qty <= 0:
        raise ValueError("qty must be a positive integer")
    if buy_avg < 0:
        raise ValueError("buy_avg must be >= 0 (0 = free/bonus shares, e.g. a bonus issue)")
    buy_date = lot.get("buy_date") or None
    if buy_date:
        # accept YYYY-MM-DD only (feeds LTCG math); reject junk rather than store it
        try:
            datetime.strptime(str(buy_date)[:10], "%Y-%m-%d")
            buy_date = str(buy_date)[:10]
        except ValueError:
            raise ValueError("buy_date must be YYYY-MM-DD")
    gtt = lot.get("gtt")
    if gtt in (None, "", "None"):
        gtt = None
    else:
        try:
            gtt = round(float(gtt), 2)
        except (TypeError, ValueError):
            raise ValueError("gtt must be a number")
        if gtt <= 0:
            gtt = None
    return {
        "id": int(lot["id"]) if str(lot.get("id", "")).strip() not in ("", "None") else None,
        "symbol": sym,
        "qty": qty,
        "buy_avg": round(buy_avg, 2),
        "broker": str(lot.get("broker") or "").strip() or "Unknown",
        "buy_date": buy_date,
        "gtt": gtt,
    }


def _next_id(lots: list) -> int:
    return max([int(l.get("id") or 0) for l in lots], default=0) + 1


def add_lot(lots: list, lot: dict) -> list:
    """PURE: return a NEW list with the validated lot appended (fresh id)."""
    clean = _clean_lot({**lot, "id": _next_id(lots)})
    return list(lots) + [clean]


def update_lot(lots: list, lot_id, fields: dict) -> list:
    """PURE: return a NEW list with lot[id] updated by fields (id preserved)."""
    out = []
    found = False
    for l in lots:
        if str(l.get("id")) == str(lot_id):
            out.append(_clean_lot({**l, **fields, "id": l.get("id")}))
            found = True
        else:
            out.append(l)
    if not found:
        raise ValueError(f"lot id {lot_id} not found")
    return out


def delete_lot(lots: list, lot_id) -> list:
    """PURE: return a NEW list without lot[id]."""
    out = [l for l in lots if str(l.get("id")) != str(lot_id)]
    if len(out) == len(lots):
        raise ValueError(f"lot id {lot_id} not found")
    return out


# ----------------------------------------------------------------- engine compat
def as_holdings(lots: list = None) -> list:
    """Aggregate lots -> [{symbol, shares, avg_price}] (same shape engines expect).

    Same stock across multiple lots/brokers is share-weighted into one row, so
    portfolio_risk + dividend_roadmap can consume the store with no schema change.
    """
    lots = lots if lots is not None else load_lots()
    agg = {}
    for l in lots:
        try:
            sym = normalize_symbol(l["symbol"])
            qty = int(l["qty"])
            avg = float(l["buy_avg"])
        except (KeyError, TypeError, ValueError):
            continue
        if qty <= 0 or avg < 0:        # avg == 0 is valid (free/bonus shares)
            continue
        a = agg.setdefault(sym, {"symbol": sym, "shares": 0, "_cost": 0.0})
        a["shares"] += qty
        a["_cost"] += qty * avg
    return [{"symbol": a["symbol"], "shares": a["shares"],
             "avg_price": round(a["_cost"] / a["shares"], 2)}
            for a in agg.values() if a["shares"] > 0]


# ----------------------------------------------------------------- migration
def migrate_from_config(config_path: str = None) -> list:
    """Build clean lots from the legacy portfolio_config.json (per-broker rows).

    Each broker holding becomes a lot (broker preserved, buy_date=null for the
    user to fill later). PURE-ish: returns the lots list (caller saves).
    """
    p = config_path or LEGACY_CONFIG
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    lots, nid = [], 1
    for key, section in (data.items() if isinstance(data, dict) else []):
        if "stock" not in key.lower() or not isinstance(section, dict):
            continue
        broker = "Paytm" if "paytm" in key.lower() else (
            "Groww" if "groww" in key.lower() else (
                "Dhan" if "dhan" in key.lower() else "Unknown"))
        for sym, info in section.items():
            if sym.startswith("_") or not isinstance(info, dict):
                continue
            qty = info.get("qty") or info.get("shares") or 0
            avg = info.get("buy_avg") or info.get("avg_price") or info.get("avg") or 0
            try:
                qty, avg = int(qty), float(avg)
            except (TypeError, ValueError):
                continue
            if qty <= 0 or avg <= 0:
                continue
            lots.append({
                "id": nid, "symbol": normalize_symbol(sym), "qty": qty,
                "buy_avg": round(avg, 2), "broker": info.get("broker") or broker,
                "buy_date": None, "gtt": parse_gtt(info.get("category")),
            })
            nid += 1
    return lots


def merge_gtt_from_config(lots: list, config_path: str = None) -> list:
    """One-time backfill: set each lot's gtt from the matching symbol's legacy
    category note in portfolio_config.json. Existing lots keep all other fields;
    only a lot whose gtt is still None gets the old note. PURE-ish (caller saves).
    """
    p = config_path or LEGACY_CONFIG
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return list(lots)
    gtt_by_sym = {}
    for key, section in (data.items() if isinstance(data, dict) else []):
        if "stock" not in key.lower() or not isinstance(section, dict):
            continue
        for sym, info in section.items():
            if sym.startswith("_") or not isinstance(info, dict):
                continue
            g = parse_gtt(info.get("category"))
            if g is not None:
                gtt_by_sym.setdefault(normalize_symbol(sym), g)
    out = []
    for l in lots:
        l = dict(l)
        if l.get("gtt") in (None, "", "None"):
            l["gtt"] = gtt_by_sym.get(normalize_symbol(l.get("symbol", "")))
        out.append(_clean_lot(l))
    return out
