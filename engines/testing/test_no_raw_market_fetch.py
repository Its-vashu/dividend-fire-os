"""
C2 ratchet — no NEW raw yfinance bar fetch may enter the tree.

THE RULE THIS TEST ENFORCES
---------------------------
New code fetches bars through **shared/market_data.py** (`fetch_history` / `fetch_many`).
Batch downloads go through **shared/market_data_batch.py**. Nothing else in `engines/`,
`shared/` or `app/` may call `yf.Ticker(...).history(...)` or `yf.download(...)` directly.

WHY
---
A2 built the single validated read boundary: `clean_ohlcv` drops rows
that are non-finite in the required columns and rows with non-positive prices, it never
fills, and `fetch_history` never raises. That boundary is only worth anything while it is
the ONLY door. A raw `.history()` call put NaN closes straight into `np.mean()` and wrote
`lift: NaN` into band_walkforward_oos.json — the boundary exists to make that class of bug
impossible, and one new raw call anywhere re-opens it.

A2 could not migrate every site in one commit, so this is a RATCHET rather than a ban: the
sites that existed when C2 landed are allowlisted, everything else fails. The allowlist
shrinks as the migrations land; it must never grow.

THE ALLOWLIST IS A PURE RATCHET
-------------------------------
Each entry is a CAP ("this file may contain AT MOST N raw calls"), never a requirement.
A migration that removes the last raw call from an allowlisted file leaves the test green
with the entry still present — so the in-flight A2/A2-batch migrations can land in any
order, in parallel, without ever having to touch this file. Stale entries are harmless;
they are cleaned up when the owning migration finishes. Only ADDING a call fails.

Entries for files that no longer exist are ignored (a deleted file cannot contain a raw
call). A typo'd path is therefore self-detecting: the real file stops being allowlisted and
the test fails loudly on it.

DETECTION IS AST-BASED, NOT REGEX
---------------------------------
A regex over the source text false-positives on prose. `band_walkforward.py:344` mentions
"raw .history()" in a COMMENT explaining that it stopped using one, and both
`shared/market_data.py:11` and `shared/live_prices.py:100` mention the calls in DOCSTRINGS.
Parsing the AST means comments and strings are structurally invisible.

KNOWN LIMITS (stated honestly rather than papered over)
-------------------------------------------------------
* Any `<obj>.history(...)` call is flagged, not just yfinance's. Nothing else in this tree
  has a `.history()` method; if something legitimately does, route it or allowlist it
  deliberately — do not loosen the detector.
* Indirection (`getattr(t, "history")()`, `importlib`, an aliased helper) is not detected.
  A ratchet raises the cost of eroding the boundary; it cannot make it impossible.
"""
import ast
import glob
import os

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# Trees that must go through the boundary.
_SCAN_GLOBS = ("engines/**/*.py", "shared/**/*.py", "app/**/*.py")

# Anything under these is out of scope. `archive/` is dead code kept for history;
# `engines/testing/` is this suite (tests legitimately name the calls they forbid).
_EXCLUDED_DIRS = ("archive/", "engines/testing/")

# The boundary itself — these files are WHERE the raw call is supposed to live.
# market_data_batch.py is the home for batch downloads.
_BOUNDARY_FILES = ("shared/market_data.py", "shared/market_data_batch.py")

# ---------------------------------------------------------------------------
# ALLOWLIST — the A2 backlog.
# value = max raw call sites permitted in that file. A CAP, never a requirement.
#   A2       = migrate `yf.Ticker(...).history(...)` -> shared.market_data.fetch_history
#   A2-batch = migrate `yf.download(...)`            -> shared.market_data_batch.fetch_batch
#
# Entries are caps, so the list is not re-tightened to the live count: a stale entry is
# harmless, and re-tightening would block a migration landing in a different order. Delete
# the stale entries once A2/A2-batch are finished.
# ---------------------------------------------------------------------------
ALLOWLIST = {
    "engines/analysis/big_move_flag.py": 1,                     # A2
    "engines/analysis/daily_movers_attribution.py": 1,          # A2
    "engines/analysis/drawdown_lens.py": 1,                     # A2
    "engines/analysis/holding_action_engine.py": 1,             # A2
    "engines/analysis/market_context.py": 3,                    # A2
    "engines/analysis/move_attribution.py": 1,                  # A2
    "engines/analysis/passive_benchmark.py": 3,                 # A2
    "engines/analysis/portfolio_risk_engine.py": 1,             # A2
    "engines/analysis/probability_bands.py": 1,                 # A2
    "engines/analysis/realtime_alert_engine.py": 1,             # A2
    "engines/data/event_radar.py": 1,                           # A2
    "engines/data/fii_dii_module.py": 1,                        # A2
    "engines/execution/profit_to_dividend_pipeline.py": 1,      # A2
    "engines/prediction/deep_verify.py": 1,                     # A2 (auto_adjust=False — keep the mode)
    "engines/prediction/next_day_target_generator.py": 1,       # A2
    "engines/prediction/phased_conviction_engine.py": 2,        # A2
    "engines/prediction/precision_engine_v8.py": 1,             # A2
    "engines/prediction/profit_assured_engine.py": 1,           # A2
    "engines/research/research_ingest.py": 2,                   # A2 (auto_adjust=False — keep the mode)
    "engines/scanning/black_swan_predictor.py": 4,              # A2
    "engines/validation/backfill_outcome_verifier.py": 1,       # A2-batch (auto_adjust=False — keep the mode)
    "engines/validation/band_calibration_tracker.py": 1,        # A2
    "engines/validation/hold_tracker.py": 1,                    # A2
    "engines/validation/next_day_paper_tracker.py": 1,          # A2
    "shared/live_prices.py": 1,                                 # A2-batch
    "shared/multi_source_data_engine.py": 2,                    # A2
}


