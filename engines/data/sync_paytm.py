"""
sync_paytm.py — READ-ONLY Paytm Money holdings sync.

STRICTLY READ-ONLY (Rule #57): this file contains NO order / trade / modify / GTT
functions and never will. It ONLY reads your Paytm Money holdings via the Open API
and RECONCILES them against the local holdings store (holdings.json), printing a diff.
The broker is the holdings authority (Rule #66) — but nothing local is overwritten
without --apply, and even then existing lots (with their buy_date / gtt) are never
silently rewritten: only Paytm symbols MISSING locally are added, and qty/avg
mismatches are REPORTED for you to fix in /portfolio. You stay in control.

CREDENTIALS (Rule #10): api_key + api_secret live in .paytm_secrets.json at the repo
root — gitignored, NEVER committed, NEVER pasted into chat. The short-lived (daily)
access_token is cached there too.

SETUP (one-time, in YOUR OWN Chrome — automation is Akamai-blocked): see
docs/PAYTM_SYNC_SETUP.md. Copy your API Key + Secret into .paytm_secrets.json
(template: .paytm_secrets.example.json).

RUN:
  python engines/data/sync_paytm.py            # login (once/day) + show holdings diff
  python engines/data/sync_paytm.py --apply    # also ADD missing Paytm holdings to holdings.json

NOTE: endpoint paths follow the Paytm Money Open API as documented; if Paytm changes
them the call will fail with a clear message — fix the URL constants below against the
current docs (https://developer.paytmmoney.com). This module was authored without live
credentials, so the first real run is the true integration test.
"""
from __future__ import annotations

import json
import os
import sys

# repo root on path so `shared` imports work when run as a script
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import holdings_store as hs
from shared.paths import write_json

SECRETS_FILE = os.path.join(_ROOT, ".paytm_secrets.json")

# --- Paytm Money Open API (verify against https://developer.paytmmoney.com docs) ---
LOGIN_URL_TMPL = "https://login.paytmmoney.com/merchant-login?apiKey={api_key}&state=portfoliosync"
TOKEN_URL = "https://developer.paytmmoney.com/accounts/v2/gettoken"
HOLDINGS_URL = "https://developer.paytmmoney.com/holdings/v1/get-user-holdings-data"
HTTP_TIMEOUT = 20

# This module is read-only. Any URL containing these is an ORDER endpoint and must
# never be added here — a guard so a future edit can't quietly turn this into a trader.
_FORBIDDEN_URL_PARTS = ("order", "place", "trade", "gtt", "modify", "cancel", "exit")


def _assert_read_only():
    for url in (LOGIN_URL_TMPL, TOKEN_URL, HOLDINGS_URL):
        low = url.lower()
        for bad in _FORBIDDEN_URL_PARTS:
            if bad in low.split("paytmmoney.com/")[-1]:
                raise RuntimeError(
                    f"REFUSING TO RUN: '{bad}' in an endpoint — sync_paytm is READ-ONLY (Rule #57)."
                )


# ----------------------------------------------------------------- secrets
def load_secrets() -> dict:
    if not os.path.exists(SECRETS_FILE):
        raise SystemExit(
            "No .paytm_secrets.json found. Copy .paytm_secrets.example.json -> "
            ".paytm_secrets.json and fill in your API Key + Secret (see docs/PAYTM_SYNC_SETUP.md)."
        )
    with open(SECRETS_FILE, encoding="utf-8") as f:
        s = json.load(f)
    if not s.get("api_key") or not s.get("api_secret"):
        raise SystemExit("api_key / api_secret missing in .paytm_secrets.json")
    return s


def _save_secrets(s: dict) -> None:
    write_json(SECRETS_FILE, s)
    try:
        os.chmod(SECRETS_FILE, 0o600)
    except Exception:
        pass


