"""What a device scope at the condition cap asks Postgres's planner for, and what it still selects.

A scope allows twenty conditions. Extension-attribute, group and registry-attribute conditions each
compile to a subquery; under a top-level AND Postgres used to pull all of them up into one join search,
and the memory that search takes grows far faster than the count: twenty `ea like` conditions planned
in about 470 MB, so two viewer requests could exhaust a database sized like the AWS pod's. Each such
condition is now planned on its own (`device_scope._planned_alone`), and these tests hold a request at
the cap to a bound while checking the scope still means what it says.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, event, insert, select, text

from app.core.database import engine, session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.models.schema import Device, DeviceExtensionAttribute, MdmConnection

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
PASSWORD = "scope-cost-viewer-password"
PREFIX = f"scope-cost-{uuid4().hex[:8]}"
MACS, ATTRIBUTES, SHADES, CAP = 200, 30, 5, 20
# What one viewer request may ask the planner for. One condition plans in about 1 MiB; at the cap the
# pulled-up form planned in hundreds.
PLAN_MEMORY_BOUND_KB = 16 * 1024


def _value(mac: int, attribute: int) -> str:
    return f"v{(mac + attribute) % SHADES}"


def _client() -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://scope-cost.example.com", timeout=120)


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def fleet(tenant_ready):
    """200 Macs on a connection of this file's own, each carrying the same 30 attributes with one of five
    values. Analysed, so the planner sees a fleet's statistics; removed afterwards."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        connection = MdmConnection(name=PREFIX, provider="jamf", base_url="https://jamf.example.invalid")
        db.add(connection)
        await db.flush()
        now = datetime.now(UTC)
        macs = [
            {
                "mdm_connection_id": connection.id,
                "mdm_provider": "jamf",
                "external_id": str(i),
                "platform": "macos",
                "serial_number": f"SCC{i:09d}",
                "hostname": f"{PREFIX}-{i:04d}",
                "last_check_in": now,
                "last_inventory_at": now,
                "managed": True,
            }
            for i in range(MACS)
        ]
        await db.execute(insert(Device), macs)
        query = select(Device.external_id, Device.id).where(Device.mdm_connection_id == connection.id)
        ids = dict((await db.execute(query)).all())
        rows = [
            {
                "device_id": ids[str(mac)],
                "definition_id": str(n),
                "name": f"A{n}",
                "values": [_value(mac, n)],
                "source": "general",
            }
            for mac in range(MACS)
            for n in range(1, ATTRIBUTES + 1)
        ]
        await db.execute(insert(DeviceExtensionAttribute), rows)
        await db.commit()
        await db.execute(text("ANALYZE devices"))
        await db.execute(text("ANALYZE device_extension_attributes"))
        await db.commit()
    yield connection.id
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(ids.values())))
        await db.execute(delete(Device).where(Device.id.in_(ids.values())))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection.id))
        await db.commit()


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def viewer(fleet):
    """A signed-in viewer: the lowest role that reads devices and the change log."""
    from app.core.bootstrap import create_account

    email = f"{PREFIX}-viewer@example.com"
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await create_account(db, email=email, display_name=email, password=PASSWORD, roles=("viewer",))
        await db.commit()
    async with _client() as client:
        assert (await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200
        yield client


async def _planner_memory_kb(statement: str, parameters: tuple) -> int:
    """`EXPLAIN (SUMMARY, MEMORY)` of a statement a route sent, planned and never run: the memory its
    planning used, in kB."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        raw = await (await db.connection()).get_raw_connection()
        plan = await raw.driver_connection.fetchval(f"EXPLAIN (SUMMARY, MEMORY, FORMAT JSON) {statement}", *parameters)
    plan = json.loads(plan) if isinstance(plan, str) else plan
    return plan[0]["Planning"]["Memory Used"]


async def _most_planned(client: httpx.AsyncClient, path: str, scope: dict) -> tuple[httpx.Response, int]:
    """The route's answer to `scope`, and the most planner memory any statement it sent with the scope's
    population in it needs."""
    sent: list[tuple[str, tuple]] = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if "patch_plan_devices" in statement:
            sent.append((statement, tuple(parameters)))

    event.listen(engine.sync_engine, "before_cursor_execute", note)
    try:
        answer = await client.get(path, params={"deviceScope": json.dumps(scope), "pageSize": 1})
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", note)
    assert sent, f"{path} sent no statement carrying the scope"
    distinct = {(statement, repr(parameters)): (statement, parameters) for statement, parameters in sent}.values()
    return answer, max([await _planner_memory_kb(statement, parameters) for statement, parameters in distinct])


def _ea_rules(operator: str) -> list[dict]:
    return [{"field": "ea", "key": str(1 + i % ATTRIBUTES), "operator": operator, "value": f"v{i % SHADES}"} for i in range(CAP)]


@pytest.mark.parametrize(
    ("path", "operator"),
    [("/api/changes", "like"), ("/api/changes", "matches_regex"), ("/api/devices", "like"), ("/api/devices", "is_not")],
)
async def test_extension_attribute_conditions_at_the_cap_plan_in_bounded_memory(fleet, viewer, path, operator):
    answer, most = await _most_planned(viewer, path, {"connectionId": fleet, "rules": _ea_rules(operator)})
    assert answer.status_code == 200, answer.text
    assert most <= PLAN_MEMORY_BOUND_KB, (
        f"GET {path} with {CAP} ea {operator} conditions planned a statement in {most / 1024:.1f} MiB"
        f" (bound {PLAN_MEMORY_BOUND_KB // 1024} MiB)"
    )


async def test_group_conditions_at_the_cap_plan_in_bounded_memory(fleet, viewer):
    rules = [
        {"field": "group", "key": str(fleet), "operator": "is" if i % 2 else "is_not", "value": str(41 + i)} for i in range(CAP)
    ]
    answer, most = await _most_planned(viewer, "/api/devices", {"connectionId": fleet, "rules": rules})
    assert answer.status_code == 200, answer.text
    assert most <= PLAN_MEMORY_BOUND_KB, f"{CAP} group conditions planned a statement in {most / 1024:.1f} MiB"


async def test_a_scope_still_selects_what_its_conditions_say(fleet, viewer):
    """AND, OR, a nested group, a negation and unknown, each checked against the seeded values."""

    async def total(match: str, rules: list[dict]) -> int:
        scope = {"connectionId": fleet, "match": match, "rules": rules}
        answer = await viewer.get("/api/devices", params={"deviceScope": json.dumps(scope), "pageSize": 1})
        assert answer.status_code == 200, answer.text
        return answer.json()["total"]

    def ea(key: int, operator: str, value: str = "") -> dict:
        return {"field": "ea", "key": str(key), "operator": operator, "value": value}

    def expected(test) -> int:
        return sum(1 for mac in range(MACS) if test(mac))

    assert await total("all", [ea(1, "is", "v0")]) == expected(lambda m: _value(m, 1) == "v0") == MACS // SHADES
    assert await total("all", [ea(1, "is", "v0"), ea(2, "is", "v0")]) == 0  # never both at once
    assert await total("any", [ea(1, "is", "v0"), ea(2, "is", "v0")]) == 2 * MACS // SHADES
    nested = [ea(1, "like", "v1"), {"match": "any", "rules": [ea(2, "is", "v2"), ea(3, "is", "v4")]}]
    assert await total("all", nested) == expected(lambda m: _value(m, 1) == "v1" and _value(m, 2) in {"v2"})
    assert await total("all", [ea(4, "is_not", "v0"), ea(5, "matches_regex", "^v[12]$")]) == expected(
        lambda m: _value(m, 4) != "v0" and _value(m, 5) in {"v1", "v2"}
    )
    assert await total("all", [ea(99, "unknown")]) == MACS  # nobody carries attribute 99
    assert await total("all", [ea(1, "unknown")]) == 0
