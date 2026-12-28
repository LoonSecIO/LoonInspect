"""The run — mutex, jobID, window, and log (#31, docs/ingest-scheduling.md §4).

A run is the object every pull happens inside. This module owns its whole life:
acquiring it (which *is* taking the lock), keeping it alive, resolving the `_time` rule
from its window, writing its log, finishing it, ending the ones this process holds when it
stops, and reclaiming one whose process died.

Three things are worth reading before changing anything here.

**Acquisition is the INSERT.** `runs` carries a partial unique index on
(tenant_id, mdm_connection_id, lock_class) where status = 'running'. Two callers racing
for the same connection both insert, one commits, the other takes an integrity error and
learns who holds it. The check-then-set this replaced — read `mdm_sync_state.status`,
and if it is not 'syncing' write 'syncing' — was a race across an await: both readers
saw 'idle', both passed, and both started a sweep against the same Jamf server.

**The heartbeat is not polish.** A mutex without one is a deadlock: a process that dies
holding a run leaves the row `running` and nothing on that connection can ever sync
again. That is worse than the race it replaces, because duplicate load is noisy and
self-limiting while permanent silence pages nobody. Reclaim runs on every acquisition,
so the recovery path is exercised constantly rather than only at startup. And it is
fenced: every write a run makes to its own row is conditional on still being `running`,
so a process the reclaim declared dead but that was merely stalled cannot beat the row
back to life or overwrite the reclaim's verdict with `succeeded` (#94).

**The run is in a context variable, not a parameter.** `process_sync` is six frames
below the acquisition and needs the jobID and the window; the actor, tenant, and request
id already travel this way (app.core.context), and threading a seventh argument through
every ingest signature to reach one dict is how the three ingest paths drift apart.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import time
import uuid
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, event, func, or_, select, update
from sqlalchemy import delete as sa_delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.context import get_request_id
from app.core.outbox import enqueue_event
from app.core.uuid7 import uuid7
from app.core.wire import ENVELOPE, envelope, instance_label
from app.core.wire_vocabulary import RUN_COMPLETED_EVENT_TYPE, RUN_FAILED_EVENT_TYPE
from app.models.schema import Collection, EventOutbox, MdmConnection, MdmSyncState, Run, RunLogLine
from app.schemas.payload import SyncStatus

logger = logging.getLogger(__name__)

# What started a run. The same three words the observation ledger stamps on every span
# as `last_trigger` — one vocabulary across the ledger, the run, and the wire.
TRIGGER_SWEEP = "sweep"
TRIGGER_MANUAL = "manual"
TRIGGER_WEBHOOK = "webhook"

# What kind of comparison a run is. Baseline: nothing has been recorded for this
# connection and lock class yet, so there is nothing to diff against and every subject
# is new by construction. Delta: everything after that.
COMPARISON_BASELINE = "baseline"
COMPARISON_DELTA = "delta"
# A re-emit (#356): the current snapshot of every device on a connection, regardless of
# delta, from the ledger's current state. Neither a baseline (nothing is being recorded)
# nor a delta (nothing is compared); its own word, ruled additive on 2026-09-10.
COMPARISON_RE_EMIT = "re-emit"

# The mutex dimension. A catalog refresh reads hundreds of small rows and a device sweep
# paginates thousands of devices; making the cheap one wait behind the expensive one
# starves the catalog exactly when the sweep is generating references into it (§6.2).
LOCK_DEVICE_SWEEP = "device_sweep"
LOCK_CATALOG = "catalog"
# Lock-exempt by the index predicate, not by a branch here: a webhook gets a run for the
# jobID and the log but never waits for one (§4.4).
LOCK_WEBHOOK = "webhook"
# Its own class (#356, ruled 2026-09-10): a re-emit reads committed ledger state and
# never touches Jamf, so it runs beside a sweep rather than holding every sweep off for
# the hours a 40,000-device re-send takes to enqueue. Two re-emits of one connection do
# serialize — the second joins the first, as run-now joins a sweep.
LOCK_RE_EMIT = "re_emit"
# A targeted manual read is not evidence of a completed fleet sweep.
LOCK_DEVICE_REFRESH = "device_refresh"

STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
# Ended by its own process's stop while still in progress: a quit, an update or a restart of
# LoonInspect.app, `docker stop` or a deploy of the container (#1089, `stop_held_runs`). A status
# of its own rather than `failed` with a reason, because every reader of `failed` is right to treat
# it as an alarm — run.failed pages, the posture tape counts it, the panel prints it red — and a
# person quitting the app is not one. Nor `succeeded`: the run did not finish, so it emits no
# run.completed either, and the absence is as true as a reclaimed run's.
STATUS_INTERRUPTED = "interrupted"

# Emitted through the outbox when a device-sweep or webhook run closes — success or
# failure — so absence is itself a signal downstream: the silent gap this product must
# never have. Device sweeps only until #224: a webhook run's inventory event stamped a
# `jobID` the same as a sweep's, but no run.completed ever closed over it, so the one
# join a SIEM most wants to make ("show me everything this run produced") silently
# dropped every webhook-sourced event, and #188's ruling that the aperture digest and
# shortDate basis ride run.completed, joined by jobID, was void for those runs. Widened
# to LOCK_WEBHOOK by #224 (see RUN_COMPLETED_LOCK_CLASSES); LOCK_CATALOG stays excluded
# because an hourly catalog refresh would satisfy the absence search the nightly sweep
# was supposed to answer, and a catalog pull has no device count worth reporting. One
# consequence of the widening: "is the fleet fully inventoried" is now
# `lockClass=device_sweep`, not a bare `event=run.completed`: webhooks and targeted
# manual refreshes also close runs, but neither proves the fleet was scanned. Older
# records without lockClass predate targeted refreshes and keep their previous meaning.
#
# The literal lives in `app.core.wire_vocabulary`, beside the `loon:run` sourcetype this
# family is delivered under (#242): the module that mints the string and the module that
# emits the event cannot drift apart, the way `app.changes.derive.EVENT_TYPE` is the
# vocabulary's `CHANGE_EVENT_TYPE`.
RUN_COMPLETED_EVENT = RUN_COMPLETED_EVENT_TYPE

# Lock classes whose closed run also gets a run.completed. LOCK_CATALOG is the one
# exclusion left standing after #224 — see RUN_COMPLETED_EVENT above.
RUN_COMPLETED_LOCK_CLASSES = frozenset({LOCK_DEVICE_SWEEP, LOCK_WEBHOOK, LOCK_RE_EMIT, LOCK_DEVICE_REFRESH})

# Emitted the moment any run reaches `failed` — every trigger and every lock class,
# wider than run.completed's scope (#103): run.completed excludes LOCK_CATALOG even
# after #224. run.completed is the heartbeat whose absence is the signal; this is the
# alarm, and a failed catalog run is exactly as silent as a failed sweep without it.
# Both fire for a failed device sweep or webhook, deliberately: one answers "did the
# run close", the other pages on why.
# Default-on for every destination — null/empty subscriptions already mean "all", and
# the a9d4c7e1f3b8 migration appends the type to every explicit list; the subs model
# stays in charge, so an org unsubscribes a destination the ordinary way. Payload is
# snake_case like run.completed's, one casing throughout (#90). The literal is the
# vocabulary's, as above.
RUN_FAILED_EVENT = RUN_FAILED_EVENT_TYPE

# The error summary a run.failed event carries: the stored run error, truncated at the
# same cap the delivery worker puts on an HTTP error — enough to say what happened,
# never a log dump. The full text stays on the run row.
_ERROR_SUMMARY_MAX = 500

# What a run's own log says when its closing event could not be enqueued. Named rather
# than written inline at the one place it is used, because it is what an operator who
# noticed a missing event greps for and what the run tests assert on — a message that can
# be reworded silently is not evidence anyone can rely on finding.
EVENT_LOST_MESSAGE = "closing event was not enqueued; the run is closed and its lock is free"


class RunReclaimed(Exception):
    """This process's run was reclaimed while it was still working.

    Raised when a conditional write to the run row matches nothing because the row is
    no longer `running`: the reclaim decided this process was dead, failed the run, and
    freed the lock — and a fresh acquisition may already be sweeping the same
    connection. The only correct response is to stop where the loop stands. Every
    further write made under this run is a second, unaccounted copy of work someone
    else now owns, and a final status written over the reclaim's would make the history
    lie about whether the connection double-ran.
    """


# How often the heartbeat is actually written. The device loop calls beat() constantly;
# this throttles it to one small UPDATE per interval rather than one per device.
_HEARTBEAT_INTERVAL_SECONDS = 15


@dataclass(slots=True)
class RunContext:
    """The active run, as the ingest path sees it.

    `collection_id` and `comparison` are carried here and deliberately do NOT reach the
    wire: #189 refused both from `deviceMeta` (see `run_meta` below). They stay on the
    context because they describe the run the ingest path is inside, not because anything
    is meant to stamp them onto a device event.
    """

    id: uuid.UUID
    connection_id: int
    collection_id: int | None
    trigger: str
    comparison: str
    lock_class: str
    window_start: datetime
    last_progress: float = field(default_factory=lambda: time.monotonic())


_run: ContextVar[RunContext | None] = ContextVar("run", default=None)


def successful_device_sweep() -> ColumnElement[bool]:
    """A sweep checkpoint excludes other work that can hold the device-sweep lock."""
    return and_(
        Run.lock_class == LOCK_DEVICE_SWEEP,
        Run.coverage_scope["kind"].astext.is_distinct_from("recent_activity"),
        Run.trigger != TRIGGER_WEBHOOK,
        Run.status == STATUS_SUCCEEDED,
    )


def get_run() -> RunContext | None:
    return _run.get()


def set_run(run: RunContext) -> Token[RunContext | None]:
    return _run.set(run)


def reset_run(token: Token[RunContext | None]) -> None:
    _run.reset(token)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def event_time(device_time: datetime | None = None) -> datetime:
    """The `_time` an emitted event carries — the contract's back-dating rule.

    Three cases, and the distinction between them is the whole point:

    - **A scheduled run back-dates to its window.** Every event a sweep produces is
      stamped with the occurrence the sweep serves, not the moment the container got
      around to processing that device. A sweep that starts four minutes late and takes
      forty must not smear its events across forty-four minutes of the index.
    - **A webhook carries device time.** Jamf's `reportDate` for the record that
      triggered it, when the caller has one. A delayed webhook can predate the
      latest sweep window; there is no universal ordering between the two.
    - **A manual run stamps now.** Someone is watching it happen; there is no window to
      belong to, and back-dating an interactive action is a lie about when it occurred.

    Outside any run — a path that has not been brought inside one yet — this is `now`,
    which is exactly what every call site did before the run existed.
    """
    run = _run.get()
    if run is None:
        return _utcnow()
    if run.trigger == TRIGGER_WEBHOOK:
        return device_time or _utcnow()
    if run.trigger == TRIGGER_SWEEP:
        return run.window_start
    return _utcnow()


# The name half of `deviceMeta.eventID`: the platform and the object's own id, joined by
# a byte that can occur in neither. `app.core.content_keys` uses the same byte for the same
# reason — a delimiter that can occur in data is two keys for one thing.
_EVENT_ID_SEPARATOR = "\x1f"


def pull_event_id(run_id: uuid.UUID, platform: str, external_id: str) -> str:
    """One device's one pull, as a UUID any producer of that pull can derive without being
    told — `uuid5(run, platform ␟ id)`.

    The name is a tuple, not the Jamf id alone (#234). Jamf numbers computers and mobile
    devices in two ID spaces, so a Mac and an iPad can share `1743`; the sourcetype tells
    them apart *between* sourcetypes, but `eventID` is the selector this codebase teaches
    analysts to use *across* them (`stats … by deviceMeta.eventID` over `loon:jamf:*:app`),
    and a name of the id alone would merge the two devices' pulls into one key. The
    platform is the row's own (`devices.platform`, #233), never a constant, so the second
    ID space is a different name the day it exists. `jamfProID` keeps carrying the bare id
    by decision: the sourcetype says which object it names, and re-spelling a shipped key
    is forbidden (#189).

    Every producer of a pull's events derives the value from here — `mdm.service._device_meta`
    and `changes.derive._change_device_meta` — which is what makes "same formula, same
    value" a fact rather than a coincidence of two call paths (`tests/test_device_meta.py`).
    """
    return str(uuid.uuid5(run_id, f"{platform}{_EVENT_ID_SEPARATOR}{external_id}"))


def run_meta() -> dict[str, object]:
    """The run's contribution to an event's meta block — four keys, and two refusals.

    `trigger` is the contract's `runtype`, renamed. The original sat one underscore away
    from `run_type` and meant something unrelated — what started this, versus what kind
    of comparison it is — which sits badly against the contract's own "field names
    readable English, no abbreviations" rule. An analyst reading
    `runtype=manual run_type=delta` in a search has no way to tell them apart, and will
    eventually type the wrong one and get zero results with no error. Renamed while it
    was still free: customer SPL written against these names makes them permanent.

    **`comparison` and `collectionID` are refused here** (#189, ruled 2026-08-31). Both
    shipped in this block before the ruling and both were cut by it, so they are removed
    rather than carried — a `deviceMeta` key is written once per app, per extension
    attribute, per certificate and per profile, and the fan-out (#242) multiplies that
    again. Each was cut on its own argument, not on volume alone:

    - `comparison` describes run *history*, not the row. `_comparison_for` below returns
      `delta` the moment any prior run on this connection has succeeded, so the value is
      identical on every device of every run after the first. It rides `run.completed`
      instead, joined by `jobID`.
    - `collectionID` is null on the entire webhook path — a webhook run is acquired with
      no collection — so a `BY` clause over it produces a null bucket that silently means
      "intraday". It belongs on the run's own event, joined by `jobID`; nothing emits it
      there yet, and it is a run-family key when something does, never a device one.

    Both remain on `RunContext` and on the `runs` row. What was refused is a place on the
    wire, per device, per sub-event.

    `shortDate` rides along because every consumer of this block wants a cheap daily
    grain and deriving it here costs nothing. Derived at ENQUEUE, not at delivery: the
    outbox's `_build_body` can reach neither this run nor the device.

    A note on the idiom this docstring used to teach. `| dedup serialNumber shortDate`
    is correct on a one-event-per-device sourcetype and WRONG on a fan-out one, where it
    collapses ~107 sub-events to a single arbitrary row. On a fan-out sourcetype the
    selector is `deviceMeta.eventID`, which names one device's one pull exactly (#189).
    Two sweeps in a day share a shortDate, so the daily grain cannot separate them.

    The keys are camelCase with `ID` uppercased on LoonInspect-minted names (#188).
    Renamed while renaming was still free: SPL field names are case-sensitive, so a
    customer search against the wrong spelling returns zero rows with no error — the
    same argument the `trigger` rename above is making.
    """
    run = _run.get()
    if run is None:
        return {}
    return {
        "jobID": str(run.id),
        "trigger": run.trigger,
        "connectionID": run.connection_id,
        "shortDate": run.window_start.astimezone(UTC).strftime("%Y-%m-%d"),
    }


async def _connection_wire(db: AsyncSession, connection_id: int) -> tuple[str | None, str | None]:
    """A run event's connection name and its Splunk `source` — one small SELECT per
    closed run.

    `source` is knowable for a run and worth the read: a run belongs to exactly one Jamf
    Pro, and `source` is the key that lets one SPL search collect every family a single
    instance produced. Read here rather than carried on RunContext, because the reclaim
    path never had a RunContext in the first place — it revives rows another process
    left behind — and one lookup per closed run is not the per-device cost that would
    have argued the other way.

    There is deliberately no `host`. A run is not about a device: the closest candidates
    are the Jamf server (already `source`, and counting it as a Mac would break every
    `dc(host)`) and the container the worker happens to run in (infrastructure naming a
    customer's SPL cannot join to anything). `host` means "the Mac this is about"
    everywhere else on the wire, and the fix for it meaning two things is to leave it
    genuinely absent where there is no Mac, not to fill it. `envelope()` drops a None,
    so HEC applies the input's own default host — an obvious, overridable placeholder
    rather than a fact the product asserted.
    """
    row = (await db.execute(select(MdmConnection.name, MdmConnection.base_url).where(MdmConnection.id == connection_id))).first()
    if row is None:
        return None, None
    return row.name, (instance_label(row.base_url) if row.base_url else None)


def _error_summary(error: str | None) -> str | None:
    """A run's error as `run.failed` carries it."""
    return (error or "")[:_ERROR_SUMMARY_MAX] or None


async def _enqueue_run_failed(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    connection_id: int,
    trigger: str,
    window_start: datetime,
    window_end: datetime,
    error: str | None,
) -> None:
    """The run.failed event (#103), added to the caller's open transaction.

    One builder for both producers — finish's failure path and the reclaim — so the
    wire shape cannot drift between them. Exactly the ruled fields: trigger, the
    connection by id and name, the run id, the window, and an error summary. Nothing
    else rides along — no credentials, no log lines; anyone who needs the full story
    has the run id and the run-log endpoint.

    Keys are camelCase with `ID` uppercased (#188), and the run id is `jobID` — the
    spelling `deviceMeta` already carries. Deliberately NOT `runID`: a second name for
    one value is what made the join docs/runs.md promises unwritable in SPL.
    """
    connection_name, source = await _connection_wire(db, connection_id)
    await enqueue_event(
        db,
        RUN_FAILED_EVENT,
        {
            # `event`, not `eventType`. The discriminator has to be one key across all
            # four families or no single SPL predicate selects LoonInspect events, and
            # the device families were already spelling it `event` on far more indexed
            # volume than the run families will ever carry.
            "event": RUN_FAILED_EVENT,
            "jobID": str(run_id),
            "connectionID": connection_id,
            "connectionName": connection_name,
            "trigger": trigger,
            "windowStart": window_start.isoformat(),
            "windowEnd": window_end.isoformat(),
            "error": _error_summary(error),
            # `window_end` is the moment the run reached `failed` at both producers —
            # finish's failure path and the reclaim — so it is the occurrence, and no
            # new field had to be minted to carry it. NOT `event_time()`: that
            # back-dates a sweep to its window, which would file the closing event
            # before every device event it closes over.
            ENVELOPE: envelope(occurred_at=window_end, host=None, source=source),
        },
        request_id=get_request_id(),
    )


async def _enqueue_run_completed(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    connection_id: int,
    trigger: str,
    lock_class: str,
    comparison: str,
    closed_at: datetime,
    status: str,
    device_count: int,
    devices_processed: int,
    devices_failed: int,
) -> None:
    """The run.completed event (#92), added to the caller's open transaction.

    Both closing events use named builders and the same best-effort emitter below.
    lockClass distinguishes a targeted manual refresh from a full device sweep; the
    existing fields keep their meaning and the tests assert the complete key set.
    """
    # Both halves, not just `source` (#287). `run.failed` has carried `connectionName`
    # since it was written; this path read it from the same helper on every closed run and
    # dropped it on the floor, so the two run families disagreed about whether a run says
    # which connection it belongs to in words. No new query — one binding.
    connection_name, source = await _connection_wire(db, connection_id)
    await enqueue_event(
        db,
        RUN_COMPLETED_EVENT,
        {
            # camelCase with `ID` uppercased (#188), `event` as the one discriminator
            # across all four families, and the run id under the `jobID` that
            # `deviceMeta` already carries — see _enqueue_run_failed.
            "event": RUN_COMPLETED_EVENT,
            "jobID": str(run_id),
            "connectionID": connection_id,
            # Beside `connectionID`, the position it occupies on `run.failed`, so the two
            # families read alike (#287). Additive-only clause 1; clause 2 is satisfied by
            # construction — same name, same type, same meaning `run.failed` already gave
            # it, which is why this needed no new ruling on a name.
            "connectionName": connection_name,
            "trigger": trigger,
            "lockClass": lock_class,
            "comparison": comparison,
            # The run's window end — the same instant the row's window_end was
            # just stamped with, so the event and the row tell one time.
            "occurredAt": closed_at.isoformat(),
            "devicesTotal": device_count,
            "devicesProcessed": devices_processed,
            "devicesFailed": devices_failed,
            "status": status,
            # The same instant the payload's occurred_at and the row's window_end were
            # stamped with, so the row, the body and Splunk's `_time` all tell one
            # time. NOT `event_time()`, which back-dates a sweep to its window: the run
            # closing is not part of the occurrence the run serves, and stamping it at
            # window_start would sort the sweep's closing event before every event it
            # closes over.
            ENVELOPE: envelope(occurred_at=closed_at, host=None, source=source),
        },
        request_id=get_request_id(),
    )


async def _emit_after_release(db: AsyncSession, run_id: uuid.UUID, event_type: str, emit: Callable[[], Awaitable[None]]) -> None:
    """Enqueue one closing event in its own transaction, AFTER the release has committed.

    Both producers used to enqueue in the SAME transaction as the run-status UPDATE that
    frees the mutex, on the argument that "the run closed" and "the wire says it closed"
    should never drift apart. The argument was right about the pairing and wrong about
    the cost: a single failed INSERT into `event_outbox` aborts that transaction and
    takes the release with it, so the row stays `running` and the connection can never
    sync again. Worse, `acquire()` calls `_reclaim_stale()` first, so the identical
    INSERT then fails for every OTHER connection's acquisition too. One full disk stopped
    all syncing everywhere; the asyncpg bind-parameter ceiling was a second trigger, and
    any INSERT failure has the same blast radius. It is also non-deterministic — a
    retried close whose row happens to fit in existing page space succeeds — so an
    operator cannot predict which of the two failures they get.

    Release-then-emit, not emit-then-release-in-two-transactions. The other order can
    double-emit: whether a close may emit at all is decided by whether the fenced UPDATE
    matched a still-`running` row (#94), which is knowable only after the UPDATE runs, so
    emitting first means emitting for a run the reclaim already closed — the double-count
    `finish`'s docstring rules out — and a retry after a release that failed post-emit
    files a second copy of one close. This order can only LOSE an event, and losing one
    is strictly cheaper than wedging every connection: `run.completed`'s ABSENCE is
    already the monitored signal ("no run.completed today means the sweep did not run to
    completion"), so the operator's absence search fires exactly as it would for a
    genuinely incomplete sweep, and the run row, the ERROR line this writes into the
    run's own log, and the logged exception together say which of the two it was. A
    duplicate would instead corrupt every `stats count` written against the heartbeat,
    silently and permanently.

    Modelled on the posture snapshot at the end of `finish`: commit the thing that must
    not be lost, then attempt the thing that may be.
    """

    async def lost() -> None:
        logger.exception(EVENT_LOST_MESSAGE, extra={"run_id": str(run_id), "event_type": event_type})
        # Into the run's own log as well. Without it the only trace is a container log
        # line an operator has to already suspect something to go looking for — and the
        # run they open, having noticed the missing event, would show a clean close.
        with contextlib.suppress(Exception):
            db.add(
                RunLogLine(
                    run_id=run_id,
                    ts=_utcnow(),
                    level="error",
                    message=EVENT_LOST_MESSAGE,
                    fields={"eventType": event_type},
                )
            )
            await db.commit()

    try:
        # Inside a savepoint, for the same reason `acquire`'s INSERT is: the failed
        # statement unwinds alone and the session is usable afterwards. A blanket
        # `rollback()` here would satisfy the database and wreck the caller — a full
        # rollback expires EVERY orm object in the session, and `acquire` reads
        # `connection.id` on the line after `_reclaim_stale()` returns. A best-effort
        # emit that breaks the acquisition running it has not fixed anything.
        async with db.begin_nested():
            await emit()
    except Exception:
        await lost()
        return
    try:
        await db.commit()
    except Exception:
        # The commit itself rather than the INSERT: there is no savepoint left to unwind
        # it, so this is the one place the blunt instrument is the right one.
        with contextlib.suppress(Exception):
            await db.rollback()
        await lost()


def reclaim_error() -> str:
    """The reclaimed run's sentence, with the next check this instance's operator can make.

    On LoonInspect.app there is no container (#1089), and a stop there now ends its runs as
    interrupted itself (`stop_held_runs`). What is left to reclaim on a Mac is a backend killed
    before it could — the shell's SIGKILL at 15 seconds, a crash — or a Mac that slept through
    the stale window, and its shell.log and backend.log say which.
    """
    stale = f"reclaimed: no heartbeat within {settings.run_stale_after_seconds}s — progress was not observed."
    if settings.instance_kind == "mac-app":
        return (
            f"{stale} LoonInspect stopped without closing the run, or this Mac slept while it ran; "
            "shell.log and backend.log (LoonInspect › Show Logs in Finder) say which."
        )
    return f"{stale} Check the container log and database connectivity before retrying the run."


async def _reclaim_stale(db: AsyncSession) -> int:
    """Fail every run in this tenant whose process stopped heartbeating.

    Runs on each acquisition and at the top of each minute tick (`app.mdm.collections.
    tick_tenant`) rather than at startup. Startup was the wrong moment twice
    over: it never fires in a process that stays up for a month, and the blanket version
    it replaces failed runs that a *different, healthy* instance was still performing
    during a rolling restart — while that instance carried on writing under a status
    saying it had died.

    The reclaim is a run reaching `failed`, so it is loud the same two ways finish's
    failure path is (#103): a final line into the run's own log — which otherwise just
    stops mid-sweep after the last progress line — and a run.failed event. This is the
    failure that most needs the wire: the process that would have reported it is the one
    that died.

    Both of those are recorded AFTER the verdicts commit, not with them (`_emit_after_
    release`). The reclaim's failure mode is the worse of the two the module had: it runs
    on EVERY acquisition, so an insert it cannot complete does not merely wedge the
    connection whose run went stale — it raises out of every acquire in the tenant,
    including connections with nothing stuck and nothing to reclaim. The lock-freeing
    UPDATE is the one statement here that must not be hostage to anything else.

    **The collection the run served is stamped too, and it rides WITH the verdict** —
    `_mark_collections_reclaimed`, below — but in a savepoint, so that riding with the
    verdict never means outranking it. It went in without one, and the paragraph above
    stopped being true the moment it did: a mark that raised propagated out of this
    function and out of `acquire` with the verdicts uncommitted, so the reclaim wedged
    the very mutex it exists to free, on every connection in the tenant. The savepoint
    keeps the pairing on the ordinary path — one commit, no window for the two rows to
    disagree — and drops only a mark that genuinely cannot be written.
    `collections.last_run_status` was written in four places, all of them inside the live
    frame that performs a run; when that frame's process dies there is nobody left to
    write it, so the run row read `failed` while the collection it served went on reading
    `ok` forever. Everything the product says about whether a collection is healthy —
    #106's Needs Attention panel first among them — reads the collection row, so the
    morning after a killed 3,000-Mac sweep the front page printed a dated all-clear over
    it. That is the same failure this docstring already names one paragraph up, one table
    across.
    """
    now = _utcnow()
    cutoff = now - timedelta(seconds=settings.run_stale_after_seconds)
    error = reclaim_error()
    result = await db.execute(
        update(Run)
        .where(Run.status == STATUS_RUNNING, Run.heartbeat_at < cutoff)
        .values(
            status=STATUS_FAILED,
            finished_at=now,
            window_end=now,
            error=error,
        )
        .returning(
            Run.id,
            Run.mdm_connection_id,
            Run.collection_id,
            Run.trigger,
            Run.started_at,
            Run.window_start,
        )
    )
    reclaimed = result.all()
    if reclaimed:
        try:
            # In the same transaction as the verdicts, deliberately — see the function's
            # own docstring for why this one is not held to `_emit_after_release`'s rule
            # — but inside a savepoint, for the reason `acquire`'s INSERT is: a mark that
            # cannot be written unwinds alone, and the commit below still happens.
            async with db.begin_nested():
                await _mark_collections_reclaimed(db, reclaimed, error=error)
        except Exception:
            # The collection keeps whatever it last read, so this is #106's blind panel
            # again — for these collections only, and only when the UPDATE itself failed.
            # That is the disclosed cost of never letting this stop the line below.
            logger.exception(
                "reclaimed runs but could not stamp the collections they served",
                extra={
                    "run_ids": [str(row.id) for row in reclaimed],
                    "collection_ids": [row.collection_id for row in reclaimed if row.collection_id],
                },
            )
        # The verdicts, and the marks that could be written with them. Every lock this
        # reclaim freed is free from here on, whatever happens to the recording below —
        # and whatever happened to the marking above.
        await db.commit()
        # Only now: the marks deliberately do not reach into this session while a
        # savepoint can still roll that reach into an expiry, so the session is brought
        # into line here instead, where nothing can undo it. Best-effort, like everything
        # else below the commit.
        await _resync_marked_collections(db, [row.collection_id for row in reclaimed if row.collection_id])
        logger.warning(
            "reclaimed runs with no heartbeat",
            extra={"count": len(reclaimed), "run_ids": [str(row.id) for row in reclaimed]},
        )
        for row in reclaimed:
            await _record_reclaim(db, row, at=now, error=error)
    return len(reclaimed)


async def _last_sweeps(db: AsyncSession, connection_ids: Sequence[int]) -> dict[int, str]:
    """The status of each connection's device sweep: of the one running, or else of the newest."""
    newest = (
        select(Run.mdm_connection_id, Run.status)
        .where(Run.lock_class == LOCK_DEVICE_SWEEP, Run.mdm_connection_id.in_(connection_ids))
        .distinct(Run.mdm_connection_id)
        .order_by(Run.mdm_connection_id, (Run.status == STATUS_RUNNING).desc(), Run.started_at.desc())
    )
    return dict((await db.execute(newest)).tuples().all())


async def free_orphaned_syncing(db: AsyncSession) -> None:
    """Take each connection off `syncing` when no device sweep is running on it.

    A sweep whose process died never wrote how it ended, and the Connections page holds Sync now
    disabled while a connection reads `syncing`. Asked of the run table on every tick, not only
    where a run is reclaimed, so one that was missed is put right by the next. The connection
    reads as its last sweep ended: `failed`, or `idle` after one that succeeded or that a stop
    interrupted.

    The rows are locked before the runs are read. A sweep acquires its run before it writes
    `syncing`, so the run behind each row held here is already visible, and one that starts now
    waits for this to commit before it writes (`app.mdm.service.set_sync_status` holds the row
    too). A row being written this moment is left for the next tick, and so is everything when
    this fails: a label is not worth the schedule.
    """
    freed: dict[int, str] = {}
    try:
        reads_syncing = select(MdmSyncState.mdm_connection_id).where(MdmSyncState.status == SyncStatus.syncing.value)
        syncing = (await db.scalars(reads_syncing.with_for_update(skip_locked=True))).all()
        last = await _last_sweeps(db, syncing) if syncing else {}
        for connection_id in syncing:
            if (ended := last.get(connection_id)) == STATUS_RUNNING:
                continue
            quiet = ended in (STATUS_SUCCEEDED, STATUS_INTERRUPTED)
            freed[connection_id] = (SyncStatus.idle if quiet else SyncStatus.failed).value
            await db.execute(
                update(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id).values(status=freed[connection_id])
            )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception(
            "connections left reading as syncing could not be freed; Sync now stays unavailable on them until the next "
            "tick tries again. Check database connectivity."
        )
        return
    if freed:
        logger.warning("connections read as syncing with no sweep running; Sync now is available again", extra={"freed": freed})


async def _mark_collections_reclaimed(db: AsyncSession, reclaimed, *, error: str) -> None:
    """Carry each reclaimed run's verdict onto the collection row it served.

    `collections.last_run_status` is a cache of the newest thing that happened to a
    collection, and every writer of it lives inside `run_one_collection` — inside the frame
    doing the work. A deploy, an OOM kill or a node eviction at 03:12 takes that frame
    with it, so the four in-process writers cover every outcome a run can *report* and
    none of the ways a run can stop reporting. This is the fifth writer, and the only one
    that survives the process.

    **Why it commits with the verdict rather than after it.** The rest of the recording
    here is best-effort by design (`_emit_after_release`): the lock must be freed even if
    the run log and the wire event cannot be written. This is not in that class. The
    collection's cached outcome and the run's verdict are one statement about one event —
    `run_one_collection` commits them together for exactly that reason, and its `closed is
    False` branch says it out loud: "this row's cached outcome must not disagree with the
    history it summarizes." Split across two transactions they can disagree, and if the
    second one fails they disagree *permanently*: the run is no longer `running`, so no
    later reclaim ever revisits it. The blast-radius argument does not carry over either.
    What `_emit_after_release` guards against is an INSERT that cannot be completed — a
    full disk, asyncpg's bind-parameter ceiling — poisoning the transaction of every
    acquisition in the tenant. These are UPDATEs of rows that already exist, keyed by
    primary key, one per stale run and so bounded by connections times lock classes.

    **And why the caller wraps it in a savepoint anyway.** All of that argues the pairing
    is worth having; none of it argues the pairing may outrank the lock, and bare in the
    verdicts' transaction it did. "Unlikely" is not "impossible": any raise in here — a
    statement timeout, a deadlock with the in-frame writer this exists to stand in for, a
    bug in the values above — aborted the transaction the lock-freeing UPDATE was sitting
    in, so every run the reclaim had just failed stayed `running` and every acquisition
    on the connection failed from then on. A blind panel is one morning read wrong; a
    wedged mutex is a fleet that never syncs again until someone edits the database by
    hand. The savepoint concedes nothing on the ordinary path — mark and verdict still
    commit together in one transaction, and there is no gap between two commits for a
    crash to land in, which is what moving this after the commit would have cost. It
    concedes only the failing case: the mark is dropped, the run reads `failed` beside a
    collection still reading `ok`, and #106's panel is blind about that collection. That
    is precisely the defect this function was written to fix, narrowed from *every killed
    sweep* to *an UPDATE that cannot be performed*, and logged by the caller when it
    happens instead of passing silently. Pinned by
    `test_a_mark_that_cannot_be_written_still_frees_the_lock`.

    **`synchronize_session=False`, because the savepoint's rollback is not free.** The
    paragraph above is only true of the *database*. `update(Collection)` is an ORM-enabled
    UPDATE, and left to synchronise it does a second thing: it matches the in-session
    `Collection` instances against the criteria, writes the new values onto them, and
    registers them as altered on the innermost transaction — the savepoint. Rolling that
    savepoint back runs `SessionTransaction._restore_snapshot(dirty_only=True)`, which
    EXPIRES every instance so registered, and under asyncio touching an expired attribute
    raises `MissingGreenlet` rather than lazily reloading. So a batch that marked one
    collection and then failed on the next handed the failure back to the caller anyway,
    by a different door: `acquire` returns normally and the lock genuinely is free, but
    `run_one_collection` — the scheduled tick, the unattended path — reads `collection.id` off
    the instance the tick handed it (`app.mdm.collections`, one line after the
    acquisition) and raises there, *after* `acquire` has committed a fresh `running` run.
    An orphaned `device_sweep` lock, held until the next `run_stale_after_seconds` reclaim
    comes round: the wedged mutex the savepoint was added to prevent, reached by way of
    the ORM session instead of the transaction. Two collection-bearing stale runs in one
    batch is all it takes, which is the ordinary shape of a pod dying while it holds
    `device_sweep` and `catalog`. Pinned by
    `test_a_failed_mark_does_not_orphan_the_lock_it_just_freed`, which holds the caller's
    `Collection` across the failure and reads it unrefreshed; the test above cannot see
    this, because it refreshes first.

    So the statement no longer touches the session — and the session is put back in step
    afterwards instead, by `_resync_marked_collections`, once the marks are committed and
    a rollback can no longer turn that into an expiry. Both halves are load-bearing, and
    the first without the second is a worse bug than the one it fixes: with the
    synchronisation simply off, the caller's instance keeps its pre-mark values, so when
    `run_one_collection` finishes a *successful* sweep and assigns `last_run_status = "ok"`
    over a stale in-memory `"ok"`, the ORM sees no change and leaves the column at the
    mark's `"failed"`. Same day, same connection: the panel would print a permanent alarm
    over a collection that had just succeeded — #106's blind panel again, pointing the
    other way, and self-healing no sooner than the next tick that loads the row fresh.
    That is `test_a_reclaimed_collection_that_then_succeeds_reads_ok`.

    **What the caller's `except Exception` still does not catch.** `BaseException` is not
    `Exception`: an `asyncio.CancelledError` delivered inside this function (shutdown,
    a cancelled task), or a backend that dies mid-mark, unwinds past `_reclaim_stale`'s
    handler and out of `acquire` with the verdicts uncommitted — the bare-in-the-
    transaction failure, on the one class of exception the savepoint's handler declines to
    swallow. Stated rather than caught: swallowing a cancellation to finish committing is
    its own defect, and neither case wedges anything permanently — the next healthy
    acquisition reclaims the same runs, since a run whose verdict never committed is still
    `running` and still without a heartbeat.

    **The freshness guard is what keeps it from lying in the other direction.**
    `collections.last_run_at` is the attempt's start, always later than the start of the
    run the attempt happens inside, so a row whose `last_run_at` is at or after the
    reclaimed run's `started_at` has already recorded its own outcome *for this run* and
    is better informed than the reclaim is. Two cases need that: run-now hands one run to
    every enabled sweep on a connection, and dying inside the fourth must not restamp the
    three that finished; and a process that died in the sliver between committing a
    collection's `ok` and calling `finish` did complete that collection's work.

    **`last_success_at` is not touched.** It is written only where a run actually
    succeeded, an earlier real success stays true, and the reclaim has no way to know
    what the value was before — the in-frame downgrade can *restore* it because it read
    it on the way in; this cannot, and clearing it would make a collection with years of
    history read as never-succeeded, which #106 turns into a louder, wronger row.

    **A run with no `collection_id` marks nothing.** Webhook runs have none by
    construction, which is what keeps this off the webhook collection. So does run-now,
    which acquires at the connection and then runs every sweep the connection has: there
    is no single collection to attribute its death to, and marking all of them would
    overwrite the ones that finished. That gap is real and left open on purpose — the
    scheduled tick, which is the unattended path and the one the panel exists for, always
    passes `collection_id` (`app.mdm.collections.run_one_collection`).
    """
    for row in reclaimed:
        if row.collection_id is None:
            continue
        await db.execute(
            update(Collection)
            # See the docstring: synchronising this UPDATE into the session is what let a
            # dropped mark expire the caller's `Collection` and orphan the lock.
            .execution_options(synchronize_session=False)
            .where(
                Collection.id == row.collection_id,
                or_(
                    Collection.last_run_at.is_(None),
                    Collection.last_run_at < row.started_at,
                ),
            )
            .values(
                last_run_at=row.started_at,
                # The same word `run_one_collection` writes on every other failure, so the
                # panel and the collections list need no second vocabulary.
                last_run_status="failed",
                last_run_summary={
                    "jobId": str(row.id),
                    "trigger": row.trigger,
                    "error": error,
                },
            )
        )


async def _resync_marked_collections(db: AsyncSession, collection_ids: list[int]) -> None:
    """Bring this session's own copies of the marked rows back into line with the table.

    The other half of `_mark_collections_reclaimed`'s `synchronize_session=False`. That
    flag stops the UPDATE reaching into the session *while a savepoint can still roll it
    back into an expiry*; this reads the rows back once the marks are committed and that
    window is shut. One SELECT keyed by primary key, bounded by connections times lock
    classes, and only on a reclaim that actually found something — which is to say only
    after a process died, not on the ordinary acquisition.

    `populate_existing` is the point of it. Without that the ORM returns the instance the
    session already has and leaves its loaded attributes alone, which is precisely the
    stale copy that must not survive: `run_one_collection` holds one across `acquire`, and an
    instance still reading `last_run_status == "ok"` makes its own later assignment of
    `"ok"` a no-op, leaving the row on the mark's `"failed"` for as long as that session
    lives. Overwriting rather than merging is safe here because nothing in this path has
    pending edits to a `Collection` — the reclaim runs at the top of `acquire`, before its
    caller has written anything, and the marks were just committed.

    Suppressed rather than raised, and after the commit rather than inside it, for the
    same reason everything else downstream of `db.commit()` in `_reclaim_stale` is: the
    verdicts are durable and the locks are free by the time this runs, and a read that
    cannot be performed must not become the reason an acquisition fails. What is lost when
    it is suppressed is one session's freshness, which the next tick reloads anyway.
    """
    if not collection_ids:
        return
    with contextlib.suppress(Exception):
        await db.execute(select(Collection).where(Collection.id.in_(collection_ids)).execution_options(populate_existing=True))


async def _record_reclaim(db: AsyncSession, row, *, at: datetime, error: str) -> None:
    """One reclaimed run's log line and run.failed event, once its verdict has committed.

    Per row rather than one attempt for the batch: a reclaim that finds three stale runs
    should not lose all three events because the first one's insert failed. The log line
    rides with the event because they are the same statement about the same run, and
    splitting them would let a run announce its failure on the wire while its own log
    still just stops mid-sweep.
    """

    async def emit() -> None:
        db.add(
            RunLogLine(
                run_id=row.id,
                ts=at,
                level="error",
                message="run failed",
                fields={"error": error},
            )
        )
        await _enqueue_run_failed(
            db,
            run_id=row.id,
            connection_id=row.mdm_connection_id,
            trigger=row.trigger,
            window_start=row.window_start,
            window_end=at,
            error=error,
        )

    await _emit_after_release(db, row.id, RUN_FAILED_EVENT, emit)


async def _comparison_for(db: AsyncSession, connection_id: int, lock_class: str) -> str:
    if lock_class == LOCK_RE_EMIT:
        # Never baseline, never delta: history has no bearing on a run that compares
        # nothing (#356). Said here so `acquire` stays the one place a Run is built.
        return COMPARISON_RE_EMIT
    """Baseline until this connection and lock class have completed one run."""
    seen = await db.execute(
        select(Run.id)
        .where(
            Run.mdm_connection_id == connection_id,
            Run.lock_class == lock_class,
            Run.status == STATUS_SUCCEEDED,
        )
        .limit(1)
    )
    return COMPARISON_DELTA if seen.scalar_one_or_none() is not None else COMPARISON_BASELINE


async def active_run(db: AsyncSession, connection_id: int, lock_class: str) -> Run | None:
    result = await db.execute(
        select(Run).where(
            Run.mdm_connection_id == connection_id,
            Run.lock_class == lock_class,
            Run.status == STATUS_RUNNING,
        )
    )
    return result.scalars().first()


@dataclass(frozen=True, slots=True)
class Acquisition:
    """Either a run this caller started, or the one already holding the lock.

    Both cases are useful to a caller, which is why this is not `Run | None`. Run-now
    returns 202 with a jobID either way: someone clicking it during a cron sweep wants
    to know the fleet is syncing, and pointing them at the running sweep's log answers
    that better than a 409 does (§4.2).
    """

    run: Run
    started: bool


class AcquisitionBusy(RuntimeError):
    """Two run-insertion attempts conflicted without a visible active holder."""

    def __init__(self, connection_id: int, lock_class: str) -> None:
        self.connection_id = connection_id
        self.lock_class = lock_class
        super().__init__(
            f"A run could not be started for connection {connection_id} because another run changed while it was starting. "
            "Retry shortly; if this continues, check the connection's active runs."
        )


def fence_write(db: AsyncSession, run_id: uuid.UUID | None = None) -> None:
    """Require this run to still own its observations when their transaction commits. The run in
    context, or `run_id` where one was acquired and is not entered."""
    context = get_run()
    if context is not None or run_id is not None:
        db.info["run_write"] = run_id or context.id


@event.listens_for(Session, "before_commit")
def _fence_run_commit(session: Session) -> None:
    run_id = session.info.get("run_write")
    if run_id is None or session.in_nested_transaction():
        return
    # The share lock lasts through the commit: a reclaim either already happened
    # (refuse this transaction) or waits until its last observation has committed.
    with session.no_autoflush:
        held = session.scalar(select(Run.id).where(Run.id == run_id, Run.status == STATUS_RUNNING).with_for_update(read=True))
    if held is None:
        raise RunReclaimed(f"run {run_id} was reclaimed before its observations could be saved")


async def hold_run(db: AsyncSession) -> None:
    """`fence_write`, its lock taken now rather than at the commit. For a transaction that also
    locks a collection: a reclaim takes the run and then the collection, as a delete does, and in
    the other order each could hold what the other waits for."""
    fence_write(db)
    await db.run_sync(_fence_run_commit)


@event.listens_for(Session, "after_transaction_end")
def _clear_run_fence(session: Session, transaction) -> None:
    if transaction.parent is None:
        session.info.pop("run_write", None)


async def _keep_alive(tenant_id: uuid.UUID, context: RunContext) -> None:
    """Keep a live run warm during network waits, through its own scoped session."""
    from app.core.database import session_for_tenant

    run_id = context.id
    while True:
        await asyncio.sleep(_HEARTBEAT_INTERVAL_SECONDS)
        if time.monotonic() - context.last_progress >= settings.run_stale_after_seconds:
            logger.warning(
                "Run progress stopped; heartbeat keeper stopped. Check the last run log line and Jamf connectivity; "
                "the next minute tick or acquisition can reclaim this run after its heartbeat expires.",
                extra={"run_id": str(run_id), "connection_id": context.connection_id},
            )
            return
        now = _utcnow()
        try:
            async with asyncio.timeout(5), session_for_tenant(tenant_id) as db:
                await db.execute(
                    update(Run)
                    .where(
                        Run.id == run_id,
                        Run.status == STATUS_RUNNING,
                        Run.heartbeat_at <= now - timedelta(seconds=_HEARTBEAT_INTERVAL_SECONDS),
                    )
                    .values(heartbeat_at=now)
                )
                await db.commit()
        except Exception:
            logger.warning(
                "The run heartbeat could not be saved. Check database connectivity; "
                "if the run is reclaimed, its next observation commit will be refused.",
                extra={"run_id": str(run_id)},
                exc_info=True,
            )


async def _whole(work: Coroutine[object, object, None]) -> None:
    """Await `work` to its end, and only then a cancellation that came meanwhile. A commit cancelled on its way can still
    land, after the stop has looked for its run and found none. How long to wait for it is the stop's to say, each time it
    is called; a loop that closes cancels `work` too, which ends this."""
    task = asyncio.create_task(work)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait([task])
        if not task.cancelled() and (failed := task.exception()):
            logger.warning(
                "stopping: the commit that starts a run failed. Unless it reached the database first, the collection stays "
                "due. Check database connectivity.",
                exc_info=failed,
            )
        raise


def broken_constraint(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)


async def acquire(
    db: AsyncSession,
    connection: MdmConnection,
    *,
    trigger: str,
    lock_class: str = LOCK_DEVICE_SWEEP,
    collection_id: int | None = None,
    due_at: datetime | None = None,
    actor_label: str | None = None,
    on_acquired: Callable[[Run], None] | None = None,
    claim: Callable[[], Awaitable[None]] | None = None,
    poll: bool = False,
) -> Acquisition:
    """Take the run lock for this connection and class, or report who holds it.

    `due_at` is the scheduled occurrence this run serves, and becomes the window the
    run's events are back-dated to. The tick passes the most recent due occurrence
    at claim time, coalescing older missed occurrences into one catch-up run.

    The id is minted here, not left to the column's own default (`app.models.schema.
    Run.id`) — this is the one place a `Run` is ever constructed, and minting explicitly
    keeps that fact visible rather than implicit in a default two files away. `uuid7()`,
    not `uuid.uuid4()`, since #225: `jobID` — this same value — is a correlation key on
    the wire now, and a fan-out sourcetype's `eventstats max(jobID) by serialNumber`
    needs an id that sorts by creation time to mean anything.

    `claim` is awaited with the lock taken, just before the commit, so what it writes stands or
    falls with the run. An exception from it gives up both, once the caller rolls back.

    `poll` says the run is a recent-activity one, which takes a device sweep's lock and is no full
    sweep. The row says so from its first moment: its collection can be deleted, and the run can end
    before it has a window to record.
    """
    # A losing caller owns its transaction and must finish it promptly: a raced
    # stale reclaim may retain a row lock even when its UPDATE matched no rows.
    await _reclaim_stale(db)

    for attempt in range(2):
        now = _utcnow()
        run = Run(
            id=uuid7(),
            mdm_connection_id=connection.id,
            collection_id=collection_id,
            trigger=trigger,
            comparison=await _comparison_for(db, connection.id, lock_class),
            lock_class=lock_class,
            status=STATUS_RUNNING,
            window_start=due_at or now,
            heartbeat_at=now,
            started_at=now,
            actor_label=actor_label,
            **({"coverage_scope": {"poll": True}} if poll else {}),
        )

        try:
            # Nested so the integrity error rolls back the failed INSERT alone. Without the
            # savepoint the whole transaction is poisoned and the caller cannot go on to
            # read the row that beat it.
            async with db.begin_nested():
                db.add(run)
                await db.flush()
        except IntegrityError as exc:
            if broken_constraint(exc) != "uq_run_active_lock":
                raise
            holder = await active_run(db, connection.id, lock_class)
            if holder is None:
                if attempt == 1:
                    raise AcquisitionBusy(connection.id, lock_class) from None
                continue
            logger.info(
                "run already in flight for this connection",
                extra={
                    "connection_id": connection.id,
                    "lock_class": lock_class,
                    "holder_job_id": str(holder.id),
                    "holder_trigger": holder.trigger,
                    "trigger": trigger,
                },
            )
            return Acquisition(run=holder, started=False)

        # Publish the candidate identity before awaiting commit: cancellation can land
        # after PostgreSQL commits but before this await returns. The caller can then
        # reload just this row after rollback, without ever closing a joined holder.
        if on_acquired is not None:
            on_acquired(run)
        run_id = run.id  # a failed commit expires the row
        if claim is not None:
            await claim()
            # Held from before the commit, not from its entry: a stop that comes during the commit or the
            # line below leaves a run nobody entered, with the claim made, and has to find it.
            _held[run_id] = _Held(run.tenant_id, lock_class, asyncio.current_task())
        try:
            await (db.commit() if claim is None else _whole(db.commit()))
            await log(db, run, "info", "run started", trigger=trigger, comparison=run.comparison, lockClass=lock_class)
        except Exception:  # not a cancellation
            _held.pop(run_id, None)
            raise
        return Acquisition(run=run, started=True)


@dataclass(frozen=True, slots=True)
class _Held:
    """A run this process is performing, as the stop needs it: whose rows, which sentence, and
    the task to cancel."""

    tenant_id: uuid.UUID | None
    lock_class: str
    task: asyncio.Task | None


# The runs this process is performing: entered (below), or acquired with a claim (`acquire`), and not yet left.
_held: dict[uuid.UUID, _Held] = {}
# The runs the stop has taken from their tasks and not yet closed. Apart from `_held`, because a
# cancelled task leaves `entered` — and so `_held` — before the stop reaches its row.
_ending: dict[uuid.UUID, _Held] = {}
# The tasks the stop cancelled, and how often, so their frames can tell its cancellations from anyone else's.
_cancelled: weakref.WeakKeyDictionary[asyncio.Task, int] = weakref.WeakKeyDictionary()
# From the first `stop_held_runs` until `allow_runs`, the last thing the application's shutdown does.
_stopping = False


def stopping() -> bool:
    """Whether this process has begun to stop: a run entered from now on ends at once."""
    return _stopping


# How long the stop waits for the tasks it cancelled to unwind, and how long one tenant's
# closing statements may take. Each is a bound, not a pause: a sweep waiting on Jamf unwinds
# at once, and both together stay well inside the Mac shell's 15 seconds and Docker's 10.
# Both calls of the stop against a database that has stopped answering do not: the process is then
# killed, with nothing it could still have written.
_STOP_SETTLE_SECONDS = 3.0
_STOP_CLOSE_SECONDS = 3.0


def _end_for_stop(run_id: uuid.UUID, held: _Held) -> None:
    """Hand one held run to the stop: its row is the stop's to close, and its task is cancelled."""
    _ending[run_id] = held
    if held.task is not None and not held.task.done():
        _cancelled[held.task] = _cancelled.get(held.task, 0) + 1
        held.task.cancel()


@contextlib.asynccontextmanager
async def entered(run: Run) -> AsyncIterator[RunContext]:
    """Make `run` the active run for everything called inside.

    Entered by whoever acquired it *and* by a caller reusing one acquired elsewhere —
    the background task behind run-now takes the run from the request that acquired it,
    and a fresh task has a fresh context to establish.

    The outermost entry is also what makes the run one this process holds (#1089), unless
    `acquire` already did because it was given a claim: from here until it is left,
    `stop_held_runs` can end it. One entered after this process began to
    stop — a Sync now the server answered a moment before — ends at once, before any work.
    """
    context = RunContext(
        id=run.id,
        connection_id=run.mdm_connection_id,
        collection_id=run.collection_id,
        trigger=run.trigger,
        comparison=run.comparison,
        lock_class=run.lock_class,
        window_start=run.window_start,
    )
    previous = get_run()
    if previous is not None and previous.id == context.id:
        context = previous  # nested callers must update the keeper's same progress clock
    token = set_run(context)
    keeper = None
    outermost = previous is None or previous.id != run.id
    if outermost:
        held = _held[run.id] = _Held(run.tenant_id, run.lock_class, asyncio.current_task())
        if _stopping:
            _end_for_stop(run.id, held)
        elif run.tenant_id is not None:
            keeper = asyncio.create_task(_keep_alive(run.tenant_id, context))
    try:
        yield context
    finally:
        try:
            if keeper is not None:
                keeper.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await keeper
                if asyncio.current_task().cancelling():
                    raise asyncio.CancelledError
        finally:
            if outermost:
                # The id the context took at entry, never `run.id`: a rollback in the body expires
                # the row, and reading an expired attribute under asyncio raises.
                _held.pop(context.id, None)
            reset_run(token)


def held_collection_runs() -> dict[uuid.UUID, list[uuid.UUID]]:
    """The collection runs this process is performing, run ids by tenant (#1089): each device sweep
    and catalog refresh entered, or acquired with a claim, and not yet left or taken by the stop. They are what a stop ends as
    interrupted and what then runs again on its schedule, so they are what LoonInspect.app's shell
    asks about before an update is installed (`app.api.shell`). A webhook run, one computer's
    update and a re-emit are not collection runs and are not here."""
    held: dict[uuid.UUID, list[uuid.UUID]] = {}
    for run_id, run in list(_held.items()):
        if run.lock_class in (LOCK_DEVICE_SWEEP, LOCK_CATALOG) and run.tenant_id is not None and run_id not in _ending:
            held.setdefault(run.tenant_id, []).append(run_id)
    return held


def interrupted_error(lock_class: str) -> str:
    """What an interrupted run's row and log say (#1089): what stopped, and what happens next.

    The first half is this instance's: LoonInspect.app's shell stops its backend at Quit, at
    an update and at a restart, the container stops at `docker stop`, a deploy or a restart,
    and neither backend can tell which from the SIGTERM. The second half is the run's: a
    collection runs again on its schedule, one computer is read again by the next sweep, and a
    re-emit, which has no schedule and asks Jamf nothing, is started again by hand.
    """
    stopped = "LoonInspect quit" if settings.instance_kind == "mac-app" else "the LoonInspect container stopped"
    if lock_class == LOCK_RE_EMIT:
        return f"interrupted: {stopped} while this re-emit was in progress; start it again from Settings › Connections"
    after = (
        "it runs again on its schedule"
        if lock_class in (LOCK_DEVICE_SWEEP, LOCK_CATALOG)
        else "the next sweep reads this computer again"
    )
    return f"interrupted: {stopped} while this run was waiting on Jamf; {after}"


def allow_runs() -> None:
    """Take the stop back. Nothing in this process starts a run after the application's shutdown; a process that
    serves the application again (the tests do) starts with runs allowed."""
    global _stopping
    _stopping = False
    _ending.clear()
    _held.clear()


async def stop_held_runs() -> int:
    """End every run this process holds as interrupted (#1089); the number closed.

    Called twice as the process stops. `app.serve`'s server calls it the moment it is told to
    stop, before uvicorn's graceful shutdown waits on its requests, and ends every run held then,
    the scheduler's included: a Sync now's sweep is a request's background task, and one waiting
    on Jamf held the drain past the Mac shell's 15 seconds, to be killed with its row still
    `running` — a lock the next start honoured for five minutes and then reclaimed as a failure.
    The application's shutdown calls it again, as the backstop: for a run entered while uvicorn
    drained, and for every held run under a server other than `app.serve`'s, which never made
    the first call. Runs stay refused from the first call until `allow_runs`.

    Each held task is cancelled where it stands, but for the commit that takes a scheduled run, which
    is finished first (`_whole`), and given a moment to unwind; what its run had committed stays. A
    commit that outlasts the first call's wait is waited for again, and its run looked for again, by the second.
    Then each row still `running` is closed `interrupted`, with its sentence on
    the row and in its log, and the release is committed before anything else is written — a
    finished row, not a stale one, so the next acquisition starts at once. Nothing reaches the
    wire: the run did not complete, and a quit pages nobody. A device sweep's connection stops
    reading `syncing`, or the Connections settings page would hold Sync now disabled until the
    next sweep. The collection keeps its last outcome: an interruption is neither a failure for
    Needs Attention to raise nor a success, and its schedule decides when it runs again.

    A row the stop cannot close, or one committed after the last look, stays `running`, and the next
    start reclaims it as before.
    """
    global _stopping
    _stopping = True
    waiting: dict[asyncio.Task, uuid.UUID] = {}
    for run_id, held in list(_held.items()):
        if held.task is asyncio.current_task():
            _ending[run_id] = held  # never the stop's own task: cancelling it would end the stop
            continue
        _end_for_stop(run_id, held)
        if held.task is not None and not held.task.done():
            waiting[held.task] = run_id
    if waiting:
        _, unwinding = await asyncio.wait(waiting, timeout=_STOP_SETTLE_SECONDS)
        if unwinding:
            logger.warning(
                "stopping: %d task(s) holding a run did not end within %.0fs of being cancelled; their runs are closed as "
                "interrupted regardless. Each run's log (GET /api/runs/<jobId>/log) says what it was doing last. If the "
                "process then had to be killed (shell.log: 'the backend did not stop within 15 s'; a container's exit "
                "code 137), report it with these run ids",
                len(unwinding),
                _STOP_SETTLE_SECONDS,
                extra={"run_ids": sorted(str(waiting[task]) for task in unwinding)},
            )
    return await _close_ending()


async def _close_ending() -> int:
    from app.core.database import session_for_tenant

    by_tenant: dict[uuid.UUID, list[tuple[uuid.UUID, _Held]]] = {}
    for run_id, held in list(_ending.items()):
        if held.tenant_id is None:
            _ending.pop(run_id, None)  # nothing to scope a session by; never so for a stored run
            continue
        by_tenant.setdefault(held.tenant_id, []).append((run_id, held))
    closed = 0
    for tenant_id, ending in by_tenant.items():
        try:
            async with asyncio.timeout(_STOP_CLOSE_SECONDS), session_for_tenant(tenant_id) as db:
                closed += await _close_interrupted(db, ending)
        except Exception:
            logger.warning(
                "stopping: could not close %d run(s) as interrupted; each stays running until the next start "
                "reclaims it. Check database connectivity.",
                len(ending),
                extra={"run_ids": [str(run_id) for run_id, _ in ending]},
                exc_info=True,
            )
            continue
        for run_id, _ in ending:
            _ending.pop(run_id, None)
    return closed


async def _close_interrupted(db: AsyncSession, ending: list[tuple[uuid.UUID, _Held]]) -> int:
    now = _utcnow()
    closed = []
    for run_id, held in ending:
        error = interrupted_error(held.lock_class)
        row = (
            await db.execute(
                update(Run)
                .where(Run.id == run_id, Run.status == STATUS_RUNNING)
                .values(status=STATUS_INTERRUPTED, finished_at=now, window_end=now, heartbeat_at=now, error=error)
                .returning(Run.id, Run.mdm_connection_id, Run.lock_class)
            )
        ).first()
        if row is not None:  # a run that finished on its own before the stop reached it keeps its verdict
            closed.append((row, error))
    # The release, alone and first, as `finish` commits it: the lines below cannot take it back.
    await db.commit()
    if not closed:
        return 0
    logger.info(
        "stopping: ended %d run(s) this process held as interrupted",
        len(closed),
        extra={"run_ids": [str(row.id) for row, _ in closed]},
    )
    try:
        for row, error in closed:
            db.add(RunLogLine(run_id=row.id, ts=now, level="warning", message=error))
        sweeping = {row.mdm_connection_id for row, _ in closed if row.lock_class == LOCK_DEVICE_SWEEP}
        if sweeping:
            await db.execute(
                update(MdmSyncState)
                .where(MdmSyncState.mdm_connection_id.in_(sweeping), MdmSyncState.status == SyncStatus.syncing.value)
                .values(status=SyncStatus.idle.value)
            )
        await db.commit()
    except Exception:
        with contextlib.suppress(Exception):
            await db.rollback()
        logger.warning(
            "stopping: the interrupted runs are closed, and their log lines could not be written. Check database connectivity.",
            extra={"run_ids": [str(row.id) for row, _ in closed]},
            exc_info=True,
        )
    return len(closed)


async def cancel_for_stop(cancel: Callable[[], None]) -> None:
    """Call `cancel`, and count what it cancels, of the tasks the stop had cancelled already, as the stop's: the scheduler's
    shutdown, which cancels a tick that outlasted both of the stop's waits. It does so in a callback of the loop's, so the
    count before it is taken in the callback just ahead, and the one after it in the step just behind: no task runs in between."""
    before: dict[asyncio.Task, int] = {}
    asyncio.get_running_loop().call_soon(lambda: before.update({task: task.cancelling() for task in _cancelled}))
    cancel()
    await asyncio.sleep(0)
    for task, count in before.items():
        _cancelled[task] += task.cancelling() - count


def stop_cancelled() -> bool:
    """Whether the cancellation unwinding this task is the stop's alone, each one it made taken back (#1089).

    For the frame at the top of a task that performs runs. True: the stop is closing this
    task's run as interrupted, and the task ends here, quietly, rather than reporting a crash
    to uvicorn or the scheduler. False: someone else's cancellation, which the caller re-raises.
    """
    task = asyncio.current_task()
    if task is None or task not in _cancelled:
        return False
    for _ in range(_cancelled.pop(task)):
        task.uncancel()
    return task.cancelling() == 0


def ends_at_stop(work: Callable[..., Awaitable[None]]) -> Callable[..., Awaitable[None]]:
    """A task that performs runs — run-now's background task, the minute tick — ends quietly
    when the stop cancels it (`stop_cancelled`)."""

    @functools.wraps(work)
    async def performing(*args: object, **kwargs: object) -> None:
        try:
            await work(*args, **kwargs)
        except asyncio.CancelledError:
            if not stop_cancelled():
                raise

    return performing


async def log(db: AsyncSession, run: Run, level: str, message: str, **fields: object) -> None:
    """Append one engine line, and commit it.

    Committed on its own rather than riding the caller's transaction: the point of the
    log is that someone watching run-now sees progress *while* the run is in flight, and
    a line that only lands when the sweep commits forty minutes later is a line nobody
    reads. Cheap enough to be unconditional — this is called at milestones and every few
    hundred devices, never per device.
    """
    db.add(
        RunLogLine(
            run_id=run.id,
            ts=_utcnow(),
            level=level,
            message=message[:512],
            fields=fields or None,
        )
    )
    await db.commit()


def note_progress() -> None:
    """Progress belongs to the worker; the independent keeper must not invent it."""
    if context := get_run():
        context.last_progress = time.monotonic()


async def beat(db: AsyncSession, run: Run) -> None:
    """Keep the run alive. Throttled — safe to call per device.

    Conditional on the row still being `running` (#94). The reclaim frees the lock by
    failing a quiet row; a heartbeat written unconditionally would let the process the
    reclaim declared dead keep its row looking warm while a second sweep runs beside
    it. Zero rows updated means the run is no longer this process's to keep alive, and
    the raise is what stops the ingest loop before it commits more work under a jobID
    whose verdict is already written.
    """
    note_progress()
    now = _utcnow()
    if run.heartbeat_at and (now - run.heartbeat_at).total_seconds() < _HEARTBEAT_INTERVAL_SECONDS:
        return
    held = await db.execute(
        update(Run).where(Run.id == run.id, Run.status == STATUS_RUNNING).values(heartbeat_at=now).returning(Run.id)
    )
    if held.scalar_one_or_none() is None:
        # Read before the rollback: rollback expires ORM state, and touching an
        # expired attribute under asyncio raises instead of lazily refreshing.
        run_id, lock_class = run.id, run.lock_class
        await db.rollback()
        logger.warning(
            "heartbeat refused: run was reclaimed; aborting this process's work",
            extra={"run_id": str(run_id), "lock_class": lock_class},
        )
        raise RunReclaimed(f"run {run_id} was reclaimed while this process was still working it")
    run.heartbeat_at = now
    await db.commit()


# The first of the two numbers of the lock below; the second is the connection. #393 is the limit it serves.
_ALARM_LOCK = 393


async def _already_alarmed_today(
    db: AsyncSession, *, connection_id: int, error: str | None, now: datetime, also_said_as: Sequence[str] = ()
) -> bool:
    """Was `run.failed` already raised today for this connection with this exact error, or with one of `also_said_as`?

    The whole of #393's rate limit, and it needs no table, no column and no memory: the outbox is the record of what was
    raised and when, and keeps a day of it at the least (`event_outbox_retention_days`).

    **Ask and raise in one transaction, one run at a time.** The lock is the connection's, and lasts until the caller's
    commit, which is also what makes its alarm visible to the next run that asks. It used to ask `runs` whether another had
    failed. Every run is closed as failed before it asks, so runs refused at the same moment each found the others, and
    the day had no alarm at all. Asking the outbox also means that an alarm that was lost is not counted as raised.

    Deliberately an exact match on the error text rather than a category: the sentence names the connection and the field,
    so "the same failure" and "the same sentence" are the same thing, and a connection that starts failing for a
    *different* reason gets its own alarm the same hour. UTC day, because every other boundary in the run object is UTC.

    `also_said_as` is for one failure that names what each run was reading: a refusal by Jamf Pro is one sentence on a
    sweep and another on a webhook, and one thing to fix. The caller lists the others whole, so this stays an exact match.
    """
    if not error:
        return False
    await db.execute(select(func.pg_advisory_xact_lock(_ALARM_LOCK, connection_id)))
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    raised = await db.execute(
        select(EventOutbox.id)
        .where(
            EventOutbox.event_type == RUN_FAILED_EVENT,
            EventOutbox.payload["connectionID"].astext == str(connection_id),
            EventOutbox.payload["error"].astext.in_({_error_summary(said) for said in (error, *also_said_as)}),
            EventOutbox.created_at >= day_start,
            EventOutbox.created_at < day_start + timedelta(days=1),
        )
        .limit(1)
    )
    return raised.first() is not None


async def finish(
    db: AsyncSession,
    run: Run,
    *,
    ok: bool,
    device_count: int = 0,
    group_count: int = 0,
    devices_processed: int = 0,
    devices_failed: int = 0,
    observations: dict | None = None,
    error: str | None = None,
    standing: bool = False,
    also_said_as: Sequence[str] = (),
    alarm: bool = True,
    release_timeout: float | None = None,
    bookkeeping_timeout: float | None = None,
) -> bool:
    """Close the run, releasing the lock. True when this call is what closed it.

    A separate UPDATE rather than an ORM write on `run`, because the failure path
    reaches here with a rolled-back session whose identity map cannot be trusted — the
    one moment it matters most that the lock is actually released. The RETURNING clause
    carries the identity fields the events below need, for the same reason: read from
    the row the UPDATE just matched, never from ORM state a rollback may have expired.

    Conditional on `running`, for the same reason the heartbeat is (#94). A run the
    reclaim already failed is closed, and its row — status, error, the reclaim's
    timestamps — is the verdict an auditor reads. A late `succeeded` written over it is
    the double-run record this row exists to rule out; a late `failed` is no better,
    because it swaps the reclaim's accounting for the zombie's. Refusal is a return
    value rather than a raise: every caller is either already done or inside an
    exception handler, where raising would mask the error being handled. The refusal is
    logged here; the call site decides what, if anything, is left to unwind.

    A device-sweep or webhook run also emits `run.completed` (#92, widened to webhooks
    by #224) — RUN_COMPLETED_LOCK_CLASSES, not `ok`, decides that: a run that closes
    `failed` gets one too, with `status: "failed"` on it, same as a sweep. And any run
    that closes `failed` also emits `run.failed` (#103) — every trigger and every lock
    class, including LOCK_CATALOG, which run.completed still excludes; a failed catalog
    run is exactly as silent as a failed sweep. Neither fires for a refused finish — the
    reclaim's verdict stands, and the reclaim already emitted its own run.failed when it
    wrote that verdict, so a second event here would double-count one failure.

    **`standing` is the tick storm's off switch (#393).** A failure that will recur
    identically until a person edits the connection — a stored credential that is not a
    credential — is worth one alarm, not one per tick: the connection's sweeps failed all
    night at ten-minute intervals and the outbox carried every one of them to every
    destination. The run row still records the refusal every time, and so does the run
    log; only the event is rationed, to at most one per connection per UTC day. The
    mechanism is a SELECT against the outbox itself — "was this connection's alarm for this
    error raised today?" — because the alarm is already durable state that outlives a
    restart, and the alternatives (a new table, a column, a process-memory latch) each cost
    more than the thing they suppress. `also_said_as` lists the sentences other runs give the
    same failure, for one that names what was being read.

    Both are enqueued AFTER the release commits, not with it (`_emit_after_release`).
    They used to ride the same transaction as the status flip, which paired them
    perfectly and made the release hostage to an INSERT: one that failed rolled the
    release back with it, the row stayed `running`, and the reclaim on every subsequent
    acquire — for every connection — failed on the same INSERT. The pairing was worth
    less than the mutex.

    **A failure recorded by a frame the stop cancelled is not one (#1089).** The webhook and
    the device update each close their run `failed` when their task is cancelled, and the
    stop is what cancels it: written, that close would page someone for a quit. It is refused
    here, unwritten, and the stop closes the run `interrupted` (`stop_held_runs`).
    """
    run_id = run.id
    if not ok and asyncio.current_task() in _cancelled:
        return False
    now = _utcnow()
    status = STATUS_SUCCEEDED if ok else STATUS_FAILED
    async with asyncio.timeout(release_timeout):
        if db.info.get("run_write") is not None:
            # Validate pending fenced writes before our own terminal status change.
            # The share lock still protects them through this release's commit.
            await db.run_sync(_fence_run_commit)
            db.info.pop("run_write", None)
        closed = await db.execute(
            update(Run)
            .where(Run.id == run.id, Run.status == STATUS_RUNNING)
            .values(
                status=status,
                finished_at=now,
                window_end=now,
                heartbeat_at=now,
                device_count=device_count,
                group_count=group_count,
                devices_processed=devices_processed,
                devices_failed=devices_failed,
                observations=observations or None,
                error=error,
            )
            .returning(
                Run.id, Run.mdm_connection_id, Run.trigger, Run.comparison, Run.lock_class, Run.window_start, Run.coverage_scope
            )
        )
        row = closed.first()
        # The release, committed alone and first. Everything else this close records — the
        # two wire events, the log line, the posture snapshot — happens after this line and
        # cannot take the lock back down with it.
        await db.commit()

    async def record_close() -> bool:
        if row is None:
            logger.warning(
                "finish refused: run is not running (reclaimed); its recorded verdict stands",
                extra={
                    "run_id": str(run.id),
                    "attempted_status": STATUS_SUCCEEDED if ok else STATUS_FAILED,
                },
            )
            # Into the run's own log as well: the evidence trail should show the late
            # finisher came back and was turned away, not just that the run went quiet.
            await log(
                db,
                run,
                "warning",
                "finish refused: this run was reclaimed; a late result was discarded",
                attemptedStatus=STATUS_SUCCEEDED if ok else STATUS_FAILED,
                deviceCount=device_count,
            )
            return False
        if row.lock_class in RUN_COMPLETED_LOCK_CLASSES:

            async def emit_completed() -> None:
                await _enqueue_run_completed(
                    db,
                    run_id=row.id,
                    connection_id=row.mdm_connection_id,
                    trigger=row.trigger,
                    lock_class=row.lock_class,
                    comparison=row.comparison,
                    closed_at=now,
                    status=status,
                    device_count=device_count,
                    devices_processed=devices_processed,
                    devices_failed=devices_failed,
                )

            await _emit_after_release(db, row.id, RUN_COMPLETED_EVENT, emit_completed)
        if not ok and alarm:
            rationed = False

            async def emit_failed() -> None:
                nonlocal rationed
                if standing:
                    rationed = await _already_alarmed_today(
                        db, connection_id=row.mdm_connection_id, error=error, now=now, also_said_as=also_said_as
                    )
                    if rationed:
                        return
                await _enqueue_run_failed(
                    db,
                    run_id=row.id,
                    connection_id=row.mdm_connection_id,
                    trigger=row.trigger,
                    window_start=row.window_start,
                    window_end=now,
                    error=error,
                )

            # Its own attempt, not one transaction shared with run.completed above. A failed
            # device sweep or webhook run emits both, and the alarm is the one an operator
            # is paged by: losing it because the heartbeat beside it could not be written
            # would be the worst possible pairing to keep.
            await _emit_after_release(db, row.id, RUN_FAILED_EVENT, emit_failed)
            if rationed:
                await log(
                    db,
                    run,
                    "info",
                    "run.failed not emitted: this connection already reported this failure today",
                    error=error,
                )
        await log(
            db,
            run,
            "info" if ok else "error",
            "run finished" if ok else "run failed",
            deviceCount=device_count,
            groupCount=group_count,
            seconds=round((now - run.started_at).total_seconds(), 1),
            error=error,
            # Only when something failed: the common all-clear line stays as short as it
            # has always been, and a non-zero count is the anomaly worth a field.
            **({"devicesFailed": devices_failed} if devices_failed else {}),
        )
        scope = row.coverage_scope or {}
        if row.lock_class == LOCK_DEVICE_SWEEP and not scope.get("poll") and scope.get("kind") != "recent_activity":
            # Deliberately narrower than RUN_COMPLETED_LOCK_CLASSES above: a posture snapshot
            # is a fleet-wide capture, and a webhook run touched exactly one device, so #224
            # widening run.completed did not widen this.
            #
            # The posture snapshot (#102, docs/posture-snapshot.md): the last act of every
            # closed full sweep, success AND failure — a failed night's database state is
            # real, and the failed run id on the rows is what makes staleness visible. Only
            # after the terminal status is committed, so a capture reads the run it stamps;
            # never for a refused finish, whose reclaim already recorded (or will record)
            # its own close. A capture failure is logged and swallowed — a night can lose
            # its snapshot, it must never lose its sweep.
            from app.core.posture import record_full_sweep_snapshot  # local: posture reads this module's vocabulary

            try:
                written = await record_full_sweep_snapshot(db, run_id=row.id)
                await log(db, run, "info", "posture snapshot captured", keys=written)
            except Exception:
                with contextlib.suppress(Exception):
                    await db.rollback()
                logger.exception("posture snapshot failed; the run's verdict stands", extra={"run_id": str(row.id)})
        return True

    try:
        async with asyncio.timeout(bookkeeping_timeout):
            return await record_close()
    except TimeoutError:
        await db.rollback()
        logger.warning(
            "Run close bookkeeping timed out; the recorded verdict stands. Check database connectivity and this run's log.",
            extra={"run_id": str(run_id)},
        )
        return row is not None


async def purge_runs(db: AsyncSession, retention_days: int) -> int:
    """Drop finished runs past retention. Log lines go with them by cascade.

    Follows `audit_retention_days` (30) rather than `event_outbox_retention_days` (7):
    the run log is what someone opens to answer "did this run last month", so a week is
    too short to serve its own purpose. It is also far smaller than the outbox, which
    carries a row per event per destination.
    """
    cutoff = _utcnow() - timedelta(days=retention_days)
    # retention-clock: runs — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
    result = await db.execute(sa_delete(Run).where(Run.status != STATUS_RUNNING, Run.finished_at < cutoff))
    await db.commit()
    return result.rowcount or 0
