"""Network-free tests for shared/capital_store.py (pure cash-bucket CRUD)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared import capital_store as cs


def test_load_default_when_missing(tmp_path):
    s = cs.load(str(tmp_path / "nope.json"))
    assert s["emergency"]["floor"] == 50000.0
    assert s["opportunity"]["balance"] == 0.0


def test_set_emergency_and_status():
    s = cs.set_emergency(cs.load(), current=40000, floor=50000)
    st = cs.emergency_status(s)
    assert st["current"] == 40000.0 and st["floor"] == 50000.0
    assert st["funded_pct"] == 80.0
    assert st["shortfall"] == 10000.0
    assert st["ok"] is False


def test_emergency_ok_when_at_floor():
    s = cs.set_emergency(cs.load(), current=50000, floor=50000)
    assert cs.emergency_status(s)["ok"] is True
    assert cs.emergency_status(s)["shortfall"] == 0.0


def test_negative_rejected():
    for fn, kw in [(cs.set_emergency, {"current": -1}), (cs.set_emergency, {"floor": -1}),
                   (cs.set_opportunity, {"balance": -1}), (cs.set_opportunity, {"target": -1})]:
        try:
            fn(cs.load(), **kw)
            assert False, f"{fn.__name__}{kw} should have raised"
        except ValueError:
            pass


def test_opportunity_balance_and_status():
    s = cs.set_opportunity(cs.load(), balance=10000, target=25000)
    assert cs.opportunity_balance(s) == 10000.0
    assert cs.opportunity_status(s)["funded_pct"] == 40.0


def test_save_load_roundtrip(tmp_path):
    p = str(tmp_path / "capital_store.json")
    s = cs.set_opportunity(cs.set_emergency(cs.load(), current=18000), balance=5000)
    cs.save(s, p)
    back = cs.load(p)
    assert back["emergency"]["current"] == 18000.0
    assert back["opportunity"]["balance"] == 5000.0
    assert back["updated_at"]  # stamped on save


def test_seed_file_resolves_for_canonical():
    """The committed capital_store.json must carry the fields the canonical registry reads."""
    s = cs.load()  # real file
    assert "current" in s["emergency"] and "floor" in s["emergency"]
    assert "balance" in s["opportunity"]


if __name__ == "__main__":
    import traceback
    n = p = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                # provide a tmp_path for tests that need it
                if "tmp_path" in fn.__code__.co_varnames:
                    import tempfile
                    with tempfile.TemporaryDirectory() as d:
                        import pathlib
                        fn(pathlib.Path(d))
                else:
                    fn()
                p += 1
                print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}")
                traceback.print_exc()
    print(f"\n{p}/{n} passed")
    sys.exit(0 if p == n else 1)
