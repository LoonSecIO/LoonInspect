# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""A device's attributes and apps come back in one order, whichever way Postgres reads them."""

import os

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import selectinload

from tests.test_device_history_db import ingest
from tests.test_device_observation_db import connection  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize("plan", ["table", "index"])
async def test_attributes_and_apps_keep_the_order_they_were_first_reported_in(db, connection, jamf, plan):
    """Postgres promises no order unless asked, and its answer moves on its own: an update writes the row
    again at the end of the table, and fresh statistics can swap a table scan for an index scan between
    two reads. Two readings of an unchanged Mac then differ, and its page shuffles."""
    from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp

    device_id = (await ingest(db, connection, jamf)).id
    expected = {}
    for model, moved in ((DeviceExtensionAttribute, {"name": "Renamed in Jamf"}), (InstalledApp, {"short_version": "moved"})):
        ids = (await db.scalars(select(model.id).where(model.device_id == device_id).order_by(model.id))).all()
        assert len(ids) > 1
        await db.execute(update(model).where(model.id == ids[0]).values(**moved))
        expected[model] = ids
    # The index on (device, definition) would hand back the last-reported attribute first.
    ids = expected[DeviceExtensionAttribute]
    await db.execute(update(DeviceExtensionAttribute).where(DeviceExtensionAttribute.id == ids[-1]).values(definition_id="0"))
    await db.commit()
    for setting in ("enable_seqscan",) if plan == "index" else ("enable_indexscan", "enable_bitmapscan"):
        await db.execute(text(f"SET LOCAL {setting} = off"))
    lists = selectinload(Device.apps), selectinload(Device.extension_attributes)
    device = await db.scalar(
        select(Device).where(Device.id == device_id).options(*lists).execution_options(populate_existing=True)
    )
    assert [row.id for row in device.extension_attributes] == expected[DeviceExtensionAttribute]
    assert [row.id for row in device.apps] == expected[InstalledApp]
