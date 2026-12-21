"""The record of a run: one `agent_runs` row, written at the start and once more at the end (#1169).

A row says who asked, in which organization, what they asked, which model answered, the outcome
word, the checked answer and the tool calls the model asked for. No tool result is stored and none
of the model's turns.

**Who reads a row.** The database's policy knows the organization and not the person. So `read` is
the only read of the table, and it takes the account: a caller gets its own run or nothing.
`tests/agent/test_agent_runs.py` fails when another module under `app/` names the table.

**One ending.** `finish` and `end` write only while `outcome` is NULL, so the first ending holds: a
stop that lands after the run returned changes nothing, and neither does the reverse. A run that
this process ends without a result keeps what it had done by then: its model, its trail and its
counts. One settled as INTERRUPTED was left by a process that is gone, and keeps its word alone.

**One end record.** A run's start is in the audit trail, and so is its end, once, under the word
its row holds: `record_end`. Whichever write ends a row records it, and the conditional update says
which that was. `settle` records the rows it ends. The task that holds a run records its own
ending (`app.api.agent`), and none when its write ended nothing.

**How long.** RETENTION_DAYS from the start, by the nightly `purge` (`app.main.run_cleanup`). A row
also goes with its account, by the foreign key.

Each write commits, because another request's session reads the row.

**The runs in progress.** A run is a task this process holds, with its place in `_held` from the
moment it may start until its task is done. One on a pod (ruled 2026-12-20), and no queue: `take`
refuses the next at once. The count is this process's own, as the model door's is; a second web
container counts its own. `stop` and `stop_all` cancel the task and say which word the row gets.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete as sa_delete
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.run import INTERNAL_ERROR, INTERNAL_ERROR_LABEL, OUTCOMES, Run
from app.core import run_grant
from app.core.audit import AuditAction, audit
from app.core.context import Actor
from app.models.schema import AgentRun

# Two endings that are not `run_question`'s: the person stopped the run, or the process that held it
# stopped first.
STOPPED = "stopped"
INTERRUPTED = "interrupted"
# Every word a row's `outcome` can hold, with the label a page shows for it.
LABELS: dict[str, str] = {
    **{word: label for word, (label, _) in OUTCOMES.items()},
    INTERNAL_ERROR: INTERNAL_ERROR_LABEL,
    STOPPED: "Stopped by the person who asked",
    INTERRUPTED: "Interrupted: LoonInspect stopped before the run ended",
}
_NO_RESULT = (STOPPED, INTERRUPTED, INTERNAL_ERROR)

# Days a row is kept, counted from its start.
RETENTION_DAYS = 30
# How many runs this process holds at once: in all, for one organization and for one person. Each
# is 1, so the first decides; they are apart so that one can be raised alone.
RUNS_A_POD = 1
RUNS_AN_ORGANIZATION = 1
RUNS_A_PERSON = 1
# How long a stop waits for the run's task to write its ending. A task that takes longer still ends
# and still writes; the caller reads the row again.
STOP_WAIT_SECONDS = 5.0


def longest_run_seconds() -> float:
    """Longer than a run can last: its grant's lifetime, which is the run's clock, one tool call and
    the grant's slack. A row still running after this was left by a process that stopped, because
    a run this process holds is cancelled when its grant's time is up."""
    return run_grant.lifetime_seconds()


async def start(db: AsyncSession, run_id: uuid.UUID, *, account_id: str, question: str, permissions: Iterable[str]) -> None:
    """Write the row of a run that is starting, in the session's organization. `permissions` is
    what the run may read with."""
    db.add(AgentRun(id=run_id, account_id=account_id, question=question, permissions=sorted(permissions)))
    await db.commit()


async def _close(db: AsyncSession, run_id: uuid.UUID, values: dict[str, Any]) -> bool:
    ended = update(AgentRun).where(AgentRun.id == run_id, AgentRun.outcome.is_(None))
    result = await db.execute(ended.values(finished_at=datetime.now(UTC), **values))
    await db.commit()
    return bool(result.rowcount)


