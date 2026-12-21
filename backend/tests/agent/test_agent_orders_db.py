"""Standing orders on Postgres (#1169): what an order is kept from, the limits and the lock under
them, a renewal, the author's delete, an administrator's stop and list, row-level security between
organizations, and that one person's orders are not another's.

Gated on RUN_DB_TESTS. The people and the second organization are this file's own and are removed
after each test; removing an account removes its runs, its orders and their findings, which is one
of the rules here.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.agent import orders, run, runs
from app.agent.answer import CheckedAnswer, Refusal, WrittenFact
from app.core import mfa, passkeys
from app.models.schema import Account, AgentFinding, AgentOrder, AgentRun, Tenant

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

READS = ("vuln:read", "device:read", "app:read")
QUESTION = "Which Mac has serial SYNENG007?"
SERIAL = "SYNENG007"
_EMAIL = "agent-orders-"
# What the model asked `get_device` for, and what the tool ran with after the bridge's page bound,
# each as the trail keeps it: text.
ASKED = run._kept({"id": "syn-eng-07"})
RAN = run._kept({"id": "syn-eng-07", "page_size": 50})


def fact(value: str = SERIAL, *, call: int = 1) -> WrittenFact:
    """One Mac's serial number, as a run returns a fact: no arguments of its own, and a source
    written from the trail (`run._returned`). `call` is the call it is cited from."""
    return WrittenFact(
        kind="value",
        record="syn-eng-07",
        field="serialNumber",
        value=value,
        text=f"syn-eng-07 serialNumber: {value}",
        source=f"call {call}: get_device {RAN}",
        call=call,
        tool="get_device",
        arguments={},
    )


def _trail(call: int) -> tuple[run.TrailEntry, ...]:
    made = [
        run.TrailEntry(
            call=number, model_call=number, tool="get_device", arguments=ASKED, ran=RAN,
            ok=True, reason=None, status=200, block_bytes=412, omitted=0,
        )
        for number in range(1, call + 1)
    ]  # fmt: skip
    # A call the model asked for under a name of its own: it returned nothing, and no finding names it.
    refused = run.TrailEntry(
        call=None, model_call=call, tool="read_everything", arguments="{}", ran=None,
        ok=False, reason="tool_call_cap", status=None, block_bytes=0, omitted=0,
    )  # fmt: skip
    return (*made, refused)


async def answered(db, account_id: str, *, value: str = SERIAL, call: int = 1, ago: timedelta | None = None) -> uuid.UUID:
    """A run of the person's that ended `answered` with one fact, in the session's organization: its
    id. It is as a run returns it: the fact holds no arguments, and what its call ran with is on
    the trail. `ago` moves its end back."""
    run_id = uuid.uuid4()
    await runs.start(db, run_id, account_id=account_id, question=QUESTION, permissions=READS)
    returned = run.Run(
        id=run_id,
        outcome="answered",
        provider="openai_compatible",
        model=run.AGENT_MODELS[0],
        answer=CheckedAnswer(outcome="answered", facts=(fact(value, call=call),)),
        trail=_trail(call),
        counts=run.Counts(model_calls=2, tool_calls=call, input_tokens=900, output_tokens=40, seconds=3.5),
    )
    assert await runs.finish(db, returned) is True
    if ago:
        await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(finished_at=datetime.now(UTC) - ago))
        await db.commit()
    return run_id


async def ended(db, account_id: str, outcome: str) -> uuid.UUID:
    """A run of the person's that ended with `outcome` and no checked answer: its id."""
    run_id = uuid.uuid4()
    await runs.start(db, run_id, account_id=account_id, question=QUESTION, permissions=READS)
    if outcome in (runs.STOPPED, runs.INTERRUPTED, run.INTERNAL_ERROR):
        assert await runs.end(db, run_id, outcome) is True
        return run_id
    refusal = Refusal(reason="mismatch", fact=1, message="The fact's value is not what serialNumber holds in the cited record.")
    answer = CheckedAnswer(outcome="refused", refusal=refusal) if outcome == "answer_refused" else None
    returned = run.Run(id=run_id, outcome=outcome, provider="openai_compatible", model=run.AGENT_MODELS[0], answer=answer)
    assert await runs.finish(db, returned) is True
    return run_id


