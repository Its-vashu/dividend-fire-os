"""
Alembic migration drift-guard (Reliability / Regression-prevention).

The app boots with app.db.init_db() = Base.metadata.create_all(), which SILENTLY
ignores schema drift: add a column to a model and create_all() never alters the
existing table. Alembic migrations are the versioned path. This test locks the two
together:

  applying ALL migrations to an empty DB must produce a schema IDENTICAL to what
  the current ORM models (create_all) produce.

So if a model changes without a matching migration, CI fails here — the schema and
the migration history can never silently diverge.

Network-free/deterministic: temp SQLite files, no real DB touched (env.py honours an
injected connection). Requires alembic (declared in requirements-web.txt; CI installs it).
"""
import os
import sys
import tempfile

import pytest
from sqlalchemy import create_engine, inspect

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

pytest.importorskip("alembic", reason="alembic not installed in this interpreter")

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db import Base

_INI = os.path.join(_ROOT, "alembic.ini")
_SCRIPTS = os.path.join(_ROOT, "alembic")


def _cfg(connection=None):
    c = Config(_INI)
    c.set_main_option("script_location", _SCRIPTS)
    if connection is not None:
        c.attributes["connection"] = connection
    return c


def _snapshot(engine):
    """Comparable schema fingerprint: tables -> {cols(name->type), pk, indexes}."""
    insp = inspect(engine)
    snap = {}
    for t in sorted(insp.get_table_names()):
        if t == "alembic_version":  # bookkeeping table alembic adds to DB, not a model
            continue
        cols = {c["name"]: str(c["type"]) for c in insp.get_columns(t)}
        pk = tuple(insp.get_pk_constraint(t).get("constrained_columns") or [])
        idx = sorted(tuple(sorted(i["column_names"])) for i in insp.get_indexes(t))
        snap[t] = {"cols": cols, "pk": pk, "idx": idx}
    return snap


def test_migrations_match_models():
    """upgrade head == create_all() (tables, columns, types, PKs, indexes)."""
    d = tempfile.mkdtemp()
    ea = create_engine(f"sqlite:///{os.path.join(d, 'models.db')}")
    Base.metadata.create_all(ea)
    from_models = _snapshot(ea)

    eb = create_engine(f"sqlite:///{os.path.join(d, 'migrated.db')}")
    with eb.connect() as conn:
        command.upgrade(_cfg(conn), "head")
    from_migrations = _snapshot(eb)

    assert from_migrations == from_models, (
        "Schema drift: alembic migrations do not match the ORM models. "
        "Edit app/db.py then run `alembic revision --autogenerate -m ...`.\n"
        f"models={from_models}\nmigrations={from_migrations}"
    )


def test_downgrade_is_clean():
    """downgrade base leaves no model tables (reversible history)."""
    d = tempfile.mkdtemp()
    e = create_engine(f"sqlite:///{os.path.join(d, 'x.db')}")
    with e.connect() as conn:
        cfg = _cfg(conn)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
    left = [t for t in inspect(e).get_table_names() if t != "alembic_version"]
    assert left == [], f"downgrade left tables behind: {left}"


def test_single_linear_head():
    """Exactly one head and a single base (no branched/forked history)."""
    script = ScriptDirectory.from_config(_cfg())
    heads = script.get_heads()
    assert len(heads) == 1, f"expected one migration head, found {heads}"
    bases = script.get_bases()
    assert len(bases) == 1, f"expected one base revision, found {bases}"
