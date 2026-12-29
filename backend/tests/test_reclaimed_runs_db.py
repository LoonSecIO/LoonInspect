# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""A run that was reclaimed, seen from both sides: the connection it left reading `syncing`, and the worker that was only
stalled and wakes to find another run in its place. Each race is held at the contested statement and let go on a signal:
`_a_session_waits` is the database saying that one session is waiting for another's lock."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text, update

from app.api import collections as collections_api
from app.api import connections as connections_api
from app.core import runs
from app.core.database import session_for_tenant
from app.core.runs import LOCK_DEVICE_SWEEP, TRIGGER_MANUAL, TRIGGER_SWEEP, RunReclaimed
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.mdm import collections, service
from app.mdm.service import ConnectionSyncResult, set_sync_status
from app.models.schema import Collection, MdmConnection, MdmSyncState, Run
from app.schemas.payload import SyncStatus
from tests.test_collections import (  # noqa: F401
    _due_defaults,
    _kill_the_process,
    _sync_status,
    connection,
    pytestmark,
    sweep,
)

pytestmark = pytestmark


def another_session():
    return session_for_tenant(OPERATIONAL_TENANT_ID)


async def _a_session_waits() -> None:
    """Return once some session is waiting for a lock another holds."""
    waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
    async with asyncio.timeout(10), another_session() as watch:
        while not await watch.scalar(waiting):
            await watch.commit()
            await asyncio.sleep(0.01)


async def _stale(run_id) -> None:
    async with asyncio.timeout(10), another_session() as other:
        await _kill_the_process(other, run_id)


async def _replace(sweep_id: int):
    """Another process's sweep of the same collection, from its acquisition to its end: the row it leaves."""
    async with asyncio.timeout(10), another_session() as other:
        await collections.run_one_collection(other, await other.get(Collection, sweep_id), trigger=TRIGGER_SWEEP)
    return await _outcome(sweep_id)


async def _outcome(sweep_id: int):
    async with another_session() as other:
        row = await other.get(Collection, sweep_id)
        return row.last_run_at, row.last_run_status, row.last_success_at, (row.last_run_summary or {}).get("jobId")


async def _tick(db) -> None:
    await collections.tick_tenant(db, datetime.now(UTC))


# --- the connection it left reading `syncing` ---------------------------------------------


@pytest.mark.parametrize(
    ("ended", "reads"), [(None, "failed"), ("failed", "failed"), ("interrupted", "idle"), ("succeeded", "idle")]
)
async def test_a_connection_left_syncing_reads_as_its_last_sweep_ended(db, connection, jamf, ended, reads) -> None:
    """Left by a version that did not free it, by a write that failed, by a stop between its two commits, or by a Sync now
    that found no sweep enabled. Nothing is scheduled here, so no later sweep would put it right."""
    if ended:  # the newest of two, and the older one ended the other way
        for status, age in (("succeeded" if ended == "failed" else "failed", 2), (ended, 1)):
            run = (await runs.acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_SWEEP)).run
            then = datetime.now(UTC) - timedelta(hours=age)
            await db.execute(update(Run).where(Run.id == run.id).values(status=status, started_at=then))
            await db.commit()
    await set_sync_status(db, connection, SyncStatus.syncing)
    await _tick(db)
    assert await _sync_status(db, connection) == reads


async def test_a_connection_that_cannot_be_freed_does_not_stop_the_schedule(db, connection, jamf, monkeypatch, caplog) -> None:
    ids = await _due_defaults(db, connection)
    await set_sync_status(db, connection, SyncStatus.syncing)

    async def refused(session, connection_ids):
        await session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(runs, "_last_sweeps", refused)
    await _tick(db)
    assert "could not be freed" in caplog.text
    assert (await _outcome(ids["device_sweep"]))[1] == "ok"