# When the session an author of these tests acts from was made: days before any keep or renewal here.
SIGNED_IN_AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
# The migration that added that time to an order's row, which one test here loads from its file and walks.
HOLD_MIGRATION = Path(__file__).resolve().parents[2] / "migrations/versions/9bb667a3084a_sessions_ended_at.py"


def author(
    account_id: str, *, generation: int = 1, permissions=READS, signed_in: str = "password", made: datetime = SIGNED_IN_AT
) -> orders.Author:
    """The person as a signed-in session of theirs stands: at home in the operational organization."""
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    return orders.Author(
        account_id=account_id,
        home_tenant_id=OPERATIONAL_TENANT_ID,
        label=f"{account_id}@example.com",
        auth_method=signed_in,
        session_created_at=made,
        credential_generation=generation,
        permissions=frozenset(permissions),
    )


async def order_row(db, order_id: uuid.UUID) -> AgentOrder | None:
    """The order as the database holds it now, whoever asks."""
    return await db.scalar(select(AgentOrder).where(AgentOrder.id == order_id).execution_options(populate_existing=True))


@pytest_asyncio.fixture(loop_scope="session")
async def people(db):
    """Four people in the operational organization: their account ids. A run that stopped before
    its own clean-up left accounts behind, so they go first."""
    await db.execute(delete(Account).where(Account.email.like(f"{_EMAIL}%")))
    made = [Account(email=f"{_EMAIL}{uuid.uuid4().hex[:12]}@example.com", display_name=f"Person {n}") for n in range(4)]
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
    """A second organization: its id. Its orders and runs go before it does."""
    from app.core.database import session_for_tenant, unscoped_session

    tenant_id = uuid.uuid4()
    async with unscoped_session() as unscoped:
        unscoped.add(Tenant(id=tenant_id, slug=f"agent-orders-{tenant_id.hex[:8]}", name="Orders elsewhere", kind="operational"))
        await unscoped.commit()
    try:
        yield tenant_id
    finally:
        async with session_for_tenant(tenant_id) as other:
            await other.execute(text("DELETE FROM agent_orders"))
            await other.execute(text("DELETE FROM agent_runs"))
            await other.commit()
        async with unscoped_session() as unscoped:
            await unscoped.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await unscoped.commit()


async def _refused(pressing) -> str:
    with pytest.raises(orders.OrderRefused) as refused:
        await pressing
    return refused.value.reason


async def _counted(db) -> int:
    return await db.scalar(select(func.count()).select_from(AgentOrder))


async def test_the_helpers_build_a_run_as_a_run_returns_it() -> None:
    """`fact` and `answered` stand for a returned run here and in the findings tests. A run hands on
    what the check wrote through `run._returned`, and this is that function's own result."""
    checked = fact(call=2).model_copy(update={"arguments": {"id": "syn-eng-07"}, "source": "as the check wrote it"})
    returned = run._returned(CheckedAnswer(outcome="answered", facts=(checked,)), list(_trail(2)))
    assert returned.facts == (fact(call=2),)
    assert (fact().arguments, ASKED, RAN) == ({}, '{"id":"syn-eng-07"}', '{"id":"syn-eng-07","page_size":50}')


