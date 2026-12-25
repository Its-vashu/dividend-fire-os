"""
CAS IMPORT — reconcile the registrars' Consolidated Account Statement against this repo's
own stores (assets.json for funds, holdings.json for equity lots).

THE PROBLEM IT EXISTS TO SETTLE
-------------------------------
Two views of the same mutual-fund portfolio disagree:

    broker app        fewer funds, a lower invested amount
    aggregator app    more funds, a higher invested amount   (CAMS/KFin, PAN-level)

The INVESTED capital differs, and the extra fund is a **Regular**-plan holding, i.e. one
leaking an expense ratio, that the broker view shows with `units: null`, which is why
outputs/reports/mf_leak.json correctly refuses to quantify its leak. Neither app is the authority. The CAS is: issued by the registrars
against the PAN, covering every folio at every AMC. That is Rule #66 in its strongest form.

WHAT IT DOES
------------
  * finds a CAS the owner has saved locally (nothing is ever fetched or uploaded — Rule #10);
  * parses it on-device via shared/cas_parser.py;
  * reconciles scheme-by-scheme against assets.json: which folios exist only in one place,
    which unit counts and costs differ, and by how much;
  * attributes the invested gap to NAMED funds instead of hand-waving at a round number;
  * proposes buy_date backfill, and states honestly where it CANNOT help;
  * emits a PROPOSED patch to assets.json — every line citing the statement text it came
    from. Applying it is a separate, explicit act (`--apply`).

WITH NO STATEMENT PRESENT it emits exactly one thing: NO_CAS_SUPPLIED. No partial
reconciliation, no estimated units, no "approximately". A guessed unit count
would close the gap on paper and be wrong in reality — the precise failure
Rule #1 forbids.

Run:
  python engines/data/cas_import.py                     # reconcile (or say there is no CAS)
  python engines/data/cas_import.py --file <path.pdf> --password <pw>
  python engines/data/cas_import.py --apply             # write the proven fields to assets.json
"""
from __future__ import annotations

import os
import sys
import glob
from datetime import datetime

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared.cas_parser import normalise_scheme_name, detect_plan

# Where the owner drops the statement. broker_statements/ is gitignored, and .gitignore
# already carries cas_*.pdf patterns — the file must never reach a commit.
CAS_DIR = os.path.join(_ROOT, "broker_statements", "cas")
ARTIFACT = "cas_reconciliation.json"
# Ask for the "Detailed" statement: the "Summary" one has no transactions to check against.
HOW_TO_DOC = "https://www.camsonline.com (Statements > CAS - CAMS+KFintech, option Detailed)"

UNIT_TOL = 0.001        # units are printed to 3-4 dp; below this is rounding, not a break
COST_TOL = 1.0          # rupees


# --------------------------------------------------------------------- discovery
def find_cas_files(cas_dir: str = CAS_DIR) -> list:
    """Every plausible statement file in `cas_dir`, newest first. [] when the directory is
    absent — an absent directory is the NORMAL state until the owner saves a statement, so
    it must not be an error."""
    if not cas_dir or not os.path.isdir(cas_dir):
        return []
    found = []
    for pat in ("*.pdf", "*.PDF", "*.txt"):
        found.extend(glob.glob(os.path.join(cas_dir, pat)))
    return sorted(set(found), key=lambda p: os.path.getmtime(p), reverse=True)


def _meta(kind: str = "canonical-adjacent"):
    try:
        from shared.canonical import meta_block
        return meta_block(kind, "engines/data/cas_import.py",
                          canonical_source="assets.json (MF) + holdings.json (equity lots)")
    except Exception:
        return {"artifact_type": kind, "generated_by": "engines/data/cas_import.py"}


def no_cas_artifact(reason: str) -> dict:
    """The ONLY thing emitted when no statement is present.

    Deliberately minimal. Every reconciliation key is absent rather than null, so no
    downstream reader can mistake "unknown" for "zero" or "reconciled".
    """
    return {
        "_meta": _meta(),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "NO_CAS_SUPPLIED",
        "message": ("No CAS supplied - cannot reconcile. Nothing is estimated here: the "
                    "unit counts and costs this would settle are simply not known until "
                    "the statement exists."),
        "reason": reason,
        "expected_dir": os.path.relpath(CAS_DIR, _ROOT).replace("\\", "/"),
        "how_to_get_one": HOW_TO_DOC,
    }


