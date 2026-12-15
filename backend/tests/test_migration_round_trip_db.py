"""The migration round trip: every downgrade undoes its upgrade, on an empty database and under a fleet's rows.

Each walk runs in a database of its own, created and dropped as `ADMIN_DATABASE_URL` (a role that may create
databases: CI's superuser, or the one in tests/conftest.py's recipe) and migrated as the application role in
`DATABASE_URL`, through migrations/env.py as `alembic upgrade` runs. Not a scratch schema in one rolled-back
transaction, the way test_v2_release_gate_db.py walks upgrades: nothing would commit as a real upgrade does, and an
empty stairway alone holds some 2,800 locks to its end. A last database at head holds the models to the migrations.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, MetaData, Table, insert, make_url, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core import database
from app.core.config import settings
from app.core.tenancy import OPERATIONAL_TENANT_ID, ROOT_TENANT_ID, ROOT_TENANT_SLUG, TENANT_GUC
from app.models import schema

ADMIN_URL = os.environ.get("ADMIN_DATABASE_URL", "")
pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.skipif(not ADMIN_URL, reason="set ADMIN_DATABASE_URL to a role that may create databases"),
    pytest.mark.asyncio(loop_scope="session"),
]
SCRIPTS = list(ScriptDirectory.from_config(database._alembic_config()).walk_revisions())[::-1]  # base first

# What a downgrade has to put back: each column, index, constraint, policy, relation with its row-level security
# switches, trigger, function and enum or domain in schema public. alembic_version is Alembic's, and filtered out.
SCHEMA = text("""
    SELECT 'column', table_name || '.' || column_name, concat_ws(' ', data_type, character_maximum_length,
           numeric_precision, numeric_scale, is_nullable, column_default, is_identity)
      FROM information_schema.columns WHERE table_schema = 'public'
    UNION ALL SELECT 'index', indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'
    UNION ALL SELECT 'constraint', conrelid::regclass || '.' || conname, pg_get_constraintdef(oid)
      FROM pg_constraint WHERE connamespace = 'public'::regnamespace
    UNION ALL SELECT 'policy', tablename || '.' || policyname, concat_ws(' ', permissive, roles, cmd, qual, with_check)
      FROM pg_policies WHERE schemaname = 'public'
    UNION ALL SELECT 'relation', relname, concat_ws(' ', relkind, relrowsecurity, relforcerowsecurity)
      FROM pg_class WHERE relnamespace = 'public'::regnamespace
    UNION ALL SELECT 'trigger', tgrelid::regclass || '.' || tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal
    UNION ALL SELECT 'function', oid::regprocedure::text, prosrc FROM pg_proc WHERE pronamespace = 'public'::regnamespace
    UNION ALL SELECT 'type', typname, concat_ws(' ', typtype,
           (SELECT string_agg(enumlabel, ',' ORDER BY enumsortorder) FROM pg_enum WHERE enumtypid = pg_type.oid))
      FROM pg_type WHERE typnamespace = 'public'::regnamespace AND typtype IN ('e', 'd')