# ----------------------------------------------------------------- auth (interactive)
def _login_and_get_token(s: dict) -> str:
    """Interactive daily login: print the URL, user logs in in their OWN browser,
    pastes back the requestToken from the redirect, we exchange it for an access_token."""
    import requests

    print("\n1) Open this URL in your browser and log in to Paytm Money:\n")
    print("   " + LOGIN_URL_TMPL.format(api_key=s["api_key"]))
    print("\n2) After login you'll be redirected to http://127.0.0.1/?requestToken=XXXX")
    print("   Copy the requestToken value from that URL and paste it here.\n")
    request_token = input("requestToken: ").strip()
    if not request_token:
        raise SystemExit("No requestToken entered.")

    resp = requests.post(
        TOKEN_URL,
        json={"api_key": s["api_key"], "api_secret_key": s["api_secret"],
              "request_token": request_token},
        timeout=HTTP_TIMEOUT,
    )
    if resp.status_code != 200:
        raise SystemExit(f"Token exchange failed ({resp.status_code}): {resp.text[:300]}")
    data = resp.json()
    token = data.get("access_token") or data.get("data", {}).get("access_token")
    if not token:
        raise SystemExit(f"No access_token in response: {str(data)[:300]}")
    s["access_token"] = token
    _save_secrets(s)
    print("Access token cached (.paytm_secrets.json).")
    return token


# ----------------------------------------------------------------- read holdings
def fetch_holdings(access_token: str) -> list:
    """GET holdings (READ-ONLY) -> [{symbol, qty, avg}]. Defensive about field names."""
    import requests

    resp = requests.get(HOLDINGS_URL, headers={"x-jwt-token": access_token}, timeout=HTTP_TIMEOUT)
    if resp.status_code in (401, 403):
        raise PermissionError("token expired/invalid")
    if resp.status_code != 200:
        raise SystemExit(f"Holdings fetch failed ({resp.status_code}): {resp.text[:300]}")
    payload = resp.json()
    rows = payload.get("data") or payload.get("holdings") or (payload if isinstance(payload, list) else [])
    out = []
    for r in rows:
        sym = (r.get("nse_symbol") or r.get("symbol") or r.get("display_name")
               or r.get("security_name") or r.get("tradingsymbol") or "")
        qty = r.get("quantity", r.get("qty", r.get("total_qty")))
        avg = (r.get("cost_price") or r.get("avg_price") or r.get("average_price")
               or r.get("buy_avg"))
        try:
            qty = int(float(qty))
            avg = float(avg)
        except (TypeError, ValueError):
            continue
        # A non-finite qty/price (NaN/Inf from a malformed or MITM'd response) must never
        # reach holdings.json. float("nan") passes float() silently, so check explicitly
        # (Rule #1/#30 -- a fabricated price feeding the authority file).
        if not (avg == avg and avg not in (float("inf"), float("-inf"))):
            continue
        if not sym or qty <= 0:
            continue
        out.append({"symbol": hs.normalize_symbol(sym), "qty": qty, "avg": round(avg, 2)})
    return out


# ----------------------------------------------------------------- reconcile
def reconcile(broker: list) -> dict:
    """Diff Paytm broker holdings vs LOCAL Paytm lots (other brokers ignored)."""
    local_lots = [l for l in hs.load_lots() if (l.get("broker") or "").lower() == "paytm"]
    local = {}
    for l in local_lots:
        sym = hs.normalize_symbol(l["symbol"])
        a = local.setdefault(sym, {"qty": 0, "_cost": 0.0})
        a["qty"] += int(l["qty"]); a["_cost"] += int(l["qty"]) * float(l["buy_avg"])
    local_agg = {s: {"qty": a["qty"], "avg": round(a["_cost"] / a["qty"], 2)}
                 for s, a in local.items() if a["qty"] > 0}
    # Aggregate broker rows by NORMALIZED symbol (same stock on NSE + BSE arrives as two
    # rows that normalize identically). A plain {sym: row} dict would last-wins and silently
    # drop one venue's quantity; sum qty and take the qty-weighted average cost instead.
    b = {}
    for h in broker:
        s = h["symbol"]
        if s in b:
            prev = b[s]
            tot = prev["qty"] + h["qty"]
            avg = round((prev["qty"] * prev["avg"] + h["qty"] * h["avg"]) / tot, 2) if tot else prev["avg"]
            b[s] = {"symbol": s, "qty": tot, "avg": avg}
        else:
            b[s] = {"symbol": s, "qty": h["qty"], "avg": h["avg"]}

    new = [h for s, h in b.items() if s not in local_agg]
    missing_at_broker = [{"symbol": s, **v} for s, v in local_agg.items() if s not in b]
    mismatches = []
    for s, h in b.items():
        if s in local_agg:
            la = local_agg[s]
            if la["qty"] != h["qty"] or abs(la["avg"] - h["avg"]) > 0.01:
                mismatches.append({"symbol": s, "broker": h, "local": la})
    return {"new": new, "mismatches": mismatches, "missing_at_broker": missing_at_broker,
            "broker_count": len(b), "local_count": len(local_agg)}


