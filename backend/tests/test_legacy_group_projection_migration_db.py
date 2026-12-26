"""Upgrade an already-migrated #1053 database containing pre-coverage membership projections."""

from contextlib import aclosing
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import database
from app.core.bootstrap import bootstrap_tenants, create_account
from app.core.tenancy import OPERATIONAL_TENANT_ID, ROOT_TENANT_ID
from app.mdm.jamf.contract import canonicalize_static_group
from app.mdm.service import ingest_computer
from app.models.schema import Device, DeviceGroupMembership, MdmConnection, ObservationSpan
from tests.test_explain_change_db import record
from tests.test_migration_round_trip_db import _alembic, _database, archived_passkey_scripts, pytestmark  # noqa: F401
from tests.test_patching_policy_db import ADMIN, _signed_in


@pytest.mark.parametrize("cleared", [False, True], ids=["published-main", "cleared-passkeys"])
async def test_legacy_group_projection_upgrade(monkeypatch, tmp_path, cleared):
    async with _database() as (url, engine):
        scripts = archived_passkey_scripts(tmp_path, "cleared") if cleared else None
        await _alembic(url, "upgrade", "f958d63e1b20" if cleared else "c1044a7e1b20", scripts)
        monkeypatch.setattr(database, "_session_factory", async_sessionmaker(engine, expire_on_commit=False))
        # Today's model writes every column it carries, so the old schema lends it the one it lacks until the upgrade.
        async with engine.begin() as schema:
            await schema.execute(text("ALTER TABLE mdm_connections ADD COLUMN retired_at timestamptz"))
        async with database.unscoped_session() as db:
            await bootstrap_tenants(db)

        for tenant in (ROOT_TENANT_ID, OPERATIONAL_TENANT_ID):
            async with database.session_for_tenant(tenant) as db:
                assert await db.scalar(text("SELECT row_security_active('device_group_memberships')"))
                connection = MdmConnection(name="Projection fixture", provider="jamf", base_url="https://fixture.invalid")
                db.add(connection)
                await db.flush()
                for gid in ("7.5", "07", str(10**20), str(10**16)):
                    await record(db, connection, canonicalize_static_group({"id": gid, "name": gid}), datetime.now(UTC))
                raw_ids = [7, "07", 7.5, True, [9], {"k": 1}, "pilot", 1e20, -1e16, str(10**19)]
                # The original SQL backfill used JSONB text. The old live writer used Python str().
                legacy_ids = ["07", "7", "7.5", "[9]", "pilot", str(10**16), str(10**19)]
                # f9791a2b3c4d projected the JSONB rendering for exponent-form floats.
                legacy_ids.extend([str(10**20), str(-(10**16))])
                if tenant == ROOT_TENANT_ID:
                    raw_ids.extend(["7.5", 10**20])
                    legacy_ids.extend(["true", '{"k": 1}'])
                else:
                    legacy_ids.extend(["True", "{'k': 1}"])
                entries = [{"groupId": gid} for gid in raw_ids]
                entries.append({"groupId": 10**16, "smartGroup": 1e16})
                result = await ingest_computer(
                    db,
                    connection,
                    {"id": "84", "groupMemberships": entries},
                    trigger="sweep",
                    aperture_digest="groups",
                    sections=["group_memberships"],
                )
                await db.execute(update(ObservationSpan).filter_by(id=result.span_id).values(group_memberships_complete=None))
                await db.execute(update(DeviceGroupMembership).values(group_ids=sorted(legacy_ids)))
                if tenant == OPERATIONAL_TENANT_ID:
                    subject = {"deviceId": await db.scalar(select(Device.id))}
                    cid = connection.id
                await db.commit()

        async with engine.begin() as schema:
            await schema.execute(text("ALTER TABLE mdm_connections DROP COLUMN retired_at"))
        # To head, not to the revision that fixed the projections: the reviewer below signs in
        # through today's app, which reads every column the models carry.
        await _alembic(url, "upgrade", "head")
        async with database.session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            # Made after the upgrade: the account is for signing in, not part of the legacy data,
            # and today's model would write columns the old schema lacks.
            await create_account(db, email=ADMIN[0], display_name="Reviewer", password=ADMIN[1])
            await db.commit()
        for tenant in (ROOT_TENANT_ID, OPERATIONAL_TENANT_ID):
            async with database.session_for_tenant(tenant) as db:
                expected = ["07", "7", "pilot", str(10**16), str(10**19)]
                if tenant == ROOT_TENANT_ID:
                    expected.extend(["7.5", str(10**20)])
                assert (await db.scalars(select(DeviceGroupMembership.group_ids))).all() == [sorted(expected)]
                assert (
                    await db.scalar(select(ObservationSpan.group_memberships_complete).filter_by(subject_kind="computer")) is None
                )

        async with aclosing(await _signed_in(ADMIN)) as client:
            for gid, state in (("7.5", "unknown"), ("07", "in"), (str(10**20), "unknown"), (str(10**16), "in")):
                reply = await client.post(
                    "/api/explain",
                    json={
                        "kind": "group_membership",
                        "subject": subject | {"key": f"group:{cid}:{gid}"},
                    },
                )
                facts = reply.raise_for_status().json()["facts"]
                assert next(f["value"] for f in facts if f["kind"] == "membership") == state