""")
TABLES = text("SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'")
# The operational tenant, bound for the transaction: row-level security reads it, and a tenant's row takes it as its
# stamp. Every row the walk writes is its, as an install's operational data is (app/core/bootstrap.py).
BIND = text("SELECT set_config(:guc, :tenant, true)").bindparams(guc=TENANT_GUC, tenant=str(OPERATIONAL_TENANT_ID))

NOW = datetime.now(UTC)
SAMPLE = {bool: True, int: 1, float: 1.0, Decimal: Decimal(1), bytes: b"x", dict: {}, datetime: NOW, date: NOW.date()}
UNBOUNDED = 4096  # characters for a string column without a width: more than any VARCHAR the chain declares
CHOSEN = {
    "device_group_memberships.group_ids": ["41"],
    "tenants.id": OPERATIONAL_TENANT_ID,
    "vuln_corpus_acquisitions.basis": "delivery",  # what their CHECKs allow
    "submission_cases.kind": "coverage",
    # A list as a destination holds it at head: a9d4c7e1f3b8 and bd51c7a9e402 take their event types out on the way down.
    "destinations.subscribed_events": ["run.failed", "subject.departure", "subject.returned"],
}
# The install's other tenant, written beside the first: the management-only root, which owns no other row. A downgrade
# that takes one tenant from `tenants` meets two, as on every install.
ROOT = ("tenants", {"id": ROOT_TENANT_ID, "slug": ROOT_TENANT_SLUG, "kind": "root"})
# Rows a fleet holds that three downgrades cannot step back over: (table, the row written beside its first, what the
# walk deletes to step past, words the step's error carries, why). A refused downgrade rolls back, so nothing is lost by
# trying. A step that fails with other words fails its test.
IPAD = ({"platform": "ipados"}, "platform <> 'macos'")
ASSESSMENT = ({"source_id": None}, "source_id IS NULL")  # a point that assessed held inventory (#621)
STEP_PAST = {
    "c621f4a8e902": (
        "device_history_points",
        *ASSESSMENT,
        "Assessment history exists",
        "refuses, by design, to drop assessment history",
    ),
    "c7d2f9a4b6e1": (
        "app_catalog",
        *IPAD,
        '"uq_app_catalog_version"',
        "restores a key without platform; a universal app's Mac and iPad rows share it",
    ),
    "b3c9e7d1a5f2": (
        "devices",
        *IPAD,
        '"uq_device_connection_external_id"',
        "restores a key without platform; a Mac and an iPad with one Jamf id share it",
    ),
}
# Autogenerate holds an index to its columns and uniqueness, not to its method, operator classes or predicate. So each
# index the models declare is also built from its model, beside the migrated one renamed, and Postgres's own
# definitions of the two are compared.
INDEXDEF = text("SELECT pg_get_indexdef(to_regclass(:name))")


def _xfail(reason: str):
    """Strict, and for a failed assertion alone: a test that fails any other way, its fixture included, fails."""
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=reason)


def _revisions(xfail: dict[str, str]) -> list:
    return [
        pytest.param(s.revision, id=s.revision, marks=_xfail(xfail[s.revision]) if s.revision in xfail else ()) for s in SCRIPTS
    ]


@asynccontextmanager
async def _database():
    """A database of its own, owned by the application role: its URL as that role, and an engine on it."""
    url = make_url(settings.database_url).set(database=f"looninspect_round_trip_{uuid.uuid4().hex[:12]}")
    admin = create_async_engine(
        make_url(ADMIN_URL).set(drivername="postgresql+asyncpg"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{url.database}" OWNER "{url.username}" TEMPLATE template0'))
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        yield url.render_as_string(hide_password=False), engine
    finally:
        await engine.dispose()
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE "{url.database}" WITH (FORCE)'))
        await admin.dispose()


async def _alembic(url: str, verb: str, target: str, scripts: Path | None = None) -> None:
    """`alembic <verb> <target>` on `url`. migrations/env.py reads the URL from settings, so that is what moves."""

    def run() -> None:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(settings, "database_url", url)
            config = database._alembic_config()
            if scripts is not None:
                config.set_main_option("script_location", str(scripts))
            getattr(command, verb)(config, target)

    await asyncio.to_thread(run)  # env.py runs its own event loop


def _back(script) -> str:
    """One step down from `script`, the head of its branch whenever this is called. `@-1` is ambiguous at a merge,
    where naming either parent undoes the merge alone."""
    return script.down_revision[0] if script.is_merge_point else f"{script.revision}@-1"


async def _schema(connection) -> frozenset[tuple[str, str, str]]:
    rows = (await connection.execute(SCHEMA)).all()
    await connection.rollback()  # holds nothing while Alembic migrates
    return frozenset((kind, name, definition) for kind, name, definition in rows if not name.startswith("alembic_version"))


def _unlike(expected: frozenset, found: frozenset, step: str) -> str | None:
    return None if found == expected else f"{step} left {sorted(found - expected)} and lacks {sorted(expected - found)}"


def archived_passkey_scripts(tmp_path: Path, lineage: str) -> Path:
    """Build the published fork or cleared c1044 graph with real migrations and their recorded IDs."""
    scripts = tmp_path / "migrations"
    # The archived graph ends at the passkey integration. Later revisions refer to
    # its current ID, which this fixture replaces with the historical one.
    directory = ScriptDirectory.from_config(database._alembic_config())
    later = [Path(step.path).name for step in directory.iterate_revisions("heads", "f958d63e1b21")]
    shutil.copytree(
        Path(__file__).resolve().parents[1] / "migrations", scripts, ignore=shutil.ignore_patterns("__pycache__", *later)
    )
    fork = lineage == "fork"
    for current, old, parent in [
        ("c955b7a2d4e2", "c955b7a2d4e1", "c614b3d2e8f4" if fork else "c1044a7e1b20"),
        ("d958f3a7c2b2", "d958f3a7c2b1", ("ab990d0a1027", "c955b7a2d4e1") if fork else "c955b7a2d4e1"),
        ("e9581b8d902b", "e9581b8d902a", "d958f3a7c2b1"),
        ("f958d63e1b21", "f958d63e1b20", "e9581b8d902a"),
    ]:
        file = next((scripts / "versions").glob(f"{current}_*.py"))
        source = file.read_text().replace(f'revision = "{current}"', f'revision = "{old}"')
        file.write_text(re.sub(r"^down_revision = .*$", f"down_revision = {parent!r}", source, flags=re.MULTILINE))
    return scripts


@pytest.mark.parametrize(
    ("lineage", "starting_revisions", "needs_projection_repair"),
    [
        ("fork", ("c955b7a2d4e1",), True),
        ("fork", ("d958f3a7c2b1",), True),
        ("fork", ("e9581b8d902a",), True),
        ("fork", ("ab990d0a1027", "c955b7a2d4e1"), True),
        *(("cleared", (revision,), True) for revision in ("c955b7a2d4e1", "d958f3a7c2b1", "e9581b8d902a", "f958d63e1b20")),
        ("main", ("c1044a7e1b20",), True),
        ("main", ("d1044b7e1c30",), False),
        *(("final", (revision,), False) for revision in ("c955b7a2d4e2", "d958f3a7c2b2", "e9581b8d902b", "f958d63e1b21")),
    ],
)
async def test_real_feature_and_main_upgrades_converge(tmp_path, caplog, lineage, starting_revisions, needs_projection_repair):
    scripts = archived_passkey_scripts(tmp_path, lineage) if lineage in {"fork", "cleared"} else None
    async with _database() as (url, engine), engine.connect() as catalog:
        for revision in starting_revisions:
            await _alembic(url, "upgrade", revision, scripts)
        versions = text("SELECT version_num FROM alembic_version")
        assert set((await catalog.execute(versions)).scalars()) == set(starting_revisions)
        await catalog.rollback()

        caplog.clear()
        with caplog.at_level("INFO", logger="alembic.runtime.migration"):
            await _alembic(url, "upgrade", "head")
            await _alembic(url, "upgrade", "head")
        repairs = [m for m in caplog.messages if m.startswith("Running upgrade c1044a7e1b20 -> d1044b7e1c30")]
        assert len(repairs) == int(needs_projection_repair)
        expected_head = ScriptDirectory.from_config(database._alembic_config()).get_current_head()
        assert (await catalog.execute(versions)).scalars().all() == [expected_head]
        # Compare the physical result with a clean upgrade, including RLS, columns, indexes and constraints.
        upgraded = await _schema(catalog)
        await _alembic(url, "downgrade", "base")
        await _alembic(url, "upgrade", "head")
        assert await _schema(catalog) == upgraded


@pytest.mark.parametrize("cleared", [False, True], ids=["final", "cleared"])
async def test_passkey_downgrade_and_forward_repair_retire_only_affected_factors_and_sessions(tmp_path, cleared):
    from fido2 import cbor
    from fido2.cose import ES256

    from app.core import mfa, passkeys
    from app.core.security import hash_password
    from app.models.schema import Account, AuthIdentity, Tenant, UserSession
    from tests.soft_passkey import SoftPasskey

    def without_generation(model) -> Table:
        """`model`'s table less `credential_generation`, which main added (1556c8342bee) after the archived
        lineage this test also starts from. Today's model would write it there and be refused; the column's
        server default fills it where it exists."""
        columns = (column._copy() for column in model.__table__.columns if column.name != "credential_generation")
        return Table(model.__tablename__, MetaData(), *columns)

    accounts, sessions = without_generation(Account), without_generation(UserSession)

    async def identity(db, account, provider, subject, **fields):
        return await db.scalar(
            insert(AuthIdentity)
            .values(account_id=account, provider=provider, subject=subject, **fields)
            .returning(AuthIdentity.id)
        )

    async def key_for(db, account):
        key = SoftPasskey()
        return await identity(
            db,
            account,
            "webauthn",
            passkeys.subject_for(key.credential_id),
            rp_id="localhost",
            credential_id=key.credential_id,
            public_key=cbor.encode(ES256.from_cryptography_key(key.key.public_key())),
            sign_count=0,
        )

    async def session(db, account, factor, method):
        return await db.scalar(
            insert(sessions)
            .values(
                account_id=account,
                identity_id=factor,
                auth_method=method,
                token_hash=uuid.uuid4().hex,
                csrf_token=uuid.uuid4().hex,
            )
            .returning(sessions.c.id)
        )

    async with _database() as (url, engine):
        scripts = archived_passkey_scripts(tmp_path, "cleared") if cleared else None
        await _alembic(url, "upgrade", "f958d63e1b20" if cleared else "head", scripts)
        async with engine.begin() as db:
            await db.execute(insert(Tenant).values(id=OPERATIONAL_TENANT_ID, name="Demo", slug="demo"))
            await db.execute(BIND)
            demo = insert(accounts).values(email="demo@example.com", display_name="Demo")
            account = await db.scalar(demo.returning(accounts.c.id))
            password = await identity(db, account, "local", "demo@example.com", secret_hash=hash_password(uuid.uuid4().hex))
            totp = await identity(
                db, account, "totp", account, secret_encrypted=mfa.mint_secret(), confirmed_at=datetime.now(UTC)
            )
            key = await key_for(db, account)
            password_session = await session(db, account, password, "password")
            totp_session = await session(db, account, totp, mfa.METHOD_TOTP)
            key_session = await session(db, account, key, passkeys.METHOD)
            enrolled = await session(db, account, password, passkeys.METHOD_ADDED)

        await _alembic(url, "downgrade", "c1044a7e1b20" if cleared else "d1044b7e1c30", scripts)
        async with engine.begin() as db:
            await db.execute(BIND)
            assert set((await db.execute(text("SELECT id FROM auth_identities"))).scalars()) == {password, totp}
            assert set((await db.execute(text("SELECT id FROM sessions WHERE revoked_at IS NULL"))).scalars()) == {
                password_session,
                totp_session,
            }

        # At the earlier PR head a keyless identity from the old downgrade/reupgrade can coexist with a new valid key.
        await _alembic(url, "upgrade", "d958f3a7c2b1" if cleared else "d958f3a7c2b2", scripts)
        async with engine.begin() as db:
            await db.execute(BIND)
            residual = await identity(db, account, "webauthn", passkeys.subject_for(SoftPasskey().credential_id))
            residual_session = await session(db, account, residual, passkeys.METHOD)
            residual_added = await session(db, account, password, passkeys.METHOD_ADDED)
            new_key = await key_for(db, account)
            new_session = await session(db, account, new_key, passkeys.METHOD)

        await _alembic(url, "upgrade", "head")
        async with engine.begin() as db:
            await db.execute(BIND)
            assert set((await db.execute(select(AuthIdentity.id))).scalars()) == {password, totp, new_key}
            rows = (await db.execute(select(UserSession.id, UserSession.identity_id, UserSession.revoked_at))).all()
            assert {sid: (factor, revoked is not None) for sid, factor, revoked in rows} == {
                password_session: (password, False),
                totp_session: (totp, False),
                new_session: (new_key, False),
                key_session: (None, True),
                enrolled: (password, True),
                residual_session: (None, True),
                residual_added: (password, True),
            }


async def test_upgrade_head_downgrade_base_upgrade_head():
    async with _database() as (url, engine), engine.connect() as catalog:
        await _alembic(url, "upgrade", "head")
        head = await _schema(catalog)
        await _alembic(url, "downgrade", "base")
        assert await _schema(catalog) == frozenset()
        await _alembic(url, "upgrade", "head")
        assert await _schema(catalog) == head


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def stairway() -> tuple[dict[str, str | None], dict[str, frozenset]]:
    """Each revision in turn on an empty database: up, down, up again, each step held to the schema it should leave.
    What each revision's steps left wrong, and the schema below each revision: what stepping past it has to leave."""
    found: dict[str, str | None] = {}
    below: dict[str, frozenset] = {}
    async with _database() as (url, engine), engine.connect() as catalog:
        before = await _schema(catalog)
        for script in SCRIPTS:
            below[script.revision] = before
            problems = []
            try:
                await _alembic(url, "upgrade", script.revision)
                after = await _schema(catalog)
                await _alembic(url, "downgrade", _back(script))
                problems.append(_unlike(before, await _schema(catalog), "the downgrade"))
                await _alembic(url, "upgrade", script.revision)
                before = await _schema(catalog)  # what the next revision's downgrade has to put back
                problems.append(_unlike(after, before, "the second upgrade"))
            except Exception as exc:
                found[script.revision] = "; ".join(filter(None, [*problems, f"{type(exc).__name__}: {exc}"]))
                break  # every revision above it would fail the same way, so they report as not reached
            found[script.revision] = "; ".join(filter(None, problems)) or None
    return found, below


