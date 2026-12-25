"""
A4 — holdings must have exactly ONE source of truth (Rule #66).

Two live sources for "what do I own" (holdings.json and the legacy portfolio_config.json)
can disagree. An engine that falls back to the legacy file then produces a
DIFFERENT risk/dividend number purely because of which file happened to be readable —
with no signal to the reader.

Inventing placeholder holdings when the store is empty is never an acceptable
degradation either (Rule #1/#30).

These tests lock the fix: holdings.json (shared.holdings_store) is the only source, and
an empty store fails LOUD (empty result + reason) instead of silently substituting stale
or fabricated data.

HOW THE SCAN WORKS
==================
  * COVERAGE. `HOLDINGS_CONSUMERS` is CROSS-CHECKED against the tree
    (`test_the_consumer_list_has_not_gone_stale`): a new store reader fails this suite
    until it is registered here. A hand-maintained list alone stops covering the system
    the moment somebody adds a consumer.

  * DETECTION. AST-based with a small taint pass, so quote style, whitespace, line breaks
    and statement form are all structurally irrelevant — see `legacy_config_reads`.

  * SCOPE. The legacy-read scan does not trust the consumer list. It walks engines/,
    shared/, app/ and scripts/ wholesale.

KNOWN LEGACY READ
-----------------
`shared/event_universe.py` still falls back to the legacy portfolio_config.json when the
store read returns empty. It is recorded in LEGACY_READ_ALLOWLIST as a KNOWN LIVE HAZARD
and is the only entry there; the ratchet keeps it visible and stops a second one appearing.

The dynamic half of this suite monkeypatches the store empty and checks that engines agree
on the symbol set.
"""
import ast
import glob
import os

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# ---------------------------------------------------------------------------
# The real consumer set: every non-test module that asks the store "what do I own".
#
# Derived from the tree, not from memory — `test_the_consumer_list_has_not_gone_stale`
# re-discovers it on every run and fails if this list drifts from reality in EITHER
# direction (a new consumer appearing, or a listed one stopping).
#
# Membership means: the module calls shared.holdings_store for POSITIONS
# (load_lots / as_holdings / load / load_strict). Deliberately NOT members, with reasons:
#   engines/position/position_engine.py      — reads outputs/reports/holding_actions.json,
#                                              an artifact, never the store directly
#   shared/assets_store.py                   — MF + US assets, a different domain
#   engines/scanning/dividend_salary_calendar.py,
#   shared/watchlist_store.py                — import normalize_symbol only, no position read
#   scripts/autonomous_brief.py, app/routes.py staleness() — freshness, not positions
#   shared/holdings_store.py                 — IS the store (see _STORE_MODULE)
# ---------------------------------------------------------------------------
HOLDINGS_CONSUMERS = [
    "app/news_exit.py",
    "app/routes.py",
    "engines/allocation/sip_allocator.py",
    "engines/analysis/dividend_safety.py",
    "engines/analysis/drawdown_lens.py",
    "engines/analysis/earnings_quality.py",
    "engines/analysis/holding_action_engine.py",
    "engines/analysis/lookthrough_overlap.py",
    "engines/analysis/passive_benchmark.py",
    "engines/analysis/portfolio_risk_engine.py",
    "engines/analysis/realtime_alert_engine.py",
    "engines/cockpit/money_cockpit.py",
    "engines/data/cas_import.py",
    "engines/data/sync_paytm.py",
    "engines/execution/profit_to_dividend_pipeline.py",
    "engines/intelligence/market_intelligence.py",
    "engines/scanning/dividend_roadmap_tracker.py",
    "engines/scanning/holdings_calendar.py",
    "engines/validation/data_coverage_monitor.py",
    "shared/event_universe.py",
    "shared/networth.py",
]

_STORE_MODULE = "shared/holdings_store.py"