def _done(run: Run) -> dict[str, Any]:
    """What a run did, finished or not: its model, the calls it made and its counts."""
    counts = run.counts
    return {
        "provider": run.provider,
        "model": run.model,
        "trail": [asdict(entry) for entry in run.trail],
        "model_calls": counts.model_calls,
        "tool_calls": counts.tool_calls,
        "input_tokens": counts.input_tokens,
        "output_tokens": counts.output_tokens,
        "seconds": counts.seconds,
        "calls_left_out": run.calls_left_out,
    }


async def finish(db: AsyncSession, run: Run) -> bool:
    """Write what a run returned. False when no running row has its id, and then nothing changes."""
    if run.outcome not in OUTCOMES:
        raise ValueError(f"{run.outcome!r} is not an outcome word of a run")
    said = {
        "outcome": run.outcome,
        "answer": run.answer.model_dump(mode="json") if run.answer else None,
        "detail": run.detail,
        "answer_trimmed": run.answer_trimmed,
    }
    return await _close(db, run.id, said | _done(run))


async def end(db: AsyncSession, run_id: uuid.UUID, outcome: str, so_far: Run | None = None) -> bool:
    """End a run that returned nothing: STOPPED, INTERRUPTED or INTERNAL_ERROR. `so_far` is what
    `run_question` handed on of it unfinished: what it did is kept, and of its words only this
    `outcome`. False when no running row has the id, and then nothing changes."""
    if outcome not in _NO_RESULT:
        raise ValueError(f"{outcome!r} does not end a run that returned nothing")
    if so_far is not None and so_far.id != run_id:
        raise ValueError("what one run did is not written on another's row")
    return await _close(db, run_id, {"outcome": outcome} | (_done(so_far) if so_far else {}))


def record_end(
    run_id: uuid.UUID,
    tenant_id: uuid.UUID,
    account_id: str,
    outcome: str,
    *,
    email: str | None = None,
    model_calls: int = 0,
    tool_calls: int = 0,
) -> None:
    """The audit record of a run's end, under the word and the counts its row holds. Its actor is
    the person who asked, as on the start record. A settle knows them by their id alone: the
    process that knew their address is gone."""
    audit(
        AuditAction.AGENT_RUN_ENDED,
        outcome=outcome,
        target_type=run_grant.ACTOR_TYPE,
        target_id=str(run_id),
        actor=Actor(type="account", id=account_id, label=email or account_id, tenant_id=tenant_id, account_id=account_id),
        model_calls=model_calls,
        tool_calls=tool_calls,
    )


async def settle(db: AsyncSession, *, only: uuid.UUID | None = None) -> int:
    """Write INTERRUPTED on each row of the session's organization that is still running
    `longest_run_seconds()` after it started and that this process does not hold; the count.
    `only` names one run, for a person's read of it. Each row this ends gets its end record here,
    after the commit: no task is left to write it."""
    now = datetime.now(UTC)
    left = update(AgentRun).where(
        AgentRun.outcome.is_(None), AgentRun.started_at < now - timedelta(seconds=longest_run_seconds())
    )
    if only is not None:
        left = left.where(AgentRun.id == only)
    if _held:
        left = left.where(AgentRun.id.not_in(list(_held)))
    ended = left.values(outcome=INTERRUPTED, finished_at=now).returning(AgentRun.id, AgentRun.tenant_id, AgentRun.account_id)
    settled = (await db.execute(ended)).all()
    await db.commit()
    for run_id, tenant_id, account_id in settled:
        record_end(run_id, tenant_id, account_id, INTERRUPTED)
    return len(settled)


async def read(db: AsyncSession, run_id: uuid.UUID, account_id: str) -> AgentRun | None:
    """A person's own run in the session's organization, or None."""
    return await db.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.account_id == account_id))


