# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""Catch-up claims keep one owner, are made with their run, and leave due what did not run."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.api import collections as collections_api
from app.api.collections import list_connection_collections, update_collection
from app.core import runs
from app.core.database import session_for_tenant
from app.core.runs import LOCK_CATALOG, AcquisitionBusy
from app.core.scheduling import ScheduleError, next_due
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.main import Jobs
from app.mdm import collections
from app.mdm.collections import apply_schedule, schedule_of
from app.mdm.service import ConnectionSyncResult
from app.models.schema import Collection, EventOutbox, MdmConnection, PostureSnapshot, Run
from app.schemas.collections import CollectionUpdate
from tests.test_collections import claim_all, connection, only_on, pytestmark  # noqa: F401
from tests.test_reclaimed_runs_db import _a_session_waits

pytestmark = pytestmark
NOW = datetime(2026, 10, 7, 16, tzinfo=UTC)
FIRST_DUE = datetime(2026, 10, 1, 2, tzinfo=UTC)


@pytest.fixture(autouse=True)
def mine(connection, monkeypatch):
    # Whatever a test did, the process accepts runs again after it.
    for name, lifted in (("_stopping", False), ("_held", {}), ("_ending", {})):
        monkeypatch.setattr(runs, name, lifted)
    return only_on(monkeypatch, connection.id)


async def due_rows(db, connection, count=1):
    rows = [
        Collection(
            mdm_connection_id=connection.id,
            name=f"catch-up {n}",
            kind="catalog",
            enabled=True,
            sections=[],
            frequency="daily",
            timezone="UTC",
            at_hour=2,
            at_minute=0,
            next_due_at=FIRST_DUE,
        )
        for n in range(count)
    ]
    db.add_all(rows)
    await db.commit()
    return rows