# Trees scanned for legacy reads. Wholesale, NOT driven by HOLDINGS_CONSUMERS — the live
# offender was a module the old list did not contain.
_SCAN_GLOBS = ("engines/**/*.py", "shared/**/*.py", "app/**/*.py", "scripts/**/*.py")
_EXCLUDED_DIRS = ("archive/", "engines/testing/", "app/tests/")

# The legacy file is DEAD as a live source, but the one-time migration off it legitimately
# has to read it. These modules hold that migration, and nothing else may read it:
#   shared/holdings_store.py   migrate_from_config() / the gtt backfill
#   shared/assets_store.py     seed_from_config()          (MF + US, not equity lots)
# Each takes an explicit config_path and returns a value for the caller to save; none runs
# as a fallback inside a normal read path, which is the property that actually matters.
_MIGRATION_SEEDS = ("shared/holdings_store.py", "shared/assets_store.py")

# ---------------------------------------------------------------------------
# RATCHET — known live legacy reads. A CAP, never a requirement.
#
# Same semantics as test_no_raw_market_fetch.ALLOWLIST: an entry PERMITS up to N legacy
# reads in that file, so the fix can land without touching this file, and a stale entry is
# harmless. Only ADDING a read fails. This list must never grow.
# ---------------------------------------------------------------------------
LEGACY_READ_ALLOWLIST = {
    # KNOWN LIVE HAZARD. load_holdings() tries the store and, on an empty/failed read,
    # silently parses portfolio_config.json instead — a second live source for "what do I
    # own", feeding event_radar + probability_bands. Rule #30 says an empty store must fail
    # LOUD (as the other three consumers now do), never substitute another generation of
    # holdings. Fix = delete the fallback and return [] with a stated reason.
    "shared/event_universe.py": 1,
}

_LEGACY_FILENAME = "portfolio_config.json"

# Calls that actually READ a file. `open` covers both `json.load(open(p))` and
# `with open(p) as f`, which is the pair the old literal markers kept missing.
_READ_CALLS = {"open", "load", "loads", "safe_load_json", "read_text", "read_json",
               "load_json", "read_bytes"}


def _src(rel):
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------
# detector: does this module READ the legacy holdings config at runtime?
# ---------------------------------------------------------------------------

def _mentions_legacy(node):
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str)
               and _LEGACY_FILENAME in n.value for n in ast.walk(node))


def _names_in(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _assign_targets(node):
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}


def _read_call_name(node):
    if not isinstance(node, ast.Call):
        return None
    fn = node.func
    name = fn.attr if isinstance(fn, ast.Attribute) else (
        fn.id if isinstance(fn, ast.Name) else "")
    return name if name in _READ_CALLS else None


def _scan_scope(body, inherited):
    """Walk ONE scope in source order, tracking which names hold the legacy path.

    Scope-local on purpose. A module-global taint set leaks across functions and
    false-positives on any unrelated function that happens to reuse a variable name:
    `holdings_store._read_store(p)` and `assets_store.load(path)` each bind a local `p`
    that has nothing to do with the legacy file, and a single global pass flags both.

    An assignment whose value does NOT involve the legacy path CLEARS the name, so
    `p = path or ASSETS_FILE` untaints `p` instead of inheriting a sibling's taint.
    """
    taint = set(inherited)
    hits = []
    nodes = []
    for stmt in body:
        for n in ast.walk(stmt):
            nodes.append(n)
    for n in sorted(nodes, key=lambda x: (getattr(x, "lineno", 0),
                                          getattr(x, "col_offset", 0))):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            targets = _assign_targets(n)
            if _mentions_legacy(n.value) or (_names_in(n.value) & taint):
                taint |= targets
            else:
                taint -= targets
        name = _read_call_name(n)
        if name:
            args = list(n.args) + [kw.value for kw in n.keywords if kw.value is not None]
            if any(_mentions_legacy(a) or (_names_in(a) & taint) for a in args):
                hits.append((n.lineno, f"{name}(...)"))
    return hits, taint


