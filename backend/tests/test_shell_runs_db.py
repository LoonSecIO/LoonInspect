"""What LoonInspect.app's shell is told about a real held run before an update is installed (#1089).

A scheduled device sweep is held by a Jamf that signs in and then holds the inventory page, as in
tests/test_interrupted_runs_db.py. The shell's question, asked of the application as a request asks
it: with the token this start of the server was handed, the run and its connection's name; without
it, a refusal that carries neither; and once the stop has ended the run, nothing. One computer's
update, held the same way, is not a collection run and is not named.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid as uuidlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.api.shell import REFUSED
from tests.jamf_fake import HOST, FakeJamf

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

TOKEN = uuidlib.uuid4().hex + uuidlib.uuid4().hex


@pytest_asyncio.fixture(loop_scope="session")
async def connection(db):
    from app.mdm.collections import ensure_default_collections
    from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp, MdmConnection, MdmSyncState

    row = MdmConnection(
        name=f"shell question jamf {uuidlib.uuid4().hex[:8]}",
        provider="jamf",
        base_url=HOST,
        credentials_encrypted=json.dumps({"clientId": "client", "clientSecret": "secret"}),
    )
    db.add(row)
    await db.commit()
    await ensure_default_collections(db, row)
    await db.commit()
    connection_id = row.id
    try:
        yield row
    finally:
        await db.rollback()
        device_ids = select(Device.id).where(Device.mdm_connection_id == connection_id)
        await db.execute(delete(InstalledApp).where(InstalledApp.device_id.in_(device_ids)))
        await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(device_ids)))
        await db.execute(delete(Device).where(Device.mdm_connection_id == connection_id))
        await db.execute(delete(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))  # its runs go by cascade
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def holding(monkeypatch):
    """A Jamf that holds every request under `path` until released; the stop is lifted afterwards."""
    from app.core.runs import allow_runs, stop_held_runs
    from app.mdm.jamf.client import JamfClient

    fake = FakeJamf()
    hold = SimpleNamespace(path=None, held=asyncio.Event(), release=asyncio.Event())

    async def answer(request: httpx.Request) -> httpx.Response:
        if hold.path and request.url.path.startswith(hold.path):
            hold.held.set()
            await hold.release.wait()
        return fake.handler(request)

    @asynccontextmanager
    async def _mock_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            yield client

    monkeypatch.setattr(JamfClient, "http", _mock_http)
    try:
        yield hold
    finally:
        hold.release.set()
        await stop_held_runs()
        allow_runs()


@pytest.fixture
def mac_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.shell import SHELL_TOKEN_VARIABLE
    from app.core.config import settings

    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    monkeypatch.setenv(SHELL_TOKEN_VARIABLE, TOKEN)


async def ask(token: str | None) -> httpx.Response:
    from app.api.shell import SHELL_TOKEN_HEADER
    from app.main import app

    headers = {} if token is None else {SHELL_TOKEN_HEADER: token}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        return await client.get("/api/shell/runs-in-progress", headers=headers)


async def test_the_shell_is_told_the_run_and_its_connection_and_nobody_else_is(db, connection, holding, mac_app) -> None:
    from app.core.runs import TRIGGER_SWEEP, allow_runs, ends_at_stop, stop_held_runs
    from app.core.scheduling import KIND_DEVICE_SWEEP
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.core.tenant_jobs import tenant_job
    from app.mdm.collections import run_one_collection
    from app.models.schema import Collection, Run

    assert (await ask(TOKEN)).json() == {"runs": []}  # nothing held yet

    holding.path = "/api/v4/computers-inventory"
    collections = select(Collection).where(Collection.mdm_connection_id == connection.id)
    sweep = (await db.execute(collections.where(Collection.kind == KIND_DEVICE_SWEEP))).scalars().one()

    @ends_at_stop
    async def tick() -> None:  # app.main.collections_tick's frame for this one collection
        async with tenant_job(OPERATIONAL_TENANT_ID) as tick_db:
            collection = await tick_db.get(Collection, sweep.id)
            await run_one_collection(tick_db, collection, trigger=TRIGGER_SWEEP, due_at=datetime.now(UTC))

    ticking = asyncio.create_task(tick())
    await asyncio.wait_for(holding.held.wait(), 30)
    run = (await db.execute(select(Run).where(Run.collection_id == sweep.id, Run.status == "running"))).scalars().one()

    told = await ask(TOKEN)
    assert told.status_code == 200, told.text
    assert told.json() == {
        "runs": [
            {
                "jobId": str(run.id),
                "connectionName": connection.name,
                "lockClass": "device_sweep",
                "startedAt": told.json()["runs"][0]["startedAt"],
            }
        ]
    }
    assert datetime.fromisoformat(told.json()["runs"][0]["startedAt"]) == run.started_at
    assert told.headers["cache-control"] == "no-store"

    for token in (None, "", TOKEN[:-1] + ("0" if TOKEN[-1] != "0" else "1")):
        refused = await ask(token)
        assert refused.status_code == 403
        assert refused.json() == {"detail": REFUSED}  # no name, no run, no count

    assert await stop_held_runs() == 1
    allow_runs()
    await asyncio.wait_for(ticking, 5)
    assert (await ask(TOKEN)).json() == {"runs": []}, "an interrupted run is not in progress"


async def test_one_computers_update_is_not_a_collection_run(db, connection, holding, mac_app) -> None:
    from app.core.database import session_for_tenant
    from app.core.runs import allow_runs, stop_held_runs
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm.device_refresh import refresh_device
    from app.models.schema import MdmConnection

    holding.path = "/api/v4/computers-inventory-detail/"

    async def update() -> None:  # the device page's request, in a session of its own
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as request_db:
            await refresh_device(request_db, await request_db.get(MdmConnection, connection.id), "1743", actor_label="shell")

    updating = asyncio.create_task(update())
    await asyncio.wait_for(holding.held.wait(), 30)
    assert (await ask(TOKEN)).json() == {"runs": []}
    await stop_held_runs()
    allow_runs()
    with pytest.raises(asyncio.CancelledError):
        await updating


async def test_a_container_answers_as_if_there_were_no_such_route(connection, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.shell import SHELL_TOKEN_VARIABLE

    monkeypatch.setenv(SHELL_TOKEN_VARIABLE, TOKEN)  # even with the variable set: a container has no shell
    absent = await ask(TOKEN)
    assert (absent.status_code, absent.json()) == (404, {"detail": "Not Found"})
