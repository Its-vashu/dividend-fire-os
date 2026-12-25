"""
AMFI NAV fetcher — FREE live mutual-fund NAVs, no creds, data stays local (Rule #10).

Pulls AMFI's public all-NAV text feed (https://www.amfiindia.com/spages/NAVAll.txt),
parses {scheme_code: nav}, and refreshes the latest NAV on every MF row in assets_store
that has a scheme_code. Lets consolidated net-worth value the MF sleeve at LIVE NAV
without mftool/any paid API. Best-effort: on a network/IP block it leaves the stored
NAVs untouched (never overwrites with junk).

Run:
  python engines/data/amfi_nav.py          # refresh assets_store MF NAVs + cache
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
from shared.http_fetch import get_text
from shared import assets_store as a

NAVALL_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
CACHE = str(output_path("mf_nav.json", "reports"))
HTTP_TIMEOUT = 25
HTTP_RETRIES = 1        # AMFI is a plain static file; one bounded retry is plenty


def fetch_navall() -> str | None:
    """The raw AMFI feed text, or None when it could not be read (D2 boundary).

    None means NO FRESH DATA — never an empty/partial feed. `refresh_navs` turns that
    into "leave every stored NAV alone", because a zeroed NAV set would silently halve
    the reported net worth (MFs are ~half of it).
    """
    return get_text(NAVALL_URL, timeout=HTTP_TIMEOUT, retries=HTTP_RETRIES,
                    headers={"User-Agent":
                             "Mozilla/5.0 (Windows NT 10.0; Win64; x64) portfoliosync/1.0"})


def _nav_field(parts: list) -> str | None:
    """The NAV column for either AMFI layout, or None if the row is too short.

    AMFI CHANGED THE LAYOUT (caught 27-Aug-2026). It used to emit 6 columns:
        Code;ISIN;ISIN;Name;NAV;Date                        -> NAV at index 4
    It now emits 8, with Plan and Option split out:
        Code;ISIN;ISIN;Name;Plan;Option;NAV;Date            -> NAV at index 6
    Reading index 4 on the new layout hands `float()` the string "Direct Plan", which
    raises, so EVERY row was skipped and `parse_navall` returned {} — under the
    `min_navs` guard that meant refresh_navs did nothing at all, and the stored NAVs
    silently froze at 19-Aug-2026 while still being reported as the MF sleeve value.
    Both layouts are supported so the change cannot bite in either direction again.
    """
    if len(parts) >= 8:
        return parts[6].strip()
    if len(parts) >= 6:
        return parts[4].strip()
    return None


def parse_navall(text: str) -> dict:
    """AMFI rows, semicolon-separated. Return {code: nav}.

    Handles BOTH published layouts (see `_nav_field`): the current 8-column
    'Code;ISIN;ISIN;Name;Plan;Option;NAV;Date' and the legacy 6-column form.
    """
    out = {}
    for line in text.splitlines():
        parts = line.split(";")
        code = parts[0].strip()
        if not code.isdigit():
            continue
        nav = _nav_field(parts)
        if nav is None:
            continue
        try:
            out[code] = float(nav)
        except ValueError:
            continue
    return out


def parse_navall_rich(text: str) -> dict:
    """Everything the feed knows per scheme: {code: {nav, name, plan, option, category,
    fund_house, date}}.

    The feed is a flat text file with TWO kinds of non-row lines interleaved:
      * a SEBI category header, always parenthesised — 'Open Ended Schemes(Equity Scheme
        - Small Cap Fund)';
      * a fund-house name — 'Axis Mutual Fund'.
    Each data row belongs to the most recent header of each kind above it, which is the
    only place the category (and therefore any peer set) can come from — `parse_navall`
    throws both away, so this parser exists rather than a change to that contract.

    `plan`/`option` are frequently BLANK in the feed (~41% of rows on 27-Aug-2026,
    including code 119659). They are passed through as the
    empty string, never guessed here — the caller decides what to do with an unknown.
    """
    out = {}
    category = fund_house = ""
    for line in text.splitlines():
        if ";" not in line:
            s = line.strip()
            if not s:
                continue
            # Only the category headers are parenthesised; anything else at this level
            # is an AMC name. Both are carried forward until the next header replaces them.
            if "(" in s and "Scheme" in s:
                category = s
            else:
                fund_house = s
            continue
        parts = line.split(";")
        code = parts[0].strip()
        if not code.isdigit():
            continue
        nav = _nav_field(parts)
        if nav is None:
            continue
        try:
            nav_f = float(nav)
        except ValueError:
            continue
        eight = len(parts) >= 8
        out[code] = {
            "nav": nav_f,
            "name": parts[3].strip() if len(parts) > 3 else "",
            "plan": parts[4].strip() if eight else "",
            "option": parts[5].strip() if eight else "",
            "date": (parts[7].strip() if eight else
                     parts[5].strip() if len(parts) > 5 else ""),
            "category": category,
            "fund_house": fund_house,
        }
    return out


def refresh_navs(min_navs: int = 100) -> dict:
    """Refresh every assets_store MF row that has a scheme_code with the live AMFI NAV.

    Fails SAFE, in three places, and every one of them returns BEFORE any write:
      * feed unreachable (get_text -> None)  -> nothing touched;
      * feed raises unexpectedly            -> nothing touched;
      * feed parses to < min_navs schemes    -> nothing touched (block/garbled page).
    "Nothing touched" means the assets_store NAVs AND the previous mf_nav.json both stay
    exactly as they were. An empty/zeroed NAV set would silently halve reported net worth,
    so a stale-but-real NAV plus a skip message beats a fresh zero (Rule #30: a gap stays
    a gap, we never fabricate).
    """
    try:
        text = fetch_navall()
    except Exception as e:                      # defensive: the boundary already swallows
        return {"ok": False, "updated": 0, "error": f"fetch_failed: {e!r}"}
    if not text:
        return {"ok": False, "updated": 0,
                "error": "fetch_failed: no response from AMFI (network/IP block) — "
                         "stored NAVs left untouched"}
    navs = parse_navall(text)
    if len(navs) < min_navs:
        return {"ok": False, "updated": 0, "error": f"only {len(navs)} navs parsed — refusing to overwrite"}

    store = a.load()
    updated = 0
    for m in store.get("mf", []):
        code = m.get("scheme_code")
        if code and code in navs:
            m["nav"] = round(navs[code], 4)
            updated += 1
    a.save(store)

    payload = {"generated": datetime.now().isoformat(timespec="seconds"),
               "schemes_in_feed": len(navs), "rows_updated": updated,
               "mf_value_now": a.mf_value(store)}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    write_json(CACHE, payload)
    return {"ok": True, "updated": updated, "schemes_in_feed": len(navs),
            "mf_value_now": payload["mf_value_now"]}


if __name__ == "__main__":
    res = refresh_navs()
    if res["ok"]:
        print(f"AMFI: {res['schemes_in_feed']} schemes in feed, "
              f"updated {res['updated']} MF rows -> MF value Rs {res['mf_value_now']:,.0f}")
    else:
        print("AMFI refresh skipped:", res["error"])