async def beside(collection_id, **values):
    """Written by another process, or a request."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
        await other.execute(update(Collection).where(Collection.id == collection_id).values(**values))
        await other.commit()


def outcome(at, ended="ok", trigger="manual", **more):
    success = {"last_success_at": at} if ended == "ok" else {}
    return {
        "last_run_at": at,
        "last_run_status": ended,
        "last_run_summary": {"jobId": "a run", "trigger": trigger},
        **success,
        **more,
    }


@pytest.fixture
def ran(monkeypatch):
    """Runs that claim as `acquire` does and read nothing: (collection, occurrence), in order. `ran.then` is awaited in each."""

    class Ran(list):
        async def then(self, collection_id):
            pass

    ran = Ran()

    async def run(session, collection, *, due_at, claim, **kwargs):
        await claim()
        await session.commit()
        ran.append((collection.id, due_at))
        await ran.then(collection.id)
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "run_one_collection", run)
    return ran


async def untouched(db, row):
    """Still due as it was, with no run."""
    await db.refresh(row)  # a rollback expires it
    began = await db.scalar(select(func.count(Run.id)).where(Run.mdm_connection_id == row.mdm_connection_id))
    return (row.next_due_at, row.last_claimed_at, began) == (FIRST_DUE, None, 0)


async def test_competing_claimers_share_one_latest_occurrence(db, connection):
    (row,) = await due_rows(db, connection)

    async def claim():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            return [(c.id, due) for c, due in await claim_all(session, connection.id, NOW)]

    results = await asyncio.gather(claim(), claim())
    assert [value for result in results for value in result] == [(row.id, datetime(2026, 10, 7, 2, tzinfo=UTC))]
    await db.refresh(row)
    assert row.next_due_at == datetime(2026, 10, 8, 2, tzinfo=UTC)


async def test_two_tickers_run_each_collection_once(db, connection, read):
    ids = [row.id for row in await due_rows(db, connection, 3)]

    async def tick():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session, asyncio.timeout(10):
            await collections.tick_tenant(session, NOW)

    await asyncio.gather(tick(), tick())
    await tick()  # for one that both found the lock held for
    assert sorted(read) == ids
    served = select(Run.collection_id, Run.window_start).where(Run.mdm_connection_id == connection.id)
    assert sorted((await db.execute(served)).all()) == [(n, datetime(2026, 10, 7, 2, tzinfo=UTC)) for n in ids]


async def test_one_that_loses_the_lock_as_it_starts_stays_due(db, connection, before_its_run):
    """Judged free, and a run by hand is there first. The claim goes with the run that was not to be."""
    (row,) = await due_rows(db, connection)

    async def by_hand(session, holder, collection_id):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            taken = await runs.acquire(
                other, await other.get(MdmConnection, holder.id), trigger="manual", lock_class=LOCK_CATALOG
            )
            assert taken.started

    before_its_run(by_hand)
    assert [result.skipped for result in await collections.tick_tenant(db, NOW)] == [True]
    await db.refresh(row)
    assert (row.next_due_at, row.last_claimed_at) == (FIRST_DUE, None)


async def test_one_whose_run_cannot_start_stays_due_and_the_next_is_tried(db, connection, monkeypatch):
    rows = await due_rows(db, connection, 2)
    ids, tried = [row.id for row in rows], []

    async def busy(session, holder, *, collection_id, **kwargs):
        tried.append(collection_id)
        raise AcquisitionBusy(holder.id, LOCK_CATALOG)

    monkeypatch.setattr(collections, "acquire", busy)
    results = await collections.tick_tenant(db, NOW)
    assert tried == ids
    assert len(results) == 2 and all(not result.ok for result in results)
    assert [await untouched(db, row) for row in rows] == [True, True]


@pytest.mark.parametrize("ending", [asyncio.CancelledError, RuntimeError])
async def test_a_tick_that_ends_early_leaves_the_rest_due(db, connection, ran, ending):
    """A server that stops, or an error nobody expected, in the middle of one collection. The one that was running has had its
    turn; the one behind it has not, and the next tick runs it for the same occurrence rather than a day later."""
    first, second = [row.id for row in await due_rows(db, connection, 2)]

    async def end(collection_id):
        if collection_id == first:
            raise ending

    ran.then = end
    due = datetime(2026, 10, 7, 2, tzinfo=UTC)
    with pytest.raises(ending):
        await collections.tick_tenant(db, NOW)
    await db.rollback()
    assert ran == [(first, due)]

    await collections.tick_tenant(db, NOW + timedelta(minutes=1))
    assert ran == [(first, due), (second, due)]


async def test_a_collection_changed_while_it_waits_is_run_as_it_now_reads(db, connection, ran):
    """Its turn can come hours after the tick began. One switched off, moved or run by hand in the meantime is not run on the
    old terms."""
    rows = await due_rows(db, connection, 5)  # held, so the session would hand back what it remembers of them
    first, off, moved, by_hand, last = [row.id for row in rows]
    later, earlier = datetime(2026, 10, 9, 5, tzinfo=UTC), NOW - timedelta(hours=3)

    async def change(collection_id):
        if collection_id == first:
            await beside(off, enabled=False)
            await beside(moved, next_due_at=later, at_hour=5)
            await beside(by_hand, **outcome(earlier))

    ran.then = change
    await collections.tick_tenant(db, NOW)
    assert [collection_id for collection_id, _ in ran] == [first, last]
    for row in rows:
        await db.refresh(row)
    assert (rows[1].next_due_at, rows[2].next_due_at) == (FIRST_DUE, later)
    assert (rows[3].last_run_status, rows[3].last_run_summary["jobId"]) == ("ok", "a run")


async def test_each_claim_is_made_by_the_clock_of_its_turn(db, connection, monkeypatch, ran):
    """The first runs from 08:00 to 11:01. The hourly one behind it then serves 10:18, not 07:18; is due next at 11:18, not in
    the past; and is not held to a rate floor that passed hours ago."""
    first, second = await due_rows(db, connection, 2)
    second.frequency, second.at_minute = "hourly", 18
    second.last_run_at = datetime(2026, 10, 7, 7, 50, tzinfo=UTC)
    await db.commit()
    clock = [datetime(2026, 10, 7, 8, tzinfo=UTC)]

    async def take_three_hours(collection_id):
        clock[0] = datetime(2026, 10, 7, 11, 1, tzinfo=UTC)

    ran.then = take_three_hours
    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    await collections.tick_tenant(db)
    assert ran == [
        (first.id, datetime(2026, 10, 7, 2, tzinfo=UTC)),
        (second.id, datetime(2026, 10, 7, 10, 18, tzinfo=UTC)),
    ]
    await db.refresh(second)
    assert second.next_due_at == datetime(2026, 10, 7, 11, 18, tzinfo=UTC)


RECENT = {"kind": "recent_activity", "sections": ["general"], "frequency": "quarter_hourly"}
AHEAD = {"last_success_at": datetime(2028, 1, 1, tzinfo=UTC)}  # recorded while the server's clock was ahead


@pytest.mark.parametrize(
    ("scope", "minute", "wrote", "runs_again"),
    [
        ({}, 180, {}, False),
        ({}, 180, {"ended": "failed"}, True),
        ({}, 180, {"ended": "failed", **AHEAD}, True),
        ({}, 265, {}, False),  # inside the rate floor
        (RECENT, 271, {}, False),  # which these do not have
        (RECENT, 271, {"ended": "failed"}, True),
        (RECENT, 271, {"trigger": "sweep"}, True),  # the run for 04:15, which began after 04:30
        (
            RECENT,
            271,
            {"ended": "failed", "last_success_at": datetime(2026, 10, 7, 4, 30, 1, tzinfo=UTC)},
            True,
        ),  # and one by hand
    ],
)
async def test_a_collection_run_while_it_waited(db, connection, monkeypatch, ran, scope, minute, wrote, runs_again):
    """Due at 02:00, or at 04:30 where every quarter hour, run at that minute, and reached at 04:32. By hand, what was due has
    been read, and the row keeps that run's outcome, unless that run failed."""
    first, second = await due_rows(db, connection, 2)
    for field, value in scope.items():
        setattr(second, field, value)
    await db.commit()
    clock = [datetime(2026, 10, 7, 2, 1, tzinfo=UTC)]
    written = outcome(datetime(2026, 10, 7, tzinfo=UTC) + timedelta(minutes=minute), **wrote)

    async def run_meanwhile(collection_id):
        if collection_id == first.id:
            clock[0] = datetime(2026, 10, 7, 4, 32, tzinfo=UTC)
            await beside(second.id, **written)

    ran.then = run_meanwhile
    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    await collections.tick_tenant(db)
    assert (second.id in dict(ran)) is runs_again
    await db.refresh(second)
    assert second.next_due_at == (datetime(2026, 10, 7, 4, 45, tzinfo=UTC) if scope else datetime(2026, 10, 8, 2, tzinfo=UTC))
    assert (second.last_run_status, second.last_run_summary) == (written["last_run_status"], written["last_run_summary"])


