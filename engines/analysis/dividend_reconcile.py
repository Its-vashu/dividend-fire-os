"""
DIVIDEND RECONCILE - did the declared dividend actually LAND? (entitlement -> cash)

Built: 27 Aug 2026.

WHY THIS EXISTS:
  The whole project is measured on ONE number: "Rs 25,000/MONTH RECEIVED". Everything
  upstream measures the ENTITLEMENT side - dividend_roadmap estimates annual DPS x shares,
  holdings_calendar lists the ex-dates with an entitlement. Nothing ever checked the CASH.
  An empty dividend_ledger.json can sit unnoticed while holdings_calendar piles up
  entitlements whose `pay_date` is null. This engine asks, per entitlement, whether that
  money arrived, and produces a short "chase these" list.

THE HONESTY RULE THAT SHAPES EVERYTHING HERE (Rule #1 / #30):
  An empty ledger is NOT evidence of a missing dividend, and a passed pay-date is NOT
  evidence of a received one. So a row is only ever:
      RECEIVED         - a real ledger entry matched it (cash the owner confirmed)
      UNKNOWN_PENDING  - no ledger entry yet, still inside the typical credit window
      UNKNOWN_OVERDUE  - no ledger entry, past that window -> CHECK (chase), not "missing"
      UPCOMING         - ex-date is still in the future; the money is not due yet
  `rs_received` stays None (never 0.0) when unmatched, because 0.0 would silently assert
  "nothing came". Everything unconfirmed is reported as rs_UNCONFIRMED, never as a loss.

WHY IT CARRIES ITS OWN ENTITLEMENT REGISTER:
  holdings_calendar.json is a ROLLING +/-35-day window. Indian dividends typically credit
  ~2-6 weeks after the ex-date, so an entitlement can drop out of that window BEFORE its
  cash is due - it could then never be chased. So this engine merges the live calendar
  with the entitlements it has already seen (its own previous artifact) and carries the
  old ones forward, flagged `carried_forward`.

WHY ONE DIVIDEND CAN ARRIVE TWICE:
  yfinance can move an ex-date by a day or two between runs. Keyed on the EXACT ex-date, the
  moved copy would arrive as a new entitlement while the carried-forward original stayed, and
  `rs_entitled` would count the same rupees twice (Rule #1 / #30). So the key is tolerant:
  (symbol, ex-date +/-DUP_EX_DATE_TOLERANCE_DAYS, rs_expected). See dedupe_entitlements().

THE PAY-WINDOW NUMBER IS A HEURISTIC, NOT A LAW (Rule #1 - no invented facts):
  PAY_WINDOW_DAYS = 30 is an observational rule of thumb for "the credit has usually landed
  by now", NOT a quoted statutory deadline. It only decides when a row moves from
  UNKNOWN_PENDING to UNKNOWN_OVERDUE, i.e. when to LOOK - it never decides received-ness.

NO NETWORK. Reads outputs/reports/holdings_calendar.json + dividend_ledger.json, both
already on disk. Pure `assemble()` so every rule above is unit-testable offline.

  Run:  python -m engines.analysis.dividend_reconcile
  Log:  python -m engines.analysis.dividend_reconcile --log SYMBOL 100.00 2000-01-31
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json

CALENDAR_FILE = str(output_path("holdings_calendar.json", "reports"))
OUTPUT_FILE = str(output_path("dividend_reconcile.json", "reports"))

# --- policy (all heuristics, all disclosed in the artifact) -------------------
PAY_WINDOW_DAYS = 30        # past this many days after ex-date with no receipt -> go LOOK
MATCH_BEFORE_DAYS = 7       # a credit can post a few days before the ex-date in odd cases
MATCH_AFTER_DAYS = 120      # ...and we still accept a late one this far out
# Matching is NOT amount-gated: within the window the closest same-symbol credit wins, so a
# TDS-reduced credit still settles its entitlement instead of leaving BOTH sides unexplained.
# These two are the (much tighter) tolerance for FLAGGING that the rupees differ.
FLAG_TOL_PCT = 0.02         # +-2% or...
FLAG_TOL_RS = 1.0           # ...+-Re 1 (whichever is looser) counts as "as declared"
# Two rows this far apart, SAME symbol and SAME rupees, are one dividend whose ex-date moved
# in the feed - not two dividends. Rupee equality is the safety catch: a genuine interim+final
# days apart declare DIFFERENT amounts and stay separate.
DUP_EX_DATE_TOLERANCE_DAYS = 2

STATUS_RECEIVED = "RECEIVED"
STATUS_PENDING = "UNKNOWN_PENDING"
STATUS_OVERDUE = "UNKNOWN_OVERDUE"
STATUS_UPCOMING = "UPCOMING"


# ----------------------------------------------------------------- pure helpers
def _to_date(v):
    """ISO-ish value -> datetime.date, or None. Never raises."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _log_command(symbol, rs_expected, ex_date):
    """The exact one-liner to paste to record this credit (Rule #12 - low friction)."""
    return (f"python -m engines.analysis.dividend_reconcile --log {symbol} "
            f"{rs_expected:.2f} <PAY_DATE> --ex {ex_date}")


