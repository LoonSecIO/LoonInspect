"""A department or building condition means one Jamf server's department, not a number two servers share."""

import json
import os
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.device_scope import scoped_devices
from app.mdm.org_units import KINDS, record_org_units
from app.models.schema import Device, MdmConnection
from app.schemas.patch_plans import DeviceScope
from tests.patch_plan_fixtures import accounts, admin, flag_off, github, inventory  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires disposable PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]
FIELDS = pytest.mark.parametrize("field", KINDS)


@pytest_asyncio.fixture(loop_scope="session")
async def two_servers(db, inventory):  # noqa: F811
    """Unit 7 is Finance on the first Jamf server and Sales on the second, where Finance is 12.

    `a1` and `b1` run Alpha, so the application routes see one Mac of each server. `a3` and the
    Addigy Mac report no unit.
    """
    first, app_hash, _ = inventory
    name = await db.scalar(select(MdmConnection.name).where(MdmConnection.id == first))
    second = await db.scalar(select(MdmConnection.id).where(MdmConnection.name == name + "-other"))
    addigy = MdmConnection(name=name + "-addigy", provider="addigy", base_url="https://addigy.example.invalid")
    db.add(addigy)
    await db.flush()
    addigy_id = addigy.id

    def mac(connection, identifier, provider="jamf"):
        return Device(
            mdm_connection_id=connection,
            mdm_provider=provider,
            external_id=identifier,
            platform="macos",
            serial_number=f"serial-{connection}-{identifier}",
            hostname="host-" + identifier,
        )

    db.add_all([mac(second, "2"), mac(second, "3"), mac(addigy_id, "agent", "addigy")])
    await db.flush()
    connections = {first: "a", second: "b", addigy_id: "addigy-"}
    units = {"a1": "7", "a2": "12", "a3": None, "b1": "7", "b2": "12", "b3": "", "addigy-agent": None}
    macs = {}
    for device in await db.scalars(select(Device).where(Device.mdm_connection_id.in_(connections), Device.platform == "macos")):
        label = connections[device.mdm_connection_id] + device.external_id
        macs[device.id] = label
        device.department_id = device.building_id = units.get(label)
    for connection, names in {first: {"7": "Finance", "12": "Legal"}, second: {"7": "Sales", "12": "Finance"}}.items():
        for kind in KINDS:
            units_read = [{"id": unit, "name": title} for unit, title in names.items()]
            await record_org_units(db, connection_id=connection, kind=kind, units=units_read)
    await db.commit()

    async def matches(rules, **scope):
        # The suite's database is shared, so only this fixture's Macs are compared.
        population = scoped_devices(DeviceScope(rules=rules, **scope))
        return {macs[found] for found in await db.scalars(select(population.c.id).where(population.c.id.in_(macs)))}

    try:
        yield SimpleNamespace(first=first, second=second, app_hash=app_hash, matches=matches)
    finally:
        await db.rollback()
        await db.execute(delete(Device).where(Device.mdm_connection_id == addigy_id))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == addigy_id))
        await db.commit()


@FIELDS
async def test_a_unit_on_one_server_never_selects_another_servers_macs(two_servers, field):
    fleet = two_servers
    finance = {"field": field, "key": str(fleet.first), "value": "7"}
    finance_there = {"field": field, "key": str(fleet.second), "value": "12"}
    assert await fleet.matches([finance]) == {"a1"}
    assert await fleet.matches([finance_there]) == {"b2"}
    # Finance on both servers, in one filter.
    assert await fleet.matches([finance, finance_there], match="any") == {"a1", "b2"}
    assert await fleet.matches([{**finance, "operator": "contains"}]) == {"a1"}
    # The connection narrows the filter as a whole too, and a contradiction selects nothing.
    assert await fleet.matches([finance], connection_id=fleet.first) == {"a1"}
    assert await fleet.matches([finance], connection_id=fleet.second) == set()


@FIELDS
async def test_is_not_keeps_the_other_servers_macs_and_unknown_is_neither(two_servers, field):
    fleet = two_servers
    not_finance = {"field": field, "key": str(fleet.first), "operator": "is_not", "value": "7"}
    # Sales shares Finance's number, and is not Finance.
    assert await fleet.matches([not_finance]) == {"a2", "b1", "b2"}
    not_finance_there = {**not_finance, "key": str(fleet.second), "value": "12"}
    assert await fleet.matches([not_finance, not_finance_there]) == {"a2", "b1"}
    unknown = {"field": field, "operator": "unknown"}
    assert await fleet.matches([unknown]) == {"a3", "b3", "addigy-agent"}
    assert await fleet.matches([unknown], connection_id=fleet.second) == {"b3"}


@FIELDS
async def test_a_condition_saved_without_a_connection_keeps_its_macs(two_servers, field):
    fleet = two_servers
    assert await fleet.matches([{"field": field, "value": "7"}]) == {"a1", "b1"}
    assert await fleet.matches([{"field": field, "operator": "is_not", "value": "7"}]) == {"a2", "b2"}
    assert await fleet.matches([{"field": field, "value": "7"}], connection_id=fleet.second) == {"b1"}


@FIELDS
async def test_the_lists_and_a_saved_plan_read_the_same_macs(admin, two_servers, field):  # noqa: F811
    fleet = two_servers
    finance = {"field": field, "key": str(fleet.first), "value": "7"}
    params = {"deviceScope": json.dumps({"rules": [finance]})}

    async def read(path, **more):
        response = await admin.get(path, params={**params, **more})
        assert response.status_code == 200, response.text
        return response.json()

    assert (await read("/api/devices"))["total"] == 1
    assert (await read("/api/application-patch-plans/scope-options"))["devices"] == 1
    # Alpha is on one Mac of each server.
    assert {app["name"]: app["deviceCount"] for app in (await read("/api/applications", q="Alpha"))["items"]}["Alpha"] == 1
    changes = await read("/api/changes", pageSize=100)
    assert {row["mdmConnectionId"] for row in changes["items"]} == {fleet.first}
    breakdown = await read("/api/attributes/field:general.name/breakdown")
    assert breakdown["total"] == 1
    plan = await admin.post(
        "/api/application-patch-plans",
        json={"title": "org units " + uuid.uuid4().hex, "scope": {"rules": [finance]}, "appHashes": [fleet.app_hash]},
    )
    assert plan.status_code in {200, 201}, plan.text
    snapshot = plan.json()["snapshot"]
    assert snapshot["scopedDevices"] == 1
    assert snapshot["scope"]["rules"][0]["key"] == str(fleet.first)
    assert {source["connectionId"] for source in snapshot["sources"]} == {fleet.first}
    assert snapshot["scopeDescription"][-1] == f"{field} ID [Jamf connection {fleet.first}] is 7"


async def test_the_options_name_each_unit_with_its_connection(admin, two_servers):  # noqa: F811
    fleet = two_servers
    response = await admin.get("/api/application-patch-plans/scope-options")
    assert response.status_code == 200, response.text
    offered = [
        (unit["kind"], unit["name"], unit["connectionId"], unit["id"])
        for unit in response.json()["orgUnits"]
        if unit["connectionId"] in {fleet.first, fleet.second}
    ]
    for kind in KINDS:
        assert [unit[1:] for unit in offered if unit[0] == kind] == [
            ("Finance", fleet.first, "7"),
            ("Finance", fleet.second, "12"),
            ("Legal", fleet.first, "12"),
            ("Sales", fleet.second, "7"),
        ]