@pytest.mark.parametrize(("frequency", "hour"), [("daily", 2), ("hourly", 16)])
async def test_one_that_just_failed_by_hand_keeps_its_turn_until_its_rate_floor_passes(db, connection, ran, frequency, hour):
    """Tried by hand at 15:55: not at 16:00, when that is five minutes ago, and at 16:10 for the latest time it was due. An
    hourly one is due again at 16:00, after that run, and had been waiting before it."""
    (row,) = await due_rows(db, connection)
    row.frequency = frequency
    await db.commit()
    await beside(row.id, **outcome(NOW - timedelta(minutes=5), "failed"))
    await collections.tick_tenant(db, NOW)
    assert ran == [] and await untouched(db, row) and row.last_run_status == "failed"
    await collections.tick_tenant(db, NOW + timedelta(minutes=10))
    assert ran == [(row.id, datetime(2026, 10, 7, hour, tzinfo=UTC))]


async def test_a_run_by_hand_that_ended_during_the_read_is_not_yet_to_come(db, connection, monkeypatch):
    """The row the read waited for holds a run that began after it was asked for."""
    (row,) = await due_rows(db, connection)
    clock, execute = [NOW], db.execute

    async def slow(*args, **kwargs):
        monkeypatch.setattr(db, "execute", execute)
        await beside(row.id, **outcome(NOW + timedelta(seconds=5)))
        clock[0] = NOW + timedelta(seconds=10)
        return await execute(*args, **kwargs)

    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    monkeypatch.setattr(db, "execute", slow)
    assert await collections.claim_due(db, row.id) is None
    await db.refresh(row)
    assert (row.last_run_status, row.last_run_summary["jobId"]) == ("ok", "a run")
    assert row.next_due_at == datetime(2026, 10, 8, 2, tzinfo=UTC)


async def test_a_catalog_with_a_run_in_flight_stays_due(db, connection):
    (row,) = await due_rows(db, connection)
    held = await runs.acquire(db, connection, trigger="manual", lock_class=LOCK_CATALOG, collection_id=row.id)
    assert held.started
    assert await collections.claim_due(db, row.id, NOW) is None
    await runs.finish(db, held.run, ok=False, error="ended")
    assert await collections.claim_due(db, row.id, NOW) is not None