def _verdict(found: dict[str, str | None], revision: str, says: str | None = None) -> None:
    if revision not in found:
        pytest.skip("not reached: the walk stopped at an earlier step")
    if says and found[revision] and says not in found[revision]:
        pytest.fail(f"listed as failing with {says}, it failed otherwise: {found[revision]}")  # no xfail absorbs this
    assert found[revision] is None, found[revision]


@pytest.mark.parametrize("revision", _revisions({}))
async def test_each_downgrade_puts_back_the_schema_its_upgrade_found(stairway, revision):
    _verdict(stairway[0], revision)


def _sample(column, written: dict[str, dict]):
    """A value for `column`: the written row's key for a foreign key (none to its own table), else one of its type. A
    string fills its column's width, so a downgrade that narrows the column meets a value it has to empty or convert."""
    if (chosen := CHOSEN.get(f"{column.table.name}.{column.name}")) is not None:
        return chosen
    if column.foreign_keys:
        target = next(iter(column.foreign_keys)).column
        return None if target.table is column.table else written[target.table.name][target.name]
    kind = getattr(column.type, "impl_instance", column.type)  # EncryptedString is a TypeDecorator
    if kind.python_type is str:
        return "x" * (getattr(kind, "length", None) or UNBOUNDED)
    return uuid.uuid4() if kind.python_type is uuid.UUID else SAMPLE[kind.python_type]


