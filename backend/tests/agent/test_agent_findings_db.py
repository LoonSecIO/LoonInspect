"""Findings on Postgres (#1169): what a run of an order writes, who reads a finding and what of it
once they hold less, answers read with different permissions, row-level security between
organizations, the misses that pause an order, and the 30 kept.

Gated on RUN_DB_TESTS. The people, the second organization and the runs are
`tests/agent/test_agent_orders_db.py`'s, and go the way they go there.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from app.agent import findings, orders, run, runs
from app.agent.answer import CheckedAnswer, WrittenFact
from app.core.permissions import Permission
from app.models.schema import AgentFinding, AgentOrder, AgentRun
from tests.agent.test_agent_orders_db import (  # noqa: F401 — `people` and `elsewhere` are fixtures, injected by name
    QUESTION,
    RAN,
    READS,
    SERIAL,
    answered,
    author,
    elsewhere,
    ended,
    order_row,
    people,
)

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

NEW_SERIAL = "SYNENG008"


async def _kept(db, account_id: str) -> uuid.UUID:
    """An order kept from the person's answered run: its id."""
    return (await orders.keep(db, await answered(db, account_id), author(account_id))).id


async def _stored(db, order_id: uuid.UUID) -> int:
    return await db.scalar(select(func.count()).select_from(AgentFinding).where(AgentFinding.order_id == order_id))


async def _rows(db, order_id: uuid.UUID) -> list[AgentFinding]:
    """The order's findings as the database holds them, whoever asks, the newest first."""
    held = select(AgentFinding).where(AgentFinding.order_id == order_id).order_by(AgentFinding.created_at.desc())
    return list(await db.scalars(held.execution_options(populate_existing=True)))


async def _read_with(db, run_id: uuid.UUID, permissions) -> uuid.UUID:
    """Make the run's row say what it read with, as an order's run with a narrower grant would: its id."""
    await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(permissions=sorted(permissions)))
    await db.commit()
    return run_id


OLD_MACS = {"os_version": "26.0", "os_version_operator": "lt"}
FINANCE = {**OLD_MACS, "department": "Finance"}


def _ran(asked: dict[str, Any]) -> str:
    """What `_counted` has a call run with, as the trail keeps it."""
    return run._kept({**asked, "page_size": 50})


async def _counted(db, account_id: str, *lists: tuple[dict[str, Any], int]) -> uuid.UUID:
    """A run of the person's that read `list_devices` once for each pair of arguments and total, and
    answered with each list's total: its id. It is made the way a run returns one. The check's facts
    go through `run._returned`, so a fact's own arguments are empty and what its call ran with is on
    the trail alone, as text."""
    run_id = uuid.uuid4()
    await runs.start(db, run_id, account_id=account_id, question=QUESTION, permissions=READS)
    trail, facts = [], []
    for number, (asked, total) in enumerate(lists, start=1):
        ran = {**asked, "page_size": 50}  # the bridge's page bound, which the model did not write
        trail.append(
            run.TrailEntry(
                call=number, model_call=number, tool="list_devices", arguments=run._kept(asked), ran=run._kept(ran),
                ok=True, reason=None, status=200, block_bytes=412, omitted=0,
            )
        )  # fmt: skip
        facts.append(
            WrittenFact(
                kind="count", record=f"list_devices (call {number})", field="total", value=total,
                text=f"list_devices (call {number}): total is {total}", source=f"call {number}: list_devices {run._kept(ran)}",
                call=number, tool="list_devices", arguments=ran,
            )
        )  # fmt: skip
    returned = run.Run(
        id=run_id,
        outcome="answered",
        provider="openai_compatible",
        model=run.AGENT_MODELS[0],
        answer=run._returned(CheckedAnswer(outcome="answered", facts=tuple(facts)), trail),
        trail=tuple(trail),
        counts=run.Counts(model_calls=len(trail) + 1, tool_calls=len(trail), input_tokens=900, output_tokens=40, seconds=3.5),
    )
    assert returned.answer.facts[0].arguments == {}  # as a run returns it
    assert await runs.finish(db, returned) is True
    return run_id


