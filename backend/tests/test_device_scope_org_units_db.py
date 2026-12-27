"""A department or building condition means one Jamf server's department, not a number two servers share."""

import json
import os
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.device_scope import scoped_devices
from app.mdm.org_units import KINDS, record_org_units
from app.models.schema import ApplicationPatchPlan, Device, DeviceChange, MdmConnection
from app.schemas.patch_plans import DeviceScope
from tests.patch_plan_fixtures import accounts, admin, flag_off, github, inventory  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires disposable PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]
FIELDS = pytest.mark.parametrize("field", KINDS)
# Each kind's two ids: the one both servers use, then the other. No id is shared between the kinds, so reading one
# field from the other's column finds nothing. Both ids of a kind hold its first digit, for *contains*.
IDS = {"department": ("17", "12"), "building": ("34", "35")}


@pytest_asyncio.fixture(loop_scope="session")
async def two_servers(db, inventory):  # noqa: F811
    """The shared id is Finance on the first Jamf server and Sales on the second, where Finance is the other id.

    `a1` and `b1` run Alpha, so the application routes see one Mac of each server. `a3` and the
    Addigy Mac report no unit. Each server has one change, on the Mac that carries the shared id.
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
    places = {"a1": 0, "a2": 1, "b1": 0, "b2": 1}
    macs = {}
    for device in await db.scalars(select(Device).where(Device.mdm_connection_id.in_(connections), Device.platform == "macos")):
        label = connections[device.mdm_connection_id] + device.external_id
        macs[device.id] = label
        read = {kind: IDS[kind][places[label]] if label in places else "" if label == "b3" else None for kind in KINDS}
        device.department_id, device.building_id = read["department"], read["building"]
    now = datetime.now(UTC)
    db.add(
        DeviceChange(
            mdm_connection_id=second,
            subject_kind="computer",
            subject_id="1",
            section="applications",
            change="updated",
            entry_identity={"name": "Alpha", "path": "/Applications/Alpha.app"},
            old_value={"version": "87"},
            new_value={"version": "88"},
            observed_at=now,
            collected_at=now,
            trigger="sweep",
            level="normal",
            policy_version="1",
        )
    )
    for connection, names in {first: ("Finance", "Legal"), second: ("Sales", "Finance")}.items():
        for kind in KINDS:
            units_read = [{"id": unit, "name": title} for unit, title in zip(IDS[kind], names, strict=True)]
            await record_org_units(db, connection_id=connection, kind=kind, units=units_read)
    await db.commit()

    async def matches(rules, **scope):
        # The suite's database is shared, so only this fixture's Macs are compared.
        population = scoped_devices(DeviceScope(rules=rules, **scope))
        return {macs[found] for found in await db.scalars(select(population.c.id).where(population.c.id.in_(macs)))}

    try:
        yield SimpleNamespace(first=first, second=second, addigy=addigy_id, app_hash=app_hash, matches=matches)
    finally:
        await db.rollback()
        await db.execute(delete(Device).where(Device.mdm_connection_id == addigy_id))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == addigy_id))
        await db.commit()


@FIELDS
async def test_a_unit_on_one_server_never_selects_another_servers_macs(two_servers, field):
    fleet = two_servers
    shared, other = IDS[field]
    finance = {"field": field, "key": str(fleet.first), "value": shared}
    finance_there = {"field": field, "key": str(fleet.second), "value": other}
    assert await fleet.matches([finance]) == {"a1"}
    assert await fleet.matches([finance_there]) == {"b2"}
    # Finance on both servers, in one filter.
    assert await fleet.matches([finance, finance_there], match="any") == {"a1", "b2"}
    # Part of an id, which both of this server's ids hold, and both of the other server's.
    assert await fleet.matches([{**finance, "operator": "contains", "value": shared[0]}]) == {"a1", "a2"}
    # The connection narrows the filter as a whole too, and a contradiction selects nothing.
    assert await fleet.matches([finance], connection_id=fleet.first) == {"a1"}
    assert await fleet.matches([finance], connection_id=fleet.second) == set()


@FIELDS
async def test_is_not_keeps_the_other_servers_macs_and_unknown_is_neither(two_servers, field):
    fleet = two_servers
    shared, other = IDS[field]
    not_finance = {"field": field, "key": str(fleet.first), "operator": "is_not", "value": shared}
    # Sales shares Finance's number, and is not Finance.
    assert await fleet.matches([not_finance]) == {"a2", "b1", "b2"}
    not_finance_there = {**not_finance, "key": str(fleet.second), "value": other}
    assert await fleet.matches([not_finance, not_finance_there]) == {"a2", "b1"}
    unknown = {"field": field, "operator": "unknown"}
    assert await fleet.matches([unknown]) == {"a3", "b3", "addigy-agent"}
    assert await fleet.matches([unknown], connection_id=fleet.second) == {"b3"}


@FIELDS
async def test_a_condition_saved_without_a_connection_keeps_its_macs(two_servers, field):
    fleet, shared = two_servers, IDS[field][0]
    assert await fleet.matches([{"field": field, "value": shared}]) == {"a1", "b1"}
    assert await fleet.matches([{"field": field, "operator": "is_not", "value": shared}]) == {"a2", "b2"}
    assert await fleet.matches([{"field": field, "value": shared}], connection_id=fleet.second) == {"b1"}


@FIELDS
async def test_the_lists_and_a_saved_plan_read_the_same_macs(admin, db, two_servers, field):  # noqa: F811
    fleet, shared = two_servers, IDS[field][0]
    finance = {"field": field, "key": str(fleet.first), "value": shared}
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
    # The other server has a change on a Mac with the same id: a condition with no connection reads both.
    both = {"deviceScope": json.dumps({"rules": [{"field": field, "value": shared}]})}
    rows = (await admin.get("/api/changes", params={**both, "pageSize": 100})).json()["items"]
    assert {row["mdmConnectionId"] for row in rows} >= {fleet.first, fleet.second}
    breakdown = await read("/api/attributes/field:general.name/breakdown")
    assert breakdown["total"] == 1
    plan = await admin.post(
        "/api/application-patch-plans",
        json={"title": "org units " + uuid.uuid4().hex, "scope": {"rules": [finance]}, "appHashes": [fleet.app_hash]},
    )
    assert plan.status_code in {200, 201}, plan.text
    try:
        snapshot = plan.json()["snapshot"]
        assert snapshot["scopedDevices"] == 1
        assert snapshot["scope"]["rules"][0]["key"] == str(fleet.first)
        assert {source["connectionId"] for source in snapshot["sources"]} == {fleet.first}
        assert snapshot["scopeDescription"][-1] == f"{field} ID [Jamf connection {fleet.first}] is {shared}"
    finally:
        # A plan is not deleted with the connections it read, so it would stay in the shared database.
        await db.execute(delete(ApplicationPatchPlan).where(ApplicationPatchPlan.id == uuid.UUID(plan.json()["id"])))
        await db.commit()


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
        shared, other = IDS[kind]
        assert [unit[1:] for unit in offered if unit[0] == kind] == [
            ("Finance", fleet.first, shared),
            ("Finance", fleet.second, other),
            ("Legal", fleet.first, other),
            ("Sales", fleet.second, shared),
        ]


async def test_one_servers_long_catalog_hides_nothing_of_another(admin, db, two_servers):  # noqa: F811
    fleet = two_servers
    # Each name sorts before the other server's, so a cut anywhere in this list would drop those first.
    many = [{"id": str(n), "name": f"A {n:05}"} for n in range(100, 3300)]
    await record_org_units(db, connection_id=fleet.first, kind="department", units=many)
    await db.commit()
    units = (await admin.get("/api/application-patch-plans/scope-options")).json()["orgUnits"]
    departments = [unit["connectionId"] for unit in units if unit["kind"] == "department"]
    assert departments.count(fleet.first) >= len(many)
    assert departments.count(fleet.second) == 2


@FIELDS
@pytest.mark.parametrize("operator", ["is", "is_not", "contains"])
async def test_a_connection_with_no_jamf_departments_is_refused_by_name(admin, two_servers, field, operator):  # noqa: F811
    """An `is_not` on the Addigy connection would otherwise return every Jamf Mac, those meant to be left out included."""
    fleet = two_servers
    for connection in (fleet.addigy, 2147483647):
        rule = {"field": field, "key": str(connection), "operator": operator, "value": IDS[field][0]}
        params = {"deviceScope": json.dumps({"rules": [{"match": "any", "rules": [rule]}]})}
        for path in ("/api/devices", "/api/applications", "/api/changes", "/api/application-patch-plans/scope-options"):
            response = await admin.get(path, params=params)
            assert response.status_code == 422, f"{path}: {response.text}"
            assert f"Connection {connection} is not a Jamf connection" in response.json()["detail"]