def legacy_config_reads(source):
    """[(lineno, snippet)] for every runtime read of portfolio_config.json in `source`.

    Flags a read call whose path argument is the legacy filename, either literally or via
    a name bound to it (`LEGACY_CONFIG`, `PORTFOLIO_CONFIG_FILE`, `p = config_path or
    LEGACY_CONFIG`, ...). Because it works on the AST:

      * quote style is irrelevant — "..." and '...' parse identically;
      * statement form is irrelevant — `json.load(open(p))` and `with open(p) as f` both
        contain the same `open` Call node;
      * comments and docstrings are INVISIBLE — a docstring is an Expr statement, never an
        argument to a read call and never an assignment, so prose naming the legacy file
        (which nine modules in this tree legitimately do, explaining why they STOPPED
        reading it) cannot trip the scan.

    KNOWN LIMIT, stated rather than papered over: indirection defeats it — assembling the
    filename from pieces, `getattr`, or reading it through a helper that takes the path
    from a config. A ratchet raises the cost of eroding the boundary; it cannot make it
    impossible. The dynamic tests below are the backstop that does not care HOW the data
    arrived, only that every consumer ends up with the same symbols.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []                       # not importable anyway; another guard owns that
    funcs = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    module_body = [s for s in tree.body
                   if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef,
                                         ast.ClassDef))]
    hits, module_taint = _scan_scope(module_body, set())
    for fn in funcs:
        fn_hits, _ = _scan_scope(fn.body, module_taint)
        hits += fn_hits
    return sorted(set(hits))


def _in_scope_files():
    """Every .py file the legacy-read scan is responsible for, repo-relative."""
    rels = set()
    for pattern in _SCAN_GLOBS:
        for path in glob.glob(os.path.join(_ROOT, pattern), recursive=True):
            rel = os.path.relpath(path, _ROOT).replace("\\", "/")
            if any(rel.startswith(d) or f"/{d}" in rel for d in _EXCLUDED_DIRS):
                continue
            rels.add(rel)
    return sorted(rels)


def _scan_tree_for_legacy_reads():
    out = {}
    for rel in _in_scope_files():
        if rel in _MIGRATION_SEEDS:
            continue                    # the declared one-time migration off the file
        hits = legacy_config_reads(_src(rel))
        if hits:
            out[rel] = hits
    return out


def _offences(found, allowlist):
    """Pure ratchet: an offence only when a file EXCEEDS its cap (0 if unlisted)."""
    offences = []
    for rel, hits in sorted(found.items()):
        cap = allowlist.get(rel, 0)
        if len(hits) > cap:
            for lineno, snippet in hits[cap:]:
                offences.append((rel, lineno, snippet, cap))
    return offences


# ---------------------------------------------------------------------------
# discovery: who actually calls the store?
# ---------------------------------------------------------------------------

_POSITION_READS = {"load_lots", "as_holdings", "load", "load_strict"}


def store_position_reads(source):
    """Which store position APIs `source` calls, resolving the import alias.

    Alias-aware because a bare name match is worthless here: `load` collides with
    `json.load`, which nearly every engine calls. Only `<alias>.load_lots(...)` where the
    alias was actually bound to shared.holdings_store counts, plus names imported directly
    via `from shared.holdings_store import as_holdings`.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    aliases, direct = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            if mod == "shared.holdings_store":
                for a in n.names:
                    if a.name in _POSITION_READS:
                        direct.add(a.asname or a.name)
            elif mod == "shared":
                for a in n.names:
                    if a.name == "holdings_store":
                        aliases.add(a.asname or a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.endswith("holdings_store"):
                    aliases.add(a.asname or a.name.split(".")[-1])
    found = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        if (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                and fn.value.id in aliases and fn.attr in _POSITION_READS):
            found.add(fn.attr)
        elif isinstance(fn, ast.Name) and fn.id in direct:
            found.add(fn.id)
    return found


def _discover_consumers():
    return sorted(rel for rel in _in_scope_files()
                  if rel != _STORE_MODULE and store_position_reads(_src(rel)))


# ---------------------------------------------------------------------------
# 1. coverage — the list must match the tree
# ---------------------------------------------------------------------------

def test_the_consumer_list_has_not_gone_stale():
    """The consumer list must match the tree.

    A hand-maintained list silently stops covering the system the first time somebody adds
    a consumer, and every static check below is driven by that list — so a stale list does
    not merely miss a file, it makes the whole suite quietly smaller while still passing
    green. Cross-checking against the tree is what keeps that from happening again.
    """
    discovered = set(_discover_consumers())
    registered = set(HOLDINGS_CONSUMERS)
    unregistered = sorted(discovered - registered)
    stale = sorted(registered - discovered)
    assert not unregistered, (
        "module(s) read the holdings store but are NOT registered in HOLDINGS_CONSUMERS, "
        "so none of the single-source checks apply to them:\n  "
        + "\n  ".join(unregistered)
        + "\nAdd them to HOLDINGS_CONSUMERS (or, if the read is not a position read, "
          "document the exclusion in the comment above the list).")
    assert not stale, (
        "HOLDINGS_CONSUMERS lists module(s) that no longer read the store:\n  "
        + "\n  ".join(stale) + "\nRemove them — a dead entry hides that coverage shrank.")


def test_every_registered_consumer_exists_and_reads_the_store():
    missing_file = [rel for rel in HOLDINGS_CONSUMERS
                    if not os.path.exists(os.path.join(_ROOT, rel))]
    assert not missing_file, f"registered consumer file(s) missing: {missing_file}"
    missing_read = [rel for rel in HOLDINGS_CONSUMERS if "holdings_store" not in _src(rel)]
    assert not missing_read, f"engines not reading the canonical store: {missing_read}"


def test_the_scan_actually_covers_the_tree():
    """Guards the guard: a broken glob or an over-broad exclusion would make the ratchet
    pass by scanning nothing."""
    scanned = _in_scope_files()
    assert len(scanned) > 100, f"only {len(scanned)} files in scope — globs are broken"
    for tree in ("engines/", "shared/", "app/", "scripts/"):
        assert any(r.startswith(tree) for r in scanned), f"{tree} is not being scanned"
    for rel in ("shared/holdings_store.py", "app/routes.py",
                "engines/analysis/portfolio_risk_engine.py"):
        assert rel in scanned, f"{rel} should be in scope but was not scanned"


# ---------------------------------------------------------------------------
# 2. no engine parses the legacy file
# ---------------------------------------------------------------------------

def test_no_module_parses_the_legacy_portfolio_config_as_a_holdings_source():
    """portfolio_config.json may be MENTIONED (docs/history) but never parsed for holdings.

    Tree-wide, not consumer-list-driven: the module that was in fact still parsing it
    (shared/event_universe.py) was not on the old 3-file list.
    """
    offences = _offences(_scan_tree_for_legacy_reads(), LEGACY_READ_ALLOWLIST)
    assert not offences, (
        "legacy holdings source read at runtime — holdings.json is the ONLY source "
        "(Rule #66):\n"
        + "\n".join(f"  {rel}:{ln}  `{snip}`   (allowlist cap for this file: {cap})"
                    for rel, ln, snip, cap in offences)
        + "\n\nRead shared.holdings_store instead. An empty store must fail LOUD (empty "
          "result + a stated reason), never fall back to another source and never invent "
          "holdings (Rule #30).")


def test_no_fabricated_sample_portfolio_anywhere():
    """The invented 7-stock fallback must never come back, in any holdings consumer."""
    offenders = []
    for rel in HOLDINGS_CONSUMERS:
        src = _src(rel)
        if "_sample_fallback(" in src.replace("`_sample_fallback()`", ""):
            offenders.append(f"{rel}: defines/calls a sample-portfolio fallback")
        if "SAMPLE portfolio" in src and "WARNING: using SAMPLE" in src:
            offenders.append(f"{rel}: still substitutes a SAMPLE portfolio")
    assert not offenders, "fabricated holdings detected:\n" + "\n".join(offenders)


def test_allowlist_entries_are_well_formed():
    """A malformed entry silently exempts a file, so check the shape rather than trust it."""
    for rel, cap in LEGACY_READ_ALLOWLIST.items():
        assert isinstance(cap, int) and cap > 0, f"{rel}: cap must be a positive int, got {cap!r}"
        assert "\\" not in rel and not rel.startswith("/"), f"{rel}: use repo-relative /-paths"
        assert rel.endswith(".py"), f"{rel}: not a python file"
        assert rel not in _MIGRATION_SEEDS, (
            f"{rel} is a declared migration seed — it is exempt, not allowlisted")
        assert not any(rel.startswith(d) for d in _EXCLUDED_DIRS), (
            f"{rel} is already out of scope — an allowlist entry for it is dead weight")


def test_the_allowlist_records_only_known_live_hazards():
    """The ratchet may shrink, never grow. Pinning the membership makes "just allowlist it"
    a visible edit to this assertion rather than a one-line addition nobody reviews."""
    unexpected = sorted(set(LEGACY_READ_ALLOWLIST) - {"shared/event_universe.py"})
    assert not unexpected, (
        "a NEW legacy-config read was allowlisted instead of fixed: " + str(unexpected))


# ---------------------------------------------------------------------------
# 3. the detector itself — the forms that evaded the old literal markers
# ---------------------------------------------------------------------------

def test_detector_catches_the_double_quoted_json_load_open_form():
    """Old marker: `json.load(open(p, encoding='utf-8'))` — SINGLE quotes hard-coded.
    The identical read with double quotes walked straight past it."""
    src = ('LEGACY_CONFIG = str(data_path("portfolio_config.json"))\n'
           "def load_holdings(config_path=None):\n"
           "    p = config_path or LEGACY_CONFIG\n"
           '    return json.load(open(p, encoding="utf-8"))\n')
    assert legacy_config_reads(src), "double-quoted json.load(open(...)) must be caught"


def test_detector_catches_the_with_open_form():
    """The same read written as a `with` statement — a form the literal markers never
    covered at all, in EITHER quote style. This is verbatim the shape of the real live
    offender at shared/event_universe.py:88."""
    single = ("def load_holdings():\n"
              "    with open(data_path('portfolio_config.json'), encoding='utf-8') as f:\n"
              "        config = json.load(f)\n"
              "    return config\n")
    double = ("def load_holdings():\n"
              '    with open(data_path("portfolio_config.json"), encoding="utf-8") as f:\n'
              "        config = json.load(f)\n"
              "    return config\n")
    assert legacy_config_reads(single), "with-open (single quotes) must be caught"
    assert legacy_config_reads(double), "with-open (double quotes) must be caught"


def test_detector_catches_the_double_quoted_data_path_form():
    """Old marker: `data_path('portfolio_config.json')` — again single-quote-only."""
    src = ("def load_holdings():\n"
           '    return safe_load_json(data_path("portfolio_config.json"))\n')
    assert legacy_config_reads(src), "double-quoted data_path(...) must be caught"


def test_detector_catches_the_module_constant_form_wherever_it_lives():
    """Old marker: the literal text `safe_load_json(PORTFOLIO_CONFIG_FILE` — defeated by a
    line break, by extra whitespace, or simply by living in one of the 18 files the 3-entry
    consumer list never looked at."""
    wrapped = ('PORTFOLIO_CONFIG_FILE = INVESTMENT_DIR / "portfolio_config.json"\n'
               "def load_holdings():\n"
               "    return safe_load_json(\n"
               "        PORTFOLIO_CONFIG_FILE,\n"
               "    )\n")
    assert legacy_config_reads(wrapped), "constant read across a line break must be caught"


def test_detector_reports_the_line_and_the_call():
    src = ("import json\n"
           "def f():\n"
           '    with open("portfolio_config.json") as fh:\n'
           "        return json.load(fh)\n")
    assert legacy_config_reads(src) == [(3, "open(...)")]


def test_detector_ignores_comments_and_docstrings():
    """Nine modules in this tree name the legacy file in prose while explaining that they
    STOPPED reading it (portfolio_risk_engine:94, dividend_roadmap_tracker:60,
    profit_to_dividend_pipeline:375, ...). A substring scan flags every one of them."""
    src = ('"""Holdings used to come from portfolio_config.json; they now come from the\n'
           'store. See data_path("portfolio_config.json") in the A4 notes."""\n'
           "# A4: json.load(open(data_path('portfolio_config.json'))) was removed here.\n"
           "def load_holdings():\n"
           "    note = 'superseded portfolio_config.json snapshot'\n"
           "    return hs.as_holdings()\n")
    assert legacy_config_reads(src) == []


def test_detector_does_not_flag_an_unread_legacy_path_constant():
    """profit_to_dividend_pipeline:137 and portfolio_risk_engine:56 still DEFINE a legacy
    path constant that nothing reads (kept as documentation of the old schema). Defining a
    dead constant is untidy; it is not a second live source, and calling it one would train
    the reader to ignore this test."""
    src = ('PORTFOLIO_CONFIG_FILE = INVESTMENT_DIR / "portfolio_config.json"\n'
           "def load_holdings():\n"
           "    return hs.as_holdings()\n")
    assert legacy_config_reads(src) == []


def test_detector_taint_does_not_leak_between_functions():
    """The false positive a module-global taint pass produces: an unrelated function
    reusing the variable name `p`. Both shapes below exist verbatim in the tree
    (holdings_store._read_store, assets_store.load) and neither touches the legacy file."""
    src = ('LEGACY_CONFIG = str(data_path("portfolio_config.json"))\n'
           "def migrate_from_config(config_path=None):\n"
           "    p = config_path or LEGACY_CONFIG\n"
           '    with open(p, encoding="utf-8") as f:\n'
           "        return json.load(f)\n"
           "def load(path=None):\n"
           "    p = path or ASSETS_FILE\n"
           '    with open(p, encoding="utf-8") as f:\n'
           "        return json.load(f)\n")
    hits = legacy_config_reads(src)
    assert [ln for ln, _ in hits] == [4], (
        f"only the genuine legacy read on line 4 may be flagged, got {hits}")


def test_ratchet_bites_on_a_new_legacy_read_in_a_clean_file():
    found = {"engines/analysis/brand_new_engine.py": [(42, "open(...)")]}
    assert _offences(found, LEGACY_READ_ALLOWLIST) == [
        ("engines/analysis/brand_new_engine.py", 42, "open(...)", 0)]


def test_ratchet_never_requires_an_allowlisted_file_to_keep_its_legacy_read():
    """The fix for event_universe.py must not fail this test — so the entry can stay while
    the fix lands and be deleted afterwards, in either order."""
    assert _offences({}, LEGACY_READ_ALLOWLIST) == []
    assert _offences({"shared/event_universe.py": [(88, "open(...)")]},
                     LEGACY_READ_ALLOWLIST) == []
    extra = _offences({"shared/event_universe.py": [(88, "open(...)"), (95, "open(...)")]},
                      LEGACY_READ_ALLOWLIST)
    assert [o[1] for o in extra] == [95], "a SECOND read in an allowlisted file is an offence"


# ---------------------------------------------------------------------------
# 4. dynamic — an empty store fails loud, and every consumer sees the same portfolio
# ---------------------------------------------------------------------------

def test_portfolio_risk_returns_empty_not_invented_when_store_is_empty(monkeypatch):
    from engines.analysis import portfolio_risk_engine as pre
    from shared import holdings_store as hs
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: [])
    out = pre.load_portfolio()
    assert out == [], "an empty store must yield NO holdings, never an invented sample"