# --------------------------------------------------------------------- traversal
def iter_schemes(cas: dict):
    """Every scheme across every folio, with folio/AMC carried down onto the row."""
    for folio in (cas or {}).get("folios", []) or []:
        for sch in folio.get("schemes", []) or []:
            row = dict(sch)
            row.setdefault("folio", folio.get("folio"))
            row.setdefault("amc", folio.get("amc"))
            yield row


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _store_cost(asset: dict):
    """A store row's invested cost = units x buy_nav. None when either is unknown — an
    unknown cost must never be counted as zero, which would silently shrink the gap."""
    u, b = _f(asset.get("units")), _f(asset.get("buy_nav"))
    if u is None or b is None:
        return None
    return round(u * b, 2)


def _scheme_key(sch: dict) -> str:
    """Identity of a SCHEME independent of which folio it sits in."""
    if sch.get("isin"):
        return f"isin:{str(sch['isin']).strip().upper()}"
    if sch.get("amfi_code"):
        return f"code:{str(sch['amfi_code']).strip()}"
    return f"name:{normalise_scheme_name(sch.get('scheme_name'))}"


def aggregate_schemes(cas: dict) -> list:
    """One row per SCHEME, summed across folios.

    Holding one fund in two folios is ordinary — a second folio appears the moment a
    purchase is routed through a different platform. assets.json has a single row per fund,
    so comparing folio-by-folio would make BOTH folios look wrong and would double-count
    the invested gap. Units, cost and market value are summed; every contributing folio is
    kept in `folios`; transactions are merged and re-sorted so the earliest purchase across
    all folios is the one that dates the holding.
    """
    groups = {}
    for sch in iter_schemes(cas):
        k = _scheme_key(sch)
        g = groups.get(k)
        if g is None:
            g = {**sch, "folios": [], "transactions": [], "folio_count": 0,
                 "closing_units": None, "cost_value": None, "market_value": None}
            groups[k] = g
        for field in ("closing_units", "cost_value", "market_value"):
            v = _f(sch.get(field))
            if v is not None:
                g[field] = round((g[field] or 0.0) + v, 6)
        if sch.get("folio") and sch["folio"] not in g["folios"]:
            g["folios"].append(sch["folio"])
        g["folio_count"] = len(g["folios"])
        g["transactions"].extend(sch.get("transactions") or [])
    for g in groups.values():
        g["transactions"].sort(key=lambda t: (t.get("date") is None, t.get("date")))
        g["closed"] = (g["closing_units"] is not None and abs(g["closing_units"]) < UNIT_TOL)
    return list(groups.values())


# --------------------------------------------------------------------- matching
def match_schemes(cas: dict, assets: dict) -> dict:
    """Join CAS schemes to assets.json MF rows.

    Match preference is deliberate: ISIN (globally unique) > scheme_code (AMFI, unique per
    plan) > normalised name (a fallback, because two funds from one AMC can normalise
    close together). `matched_on` records which key won so you can judge the join.
    """
    rows = list((assets or {}).get("mf", []) or [])
    by_isin, by_code, by_name = {}, {}, {}
    for a in rows:
        if a.get("isin"):
            by_isin.setdefault(str(a["isin"]).strip().upper(), a)
        if a.get("scheme_code"):
            by_code.setdefault(str(a["scheme_code"]).strip(), a)
        nm = normalise_scheme_name(a.get("amfi_name") or a.get("name"))
        if nm:
            by_name.setdefault(nm, a)

    matched, only_in_cas, used = [], [], set()
    for sch in aggregate_schemes(cas):
        asset, how = None, None
        isin = (sch.get("isin") or "").strip().upper()
        code = (str(sch.get("amfi_code")) if sch.get("amfi_code") else "").strip()
        name = normalise_scheme_name(sch.get("scheme_name"))
        if isin and isin in by_isin:
            asset, how = by_isin[isin], "isin"
        elif code and code in by_code:
            asset, how = by_code[code], "scheme_code"
        elif name and name in by_name:
            asset, how = by_name[name], "name"
        if asset is None:
            only_in_cas.append(sch)
            continue
        used.add(id(asset))
        matched.append({"cas": sch, "asset": asset, "matched_on": how,
                        "deltas": scheme_deltas(sch, asset)})
    only_in_assets = [a for a in rows if id(a) not in used]
    return {"matched": matched, "only_in_cas": only_in_cas, "only_in_assets": only_in_assets}