async def test_a_sweep_that_starts_while_its_connection_is_being_freed_still_reads_syncing(
    db, connection, jamf, monkeypatch
) -> None:
    """The tick has read that no sweep is running, and has not yet written. The sweep's `syncing` is what the row already
    says, so it has to wait for the tick's write rather than write nothing."""
    connection_id, read = connection.id, runs._last_sweeps
    await set_sync_status(db, connection, SyncStatus.syncing)
    starting = []

    async def start():
        async with another_session() as other:
            theirs = await other.get(MdmConnection, connection_id)
            assert (await runs.acquire(other, theirs, trigger=TRIGGER_SWEEP, lock_class=LOCK_DEVICE_SWEEP)).started
            await set_sync_status(other, theirs, SyncStatus.syncing)

    async def read_then_start(session, connection_ids):
        last = await read(session, connection_ids)
        starting.append(asyncio.create_task(start()))
        await _a_session_waits()
        return last

    monkeypatch.setattr(runs, "_last_sweeps", read_then_start)
    await runs.free_orphaned_syncing(db)
    async with asyncio.timeout(10):
        await starting[0]
    assert await _sync_status(db, connection) == "syncing"


async def test_a_sync_now_request_that_outlives_its_run_says_so_and_leaves_the_status(db, connection, jamf, monkeypatch) -> None:
    """It stalls between taking the run and saying `syncing`, and the run that replaced its own is over by then."""
    from types import SimpleNamespace

    from fastapi import BackgroundTasks

    connection_id, acquire = connection.id, runs.acquire
    who = SimpleNamespace(account=SimpleNamespace(email="someone@example.com", id=1), token=None, tenant_id=OPERATIONAL_TENANT_ID)

    async def acquire_then_stall(session, conn, **kwargs):
        mine = await acquire(session, conn, **kwargs)
        await _stale(mine.run.id)
        async with another_session() as other:
            theirs = await other.get(MdmConnection, connection_id)
            replacement = await acquire(other, theirs, trigger=TRIGGER_SWEEP, lock_class=LOCK_DEVICE_SWEEP)
            await set_sync_status(other, theirs, SyncStatus.idle)
            await runs.finish(other, replacement.run, ok=True)
        return mine

    monkeypatch.setattr(connections_api, "acquire", acquire_then_stall)
    later = BackgroundTasks()
    with pytest.raises(runs.AcquisitionBusy):
        await connections_api.trigger_sync(connection_id, later, principal=who, db=db)
    assert later.tasks == []
    await db.refresh(connection)
    assert await _sync_status(db, connection) == "idle"


# --- the worker that was only stalled ------------------------------------------------------


@pytest.fixture
def sweeping(monkeypatch):
    """Stand in for the read of Jamf: each sweep calls the next function given, and goes well unless that says otherwise."""
    turns = []

    async def sweep_jamf_connection(session, conn, *, run, **kwargs):
        connection_id = conn.id
        said = await turns.pop(0)(run.id) if turns else None
        return said or ConnectionSyncResult(connection_id=connection_id, ok=True)

    monkeypatch.setattr(collections, "sweep_jamf_connection", sweep_jamf_connection)
    return turns


async def _acquired_and_reclaimed(db, connection, collection_id=None):
    held = (
        await runs.acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_SWEEP, collection_id=collection_id)
    ).run
    await _stale(held.id)
    async with another_session() as other:
        assert await runs._reclaim_stale(other) == 1
    return held