@pytest.mark.parametrize("ends", ["as it is judged", "as its run is acquired"])
async def test_a_run_by_hand_that_ends_after_the_row_was_read_counts(db, connection, monkeypatch, ends):
    """The scheduled run would take the lock the run by hand had just let go, and read it all again."""
    (row,) = await due_rows(db, connection)
    step = "active_run" if ends == "as it is judged" else "acquire"
    real = getattr(collections, step)

    async def after_the_run_by_hand(*args, **kwargs):
        await beside(row.id, **outcome(NOW))
        return await real(*args, **kwargs)

    monkeypatch.setattr(collections, step, after_the_run_by_hand)
    assert await collections.tick_tenant(db, NOW) == []
    assert await untouched(db, row)
    monkeypatch.setattr(collections, step, real)
    assert await collections.tick_tenant(db, NOW + timedelta(minutes=1)) == []
    await db.refresh(row)
    assert (row.next_due_at, row.last_run_status) == (datetime(2026, 10, 8, 2, tzinfo=UTC), "ok")


async def test_a_paused_collection_is_marked_once_a_tick(db, connection, monkeypatch, mine, ran):
    """Hourly, and the sweep behind it takes three hours."""
    paused, _ = await due_rows(db, connection, 2)
    paused.frequency = "hourly"
    name = f"retired {uuid.uuid4().hex[:8]}"
    other = MdmConnection(name=name, provider="jamf", base_url="https://retired.example", is_active=False)
    db.add(other)
    await db.flush()
    paused.mdm_connection_id = other.id
    await db.commit()
    mine.add(other.id)
    clock = [datetime(2026, 10, 7, 8, 30, tzinfo=UTC)]

    async def take_three_hours(collection_id):
        clock[0] = datetime(2026, 10, 7, 11, 30, tzinfo=UTC)

    ran.then = take_three_hours
    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    try:
        await collections.tick_tenant(db)
        await db.refresh(paused)
        assert len(ran) == 1
        assert (paused.last_run_status, paused.last_claimed_at) == ("skipped", datetime(2026, 10, 7, 8, 30, tzinfo=UTC))
    finally:
        await db.rollback()
        await db.delete(other)
        await db.commit()


@pytest.mark.parametrize("step", ["active_run", "_paused_now", "acquire"])
async def test_a_stop_that_begins_before_a_run_does_spends_no_turn(db, connection, monkeypatch, step):
    """A run entered now would be ended at once, and its occurrence with it."""
    rows, real, reached = await due_rows(db, connection, 2), getattr(collections, step), []

    async def stop(*args, **kwargs):
        reached.append(step)
        monkeypatch.setattr(runs, "_stopping", True)
        return await real(*args, **kwargs)

    monkeypatch.setattr(collections, step, stop)
    assert await collections.tick_tenant(db, NOW) == []
    assert await collections.tick_tenant(db, NOW + timedelta(minutes=1)) == []
    assert reached == [step], "the second is not tried"
    assert [await untouched(db, row) for row in rows] == [True, True]


async def test_a_stop_that_begins_as_a_skip_is_recorded_spends_no_turn(db, connection, monkeypatch):
    rows, real = await due_rows(db, connection, 2), collections._record_skip
    connection.is_active = False
    await db.commit()

    async def record(*args):
        written = await real(*args)
        monkeypatch.setattr(runs, "_stopping", True)
        return written

    monkeypatch.setattr(collections, "_record_skip", record)
    assert await collections.tick_tenant(db, NOW) == []
    assert [await untouched(db, row) for row in rows] == [True, True]
    assert rows[0].last_run_status is None


async def test_a_stop_that_begins_in_the_claim_spends_no_turn(db, connection, monkeypatch):
    """The UPDATE can wait for the row, and the server be told to stop meanwhile. The commit is next."""
    rows, real = await due_rows(db, connection, 2), db.scalar

    async def scalar(statement, *args, **kwargs):
        value = await real(statement, *args, **kwargs)
        if getattr(statement, "is_update", False):
            assert value is not None
            monkeypatch.setattr(runs, "_stopping", True)
        return value

    monkeypatch.setattr(db, "scalar", scalar)
    assert await collections.tick_tenant(db, NOW) == []
    monkeypatch.setattr(db, "scalar", real)
    await db.commit()
    assert [await untouched(db, row) for row in rows] == [True, True]