async def _fill(connection, tables) -> dict[str, dict]:
    """A row in each of `tables` that holds none, written as the application role; each table's first row, by name."""
    written: dict[str, dict] = {}
    for table in tables:
        row = (await connection.execute(select(table).limit(1))).mappings().first()  # schema_release holds its stamp
        if row is None:
            values = {
                column.name: _sample(column, written)
                for column in table.columns
                if column is not table.autoincrement_column and column.default is None and column.server_default is None
            }
            row = (await connection.execute(insert(table).values(values).returning(*table.columns))).mappings().one()
        written[table.name] = dict(row)
        if table.name == "tenants":  # every other row is stamped with it, and row-level security checks the stamp
            await connection.execute(BIND)
    return written


async def _refill(engine) -> None:
    """A row in each table the last step created or emptied, written through the tables as reflected: the step that drops
    or alters it meets a row, as it would once the application had run at this revision."""
    async with engine.begin() as connection:
        names = set((await connection.execute(TABLES)).scalars()) - {"alembic_version"}
        if "tenants" not in names:  # base
            return
        await connection.execute(BIND)
        held = " UNION ALL ".join(f"SELECT '{name}' WHERE NOT EXISTS (SELECT FROM \"{name}\")" for name in names)
        if empty := (await connection.execute(text(held))).scalars().all():
            left = MetaData()
            await connection.run_sync(left.reflect, only=empty)  # and the tables they refer to, whose rows they take
            await _fill(connection, left.sorted_tables)


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def stepped_back(stairway) -> tuple[dict[str, str | None], dict[str, str], list[frozenset]]:
    """Upgrade head and write a row in every table through the models' tables, then the rows written beside their
    table's first; step down to base one revision at a time, each step held to the schema the stairway found below its
    revision and refilled after; upgrade head. What each step said, what it left wrong, and the schema at head, at base
    and at head again."""
    found: dict[str, str | None] = {}
    wrong: dict[str, str] = {}
    _, below = stairway
    async with _database() as (url, engine), engine.connect() as catalog:
        await _alembic(url, "upgrade", "head")
        ends = [await _schema(catalog)]
        async with engine.begin() as connection:
            written = await _fill(connection, database.Base.metadata.sorted_tables)
            for name, beside, *_ in [ROOT, *STEP_PAST.values()]:
                table = database.Base.metadata.tables[name]
                keys = set(table.primary_key.columns.keys())
                await connection.execute(insert(table).values({k: v for k, v in written[name].items() if k not in keys} | beside))
        for script in reversed(SCRIPTS):
            if script.revision not in below:
                break  # the stairway stopped below it, and says why
            try:
                await _alembic(url, "downgrade", _back(script))
                found[script.revision] = None
            except Exception as exc:
                found[script.revision] = f"{type(exc).__name__}: {exc}"
                if script.revision not in STEP_PAST:
                    break
                table, _, where, *_ = STEP_PAST[script.revision]
                async with engine.begin() as connection:
                    await connection.execute(BIND)
                    await connection.execute(text(f"DELETE FROM {table} WHERE {where}"))
                await _alembic(url, "downgrade", _back(script))
            if problem := _unlike(below[script.revision], await _schema(catalog), "stepping past it"):
                wrong[script.revision] = problem
                break  # every step below it would start from the wrong schema
            await _refill(engine)
        else:
            ends.append(await _schema(catalog))
            await _alembic(url, "upgrade", "head")  # base holds no table, so this climb is the empty one's
            ends.append(await _schema(catalog))
    return found, wrong, ends


