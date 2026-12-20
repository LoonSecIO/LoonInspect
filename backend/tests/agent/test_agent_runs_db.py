"""The agent's run records on Postgres (#1169): the row at the start and its one ending, who can
read it, row-level security between organizations, the row left behind by a stopped process, the
30 days, and the flag in the list.

Gated on RUN_DB_TESTS. The two people and the second organization are this file's own and are
removed after each test; removing an account removes its rows, which is one of the rules here.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.agent import run, runs
from app.agent.answer import CheckedAnswer, WrittenFact
from app.core.feature_flags import AGENT_FLAG
from app.models.schema import Account, AgentRun, Tenant
from tests.test_tenant_switch_db import accounts, admin  # noqa: F401 — fixtures, injected by name

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

READS = ("vuln:read", "device:read", "app:read")
QUESTION = "Which Mac has serial SYNENG007?"
FACT = WrittenFact(
    kind="value",
    record="syn-eng-07",
    field="serialNumber",
    value="SYNENG007",
    text="syn-eng-07 serialNumber: SYNENG007",
    source='call 1: get_device {"id": "syn-eng-07"}',
    call=1,
    tool="get_device",
    arguments={"id": "syn-eng-07"},
)
CALL = run.TrailEntry(
    call=1, model_call=1, tool="get_device", arguments='{"id": "syn-eng-07"}', ran='{"id": "syn-eng-07"}',
    ok=True, reason=None, status=200, block_bytes=412, omitted=0,
)  # fmt: skip


def _returned(run_id: uuid.UUID) -> run.Run:
    return run.Run(
        id=run_id,
        outcome="answered",
        provider="openai_compatible",
        model=run.AGENT_MODELS[0],
        answer=CheckedAnswer(outcome="answered", facts=(FACT,)),
        trail=(CALL,),
        counts=run.Counts(model_calls=2, tool_calls=1, input_tokens=900, output_tokens=40, seconds=3.5),
        answer_trimmed=True,
        calls_left_out=1,
    )


@pytest_asyncio.fixture(loop_scope="session")
async def people(db):
    """Two people in the operational organization: their account ids."""
    made = [Account(email=f"agent-runs-{uuid.uuid4().hex[:12]}@example.com", display_name=name) for name in ("Asker", "Other")]
    db.add_all(made)
    await db.commit()
    ids = [account.id for account in made]
    try:
        yield ids
    finally:
        await db.rollback()
        await db.execute(delete(Account).where(Account.id.in_(ids)))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def elsewhere(tenant_ready):
    """A second organization: its id. Its run rows go before it does."""
    from app.core.database import session_for_tenant, unscoped_session

    tenant_id = uuid.uuid4()
    async with unscoped_session() as unscoped:
        unscoped.add(
            Tenant(id=tenant_id, slug=f"agent-runs-{tenant_id.hex[:8]}", name="Agent runs elsewhere", kind="operational")
        )
        await unscoped.commit()
    try:
        yield tenant_id
    finally:
        async with session_for_tenant(tenant_id) as other:
            await other.execute(text("DELETE FROM agent_runs"))
            await other.commit()
        async with unscoped_session() as unscoped:
            await unscoped.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await unscoped.commit()


async def _begin(db, account_id: str, *, ago: timedelta | None = None) -> uuid.UUID:
    """A running row, as the session's organization. `ago` moves its start back."""
    run_id = uuid.uuid4()
    await runs.start(db, run_id, account_id=account_id, question=QUESTION, permissions=READS)
    if ago:
        await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(started_at=datetime.now(UTC) - ago))
        await db.commit()
    return run_id


async def _stored(db, run_id: uuid.UUID) -> AgentRun | None:
    db.expire_all()
    return await db.scalar(select(AgentRun).where(AgentRun.id == run_id))


async def test_a_start_writes_a_running_row_that_only_its_person_reads(db, people) -> None:
    from app.core.database import bound_tenant_id

    asker, other = people
    run_id = await _begin(db, asker)

    row = await runs.read(db, run_id, asker)
    assert (row.tenant_id, row.account_id, row.question) == (bound_tenant_id(db), asker, QUESTION)
    assert row.permissions == sorted(READS)
    assert (row.outcome, row.finished_at, row.answer, row.trail, row.provider, row.model) == (None, None, None, [], "", "")
    assert datetime.now(UTC) - row.started_at < timedelta(minutes=1)

    assert await runs.read(db, run_id, other) is None  # the same organization, another person
    assert await runs.read(db, uuid.uuid4(), asker) is None


async def test_another_organization_neither_reads_ends_nor_purges_the_row(db, people, elsewhere) -> None:
    from app.core.database import session_for_tenant

    asker, _ = people
    left_here = await _begin(db, asker, ago=timedelta(days=runs.RETENTION_DAYS + 1))
    async with session_for_tenant(elsewhere) as other:
        assert await runs.read(other, left_here, asker) is None  # the right person, the wrong organization
        assert await runs.end(other, left_here, runs.STOPPED) is False
        assert (await runs.settle(other), await runs.purge(other)) == (0, 0)
        theirs = await _begin(other, asker)
        assert (await runs.read(other, theirs, asker)).tenant_id == elsewhere
    assert (await _stored(db, left_here)).outcome is None
    assert await runs.read(db, theirs, asker) is None


async def test_a_row_cannot_be_written_into_another_organization(db, people, elsewhere) -> None:
    """The policy's WITH CHECK: a session bound to one organization cannot stamp a row with another's id."""
    db.add(AgentRun(id=uuid.uuid4(), tenant_id=elsewhere, account_id=people[0], question="q", permissions=[]))
    with pytest.raises(DBAPIError, match="row-level security"):
        await db.commit()
    await db.rollback()