@pytest.mark.parametrize("asked", ["Run now", "Sync now"])
async def test_a_worker_that_starts_after_its_run_was_reclaimed_attempts_nothing(
    db, connection, sweep, jamf, sweeping, asked
) -> None:
    """The request answers before its task begins. One that begins after the stale window says nothing of the connection,
    widens no coverage, and leaves the time of the last attempt alone: a later one would hold the next scheduled sweep to
    the rate floor for a sweep that never was. The reclaim marks the collection its run names, and Sync now's names none."""
    sweep_id, yesterday = sweep.id, datetime.now(UTC) - timedelta(days=1)
    sweep.last_run_at = yesterday
    await db.commit()
    await set_sync_status(db, connection, SyncStatus.idle)
    held = await _acquired_and_reclaimed(db, connection, sweep_id if asked == "Run now" else None)
    held_id, last_attempt = held.id, held.started_at if asked == "Run now" else yesterday
    with pytest.raises(RunReclaimed):
        await collections.run_one_collection(db, sweep, trigger=TRIGGER_MANUAL, run=held)
    await db.refresh(connection)
    assert await _sync_status(db, connection) == "idle"
    assert (await _outcome(sweep_id))[:2] == (last_attempt, "failed" if asked == "Run now" else None)
    assert (await db.get(Run, held_id, populate_existing=True)).coverage_scope is None


async def _reclaim_the_run_on(connection_id: int) -> None:
    async with asyncio.timeout(10), another_session() as other:
        mine = select(Run.id).where(Run.mdm_connection_id == connection_id, Run.status == "running")
        await _kill_the_process(other, await other.scalar(mine))
        assert await runs._reclaim_stale(other) == 1


async def _queue_sync(db, connection_id):
    from types import SimpleNamespace

    from fastapi import BackgroundTasks

    later = BackgroundTasks()
    who = SimpleNamespace(account=SimpleNamespace(email="someone@example.com", id=1), token=None, tenant_id=OPERATIONAL_TENANT_ID)
    answer = await connections_api.trigger_sync(connection_id, later, principal=who, db=db)
    assert answer.started
    return answer.job_id, later


async def _collection_state(connection_id):
    async with another_session() as other:
        rows = await other.execute(select(Collection.__table__).where(Collection.mdm_connection_id == connection_id))
        return {row.id: row for row in rows}


async def test_expired_sync_now_cannot_replace_a_deleted_sweep(db, connection, jamf, sweeping) -> None:
    connection_id = connection.id
    added = await collections.ensure_default_collections(db, connection)
    sweep = next(row for row in added if row.kind == "device_sweep")
    await db.commit()
    job_id, queued = await _queue_sync(db, connection_id)
    await _reclaim_the_run_on(connection_id)
    await db.delete(sweep)
    await db.commit()
    before = await _collection_state(connection_id)
    assert before and all(row.kind != "device_sweep" for row in before.values())

    await queued()
    assert await _collection_state(connection_id) == before
    assert (await db.get(Run, job_id, populate_existing=True)).status == "failed"

    # A fresh manual sync still adds and runs the missing default.
    new_job_id, fresh = await _queue_sync(db, connection_id)
    await fresh()
    after = await _collection_state(connection_id)
    assert {key: after[key] for key in before} == before
    (created,) = [row for row in after.values() if row.kind == "device_sweep"]
    assert created.enabled and created.next_due_at and created.last_run_status == "ok"
    assert created.last_run_summary["jobId"] == str(new_job_id)


@pytest.mark.parametrize("when", ["queued", "before the MDM call", "after a replacement"])
async def test_expired_sync_now_preserves_the_last_success_and_schedule(
    db, connection, sweep, jamf, sweeping, when, monkeypatch
) -> None:
    connection_id, sweep_id = connection.id, sweep.id
    await collections.ensure_default_collections(db, connection)
    sweep.last_run_at = sweep.last_success_at = datetime.now(UTC) - timedelta(days=1)
    sweep.last_run_status = "ok"
    sweep.last_run_summary = {"deviceCount": 4, "jobId": "yesterday"}
    await db.commit()
    job_id, queued = await _queue_sync(db, connection_id)
    if when == "before the MDM call":

        async def expire_before_syncing(*args, **kwargs):
            await _reclaim_the_run_on(connection_id)
            await set_sync_status(*args, **kwargs)

        monkeypatch.setattr(collections, "set_sync_status", expire_before_syncing)
    else:
        await _reclaim_the_run_on(connection_id)
        if when == "after a replacement":
            await _replace(sweep_id)
    before = await _collection_state(connection_id)
    assert before[sweep_id].last_run_status == "ok"
    await queued()
    assert await _collection_state(connection_id) == before
    failed = await db.get(Run, job_id, populate_existing=True)
    assert failed.status == "failed" and "reclaimed" in failed.error


