"""The re-emit (#356) against a real Postgres: after a sweep of the fake tenant, a re-emit
enqueues one `device.inventory` per device that says what the sweep's snapshot said, under
its own run and — when scoped — for one destination alone; it acquires beside a running
sweep; its `run.completed` carries `comparison: "re-emit"`; and the route is gated on
`destination:write`. Gated on RUN_DB_TESTS like the other database-backed suites."""

from __future__ import annotations

import contextlib
import json
import os
import uuid as uuidlib

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.runs import TRIGGER_SWEEP
from tests.jamf_fake import HOST, FakeJamf

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("re-emit-admin@example.com", "re-emit-admin-password")
VIEWER = ("re-emit-viewer@example.com", "re-emit-viewer-password")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def accounts(tenant_ready) -> None:
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account, LoginAttempt

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for (email, password), role in ((ADMIN, "admin"), (VIEWER, "viewer")):
            if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
                await create_account(db, email=email, display_name=f"re-emit {role}", password=password, roles=(role,))
            await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
        await db.commit()


async def _signed_in(credentials: tuple[str, str]) -> httpx.AsyncClient:
    from app.main import app

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://re-emit.example.com")
    email, password = credentials
    response = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, f"login failed: {response.status_code} {response.text}"
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return client


@pytest_asyncio.fixture(loop_scope="session")
async def admin(accounts):
    client = await _signed_in(ADMIN)
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def viewer(accounts):
    client = await _signed_in(VIEWER)
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def connection(db):
    """A Jamf connection answered by the fake, removed with its fleet afterwards."""
    from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp, MdmConnection, MdmSyncState

    row = MdmConnection(
        name=f"re-emit jamf {uuidlib.uuid4().hex[:8]}",
        provider="jamf",
        base_url=HOST,
        credentials_encrypted=json.dumps({"clientId": "client", "clientSecret": "secret"}),
        capability_webhooks=True,
    )
    db.add(row)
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
async def destinations(db):
    """Two enabled destinations, removed afterwards with whatever deliveries reached them."""
    from app.models.schema import Destination, OutboxDelivery

    rows = [
        Destination(
            name=f"re-emit {uuidlib.uuid4().hex[:6]} {index}",
            type="generic_webhook",
            url=f"https://siem.example/re-emit-{index}",
            auth_type="none",
            enabled=True,
        )
        for index in range(2)
    ]
    db.add_all(rows)
    await db.commit()
    ids = [row.id for row in rows]
    try:
        yield ids
    finally:
        await db.rollback()
        await db.execute(delete(OutboxDelivery).where(OutboxDelivery.destination_id.in_(ids)))
        await db.execute(delete(Destination).where(Destination.id.in_(ids)))
        await db.commit()


async def _max_event_id(db) -> int:
    from app.models.schema import EventOutbox

    return (await db.execute(select(func.coalesce(func.max(EventOutbox.id), 0)))).scalar_one()


async def _snapshots_after(db, connection_id: int, after_id: int) -> dict[str, object]:
    """The latest `device.inventory` row per Jamf id for this connection's devices, among
    events newer than `after_id`. Matched on `jamfProID` against the connection's own
    device rows rather than on the run's `connectionID`, so it reads the same whether the
    sweep ran under a run context or not."""
    from app.models.schema import Device, EventOutbox
    from app.schemas.payload import INVENTORY_EVENT_TYPE

    mine = set((await db.execute(select(Device.external_id).where(Device.mdm_connection_id == connection_id))).scalars().all())
    rows = (
        (
            await db.execute(
                select(EventOutbox)
                .where(EventOutbox.event_type == INVENTORY_EVENT_TYPE, EventOutbox.id > after_id)
                .order_by(EventOutbox.id)
            )
        )
        .scalars()
        .all()
    )
    latest: dict[str, object] = {}
    for row in rows:
        meta = row.payload.get("deviceMeta", {})
        if meta.get("jamfProID") in mine:
            latest[meta["jamfProID"]] = row
    return latest


def _ea_key(items: list[dict]) -> list[tuple[str, tuple[str, ...]]]:
    return sorted((item["ea"]["definitionId"], tuple(item["ea"]["values"])) for item in items)


