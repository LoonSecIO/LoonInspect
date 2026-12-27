"""Unit IDs are local to a Jamf server, including when a scoped view becomes a plan or CSV."""

import csv
import io
import json
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.database import session_for_tenant
from app.core.tenancy import ROOT_TENANT_ID
from app.mdm.org_units import record_org_units
from app.models.schema import ApplicationPatchPlan, Device, DeviceChange, MdmConnection
from tests.patch_plan_fixtures import accounts, admin, flag_off, github, inventory  # noqa: F401
from tests.patch_plan_fixtures import pytestmark as pytestmark

PLANS = "/api/application-patch-plans"
OPTIONS = PLANS + "/scope-options"


@pytest_asyncio.fixture(loop_scope="session")
async def offices(db, inventory):  # noqa: F811
    west, _, _ = inventory
    site = (await db.get(MdmConnection, west)).name
    east = await db.scalar(select(MdmConnection.id).where(MdmConnection.name == site + "-other"))
    # The same two IDs on East refer to different units. Each matches a different
    # Mac on West. Neither West's missing department nor its blank building is known.
    rows = {
        (west, "1"): ("711", "92", "Editor"),
        (west, "2"): ("173", "807", "Renderer"),
        (west, "3"): (None, "", "Kiosk"),
        (east, "1"): ("711", "807", "Lab"),
    }
    for device in await db.scalars(select(Device).where(Device.mdm_connection_id.in_([west, east]), Device.platform == "macos")):
        key = device.mdm_connection_id, device.external_id
        if key in rows:
            device.department_id, device.building_id, device.hostname = rows[key]
            device.site = site
    now = datetime.now(UTC)
    # The base fixture already records the first Mac. Exercise both servers in the
    # change feed, including the shared subject ID "1".
    for connection, subject in ((west, "2"), (east, "1")):
        db.add(
            DeviceChange(
                mdm_connection_id=connection,
                subject_kind="computer",
                subject_id=subject,
                section="applications",
                change="updated",
                entry_identity={"name": "Alpha"},
                old_value={"version": "1"},
                new_value={"version": "2"},
                observed_at=now,
                collected_at=now,
                trigger="sweep",
                level="normal",
                policy_version="1",
            )
        )
    await db.commit()
    return west, east, site


def in_site(site, rule):
    return {"rules": [{"field": "site", "value": site}, {"match": "any", "rules": [rule]}]}


async def get(client, route, scope):
    response = await client.get(route, params={"deviceScope": json.dumps(scope)})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("field", "unit", "partial", "hit", "other"),
    [
        ("department", "711", "11", "Editor", "Renderer"),
        ("building", "807", "80", "Renderer", "Editor"),
    ],
)
async def test_unit_comparisons_without_a_catalog(admin, offices, field, unit, partial, hit, other):  # noqa: F811
    west, east, site = offices

    async def names(op, value, **qualification):
        scope = in_site(site, {"field": field, "operator": op, "value": value, **qualification})
        return {item["hostname"] for item in (await get(admin, "/api/devices", scope))["items"]}

    assert await names("is", unit) == {hit, "Lab"}
    assert await names("is_not", unit) == {other}
    assert await names("unknown", "") == {"Kiosk"}
    assert await names("is", unit, unitConnectionId=west) == {hit}
    assert await names("is", unit, unitConnectionId=east) == {"Lab"}
    assert await names("contains", partial, unitConnectionId=west) == {hit}
    assert await names("contains", "%", unitConnectionId=west) == set()
    assert await names("is_not", unit, unitConnectionId=west) == {other, "Lab"}
    assert await names("is_not", unit, unitConnectionId=east) == {hit, other}