async def test_a_run_reclaimed_as_it_begins_records_no_coverage(db, connection, sweep, jamf, sweeping, monkeypatch) -> None:
    connection_id, scope = connection.id, collections.collection_scope

    async def reclaimed_meanwhile(*args):
        await _reclaim_the_run_on(connection_id)
        return await scope(*args)

    monkeypatch.setattr(collections, "collection_scope", reclaimed_meanwhile)
    assert not (await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)).ok
    async with another_session() as other:
        (run,) = (await other.scalars(select(Run).where(Run.mdm_connection_id == connection_id))).all()
        assert (run.status, run.coverage_scope) == ("failed", None)


async def test_a_reclaimed_sweep_that_then_fails_does_not_say_so_of_the_connection(db, connection, jamf, monkeypatch) -> None:
    """Through the real sweep, whose own handler would write `failed` over whatever the replacement left."""
    connection_id = connection.id
    ids = await _due_defaults(db, connection)

    async def replaced_and_then_fails(session):
        await _reclaim_the_run_on(connection_id)
        async with another_session() as other:
            await other.execute(update(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id).values(status="idle"))
            await other.commit()
        raise RuntimeError("the read failed")

    monkeypatch.setattr(service, "read_tenant_tier", replaced_and_then_fails)
    row = await db.get(Collection, ids["device_sweep"])
    assert not (await collections.run_one_collection(db, row, trigger=TRIGGER_SWEEP)).ok
    await db.refresh(connection)
    assert await _sync_status(db, connection) == "idle"


async def test_a_worker_that_starts_after_its_replacement_is_over_leaves_its_outcome(
    db, connection, sweep, jamf, sweeping
) -> None:
    sweep_id = sweep.id
    held = await _acquired_and_reclaimed(db, connection)
    newer = await _replace(sweep_id)
    with pytest.raises(RunReclaimed):
        await collections.run_one_collection(db, sweep, trigger=TRIGGER_MANUAL, run=held)
    assert await _outcome(sweep_id) == newer and newer[1] == "ok"


@pytest.mark.parametrize("ending", ["finishes", "is told"])
async def test_a_worker_that_wakes_after_its_replacement_is_over_leaves_its_outcome(
    db, connection, sweep, jamf, sweeping, ending
) -> None:
    sweep_id, newer = sweep.id, []

    async def stalls(run_id):
        await _stale(run_id)
        newer.append(await _replace(sweep_id))
        if ending == "is told":
            raise RunReclaimed("reclaimed mid-flight")

    sweeping.append(stalls)
    assert not (await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)).ok
    assert [await _outcome(sweep_id)] == newer and newer[0][1] == "ok"


async def test_a_worker_told_while_its_replacement_sweeps_does_not_leave_it_failed(db, connection, sweep, jamf, sweeping) -> None:
    """A worker that never started its own sweep leaves the earlier result intact throughout the replacement."""
    sweep_id = sweep.id
    sweep.last_run_status, sweep.last_run_at = "ok", datetime.now(UTC) - timedelta(days=1)
    await db.commit()
    held_id = (await _acquired_and_reclaimed(db, connection)).id  # Sync now: its run names no collection
    seen = []

    async def the_old_worker_wakes(run_id):
        async with another_session() as other:
            row, run = await other.get(Collection, sweep_id), await other.get(Run, held_id)
            with pytest.raises(RunReclaimed):
                await collections.run_one_collection(other, row, trigger=TRIGGER_MANUAL, run=run)
        seen.append((await _outcome(sweep_id))[1])

    sweeping.append(the_old_worker_wakes)
    assert (await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)).ok
    assert (seen, (await _outcome(sweep_id))[1]) == (["ok"], "ok")


