# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""Catch-up claims keep one owner and recover after bounded acquisition contention."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.api.collections import update_collection
from app.core import runs
from app.core.database import session_for_tenant
from app.core.runs import LOCK_CATALOG, AcquisitionBusy
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.mdm import collections
from app.mdm.service import ConnectionSyncResult
from app.models.schema import Collection
from app.schemas.collections import CollectionUpdate
from tests.test_collections import claim_all, connection, pytestmark  # noqa: F401

pytestmark = pytestmark
NOW = datetime(2026, 10, 7, 16, tzinfo=UTC)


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
            next_due_at=datetime(2026, 10, 1, 2, tzinfo=UTC),
        )
        for n in range(count)
    ]
    db.add_all(rows)
    await db.commit()
    return rows


async def test_competing_claimers_share_one_latest_occurrence(db, connection):
    (row,) = await due_rows(db, connection)
    row_id = row.id

    async def claim():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            return [(c.id, due) for c, due, _ in await claim_all(session, NOW) if c.id == row_id]

    results = await asyncio.gather(claim(), claim())
    assert [value for result in results for value in result] == [(row_id, datetime(2026, 10, 7, 2, tzinfo=UTC))]
    await db.refresh(row)
    assert row.next_due_at == datetime(2026, 10, 8, 2, tzinfo=UTC)


async def test_tick_restores_claims_and_continues_after_rollback(db, connection, monkeypatch):
    rows = await due_rows(db, connection, 2)
    ids = [row.id for row in rows]
    seen = []

    async def busy(session, collection, **kwargs):
        seen.append(collection.id)
        raise AcquisitionBusy(collection.mdm_connection_id, LOCK_CATALOG)

    monkeypatch.setattr(collections, "run_one_collection", busy)
    results = [r for r in await collections.tick_tenant(db, NOW) if r.collection_id in ids]
    # Once each: a claim handed back is due again, and waits for the next tick.
    assert [n for n in seen if n in ids] == ids
    assert len(results) == 2 and all(not result.ok for result in results)
    values = await db.scalars(select(Collection.next_due_at).where(Collection.id.in_(ids)))
    assert list(values) == [datetime(2026, 10, 7, 2, tzinfo=UTC)] * 2


async def test_contention_restore_preserves_an_edit_after_claim(db, connection, monkeypatch):
    (row,) = await due_rows(db, connection)
    row_id = row.id
    edited_due = datetime(2026, 10, 9, 5, tzinfo=UTC)

    async def busy(session, collection, **kwargs):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as editor:
            await editor.execute(update(Collection).where(Collection.id == row_id).values(next_due_at=edited_due, at_hour=5))
            await editor.commit()
        raise AcquisitionBusy(collection.mdm_connection_id, LOCK_CATALOG)

    monkeypatch.setattr(collections, "run_one_collection", busy)
    await collections.tick_tenant(db, NOW)
    await db.refresh(row)
    assert row.next_due_at == edited_due and row.at_hour == 5


async def test_competing_tickers_claim_multiple_rows_without_deadlock(db, connection):
    rows = await due_rows(db, connection, 3)
    ids = {row.id for row in rows}

    async def claim():
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            async with asyncio.timeout(5):
                return [row.id for row, _, _ in await claim_all(session, NOW) if row.id in ids]

    results = await asyncio.gather(claim(), claim())
    claimed = [key for values in results for key in values]
    assert len(claimed) == len(set(claimed)) == 3 and set(claimed) == ids


@pytest.mark.parametrize("ending", [asyncio.CancelledError, RuntimeError])
async def test_a_tick_that_ends_early_leaves_the_rest_due(db, connection, monkeypatch, ending):
    """A server that stops, or an error nobody expected, in the middle of one collection. The one that was running has had its
    turn; the one behind it has not, and the next tick runs it for the same occurrence rather than a day later."""
    first, second = [row.id for row in await due_rows(db, connection, 2)]
    ran = []

    async def run(session, collection, *, due_at, **kwargs):
        if collection.id in (first, second):
            ran.append((collection.id, due_at))
            if collection.id == first:
                raise ending
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "run_one_collection", run)
    due = datetime(2026, 10, 7, 2, tzinfo=UTC)
    with pytest.raises(ending):
        await collections.tick_tenant(db, NOW)
    await db.rollback()
    assert ran == [(first, due)]

    await collections.tick_tenant(db, NOW + timedelta(minutes=1))
    assert ran == [(first, due), (second, due)]


async def test_a_collection_changed_while_it_waits_is_run_as_it_now_reads(db, connection, monkeypatch):
    """Its turn can come hours after the tick began. One switched off, moved or run by hand in the meantime is not run on the
    old terms."""
    rows = await due_rows(db, connection, 5)  # held, so the session would hand back what it remembers of them
    first, off, moved, by_hand, last = [row.id for row in rows]
    later = datetime(2026, 10, 9, 5, tzinfo=UTC)
    ran = []

    async def run(session, collection, **kwargs):
        ran.append(collection.id)
        if collection.id == first:
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as editor:
                await editor.execute(update(Collection).where(Collection.id == off).values(enabled=False))
                await editor.execute(update(Collection).where(Collection.id == moved).values(next_due_at=later, at_hour=5))
                await editor.execute(
                    update(Collection).where(Collection.id == by_hand).values(last_run_at=NOW, last_run_status="ok")
                )
                await editor.commit()
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "run_one_collection", run)
    await collections.tick_tenant(db, NOW)
    assert [n for n in ran if n in [row.id for row in rows]] == [first, last]
    assert await db.scalar(select(Collection.next_due_at).where(Collection.id == moved)) == later