async def test_an_order_is_kept_from_the_person_s_own_answered_run(db, people) -> None:
    from app.core.database import bound_tenant_id
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    asker = people[0]
    run_id = await answered(db, asker)
    before = datetime.now(UTC)

    kept = await orders.keep(db, run_id, author(asker, generation=7, signed_in=mfa.METHOD_TOTP))

    row = await order_row(db, kept.id)
    assert (row.tenant_id, row.account_id, row.home_tenant_id) == (bound_tenant_id(db), asker, OPERATIONAL_TENANT_ID)
    assert (row.question, row.from_run_id, row.author_label) == (QUESTION, run_id, f"{asker}@example.com")
    assert (row.credential_generation, row.permissions) == (7, sorted(READS))  # the run's own, not worked out again
    assert row.auth_method == mfa.METHOD_TOTP  # how the keeping session had signed in
    assert row.session_created_at == SIGNED_IN_AT  # and when that session was made, which is not when it kept the order
    assert (row.state, row.state_reason, row.misses, row.ask_again) == (orders.ACTIVE, None, 0, False)
    assert (row.last_run_id, row.last_outcome, row.last_run_at, row.renewed_at, row.claimed_until) == (None,) * 5
    assert [(held["record"], held["field"], held["value"]) for held in row.last_answer] == [
        ("syn-eng-07", "serialNumber", SERIAL)
    ]
    # What its call ran with, as the trail's text and not as what the model asked for; the fact's own arguments stay empty.
    assert [(held["ran"], held["arguments"]) for held in row.last_answer] == [(RAN, {})]
    assert row.last_answer == orders.kept_facts({"facts": [fact().model_dump(mode="json")]}, [{"call": 1, "ran": RAN}])
    assert row.last_answer_permissions == sorted(READS)  # what that answer was read with
    assert row.last_answered_at == (await runs.read(db, run_id, asker)).finished_at
    assert before <= row.created_at <= datetime.now(UTC)
    assert row.expires_at - row.created_at == orders.LIFE
    assert row.next_run_at - row.created_at == orders.INTERVAL
    assert [mine.id for mine in await orders.mine(db, asker)] == [kept.id]


async def test_a_run_that_is_not_theirs_not_answered_or_too_old_is_not_kept(db, people) -> None:
    asker, other, *_ = people
    theirs = await answered(db, other)
    running = uuid.uuid4()
    await runs.start(db, running, account_id=asker, question=QUESTION, permissions=READS)

    assert await _refused(orders.keep(db, theirs, author(asker))) == "no_run"  # another person's, in the same organization
    assert await _refused(orders.keep(db, uuid.uuid4(), author(asker))) == "no_run"
    assert await _refused(orders.keep(db, running, author(asker))) == "not_answered"
    for outcome in ("answer_refused", "no_answer", "time_cap", runs.STOPPED):
        assert await _refused(orders.keep(db, await ended(db, asker, outcome), author(asker))) == "not_answered", outcome
    old = await answered(db, asker, ago=orders.KEPT_WITHIN + timedelta(seconds=30))
    assert await _refused(orders.keep(db, old, author(asker))) == "too_old"
    # Facts on a row that did not end `answered` are not a checked answer.
    odd = await answered(db, asker)
    await db.execute(update(AgentRun).where(AgentRun.id == odd).values(outcome="answer_refused"))
    await db.commit()
    assert await _refused(orders.keep(db, odd, author(asker))) == "not_answered"
    assert await _counted(db) == 0

    fresh = await answered(db, asker, ago=orders.KEPT_WITHIN - timedelta(seconds=30))
    await orders.keep(db, fresh, author(asker))
    assert await _refused(orders.keep(db, fresh, author(asker))) == "already_kept"
    assert await _counted(db) == 1


async def test_a_run_that_read_with_nothing_an_order_may_use_is_not_kept(db, people) -> None:
    asker = people[0]
    run_id = await answered(db, asker)
    await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(permissions=["feature-flag:write"]))
    await db.commit()
    holding = author(asker, permissions=(*READS, "feature-flag:write"))  # all the run read with, so it is not lowered
    assert await _refused(orders.keep(db, run_id, holding)) == "no_read_permissions"
    assert await _counted(db) == 0


