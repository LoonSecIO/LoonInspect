# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""Catch-up claims keep one owner, are made with their run, and leave due what did not run."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.api import collections as collections_api
from app.api.collections import list_connection_collections, update_collection
from app.core import runs
from app.core.database import session_for_tenant
from app.core.runs import LOCK_CATALOG, AcquisitionBusy
from app.core.scheduling import next_due
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.mdm import collections
from app.mdm.collections import schedule_of
from app.mdm.service import ConnectionSyncResult
from app.models.schema import Collection, MdmConnection, Run
from app.schemas.collections import CollectionUpdate
from tests.test_collections import claim_all, connection, only_on, pytestmark  # noqa: F401

pytestmark = pytestmark
NOW = datetime(2026, 10, 7, 16, tzinfo=UTC)
FIRST_DUE = datetime(2026, 10, 1, 2, tzinfo=UTC)


@pytest.fixture(autouse=True)
def mine(connection, monkeypatch):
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
            return [(c.id, due) for c, due in await claim_all(session, NOW)]

    results = await asyncio.gather(claim(), claim())
    assert [value for result in results for value in result] == [(row.id, datetime(2026, 10, 7, 2, tzinfo=UTC))]
    await db.refresh(row)
    assert row.next_due_at == datetime(2026, 10, 8, 2, tzinfo=UTC)


async def test_two_tickers_run_each_collection_once(db, connection, monkeypatch):
    ids, read = [row.id for row in await due_rows(db, connection, 3)], []

    async def catalog(session, holder, *, collection_id, **kwargs):
        read.append(collection_id)
        await asyncio.sleep(0.01)
        return ConnectionSyncResult(connection_id=holder.id, ok=True, collection_id=collection_id)

    async def tick():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session, asyncio.timeout(10):
            await collections.tick_tenant(session, NOW)

    monkeypatch.setattr(collections, "run_jamf_catalog", catalog)
    await asyncio.gather(tick(), tick())
    await tick()  # for one that both found the lock held for
    assert sorted(read) == ids
    served = select(Run.collection_id, Run.window_start).where(Run.mdm_connection_id == connection.id)
    assert sorted((await db.execute(served)).all()) == [(n, datetime(2026, 10, 7, 2, tzinfo=UTC)) for n in ids]


async def test_one_that_loses_the_lock_as_it_starts_stays_due(db, connection, monkeypatch):
    """Judged free, and a run by hand is there first. The claim goes with the run that was not to be."""
    (row,) = await due_rows(db, connection)
    real = collections.acquire

    async def second(session, holder, **kwargs):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            by_hand = await runs.acquire(
                other, await other.get(MdmConnection, holder.id), trigger="manual", lock_class=LOCK_CATALOG
            )
            assert by_hand.started
        return await real(session, holder, **kwargs)

    monkeypatch.setattr(collections, "acquire", second)
    assert [result.skipped for result in await collections.tick_tenant(db, NOW)] == [True]
    await db.commit()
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


@pytest.mark.parametrize("paused", [False, True])
async def test_a_stop_that_begins_in_the_claim_spends_no_turn(db, connection, monkeypatch, paused):
    """The UPDATE can wait for the row, and the server be told to stop meanwhile."""
    rows, real = await due_rows(db, connection, 2), db.scalar
    if paused:  # claimed with no run, to be marked skipped
        connection.is_active = False
        await db.commit()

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


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("unreadable", [{"timezone": "Nowhere/Zone"}, {"frequency": "fortnightly"}])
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


@pytest.mark.parametrize("unreadable", [{"timezone": "Nowhere/Zone"}, {"frequency": "fortnightly"}])
async def test_a_schedule_this_server_cannot_read_is_put_right_by_saving_one_it_can(db, connection, unreadable):
    """A zone this server's files lack, or a frequency from a newer version. The tick cannot claim it, so it stays due."""
    (row,) = await due_rows(db, connection)
    await db.execute(update(Collection).where(Collection.id == row.id).values(**unreadable))
    await db.commit()
    await db.refresh(row)
    (listed,) = await list_connection_collections(connection.id, db)
    assert listed.id == row.id, "the page lists it, or nobody could edit it there"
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