@pytest.mark.parametrize(
    "comes", ["before the commit lands", "after the first stop gave up", "before its answer", "in the first log line"]
)
async def test_a_stop_that_comes_as_a_run_starts_closes_it(db, connection, monkeypatch, comes):
    """Committed with its claim, and entered by nobody yet: left running, it would hold its connection for five minutes."""
    (row,) = await due_rows(db, connection)
    reached, claimed, entries, real, enter = asyncio.Event(), [], [], collections.acquire, collections.entered
    landing = asyncio.Event()

    async def acquire(session, holder, *, claim, **kwargs):
        async def noted():
            await claim()
            claimed.append(True)

        return await real(session, holder, claim=noted, **kwargs)

    def entered(run):
        entries.append(run)
        return enter(run)

    async def forever(*args, **kwargs):
        reached.set()
        await asyncio.Event().wait()

    @runs.ends_at_stop
    async def tick():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            commit = session.commit

            async def slow():
                if not claimed or reached.is_set():
                    return await commit()
                if comes == "before its answer":
                    await commit()
                reached.set()
                await landing.wait()
                if comes != "before its answer":
                    await commit()

            if comes != "in the first log line":
                monkeypatch.setattr(session, "commit", slow)
            await collections.tick_tenant(session, NOW)

    monkeypatch.setattr(collections, "acquire", acquire)
    monkeypatch.setattr(collections, "entered", entered)
    if comes == "in the first log line":
        monkeypatch.setattr(runs, "log", forever)
    ticking = asyncio.create_task(tick())
    await asyncio.wait_for(reached.wait(), 10)
    if comes == "after the first stop gave up":
        settle = runs._STOP_SETTLE_SECONDS
        monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.2)
        assert await runs.stop_held_runs() == 0
        await asyncio.sleep(0.4)  # the server finishes the requests it has, for as long as they take, and stops again
        monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", settle)
    asyncio.get_running_loop().call_later(0.1, landing.set)
    assert await runs.stop_held_runs() == 1
    await asyncio.wait_for(ticking, 5)  # and reports nothing to the scheduler
    runs.allow_runs()
    assert entries == []
    ended = select(Run.status, Run.window_start).where(Run.collection_id == row.id)
    assert (await db.execute(ended)).all() == [("interrupted", datetime(2026, 10, 7, 2, tzinfo=UTC))]


async def test_a_run_whose_start_fails_is_not_held(db, connection, monkeypatch):
    """The failure is the one to hear of, though the row can no longer be read."""
    await due_rows(db, connection)

    async def fails(session, run, *args, **kwargs):
        await session.execute(select(1))
        await session.rollback()  # which expires the run
        raise RuntimeError("no room for the log line")

    monkeypatch.setattr(runs, "log", fails)
    with pytest.raises(RuntimeError, match="no room"):
        await collections.tick_tenant(db, NOW)
    assert not runs._held


@pytest.mark.parametrize("another", [None, "ahead of the scheduler's", "behind it"])
async def test_a_tick_whose_commit_is_answered_after_the_whole_stop_ends_quietly(db, connection, monkeypatch, caplog, another):
    """The commit landed and its run was closed. The scheduler's shutdown cancels the tick that still waits for the answer.
    Somebody else's cancellation still escapes, though it comes in the same step of the loop."""
    (row,) = await due_rows(db, connection)
    ticks, reached, answer = [], asyncio.Event(), asyncio.Event()

    @runs.ends_at_stop
    async def tick():
        ticks.append(asyncio.current_task())
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            commit = session.commit

            async def unanswered():
                await commit()
                if runs._held:
                    reached.set()
                    await answer.wait()

            monkeypatch.setattr(session, "commit", unanswered)
            await collections.tick_tenant(session, NOW)

    scheduler = AsyncIOScheduler(executors={"default": Jobs()})
    scheduler.add_job(tick, next_run_time=datetime.now(UTC))
    scheduler.start()
    await asyncio.wait_for(reached.wait(), 10)
    monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.1)
    scheduler.pause()
    assert [await runs.stop_held_runs(), await runs.stop_held_runs()] == [1, 0]
    loop = asyncio.get_running_loop()
    if another == "ahead of the scheduler's":
        loop.call_soon_threadsafe(ticks[0].cancel)
    scheduler.shutdown()  # which it does on the loop's next step
    if another == "behind it":
        loop.call_soon_threadsafe(ticks[0].cancel)
    await asyncio.sleep(0.01)
    assert ticks[0].cancelling() == (4 if another else 3)
    answer.set()
    await asyncio.wait([ticks[0]], timeout=5)
    said = [record for record in caplog.records if record.name.startswith("apscheduler") and record.levelname == "ERROR"]
    assert ticks[0].done() and bool(said) is bool(another)
    assert (await db.scalars(select(Run.status).where(Run.collection_id == row.id))).all() == ["interrupted"]