def _raw_calls(source: str):
    """[(lineno, snippet)] for every raw bar fetch in `source`.

    Flags, structurally (so comments and docstrings cannot trip it):
      * `<anything>.history(...)`      — the yf.Ticker bar call
      * `yf.download(...)` / `yfinance.download(...)`
      * `from yfinance import download|history` — the obvious way to dodge the two above
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []                      # not importable anyway; another guard owns that
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "history":
                found.append((node.lineno, ".history("))
            elif node.func.attr == "download":
                base = node.func.value
                name = (base.id if isinstance(base, ast.Name)
                        else base.attr if isinstance(base, ast.Attribute) else "")
                if name in ("yf", "yfinance"):
                    found.append((node.lineno, f"{name}.download("))
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "yfinance":
                for alias in node.names:
                    if alias.name in ("download", "history"):
                        found.append((node.lineno, f"from yfinance import {alias.name}"))
    return sorted(found)


def _in_scope_files():
    """Every .py file the ratchet is responsible for, repo-relative, forward-slashed."""
    rels = set()
    for pattern in _SCAN_GLOBS:
        for path in glob.glob(os.path.join(_ROOT, pattern), recursive=True):
            rel = os.path.relpath(path, _ROOT).replace("\\", "/")
            if any(rel.startswith(d) or f"/{d}" in rel for d in _EXCLUDED_DIRS):
                continue
            if rel in _BOUNDARY_FILES:
                continue
            rels.add(rel)
    return sorted(rels)


def _scan_tree():
    """{relative path: [(lineno, snippet)]} for every in-scope file with a raw call."""
    out = {}
    for rel in _in_scope_files():
        with open(os.path.join(_ROOT, rel), encoding="utf-8") as fh:
            hits = _raw_calls(fh.read())
        if hits:
            out[rel] = hits
    return out


def _offences(found, allowlist):
    """Pure ratchet check: offence only when a file EXCEEDS its cap (0 if unlisted).

    Never consults the allowlist for files with no hits, which is precisely what makes a
    shrinking allowlist safe.
    """
    offences = []
    for rel, hits in sorted(found.items()):
        cap = allowlist.get(rel, 0)
        if len(hits) > cap:
            for lineno, snippet in hits[cap:]:
                offences.append((rel, lineno, snippet, cap))
    return offences


# ---------------------------------------------------------------------------
# the ratchet
# ---------------------------------------------------------------------------

def test_no_new_raw_market_fetch():
    """Every raw bar fetch in engines/, shared/ and app/ is a pre-existing, allowlisted one."""
    offences = _offences(_scan_tree(), ALLOWLIST)
    assert not offences, (
        "NEW raw market-data fetch(es) — bars must come through the validated boundary:\n"
        + "\n".join(f"  {rel}:{ln}  `{snip}`   (allowlist cap for this file: {cap})"
                    for rel, ln, snip, cap in offences)
        + "\n\nUse shared.market_data.fetch_history / fetch_many for per-symbol history,"
          "\nshared.market_data_batch.fetch_batch for batch downloads. Both validate the"
          "\nframe (drop non-finite / non-positive rows, never fill) and never raise."
          "\nDo NOT extend ALLOWLIST to land new code — it only records the A2 backlog.")


# A stand-in allowlist for the semantics tests below. Deliberately NOT the real one:
# these must keep passing as A2 lands and entries are deleted from ALLOWLIST.
_FIXTURE = {"engines/x/one.py": 1, "engines/x/two.py": 2}


def test_allowlist_never_requires_a_file_to_keep_its_raw_call():
    """A migration that empties an allowlisted file must not fail this test.

    This is the property that lets the A2/A2-batch migrations land in parallel without
    coordinating on this file: the allowlist only ever permits, so entries may go stale
    (and, as happened here, point at files that were archived outright) with no effect.
    """
    assert _offences({}, _FIXTURE) == []                                  # all migrated
    assert _offences({"engines/x/two.py": [(9, ".history(")] * 2},
                     _FIXTURE) == []                                      # one migrated
    assert _offences({"engines/x/two.py": [(9, ".history(")]},
                     _FIXTURE) == []                                      # 2-cap -> 1
    assert _offences({}, {}) == []                                        # allowlist emptied


def test_ratchet_bites_on_a_new_call_in_a_clean_file():
    """A brand-new engine with a raw call is an offence — that is the whole point."""
    found = {"engines/prediction/brand_new_engine.py": [(42, ".history(")]}
    assert _offences(found, _FIXTURE) == [
        ("engines/prediction/brand_new_engine.py", 42, ".history(", 0)]


def test_ratchet_bites_on_an_extra_call_in_an_allowlisted_file():
    """Allowlisted files are capped, not exempt: a SECOND call in a 1-cap file fails."""
    offences = _offences({"engines/x/one.py": [(83, ".history("), (200, ".history(")]},
                         _FIXTURE)
    assert [o[1] for o in offences] == [200], "only the call beyond the cap is an offence"


def test_allowlist_entries_are_well_formed():
    """A malformed entry silently exempts a file, so check the shape rather than trust it."""
    for rel, cap in ALLOWLIST.items():
        assert isinstance(cap, int) and cap > 0, f"{rel}: cap must be a positive int, got {cap!r}"
        assert "\\" not in rel and not rel.startswith("/"), f"{rel}: use repo-relative /-paths"
        assert rel.endswith(".py"), f"{rel}: not a python file"
        assert rel not in _BOUNDARY_FILES, f"{rel} is the boundary — it is exempt, not allowlisted"
        assert not any(rel.startswith(d) for d in _EXCLUDED_DIRS), (
            f"{rel} is already out of scope — an allowlist entry for it is dead weight")


# ---------------------------------------------------------------------------
# the detector
# ---------------------------------------------------------------------------

def test_detector_flags_the_three_raw_forms():
    src = (
        "import yfinance as yf\n"
        "from yfinance import download\n"
        "h = yf.Ticker('ITC.NS').history(period='1y')\n"
        "d = yf.download(['ITC.NS'], period='2d')\n"
    )
    assert [snip for _, snip in _raw_calls(src)] == [
        "from yfinance import download", ".history(", "yf.download("]


def test_detector_ignores_comments_and_docstrings():
    """The exact prose already in the tree must not trip the ratchet.

    band_walkforward.py:344 explains it STOPPED using a raw call; market_data.py:11 and
    live_prices.py:100 document the calls they wrap. A regex would flag all three.
    """
    src = (
        '"""One batch yf.download call; h = yf.Ticker(f"{s}.NS").history(period="5y")."""\n'
        "# A2: bars come through the validated boundary instead of raw .history().\n"
        "# yf.download(tickers) would also be wrong here.\n"
        "h = fetch_history('ITC', period='1y')\n"
        "note = 'see yf.download docs'\n"
    )
    assert _raw_calls(src) == []


def test_detector_ignores_bare_ticker_construction():
    """Holding a yf.Ticker for non-bar data (earnings dates) is fine — only fetching bars
    outside the boundary is not. band_walkforward.py does exactly this today."""
    src = ("tk = yf.Ticker('ITC.NS')\n"
           "cal = tk.calendar\n"
           "h = fetch_history('ITC', period='1y')\n")
    assert _raw_calls(src) == []


def test_boundary_and_archive_are_out_of_scope():
    found = _scan_tree()
    for rel in _BOUNDARY_FILES:
        assert rel not in found, f"{rel} is the boundary; it must not be scanned"
    assert not [r for r in found if "archive/" in r or r.startswith("engines/testing/")]


def test_the_scan_actually_covers_the_tree():
    """Guards the guard: a broken glob or an over-broad exclusion would make the ratchet
    pass by scanning nothing. Asserts on files COVERED, never on calls found — so this
    stays true after the last migration lands and the allowlist empties."""
    scanned = _in_scope_files()
    assert len(scanned) > 100, f"only {len(scanned)} files in scope — globs are broken"
    for tree in ("engines/", "shared/", "app/"):
        assert any(r.startswith(tree) for r in scanned), f"{tree} is not being scanned"
    # one long-lived file per scanned tree, so a path-shape change is caught
    for rel in ("engines/validation/dip_hold_oos.py", "shared/paths.py", "app/routes.py"):
        assert rel in scanned, f"{rel} should be in scope but was not scanned"
