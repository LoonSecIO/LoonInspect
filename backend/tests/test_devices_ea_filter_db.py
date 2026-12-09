"""The devices list's `ea` filter, on Postgres: what the terms select, how many one request may carry,
and what one request at the cap asks the planner for.

Every term must hold for one of the Mac's extension attributes. The terms are folded into one grouped
read rather than one semi-join each: Postgres plans N semi-joins by trying their orders, the memory
that takes grows about eightfold each time N doubles, and a single URL of a hundred terms once asked
for more memory than the database had.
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

from app.api.devices import MAX_EA_TERM_LENGTH, MAX_EA_TERMS
from app.core.database import engine, session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.models.schema import Device, DeviceExtensionAttribute, MdmConnection

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
PASSWORD = "ea-filter-viewer-password"
PREFIX = f"ea-filter-{uuid4().hex[:8]}"
MACS, ATTRIBUTES, SHADES = 200, 30, 5
# What one request at the cap may ask the planner for. One term plans in well under 1 MiB; twenty
# semi-joins planned in tens of MiB, fifty in hundreds.
PLAN_MEMORY_BOUND_KB = 4 * 1024


def _value(mac: int, attribute: int) -> str:
    return f"v{(mac + attribute) % SHADES}"


def _client() -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://ea-filter.example.com")


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def fleet(tenant_ready):
    """200 Macs on a connection of this file's own, each carrying the same 30 attributes with one of
    five values, and one more Mac whose attribute `multi` holds two values. Analysed, so the planner
    sees a fleet's statistics; removed afterwards, so no other test counts these Macs."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        connection = MdmConnection(name=PREFIX, provider="jamf", base_url="https://jamf.example.invalid")
        db.add(connection)
        await db.flush()
        now = datetime.now(UTC)
        await db.execute(
            insert(Device),
            [
                {
                    "mdm_connection_id": connection.id,
                    "mdm_provider": "jamf",
                    "external_id": str(i),
                    "platform": "macos",
                    "serial_number": f"EAF{i:09d}",
                    "hostname": f"{PREFIX}-{i:04d}",
                    "last_check_in": now,
                    "last_inventory_at": now,
                    "managed": True,
                }
                for i in range(MACS + 1)
            ],
        )
        ids = dict(
            (await db.execute(select(Device.external_id, Device.id).where(Device.mdm_connection_id == connection.id))).all()
        )
        rows = [
            {
                "device_id": ids[str(mac)],
                "definition_id": str(n),
                "name": f"Attribute {n}",
                "values": [_value(mac, n)],
                "source": "general",
            }
            for mac in range(MACS)
            for n in range(1, ATTRIBUTES + 1)
        ]
        multi = {
            "device_id": ids[str(MACS)],
            "definition_id": "multi",
            "name": "Colours",
            "values": ["red", "blue"],
            "source": "general",
        }
        rows.append(multi)
        await db.execute(insert(DeviceExtensionAttribute), rows)
        await db.commit()
        await db.execute(text("ANALYZE devices"))
        await db.execute(text("ANALYZE device_extension_attributes"))
        await db.commit()
    yield
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(ids.values())))
        await db.execute(delete(Device).where(Device.id.in_(ids.values())))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection.id))
        await db.commit()


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def viewer(fleet):
    """A signed-in viewer: the lowest role that reads devices."""
    from app.core.bootstrap import create_account

    email = f"{PREFIX}-viewer@example.com"
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await create_account(db, email=email, display_name=email, password=PASSWORD, roles=("viewer",))
        await db.commit()
    async with _client() as client:
        assert (await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200
        yield client


async def _total(client: httpx.AsyncClient, *terms: str) -> int:
    answer = await client.get("/api/devices", params=[("q", PREFIX), ("pageSize", "1"), *(("ea", term) for term in terms)])
    assert answer.status_code == 200, answer.text
    return answer.json()["total"]


def _expected(*pairs: tuple[int, str]) -> int:
    return sum(all(_value(mac, n) == value for n, value in pairs) for mac in range(MACS))


async def test_every_term_must_hold_for_one_of_the_macs_attributes(viewer):
    assert await _total(viewer, "1") == MACS
    assert await _total(viewer, "1:v0") == _expected((1, "v0")) == MACS // SHADES
    assert await _total(viewer, "Attribute 2:v1") == _expected((2, "v1"))  # by name
    # Two terms are an AND: no Mac has both attributes at v0, so none, where an OR would list 80.
    assert await _total(viewer, "1:v0", "2:v0") == _expected((1, "v0"), (2, "v0")) == 0
    assert await _total(viewer, "1:v0", "2:v1", "Attribute 3") == _expected((1, "v0"), (2, "v1")) == MACS // SHADES
    # One multi-value attribute can satisfy two terms, and a term nobody holds selects nobody.
    assert await _total(viewer, "multi:red", "multi:blue") == 1
    assert await _total(viewer, "multi:red", "multi:green") == 0
    assert await _total(viewer, "no-such-attribute") == 0


async def test_more_terms_than_the_cap_are_refused_with_the_count(viewer):
    terms = [str(1 + i % ATTRIBUTES) for i in range(MAX_EA_TERMS)]
    assert await _total(viewer, *terms) == MACS
    for path in ("/api/devices", "/api/devices/export.csv"):
        answer = await viewer.get(path, params=[("ea", term) for term in [*terms, "1"]])
        assert answer.status_code == 422, answer.text
        assert answer.json()["detail"].startswith(f"At most {MAX_EA_TERMS} extension-attribute filters (ea) per request")
    long = await viewer.get("/api/devices", params=[("ea", "1:" + "x" * MAX_EA_TERM_LENGTH)])
    assert long.status_code == 422 and "longer than" in long.json()["detail"], long.text


async def _planner_memory_kb(statement: str, parameters: tuple) -> int:
    """`EXPLAIN (SUMMARY, MEMORY)` of a statement the route sent, planned and never run: the memory
    its planning used, in kB."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        raw = await (await db.connection()).get_raw_connection()
        plan = await raw.driver_connection.fetchval(f"EXPLAIN (SUMMARY, MEMORY, FORMAT JSON) {statement}", *parameters)
    plan = json.loads(plan) if isinstance(plan, str) else plan
    return plan[0]["Planning"]["Memory Used"]


async def test_a_request_at_the_cap_is_planned_in_bounded_memory(viewer):
    sent: list[tuple[str, tuple]] = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if "device_extension_attributes" in statement:
            sent.append((statement, tuple(parameters)))

    event.listen(engine.sync_engine, "before_cursor_execute", note)
    try:
        await _total(viewer, *(str(1 + i % ATTRIBUTES) for i in range(MAX_EA_TERMS)))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", note)
    assert sent, "the route sent no statement reading extension attributes"
    most = max([await _planner_memory_kb(statement, parameters) for statement, parameters in dict.fromkeys(sent)])
    assert most <= PLAN_MEMORY_BOUND_KB, (
        f"GET /api/devices with {MAX_EA_TERMS} ea terms planned a statement in {most / 1024:.1f} MiB"
        f" (bound {PLAN_MEMORY_BOUND_KB // 1024} MiB)"
    )