@pytest.mark.parametrize("answered", ["before the scheduler stops", "after"])
async def test_the_applications_stop_spends_no_turn_of_a_tick_waiting_in_its_claim(db, connection, read, answered):
    """Its shutdown, step by step, with another session holding the row: the tick holds no run yet for the first stop to end."""
    (row,) = await due_rows(db, connection)

    async def tick():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            await collections.tick_tenant(session, NOW)

    scheduler = AsyncIOScheduler(executors={"default": Jobs()})
    scheduler.add_job(runs.ends_at_stop(tick), next_run_time=datetime.now(UTC))
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
        await other.execute(select(Collection.id).where(Collection.id == row.id).with_for_update(key_share=True))
        scheduler.start()
        await _a_session_waits()
        scheduler.pause()
        await runs.stop_held_runs()
        if answered != "after":
            await other.commit()
            await asyncio.sleep(0.05)
        scheduler.shutdown()
        await other.commit()
        await asyncio.sleep(0.05)
    runs.allow_runs()
    assert read == [] and await untouched(db, row)


@pytest.fixture
def before_its_run(monkeypatch):
    """Something that happens once, after a collection was judged and before its run is acquired."""

    def happens(first):
        real = collections.acquire

        async def acquire(session, holder, **kwargs):
            monkeypatch.setattr(collections, "acquire", real)
            await first(session, holder, kwargs["collection_id"])
            return await real(session, holder, **kwargs)

        monkeypatch.setattr(collections, "acquire", acquire)

    return happens


@pytest.fixture
def read(monkeypatch):
    """Catalog runs that are all real but for asking Jamf: the collections they were for."""
    read = []

    async def catalog(session, holder, *, collection_id, **kwargs):
        read.append(collection_id)
        await asyncio.sleep(0.01)
        return ConnectionSyncResult(connection_id=holder.id, ok=True, collection_id=collection_id)

    monkeypatch.setattr(collections, "run_jamf_catalog", catalog)
    return read


async def test_a_collection_deleted_as_its_run_starts_holds_up_no_other(db, connection, before_its_run, read):
    _, second = [row.id for row in await due_rows(db, connection, 2)]

    async def deleted(session, holder, collection_id):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(delete(Collection).where(Collection.id == collection_id))
            await other.commit()

    before_its_run(deleted)
    results = await collections.tick_tenant(db, NOW)
    assert read == [second] and [result.collection_id for result in results] == [second]


async def test_a_failure_inside_a_run_is_not_taken_for_its_deletion(db, connection, monkeypatch):
    await due_rows(db, connection)

    async def fails(session, holder, *, collection_id, **kwargs):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(delete(Collection).where(Collection.id == collection_id))
            await other.commit()
        raise IntegrityError("INSERT", {}, Exception("another table's"))

    monkeypatch.setattr(collections, "run_jamf_catalog", fails)
    with pytest.raises(IntegrityError):
        await collections.tick_tenant(db, NOW)
    await db.rollback()


async def test_a_run_reads_its_connection_as_it_stands_once_it_has_the_lock(db, connection, monkeypatch, before_its_run):
    """An edit of the connection holds its row, and the run's INSERT waits for it."""
    await due_rows(db, connection)
    asked = []

    async def catalog(session, holder, **kwargs):
        asked.append(holder.base_url)
        return ConnectionSyncResult(connection_id=holder.id, ok=True)

    async def edited(session, holder, collection_id):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(update(MdmConnection).where(MdmConnection.id == holder.id).values(base_url="https://new.example"))
            await other.commit()

    before_its_run(edited)
    monkeypatch.setattr(collections, "run_jamf_catalog", catalog)
    await collections.tick_tenant(db, NOW)
    assert asked == ["https://new.example"]