async def test_an_argument_the_model_adds_is_another_list_and_not_a_changed_count(db, people) -> None:  # noqa: F811
    """A measured run did this: on one pass the model gave a call an argument it had left out
    before. Here the answer counts the Macs under 26.0 one day, and the next the model adds a
    department and counts fewer. Those are two lists, and nothing in the fleet changed."""
    asker = people[0]
    order = await orders.keep(db, await _counted(db, asker, (OLD_MACS, 4)), author(asker))

    narrower = await _counted(db, asker, (FINANCE, 1))
    assert (await findings.record(db, order.id, narrower)).finding is not None

    [finding] = await _rows(db, order.id)
    assert finding.kind == findings.STATED_DIFFERENTLY
    # Each list is named with its own count: one was not read again, and one was not read before.
    dropped, appeared = sorted(finding.changes, key=lambda change: change["before"] is None)
    assert (dropped["before"], dropped["before_read"]["ran"], dropped["after"]) == (4, _ran(OLD_MACS), None)
    assert (appeared["before"], appeared["after"], appeared["after_read"]["ran"]) == (None, 1, _ran(FINANCE))


async def test_one_of_two_lists_an_answer_reads_changes_and_the_change_names_that_list(db, people) -> None:  # noqa: F811
    """An answer that reads two lists states two totals. With no arguments to tell them apart both
    are at one place, which reads as two records under one name and is never a change."""
    asker = people[0]
    order = await orders.keep(db, await _counted(db, asker, (OLD_MACS, 4), (FINANCE, 7)), author(asker))
    assert [held["ran"] for held in (await order_row(db, order.id)).last_answer] == [_ran(OLD_MACS), _ran(FINANCE)]

    # The next day the lists are read in the other order, and one total has moved.
    moved = await _counted(db, asker, (FINANCE, 8), (OLD_MACS, 4))
    assert (await findings.record(db, order.id, moved)).finding is not None

    [finding] = await _rows(db, order.id)
    assert finding.kind == findings.CHANGED
    assert finding.changes == [
        {
            "tool": "list_devices",
            "record": "list_devices",
            "field": "total",
            "before": 7,
            "after": 8,
            "before_read": {"ran": _ran(FINANCE), "coverage": {}},
            "after_read": {"ran": _ran(FINANCE), "coverage": {}},
        }
    ]
    assert [(held["ran"], held["value"]) for held in (await order_row(db, order.id)).last_answer] == [
        (_ran(FINANCE), 8),
        (_ran(OLD_MACS), 4),
    ]


async def test_the_same_lists_again_are_no_finding_however_the_trail_wrote_them(db, people) -> None:  # noqa: F811
    asker = people[0]
    order = await orders.keep(db, await _counted(db, asker, (OLD_MACS, 4), (FINANCE, 7)), author(asker))

    # The same two lists, cited from the other calls, with the arguments written in another order.
    backwards = dict(reversed(FINANCE.items()))
    again = await _counted(db, asker, (backwards, 7), (OLD_MACS, 4))
    assert _ran(backwards) != _ran(FINANCE)

    recorded = await findings.record(db, order.id, again)
    assert (recorded.outcome, recorded.finding) == ("answered", None)
    assert await _stored(db, order.id) == 0


def _keys(stored: Any) -> set[str]:
    """Every key of every object anywhere in what a row holds."""
    if isinstance(stored, dict):
        return set(stored) | {key for value in stored.values() for key in _keys(value)}
    return {key for value in stored for key in _keys(value)} if isinstance(stored, list) else set()


async def test_what_a_call_ran_with_is_stored_as_the_trail_s_text_and_never_as_an_object(db, people) -> None:  # noqa: F811
    """The model chose the arguments. A run keeps them as text the trail has escaped and bounded,
    and so do an order's row and a finding's row: nothing reads that text back into an object and
    stores it, where an angle bracket or a key of the model's choosing would be loose again."""
    asker = people[0]
    marked = {**OLD_MACS, "department": "R<D>"}
    text = _ran(marked)
    assert "<" not in text and ">" not in text and "\\u003c" in text  # as the trail writes it

    order = await orders.keep(db, await _counted(db, asker, (marked, 4), (OLD_MACS, 9)), author(asker))
    assert (await findings.record(db, order.id, await _counted(db, asker, (marked, 5), (OLD_MACS, 9)))).finding is not None

    row = await order_row(db, order.id)
    [finding] = await _rows(db, order.id)
    [change] = finding.changes
    assert [(held["ran"], held["arguments"]) for held in row.last_answer] == [(text, {}), (_ran(OLD_MACS), {})]
    assert (finding.kind, change["before_read"]["ran"], change["after_read"]["ran"]) == (findings.CHANGED, text, text)

    for stored in (row.last_answer, finding.changes):
        written = json.dumps(stored, ensure_ascii=False)
        assert "<" not in written and ">" not in written, written
        # No object holds an argument's name as a key: the arguments are inside `ran`'s text alone.
        assert not _keys(stored) & {*marked, "page_size", "page", "paging"}, _keys(stored)
        assert all(type(found["ran"]) is str for found in stored if "ran" in found)
    assert _keys(finding.changes) == {
        "tool",
        "record",
        "field",
        "before",
        "after",
        "before_read",
        "after_read",
        "ran",
        "coverage",
    }


