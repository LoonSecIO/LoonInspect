"""A run this process holds ends as interrupted when the application stops (#1089), against a real Postgres.

The done-when's first line: start a run, stop the application, read the row — finished, interrupted, with its
sentence — and the next acquisition starts at once. The application is served as the container and LoonInspect.app
serve it, by `app.serve`'s server, here in this process on a port of its own and without the lifespan (there is no
scheduler to start and nothing to migrate twice). Sync now is asked for over HTTP, as the page asks; its sweep reaches
a Jamf that signs in and then holds the inventory page, the shape the spike measured; and the server is told to stop
the way a SIGTERM tells it. Before this, uvicorn waited on that sweep until it was killed, and the row read `running`.

The other two are the runs uvicorn never waits on, or whose frame used to answer the stop with a failure: the tick's,
which the application's own shutdown ends, and a device update, which closed its run `failed` and paged someone.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid as uuidlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
import uvicorn
from sqlalchemy import delete, select

from tests.jamf_fake import HOST, FakeJamf

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("interrupted-runs-admin@example.com", "interrupted-runs-admin-password")
# The container's half of its sentences: INSTANCE_KIND is `container` unless a test says otherwise.
CONTAINER_STOPPED = "interrupted: the LoonInspect container stopped while this run was waiting on Jamf"


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def account(tenant_ready) -> None:
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account, LoginAttempt

    email, password = ADMIN
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
            await create_account(db, email=email, display_name="interrupted runs admin", password=password, roles=("admin",))
        await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def connection(db):
    """A Jamf connection with its default collections; its runs and their logs go with it by cascade."""
    from app.mdm.collections import ensure_default_collections
    from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp, MdmConnection, MdmSyncState

    row = MdmConnection(
        name=f"interrupted jamf {uuidlib.uuid4().hex[:8]}",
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
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def holding(monkeypatch):
    """A Jamf that answers as `FakeJamf` does and holds every request under `path`, the way a tenant that signs in and
    then never answers does. `held` is set once one is waiting. Lifts the stop afterwards whatever the test did, so no
    later test in the session starts its runs into a stopping process."""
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


async def _run(job_id: uuidlib.UUID):
    """The row and its log as a fresh reader sees them, nothing cached from the session that wrote them."""
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import EventOutbox, Run, RunLogLine

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as reader:
        run = await reader.get(Run, job_id)
        lines = (await reader.execute(select(RunLogLine).where(RunLogLine.run_id == job_id).order_by(RunLogLine.id))).scalars()
        events = await reader.execute(
            select(EventOutbox.event_type).where(
                EventOutbox.event_type.in_(("run.completed", "run.failed")), EventOutbox.payload["jobID"].astext == str(job_id)
            )
        )
        return run, [line.message for line in lines], list(events.scalars())


async def test_stopping_the_server_ends_a_sync_waiting_on_jamf_as_interrupted(
    account, db, connection, holding, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import serve
    from app.core.config import settings
    from app.core.runs import LOCK_DEVICE_SWEEP, STATUS_INTERRUPTED, TRIGGER_MANUAL, acquire, allow_runs, stop_held_runs
    from app.main import app
    from app.models.schema import MdmSyncState

    monkeypatch.setattr(settings, "instance_kind", "mac-app")  # the issue's own sentence
    monkeypatch.setattr(settings, "secure_cookies", False)  # the session cookie travels to http://127.0.0.1
    holding.path = "/api/v4/computers-inventory"

    server = serve.Server(uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off", log_config=None, access_log=False))
    serving = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(30):
            while not server.started:  # noqa: ASYNC110 — uvicorn's own flag; it offers no event to wait on
                await asyncio.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            email, password = ADMIN
            signed_in = await client.post("/api/auth/login", json={"email": email, "password": password})
            assert signed_in.status_code == 200, signed_in.text
            client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
            accepted = await client.post(f"/api/mdm/connections/{connection.id}/sync")
            assert accepted.status_code == 202, accepted.text
            assert accepted.json()["started"] is True
            job_id = uuidlib.UUID(accepted.json()["jobId"])
            await asyncio.wait_for(holding.held.wait(), 30)  # the sweep is waiting on Jamf

        # What SIGTERM sets (uvicorn's handle_exit). Before #1089 the drain waited on the sweep until a kill.
        told = time.monotonic()
        server.should_exit = True
        await asyncio.wait_for(serving, 15)
        stopped_in = time.monotonic() - told
    finally:
        if not serving.done():
            server.force_exit = True
            await asyncio.wait({serving}, timeout=5)
    # And what the application's own shutdown does next, which `lifespan="off"` leaves to the test.
    await stop_held_runs()
    allow_runs()

    print(f"\nthe server stopped {stopped_in:.2f}s after it was told to, its sweep waiting on Jamf")  # shown with -s
    assert stopped_in < 5, f"the server took {stopped_in:.2f}s to stop; the Mac shell kills at 15"
    run, lines, events = await _run(job_id)
    assert run.status == STATUS_INTERRUPTED
    assert run.error == "interrupted: LoonInspect quit while this run was waiting on Jamf; it runs again on its schedule"
    assert run.finished_at is not None and run.window_end == run.finished_at
    # What the run had written before the stop is kept, and its log ends with the sentence.
    assert lines[0] == "run started"
    assert lines[-1] == run.error
    # Not a failure, and not a finish: nothing for an alert to page on, nothing claiming the sweep completed.
    assert events == []
    state = (await db.execute(select(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection.id))).scalars().one()
    await db.refresh(state)
    assert state.status == "idle", "Settings › Connections holds Sync now disabled while this reads syncing"

    # The next acquisition starts at once: the row is finished, not stale, and nothing waits five minutes to reclaim it.
    # (Left running: the connection's teardown takes its runs with it.)
    await db.refresh(connection)
    next_run = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_SWEEP)
    assert next_run.started is True and next_run.run.id != job_id


async def test_the_applications_shutdown_ends_the_ticks_run_and_leaves_its_collection_alone(db, connection, holding) -> None:
    """The tick's run is held by a task uvicorn never waits on; the application's shutdown ends it, and the
    collection keeps the outcome and schedule it had: a quit is not the failure Needs Attention raises."""
    from app.core.runs import STATUS_INTERRUPTED, TRIGGER_SWEEP, allow_runs, ends_at_stop, stop_held_runs
    from app.core.scheduling import KIND_DEVICE_SWEEP
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.core.tenant_jobs import tenant_job
    from app.mdm.collections import run_one_collection
    from app.models.schema import Collection, Run

    holding.path = "/api/v4/computers-inventory"
    sweep = (
        (
            await db.execute(
                select(Collection).where(Collection.mdm_connection_id == connection.id, Collection.kind == KIND_DEVICE_SWEEP)
            )
        )
        .scalars()
        .one()
    )
    before = (sweep.last_run_status, sweep.last_run_at, sweep.next_due_at)

    @ends_at_stop
    async def tick() -> None:  # app.main.collections_tick's frame for this one collection
        async with tenant_job(OPERATIONAL_TENANT_ID) as tick_db:
            collection = await tick_db.get(Collection, sweep.id)
            await run_one_collection(tick_db, collection, trigger=TRIGGER_SWEEP, due_at=datetime.now(UTC))

    ticking = asyncio.create_task(tick())
    await asyncio.wait_for(holding.held.wait(), 30)
    assert await stop_held_runs() == 1
    allow_runs()
    await asyncio.wait_for(ticking, 5)  # ended quietly: no CancelledError for the scheduler to log as a crash

    job_id = (await db.execute(select(Run.id).where(Run.collection_id == sweep.id))).scalars().one()
    run, lines, events = await _run(job_id)
    assert run.status == STATUS_INTERRUPTED
    expected = f"{CONTAINER_STOPPED}; it runs again on its schedule"
    assert run.error == expected
    assert lines[-1] == expected
    assert events == []
    await db.refresh(sweep)
    assert (sweep.last_run_status, sweep.last_run_at, sweep.next_due_at) == before


async def test_a_device_update_the_stop_cancels_reads_interrupted_and_pages_nobody(db, connection, holding) -> None:
    """The device update closed its run `failed` when cancelled, right for a client that went away and wrong for a
    quit: a run.failed is an alarm. The stop's cancellation is the stop's to record."""
    from app.core.database import session_for_tenant
    from app.core.runs import LOCK_DEVICE_REFRESH, STATUS_INTERRUPTED, allow_runs, stop_held_runs
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm.device_refresh import refresh_device
    from app.models.schema import MdmConnection, Run

    holding.path = "/api/v4/computers-inventory-detail/"

    async def update() -> None:  # the device page's request, in a session of its own
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as request_db:
            await refresh_device(request_db, await request_db.get(MdmConnection, connection.id), "1743", actor_label=ADMIN[0])

    updating = asyncio.create_task(update())
    await asyncio.wait_for(holding.held.wait(), 30)
    assert await stop_held_runs() == 1
    allow_runs()
    with pytest.raises(asyncio.CancelledError):
        await updating  # the request's own frame ends cancelled, as uvicorn's stop of it does

    job_id = (
        (await db.execute(select(Run.id).where(Run.mdm_connection_id == connection.id, Run.lock_class == LOCK_DEVICE_REFRESH)))
        .scalars()
        .one()
    )
    run, lines, events = await _run(job_id)
    assert run.status == STATUS_INTERRUPTED
    assert run.error == f"{CONTAINER_STOPPED}; the next sweep reads this computer again"
    assert events == [], "a quit pages nobody"
    assert "run failed" not in lines