async def test_what_a_run_returned_is_written_once_and_a_later_stop_changes_nothing(db, people) -> None:
    asker, _ = people
    run_id = await _begin(db, asker)

    assert await runs.finish(db, _returned(run_id)) is True
    row = await _stored(db, run_id)
    assert (row.outcome, row.provider, row.model) == ("answered", "openai_compatible", run.AGENT_MODELS[0])
    assert row.answer["outcome"] == "answered" and row.answer["facts"][0]["text"] == FACT.text
    assert [(entry["call"], entry["tool"], entry["ran"], entry["status"]) for entry in row.trail] == [
        (1, "get_device", '{"id": "syn-eng-07"}', 200)
    ]
    counts = (row.model_calls, row.tool_calls, row.input_tokens, row.output_tokens, row.seconds)
    assert counts == (2, 1, 900, 40, 3.5)
    assert (row.answer_trimmed, row.calls_left_out, row.detail) == (True, 1, None)
    finished = row.finished_at
    assert finished is not None and finished >= row.started_at

    assert await runs.end(db, run_id, runs.STOPPED) is False
    assert await runs.finish(db, _returned(run_id)) is False
    row = await _stored(db, run_id)
    assert (row.outcome, row.finished_at) == ("answered", finished)


async def test_a_stop_that_lands_first_holds_and_the_run_s_result_is_not_written(db, people) -> None:
    asker, _ = people
    run_id = await _begin(db, asker)

    assert await runs.end(db, run_id, runs.STOPPED) is True
    assert await runs.finish(db, _returned(run_id)) is False
    row = await _stored(db, run_id)
    assert (row.outcome, row.answer, row.trail, row.model, row.model_calls) == (runs.STOPPED, None, [], "", 0)
    assert row.finished_at is not None


async def test_an_ending_takes_only_a_word_of_its_own_kind(db, people) -> None:
    asker, _ = people
    run_id = await _begin(db, asker)
    with pytest.raises(ValueError, match="does not end a run"):
        await runs.end(db, run_id, "answered")
    with pytest.raises(ValueError, match="not an outcome word"):
        await runs.finish(db, run.Run(id=run_id, outcome=runs.STOPPED, provider="", model=""))
    assert (await _stored(db, run_id)).outcome is None
    assert await runs.end(db, run_id, run.INTERNAL_ERROR) is True


async def test_a_row_left_running_by_a_stopped_process_is_ended_and_no_other_row_is(db, people) -> None:
    asker, _ = people
    left = await _begin(db, asker, ago=timedelta(seconds=runs.LONGEST_RUN_SECONDS + 5))
    going = await _begin(db, asker, ago=timedelta(seconds=runs.LONGEST_RUN_SECONDS - 30))
    ended = await _begin(db, asker, ago=timedelta(hours=1))
    assert await runs.finish(db, _returned(ended)) is True

    assert await runs.settle(db) == 1
    row = await _stored(db, left)
    assert row.outcome == runs.INTERRUPTED and row.finished_at is not None
    assert (await _stored(db, going)).outcome is None
    assert (await _stored(db, ended)).outcome == "answered"
    assert await runs.settle(db) == 0


async def test_rows_go_after_their_days_and_not_before(db, people) -> None:
    asker, _ = people
    old = await _begin(db, asker, ago=timedelta(days=runs.RETENTION_DAYS, minutes=5))
    kept = await _begin(db, asker, ago=timedelta(days=runs.RETENTION_DAYS) - timedelta(minutes=5))

    assert await runs.purge(db) == 1
    assert await _stored(db, old) is None
    assert await _stored(db, kept) is not None


async def test_the_night_ends_the_row_left_behind_and_purges_the_old_one(db, people, caplog, monkeypatch) -> None:
    """`run_cleanup`'s step, for the organization it is called for, with the real job session."""
    import logging

    from app import main
    from app.core.database import bound_tenant_id

    asker, _ = people
    left = await _begin(db, asker, ago=timedelta(minutes=10))
    old = await _begin(db, asker, ago=timedelta(days=runs.RETENTION_DAYS + 2))
    assert await runs.end(db, old, runs.STOPPED) is True

    # A handler of this test's own: whether pytest's still hears `app.main` depends on what ran before.
    logged: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = logged.append
    monkeypatch.setattr(main.logger, "handlers", [handler])
    with caplog.at_level(logging.INFO, logger="app.main"):
        await main._tidy_agent_runs(bound_tenant_id(db))

    assert (await _stored(db, left)).outcome == runs.INTERRUPTED
    assert await _stored(db, old) is None
    [done] = [record for record in logged if record.getMessage() == "tidied agent run records"]
    assert (done.interrupted, done.count, done.retention_days) == (1, 1, runs.RETENTION_DAYS)


async def test_removing_the_account_removes_its_rows(db, people) -> None:
    asker, other = people
    await _begin(db, asker)
    kept = await _begin(db, other)

    await db.execute(delete(Account).where(Account.id == asker))
    await db.commit()

    assert await db.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.account_id == asker)) == 0
    assert await _stored(db, kept) is not None


async def test_the_flag_is_listed_and_off(admin) -> None:  # noqa: F811
    listed = (await admin.get("/api/feature-flags")).json()
    [flag] = [entry for entry in listed if entry["key"] == AGENT_FLAG]
    assert (flag["label"], flag["enabled"]) == ("Ask", False)
