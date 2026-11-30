import asyncio
from logging.config import fileConfig

from alembic import context
from alembic.script import Script
from alembic.script.revision import RevisionMap
from sqlalchemy import inspect, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.core.database import Base
from app.models import schema  # noqa: F401  (registers all models on Base.metadata)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
#
# Skipped when the app runs migrations in-process (app.core.database sets the flag):
# fileConfig() reconfigures logging *globally*, so alembic.ini's console handler and
# WARNING root level would replace the structured logging configured at startup — and
# every log line after the first migration would silently change format and level.
# The alembic CLI still gets its own config, since nothing sets the flag there.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def use_recorded_passkey_lineage(connection: Connection) -> None:
    """Plan from the parents an earlier feature build actually applied.

    Alembic identifies an applied revision by ID alone. The old c955 branch started at c614 and d958
    merged it with ab990. Reparenting c955 on disk cannot install missing main migrations in those
    databases. Give the ordinary planner the historical edges for this connection and let it run each
    outstanding main revision and its data migrations before merging at f958. No stamps or DDL are faked.
    """
    migration = context.get_context()
    heads = migration.get_current_heads()
    if not {"c955b7a2d4e1", "d958f3a7c2b1", "e9581b8d902a"}.intersection(heads):
        return
    if any(column["name"] == "group_memberships_complete" for column in inspect(connection).get_columns("observation_spans")):
        return  # The linear c955 lineage includes this column from c1044.
    historical_parents = {
        "c955b7a2d4e1": "c614b3d2e8f4",
        "d958f3a7c2b1": ("ab990d0a1027", "c955b7a2d4e1"),
        "f958d63e1b20": ("c1044a7e1b20", "e9581b8d902a"),
    }
    # ScriptDirectory is per Alembic invocation. Rebuild its map with fresh nodes so the canonical
    # graph's cached children and branch points are never shared with the historical plan.
    directory = migration.script
    nodes = []
    for script in directory.walk_revisions():
        node = Script(script.module, script.revision, script.path)
        node.down_revision = historical_parents.get(node.revision, node.down_revision)
        nodes.append(node)
    directory.revision_map = RevisionMap(lambda: iter(nodes))


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        use_recorded_passkey_lineage(connection)
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