async def test_a_re_emit_says_what_the_sweep_said_under_its_own_run(db, jamf: FakeJamf, connection, destinations) -> None:
    from app.core.outbox import fan_out_pending
    from app.core.runs import COMPARISON_RE_EMIT, LOCK_RE_EMIT, RUN_COMPLETED_EVENT, TRIGGER_MANUAL, acquire, entered, finish
    from app.core.wire import ENVELOPE
    from app.mdm.collections import run_enabled_collections
    from app.mdm.reemit import re_emit_connection
    from app.models.schema import EventOutbox, OutboxDelivery

    before_sweep = await _max_event_id(db)
    result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert result.ok
    swept = await _snapshots_after(db, connection.id, before_sweep)
    assert len(swept) >= 2, "the fake tenant is two devices"

    # Everything held so far is somebody else's: mark it considered, so the fan-out
    # below answers for this test's events alone (the trap the redrive test names).
    await db.execute(update(EventOutbox).where(EventOutbox.fanned_out.is_(False)).values(fanned_out=True))
    await db.commit()

    scoped_to = destinations[0]
    acquisition = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_RE_EMIT, actor_label="re-emit test")
    assert acquisition.started and acquisition.run.comparison == COMPARISON_RE_EMIT
    run = acquisition.run
    before = await _max_event_id(db)
    async with entered(run):
        outcome = await re_emit_connection(db, connection, run=run, destination_id=scoped_to)
    assert (outcome.devices_processed, outcome.devices_skipped, outcome.devices_failed) == (len(swept), 0, 0)

    again = await _snapshots_after(db, connection.id, before)
    assert set(again) == set(swept)
    volatile = {"jobID", "occurredAt", "deviceMeta", ENVELOPE, "ea"}
    for jamf_id, original in swept.items():
        emitted = again[jamf_id]
        assert emitted.only_destination_id == scoped_to
        assert emitted.payload["jobID"] == str(run.id)
        assert emitted.payload["deviceMeta"]["trigger"] == "manual"
        # A newer observation, not a duplicate: a fresh pull id under a new run.
        assert emitted.payload["deviceMeta"]["eventID"] != original.payload["deviceMeta"]["eventID"]
        # The baseline's emission with the ledger's current state: every section the sweep
        # sent, byte for byte, apart from the run's own keys.
        assert {k: v for k, v in emitted.payload.items() if k not in volatile} == {
            k: v for k, v in original.payload.items() if k not in volatile
        }
        if "ea" in original.payload:
            assert _ea_key(emitted.payload["ea"]) == _ea_key(original.payload["ea"])

    assert await finish(db, run, ok=True, device_count=outcome.device_count, devices_processed=outcome.devices_processed)
    completed = (
        (
            await db.execute(
                select(EventOutbox).where(EventOutbox.event_type == RUN_COMPLETED_EVENT).order_by(EventOutbox.id.desc())
            )
        )
        .scalars()
        .first()
    )
    assert completed is not None and completed.payload["jobID"] == str(run.id)
    assert completed.payload["comparison"] == "re-emit"

    # Scoped: a delivery for the one destination, and none for the other.
    await fan_out_pending(db)
    ids = [row.id for row in again.values()]
    delivered_to = (
        (await db.execute(select(OutboxDelivery.destination_id).where(OutboxDelivery.outbox_event_id.in_(ids)))).scalars().all()
    )
    assert len(delivered_to) == len(ids) and set(delivered_to) == {scoped_to}


async def test_a_re_emit_acquires_beside_a_running_sweep_and_joins_its_own_kind(db, connection) -> None:
    from app.core.runs import LOCK_DEVICE_SWEEP, LOCK_RE_EMIT, TRIGGER_MANUAL, TRIGGER_SWEEP, acquire, finish

    sweep = await acquire(db, connection, trigger=TRIGGER_SWEEP, lock_class=LOCK_DEVICE_SWEEP)
    assert sweep.started
    try:
        first = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_RE_EMIT, actor_label="one")
        assert first.started and first.run.id != sweep.run.id, "its own lock class: a sweep does not hold it off"
        second = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_RE_EMIT, actor_label="two")
        assert not second.started and second.run.id == first.run.id, "two re-emits of one connection serialize"
        assert await finish(db, first.run, ok=True)
    finally:
        await finish(db, sweep.run, ok=True)


async def test_the_route_is_gated_and_answers_with_a_run(admin, viewer, db, connection, destinations) -> None:
    from app.core.runs import COMPARISON_RE_EMIT, LOCK_RE_EMIT, STATUS_RUNNING
    from app.models.schema import Run

    path = f"/api/mdm/connections/{connection.id}/re-emit"
    assert (await viewer.post(path, json={})).status_code == 403
    assert (await admin.post(path, json={"destinationId": 2_000_000_000})).status_code == 404

    accepted = await admin.post(path, json={"destinationId": destinations[1]})
    assert accepted.status_code == 202, accepted.text
    body = accepted.json()
    assert body["connectionId"] == connection.id and body["started"] is True

    # The background task ran inside the ASGI transport before the response came back;
    # an empty fleet re-emits nothing and closes clean.
    run = await db.get(Run, uuidlib.UUID(body["jobId"]))
    assert run is not None and run.lock_class == LOCK_RE_EMIT and run.comparison == COMPARISON_RE_EMIT
    await db.refresh(run)
    assert run.status != STATUS_RUNNING and run.error is None