def test_roadmap_fails_loud_when_store_is_empty(monkeypatch):
    from engines.scanning import dividend_roadmap_tracker as drt
    from shared import holdings_store as hs
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: [])
    holdings, source = drt.load_holdings()
    assert holdings == []
    assert "EMPTY" in source.upper(), f"source must state the failure, got: {source}"


def test_profit_to_dividend_reads_the_store(monkeypatch):
    from engines.execution import profit_to_dividend_pipeline as p2d
    from shared import holdings_store as hs
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: [
        {"id": 1, "symbol": "ITC", "qty": 10, "buy_avg": 400.0},
        {"id": 2, "symbol": "ITC", "qty": 5, "buy_avg": 410.0},
        {"id": 3, "symbol": "COALINDIA", "qty": 7, "buy_avg": 380.0},
    ])
    holdings, as_of = p2d.load_real_stock_holdings()
    assert holdings == {"ITC": 15, "COALINDIA": 7}, "lots must aggregate per symbol"
    assert "holdings.json" in as_of


def test_profit_to_dividend_empty_store_yields_no_fabricated_holdings(monkeypatch):
    from engines.execution import profit_to_dividend_pipeline as p2d
    from shared import holdings_store as hs
    monkeypatch.setattr(hs, "load_lots", lambda *a, **k: [])
    holdings, as_of = p2d.load_real_stock_holdings()
    assert holdings == {}
    assert "EMPTY" in as_of.upper()