def scheme_deltas(cas_scheme: dict, asset: dict) -> dict:
    """Statement minus store, per scheme.

    `units_agree` is TRI-STATE on purpose: True / False / None. None means the store has no
    unit count at all, which is neither agreement nor disagreement, and
    collapsing it to False would misreport a hole as a conflict.
    """
    cas_u, store_u = _f(cas_scheme.get("closing_units")), _f(asset.get("units"))
    cas_c, store_c = _f(cas_scheme.get("cost_value")), _store_cost(asset)
    missing = store_u is None

    units_delta = None if missing or cas_u is None else round(cas_u - store_u, 6)
    units_agree = None if units_delta is None else abs(units_delta) <= UNIT_TOL
    cost_delta = None if (cas_c is None or store_c is None) else round(cas_c - store_c, 2)
    cost_agree = None if cost_delta is None else abs(cost_delta) <= COST_TOL

    cas_plan = cas_scheme.get("plan") or detect_plan(cas_scheme.get("scheme_name"))
    store_plan = asset.get("plan") or "Unknown"
    return {
        "cas_units": cas_u, "store_units": store_u, "store_units_missing": missing,
        "units_delta": units_delta, "units_agree": units_agree,
        "cas_cost": cas_c, "store_cost": store_c,
        "cost_delta": cost_delta, "cost_agree": cost_agree,
        "cas_plan": cas_plan, "store_plan": store_plan,
        "plan_agree": (cas_plan == store_plan) if cas_plan != "Unknown" else None,
    }


# --------------------------------------------------------------------- the gap
def invested_gap(cas: dict, assets: dict) -> dict:
    """The invested-capital gap, ATTRIBUTED to named funds.

    A bare "Rs X gap" is not actionable. What is actionable: which specific schemes
    the statement can account for that the store cannot, and how much is left over after
    those are named (`residual`). A non-zero residual means something is still unexplained
    and must not be waved away.
    """
    schemes = list(iter_schemes(cas))
    cas_invested = round(sum(c for c in (_f(s.get("cost_value")) for s in schemes)
                             if c is not None), 2)
    rows = list((assets or {}).get("mf", []) or [])
    store_invested = round(sum(c for c in (_store_cost(a) for a in rows) if c is not None), 2)

    m = match_schemes(cas, assets)
    attribution = []
    for sch in m["only_in_cas"]:
        attribution.append({"scheme_name": sch.get("scheme_name"), "folio": sch.get("folio"),
                            "cas_cost": _f(sch.get("cost_value")),
                            "why": "in the statement, absent from assets.json"})
    for row in m["matched"]:
        if row["deltas"]["store_units_missing"]:
            attribution.append({"scheme_name": row["cas"].get("scheme_name"),
                                "folio": row["cas"].get("folio"),
                                "cas_cost": _f(row["cas"].get("cost_value")),
                                "why": "matched, but assets.json has no unit count so its "
                                       "cost could not be counted locally"})
    named = round(sum(a["cas_cost"] for a in attribution if a["cas_cost"] is not None), 2)
    gap = round(cas_invested - store_invested, 2)
    return {
        "cas_invested": cas_invested,
        "store_invested": store_invested,
        "gap": gap,
        "attribution": attribution,
        "named_total": named,
        "residual": round(gap - named, 2),
        "store_rows_without_units": [a.get("key") for a in rows if _f(a.get("units")) is None],
        "note": ("store_invested counts ONLY rows whose units are known; rows without units "
                 "are listed separately rather than counted as zero."),
    }