async def test_reclaimed_reemit_cannot_commit_its_pending_batch(db, connection, jamf, monkeypatch):
    from app.core import runs
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm import reemit
    from app.mdm.service import sweep_jamf_connection
    from app.models.schema import EventOutbox, Run

    await sweep_jamf_connection(db, connection, trigger=TRIGGER_SWEEP)
    acquired = await runs.acquire(db, connection, trigger="manual", lock_class=runs.LOCK_RE_EMIT)
    run_id = acquired.run.id
    original = reemit.enqueue_event

    async def reclaimed_after_enqueue(*args, **kwargs):
        await original(*args, **kwargs)
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(update(Run).where(Run.id == run_id).values(status="failed", error="reclaimed"))
            await other.commit()

    monkeypatch.setattr(reemit, "enqueue_event", reclaimed_after_enqueue)
    async with runs.entered(acquired.run):
        with pytest.raises(runs.RunReclaimed):
            await reemit.re_emit_connection(db, connection, run=acquired.run)
        await db.rollback()
    assert (
        await db.scalar(select(func.count()).select_from(EventOutbox).where(EventOutbox.payload["jobID"].astext == str(run_id)))
        == 0
    )


@pytest.mark.parametrize("position", [4, 7], ids=["mid-batch", "last-device"])
@pytest.mark.parametrize("fails_at", ["ledger-read", "outbox-insert", "savepoint-close"])
async def test_a_database_error_on_one_device_costs_that_device_alone(
    db, jamf: FakeJamf, connection, monkeypatch, caplog, fails_at: str, position: int
) -> None:
    """#1333: eight devices in batches of three, and Postgres refuses one statement for one
    device. The other seven must be in the outbox: the ones already queued in that device's
    batch, and every one after it. Run through the route's own worker, because the worker's
    rollback is what drops the open batch.

    All three refusals are real ones, and SQLAlchemy treats them differently: a refused read
    leaves Postgres's transaction aborted under a session that does not know it, and a refused
    flush deactivates the session's transaction as well. The last is refused only as the device's
    savepoint closes, when its work is done: it counts as failed and never as sent."""
    from app.api.connections import _run_connection_re_emit
    from app.core.context import Actor
    from app.core.runs import LOCK_RE_EMIT, TRIGGER_MANUAL, acquire
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm import reemit
    from app.mdm.service import sweep_jamf_connection
    from app.models.schema import Device, EventOutbox, Run
    from app.schemas.payload import INVENTORY_EVENT_TYPE

    jamf.seed(6)
    await sweep_jamf_connection(db, connection, trigger=TRIGGER_SWEEP)
    fleet = list(
        await db.scalars(select(Device.external_id).where(Device.mdm_connection_id == connection.id).order_by(Device.id))
    )
    assert len(fleet) == 8
    victim = fleet[position]
    refused: list[str] = []
    read_ledger, enqueue = reemit.observation_from_ledger, reemit.enqueue_event

    async def refused_read(session, *, connection_id, device):
        if device.external_id == victim:
            refused.append(victim)
            await session.execute(text("SELECT CAST(CAST(:value AS TEXT) AS INTEGER)"), {"value": "not a number"})
        return await read_ledger(session, connection_id=connection_id, device=device)

    async def refused_insert(session, event_type, payload, **kwargs):
        if payload["deviceMeta"]["jamfProID"] == victim:
            refused.append(victim)
            payload = {**payload, "refused": "\x00"}  # JSONB holds no NUL, so the flush fails
            if fails_at == "savepoint-close":
                session.add(EventOutbox(event_type=event_type, payload=payload))
                return None  # not flushed here: closing the savepoint does it
        return await enqueue(session, event_type, payload, **kwargs)

    monkeypatch.setattr(reemit, "_BATCH", 3)
    if fails_at == "ledger-read":
        monkeypatch.setattr(reemit, "observation_from_ledger", refused_read)
    else:
        monkeypatch.setattr(reemit, "enqueue_event", refused_insert)

    acquired = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_RE_EMIT, actor_label="re-emit test")
    assert acquired.started
    run_id = acquired.run.id
    # The worker closes the run and re-raises whatever ended it. What the run left behind is
    # the subject here, so a database error that got that far is judged by the outbox below.
    with contextlib.suppress(SQLAlchemyError):
        await _run_connection_re_emit(connection.id, None, Actor(type="system"), OPERATIONAL_TENANT_ID, run_id)

    assert refused == [victim], "the one refused statement was reached, once"
    queued = list(
        await db.scalars(
            select(EventOutbox.payload["deviceMeta"]["jamfProID"].astext)
            .where(EventOutbox.event_type == INVENTORY_EVENT_TYPE, EventOutbox.payload["jobID"].astext == str(run_id))
            .order_by(EventOutbox.id)
        )
    )
    run = await db.get(Run, run_id, populate_existing=True)
    closed = (run.status, run.device_count, run.devices_processed, run.devices_failed, run.error)
    assert [fleet.index(jamf_id) for jamf_id in queued] == [n for n in range(8) if n != position], f"the run closed as {closed}"
    assert closed == ("failed", 8, 7, 1, "1 device(s) could not be re-emitted")
    # Where troubleshooting.md §1 sends the operator for which Mac it was, and why.
    refused_id = await db.scalar(select(Device.id).where(Device.mdm_connection_id == connection.id, Device.external_id == victim))
    skipped = [record for record in caplog.records if record.getMessage() == "re-emit: device skipped"]
    assert [(record.device_id, record.run_id) for record in skipped] == [(refused_id, str(run_id))]
    assert skipped[0].exc_info