@pytest.mark.parametrize(
    ("field", "value", "subject", "host"),
    [
        ("department", "711", "1", "Editor"),
        ("building", "807", "2", "Renderer"),
    ],
)
async def test_unit_scope_and_plan(db, admin, inventory, offices, flag_off, field, value, subject, host):  # noqa: F811
    west, east, site = offices
    _, app_hash, _ = inventory
    rule = {"field": field, "value": value}
    legacy = await get(admin, "/api/changes", in_site(site, rule))
    assert {r["mdmConnectionId"] for r in legacy["items"]} == {west, east}
    scope = in_site(site, rule | {"unitConnectionId": west})
    changes = await get(admin, "/api/changes", scope)
    assert [(r["mdmConnectionId"], r["subjectId"]) for r in changes["items"]] == [(west, subject)]
    assert (await get(admin, OPTIONS, scope))["devices"] == 1
    applications = await get(admin, "/api/applications", scope)
    assert [app["deviceCount"] for app in applications["items"] if app["appHash"] == app_hash] == [1]
    response = await admin.get("/api/devices/export.csv", params={"deviceScope": json.dumps(scope)})
    assert response.status_code == 200, response.text
    rows = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
    assert [(row["Connection"], row["Hostname"]) for row in rows] == [(site, host)]
    created = await admin.post(PLANS, json={"scope": scope, "appHashes": [app_hash]})
    assert created.status_code == 201, created.text
    plan_id = uuid.UUID(created.json()["id"])
    try:
        snapshot = (await admin.get(f"{PLANS}/{plan_id}")).json()["snapshot"]
        assert snapshot["scopedDevices"] == snapshot["applicationDevices"] == 1
        assert snapshot["scope"]["rules"][1]["rules"][0]["unitConnectionId"] == west
        assert f"  {field} ID [Jamf connection {west}] is {value}" in snapshot["scopeDescription"]
    finally:
        await db.execute(delete(ApplicationPatchPlan).where(ApplicationPatchPlan.id == plan_id))
        await db.commit()


async def test_options_include_late_servers_even_after_a_large_catalog(db, admin, offices):  # noqa: F811
    west, east, _ = offices
    await record_org_units(
        db, connection_id=west, kind="department", units=[{"id": str(i), "name": f"Division {i}"} for i in range(3001)]
    )
    await record_org_units(db, connection_id=east, kind="department", units=[{"id": "711", "name": "Sales"}])
    await record_org_units(db, connection_id=east, kind="building", units=[{"id": "807", "name": "Tower"}])
    await db.commit()
    for scope in ({}, {"connectionId": east}):
        body = await get(admin, OPTIONS, scope)
        assert body["orgUnitsTruncated"] is False
        units = body["orgUnits"]
        assert {"kind": "department", "connectionId": east, "id": "711", "name": "Sales"} in units
        assert {"kind": "building", "connectionId": east, "id": "807", "name": "Tower"} in units
        assert sum(row["connectionId"] == west for row in units) == 3001


async def test_manual_unit_reference_requires_a_jamf_server_owned_here(db, admin, inventory):  # noqa: F811
    west, _, _ = inventory
    name = (await db.get(MdmConnection, west)).name
    addigy = MdmConnection(name=name + "-preview", provider="addigy", base_url="https://preview.example.invalid")
    db.add(addigy)
    await db.commit()
    async with session_for_tenant(ROOT_TENANT_ID) as neighbor:
        foreign = MdmConnection(name=name, provider="jamf", base_url="https://foreign.example.invalid")
        neighbor.add(foreign)
        await neighbor.commit()
        try:
            body = await get(admin, OPTIONS, {})
            providers = {row["id"]: row["provider"] for row in body["connections"]}
            assert providers[west] == "jamf" and providers[addigy.id] == "addigy" and foreign.id not in providers
            for source in (foreign.id, addigy.id, 2147483647):
                for field in ("department", "building"):
                    scope = in_site(name, {"field": field, "operator": "is_not", "value": "711", "unitConnectionId": source})
                    for path in (OPTIONS, "/api/devices", "/api/devices/export.csv", "/api/changes"):
                        response = await admin.get(path, params={"deviceScope": json.dumps(scope)})
                        assert response.status_code == 422 and "Jamf connection" in response.json()["detail"]
        finally:
            await neighbor.delete(foreign)
            await neighbor.commit()
            await db.delete(addigy)
            await db.commit()