async def test_a_changed_value_is_a_finding_that_only_its_author_reads(db, people) -> None:  # noqa: F811
    from app.core.database import bound_tenant_id

    asker, other, *_ = people
    order_id = await _kept(db, asker)
    run_id = await answered(db, asker, value=NEW_SERIAL, call=2)

    recorded = await findings.record(db, order_id, run_id)

    assert (recorded.outcome, recorded.paused) == ("answered", False)
    [shown] = await findings.read(db, order_id, asker, READS)
    [finding] = await _rows(db, order_id)
    assert (finding.id, finding.tenant_id, finding.order_id) == (recorded.finding, bound_tenant_id(db), order_id)
    assert finding.permissions == sorted(READS)  # what both answers were read with
    assert (finding.run_id, finding.account_id, finding.kind) == (run_id, asker, findings.CHANGED)
    assert finding.changes == [
        {
            "tool": "get_device",
            "record": "syn-eng-07",
            "field": "serialNumber",
            "before": SERIAL,
            "after": NEW_SERIAL,
            "before_read": {"ran": RAN, "coverage": {}},  # what each call ran with, as the trail's text
            "after_read": {"ran": RAN, "coverage": {}},
        }
    ]
    # What produced the later answer. The call the model asked for under a name of its own returned nothing.
    assert (finding.provider, finding.model, finding.tools) == ("openai_compatible", run.AGENT_MODELS[0], ["get_device"])
    assert shown == findings.Shown(
        id=finding.id, created_at=finding.created_at, run_id=run_id, kind=findings.CHANGED, changes=finding.changes,
        provider="openai_compatible", model=run.AGENT_MODELS[0], tools=["get_device"],
    )  # fmt: skip

    assert await findings.read(db, order_id, other, READS) == []  # the same organization, another person
    assert await findings.read(db, uuid.uuid4(), asker, READS) == []

    row = await order_row(db, order_id)
    assert (row.last_run_id, row.last_outcome, row.misses) == (run_id, "answered", 0)
    assert ([held["value"] for held in row.last_answer], row.last_answer_permissions) == ([NEW_SERIAL], sorted(READS))
    ran = await runs.read(db, run_id, asker)
    assert (row.last_run_at, row.last_answered_at) == (ran.started_at, ran.finished_at)


async def test_another_organization_neither_reads_nor_writes_a_finding(db, people, elsewhere) -> None:  # noqa: F811
    from app.core.database import session_for_tenant

    asker = people[0]
    here = await _kept(db, asker)
    changed_here = await answered(db, asker, value=NEW_SERIAL)
    assert (await findings.record(db, here, changed_here)).finding is not None

    async with session_for_tenant(elsewhere) as other:
        assert await findings.read(other, here, asker, READS) == []  # the right person, the wrong organization
        assert await findings.record(other, here, await answered(other, asker)) is None

        there = await _kept(other, asker)
        assert (await findings.record(other, there, await answered(other, asker, value=NEW_SERIAL))).finding is not None
        [theirs] = await _rows(other, there)
        assert theirs.tenant_id == elsewhere
        assert [shown.id for shown in await findings.read(other, there, asker, READS)] == [theirs.id]

    assert await findings.read(db, there, asker, READS) == []
    assert [finding.run_id for finding in await findings.read(db, here, asker, READS)] == [changed_here]
    # A run of the other organization is not this order's run.
    with pytest.raises(ValueError, match="not an ended run"):
        await findings.record(db, here, theirs.run_id)
    assert await _stored(db, here) == 1