def ex_date_variants(row) -> set:
    """Every ex-date spelling that means THIS entitlement (feed wobble + the canonical one).

    Older artifacts predate the field, so fall back to the single
    ex_date. match_ledger consults this set, never the bare ex_date, so a receipt linked
    to whichever spelling the broker showed still settles the row it belongs to.
    """
    if not isinstance(row, dict):
        return set()
    out = {str(v)[:10] for v in (row.get("ex_date_variants") or []) if v}
    if row.get("ex_date"):
        out.add(str(row["ex_date"])[:10])
    return out


def _merge_duplicate_rows(a, b, gaps):
    """PURE: fold duplicate `b` into `a` - ONE dividend, counted once.

    Fresh calendar data wins the qty/dps/date (the broker-driven calendar is the better
    source, same doctrine as merge_entitlements); the EARLIEST first_seen survives so age
    and the chase clock never reset; every collapsed date is retained as a variant.
    """
    fresh, stale = ((b, a) if (a.get("carried_forward") and not b.get("carried_forward"))
                    else (a, b))
    seen = sorted(s for s in (a.get("first_seen"), b.get("first_seen")) if s)
    merged = {**stale, **{k: v for k, v in fresh.items() if v is not None}}
    merged.update({
        "key": fresh.get("key") or f"{fresh['symbol']}@{fresh['ex_date']}",
        "ex_date": fresh["ex_date"],
        "qty": fresh.get("qty") or stale.get("qty") or 0,
        "source": fresh.get("source") or stale.get("source"),
        "first_seen": seen[0] if seen else fresh.get("first_seen"),
        # only still carried-forward if NEITHER copy is backed by fresh calendar data
        "carried_forward": bool(a.get("carried_forward")) and bool(b.get("carried_forward")),
        "ex_date_variants": sorted(ex_date_variants(a) | ex_date_variants(b)),
    })
    if str(a.get("ex_date"))[:10] != str(b.get("ex_date"))[:10]:
        gaps.append(f"{merged['symbol']}: one dividend of Rs {merged['rs_expected']:.2f} was "
                    f"listed on TWO ex-dates ({a['ex_date']} and {b['ex_date']}) - the source "
                    f"feed moved the date. Collapsed to {merged['ex_date']} and counted ONCE, "
                    f"not twice.")
    return merged


