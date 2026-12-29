"""Collections — what to collect from a connection, and when (#27).

The connection carries credentials; a collection carries the rest. This module owns the
defaults a connection starts with, the run of a single collection, the connection-level
"run everything" entry point, and the minute tick's claim-and-run loop. The schedule
arithmetic is app.core.scheduling; the Jamf primitives are app.mdm.service.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.runs import (
    LOCK_CATALOG,
    LOCK_DEVICE_SWEEP,
    AcquisitionBusy,
    RunReclaimed,
    _reclaim_stale,
    acquire,
    active_run,
    broken_constraint,
    entered,
    fence_write,
    finish,
    free_orphaned_syncing,
    hold_run,
    stopping,
)
from app.core.scheduling import (
    KIND_CATALOG,
    KIND_DEVICE_SWEEP,
    KIND_RECENT,
    KIND_WEBHOOK,
    RUNNABLE_KINDS,
    Schedule,
    ScheduleError,
    latest_due,
    next_due,
    validate_schedule,
    within_rate_floor,
)
from app.mdm.addigy.contract import SECTIONS as ADDIGY_SECTIONS
from app.mdm.addigy.sweep import sweep_addigy_connection
from app.mdm.factory import unavailable_reason
from app.mdm.jamf.contract import V0_SECTIONS
from app.mdm.recent_activity import collection_scope
from app.mdm.service import (
    TRIGGER_MANUAL,
    TRIGGER_SWEEP,
    ConnectionSyncResult,
    run_jamf_catalog,
    set_sync_status,
    sweep_jamf_connection,
    sync_result_kwargs,
)
from app.models.schema import Collection, MdmConnection, Run
from app.schemas.payload import PROVIDER_NAMES, MdmProvider, SyncStatus

logger = logging.getLogger(__name__)

DEFAULT_SWEEP_NAME = "Full device sweep"
DEFAULT_CATALOG_NAME = "Group definitions"
DEFAULT_WEBHOOK_NAME = "Webhook"


def _utcnow() -> datetime:
    return datetime.now(UTC)


# What a retired connection answers when it is asked to run or to be made active.
RETIRED_NEEDS_CREDENTIALS = (
    "This connection was retired and its credentials were removed. Enter its credentials again to reconnect it."
)


def inactive_reason(connection_id: int, provider: str = MdmProvider.jamf.value, retired_at: datetime | None = None) -> str:
    """Why a collection did not run because its connection is inactive, in the words the
    operator has: the Connections settings page, which lists the connection as Inactive, and
    the one switch that changes it (the API's `isActive`; the page has no toggle). A retired
    connection is listed as Retired, and only new credentials change that. Written on
    the collection's row when the tick skips it, and onto a run that was requested, or
    acquired, before its connection was found inactive."""
    mdm = "Jamf Pro" if provider == MdmProvider.jamf.value else PROVIDER_NAMES[MdmProvider(provider)]
    if retired_at is not None:
        return (
            f"Not run: this collection's connection was retired on {retired_at:%Y-%m-%d}, so {mdm} is not contacted. "
            "Settings › Connections lists it as Retired; to read it again, press Reconnect there and enter its credentials."
        )
    return (
        f"Not run: this collection's connection is inactive, so its schedule is paused and {mdm} is not "
        "contacted. Settings › Connections lists it as Inactive; to resume, set it active again "
        f'(PATCH /api/mdm/connections/{connection_id} with {{"isActive": true}}).'
    )


async def _paused_now(db: AsyncSession, connection: MdmConnection) -> str | None:
    """`_paused_reason` by the connection's row as the database holds it now.

    A column read rather than `connection.is_active`: the session does not expire on
    commit (`app.core.database`), so a connection instance loaded by an earlier run in the
    same tick — a sweep that took an hour — still reads the value it had then, and a
    deactivation or a retirement made in the meantime would not be seen."""
    now = await db.execute(select(MdmConnection.is_active, MdmConnection.retired_at).where(MdmConnection.id == connection.id))
    active, retired_at = now.one_or_none() or (False, None)
    return _paused_reason(connection.id, connection.provider, active, retired_at)


def _paused_reason(connection_id: int, provider: str, active: bool, retired_at: datetime | None) -> str | None:
    """Why nothing is asked of this connection's MDM, or None when it may be: the connection's own switch first, then
    the server's, which only a preview has."""
    if not active:
        return inactive_reason(connection_id, provider, retired_at)
    unavailable = unavailable_reason(provider)
    return f"Not run: {unavailable[0].lower()}{unavailable[1:]}" if unavailable else None


async def _record_skip(db: AsyncSession, collection_id: int, reason: str) -> bool:
    """Write a skip and its reason onto the collection's row, unless the row records a
    failure. True when it wrote. Does not commit.

    `last_run_status` is a cache of the newest thing that *happened* to a collection, and
    everything that reads it — #106's Needs Attention panel, the collections list — treats
    `failed` as the standing alarm. A skip is the tick declining to produce a result, not a
    result that supersedes a failure. Written unconditionally, the rate floor's made that
    alarm clear itself: a daily sweep that failed at 03:00 and was re-run by hand at 03:20
    went quiet at the next occurrence and stayed quiet for a day, and an hourly one every
    alternate tick. `IS DISTINCT FROM` and not `!=`, so a collection that has never run
    (null) still records the skip."""
    written = (
        await db.execute(
            update(Collection)
            .where(
                Collection.id == collection_id,
                Collection.last_run_status.is_distinct_from("failed"),
            )
            .values(
                last_run_status="skipped",
                last_run_summary={"trigger": TRIGGER_SWEEP, "reason": reason},
            )
            .returning(Collection.id)
        )
    ).scalar_one_or_none()
    return written is not None


def schedule_of(collection: Collection) -> Schedule:
    return Schedule(
        frequency=collection.frequency,
        timezone=collection.timezone,
        at_hour=collection.at_hour,
        at_minute=collection.at_minute,
        weekday=collection.weekday,
        interval_n=collection.interval_n,
    )


def apply_schedule(collection: Collection, now: datetime | None = None) -> None:
    """Validate the row's schedule against its kind and materialise next_due_at."""
    schedule = schedule_of(collection)
    validate_schedule(collection.kind, schedule)
    try:
        due = next_due(schedule, now or _utcnow(), anchor=collection.next_due_at)
        if due is not None:
            next_due(schedule, due, anchor=due)  # the claim needs the one after too
    except OverflowError as exc:
        raise ScheduleError("that interval is too long: a run after the next would have no date") from exc
    collection.next_due_at = due


def default_collections(connection: MdmConnection, now: datetime | None = None) -> list[Collection]:
    """The rows a connection starts with. Real, visible, editable, deletable — a
    default with no row behind it is a support ticket (docs/ingest-scheduling.md §3.2).

    The full sweep inherits the old global SYNC_HOUR / SYNC_MINUTE / SYNC_TIMEZONE as
    its own schedule, so those settings become first-run defaults rather than a cron.
    The catalog's minute is spread by connection id so thirty connections do not all
    read their groups on the same minute.

    An Addigy connection starts with the sweep alone: its policies are one read inside
    that sweep, and nothing listens for an Addigy webhook.
    """
    now = now or _utcnow()
    addigy = connection.provider == MdmProvider.addigy.value
    sweep = Collection(
        mdm_connection_id=connection.id,
        name=DEFAULT_SWEEP_NAME,
        kind=KIND_DEVICE_SWEEP,
        enabled=True,
        sections=list(ADDIGY_SECTIONS if addigy else V0_SECTIONS),
        selector=None,
        quarantined_extension_attributes=[],
        frequency="daily",
        at_hour=settings.sync_hour,
        at_minute=settings.sync_minute,
        timezone=settings.sync_timezone,
    )
    if addigy:
        apply_schedule(sweep, now)
        return [sweep]
    catalog = Collection(
        mdm_connection_id=connection.id,
        name=DEFAULT_CATALOG_NAME,
        kind=KIND_CATALOG,
        enabled=True,
        sections=[],
        quarantined_extension_attributes=[],
        frequency="hourly",
        at_minute=(connection.id * 7 + 11) % 60,
        timezone=settings.sync_timezone,
    )
    webhook = Collection(
        mdm_connection_id=connection.id,
        name=DEFAULT_WEBHOOK_NAME,
        kind=KIND_WEBHOOK,
        enabled=True,
        sections=list(V0_SECTIONS),
        quarantined_extension_attributes=[],
        frequency=None,
    )
    for collection in (sweep, catalog, webhook):
        apply_schedule(collection, now)
    return [sweep, catalog, webhook]


async def list_collections(db: AsyncSession, connection_id: int) -> list[Collection]:
    result = await db.execute(select(Collection).where(Collection.mdm_connection_id == connection_id).order_by(Collection.id))
    return list(result.scalars().all())


async def list_all_collections(db: AsyncSession) -> list[Collection]:
    """Every collection in the tenant, across every connection (#106).

    No tenant predicate: the session is already scoped, so "every" means every one this
    tenant may see and a second connection's rows cannot appear here by accident.
    Exists so a caller asking a fleet-wide question — is anything overdue, is anything
    stale — asks once instead of once per connection. A retired connection's are left out:
    nothing reads it again, so its last failure and the age of its inventory ask nothing of anybody.
    """
    result = await db.execute(
        select(Collection)
        .join(MdmConnection, MdmConnection.id == Collection.mdm_connection_id)
        .where(MdmConnection.retired_at.is_(None))
        .order_by(Collection.mdm_connection_id, Collection.id)
    )
    return list(result.scalars().all())


async def ensure_default_collections(db: AsyncSession, connection: MdmConnection) -> list[Collection]:
    """Add whichever default kinds the connection is missing. Flushes, does not commit."""
    existing = await list_collections(db, connection.id)
    present = {row.kind for row in existing}
    added = [row for row in default_collections(connection) if row.kind not in present]
    for row in added:
        db.add(row)
    if added:
        await db.flush()
    return added


# --- running ------------------------------------------------------------------------


LOCK_CLASS_FOR_KIND = {KIND_RECENT: LOCK_DEVICE_SWEEP, KIND_DEVICE_SWEEP: LOCK_DEVICE_SWEEP, KIND_CATALOG: LOCK_CATALOG}


async def _hold_collection(db: AsyncSession, collection_id: int) -> Collection | None:
    """The collection's row as it stands now, held until the transaction ends. None when it has
    been deleted. A run writes its outcome over this and not over the row its session remembers:
    an equal value would not be written, and another run's could stand in its place."""
    held = select(Collection).where(Collection.id == collection_id).with_for_update(key_share=True)
    return await db.scalar(held.execution_options(populate_existing=True))


async def run_one_collection(
    db: AsyncSession,
    collection: Collection,
    *,
    trigger: str,
    run: Run | None = None,
    due_at: datetime | None = None,
    claim: Callable[[], Awaitable[None]] | None = None,
) -> ConnectionSyncResult:
    """Run one collection now, inside a run, and record the outcome on its row.

    Acquires the run unless one is handed in. The caller passes one when a single run
    already covers this work — the connection-level "run now" is one run across every
    sweep the connection has, not one per sweep, because a jobID the user is shown must
    identify the whole thing they asked for.

    `due_at` is the occurrence the tick claims. It becomes the run's window, so a sweep
    the tick reached four minutes late still stamps its events at the configured hour
    rather than at whenever the queue drained. `claim` is that claim (`claim_due`), made as
    the run is acquired; without a run there is none, and the collection stays due.
    """
    connection = await db.get(MdmConnection, collection.mdm_connection_id)
    if connection is None:
        return ConnectionSyncResult(connection_id=collection.mdm_connection_id, ok=False, error="connection missing")

    lock_class = LOCK_CLASS_FOR_KIND.get(collection.kind)
    if lock_class is None:
        return ConnectionSyncResult(connection_id=connection.id, skipped=True, collection_id=collection.id)

    # An inactive connection is not contacted: no run acquired, no sign-in, no request.
    # `claim_due` already leaves such a connection's collections out; this is the second
    # look, for a connection made inactive since (or after Run now / Sync now
    # answered 202) and before this frame reached it. The last is once the run has its lock.
    if paused := await _paused_now(db, connection):
        logger.info(
            "collection not run: %s",
            paused,
            extra={"collection_id": collection.id, "connection_id": connection.id, "trigger": trigger},
        )
        if run is None:
            # Nothing acquired and nothing claimed. The next tick records the reason on the
            # row — or runs it, if the connection was made active again in between.
            return ConnectionSyncResult(connection_id=connection.id, skipped=True, collection_id=collection.id)
        # A run handed in was acquired for someone who asked while the connection was
        # active, and is the jobID they are watching: it closes failed, with the reason.
        return ConnectionSyncResult(connection_id=connection.id, ok=False, error=paused, collection_id=collection.id)

    owned = run is None
    if run is None:
        acquisition = await acquire(
            db,
            connection,
            trigger=trigger,
            lock_class=lock_class,
            collection_id=collection.id,
            due_at=due_at,
            claim=claim,
            poll=collection.kind == KIND_RECENT,
        )
        if not acquisition.started:
            # Someone else holds this connection and class. Not an error and not a
            # failure on the row: the work is already happening.
            logger.info(
                "collection skipped: a run of this class is already in flight",
                extra={
                    "collection_id": collection.id,
                    "connection_id": connection.id,
                    "holder_job_id": str(acquisition.run.id),
                },
            )
            return ConnectionSyncResult(connection_id=connection.id, skipped=True, collection_id=collection.id)
        run = acquisition.run

    started = _utcnow()
    # Read while the instances are certainly loaded. A RunReclaimed unwinds through the
    # heartbeat's rollback, which expires every ORM instance in the session — and
    # touching an expired attribute under asyncio raises instead of lazily refreshing,
    # which would turn the reclaim's orderly abort into a crash.
    job_id, connection_id, collection_id = str(run.id), connection.id, collection.id
    run_started = run.started_at
    attempted = False
    # The success mark as it stands *before* this attempt, read here for the same reason
    # as the three above and one more: a sweep that tolerates an isolated device failure
    # rolls the session back mid-flight and returns ok, so by the time the accounting
    # below runs this attribute can be expired even on the happy path. The downgrade at
    # the end of this function restores it.
    success_before = collection.last_success_at
    async with entered(run):
        try:
            # A task can begin after its run was reclaimed. It has then attempted nothing.
            await hold_run(db)
            # As it stands now: the run can have waited for an edit of it, or one can have landed since.
            await db.refresh(connection)
            await db.commit()
            paused = _paused_reason(connection.id, connection.provider, connection.is_active, connection.retired_at)
            attempted = not paused
            if paused:
                result = ConnectionSyncResult(connection_id=connection.id, ok=False, error=paused, collection_id=collection.id)
            elif collection.kind in (KIND_DEVICE_SWEEP, KIND_RECENT):
                poll = collection.kind == KIND_RECENT
                if poll or (collection.frequency == "daily" and run.collection_id == collection.id):
                    run.coverage_scope = await collection_scope(db, collection, started)
                    if poll and due_at:
                        run.coverage_scope = {
                            **run.coverage_scope,
                            "scheduleLagSeconds": max(0, (started - due_at).total_seconds()),
                        }
                    fence_write(db)
                    await db.commit()
                await set_sync_status(db, connection, SyncStatus.syncing)
                if connection.provider == MdmProvider.addigy.value:
                    result = await sweep_addigy_connection(db, connection, trigger=trigger, collection_id=collection.id, run=run)
                else:
                    result = await sweep_jamf_connection(
                        db,
                        connection,
                        trigger=trigger,
                        sections=collection.sections or V0_SECTIONS,
                        selector=collection.selector,
                        page_size=collection.page_size,
                        quarantined_extension_attributes=collection.quarantined_extension_attributes or (),
                        include_catalog=not poll,
                        collection_id=collection.id,
                        run=run,
                    )
            else:
                result = await run_jamf_catalog(db, connection, trigger=trigger, collection_id=collection.id, run=run)
            # Refused, as the sweep's observations are, when the run has been reclaimed: the one
            # that replaced it can have recorded a newer outcome.
            await hold_run(db)
            if not result.ok:
                # A failure result means the handler inside sweep_jamf_connection / run_jamf_catalog
                # rolled the session back, which expired every ORM instance in it (#125).
                # Reload the run too — finishing it reads it — or the bookkeeping
                # below raises MissingGreenlet and the run sits 'running' until reclaim.
                await db.refresh(run)
            # Deleted while it ran, or nothing was asked for it: only the run is left to close.
            if attempted and await _hold_collection(db, collection_id) is not None:
                collection.last_run_at = started
                collection.last_run_status = "ok" if result.ok else "failed"
                if result.ok:
                    # Success only, and this is the reason the column exists: last_run_at above
                    # is the attempt's *start* and is written on every outcome, so a single
                    # failure would erase the last record of when this collection's data was
                    # current. #106's staleness check asks about the last success.
                    collection.last_success_at = started
                collection.last_run_summary = {
                    "jobId": job_id,
                    "trigger": trigger,
                    "deviceCount": result.device_count,
                    "devicesFailed": result.devices_failed,
                    "groupCount": result.group_count,
                    "observations": dict(result.observations),
                    "error": result.error,
                    "seconds": round((_utcnow() - started).total_seconds(), 1),
                }
            await db.commit()
        except RunReclaimed as exc:
            # The reclaim closed this run and freed the lock mid-flight; a fresh
            # acquisition may already be sweeping this connection. The collection's
            # cached outcome is still this frame's to record — the run row is not: no
            # finish, because a late write would trade the reclaim's accounting for
            # this process's. When the run was handed in, re-raise so its owner stops
            # the sweeps that would have followed under the same dead jobID.
            await db.rollback()
            held = await _hold_collection(db, collection_id)
            # Not over a newer outcome: the run that replaced this one can be over before its
            # worker wakes. The reclaim's own mark is the run's start.
            if held is not None and (held.last_run_at is None or held.last_run_at <= run_started):
                if attempted:  # else the rate floor would hold the next sweep to one that never was
                    held.last_run_at = started
                held.last_run_status = "failed"
                held.last_run_summary = {
                    "jobId": job_id,
                    "trigger": trigger,
                    "error": str(exc),
                    "seconds": round((_utcnow() - started).total_seconds(), 1),
                }
            await db.commit()
            logger.warning(
                "collection aborted: its run was reclaimed mid-flight",
                extra={"collection_id": collection_id, "connection_id": connection_id, "job_id": job_id, "error": str(exc)},
            )
            if not owned:
                raise
            return ConnectionSyncResult(connection_id=connection_id, ok=False, error=str(exc), collection_id=collection_id)

        if owned:
            # Nobody is alarmed that a connection switched off was not read.
            closed = await finish(db, run, alarm=attempted, **sync_result_kwargs(result))
            if not closed and (held := await _hold_collection(db, collection_id)) is not None:
                # Reclaimed between the outcome above and here: the work completed,
                # but the run's verdict is the reclaim's, and this row's cached outcome
                # must not disagree with the history it summarizes. Each mark is taken back
                # only while it is this attempt's: the run that replaced it can have written since.
                if held.last_run_at == started:
                    held.last_run_status = "failed"
                    held.last_run_summary = {
                        **held.last_run_summary,
                        "error": "run reclaimed before it could finish",
                    }
                # And neither must its success mark: a run whose verdict is the
                # reclaim's did not succeed, so the last success is whatever it was
                # before this frame. Restored rather than cleared — an earlier real
                # success is still true, and clearing it would make the collection read
                # as never-succeeded (#106).
                if held.last_success_at == started:
                    held.last_success_at = success_before
                await db.commit()
    return result


async def run_enabled_collections(
    db: AsyncSession, connection: MdmConnection, *, trigger: str, run: Run | None = None
) -> ConnectionSyncResult:
    """The connection-level "run now": every enabled device sweep the connection has,
    in order. Each sweep includes a catalog refresh (before its device loop, #136), so
    catalog collections are not run here — they keep their own cadence between sweeps.

    One run covers all of them when the caller supplies it, which is what run-now does:
    the jobID it handed the browser has to name the whole action, and the panel polling
    that id has to keep showing progress across the second sweep.

    Reports a connection-level failure rather than raising — an expired credential on
    one Jamf tenant must not abort a sweep across several."""
    await ensure_default_collections(db, connection)
    await db.commit()
    sweeps = [row for row in await list_collections(db, connection.id) if row.kind == KIND_DEVICE_SWEEP and row.enabled]
    if not sweeps:
        logger.info("connection has no enabled device sweep", extra={"connection_id": connection.id})
        return ConnectionSyncResult(connection_id=connection.id, skipped=True)

    only = sweeps[0].id if len(sweeps) == 1 else None  # read now: it can be deleted while it runs
    results: list[ConnectionSyncResult] = []
    for row in sweeps:
        if results:
            # The sweep before may have rolled the session back, which expires the sweeps still to run (#125): when it failed,
            # and also when it lost one device and still went well. Read unrefreshed, the next one ended the whole run on a
            # library's error instead of the reason, and never ran.
            await db.refresh(row)
        results.append(await run_one_collection(db, row, trigger=trigger, run=run))
    observations: dict[str, int] = {}
    for result in results:
        for key, value in result.observations.items():
            observations[key] = observations.get(key, 0) + value
    failed = [r for r in results if not r.ok]
    return ConnectionSyncResult(
        connection_id=connection.id,
        device_count=sum(r.device_count for r in results),
        devices_processed=sum(r.devices_processed for r in results),
        devices_failed=sum(r.devices_failed for r in results),
        ok=not failed,
        # Each sentence once. Two sweeps refused for one reason are one failure, and `finish` finds the day's earlier alarm
        # by the error's exact text.
        error="; ".join(dict.fromkeys(r.error for r in failed if r.error)) or None,
        # Only when every failure is one that lasts until a person changes something (#393): an ordinary failure beside it
        # is news, and gets its alarm.
        standing=bool(failed) and all(r.standing for r in failed),
        # One failure's other sentences. Two different failures in one press are joined above, and that text is their own.
        also_said_as=failed[0].also_said_as if len({r.error for r in failed}) == 1 else (),
        observations=observations,
        group_count=sum(r.group_count for r in results),
        collection_id=only,
    )


# --- the tick -----------------------------------------------------------------------


class TurnLost(Exception):
    """This collection is not to be claimed after all: the server is stopping, or its row or its connection's switch is
    no longer as it was judged. The caller rolls back, which gives up the run and the claim together."""


async def due_now(db: AsyncSession, now: datetime) -> list[int]:
    """The collections due in this tenant, in the order they run: recent activity last."""
    due = Collection.enabled.is_(True), Collection.kind.in_(RUNNABLE_KINDS), Collection.next_due_at <= now
    return list(await db.scalars(select(Collection.id).where(*due).order_by(Collection.kind == KIND_RECENT, Collection.id)))


async def claim_due(
    db: AsyncSession, collection_id: int, now: datetime | None = None
) -> tuple[Collection, datetime, Callable[[], Awaitable[None]]] | None:
    """Judge a due collection as its turn comes: None when it is not to run now, or the collection, the occurrence its run
    serves, and the claim, for `acquire` to make in the transaction that takes the run.

    Just before it runs, and by its row as it stands then. Claimed all at once when the tick
    began, every collection still waiting when the server stopped, or when the one before it
    raised, had already been moved to its next occurrence: that one was lost, with no run and
    nothing recorded. Claimed with its run, neither can be there without the other.

    The claim is one conditional UPDATE — `WHERE next_due_at <= now` — that
    advances next_due_at to the following occurrence. Of two processes racing for the same
    row, one takes the run and claims; the other finds the lock held, or its UPDATE changes
    nothing, and moves on. It is conditional too on the row being the one judged here, so a save
    or a run by hand that lands in between is judged by the next tick and not claimed past.

    Left due, for a later tick: one whose connection has a run of its class in flight, one whose
    schedule cannot be read here, and one that failed since it was due, until its rate floor
    passes. Moved to its next occurrence without a run: one that a run by hand, begun since it was
    due, has read, whose row keeps that run's outcome, and one inside its rate floor from a run before
    that, marked skipped.

    A collection whose connection is inactive is claimed, marked skipped with the reason,
    and not run: clearing a connection's Active switch pauses its schedule, the
    way the manual routes, the webhook and the sign-in tick already refuse it. Claimed
    rather than left due, because an unclaimed past-due row is what the Overview reads
    as a scheduler that stopped (#106), and it would also be skipped again every minute.
    """
    row = (
        await db.execute(
            select(Collection, MdmConnection.is_active, MdmConnection.provider, MdmConnection.retired_at)
            .join(MdmConnection, MdmConnection.id == Collection.mdm_connection_id)
            .where(Collection.id == collection_id, Collection.enabled.is_(True))
            # The session does not expire on commit, and can remember this row from hours ago.
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    # After the read, or a run by hand that ended during it would seem to be yet to come.
    now = now or _utcnow()
    if row is None or row[0].next_due_at is None or row[0].next_due_at > now:
        return None
    collection, connection_active, provider, retired_at = row
    paused = _paused_reason(collection.mdm_connection_id, provider, connection_active, retired_at)
    # Asked of the run table, not of mdm_sync_state's status string — the run row is the
    # lock now, and reading the lock from anywhere else is how the two drift. A run writes its
    # outcome before it lets go, so one that has ended by now is in the row or changed it.
    if not paused and await active_run(db, collection.mdm_connection_id, LOCK_CLASS_FOR_KIND[collection.kind]):
        return None
    # Read before the claim overwrites it. This is the occurrence being served —
    # the run's window, and so the `_time` every event of this sweep is stamped with.
    schedule = schedule_of(collection)
    try:
        due_at = latest_due(schedule, collection.next_due_at, now)
        following = next_due(schedule, now, anchor=due_at)
    # A frequency it does not know, a zone its files lack, or an interval past the last date there is.
    except (ValueError, KeyError, OverflowError) as exc:
        logger.warning(
            "collection left due: this server cannot read its schedule (%s). Save it with a frequency, an interval and a "
            "time zone it knows: under Settings › Connections, or with PATCH /api/mdm/collections/%s where that page cannot "
            "list it.",
            exc,
            collection_id,
            extra={"collection_id": collection_id, "connection_id": collection.mdm_connection_id},
        )
        return None

    # Read now: what is done before the claim can load the row again, as it then is.
    judged = collection.updated_at
    is_active = select(MdmConnection.is_active).where(MdmConnection.id == Collection.mdm_connection_id).scalar_subquery()

    async def advance() -> bool:
        claimed = await db.scalar(
            update(Collection)
            .where(Collection.id == collection_id, Collection.next_due_at <= now, Collection.updated_at == judged)
            # A retirement holds the connection's row, and the run's INSERT waits for it.
            .where(is_active == connection_active)
            .values(last_claimed_at=now, next_due_at=following)
            .returning(Collection.id)
            .execution_options(synchronize_session=False)
        )
        return claimed is not None

    async def claim() -> None:
        if not await advance() or stopping():  # a run started now would end at once, and the occurrence with it
            raise TurnLost

    skip, record = paused, True
    if not paused:
        # The newest run's outcome: a late scheduled one served an earlier occurrence.
        by_hand = collection.last_run_status == "ok" and (collection.last_run_summary or {}).get("trigger") == TRIGGER_MANUAL
        if by_hand and collection.last_success_at is not None and due_at <= collection.last_success_at <= now:
            # A second pull would date newer readings before that run's, at the time this was due.
            skip, record = "already run since it was due", False
        elif collection.kind != KIND_RECENT and within_rate_floor(collection.kind, collection.last_run_at, now):
            # From when it became due, not from `due_at`: an hourly one's next occurrence can pass inside the floor.
            if collection.last_run_status == "failed" and collection.next_due_at <= collection.last_run_at <= now:
                return None
            skip = "within rate floor"
    if not skip:
        return collection, due_at, claim
    advanced = await advance()
    # False when the row was left as it was, recording a failure or the run by hand.
    written = advanced and record and await _record_skip(db, collection_id, skip)
    if not advanced or stopping():
        await db.rollback()
        return None
    await db.commit()
    logger.info(
        "collection skipped: %s",
        skip,
        extra={
            "collection_id": collection_id,
            "connection_id": collection.mdm_connection_id,
            "kind": collection.kind,
            "last_run_at": collection.last_run_at,
            "status_written": written,
        },
    )
    return None


async def tick_tenant(db: AsyncSession, now: datetime | None = None) -> list[ConnectionSyncResult]:
    """One tenant's slice of the minute tick: take what is due in turn, and claim and run
    each collection as its turn comes."""
    # First, or a crash stops the schedule: `claim_due` leaves a connection alone while it has a
    # run in flight, so where its sweep is all this organization has scheduled, nothing would
    # ever acquire a run and reclaim the dead one.
    await _reclaim_stale(db)
    await free_orphaned_syncing(db)
    results: list[ConnectionSyncResult] = []
    for collection_id in await due_now(db, now or _utcnow()):
        if stopping():
            break
        # By the clock of its own turn, not the tick's: the runs before it can have taken hours.
        turn = await claim_due(db, collection_id, now)
        if turn is None:
            continue
        collection, due_at, claim = turn
        connection_id = collection.mdm_connection_id
        try:
            result = await run_one_collection(db, collection, trigger=TRIGGER_SWEEP, due_at=due_at, claim=claim)
            results.append(result)
            if result.skipped:
                await db.commit()  # an acquisition that found the lock held can still hold rows it looked at
        except TurnLost:
            await db.rollback()
        except IntegrityError as exc:
            await db.rollback()
            if broken_constraint(exc) not in ("runs_collection_id_fkey", "runs_mdm_connection_id_fkey"):
                raise
            logger.info("collection not run: it was deleted as its run started", extra={"collection_id": collection_id})
        except AcquisitionBusy as exc:
            await db.rollback()
            logger.warning(
                "%s The scheduled collection will retry on the next tick.",
                exc,
                extra={"collection_id": collection_id, "connection_id": connection_id},
            )
            results.append(
                ConnectionSyncResult(connection_id=connection_id, collection_id=collection_id, ok=False, error=str(exc))
            )
    return results


def schedule_fields(collection: Collection) -> dict:
    return asdict(schedule_of(collection))