async def test_a_finding_cannot_be_written_into_another_organization(db, people, elsewhere) -> None:  # noqa: F811
    """The policy's WITH CHECK: a session bound to one organization cannot stamp a row with another's id."""
    asker = people[0]
    order_id = await _kept(db, asker)
    db.add(
        AgentFinding(
            tenant_id=elsewhere, order_id=order_id, run_id=uuid.uuid4(), account_id=asker, kind="changed", changes=[],
            permissions=[], provider="p", model="m", tools=[],
        )
    )  # fmt: skip
    with pytest.raises(DBAPIError, match="row-level security"):
        await db.commit()
    await db.rollback()


async def test_the_same_answer_again_is_no_finding_and_becomes_the_answer_to_compare_with(db, people) -> None:  # noqa: F811
    asker = people[0]
    order_id = await _kept(db, asker)
    first = (await order_row(db, order_id)).last_answered_at
    # The same permissions written in another order are the same permissions: the answers are compared.
    backwards = sorted(READS, reverse=True)
    await db.execute(update(AgentOrder).where(AgentOrder.id == order_id).values(last_answer_permissions=backwards))
    await db.commit()

    run_id = await answered(db, asker, call=3)  # the same fact, cited from another call
    recorded = await findings.record(db, order_id, run_id)

    assert (recorded.outcome, recorded.finding, recorded.paused) == ("answered", None, False)
    assert await _stored(db, order_id) == 0
    row = await order_row(db, order_id)
    assert row.last_answered_at > first and [held["call"] for held in row.last_answer] == [3]
    assert row.last_answer_permissions == sorted(READS)


@pytest.mark.parametrize(
    ("read_with", "both"),
    [(("vuln:read", "device:read"), READS), ((*READS, "audit:read"), (*READS, "audit:read"))],
    ids=["a narrower read", "a wider read"],
)
async def test_answers_read_with_different_permissions_are_not_compared(db, people, read_with, both) -> None:  # noqa: F811
    """A difference across such a boundary could be the read and not the fleet, in either direction.
    So nothing is compared, the finding says so in a kind of its own, and the new answer with its
    own list is what the next one is compared with. The run answered, so it is no miss."""
    asker = people[0]
    order_id = await _kept(db, asker)
    await db.execute(update(AgentOrder).where(AgentOrder.id == order_id).values(misses=2))
    await db.commit()

    # Another value at the same place: compared, it would be `changed`.
    apart = await _read_with(db, await answered(db, asker, value=NEW_SERIAL), read_with)
    recorded = await findings.record(db, order_id, apart)

    assert (recorded.outcome, recorded.paused) == ("answered", False)
    [finding] = await _rows(db, order_id)
    assert (finding.id, finding.run_id, finding.kind, finding.changes) == (recorded.finding, apart, findings.NOT_COMPARED, [])
    assert finding.permissions == sorted(both)  # every one either answer was read with
    row = await order_row(db, order_id)
    assert ([held["value"] for held in row.last_answer], row.last_answer_permissions) == ([NEW_SERIAL], sorted(read_with))
    assert (row.misses, row.state, row.last_outcome) == (0, orders.ACTIVE, "answered")

    # From here the new answer is the one compared with: the same again is no finding, and another value is a change
    # between two answers read alike, which says so in its own list.
    again = await _read_with(db, await answered(db, asker, value=NEW_SERIAL, call=2), read_with)
    assert (await findings.record(db, order_id, again)).finding is None
    moved = await _read_with(db, await answered(db, asker, value="SYNENG009"), read_with)
    assert (await findings.record(db, order_id, moved)).finding is not None
    newest, _ = await _rows(db, order_id)
    assert (newest.kind, newest.permissions) == (findings.CHANGED, sorted(read_with))
    assert (newest.changes[0]["before"], newest.changes[0]["after"]) == (NEW_SERIAL, "SYNENG009")


