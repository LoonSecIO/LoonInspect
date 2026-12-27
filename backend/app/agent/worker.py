"""The standing orders' worker: what asks a kept question again, every 24 hours, as its author (#1169).

**A loop, one pass a minute.** Started in the lifespan when the scheduler is on, beside the two
loops already there, and stopped before the process's runs are (`stop`). A pass makes at most one
order's run in this process, then the loop waits PASS_GAP. The organizations are taken in turn,
starting after the one whose order ran last, each inside its own `tenant_job`: the actor is the
system acting for that organization, and the session is bound to it.

**An organization is passed over** unless standing orders, Ask and AI features are on, the
AI-inference consent is given, and, once an order is due, the saved card resolves to a model on
this machine or a private network, as a person's question needs (`app.api.agent._card`). Why is
logged when it changes, not every minute. An organization whose turn fails (an unreadable card
key, a database error there) is passed over in that pass, and logged once while it fails the same
way, by the fault's type and place and never its text: one organization never stops another's.

**One order's run** (design: docs/auth-design.md §4.11):

1. Rows a stopped process left running are settled (`runs.settle`), so they count in the budget.
2. The order that has waited longest is named (`orders.due`), and the pod's one place is taken for
   it (`runs.take_for_order`). While anyone's run holds the place nothing starts, and while this
   run holds it whoever asks is told the agent is answering another question, its author included.
3. Under the organization's lock, the budget (DAILY_TOKENS, ruled 2026-12-20) is read and the order
   is claimed for `claim_seconds()` from then (`orders.claim`). With no room left the order is not
   run, its last outcome says `budget`, and the pass goes on to the next organization.
4. Only then is the run's grant asked for (`run_grant.acting_for_order`). A refusal that only the
   author can put right pauses the order under the grant's word until they renew it (`ON_REFUSAL`),
   with one `agent.order.paused`, unless a renewal has landed since the claim read the order; any
   other lets the claim go and writes nothing.
5. The run's row is written with the claim, in one commit, and the run is the person's route's own
   task (`app.api.agent._answer`): the same model door, the same caps and the same endings.
6. What it came to is written on the order (`findings.record`), with that run's id and no other.
   Its third miss in a row pauses the order, and the worker writes `agent.order.paused`.
7. The claim is given back with the next run INTERVAL after this one began (`orders.release`).

**When the process stops** during a run, the run ends `interrupted`, is recorded, and the order is
owed it once: it stays due and runs at the next start. A second interruption in a row waits the
full 24 hours. When the process is killed nothing is written: the claim runs out, the next pass
settles the row, which counts in the budget as a whole run, and the order, still due, runs again.

**Nothing here sends.** A finding is a row its author reads. This module imports no outbox and no
exchange (`tests/test_ai_structure.py`, S1).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import findings, orders, runs
from app.agent.run import INTERNAL_ERROR, MAX_INPUT_TOKENS
from app.api import agent as asking
from app.api.agent_orders import TARGET
from app.api.agent_orders import switched_on as orders_switched_on
from app.core import run_grant, work_hold
from app.core.ai import ai_features_enabled
from app.core.audit import AuditAction, audit
from app.core.tenant_jobs import operational_tenant_ids, tenant_job
from app.models.schema import DataSharingSettings

logger = logging.getLogger(__name__)

# The wait after each pass, and so the least time between two orders' runs in this process.
PASS_GAP = timedelta(minutes=1)
# B2 (ruled 2026-12-20): the input tokens one organization's standing-order runs may use in any 24
# hours. A run starts only while the most one run may use is still left of it.
DAILY_TOKENS = 1_000_000
RESERVE = MAX_INPUT_TOKENS
# What a claim holds beyond the run's grant and the two endings a run can write.
CLAIM_SLACK_SECONDS = 10.0
# How long the process's stop waits for the worker: the run's stop, then its record and its release.
STOP_SECONDS = runs.STOP_WAIT_SECONDS + 2 * asking.ENDING_SECONDS


def claim_seconds() -> float:
    """How long a claim holds an order: longer than its run can last (the grant's lifetime), the
    run's ending and the worker's own writes after it. A claim that runs out was left by a process
    that stopped, so its row is settled by then."""
    return run_grant.lifetime_seconds() + 2 * asking.ENDING_SECONDS + CLAIM_SLACK_SECONDS


# What a refusal of an order's grant does, for every word the grant can be refused with
# (`app.core.auth.order_refusal`). Nothing is written for the first two: the order's own row says
# why it ended, or it runs once the switch is on again. The rest wait for their author.
LET_GO = "let_go"
STAY_DUE = "stay_due"
WAIT = "wait"
ON_REFUSAL: dict[str, str] = {
    "order_ended": LET_GO,
    "setting_off": STAY_DUE,
    **dict.fromkeys(orders.WAITING, WAIT),
}

# Why an organization's orders are not run, as the log says it when that changes.
ORDERS_OFF = "orders_off"
SKIPPED: dict[str, str] = {
    ORDERS_OFF: "standing orders are turned off",
    "agent_off": "Ask is turned off",
    "ai_off": "AI features are turned off",
    "no_consent": "the AI-inference consent is not given",
    "no_card": asking.NO_CARD,
    "card_not_local": asking.NOT_LOCAL,
    orders.BUDGET: "the organization's standing orders have used their model budget for the last 24 hours",
}

# What one organization's turn came to.
RAN = "ran"
BUSY = "busy"
NOTHING = "nothing"

_last: uuid.UUID | None = None  # the organization whose order ran last; the next pass starts after it
_noted: dict[uuid.UUID, str | None] = {}  # why each organization was last passed over, as last logged


def reset_for_tests() -> None:
    global _last
    _last = None
    _noted.clear()


def _note(tenant_id: uuid.UUID, reason: str | None) -> None:
    """Log why an organization's orders are not run, or that they are again, when that changes.
    An organization nobody has turned standing orders on in says nothing."""
    if _noted.get(tenant_id, ORDERS_OFF) == reason:
        return
    _noted[tenant_id] = reason
    named = {"tenant_id": str(tenant_id), "reason": reason}
    if reason is None:
        logger.info("standing orders are run in this organization", extra=named)
    else:
        logger.info("standing orders are not run in this organization: %s", SKIPPED[reason], extra=named)


async def _off(db: AsyncSession) -> str | None:
    """The first switch that is off for the organization, or None: the switches a person's keep
    needs, read as its route reads them. The consent is read and not made: an absent row is off."""
    if not await orders_switched_on(db):
        return ORDERS_OFF
    if not await asking.switched_on(db):
        return "agent_off"
    if not await ai_features_enabled(db):
        return "ai_off"
    if not await db.scalar(select(DataSharingSettings.ai_inference)):
        return "no_consent"
    return None


def _in_turn(tenant_ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """The organizations, starting after the one whose order ran last."""
    ordered = sorted(tenant_ids, key=str)
    if _last in ordered:
        after = ordered.index(_last) + 1
        ordered = ordered[after:] + ordered[:after]
    return ordered


async def tick(app: Any) -> bool:
    """One pass: at most one order's run in this process. True when one ran. While a run of
    anyone's holds the pod's place the pass ends there, and nothing starts. An organization whose
    turn fails (an unreadable card key, a database error there) is logged and passed over, and the
    next organization's turn goes on: one organization never stops another's orders."""
    global _last
    if work_hold.held():  # a managed update of the Mac app is waiting (#1116); the orders stay due
        return False
    for tenant_id in _in_turn(await operational_tenant_ids()):
        try:
            turn = await _organization(tenant_id, app)
        except Exception as fault:
            _failed(tenant_id, fault)
            continue
        if turn == RAN:
            _last = tenant_id
            return True
        if turn == BUSY:
            return False
    return False


def _failed(tenant_id: uuid.UUID, fault: Exception) -> None:
    """Log that an organization's turn failed, once while it fails at the same place: its type and
    where it was raised, never its text, which can hold a question or a value (`asking._where`).
    The next turn there that runs or is passed over for a reason says so (`_note`)."""
    where = asking._where(fault)
    if _noted.get(tenant_id) == where:
        return
    _noted[tenant_id] = where
    logger.error(
        "a standing order's turn failed in this organization: %s. Its orders are tried again at the next pass, and "
        "the other organizations' turns go on (docs/troubleshooting.md §57)",
        where,
        extra={"tenant_id": str(tenant_id), "reason": "fault"},
    )


async def _organization(tenant_id: uuid.UUID, app: Any) -> str:
    """One organization's turn: its longest-waiting due order, run if it may be."""
    async with tenant_job(tenant_id) as db:
        if (off := await _off(db)) is not None:
            _note(tenant_id, off)
            return NOTHING
        await runs.settle(db)
        now = datetime.now(UTC)
        due = await orders.due(db, now)
        if due is None:
            _note(tenant_id, None)
            return NOTHING
        try:
            card, address = await asking._card(db)
        except asking.Refused as refused:
            _note(tenant_id, refused.reason)
            return NOTHING
        run_id = uuid.uuid4()
        try:
            place = runs.take_for_order(run_id, due.id, due.account_id, tenant_id)
        except runs.Busy:
            return BUSY
        try:
            return await _claimed(db, place, due, now, card, address, app)
        finally:
            if place.task is None:  # no run started: nothing else gives the place back
                runs.give_back(run_id)


async def _claimed(db: AsyncSession, place: runs.Held, due: orders.Due, now: datetime, card: Any, address: str, app: Any) -> str:
    """Claim the order, ask for its grant and run it. The claim is committed with the run's row."""
    claimed = await orders.claim(
        db, due.id, now=now, hold_for=timedelta(seconds=claim_seconds()), spend_up_to=DAILY_TOKENS - RESERVE
    )
    if isinstance(claimed, str):
        _note(place.tenant_id, claimed if claimed == orders.BUDGET else None)
        return NOTHING
    _note(place.tenant_id, None)
    try:
        async with run_grant.acting_for_order(due.id, place.run_id) as grant:
            await _run(db, place, due, grant, now, claimed.until, card, address, app)
            return RAN
    except run_grant.OrderNotGranted as no_grant:
        # Raised before the grant exists, so before the row: the claim goes with the rollback.
        await db.rollback()
        await _not_granted(db, due, no_grant.reason, place.run_id, claimed)
        return NOTHING
    except BaseException:
        await db.rollback()
        raise


async def _not_granted(db: AsyncSession, due: orders.Due, reason: str, run_id: uuid.UUID, claimed: orders.Claim) -> None:
    """What a refused grant writes. The grant has logged the refusal with its word and `run_id`,
    the run it was asked for, which never started. A pause is written only on the order as the
    claim read it: a renewal committed since has put right what the grant refused."""
    action = ON_REFUSAL.get(reason)
    if action is None:
        logger.error(
            "standing order's run refused with a word the worker does not know: %s", reason, extra={"order_id": str(due.id)}
        )
    elif action == WAIT and await orders.hold(db, due.id, reason, claimed):
        _paused(due, reason, run_id)


def _paused(due: orders.Due, reason: str, run_id: uuid.UUID) -> None:
    """The record of a pause this worker's write made: the order, the word, its author's account and
    the run that missed, or whose grant was refused. Ids and words only."""
    audit(
        AuditAction.AGENT_ORDER_PAUSED,
        target_type=TARGET,
        target_id=str(due.id),
        reason=reason,
        author_account_id=due.account_id,
        run_id=str(run_id),
    )


async def _run(
    db: AsyncSession,
    place: runs.Held,
    due: orders.Due,
    grant: run_grant.RunGrant,
    claimed: datetime,
    until: datetime,
    card: Any,
    address: str,
    app: Any,
) -> None:
    """The run itself, under its grant: its row, its task, what it came to, and the release."""
    rowed = False
    try:
        await runs.start(
            db,
            place.run_id,
            account_id=grant.account_id,
            question=due.question,
            permissions=(str(permission) for permission in grant.permissions),
            order_id=due.id,
        )
        rowed = True
        # Nobody asked, so no request is kept: the reads carry the dispatcher's own defaults.
        task = asyncio.create_task(
            asking._answer(place, grant, card, address, due.question, {}, app), name=f"agent-order-run-{place.run_id}"
        )
    except BaseException:
        if rowed:  # a row written a moment ago, ended and recorded as any other
            await asking._cut(grant, INTERNAL_ERROR)
        else:  # the start is recorded with the grant; no row was written, so nothing settles it later
            asking._record_end(grant, INTERNAL_ERROR)
        raise
    place.task = task
    task.add_done_callback(lambda done: _over(place.run_id, done))

    stopping = False
    try:
        await asyncio.wait({task})
    except asyncio.CancelledError:
        # The process is stopping: the run ends as interrupted, unless its author stopped it first.
        stopping = True
        await runs.stop(place.run_id, runs.INTERRUPTED)
    if not task.done():
        # Its ending is not written yet. The process's last stop waits for it again, and the claim runs out.
        raise asyncio.CancelledError
    if task.cancelled() and not place.entered:
        await asking._cut(grant, place.ending)  # cancelled before its first line, so nothing wrote its ending
    interrupted = place.stop_asked and place.ending == runs.INTERRUPTED
    await _recorded(db, place, due)
    await orders.release(db, due.id, claimed=claimed, until=until, interrupted=interrupted)
    if stopping:
        raise asyncio.CancelledError


def _over(run_id: uuid.UUID, task: asyncio.Task) -> None:
    """The run's task is done however it ended, and its place is free."""
    runs.give_back(run_id)
    if not task.cancelled() and (fault := task.exception()) is not None:
        logger.error("a standing order's run task failed: %s (run %s)", type(fault).__name__, run_id)


async def _recorded(db: AsyncSession, place: runs.Held, due: orders.Due) -> None:
    """Write on the order what the run came to; the worker that started the run is the only caller
    that names it. A row whose ending was not written is left to be settled, and recorded as nothing."""
    try:
        recorded = await findings.record(db, due.id, place.run_id)
    except ValueError:
        logger.warning(
            "a standing order's run has no ending written yet; it is settled later", extra={"run_id": str(place.run_id)}
        )
        await db.rollback()
        return
    if recorded is not None and recorded.paused:
        _paused(due, orders.NO_CHECKED_ANSWER, place.run_id)


async def run_worker(app: Any) -> None:
    """The loop: a pass, then PASS_GAP. A pass that fails is logged and the next one tries again."""
    logger.info("standing orders' worker started", extra={"pass_seconds": PASS_GAP.total_seconds()})
    try:
        while True:
            try:
                await tick(app)
            except Exception as fault:
                # Its type and where it was raised, never its text (`asking._where`).
                logger.error(
                    "standing orders' pass could not run: %s. No order's run started and the next try is in a "
                    "minute. Check the database container is healthy (docker compose ps db)",
                    asking._where(fault),
                )
            await asyncio.sleep(PASS_GAP.total_seconds())
    finally:
        logger.info("standing orders' worker stopped")


async def stop(task: asyncio.Task | None) -> None:
    """The process is stopping: end the worker before the process's runs are. A run in progress
    ends as interrupted, is recorded, and its order is owed one more run. Waits STOP_SECONDS at
    most; past that its run is left to `runs.stop_all`, and the claim runs out."""
    if task is None or task.done():
        return
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=STOP_SECONDS)
    if done and not task.cancelled() and (fault := task.exception()) is not None:
        logger.error("standing orders' worker ended with a fault: %s", type(fault).__name__)
