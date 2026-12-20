"""The record of a run: one `agent_runs` row, written at the start and once more at the end (#1169).

A row says who asked, in which organization, what they asked, which model answered, the outcome
word, the checked answer and the tool calls the model asked for. No tool result is stored and none
of the model's turns.

**Who reads a row.** The database's policy knows the organization and not the person. So `read` is
the only read of the table, and it takes the account: a caller gets its own run or nothing.
`tests/agent/test_agent_runs.py` fails when another module under `app/` names the table.

**One ending.** `finish` and `end` write only while `outcome` is NULL, so the first ending holds: a
stop that lands after the run returned changes nothing, and neither does the reverse.

**How long.** RETENTION_DAYS from the start, by the nightly `purge` (`app.main.run_cleanup`). A row
also goes with its account, by the foreign key.

Each write commits, because another request's session reads the row.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete as sa_delete
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.run import INTERNAL_ERROR, INTERNAL_ERROR_LABEL, OUTCOMES, Run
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
# Longer than a run can last (`tests/agent/test_agent_runs.py` holds it above the run's clock plus one
# tool call). A row still running after this was left by a process that stopped.
LONGEST_RUN_SECONDS = 180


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


async def finish(db: AsyncSession, run: Run) -> bool:
    """Write what a run returned. False when no running row has its id, and then nothing changes."""
    if run.outcome not in OUTCOMES:
        raise ValueError(f"{run.outcome!r} is not an outcome word of a run")
    counts = run.counts
    return await _close(
        db,
        run.id,
        {
            "outcome": run.outcome,
            "provider": run.provider,
            "model": run.model,
            "answer": run.answer.model_dump(mode="json") if run.answer else None,
            "detail": run.detail,
            "trail": [asdict(entry) for entry in run.trail],
            "model_calls": counts.model_calls,
            "tool_calls": counts.tool_calls,
            "input_tokens": counts.input_tokens,
            "output_tokens": counts.output_tokens,
            "seconds": counts.seconds,
            "answer_trimmed": run.answer_trimmed,
            "calls_left_out": run.calls_left_out,
        },
    )


async def end(db: AsyncSession, run_id: uuid.UUID, outcome: str) -> bool:
    """End a run that returned nothing: STOPPED, INTERRUPTED or INTERNAL_ERROR. False when no running
    row has the id, and then nothing changes."""
    if outcome not in _NO_RESULT:
        raise ValueError(f"{outcome!r} does not end a run that returned nothing")
    return await _close(db, run_id, {"outcome": outcome})


async def settle(db: AsyncSession) -> int:
    """Write INTERRUPTED on each row of the session's organization that is still running
    LONGEST_RUN_SECONDS after it started; the count."""
    now = datetime.now(UTC)
    left = update(AgentRun).where(AgentRun.outcome.is_(None), AgentRun.started_at < now - timedelta(seconds=LONGEST_RUN_SECONDS))
    result = await db.execute(left.values(outcome=INTERRUPTED, finished_at=now))
    await db.commit()
    return result.rowcount or 0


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