async def test_each_claim_is_made_by_the_clock_of_its_turn(db, connection, monkeypatch):
    """The first runs from 08:00 to 11:01. The hourly one behind it then serves 10:18, not 07:18; is due next at 11:18, not in
    the past; and is not held to a rate floor that passed hours ago."""
    first, second = await due_rows(db, connection, 2)
    second.frequency, second.at_minute = "hourly", 18
    second.last_run_at = datetime(2026, 10, 7, 7, 50, tzinfo=UTC)
    await db.commit()
    clock, ran = [datetime(2026, 10, 7, 8, tzinfo=UTC)], []

    async def run(session, collection, *, due_at, **kwargs):
        ran.append((collection.id, due_at))
        if collection.id == first.id:
            clock[0] = datetime(2026, 10, 7, 11, 1, tzinfo=UTC)
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    monkeypatch.setattr(collections, "run_one_collection", run)
    await collections.tick_tenant(db)
    assert [turn for turn in ran if turn[0] in (first.id, second.id)] == [
        (first.id, datetime(2026, 10, 7, 2, tzinfo=UTC)),
        (second.id, datetime(2026, 10, 7, 10, 18, tzinfo=UTC)),
    ]
    await db.refresh(second)
    assert second.next_due_at == datetime(2026, 10, 7, 11, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    ("ended", "succeeded_at", "runs_again"),
    [
        ("ok", datetime(2026, 10, 7, 3, tzinfo=UTC), False),
        ("failed", None, True),
        ("failed", datetime(2028, 1, 1, tzinfo=UTC), True),  # recorded while the server's clock was ahead
    ],
)
async def test_a_collection_run_by_hand_while_it_waited(db, connection, monkeypatch, ended, succeeded_at, runs_again):
    """Due at 02:00, run by hand at 03:00, reached at 04:30. What was due has been read, unless that run failed."""
    first, second = await due_rows(db, connection, 2)
    by_hand, clock, ran = datetime(2026, 10, 7, 3, tzinfo=UTC), [datetime(2026, 10, 7, 2, 1, tzinfo=UTC)], []

    async def run(session, collection, **kwargs):
        ran.append(collection.id)
        if collection.id == first.id:
            clock[0] = datetime(2026, 10, 7, 4, 30, tzinfo=UTC)
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as editor:
                outcome = {"last_run_at": by_hand, "last_run_status": ended, "last_success_at": succeeded_at}
                await editor.execute(update(Collection).where(Collection.id == second.id).values(**outcome))
                await editor.commit()
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "_utcnow", lambda: clock[0])
    monkeypatch.setattr(collections, "run_one_collection", run)
    await collections.tick_tenant(db)
    assert (second.id in ran) is runs_again
    await db.refresh(second)
    assert second.next_due_at == datetime(2026, 10, 8, 2, tzinfo=UTC)


async def test_a_server_that_is_stopping_claims_nothing_more(db, connection, monkeypatch):
    """A run entered now would be ended at once, and its occurrence spent. The stop can begin between two collections."""
    first, second = await due_rows(db, connection, 2)
    due, ran = second.next_due_at, []

    async def run(session, collection, **kwargs):
        ran.append(collection.id)
        if collection.id == first.id:
            monkeypatch.setattr(runs, "_stopping", True)
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "run_one_collection", run)
    await collections.tick_tenant(db, NOW)
    await collections.tick_tenant(db, NOW + timedelta(minutes=1))
    assert first.id in ran and second.id not in ran
    await db.refresh(second)
    assert second.next_due_at == due


async def test_saving_a_waiting_collection_keeps_its_turn(db, connection):
    """The editor sends every field, so what counts is whether when it runs has changed: a minute never set and minute 0
    are the same time."""
    (row,) = await due_rows(db, connection)
    due, row.at_minute = row.next_due_at, None
    await db.commit()
    same = {"frequency": "daily", "timezone": "UTC", "at_hour": 2, "at_minute": 0, "enabled": True}
    saved = await update_collection(row.id, CollectionUpdate(name="renamed", **same), db)
    assert (saved.name, saved.next_due_at) == ("renamed", due)

    saved = await update_collection(row.id, CollectionUpdate(**{**same, "at_hour": 3}), db)
    assert saved.next_due_at > datetime.now(UTC)


async def test_a_run_by_hand_that_ends_as_its_collection_is_claimed_counts(db, connection, monkeypatch):
    """Its outcome is written after the claim has read the row, and before the claim is made."""
    (row,) = await due_rows(db, connection)
    row_id, ran, read_runs = row.id, [], collections.active_connection_ids

    async def by_hand_ends_here(session, lock_class):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as other:
            outcome = {"last_run_at": NOW, "last_run_status": "ok", "last_success_at": NOW}
            await other.execute(update(Collection).where(Collection.id == row_id).values(**outcome))
            await other.commit()
        return await read_runs(session, lock_class)

    async def run(session, collection, **kwargs):
        ran.append(collection.id)
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=True, collection_id=collection.id)

    monkeypatch.setattr(collections, "active_connection_ids", by_hand_ends_here)
    monkeypatch.setattr(collections, "run_one_collection", run)
    await collections.tick_tenant(db, NOW)
    assert row_id not in ran


@pytest.mark.parametrize("unreadable", [{"timezone": "Nowhere/Zone"}, {"frequency": "fortnightly"}])
async def test_a_schedule_this_server_cannot_read_is_put_right_by_saving_one_it_can(db, connection, unreadable):
    """A zone this server's files lack, or a frequency from a newer version. The tick cannot claim it, so it stays due."""
    (row,) = await due_rows(db, connection)
    await db.execute(update(Collection).where(Collection.id == row.id).values(**unreadable))
    await db.commit()
    await db.refresh(row)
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
