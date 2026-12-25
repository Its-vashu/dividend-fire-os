"""Alembic environment — uses app.db metadata."""
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

from app.config import DATABASE_URL
from app.db import Base

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL)
if config.config_file_name is not None:
    # disable_existing_loggers=False is REQUIRED, not cosmetic. fileConfig() defaults to
    # True, which sets .disabled = True on every logger that already exists and is not
    # named in alembic.ini — i.e. running a migration in-process silently kills logging
    # for the whole rest of the process (shared.market_data, app.*, engines.*).
    # Found 17-Aug-2026: it is why CI had been red since 27-Jul. test_migrations.py runs
    # alembic, which disabled shared.market_data's logger for every LATER test in the same
    # pytest process, so test_market_data's cache-vs-network assertion saw zero log records.
    # The same defect would mute production logs on any in-process migration run.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Allow a caller (e.g. the migration drift-guard test) to inject a live
    # connection via config.attributes["connection"], so migrations can run
    # against an arbitrary temp DB without touching DATABASE_URL. Standard
    # Alembic pattern; when absent, behaviour is unchanged (build an engine
    # from the configured URL).
    injected = config.attributes.get("connection", None)
    if injected is not None:
        context.configure(connection=injected, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