def dedupe_entitlements(rows, gaps=None):
    """PURE: collapse feed-wobble duplicates - the SAME dividend listed on two ex-dates.

    Two rows are ONE dividend when the symbol matches, rs_expected matches, and the ex-dates
    are within DUP_EX_DATE_TOLERANCE_DAYS of the group's ANCHOR (the first date seen for that
    group). Anchoring - rather than comparing against the latest member - is deliberate: it
    keeps the collapse bounded, so a run of shifted dates can never chain together and swallow
    a genuinely separate dividend. 1 Sep + 3 Sep collapse; 1 Sep + 5 Sep do not.

    Rupee equality is required, so an interim and a final declared days apart (different DPS)
    survive as the two distinct entitlements they are. Every collapse is written to `gaps`;
    nothing disappears quietly (Rule #30).
    """
    gaps = gaps if gaps is not None else []
    groups = []                       # [{"anchor": date, "row": dict}]
    for r in sorted(rows, key=lambda x: (str(x.get("ex_date")), str(x.get("symbol")))):
        ex = _to_date(r.get("ex_date"))
        if ex is None or not r.get("symbol"):
            continue
        rs = round(_f(r.get("rs_expected")), 2)
        hit = None
        for g in groups:
            g_row = g["row"]
            if g_row["symbol"] != r["symbol"]:
                continue
            if abs(round(_f(g_row.get("rs_expected")), 2) - rs) > 0.005:
                continue
            if abs((ex - g["anchor"]).days) <= DUP_EX_DATE_TOLERANCE_DAYS:
                hit = g
                break
        if hit is None:
            groups.append({"anchor": ex,
                           "row": {**r, "ex_date_variants": sorted(ex_date_variants(r))}})
        else:
            hit["row"] = _merge_duplicate_rows(hit["row"], r, gaps)
    return [g["row"] for g in groups]