@pytest.mark.parametrize(
    ("kind", "deleted"), [("catalog", False), ("recent_activity", False), ("recent_activity", True)], ids=str
)
async def test_a_connection_made_inactive_once_a_run_has_the_lock_is_not_read(db, connection, monkeypatch, read, kind, deleted):
    """With a new address in the same save. The run closes with the reason, and alarms nobody; its collection records no
    attempt, and the fleet's history no point: neither kind is a full sweep."""
    (row,) = await due_rows(db, connection)
    row.kind = kind
    await db.commit()
    real, finish, jobs = collections.acquire, collections.finish, []

    async def poll(session, holder, *, collection_id, **kwargs):
        read.append(collection_id)
        return ConnectionSyncResult(connection_id=holder.id, ok=True, collection_id=collection_id)

    async def then_inactive(session, holder, **kwargs):
        acquisition = await real(session, holder, **kwargs)
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            new = {"is_active": False, "base_url": "https://new.example"}
            await other.execute(update(MdmConnection).where(MdmConnection.id == holder.id).values(**new))
            await other.commit()
        jobs.append(acquisition.run.id)
        return acquisition

    async def after_its_deletion(*args, **kwargs):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            await other.execute(delete(Collection).where(Collection.id == row.id))
            await other.commit()
        return await finish(*args, **kwargs)

    if deleted:
        monkeypatch.setattr(collections, "finish", after_its_deletion)
    monkeypatch.setattr(collections, "sweep_jamf_connection", poll)
    monkeypatch.setattr(collections, "acquire", then_inactive)
    assert [result.ok for result in await collections.tick_tenant(db, NOW)] == [False]
    assert read == []
    (job,) = jobs
    status, error, of = (await db.execute(select(Run.status, Run.error, Run.collection_id).where(Run.id == job))).one()
    assert status == "failed" and "is inactive" in error and (of is None) is deleted
    alarms = EventOutbox.event_type == "run.failed", EventOutbox.payload["jobID"].astext == str(job)
    assert await db.scalar(select(func.count(EventOutbox.id)).where(*alarms)) == 0
    assert await db.scalar(select(func.count(PostureSnapshot.id)).where(PostureSnapshot.full_sweep_run_id == job)) == 0
    if deleted:
        return
    # Nor is it a window that failed: the daily report counts none, and the first poll to be made reads the usual one.
    assert await db.scalar(select(Run.coverage_scope["kind"].astext).where(Run.id == job)) is None
    if kind == "recent_activity":
        assert (await collections.collection_scope(db, row, NOW))["start"] == (NOW - timedelta(minutes=17)).isoformat()
    await db.refresh(row)
    assert (row.last_run_at, row.last_run_status) == (None, None)


async def test_a_connection_retired_as_a_run_starts_is_not_read(db, connection, monkeypatch, read):
    """The retirement holds the connection's row, sees no run, and commits while the INSERT waits for it."""
    (row,) = await due_rows(db, connection)
    real = collections.acquire

    async def during_the_retirement(session, holder, **kwargs):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            this = MdmConnection.id == holder.id
            await other.execute(select(MdmConnection.id).where(this).with_for_update())
            starting = asyncio.create_task(real(session, holder, **kwargs))
            await _a_session_waits()
            await other.execute(update(MdmConnection).where(this).values(is_active=False))
            await other.commit()
            return await starting

    monkeypatch.setattr(collections, "acquire", during_the_retirement)
    assert await collections.tick_tenant(db, NOW) == []
    assert read == [] and await untouched(db, row)


async def test_a_row_read_again_before_the_claim_is_still_not_the_one_judged(db, connection, before_its_run, read):
    """The acquisition reclaims stale runs first, and reads the collections it marks into this same instance."""
    (row,) = await due_rows(db, connection)

    async def reclaimed(session, holder, collection_id):
        await beside(collection_id, **outcome(NOW, "failed"))
        await session.refresh(await session.get(Collection, collection_id))

    before_its_run(reclaimed)
    assert await collections.tick_tenant(db, NOW) == []
    assert read == [] and await untouched(db, row)


@pytest.mark.parametrize("lost", ["the lock", "the row", "a skip"])
async def test_a_lost_turn_holds_nothing_while_the_next_is_judged(db, connection, monkeypatch, before_its_run, read, lost):
    """What an acquisition looked at can stay locked until its transaction ends."""
    first, _ = await due_rows(db, connection, 2)
    if lost == "a skip":  # inside the rate floor
        first.last_run_at, first.last_run_status = NOW - timedelta(minutes=5), "ok"
    await db.commit()
    judge, look, open_at, first_id = collections.claim_due, collections.active_run, [], first.id

    async def renamed_meanwhile(*args):
        await beside(first_id, name="renamed")
        return await look(*args)

    async def gone(session, holder, collection_id):
        if lost == "the row":
            await beside(collection_id, name="renamed")
            return
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            taken = await runs.acquire(
                other, await other.get(MdmConnection, holder.id), trigger="manual", lock_class=LOCK_CATALOG
            )
            assert taken.started

    async def claim_due(session, collection_id, now):
        open_at.append(session.in_transaction())
        return await judge(session, collection_id, now) if collection_id == first_id else None

    if lost == "a skip":
        monkeypatch.setattr(collections, "active_run", renamed_meanwhile)
    else:
        before_its_run(gone)
    monkeypatch.setattr(collections, "claim_due", claim_due)
    await collections.tick_tenant(db, NOW)
    assert read == [] and len(open_at) == 2 and open_at[1] is False