async def test_a_real_attempt_reclaimed_during_a_sweep_records_failure_until_replacement_finishes(
    db, connection, sweep, jamf, sweeping
) -> None:
    """A replacement that originally read ok must still write ok over a late failure from an actual attempt."""
    sweep_id = sweep.id
    sweep.last_run_status, sweep.last_run_at = "ok", datetime.now(UTC) - timedelta(days=1)
    await db.commit()
    started, resume = asyncio.Event(), asyncio.Event()

    async def stall(run_id):
        started.set()
        await resume.wait()
        raise RunReclaimed("reclaimed mid-flight")

    async def replace(run_id):
        resume.set()
        await worker
        _, status, _, recorded_job = await _outcome(sweep_id)
        assert (status, recorded_job) == ("failed", str(job_id))

    sweeping.extend([stall, replace])
    job_id, queued = await _queue_sync(db, connection.id)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        worker = tasks.create_task(queued())
        await started.wait()
        await _reclaim_the_run_on(connection.id)
        assert (await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)).ok
    assert (await _outcome(sweep_id))[1] == "ok"


@pytest.mark.parametrize("replacement", ["succeeds", "fails", "has not ended"])
async def test_a_worker_reclaimed_before_it_could_finish_takes_back_only_its_own_marks(
    db, connection, sweep, jamf, sweeping, monkeypatch, replacement
) -> None:
    """Its outcome is on the row and its run is not yet closed. Whatever the replacement did, a success that did not stand
    is not the collection's last one."""
    sweep_id, before, finish = sweep.id, datetime.now(UTC) - timedelta(days=3), collections.finish
    sweep.last_success_at = before
    await db.commit()
    newer, first = [], []

    async def fails(run_id):
        return ConnectionSyncResult(connection_id=connection.id, ok=False, error="Jamf did not answer")

    async def stall_then_finish(session, run, **kwargs):
        if not first:
            first.append(run.id)
            await _stale(run.id)
            async with another_session() as other:
                assert await runs._reclaim_stale(other) == 1
            if replacement != "has not ended":
                newer.append(await _replace(sweep_id))
        return await finish(session, run, **kwargs)

    async def goes_well(run_id):
        return None

    sweeping.extend([goes_well, fails if replacement == "fails" else goes_well])
    monkeypatch.setattr(collections, "finish", stall_then_finish)
    await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)
    run_at, status, success_at, job_id = await _outcome(sweep_id)
    if replacement == "succeeds":
        assert (run_at, status, success_at, job_id) == newer[0] and status == "ok" and success_at == run_at
    else:
        assert (status, success_at) == ("failed", before)
        assert job_id == (newer[0][3] if newer else str(first[0]))


async def test_a_reclaimed_worker_does_not_write_the_connections_last_counts(db, connection, jamf, monkeypatch) -> None:
    """The sweep's own last write, through the real sweep: its run is replaced after the census and before that write."""
    connection_id, sync_state = connection.id, service.sync_state
    ids = await _due_defaults(db, connection)
    theirs = {"status": "idle", "device_count": 4321, "last_sync_at": datetime(2026, 1, 2, tzinfo=UTC)}

    async def replaced_first(session, conn):
        await _reclaim_the_run_on(connection_id)
        async with another_session() as other:
            await other.execute(update(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id).values(**theirs))
            await other.commit()
        await sync_state(session, conn)

    monkeypatch.setattr(service, "sync_state", replaced_first)
    row = await db.get(Collection, ids["device_sweep"])
    assert not (await collections.run_one_collection(db, row, trigger=TRIGGER_SWEEP)).ok
    async with another_session() as other:
        state = await other.get(MdmSyncState, connection_id)
        assert {name: getattr(state, name) for name in theirs} == theirs


# --- one lock order: the run, then its collection ------------------------------------------