async def test_a_run_read_with_a_permission_its_person_has_since_lost_is_not_kept(db, people) -> None:
    """As a read of that run refuses it: a stored answer goes to nobody who holds less than it was read with."""
    asker = people[0]
    run_id = await answered(db, asker)  # read with all three
    lowered = author(asker, permissions=("vuln:read", "device:read", "audit:read"))  # one lost; a gain does not make up for it
    assert await _refused(orders.keep(db, run_id, lowered)) == "permissions_lowered"
    # Asked before anything of the answer is said: a run that gave no answer is refused with the same word.
    assert await _refused(orders.keep(db, await ended(db, asker, "no_answer"), lowered)) == "permissions_lowered"
    assert await _counted(db) == 0

    # The run's own list is what is asked, whatever it holds, and it is what the row keeps for the answer.
    wide = await answered(db, asker)
    await db.execute(update(AgentRun).where(AgentRun.id == wide).values(permissions=[*READS, "feature-flag:write"]))
    await db.commit()
    assert await _refused(orders.keep(db, wide, author(asker))) == "permissions_lowered"
    kept = await orders.keep(db, wide, author(asker, permissions=(*READS, "audit:read", "feature-flag:write")))
    row = await order_row(db, kept.id)
    assert row.permissions == sorted(READS)  # the most a run of this order may read with
    assert row.last_answer_permissions == sorted((*READS, "feature-flag:write"))  # what that answer was read with


async def test_another_organization_neither_keeps_reads_renews_stops_nor_deletes(db, people, elsewhere) -> None:
    from app.core.database import session_for_tenant

    asker = people[0]
    run_here = await answered(db, asker)
    here = await orders.keep(db, run_here, author(asker))
    async with session_for_tenant(elsewhere) as other:
        # The right person, the wrong organization: the run is not there to keep, and the order is not there at all.
        assert await _refused(orders.keep(other, run_here, author(asker))) == "no_run"
        assert await orders.mine(other, asker) == [] and await orders.every(other) == []
        assert await _refused(orders.renew(other, here.id, author(asker))) == "no_order"
        assert await orders.stop(other, here.id) is False
        assert await orders.discard(other, here.id, asker) is False

        there = await orders.keep(other, await answered(other, asker), author(asker))
        assert there.tenant_id == elsewhere
        assert [listed.id for listed in await orders.every(other)] == [there.id]

    row = await order_row(db, here.id)
    assert (row.state, row.renewed_at) == (orders.ACTIVE, None)
    assert [mine.id for mine in await orders.mine(db, asker)] == [here.id]
    assert [listed.id for listed in await orders.every(db)] == [here.id]
    assert await orders.discard(db, there.id, asker) is False


async def test_an_order_cannot_be_written_into_another_organization(db, people, elsewhere) -> None:
    """The policy's WITH CHECK: a session bound to one organization cannot stamp a row with another's id."""
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    now = datetime.now(UTC)
    db.add(
        AgentOrder(
            tenant_id=elsewhere, account_id=people[0], home_tenant_id=OPERATIONAL_TENANT_ID, author_label="a", question="q",
            from_run_id=uuid.uuid4(), credential_generation=1, permissions=[], expires_at=now, next_run_at=now, last_answer=[],
            last_answer_permissions=[], last_answered_at=now, auth_method="password", session_created_at=now,
        )
    )  # fmt: skip
    with pytest.raises(DBAPIError, match="row-level security"):
        await db.commit()
    await db.rollback()


async def test_both_tables_have_row_level_security_forced_and_the_one_policy(db) -> None:
    tables = ("agent_orders", "agent_findings")
    flags = await db.execute(
        text("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(:tables)"),
        {"tables": list(tables)},
    )
    assert sorted(tuple(row) for row in flags) == [(table, True, True) for table in sorted(tables)]
    policies = await db.execute(
        text("SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies WHERE tablename = ANY(:tables)"),
        {"tables": list(tables)},
    )
    found = sorted(tuple(row) for row in policies)
    assert [(table, name, cmd) for table, name, cmd, _, _ in found] == [
        (table, "tenant_isolation", "ALL") for table in sorted(tables)
    ]
    assert all("looninspect.tenant_id" in qual and "looninspect.tenant_id" in check for *_, qual, check in found)