# A zone its files lack, a frequency from a newer version, and a run after the last date there is.
UNREADABLE = [
    {"timezone": "Nowhere/Zone"},
    {"frequency": "fortnightly"},
    {"frequency": "every_n_days", "interval_n": 500_000_000},
]


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("unreadable", UNREADABLE)
async def test_a_schedule_this_server_cannot_read_holds_up_no_other(db, connection, ran, caplog, unreadable, held):
    first, second = await due_rows(db, connection, 2)
    await beside(first.id, **unreadable)
    if held:  # by a sweep, which the second, a catalog, does not wait for
        await beside(first.id, kind="device_sweep")
        assert (await runs.acquire(db, connection, trigger="manual")).started
    await collections.tick_tenant(db, NOW)
    assert ran == [(second.id, datetime(2026, 10, 7, 2, tzinfo=UTC))]
    await db.refresh(first)
    assert (first.next_due_at, first.last_claimed_at) == (FIRST_DUE, None)
    assert ("cannot read its schedule" in caplog.text) is not held


async def test_saving_a_waiting_collection_keeps_its_turn(db, connection):
    """The editor sends every field, so what counts is whether when it runs has changed: a minute never set and minute 0
    are the same time."""
    (row,) = await due_rows(db, connection)
    due, row.at_minute = row.next_due_at, None
    await db.commit()
    same = {"frequency": "daily", "timezone": "UTC", "at_hour": 2, "at_minute": 0, "enabled": True}
    saved = await update_collection(row.id, CollectionUpdate(name="renamed", **same), db)
    assert (saved.name, saved.next_due_at) == ("renamed", due)

    # Weekly, on the day the daily one would run next: the same next time, and not the same schedule.
    day = next_due(schedule_of(row), datetime.now(UTC)).weekday()
    saved = await update_collection(row.id, CollectionUpdate(**{**same, "frequency": "weekly", "weekday": day}), db)
    assert saved.next_due_at > datetime.now(UTC)


async def test_a_save_as_the_time_comes_keeps_it(db, connection, monkeypatch):
    """Begun a moment before 02:00 and worked out a moment after."""
    (row,) = await due_rows(db, connection)
    due = row.next_due_at
    clock = iter([due - timedelta(milliseconds=1), due + timedelta(milliseconds=1)])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(clock)

    monkeypatch.setattr(collections_api, "datetime", Clock)
    saved = await update_collection(row.id, CollectionUpdate(name="renamed"), db)
    assert saved.next_due_at == due


@pytest.mark.parametrize("unreadable", UNREADABLE)
async def test_a_schedule_this_server_cannot_read_is_put_right_by_saving_one_it_can(db, connection, unreadable):
    """The tick cannot claim it, so it stays due."""
    (row,) = await due_rows(db, connection)
    await db.execute(update(Collection).where(Collection.id == row.id).values(**unreadable))
    await db.commit()
    await db.refresh(row)
    if unreadable.get("frequency") != "fortnightly":  # which the list cannot answer with
        (listed,) = await list_connection_collections(connection.id, db)
        assert listed.id == row.id, "the page lists it, to be edited there"
    good = {"frequency": "daily", "timezone": "UTC", "at_hour": 2, "at_minute": 0}
    saved = await update_collection(row.id, CollectionUpdate(**good), db)
    assert saved.next_due_at > datetime.now(UTC)


async def test_switching_a_waiting_collection_off_gives_up_its_turn(db, connection):
    (row,) = await due_rows(db, connection)
    await update_collection(row.id, CollectionUpdate(enabled=False), db)
    saved = await update_collection(row.id, CollectionUpdate(enabled=True), db)
    assert saved.next_due_at > datetime.now(UTC)


async def test_saving_puts_right_a_time_set_by_a_clock_that_was_ahead(db, connection):
    (row,) = await due_rows(db, connection)
    row.next_due_at = datetime.now(UTC) + timedelta(days=1000)
    await db.commit()
    saved = await update_collection(row.id, CollectionUpdate(name="saved again"), db)
    assert saved.next_due_at < datetime.now(UTC) + timedelta(days=2)


async def test_an_interval_with_no_run_after_the_next_is_refused(db, connection):
    (row,) = await due_rows(db, connection)
    with pytest.raises(HTTPException) as refused:
        await update_collection(row.id, CollectionUpdate(frequency="every_n_days", interval_n=3_000_000), db)
    assert refused.value.status_code == 422 and "too long" in refused.value.detail
    await db.rollback()
    # And where the next is today and only the one after it has no date.
    tonight = Collection(kind="catalog", frequency="every_n_days", interval_n=3_000_000, timezone="UTC", at_hour=20)
    with pytest.raises(ScheduleError):
        apply_schedule(tonight, NOW)