async def test_a_finding_read_with_more_than_its_author_now_holds_is_given_back_empty(db, people) -> None:  # noqa: F811
    """As a read of a run refuses an answer read with more: the id, the time and the word, and
    nothing the finding holds. Nothing is deleted, so it is given again once they hold it all again."""
    asker = people[0]
    order_id = await _kept(db, asker)
    run_id = await answered(db, asker, value=NEW_SERIAL)
    assert (await findings.record(db, order_id, run_id)).finding is not None
    [finding] = await _rows(db, order_id)
    assert finding.permissions == sorted(READS)

    lowered = ("vuln:read", "device:read", "audit:read")  # one lost; a gain does not make up for it
    assert await findings.read(db, order_id, asker, lowered) == [
        findings.Shown(id=finding.id, created_at=finding.created_at, withheld=findings.LOWERED)
    ]
    assert await findings.read(db, order_id, asker, ()) == await findings.read(db, order_id, asker, lowered)
    assert await _stored(db, order_id) == 1

    for holding in ((*READS, "audit:read"), [Permission(held) for held in READS]):  # as strings, or as a session holds them
        [given] = await findings.read(db, order_id, asker, holding)
        assert (given.withheld, given.kind, given.run_id) == (None, findings.CHANGED, run_id)
        assert given.changes[0]["after"] == NEW_SERIAL

    # A finding that compared nothing is held by both answers' permissions too, though it lists no change.
    narrower = ("vuln:read", "device:read")
    apart = await _read_with(db, await answered(db, asker), narrower)
    assert (await findings.record(db, order_id, apart)).finding is not None
    newest, older = await findings.read(db, order_id, asker, narrower)
    assert (newest.withheld, newest.kind, older.withheld) == (findings.LOWERED, None, findings.LOWERED)
    newest, _ = await findings.read(db, order_id, asker, READS)
    assert (newest.withheld, newest.kind, newest.changes) == (None, findings.NOT_COMPARED, [])


async def test_a_run_with_no_checked_answer_writes_no_finding_and_the_third_miss_pauses(db, people) -> None:  # noqa: F811
    asker = people[0]
    order_id = await _kept(db, asker)
    kept_at = (await order_row(db, order_id)).last_answered_at

    async def after(outcome: str) -> tuple:
        recorded = await findings.record(db, order_id, await ended(db, asker, outcome))
        row = await order_row(db, order_id)
        assert (recorded.outcome, recorded.finding, row.last_outcome) == (outcome, None, outcome)
        return row.misses, row.state, row.state_reason, recorded.paused

    assert await after("answer_refused") == (1, orders.ACTIVE, None, False)
    # The model server's own stops and the product's are stored and are no miss; they do not end the row of misses either.
    not_misses = ("time_cap", "call_timeout", "busy", "model_error", "access_ended", "agent_off", runs.INTERRUPTED, runs.STOPPED)
    for not_counted in not_misses:
        assert await after(not_counted) == (1, orders.ACTIVE, None, False), not_counted
    assert await after("no_answer") == (2, orders.ACTIVE, None, False)
    assert await after("token_cap") == (3, orders.PAUSED, orders.NO_CHECKED_ANSWER, True)
    assert await after("model_call_cap") == (4, orders.PAUSED, orders.NO_CHECKED_ANSWER, False)  # paused once

    row = await order_row(db, order_id)
    assert [held["value"] for held in row.last_answer] == [SERIAL] and row.last_answered_at == kept_at
    assert await _stored(db, order_id) == 0

    # A renewal wakes it with no misses, and an answer clears the misses it has since.
    await orders.renew(db, order_id, author(asker))
    assert await after("empty_reply") == (1, orders.ACTIVE, None, False)
    recorded = await findings.record(db, order_id, await answered(db, asker))
    assert (recorded.finding, (await order_row(db, order_id)).misses) == (None, 0)


async def test_every_counted_word_is_a_miss_on_a_row(db, people) -> None:  # noqa: F811
    asker = people[0]
    order_id = await _kept(db, asker)
    for outcome in sorted(findings.COUNTED):
        await db.execute(update(AgentOrder).where(AgentOrder.id == order_id).values(misses=0, state=orders.ACTIVE))
        await db.commit()
        await findings.record(db, order_id, await ended(db, asker, outcome))
        assert (await order_row(db, order_id)).misses == 1, outcome


async def test_a_run_is_recorded_once_and_a_stopped_order_takes_nothing(db, people) -> None:  # noqa: F811
    asker, other, *_ = people
    order_id = await _kept(db, asker)

    miss = await ended(db, asker, "answer_refused")
    assert (await findings.record(db, order_id, miss)).outcome == "answer_refused"
    assert await findings.record(db, order_id, miss) is None  # the same run again
    assert (await order_row(db, order_id)).misses == 1

    running = uuid.uuid4()
    await runs.start(db, running, account_id=asker, question="q", permissions=["device:read"])
    for not_this_order_s in (running, await answered(db, other, value=NEW_SERIAL), uuid.uuid4()):
        with pytest.raises(ValueError, match="not an ended run"):
            await findings.record(db, order_id, not_this_order_s)
    row = await order_row(db, order_id)
    assert (row.last_run_id, row.misses, await _stored(db, order_id)) == (miss, 1, 0)
    assert await findings.record(db, uuid.uuid4(), miss) is None  # no such order

    assert await orders.stop(db, order_id) is True
    assert await findings.record(db, order_id, await answered(db, asker, value=NEW_SERIAL)) is None
    row = await order_row(db, order_id)
    assert (row.state, row.last_run_id, row.last_outcome) == (orders.STOPPED, miss, "answer_refused")
    assert [held["value"] for held in row.last_answer] == [SERIAL] and await _stored(db, order_id) == 0