async def test_a_lost_connection_ends_the_re_emit_at_that_device(db, jamf: FakeJamf, connection, monkeypatch, caplog) -> None:
    """The other side of #1333: the database going away is not one device's error. The next
    device is read outside the savepoint, so the run ends there with one Mac in the log, instead
    of trying and blaming every Mac that was left."""
    from app.api.connections import _run_connection_re_emit
    from app.core.context import Actor
    from app.core.runs import LOCK_RE_EMIT, TRIGGER_MANUAL, acquire
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm import reemit
    from app.mdm.service import sweep_jamf_connection
    from app.models.schema import Run

    jamf.seed(6)
    await sweep_jamf_connection(db, connection, trigger=TRIGGER_SWEEP)
    read_ledger, reads = reemit.observation_from_ledger, 0

    async def lost_at_the_third(session, **kwargs):
        nonlocal reads
        reads += 1
        if reads == 3:
            await session.execute(text("SELECT pg_terminate_backend(pg_backend_pid())"))
        return await read_ledger(session, **kwargs)

    monkeypatch.setattr(reemit, "observation_from_ledger", lost_at_the_third)
    acquired = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_RE_EMIT, actor_label="re-emit test")
    run_id = acquired.run.id
    with pytest.raises(SQLAlchemyError):
        await _run_connection_re_emit(connection.id, None, Actor(type="system"), OPERATIONAL_TENANT_ID, run_id)

    assert [record.getMessage() for record in caplog.records].count("re-emit: device skipped") == 1
    run = await db.get(Run, run_id, populate_existing=True)
    assert run.status == "failed" and run.error.startswith("The database operation failed"), run.error


async def test_a_rolled_back_device_leaves_its_batch_fenced_against_a_reclaim(db, connection, jamf, monkeypatch) -> None:
    """#1333: the fence is armed once, where the batch begins. Postgres refuses the first device,
    the second is queued, and only then is the run reclaimed. The batch must still be refused at
    its commit: a rollback or a commit for the first device would have disarmed the fence, and the
    second device's snapshot would land under a run that is no longer this worker's."""
    from app.core import runs
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm import reemit
    from app.mdm.service import sweep_jamf_connection
    from app.models.schema import EventOutbox, Run

    await sweep_jamf_connection(db, connection, trigger=TRIGGER_SWEEP)
    acquired = await runs.acquire(db, connection, trigger="manual", lock_class=runs.LOCK_RE_EMIT)
    run_id = acquired.run.id
    read_ledger, enqueue = reemit.observation_from_ledger, reemit.enqueue_event
    steps: list[str] = []

    async def first_refused(session, **kwargs):
        if not steps:
            steps.append("refused")
            await session.execute(text("SELECT 1 / 0"))
        return await read_ledger(session, **kwargs)

    async def reclaimed_once_queued(*args, **kwargs):
        await enqueue(*args, **kwargs)
        steps.append("queued")
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(update(Run).where(Run.id == run_id).values(status="failed", error="reclaimed"))
            await other.commit()

    monkeypatch.setattr(reemit, "observation_from_ledger", first_refused)
    monkeypatch.setattr(reemit, "enqueue_event", reclaimed_once_queued)
    async with runs.entered(acquired.run):
        with pytest.raises(runs.RunReclaimed):
            await reemit.re_emit_connection(db, connection, run=acquired.run)
        await db.rollback()
    assert steps == ["refused", "queued"], "one device rolled back, then one queued in the same batch"
    assert (
        await db.scalar(select(func.count()).select_from(EventOutbox).where(EventOutbox.payload["jobID"].astext == str(run_id)))
        == 0
    )