def entitlements_from_calendar(events, today, gaps=None):
    """PURE: holdings_calendar events[] -> entitlement rows (one per declared dividend).

    Only `type == 'ex_dividend'` rows count. A row with an unparseable date or no symbol
    is DISCLOSED into `gaps` and dropped - never guessed at (Rule #30).
    """
    gaps = gaps if gaps is not None else []
    out = {}
    for ev in (events or []):
        if not isinstance(ev, dict) or ev.get("type") != "ex_dividend":
            continue
        sym = str(ev.get("symbol") or "").upper().strip()
        ex = _to_date(ev.get("date"))
        if not sym or ex is None:
            gaps.append(f"{sym or '(no symbol)'}: calendar event dropped - unusable "
                        f"ex-date {ev.get('date')!r}")
            continue
        try:
            qty = int(ev.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        key = f"{sym}@{ex.isoformat()}"
        out[key] = {
            "key": key,
            "symbol": sym,
            "ex_date": ex.isoformat(),
            "qty": qty,
            "dps": _f(ev.get("amount")) or None,
            "rs_expected": round(_f(ev.get("value")), 2),
            "source": ev.get("source") or "holdings_calendar",
            "first_seen": today.isoformat(),
            "carried_forward": False,
            "ex_date_variants": [ex.isoformat()],
        }
    return dedupe_entitlements(out.values(), gaps)


def merge_entitlements(previous_rows, current_rows, gaps=None):
    """PURE: carry forward every entitlement ever seen; fresh calendar data wins.

    `previous_rows` is this engine's own last artifact (entitlements[]). A row that is no
    longer in the +/-35d calendar window survives, flagged carried_forward=True, keeping
    its original first_seen. A row present in BOTH takes the fresh qty/amount (the broker-
    driven calendar is the better source) but keeps the earlier first_seen.

    Exact-key overwrite runs FIRST (same symbol+date, possibly restated rupees -> fresh wins),
    and only then are the survivors passed through dedupe_entitlements() to collapse the same
    dividend re-listed on a WOBBLED ex-date. Both steps are needed: the first fixes a restated
    amount, the second stops a moved date inventing a second entitlement.
    """
    gaps = gaps if gaps is not None else []
    merged = {}
    for r in (previous_rows or []):
        if not isinstance(r, dict):
            continue
        key = r.get("key") or f"{r.get('symbol')}@{r.get('ex_date')}"
        if not r.get("symbol") or not _to_date(r.get("ex_date")):
            continue
        merged[key] = {
            "key": key,
            "symbol": str(r["symbol"]).upper(),
            "ex_date": str(r["ex_date"])[:10],
            "qty": r.get("qty") or 0,
            "dps": r.get("dps"),
            "rs_expected": round(_f(r.get("rs_expected")), 2),
            "source": r.get("source") or "carried forward",
            "first_seen": r.get("first_seen") or str(r["ex_date"])[:10],
            "carried_forward": True,
            "ex_date_variants": sorted(ex_date_variants(r)),
        }
    for r in (current_rows or []):
        prev = merged.get(r["key"])
        # union, never overwrite: a variant learned in an EARLIER collapse must survive, or a
        # receipt already linked to that spelling would stop settling this row.
        merged[r["key"]] = {**r, "first_seen": (prev or r)["first_seen"],
                            "carried_forward": False,
                            "ex_date_variants": sorted(ex_date_variants(r)
                                                       | ex_date_variants(prev))}
    return sorted(dedupe_entitlements(merged.values(), gaps),
                  key=lambda r: (r["ex_date"], r["symbol"]))


def _normalise_entries(entries, gaps):
    """PURE: ledger entries -> usable rows. Bad dates are disclosed, not silently dropped."""
    out = []
    for e in (entries or []):
        if not isinstance(e, dict):
            continue
        sym = str(e.get("symbol") or "").upper().strip()
        pay = _to_date(e.get("pay_date"))
        rs = _f(e.get("rs_received"))
        if not sym or pay is None or rs <= 0:
            gaps.append(f"{sym or '(no symbol)'}: ledger entry id={e.get('id')} unusable "
                        f"(pay_date={e.get('pay_date')!r}, rs={e.get('rs_received')!r})")
            continue
        out.append({"id": e.get("id"), "symbol": sym, "pay_date": pay,
                    "rs_received": round(rs, 2), "ex_date": _to_date(e.get("ex_date")),
                    "note": e.get("note") or ""})
    return out


def _amount_flag(expected, received):
    """'ok' | 'short' | 'over' - a short credit is usually TDS, but say so, never absorb it."""
    if expected <= 0:
        return "unknown_expected"
    delta = received - expected
    tol = max(expected * FLAG_TOL_PCT, FLAG_TOL_RS)
    if abs(delta) <= tol:
        return "ok"
    return "short" if delta < 0 else "over"


def match_ledger(rows, entries, today, gaps=None):
    """PURE: assign at most ONE ledger receipt to each entitlement.

    Two passes, deliberately in this order:
      1. EXACT LINK - an entry carrying `ex_date` settles exactly that entitlement. This is
         typed truth, so it outranks any amount heuristic. It matches against the row's
         ex_date_variants, not its single canonical date: when two wobbled dates were
         collapsed into one row, a receipt linked to EITHER spelling still settles it.
      2. WINDOW+AMOUNT - for what is left, oldest entitlement first, take the unconsumed
         same-symbol entry inside [ex-7d, ex+120d] whose amount is closest to expected.
    A receipt can never be reused, so N entitlements need N receipts. Leftover receipts come
    back as `unmatched` (real cash we cannot explain - still surfaced).
    """
    gaps = gaps if gaps is not None else []
    pool = list(entries)
    used = set()
    rows = sorted(rows, key=lambda r: (r["ex_date"], r["symbol"]))
    assigned = {}

    for idx, e in enumerate(pool):                                   # pass 1: exact link
        if e["ex_date"] is None:
            continue
        for r in rows:
            if r["key"] in assigned:
                continue
            if r["symbol"] == e["symbol"] and e["ex_date"].isoformat() in ex_date_variants(r):
                assigned[r["key"]] = idx
                used.add(idx)
                break

    for r in rows:                                                   # pass 2: window+amount
        if r["key"] in assigned:
            continue
        ex = _to_date(r["ex_date"])
        lo, hi = ex - timedelta(days=MATCH_BEFORE_DAYS), ex + timedelta(days=MATCH_AFTER_DAYS)
        best, best_delta = None, None
        for idx, e in enumerate(pool):
            if idx in used or e["symbol"] != r["symbol"] or not (lo <= e["pay_date"] <= hi):
                continue
            if e["ex_date"] is not None and e["ex_date"].isoformat() not in ex_date_variants(r):
                continue                      # explicitly linked elsewhere - hands off
            delta = abs(e["rs_received"] - r["rs_expected"])
            if best_delta is None or delta < best_delta or (
                    delta == best_delta and e["pay_date"] < pool[best]["pay_date"]):
                best, best_delta = idx, delta
        if best is not None:
            assigned[r["key"]] = best
            used.add(best)

    out = []
    for r in rows:
        ex = _to_date(r["ex_date"])
        days_since_ex = (today - ex).days
        expected_pay_by = (ex + timedelta(days=PAY_WINDOW_DAYS)).isoformat()
        row = {**r, "days_since_ex": days_since_ex, "expected_pay_by": expected_pay_by,
               "matched_entry_id": None, "rs_received": None, "rs_delta": None,
               "amount_flag": None, "received_on": None,
               "log_command": _log_command(r["symbol"], r["rs_expected"], r["ex_date"])}
        idx = assigned.get(r["key"])
        if idx is not None:
            e = pool[idx]
            flag = _amount_flag(r["rs_expected"], e["rs_received"])
            row.update({
                "status": STATUS_RECEIVED,
                "matched_entry_id": e["id"],
                "rs_received": e["rs_received"],
                "received_on": e["pay_date"].isoformat(),
                "rs_delta": round(e["rs_received"] - r["rs_expected"], 2),
                "amount_flag": flag,
                "match_basis": "ex_date link" if e["ex_date"] is not None else "amount+window",
            })
            if flag in ("short", "over"):
                gaps.append(
                    f"{r['symbol']} {r['ex_date']}: expected Rs {r['rs_expected']:.2f}, "
                    f"logged Rs {e['rs_received']:.2f} ({flag}). TDS/part-credit/wrong entry "
                    f"- worth a look, not auto-corrected.")
        elif ex > today:
            row["status"] = STATUS_UPCOMING
        elif days_since_ex > PAY_WINDOW_DAYS:
            row["status"] = STATUS_OVERDUE
        else:
            row["status"] = STATUS_PENDING
        out.append(row)

    unmatched = [{"entry_id": e["id"], "symbol": e["symbol"],
                  "pay_date": e["pay_date"].isoformat(), "rs_received": e["rs_received"],
                  "note": e["note"],
                  "why": "logged cash with no declared entitlement on record "
                         "(older than the calendar window, a fund/MF payout, or a typo)"}
                 for i, e in enumerate(pool) if i not in used]
    return out, unmatched


# ----------------------------------------------------------------- assembly
def assemble(events, ledger_entries, previous=None, today=None) -> dict:
    """PURE CORE - build the whole artifact from offline inputs (this is what tests drive).

    events         : holdings_calendar.json events[]
    ledger_entries : dividend_ledger.json entries[]
    previous       : this engine's previous artifact (for entitlement carry-forward)
    today          : datetime.date (defaults to UTC today)
    """
    today = today or datetime.now(timezone.utc).date()
    gaps = []

    current = entitlements_from_calendar(events, today, gaps)
    prev_rows = (previous or {}).get("entitlements") or []
    rows = merge_entitlements(prev_rows, current, gaps)
    entries = _normalise_entries(ledger_entries, gaps)
    rows, unmatched = match_ledger(rows, entries, today, gaps)

    entitled = [r for r in rows if r["status"] != STATUS_UPCOMING]
    received = [r for r in entitled if r["status"] == STATUS_RECEIVED]
    overdue = [r for r in entitled if r["status"] == STATUS_OVERDUE]
    pending = [r for r in entitled if r["status"] == STATUS_PENDING]
    upcoming = [r for r in rows if r["status"] == STATUS_UPCOMING]

    rs_entitled = round(sum(r["rs_expected"] for r in entitled), 2)
    rs_confirmed = round(sum(r["rs_received"] or 0.0 for r in received), 2)
    rs_unconfirmed = round(rs_entitled - round(sum(r["rs_expected"] for r in received), 2), 2)

    chase = [{
        "symbol": r["symbol"], "ex_date": r["ex_date"], "qty": r["qty"],
        "rs_expected": r["rs_expected"], "days_since_ex": r["days_since_ex"],
        "expected_pay_by": r["expected_pay_by"],
        "action": (f"Check bank/broker for Rs {r['rs_expected']:.2f} from {r['symbol']} "
                   f"(ex {r['ex_date']}, {r['days_since_ex']}d ago). If it landed, log it; "
                   f"if it did not, ask the registrar."),
        "log_command": r["log_command"],
    } for r in sorted(overdue, key=lambda x: -x["days_since_ex"])]

    return {
        "generated": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        "today": today.isoformat(),
        "honesty": {
            "label": "ENTITLEMENT vs CASH - unmatched means UNKNOWN, never 'not received'",
            "note_en": ("RECEIVED = a real logged credit. Baaki sab UNKNOWN hai: ledger "
                        "khaali hone ka matlab paisa nahi aaya NAHI hai - sirf itna ki "
                        "humne verify nahi kiya. UNKNOWN_OVERDUE = jaake check karo."),
            "pay_window_note": (f"UNKNOWN_PENDING becomes UNKNOWN_OVERDUE after "
                                f"{PAY_WINDOW_DAYS} days. That is an observational rule of "
                                f"thumb for when to LOOK, not a statutory deadline, and it "
                                f"never decides whether cash arrived."),
            "how_to_confirm": ("Only the bank statement / broker (Rule #66) proves a credit. "
                               "Log it on /dividends or with the --log command on each row."),
        },
        "policy": {
            "pay_window_days": PAY_WINDOW_DAYS,
            "match_window_days": [-MATCH_BEFORE_DAYS, MATCH_AFTER_DAYS],
            "amount_flag_tolerance": (f"+/-{int(FLAG_TOL_PCT * 100)}% or Rs {FLAG_TOL_RS:.0f} "
                                      f"- outside this the credit is flagged short/over "
                                      f"(TDS, part-credit, wrong entry), never absorbed"),
            "matching": ("one receipt settles at most one entitlement; ex_date link wins; "
                         "matching itself is not amount-gated (closest credit in window)"),
            "duplicate_ex_date_tolerance_days": DUP_EX_DATE_TOLERANCE_DAYS,
            "deduplication": (f"same symbol + same rupees + ex-dates within "
                              f"{DUP_EX_DATE_TOLERANCE_DAYS} days = ONE dividend whose ex-date "
                              f"moved in the feed, counted once (both dates kept in "
                              f"ex_date_variants). Differing rupees are never collapsed, so a "
                              f"genuine interim+final stays two entitlements."),
        },
        "summary": {
            "entitlements_tracked": len(rows),
            "entitled_count": len(entitled),
            "received_count": len(received),
            "unknown_pending_count": len(pending),
            "unknown_overdue_count": len(overdue),
            "upcoming_count": len(upcoming),
            "rs_entitled": rs_entitled,
            "rs_received_confirmed": rs_confirmed,
            "rs_unconfirmed": rs_unconfirmed,
            "confirmed_pct": round(rs_confirmed / rs_entitled * 100, 1) if rs_entitled > 0 else 0.0,
            "ledger_entries": len(entries),
            "ledger_is_empty": len(entries) == 0,
            "unmatched_receipt_count": len(unmatched),
            "rs_upcoming": round(sum(r["rs_expected"] for r in upcoming), 2),
        },
        "entitlements": rows,
        "chase_these": chase,
        "unmatched_receipts": unmatched,
        "data_gaps": gaps,
        "_meta": _meta(),
    }


def _meta():
    """Rule #67 - dividend_ledger.json is CANONICAL for received cash; this only reads it."""
    try:
        from shared.canonical import meta_block
        return meta_block("derived", "engines/analysis/dividend_reconcile.py",
                          canonical_source="dividend_ledger.json")
    except Exception:
        return {"artifact_type": "derived",
                "generated_by": "engines/analysis/dividend_reconcile.py",
                "schema_version": "1.0",
                "canonical_source": "dividend_ledger.json"}


# ----------------------------------------------------------------- orchestration
def _read_json(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def build(write=True) -> dict:
    """Read calendar + ledger + our own previous artifact -> reconcile -> persist."""
    cal = _read_json(CALENDAR_FILE) or {}
    events = cal.get("events") or []
    previous = _read_json(OUTPUT_FILE)

    from shared import dividend_ledger as dl
    store = dl.load()

    data = assemble(events, store.get("entries", []), previous=previous)
    data["basis"] = {
        "entitlement_source": "outputs/reports/holdings_calendar.json (events[], rolling +/-35d)",
        "entitlement_source_generated": cal.get("generated"),
        "cash_source": "dividend_ledger.json (manually logged, broker/bank-confirmed)",
        "cash_source_updated": store.get("updated_at"),
        "carry_forward": "entitlements seen in earlier runs are retained by this artifact",
        "currency": "INR",
    }
    # the canonical realised-cash KPIs, READ from the ledger, never recomputed (Rule #67)
    try:
        data["ledger_summary"] = dl.summary(store)
    except Exception as e:
        data["data_gaps"].append(f"ledger summary unavailable ({type(e).__name__})")
    if not events:
        data["data_gaps"].insert(0, "holdings_calendar.json missing or has no events - "
                                    "only carried-forward entitlements are shown")
    if write:
        write_json(OUTPUT_FILE, data)
    return data


def log_receipt(symbol, rs, pay_date=None, ex_date=None, note="", force=False) -> dict:
    """Record a real credit in the ledger (the goal metric), refusing an obvious double-log.

    Returns the saved entry. Raises ValueError on bad input or a duplicate (unless force).
    """
    from shared import dividend_ledger as dl
    row = {"symbol": symbol, "rs_received": rs, "pay_date": pay_date,
           "ex_date": ex_date, "note": note}
    store = dl.load()
    dup = dl.find_duplicate(store, row)
    if dup and not force:
        raise ValueError(f"already logged: id={dup['id']} {dup['symbol']} "
                         f"{dup['pay_date']} Rs {dup['rs_received']} (use --force to add anyway)")
    store = dl.add_entry(store, row)
    dl.save(store)
    return store["entries"][0]


# ----------------------------------------------------------------- CLI
_ICON = {STATUS_RECEIVED: "[OK]  ", STATUS_PENDING: "[wait]",
         STATUS_OVERDUE: "[CHK] ", STATUS_UPCOMING: "[soon]"}


def _print(d):
    s = d["summary"]
    print("=" * 78)
    print("DIVIDEND RECONCILE - entitlement vs cash actually received")
    print("=" * 78)
    print(f"  {d['honesty']['label']}")
    print(f"\n  Entitled so far : Rs {s['rs_entitled']:.2f} across {s['entitled_count']} dividend(s)")
    print(f"  Confirmed cash  : Rs {s['rs_received_confirmed']:.2f}  ({s['confirmed_pct']}% verified)")
    print(f"  UNVERIFIED      : Rs {s['rs_unconfirmed']:.2f}  "
          f"({s['unknown_overdue_count']} to check, {s['unknown_pending_count']} still in window)")
    if s["ledger_is_empty"]:
        print("  NOTE: the ledger is EMPTY - so nothing is confirmed. That is not the same "
              "as 'nothing arrived'.")
    print(f"\n  {'STATUS':<7} {'SYMBOL':<14}{'EX-DATE':<12}{'QTY':>4} {'Rs DUE':>9} "
          f"{'Rs GOT':>9}  AGE")
    for r in d["entitlements"]:
        got = f"{r['rs_received']:.2f}" if r["rs_received"] is not None else "?"
        age = f"{r['days_since_ex']}d" if r["days_since_ex"] >= 0 else f"in {-r['days_since_ex']}d"
        flag = "" if r["amount_flag"] in (None, "ok") else f"  <-- {r['amount_flag'].upper()}"
        cf = " *" if r.get("carried_forward") else ""
        print(f"  {_ICON.get(r['status'], '      ')} {r['symbol']:<14}{r['ex_date']:<12}"
              f"{r['qty']:>4} {r['rs_expected']:>9.2f} {got:>9}  {age}{cf}{flag}")
    if d["chase_these"]:
        print(f"\n  CHASE THESE ({len(d['chase_these'])}) - past the ~{PAY_WINDOW_DAYS}d window, "
              f"status UNKNOWN:")
        for c in d["chase_these"]:
            print(f"    - {c['symbol']:<12} Rs {c['rs_expected']:>7.2f}  ex {c['ex_date']} "
                  f"({c['days_since_ex']}d ago, expected by {c['expected_pay_by']})")
        print("\n  Log one when you find it:")
        print(f"    {d['chase_these'][0]['log_command']}")
        print("    ...or use the /dividends page.")
    else:
        print("\n  CHASE THESE: (none past the window right now)")
    if d["unmatched_receipts"]:
        print(f"\n  UNMATCHED RECEIPTS ({len(d['unmatched_receipts'])}) - logged cash we "
              f"cannot tie to a known entitlement:")
        for u in d["unmatched_receipts"]:
            print(f"    - {u['symbol']:<12} Rs {u['rs_received']:>7.2f} on {u['pay_date']}")
    if d.get("ledger_summary"):
        ls = d["ledger_summary"]
        print(f"\n  Realised run-rate (canonical, from the ledger): Rs {ls['run_rate_monthly']}/mo "
              f"= {ls['pct_of_goal']}% of the Rs 25,000/mo goal")
    if d["data_gaps"]:
        print(f"\n  Data gaps ({len(d['data_gaps'])}):")
        for g in d["data_gaps"][:8]:
            print(f"    - {g}")
    print(f"\nSaved to {OUTPUT_FILE}")


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv[1:])
    if "--log" in argv:
        i = argv.index("--log")
        rest = argv[i + 1:]
        if len(rest) < 2:
            print("usage: --log SYMBOL RUPEES [PAY_DATE] [--ex EX_DATE] [--note TEXT] [--force]")
            return 2
        ex = note = None
        force = "--force" in rest
        if "--ex" in rest:
            j = rest.index("--ex")
            ex = rest[j + 1] if len(rest) > j + 1 else None
        if "--note" in rest:
            j = rest.index("--note")
            note = " ".join(rest[j + 1:]) if len(rest) > j + 1 else ""
        positional = []
        skip = False
        for tok in rest:
            if skip:
                skip = False
                continue
            if tok in ("--ex", "--note"):
                skip = True
                continue
            if tok == "--force":
                continue
            positional.append(tok)
        symbol, rupees = positional[0], positional[1]
        pay = positional[2] if len(positional) > 2 else None
        if ex in ("<EX_DATE>", "None"):
            ex = None
        if pay in ("<PAY_DATE>", "None"):
            pay = None
        try:
            saved = log_receipt(symbol, rupees, pay, ex, note or "", force=force)
        except ValueError as e:
            print(f"REFUSED: {e}")
            return 1
        print(f"logged: {saved['symbol']} Rs {saved['rs_received']:.2f} on {saved['pay_date']}"
              + (f" (ex {saved['ex_date']})" if saved.get("ex_date") else ""))
        print("-" * 78)
    _print(build(write=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