async def purge(db: AsyncSession) -> int:
    """Delete the rows of the session's organization that started more than RETENTION_DAYS ago; the count."""
    cutoff = datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
    # retention-clock: agent-runs — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
    result = await db.execute(sa_delete(AgentRun).where(AgentRun.started_at < cutoff))
    await db.commit()
    return result.rowcount or 0


# --- The runs this process holds -----------------------------------------------------------------


@dataclass(eq=False)
class Held:
    """One run in progress. `ending` is the word its row gets if the task is cancelled: the process
    is stopping, unless the person who asked stopped it first."""

    run_id: uuid.UUID
    account_id: str
    tenant_id: uuid.UUID
    task: asyncio.Task | None = None
    ending: str = INTERRUPTED
    entered: bool = False  # the task ran its first line, so it writes its own ending
    stop_asked: bool = False  # a stop has cancelled the task; the next one only waits
    returned: bool = False  # the run returned or raised and its ending is being written; a stop only waits


class Busy(Exception):
    """No place for another run. `own` says the person asking already holds one. `run_id` names
    that one when it has started in the organization they ask in, so it is a run they can read;
    it is never another person's."""

    def __init__(self, own: bool, run_id: uuid.UUID | None = None) -> None:
        super().__init__("a run is in progress")
        self.own = own
        self.run_id = run_id


_held: dict[uuid.UUID, Held] = {}


def take(run_id: uuid.UUID, account_id: str, tenant_id: uuid.UUID) -> Held:
    """Take a place for a run that is about to start, or raise Busy. Nothing is awaited between
    the count and the entry, so two starts cannot both pass it."""
    held = list(_held.values())
    mine = [run for run in held if run.account_id == account_id]
    if len(mine) >= RUNS_A_PERSON:
        # A place without a task has no row yet, so its id would read as not found.
        here = [run.run_id for run in mine if run.tenant_id == tenant_id and run.task is not None]
        raise Busy(own=True, run_id=here[0] if here else None)
    if len(held) >= RUNS_A_POD or sum(1 for run in held if run.tenant_id == tenant_id) >= RUNS_AN_ORGANIZATION:
        raise Busy(own=False)
    _held[run_id] = taken = Held(run_id, account_id, tenant_id)
    return taken


def give_back(run_id: uuid.UUID) -> None:
    """The run is over, or never started: its place is free."""
    _held.pop(run_id, None)


def held(run_id: uuid.UUID) -> Held | None:
    """The run, if this process holds it."""
    return _held.get(run_id)


def _cancel(run: Held, ending: str) -> None:
    """Cancel a held run's task under `ending`, once: a second cancel would cut the write of the
    first one's ending, so the first word holds. The place keeps that mark itself. The task's own
    count of cancellations is no test of it: that is also above zero while one of the task's
    timeouts unwinds, and a stop that took that for an earlier stop would be dropped. A run that
    has returned, or raised, is not cancelled either: its ending is being written, and the first
    ending holds."""
    if run.stop_asked or run.returned:
        return
    run.stop_asked, run.ending = True, ending
    run.task.cancel()


async def stop(run_id: uuid.UUID, ending: str = STOPPED) -> bool:
    """Cancel a run this process holds and wait for its task to write the ending. False when this
    process holds no such run, and then nothing changes."""
    run = _held.get(run_id)
    if run is None or run.task is None:
        return False
    _cancel(run, ending)
    await asyncio.wait({run.task}, timeout=STOP_WAIT_SECONDS)
    return True


async def stop_all() -> int:
    """The application is stopping: cancel every run this process holds, each to end as INTERRUPTED,
    and wait for their tasks; the count."""
    tasks = []
    for run in list(_held.values()):
        if run.task is not None:
            _cancel(run, INTERRUPTED)  # one a person has stopped keeps their word
            tasks.append(run.task)
    if tasks:
        await asyncio.wait(tasks, timeout=STOP_WAIT_SECONDS)
    return len(tasks)