def _print_diff(d: dict) -> None:
    print("\n" + "=" * 64)
    print(f"PAYTM RECONCILE — broker {d['broker_count']} holdings vs {d['local_count']} local Paytm lots")
    print("=" * 64)
    if d["new"]:
        print(f"\nNEW at broker, not in holdings.json ({len(d['new'])}):")
        for h in d["new"]:
            print(f"  + {h['symbol']:14} {h['qty']:>5} @ {h['avg']}")
    if d["mismatches"]:
        print(f"\nQTY/AVG MISMATCH ({len(d['mismatches'])}) — fix in /portfolio:")
        for m in d["mismatches"]:
            print(f"  ~ {m['symbol']:14} broker {m['broker']['qty']}@{m['broker']['avg']}  "
                  f"vs local {m['local']['qty']}@{m['local']['avg']}")
    if d["missing_at_broker"]:
        print(f"\nIN holdings.json but NOT at Paytm ({len(d['missing_at_broker'])}) — "
              f"maybe another broker, or sold:")
        for h in d["missing_at_broker"]:
            print(f"  - {h['symbol']:14} {h['qty']:>5} @ {h['avg']}")
    if not (d["new"] or d["mismatches"] or d["missing_at_broker"]):
        print("\n✓ In sync — local Paytm lots match the broker.")


def apply_new(d: dict) -> int:
    """Add ONLY the broker symbols missing locally as new Paytm lots. Mismatches and
    extra-local rows are NEVER auto-changed (they may carry buy_date/gtt or be other
    brokers) — you reconcile those by hand in /portfolio (Rule #66, with your confirm)."""
    if not d["new"]:
        return 0
    # load_strict, not load_lots: if holdings.json is present-but-corrupt we must ABORT
    # rather than append to an empty list and overwrite the file (that path once wiped
    # every non-Paytm lot). save_lots is a second fail-closed backstop.
    lots = hs.load_strict().get("lots", [])
    for h in d["new"]:
        lots = hs.add_lot(lots, {"symbol": h["symbol"], "qty": h["qty"],
                                 "buy_avg": h["avg"], "broker": "Paytm"})
    hs.save_lots(lots)
    return len(d["new"])


def main(argv=None):
    _assert_read_only()
    argv = argv if argv is not None else sys.argv[1:]
    do_apply = "--apply" in argv

    s = load_secrets()
    token = s.get("access_token")
    try:
        if not token:
            token = _login_and_get_token(s)
        broker = fetch_holdings(token)
    except PermissionError:
        print("Access token expired — re-login needed.")
        token = _login_and_get_token(s)
        broker = fetch_holdings(token)

    d = reconcile(broker)
    _print_diff(d)

    if do_apply:
        n = apply_new(d)
        print(f"\nApplied: added {n} missing Paytm holding(s) to holdings.json. "
              f"(Mismatches/extras left for you to confirm in /portfolio.)")
    elif d["new"]:
        print("\nRun again with --apply to add the NEW broker holdings to holdings.json.")
    return d


if __name__ == "__main__":
    main()