async def test_a_stop_that_has_the_order_s_row_first_is_waited_for_and_not_written_over(db, people) -> None:  # noqa: F811
    """`record` reads the order under a lock on its row, so a stop lands before all of it or after.
    Here the stop has the row first and is still open. Read without the lock, the order would look
    active, and the run's outcome and a finding would be written on an order that is then stopped."""
    from app.core.database import bound_tenant_id, session_for_tenant

    asker = people[0]
    order_id = await _kept(db, asker)
    kept_run = (await order_row(db, order_id)).last_run_id
    run_id = await answered(db, asker, value=NEW_SERIAL)

    async with session_for_tenant(bound_tenant_id(db)) as stopping:
        # The stop's own write, not yet committed: it holds the row, and nobody else sees the order stopped.
        await stopping.execute(update(AgentOrder).where(AgentOrder.id == order_id).values(state=orders.STOPPED))
        recording = asyncio.create_task(findings.record(db, order_id, run_id))
        _, waiting = await asyncio.wait({recording}, timeout=0.5)
        assert waiting, "the run was recorded while a stop held the order's row"
        await stopping.commit()

    assert await recording is None
    row = await order_row(db, order_id)
    assert (row.state, row.last_run_id, [held["value"] for held in row.last_answer]) == (orders.STOPPED, kept_run, [SERIAL])
    assert await _stored(db, order_id) == 0


async def test_a_call_that_writes_nothing_lets_the_order_s_row_go(db, people) -> None:  # noqa: F811
    """`record` holds the order's row while it writes. When it writes nothing, or raises, the
    caller's transaction is still open, and the row must not stay held in it."""
    from app.core.database import bound_tenant_id, session_for_tenant

    asker = people[0]
    order_id = await _kept(db, asker)
    miss = await ended(db, asker, "answer_refused")
    assert await findings.record(db, order_id, miss) is not None

    async def free() -> bool:
        """Whether another session can take the order's row at once."""
        async with session_for_tenant(bound_tenant_id(db)) as another:
            try:
                await another.execute(select(AgentOrder.id).where(AgentOrder.id == order_id).with_for_update(nowait=True))
            except DBAPIError:
                return False
            return True

    assert await findings.record(db, order_id, miss) is None  # the same run again
    assert db.in_transaction() and await free()
    with pytest.raises(ValueError, match="not an ended run"):
        await findings.record(db, order_id, uuid.uuid4())
    assert db.in_transaction() and await free()
    await db.rollback()


async def test_the_thirty_first_finding_deletes_the_oldest_and_the_order_takes_its_findings_with_it(db, people) -> None:  # noqa: F811
    asker, other, *_ = people
    order_id = await _kept(db, asker)
    theirs = await _kept(db, other)
    assert (await findings.record(db, theirs, await answered(db, other, value=NEW_SERIAL))).finding is not None

    stored = []
    for day in range(findings.KEPT + 1):
        recorded = await findings.record(db, order_id, await answered(db, asker, value=f"SERIAL-{day:02d}"))
        stored.append(recorded.finding)
    assert None not in stored and len(set(stored)) == findings.KEPT + 1

    kept = await findings.read(db, order_id, asker, READS)
    assert [finding.id for finding in kept] == stored[:0:-1]  # the newest first, and the first one gone
    assert kept[0].changes[0]["after"] == f"SERIAL-{findings.KEPT:02d}"
    assert all(newer.created_at >= older.created_at for newer, older in pairwise(kept))
    assert await _stored(db, order_id) == findings.KEPT
    assert await _stored(db, theirs) == 1  # another order's findings are not counted or deleted

    assert await orders.discard(db, order_id, asker) is True
    assert await _stored(db, order_id) == 0 and await findings.read(db, order_id, asker, READS) == []
    assert await _stored(db, theirs) == 1
    assert datetime.now(UTC) >= kept[0].created_at