# --------------------------------------------------------------------- buy dates
def buy_date_candidates(cas: dict) -> list:
    """First UNIT-ADDING transaction per scheme = the earliest purchase the statement proves.

    Stamp-duty / STT / TDS / dividend-payout rows are skipped: they carry an amount but no
    units, and on a first-purchase day the duty row is often printed FIRST, so a naive
    "first row wins" would date the holding to a fee.
    """
    out = []
    for sch in aggregate_schemes(cas):
        first = None
        for t in sorted((sch.get("transactions") or []),
                        key=lambda x: (x.get("date") is None, x.get("date"))):
            if t.get("changes_units") and t.get("direction", 0) > 0 and t.get("date"):
                first = t
                break
        out.append({
            "key": (str(sch.get("amfi_code")) if sch.get("amfi_code")
                    else (sch.get("isin") or normalise_scheme_name(sch.get("scheme_name")))),
            "scheme_name": sch.get("scheme_name"),
            "folios": sch.get("folios") or ([sch.get("folio")] if sch.get("folio") else []),
            "first_purchase_date": first["date"].isoformat() if first else None,
            "first_purchase_txn": first["description"] if first else None,
        })
    return out


def equity_backfill_note(cas: dict, holdings: dict) -> dict:
    """What a MUTUAL-FUND CAS can do for the 35-of-38 equity lots with no buy_date: nothing.

    Saying so explicitly matters. The CAS was partly justified by "it backfills buy_date",
    and that is true for FUNDS only. Equity lots sit in a DEMAT account, whose statement is
    a different document from a different issuer (NSDL/CDSL), and even that is a holding
    statement unless a transaction statement is requested.
    """
    lots = (holdings or {}).get("lots", []) or []
    missing = [l for l in lots if not l.get("buy_date")]
    src = (cas or {}).get("source", "")
    is_mf_cas = src.upper() in ("CAMS", "KFINTECH", "CAMS_KFINTECH", "")
    return {
        "lots_total": len(lots),
        "lots_missing_buy_date": len(missing),
        "equity_lots_backfillable": 0 if is_mf_cas else None,
        "symbols_missing_buy_date": sorted({l.get("symbol") for l in missing if l.get("symbol")}),
        "why": ("A mutual-fund CAS (CAMS/KFintech) contains no equity holdings, so it cannot "
                "date a single equity lot. Equity purchase dates live in a DEMAT statement "
                "(NSDL/CDSL eCAS - and specifically a TRANSACTION statement, not a holding "
                "statement) or in the broker's own contract notes / tax P&L."),
    }


# --------------------------------------------------------------------- patch proposal
def _evidence(sch: dict, field: str, value) -> str:
    bits = [f"CAS {sch.get('registrar') or ''}".strip(), f"folio {sch.get('folio')}",
            sch.get("scheme_name") or ""]
    asof = sch.get("nav_date")
    tail = f" as on {asof.isoformat()}" if hasattr(asof, "isoformat") else ""
    return f"{' | '.join(b for b in bits if b)} -> {field} = {value}{tail}"


