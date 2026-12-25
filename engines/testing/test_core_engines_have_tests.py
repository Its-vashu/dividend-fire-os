"""META-TEST — every CORE engine (shared.engine_registry.core_ids) must have a unit
test that imports/references its module. This makes FUTURE core-engine test gaps
fail loudly: reclassify an engine to "core" and forget to test it -> this test breaks.

Coverage rule: a core engine is 'covered' if some engines/testing/test_*.py
references its module by the DOTTED module path OR by an import/attribute of its last
component ('import <name>' / '.<name>'). The import-aware match (rather than a bare
substring) avoids false coverage from prose mentions, so a genuine gap still fails.
This meta-test file itself is excluded (it derives module names from the registry at
runtime, so it must not count as coverage for anything).
"""
import glob
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import engine_registry

_TESTING_DIR = os.path.dirname(os.path.abspath(__file__))
_SELF = os.path.basename(__file__)


def _test_corpus():
    """{path: text} for every test_*.py in engines/testing except this meta-test."""
    corpus = {}
    for path in glob.glob(os.path.join(_TESTING_DIR, "test_*.py")):
        if os.path.basename(path) == _SELF:
            continue
        with open(path, encoding="utf-8") as fh:
            corpus[path] = fh.read()
    return corpus


def _is_covered(module: str, corpus: dict) -> bool:
    last = module.split(".")[-1]
    needles = (module, f"import {last}", f".{last}")   # dotted path, or import/attr of the leaf
    return any(any(nd in txt for nd in needles) for txt in corpus.values())


def test_registry_exposes_core_engines():
    # Guard the guard: the registry must actually list core engines.
    assert len(engine_registry.core_ids()) >= 10


def test_every_core_engine_has_a_test():
    corpus = _test_corpus()
    missing = []
    for cid in sorted(engine_registry.core_ids()):
        meta = engine_registry.by_id(cid)
        assert meta is not None, f"core id {cid!r} not resolvable in registry"
        if not _is_covered(meta["module"], corpus):
            missing.append((cid, meta["module"]))
    assert not missing, (
        "core engines with NO test file importing their module: " + str(missing)
    )


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