@pytest.mark.parametrize("revision", _revisions({revision: why for revision, (*_, why) in STEP_PAST.items()}))
async def test_each_downgrade_steps_back_over_a_fleets_rows(stepped_back, revision):
    found, wrong, _ = stepped_back
    if revision in wrong:
        pytest.fail(wrong[revision])  # no xfail absorbs this: the step was listed for what it raises, not what it leaves
    _verdict(found, revision, STEP_PAST[revision][3] if revision in STEP_PAST else None)


async def test_the_walk_over_rows_leaves_nothing_at_base_and_climbs_back_to_its_head(stepped_back):
    *_, ends = stepped_back
    if len(ends) < 3:
        pytest.skip("not reached: the walk stopped above base")
    head, base, again = ends
    assert base == frozenset(), sorted(base)
    assert again == head, _unlike(head, again, "the climb back")


def _word(difference) -> str:
    """('remove_index', Index) as 'remove_index <name>'; a column's grouped changes as 'modify_type <table>.<column>'."""
    if isinstance(difference, list):
        return "; ".join(_word(change[:4]) for change in difference)
    return f"{difference[0]} " + ".".join(str(getattr(part, "name", part)) for part in difference[1:] if part is not None)


async def _rebuilt(connection) -> set[str]:
    """Each index the models declare that its model builds otherwise than the migrations did, worded. Every build rolls
    back, so the next starts from the migrated schema."""
    differs = set()
    for index in (index for table in database.Base.metadata.sorted_tables for index in table.indexes):
        if (migrated := (await connection.execute(INDEXDEF, {"name": index.name})).scalar()) is None:
            continue  # the migrations have none: autogenerate says add_index
        await connection.execute(text(f'ALTER INDEX "{index.name}" RENAME TO drift_probe'))
        await connection.run_sync(index.create)
        modelled = (await connection.execute(INDEXDEF, {"name": index.name})).scalar()
        await connection.rollback()
        if modelled != migrated:
            differs.add(f"modify_index {index.name}: migrated as {migrated}; modelled as {modelled}")
    return differs


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def drift() -> set[str]:
    """What `alembic check` compares at head, configured as migrations/env.py configures it, worded; each CHECK only
    the migrations or only the models name; and each index its model builds otherwise."""
    async with _database() as (url, engine):
        await _alembic(url, "upgrade", "head")
        async with engine.connect() as connection:
            found = await connection.run_sync(
                lambda sync: compare_metadata(MigrationContext.configure(sync), database.Base.metadata)
            )
            built = {name for kind, name, how in await _schema(connection) if kind == "constraint" and how.startswith("CHECK")}
            rebuilt = await _rebuilt(connection)
    tables = database.Base.metadata.tables.values()
    declared = {f"{t.name}.{c.name}" for t in tables for c in t.constraints if isinstance(c, CheckConstraint)}
    checks = {f"migrations_only_check {n}" for n in built - declared} | {f"models_only_check {n}" for n in declared - built}
    return {_word(difference) for difference in found} | checks | rebuilt