def plan_assets_patch(match: dict) -> list:
    """PROPOSED edits to assets.json. Proposal only — nothing here writes.

    Only fields the statement PROVES are proposed, and only where the store is wrong or
    empty. A field that already agrees is left alone so the diff stays readable and every
    line is a real correction.
    """
    patch = []
    for row in match.get("matched", []):
        sch, asset, d = row["cas"], row["asset"], row["deltas"]

        cas_u = d["cas_units"]
        if cas_u is not None and (d["store_units_missing"] or d["units_agree"] is False):
            patch.append({"key": asset.get("key"), "id": asset.get("id"), "field": "units",
                          "from": _f(asset.get("units")), "to": cas_u,
                          "evidence": _evidence(sch, "closing unit balance", cas_u)})

        cas_c, cas_units = d["cas_cost"], d["cas_units"]
        if _f(asset.get("buy_nav")) is None and cas_c and cas_units:
            buy_nav = round(cas_c / cas_units, 4)
            patch.append({"key": asset.get("key"), "id": asset.get("id"), "field": "buy_nav",
                          "from": None, "to": buy_nav,
                          "evidence": _evidence(sch, "cost value / units", f"{cas_c}/{cas_units}")})

        if d["cas_plan"] != "Unknown" and d["store_plan"] != d["cas_plan"]:
            patch.append({"key": asset.get("key"), "id": asset.get("id"), "field": "plan",
                          "from": d["store_plan"], "to": d["cas_plan"],
                          "evidence": _evidence(sch, "plan (from scheme name)", d["cas_plan"])})

        if not asset.get("isin") and sch.get("isin"):
            patch.append({"key": asset.get("key"), "id": asset.get("id"), "field": "isin",
                          "from": None, "to": sch["isin"],
                          "evidence": _evidence(sch, "ISIN", sch["isin"])})
    return patch


# --------------------------------------------------------------------- build
def build(write: bool = True, cas_dir: str = CAS_DIR, cas_path: str = None,
          password: str = None) -> dict:
    """Reconcile if a statement exists; otherwise say so and emit nothing else."""
    path = cas_path
    if not path:
        files = find_cas_files(cas_dir)
        if not files:
            out = no_cas_artifact(
                f"no .pdf/.txt found in {os.path.relpath(cas_dir, _ROOT).replace(chr(92), chr(47))}"
                if os.path.isdir(cas_dir) else
                f"directory {os.path.relpath(cas_dir, _ROOT).replace(chr(92), chr(47))} does not exist yet")
            if write:
                write_json(output_path(ARTIFACT, "reports"), out)
            return out
        path = files[0]

    from shared import cas_parser
    cas = cas_parser.parse_cas_file(path, password=password)

    from shared import assets_store, holdings_store
    assets = assets_store.load()
    holdings = holdings_store.load()

    match = match_schemes(cas, assets)
    out = {
        "_meta": _meta(),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "RECONCILED",
        "statement": {
            "file": os.path.basename(path),
            "source": cas.get("source"),
            "period": {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                       for k, v in (cas.get("period") or {}).items()},
            "folios": len(cas.get("folios") or []),
            "schemes": len(list(iter_schemes(cas))),
            "warnings": cas.get("warnings") or [],
        },
        "matched": [{"key": r["asset"].get("key"), "scheme_name": r["cas"].get("scheme_name"),
                     "folios": r["cas"].get("folios") or [], "matched_on": r["matched_on"],
                     **r["deltas"]} for r in match["matched"]],
        "only_in_cas": [{"scheme_name": s.get("scheme_name"), "folios": s.get("folios") or [],
                         "closed": s.get("closed"),
                         "amc": s.get("amc"), "plan": s.get("plan"),
                         "closing_units": s.get("closing_units"),
                         "cost_value": s.get("cost_value")} for s in match["only_in_cas"]],
        "only_in_assets": [{"key": a.get("key"), "name": a.get("name"),
                            "scheme_code": a.get("scheme_code")} for a in match["only_in_assets"]],
        "invested_gap": invested_gap(cas, assets),
        "buy_date_candidates": buy_date_candidates(cas),
        "equity": equity_backfill_note(cas, holdings),
        "assets_patch": plan_assets_patch(match),
        "note": ("Statement-vs-store reconciliation. The statement is the authority on what "
                 "is held (Rule #66); assets.json is corrected TO it, never the reverse. "
                 "assets_patch is a PROPOSAL - run with --apply to write it."),
    }
    if write:
        write_json(output_path(ARTIFACT, "reports"), out)
    return out


# --------------------------------------------------------------------- apply
# Only these assets.json fields are provable from a CAS. sip_amount, sip_paused_until,
# nav and name are NOT: a statement records what was bought, not what is scheduled, and
# NAV is refreshed from AMFI. A patch line is data, so the whitelist is enforced here at
# the write boundary rather than trusted from whoever produced the list.
APPLIABLE_FIELDS = ("units", "buy_nav", "plan", "isin", "scheme_code")


