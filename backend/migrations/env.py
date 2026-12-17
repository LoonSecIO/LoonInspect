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
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def use_recorded_passkey_lineage(connection: Connection) -> None:
    """Run outstanding migrations from the graph that produced an archived passkey revision.

    Reusing the old IDs above d1044 would make a data-only repair indistinguishable from one
    that never ran. Fresh installations use distinct IDs. For archived installations, expose
    the old steps to Alembic and join them to the repaired main branch at the common final ID.
    Main's side of the join is whatever c955b7a2d4e2 revises today, so re-pointing that file
    onto a newer main head is the only edit a rebase onto main needs.
    """
    migration = context.get_context()
    heads = migration.get_current_heads()
    archived = {"c955b7a2d4e1", "d958f3a7c2b1", "e9581b8d902a", "f958d63e1b20"}
    if archived.isdisjoint(heads):
        return

    # The earliest feature fork preceded group coverage. The cleared integration based on
    # c1044 used the same IDs. A separate recorded main head belongs to the earlier fork.
    has_coverage = any(c["name"] == "group_memberships_complete" for c in inspect(connection).get_columns("observation_spans"))
    linear = has_coverage and len(heads) == 1
    historical = {
        "c955b7a2d4e2": ("c955b7a2d4e1", "c1044a7e1b20" if linear else "c614b3d2e8f4"),
        "d958f3a7c2b2": ("d958f3a7c2b1", "c955b7a2d4e1" if linear else ("ab990d0a1027", "c955b7a2d4e1")),
        "e9581b8d902b": ("e9581b8d902a", "d958f3a7c2b1"),
        "f958d63e1b21": ("f958d63e1b20", "e9581b8d902a" if linear else ("c1044a7e1b20", "e9581b8d902a")),
    }
    directory = migration.script
    scripts = list(directory.walk_revisions())
    main_head = next((script.down_revision for script in scripts if script.revision == "c955b7a2d4e2"), None)
    if main_head is None:
        # Run from the archived scripts themselves (the round-trip tests do): their graph is already the old one.
        return
    nodes = []
    for script in scripts:
        revision, parent = historical.get(script.revision, (script.revision, script.down_revision))
        node = Script(script.module, revision, script.path)
        node.down_revision = parent
        nodes.append(node)
        if script.revision == "f958d63e1b21":
            # Both the old and new integration markers are no-ops. The real main and feature
            # steps run with their own upgrade functions; Alembic records the join atomically.
            join = Script(script.module, script.revision, script.path)
            join.down_revision = (main_head, revision)
            nodes.append(join)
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
        # Pass the URL directly in both modes. Percent escapes belong to the URL parser,
        # while Alembic's INI parser treats percent signs as interpolation markers.
        url=settings.database_url,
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
