"""A manual unit search and its CSV must agree on which Jamf server owns the ID."""

import csv
import io
import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models.schema import Device, JamfOrgUnit, MdmConnection
from tests.patch_plan_fixtures import accounts, admin, github, inventory  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires disposable PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize(("kind", "number"), [("department", "7"), ("building", "42")])
async def test_devices_and_export_keep_org_unit_identity(db, inventory, admin, kind, number):  # noqa: F811
    server, _, _ = inventory
    name = (await db.get(MdmConnection, server)).name
    other = await db.scalar(select(MdmConnection).where(MdmConnection.name == name + "-other"))
    now = datetime.now(UTC)
    for connection, label in ((server, "North"), (other.id, "South")):
        mac = await db.scalar(
            select(Device).where(Device.mdm_connection_id == connection, Device.platform == "macos", Device.external_id == "1")
        )
        setattr(mac, kind + "_id", number)
        mac.hostname = "Test " + label
        db.add(
            JamfOrgUnit(
                mdm_connection_id=connection, kind=kind, external_id=number, name=label, first_seen_at=now, last_seen_at=now
            )
        )
    await db.commit()

    for value in (number, "North"):
        params = {kind: value, "mdmConnectionId": server}
        listed = await admin.get("/api/devices", params=params)
        assert listed.status_code == 200, listed.text
        assert [item["hostname"] for item in listed.json()["items"]] == ["Test North"]
        exported = await admin.get("/api/devices/export.csv", params=params)
        assert exported.status_code == 200, exported.text
        rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
        assert [(row["Hostname"], row["Connection"]) for row in rows] == [("Test North", name)]
    unqualified = await admin.get("/api/devices", params={kind: number, "q": "Test "})
    assert {"Test North", "Test South"} <= {mac["hostname"] for mac in unqualified.json()["items"]}

    preview = MdmConnection(name=name + "-preview", provider="addigy", base_url="https://example.invalid")
    db.add(preview)
    await db.commit()
    try:
        for path in ("/api/devices", "/api/devices/export.csv"):
            for invalid in (-1, 2147483648, preview.id):
                refusal = await admin.get(path, params={kind: number, "mdmConnectionId": invalid})
                assert refusal.status_code == 422
    finally:
        await db.delete(preview)
        await db.commit()