def apply_patch(patch: list, dry_run: bool = True, store_path: str = None) -> dict:
    """Write statement-proven fields into assets.json. Never called by build().

    Three guards, in order: the field must be on the provable whitelist, the line must
    cite statement evidence, and the row must already exist. A timestamped backup is
    written BEFORE the first mutation, matching the repo's existing .bak- convention, so a
    bad import is always one file-copy away from being undone.
    """
    import json
    import shutil
    from shared import assets_store

    path = store_path or assets_store.ASSETS_FILE
    store = assets_store.load(path)
    applied, skipped = [], []
    for p in patch:
        field = p.get("field")
        if field not in APPLIABLE_FIELDS:
            skipped.append({**p, "why": f"field {field!r} is not provable from a CAS"})
            continue
        if not p.get("evidence"):
            skipped.append({**p, "why": "no statement evidence"})
            continue
        row = next((m for m in store.get("mf", []) if m.get("key") == p.get("key")), None)
        if row is None:
            skipped.append({**p, "why": "key not in assets.json"})
            continue
        applied.append(p)

    backup = None
    if not dry_run and applied:
        backup = f"{path}.bak-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}"
        shutil.copy2(path, backup)
        for p in applied:
            row = next(m for m in store["mf"] if m.get("key") == p["key"])
            row[p["field"]] = p["to"]
        assets_store.save(store, path)

    return {"applied": applied, "skipped": skipped, "dry_run": dry_run,
            "backup": os.path.basename(backup) if backup else None,
            "store": os.path.basename(path)}


def _print(out: dict) -> None:
    if out.get("status") == "NO_CAS_SUPPLIED":
        print("CAS IMPORT - NO CAS SUPPLIED, cannot reconcile.")
        print(f"  reason : {out['reason']}")
        print(f"  put it in : {out['expected_dir']}/  (gitignored)")
        print(f"  how to get one : {out['how_to_get_one']}")
        return
    g = out["invested_gap"]
    st = out["statement"]
    print(f"CAS IMPORT - {st['source']} {st['file']} · {st['folios']} folios / {st['schemes']} schemes")
    print(f"  invested: statement Rs {g['cas_invested']:,.2f} vs store Rs {g['store_invested']:,.2f} "
          f"-> GAP Rs {g['gap']:,.2f} (named Rs {g['named_total']:,.2f}, residual Rs {g['residual']:,.2f})")
    for a in g["attribution"]:
        print(f"    + {a['scheme_name']} - Rs {a['cas_cost']} ({a['why']})")
    for m in out["matched"]:
        flag = {True: "ok", False: "DIFFERS", None: "store has no units"}[m["units_agree"]]
        print(f"  {m['key'] or '?':20} [{m['matched_on']:11}] units {m['cas_units']} vs "
              f"{m['store_units']} - {flag}")
    for s in out["only_in_cas"]:
        print(f"  ONLY IN CAS: {s['scheme_name']} ({s['plan']}) units {s['closing_units']}")
    for a in out["only_in_assets"]:
        print(f"  ONLY IN STORE: {a['key']}")
    e = out["equity"]
    print(f"  equity: {e['lots_missing_buy_date']}/{e['lots_total']} lots lack buy_date; "
          f"backfillable from THIS statement: {e['equity_lots_backfillable']}")
    print(f"  proposed assets.json edits: {len(out['assets_patch'])} (run --apply to write)")


if __name__ == "__main__":
    args = sys.argv[1:]
    def _arg(flag):
        return args[args.index(flag) + 1] if flag in args and len(args) > args.index(flag) + 1 else None

    result = build(write=True, cas_path=_arg("--file"), password=_arg("--password"))
    _print(result)
    if "--apply" in args:
        if result.get("status") != "RECONCILED":
            print("\n--apply refused: there is no statement to prove anything from.")
        else:
            res = apply_patch(result["assets_patch"], dry_run=False)
            print(f"\napplied {len(res['applied'])} field(s) to assets.json; "
                  f"skipped {len(res['skipped'])}")