def test_all_consumers_agree_on_the_same_symbol_set():
    """The whole point of one source: every consumer sees the identical portfolio.

    Covers the consumers that expose a CHEAP, PURE symbol read. The others reach the
    network on the same call that loads holdings (holding_action_engine.build fetches a
    200-DMA per symbol), so pinning them here would buy a slow, flaky test rather than
    more coverage — the static checks above are what cover those.
    """
    from shared import holdings_store as hs
    lots = hs.load_lots()
    if not lots:
        pytest.skip("no holdings in this checkout")

    from engines.analysis import portfolio_risk_engine as pre
    from engines.execution import profit_to_dividend_pipeline as p2d
    from engines.scanning import dividend_roadmap_tracker as drt
    from engines.scanning import holdings_calendar as hc
    from shared import event_universe as eu

    risk = {h["symbol"] for h in pre.load_portfolio()}
    roadmap = {h["symbol"] for h in drt.load_holdings()[0]}
    p2d_syms = set(p2d.load_real_stock_holdings()[0])
    calendar = {s for s, _qty in hc._holdings_with_qty()}

    assert risk == roadmap == p2d_syms == calendar, (
        "holdings consumers disagree — the dual-source hazard is back:\n"
        f"  risk-only:     {sorted(risk - roadmap)}\n"
        f"  roadmap-only:  {sorted(roadmap - risk)}\n"
        f"  p2d diff:      {sorted(p2d_syms ^ risk)}\n"
        f"  calendar diff: {sorted(calendar ^ risk)}")

    # event_universe drops names it cannot price, BY NAME, with a stated reason surfaced in
    # get_universe()['excluded'] — a declared exclusion (Rule #30), not a rival source. It
    # must therefore differ from the store by exactly those names and nothing else.
    universe = set(eu.load_holdings())
    declared_excluded = set(eu.EXCLUDED_HOLDINGS)
    assert universe == risk - declared_excluded, (
        "event_universe's holdings differ from the store by something other than its "
        f"DECLARED exclusions {sorted(declared_excluded)}:\n"
        f"  store-only:    {sorted(risk - declared_excluded - universe)}\n"
        f"  universe-only: {sorted(universe - risk)}")