async def test_the_models_and_the_migrations_agree(drift):
    assert not drift, sorted(drift)


@pytest.mark.parametrize("as_admin", [False, True])
async def test_group_projection_upgrade_isolates_two_tenants(as_admin):
    async with _database() as (url, engine):
        await _alembic(url, "upgrade", "622130a0fbaf")
        expected = []
        async with engine.begin() as conn:
            for gid in ("17", "23"):
                owner = uuid.uuid4()
                await conn.execute(insert(schema.Tenant).values(id=owner, slug=gid, name=gid, kind="operational"))
                await conn.execute(text("SELECT set_config(:key,:owner,true)"), {"key": TENANT_GUC, "owner": str(owner)})
                source = await conn.scalar(
                    insert(schema.MdmConnection)
                    .values(name=gid, provider="jamf", base_url="https://jamf.example.invalid")
                    .returning(schema.MdmConnection.id)
                )
                await conn.execute(
                    insert(schema.ObservationEntry).values(digest="shared-entry", kind="group_membership", body={"groupId": gid})
                )
                await conn.execute(
                    insert(schema.ObservationSection).values(
                        digest="shared-section", section="group_memberships", entry_digests=["shared-entry"]
                    )
                )
                await conn.execute(
                    insert(schema.ObservationSpan).values(
                        mdm_connection_id=source,
                        subject_kind="computer",
                        subject_id="1",
                        contract_version="v0",
                        aperture_digest="a",
                        head_digest="h",
                        section_digests={"group_memberships": "shared-section"},
                        first_observed_at=NOW,
                        last_observed_at=NOW,
                        first_collected_at=NOW,
                        last_collected_at=NOW,
                        last_trigger="sweep",
                    )
                )
                expected.append((owner, source, "1", [gid]))
        admin_url = make_url(ADMIN_URL).set(database=make_url(url).database)
        admin = create_async_engine(admin_url)
        try:
            async with admin.begin() as conn:
                assert await conn.scalar(text("SELECT NOT row_security_active('observation_spans')"))
                # Verify the caller's binding inside the upgrade transaction, when Alembic stamps its version.
                await conn.execute(
                    text(f"""ALTER DATABASE "{admin_url.database}" SET looninspect.tenant_id = '{ROOT_TENANT_ID}'""")
                )
                await conn.execute(
                    text(f"""ALTER TABLE alembic_version ADD CHECK
                    (current_setting('looninspect.tenant_id', true) IS NOT DISTINCT FROM '{ROOT_TENANT_ID}') NOT VALID""")
                )
            await _alembic(admin_url.render_as_string(hide_password=False) if as_admin else url, "upgrade", "f9791a2b3c4d")
            projection = schema.DeviceGroupMembership.__table__
            async with admin.connect() as conn:
                assert (await conn.execute(select(projection).order_by(projection.c.mdm_connection_id))).all() == expected
            async with engine.begin() as runtime:
                for tenant, source, subject, groups in expected:
                    await runtime.execute(
                        text("SELECT set_config(:key,:tenant,true)"), {"key": TENANT_GUC, "tenant": str(tenant)}
                    )
                    assert (await runtime.execute(select(projection))).one() == (tenant, source, subject, groups)
                    assert (await runtime.execute(projection.update().values(group_ids=[]))).rowcount == 1
                    assert (await runtime.execute(projection.delete())).rowcount == 1
                    await runtime.execute(
                        projection.insert().values(mdm_connection_id=source, subject_id=subject, group_ids=groups)
                    )
        finally:
            await admin.dispose()