async def test_the_upgrade_gives_each_order_already_kept_the_later_of_its_keep_and_its_last_renewal(db) -> None:
    """`9bb667a3084a` over orders two organizations already hold, in a schema of this test's own with
    the policy forced as it is on the real table. The session an order was kept or last renewed from
    was made no later than that keep or renewal, so that is the time each row takes; the column then
    refuses a row without one, the downgrade takes both columns away and the upgrade runs again."""
    spec = importlib.util.spec_from_file_location("sessions_ended_at", HOLD_MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    kept, renewed = SIGNED_IN_AT + timedelta(days=1), SIGNED_IN_AT + timedelta(days=9)
    organizations = [uuid.uuid4(), uuid.uuid4()]
    held = {tenant: {uuid.uuid4(): (kept, None), uuid.uuid4(): (kept, renewed)} for tenant in organizations}
    bind = text("SELECT set_config('looninspect.tenant_id', :tenant, true)")

    def columns(connection) -> dict[str, str]:
        found = connection.execute(
            text(
                "SELECT table_name || '.' || column_name, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'order_hold_test' AND column_name IN ('sessions_ended_at', 'session_created_at')"
            )
        )
        return dict(tuple(row) for row in found)

    def exercise(connection) -> None:
        connection.execute(text("CREATE SCHEMA order_hold_test"))
        connection.execute(text("SET LOCAL search_path TO order_hold_test"))
        connection.execute(text("CREATE TABLE tenants (id uuid PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE accounts (id varchar(36) PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE agent_orders (id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants (id), "
                "created_at timestamptz NOT NULL, renewed_at timestamptz)"
            )
        )
        connection.execute(text("ALTER TABLE agent_orders ENABLE ROW LEVEL SECURITY"))
        connection.execute(text("ALTER TABLE agent_orders FORCE ROW LEVEL SECURITY"))
        connection.execute(
            text(
                "CREATE POLICY tenant_isolation ON agent_orders "
                "USING (tenant_id = current_setting('looninspect.tenant_id')::uuid) "
                "WITH CHECK (tenant_id = current_setting('looninspect.tenant_id')::uuid)"
            )
        )
        connection.execute(text("INSERT INTO accounts VALUES ('an-account')"))
        for tenant, rows in held.items():
            connection.execute(text("INSERT INTO tenants VALUES (:tenant)"), {"tenant": tenant})
            connection.execute(bind, {"tenant": str(tenant)})
            for order_id, (created_at, renewed_at) in rows.items():
                connection.execute(
                    text("INSERT INTO agent_orders VALUES (:id, :tenant, :created_at, :renewed_at)"),
                    {"id": order_id, "tenant": tenant, "created_at": created_at, "renewed_at": renewed_at},
                )

        with Operations.context(MigrationContext.configure(connection)):
            for step in (migration.upgrade, migration.downgrade, migration.upgrade):
                try:
                    step()
                except DBAPIError as refused:
                    pytest.fail(f"the {step.__name__} failed over orders already kept: {refused.orig}")
                if step is migration.downgrade:
                    assert columns(connection) == {}, "the downgrade leaves neither column"
                    continue
                assert columns(connection) == {"accounts.sessions_ended_at": "YES", "agent_orders.session_created_at": "NO"}
                assert connection.execute(text("SELECT sessions_ended_at FROM accounts")).scalars().all() == [None]
                for tenant, rows in held.items():
                    connection.execute(bind, {"tenant": str(tenant)})
                    found = connection.execute(text("SELECT id, session_created_at FROM agent_orders"))
                    assert dict(tuple(row) for row in found) == {
                        order_id: renewed_at or created_at for order_id, (created_at, renewed_at) in rows.items()
                    }

    try:
        await (await db.connection()).run_sync(exercise)
    finally:
        await db.rollback()


async def test_a_person_s_fourth_order_is_refused_and_a_stopped_or_expired_one_makes_room(db, people) -> None:
    asker, other, *_ = people
    kept = [await orders.keep(db, await answered(db, asker), author(asker)) for _ in range(orders.PER_PERSON)]
    assert await _refused(orders.keep(db, await answered(db, asker), author(asker))) == "person_limit"
    await orders.keep(db, await answered(db, other), author(other))  # the limit is each person's own

    # A paused order still counts.
    await db.execute(update(AgentOrder).where(AgentOrder.id == kept[0].id).values(state=orders.PAUSED))
    await db.commit()
    assert await _refused(orders.keep(db, await answered(db, asker), author(asker))) == "person_limit"

    # A stopped one does not, and neither does an expired one.
    assert await orders.stop(db, kept[0].id) is True
    await orders.keep(db, await answered(db, asker), author(asker))
    assert await _refused(orders.keep(db, await answered(db, asker), author(asker))) == "person_limit"
    await db.execute(
        update(AgentOrder).where(AgentOrder.id == kept[1].id).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()
    await orders.keep(db, await answered(db, asker), author(asker))
    assert await _refused(orders.keep(db, await answered(db, asker), author(asker))) == "person_limit"
    assert len(await orders.mine(db, asker)) == orders.PER_PERSON + 2


async def test_an_organization_s_eleventh_order_is_refused(db, people) -> None:
    *full, last = people
    assert await _counted(db) == 0, "orders were left in the test organization by something else"
    for person in full:
        for _ in range(orders.PER_PERSON):
            await orders.keep(db, await answered(db, person), author(person))
    await orders.keep(db, await answered(db, last), author(last))
    assert await _counted(db) == orders.PER_ORGANIZATION

    assert await _refused(orders.keep(db, await answered(db, last), author(last))) == "organization_limit"
    assert await _counted(db) == orders.PER_ORGANIZATION

    [oldest, *_] = reversed(await orders.mine(db, full[0]))
    assert await orders.discard(db, oldest.id, full[0]) is True
    await orders.keep(db, await answered(db, last), author(last))
    assert await _counted(db) == orders.PER_ORGANIZATION


@pytest.mark.parametrize("second", ["a keep", "a renewal of an expired order"])
async def test_two_presses_at_once_cannot_both_pass_a_limit(db, people, monkeypatch, second: str) -> None:
    """The count and the write are under one lock for the organization. The first press to pass its
    count is held here until the other reaches its own count, or half a second: without the lock
    the other gets there, reads one order short of the limit too, and both are written."""
    from app.core.database import bound_tenant_id, session_for_tenant

    asker = people[0]
    expired = await orders.keep(db, await answered(db, asker), author(asker))
    await db.execute(
        update(AgentOrder).where(AgentOrder.id == expired.id).values(expires_at=datetime.now(UTC) - timedelta(days=1))
    )
    await db.commit()
    for _ in range(orders.PER_PERSON - 1):
        await orders.keep(db, await answered(db, asker), author(asker))
    runs_to_keep = [await answered(db, asker), await answered(db, asker)]

    count, first_passed, other_counting = orders._room, [], asyncio.Event()

    async def room(session, account_id, now) -> None:
        if first_passed:
            other_counting.set()
        await count(session, account_id, now)
        if not first_passed:
            first_passed.append(session)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(other_counting.wait(), timeout=0.5)

    monkeypatch.setattr(orders, "_room", room)

    async def press(pressing) -> str:
        async with session_for_tenant(bound_tenant_id(db)) as own:
            try:
                await pressing(own)
            except orders.OrderRefused as refused:
                return refused.reason
            return "written"

    presses = [
        lambda own: orders.keep(own, runs_to_keep[0], author(asker)),
        (lambda own: orders.keep(own, runs_to_keep[1], author(asker)))
        if second == "a keep"
        else (lambda own: orders.renew(own, expired.id, author(asker))),
    ]
    assert sorted(await asyncio.gather(*map(press, presses))) == ["person_limit", "written"]
    live = [mine for mine in await orders.mine(db, asker) if mine.expires_at > datetime.now(UTC)]
    assert len(live) == orders.PER_PERSON


async def test_a_refused_keep_gives_the_lock_back(db, people) -> None:
    """A refusal leaves the caller's transaction open. If it left the organization's lock held too,
    nobody else there could keep or renew until that session ended."""
    from app.core.database import bound_tenant_id, session_for_tenant

    asker, other, *_ = people
    spare = await answered(db, other)
    for _ in range(orders.PER_PERSON):
        await orders.keep(db, await answered(db, asker), author(asker))
    full = await answered(db, asker)

    assert await _refused(orders.keep(db, full, author(asker))) == "person_limit"
    assert await _refused(orders.renew(db, uuid.uuid4(), author(asker))) == "no_order"
    assert db.in_transaction()
    async with session_for_tenant(bound_tenant_id(db)) as another:
        await another.execute(select(func.set_config("lock_timeout", "2s", True)))
        await orders.keep(another, spare, author(other))
    await db.rollback()


async def test_a_renewal_writes_the_generation_and_the_permissions_again_and_wakes_a_paused_order(db, people) -> None:
    asker = people[0]
    kept = await orders.keep(db, await answered(db, asker), author(asker, generation=1))
    soon = datetime.now(UTC) + timedelta(hours=1)
    await db.execute(
        update(AgentOrder)
        .where(AgentOrder.id == kept.id)
        .values(state=orders.PAUSED, state_reason=orders.NO_CHECKED_ANSWER, misses=3, expires_at=soon, next_run_at=soon)
    )
    await db.commit()
    before = datetime.now(UTC)

    wider = (*READS, "audit:read", "feature-flag:write")
    held = await order_row(db, kept.id)
    assert (held.auth_method, held.session_created_at) == ("password", SIGNED_IN_AT)
    later = SIGNED_IN_AT + timedelta(days=3)  # the renewing session was made then, and not at this press either
    by_passkey = author(asker, generation=2, permissions=wider, signed_in=passkeys.METHOD, made=later)
    renewed = await orders.renew(db, kept.id, by_passkey)

    row = await order_row(db, kept.id)
    assert renewed.id == row.id
    assert (row.state, row.state_reason, row.misses) == (orders.ACTIVE, None, 0)
    assert (row.credential_generation, row.auth_method) == (2, passkeys.METHOD)  # as the renewing session stands
    assert row.session_created_at == later
    assert row.permissions == sorted((*READS, "audit:read"))  # a role gained since the keep, and never a write
    assert before <= row.renewed_at <= datetime.now(UTC)
    assert row.expires_at - row.renewed_at == orders.LIFE
    assert (row.next_run_at, row.created_at) == (soon, kept.created_at)  # the schedule is not the renewal's to move
    assert [held["value"] for held in row.last_answer] == [SERIAL]

    # A renewal with less narrows what later runs may read with. The stored answer still says what it was read with.
    await orders.renew(db, kept.id, author(asker, generation=3, permissions=("vuln:read",)))
    row = await order_row(db, kept.id)
    assert (row.permissions, row.last_answer_permissions) == (["vuln:read"], sorted(READS))


async def test_a_renewal_is_refused_for_another_person_a_stopped_order_and_no_read_permission(db, people) -> None:
    asker, other, *_ = people
    kept = await orders.keep(db, await answered(db, asker), author(asker))

    assert await _refused(orders.renew(db, kept.id, author(other))) == "no_order"
    assert await _refused(orders.renew(db, uuid.uuid4(), author(asker))) == "no_order"
    assert await _refused(orders.renew(db, kept.id, author(asker, permissions=("feature-flag:write",)))) == "no_read_permissions"
    assert (await order_row(db, kept.id)).renewed_at is None

    assert await orders.stop(db, kept.id) is True
    assert await _refused(orders.renew(db, kept.id, author(asker, generation=2))) == "stopped"
    row = await order_row(db, kept.id)
    assert (row.state, row.state_reason, row.renewed_at, row.credential_generation) == (
        orders.STOPPED,
        orders.BY_ADMINISTRATOR,
        None,
        1,
    )


async def test_an_expired_order_is_renewed_only_while_a_limit_has_room_for_it(db, people) -> None:
    asker = people[0]
    expired = await orders.keep(db, await answered(db, asker), author(asker))
    await db.execute(
        update(AgentOrder).where(AgentOrder.id == expired.id).values(expires_at=datetime.now(UTC) - timedelta(days=1))
    )
    await db.commit()
    live = [await orders.keep(db, await answered(db, asker), author(asker)) for _ in range(orders.PER_PERSON)]

    assert await _refused(orders.renew(db, expired.id, author(asker))) == "person_limit"
    assert (await order_row(db, expired.id)).renewed_at is None
    await orders.renew(db, live[0].id, author(asker))  # one that still counts needs no room

    assert await orders.discard(db, live[1].id, asker) is True
    await orders.renew(db, expired.id, author(asker))
    assert (await order_row(db, expired.id)).expires_at > datetime.now(UTC) + orders.LIFE - timedelta(minutes=1)
    assert await _refused(orders.keep(db, await answered(db, asker), author(asker))) == "person_limit"


async def test_the_author_deletes_their_own_order_and_nobody_else_s(db, people) -> None:
    asker, other, *_ = people
    kept = await orders.keep(db, await answered(db, asker), author(asker))
    theirs = await orders.keep(db, await answered(db, other), author(other))
    db.add(
        AgentFinding(
            order_id=kept.id, run_id=uuid.uuid4(), account_id=asker, kind="changed", changes=[], permissions=[],
            provider="p", model="m", tools=[],
        )
    )  # fmt: skip
    await db.commit()

    assert await orders.discard(db, kept.id, other) is False  # the same organization, another person
    assert await orders.discard(db, uuid.uuid4(), asker) is False
    assert await order_row(db, kept.id) is not None

    assert await orders.discard(db, kept.id, asker) is True
    assert await order_row(db, kept.id) is None
    assert await db.scalar(select(func.count()).select_from(AgentFinding).where(AgentFinding.order_id == kept.id)) == 0
    assert await order_row(db, theirs.id) is not None
    assert await orders.discard(db, kept.id, asker) is False


async def test_an_administrator_s_stop_holds_and_the_list_carries_no_answer(db, people) -> None:
    asker, other, *_ = people
    kept = await orders.keep(db, await answered(db, asker), author(asker))
    theirs = await orders.keep(db, await answered(db, other), author(other))
    await db.execute(update(AgentOrder).where(AgentOrder.id == kept.id).values(claimed_until=datetime.now(UTC)))
    await db.commit()

    assert await orders.stop(db, kept.id) is True
    assert await orders.stop(db, kept.id) is False  # stopped already
    assert await orders.stop(db, uuid.uuid4()) is False
    row = await order_row(db, kept.id)
    assert (row.state, row.state_reason, row.claimed_until) == (orders.STOPPED, orders.BY_ADMINISTRATOR, None)
    assert (await order_row(db, theirs.id)).state == orders.ACTIVE

    listed = {entry.id: entry for entry in await orders.every(db)}
    assert set(listed) == {kept.id, theirs.id}
    entry = listed[kept.id]
    assert (entry.author_label, entry.question, entry.state, entry.state_reason) == (
        f"{asker}@example.com",
        QUESTION,
        orders.STOPPED,
        orders.BY_ADMINISTRATOR,
    )
    assert (entry.last_outcome, entry.last_run_at, entry.created_at, entry.expires_at) == (
        None,
        None,
        row.created_at,
        row.expires_at,
    )
    # The question names the serial number; the answer's record is the Mac's name, which only the answer holds.
    assert "syn-eng-07" not in repr(list(listed.values())) and "syn-eng-07" in repr(row.last_answer)

    # It stays with its author, who still reads it and deletes it.
    assert [(mine.id, mine.state) for mine in await orders.mine(db, asker)] == [(kept.id, orders.STOPPED)]
    assert await orders.discard(db, kept.id, asker) is True


async def test_removing_the_account_removes_its_orders_and_their_findings(db, people) -> None:
    asker, other, *_ = people
    kept = await orders.keep(db, await answered(db, asker), author(asker))
    theirs = await orders.keep(db, await answered(db, other), author(other))
    db.add(
        AgentFinding(
            order_id=kept.id, run_id=uuid.uuid4(), account_id=asker, kind="changed", changes=[], permissions=[],
            provider="p", model="m", tools=[],
        )
    )  # fmt: skip
    await db.commit()

    await db.execute(delete(Account).where(Account.id == asker))
    await db.commit()

    assert await order_row(db, kept.id) is None
    assert await db.scalar(select(func.count()).select_from(AgentFinding).where(AgentFinding.account_id == asker)) == 0
    assert await order_row(db, theirs.id) is not None