async def test_a_reclaim_and_the_outcome_it_races_do_not_block_each_other(
    db, connection, sweep, jamf, sweeping, monkeypatch
) -> None:
    """The reclaim has the run and is about to mark the collection when the worker comes to record its outcome. Taken in
    the other order each would hold what the other waits for, and the database would end one with an error."""
    sweep_id, mark, reclaiming = sweep.id, runs._mark_collections_reclaimed, []
    has_the_run = asyncio.Event()

    async def mark_once_the_worker_waits(session, reclaimed, *, error):
        has_the_run.set()
        await _a_session_waits()
        await mark(session, reclaimed, error=error)

    async def reclaim():
        async with another_session() as other:
            return await runs._reclaim_stale(other)

    async def is_reclaimed_now(run_id):
        await _stale(run_id)
        reclaiming.append(asyncio.create_task(reclaim()))
        async with asyncio.timeout(10):
            await has_the_run.wait()

    sweeping.append(is_reclaimed_now)
    monkeypatch.setattr(runs, "_mark_collections_reclaimed", mark_once_the_worker_waits)
    result = await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)
    async with asyncio.timeout(10):
        assert (result.ok, await reclaiming[0]) == (False, 1)
    assert (await _outcome(sweep_id))[1:3] == ("failed", None)


@pytest.mark.parametrize("first", ["the outcome", "the delete"])
async def test_a_collection_deleted_as_its_sweep_ends_leaves_the_run_closed(
    db, connection, sweep, jamf, sweeping, monkeypatch, first
) -> None:
    sweep_id, hold, deleting, ran = sweep.id, collections._hold_collection, [], []

    async def delete():
        async with another_session() as other:
            commit = other.commit

            async def commit_once_the_worker_waits():
                await other.flush()
                if first == "the delete":
                    has_both.set()
                    await _a_session_waits()
                await commit()

            other.commit = commit_once_the_worker_waits
            await collections_api.delete_collection(sweep_id, other)

    has_both = asyncio.Event()

    async def is_deleted_now(run_id):
        ran.append(run_id)
        if first == "the delete":
            deleting.append(asyncio.create_task(delete()))
            async with asyncio.timeout(10):
                await has_both.wait()

    async def hold_as_the_delete_waits(session, collection_id):
        if first == "the outcome" and not deleting:
            deleting.append(asyncio.create_task(delete()))
            await _a_session_waits()
        return await hold(session, collection_id)

    sweeping.append(is_deleted_now)
    monkeypatch.setattr(collections, "_hold_collection", hold_as_the_delete_waits)
    assert (await collections.run_one_collection(db, sweep, trigger=TRIGGER_SWEEP)).ok
    async with asyncio.timeout(10):
        await deleting[0]
    async with another_session() as other:
        assert (await other.get(Run, ran[0])).status == "succeeded"
        assert await other.get(Collection, sweep_id) is None


async def test_a_sync_now_whose_only_sweep_is_deleted_as_it_loses_a_mac_keeps_its_result(
    db, connection, sweep, jamf, monkeypatch
) -> None:
    """A Mac that could not be recorded rolls the session back, and there is no row left to read the collection from."""
    sweep_id, connection_id = sweep.id, connection.id
    held = (await runs.acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_SWEEP)).run

    async def deleted_and_rolled_back(session, conn, *, run, **kwargs):
        async with asyncio.timeout(10), another_session() as other:
            await collections_api.delete_collection(sweep_id, other)
        await session.execute(
            text("SELECT 1")
        )  # a rollback expires what the session holds only where there is something to roll back
        await session.rollback()
        await session.refresh(conn)
        return ConnectionSyncResult(connection_id=connection_id, ok=True, device_count=2, devices_failed=1)

    monkeypatch.setattr(collections, "sweep_jamf_connection", deleted_and_rolled_back)
    result = await collections.run_enabled_collections(db, connection, trigger=TRIGGER_MANUAL, run=held)
    assert (result.ok, result.devices_failed, result.collection_id) == (True, 1, sweep_id)
