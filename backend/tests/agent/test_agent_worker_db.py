# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""The standing orders' worker on Postgres (#1169), row-level security on: real people keep orders,
the worker's own pass runs them through the person's route's task, and only the model server is a
stand-in (`tests/agent/test_agent_route_db.py`'s `Server`).

An order is kept from an answered run and renewed, so it holds every read its author holds, then
made due by moving its `next_run_at` back: the clock, moved. Overlaps are forced, never sent
together: the first worker is held inside its critical section by an event, and the second runs a
whole pass. A second process is the same code with places of its own (`runs._held`). Gated on
RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, update

from app import main
from app.agent import findings, orders, runs, worker
from app.agent.bridge import ToolBridge
from app.ai.providers import Provider
from app.api import agent as routes
from app.core import outbox, run_grant
from app.core.audit import audit_path_for
from app.core.database import bound_tenant_id, session_for_tenant
from app.core.feature_flags import AGENT_FLAG, AI_FEATURES_FLAG, FEATURE_FLAG_REGISTRY, WITHHELD_FLAGS
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.core.tenant_jobs import operational_tenant_ids
from app.main import app
from app.models.schema import (
    Account,
    AgentFinding,
    AgentOrder,
    AgentRun,
    AIProviderConfig,
    AIUsageAttempt,
    AIUsageCoverage,
    AIUsageDaily,
    AIUsageWork,
    DataSharingSettings,
    Destination,
    EventOutbox,
    FeatureFlag,
    OutboxDelivery,
    ShareLog,
)
from tests.agent.test_agent_orders_db import answered
from tests.agent.test_agent_route_db import (
    ABSENT_BYTES,
    CARD,
    CARD_ROUTE,
    CONNECTION,
    PROVIDER,
    Server,
    _ask,
    _card,
    _consent,
    _ended,
    _stands_in,
    _switch,
    ready,  # noqa: F401
    signed_in,
)
from tests.agent.test_agent_route_db import HOME as NAMED_HOME
from tests.agent.test_agent_run import answer, asks, says
from tests.test_run_grant_db import change, client, people, second, sign_in, trail  # noqa: F401
from tests.test_run_grant_order_db import FACTORS, keep, remove, renew, setting, switch

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

HOME = OPERATIONAL_TENANT_ID
ORDERS = "/api/agent/orders"
# How long a test waits for what should be on its way, on a runner with other work. No passing run waits it out.
PATIENCE = 60
MARK = "ZQ-ORDER-WORKER-MARK"


def _answering() -> tuple[dict, dict]:
    """The model's two replies when it answers: list the connections, then state their provider."""
    return asks(("list_connections", {})), says(answer(PROVIDER))


def answers() -> Server:
    return Server(*_answering())


def held() -> Server:
    """A model that answers, holding its first reply until the test lets it go."""
    return Server(*_answering(), hold=True)


def missing() -> Server:
    """A model whose answer does not pass the check: the value it states is not the record's."""
    return Server(asks(("list_connections", {})), says(answer({**PROVIDER, "says": "fleet"})))


# --- The organization, its orders and what the tests read -----------------------------------------


async def _clear(tenant_id: uuid.UUID = HOME) -> None:
    """Every order of the organization, and with them their findings."""
    async with session_for_tenant(tenant_id) as db:
        await db.execute(delete(AgentOrder))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def worked(ready, monkeypatch):
    """Everything an order's run needs at home: `ready`'s switches, consent, card and connection,
    and the orders' own switch, offered here and not in the build as it ships (`WITHHELD_FLAGS`).
    No order an earlier run left, and the worker starts fresh."""
    monkeypatch.setitem(FEATURE_FLAG_REGISTRY, run_grant.ORDER_SETTING, WITHHELD_FLAGS[run_grant.ORDER_SETTING])
    await _clear()
    await setting(True)
    worker.reset_for_tests()
    try:
        yield ready
    finally:
        worker.reset_for_tests()
        await setting(None)
        await _clear()


@pytest_asyncio.fixture(loop_scope="session")
async def elsewhere(second, worked):
    """The second organization, where the asker is an administrator, with everything an order's
    run needs. All it was given and all a run there wrote goes before the organization does."""
    for key in (run_grant.ORDER_SETTING, AGENT_FLAG, AI_FEATURES_FLAG):
        await _switch(key, True, second)
    await _consent(True, second)
    await _card(CARD, tenant_id=second)
    try:
        yield second
    finally:
        async with session_for_tenant(second) as db:
            for model in (AgentFinding, AgentOrder, AgentRun, FeatureFlag, DataSharingSettings, AIProviderConfig, ShareLog):
                await db.execute(delete(model))
            for model in (AIUsageAttempt, AIUsageWork, AIUsageDaily, AIUsageCoverage):
                await db.execute(delete(model))
            await db.commit()


async def _set(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME, **values: Any) -> None:
    async with session_for_tenant(tenant_id) as db:
        await db.execute(update(AgentOrder).where(AgentOrder.id == order_id).values(**values))
        await db.commit()


async def _due(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME, ago: timedelta = timedelta(minutes=1)) -> None:
    """The clock, moved: the order's run is due."""
    await _set(order_id, tenant_id, next_run_at=datetime.now(UTC) - ago)


async def _order(browser, tenant_id: uuid.UUID = HOME) -> uuid.UUID:
    """An order of this browser's person where their session acts, holding every read they hold, and due."""
    order_id = await keep(browser, renewed=True)
    await _due(order_id, tenant_id)
    return order_id


async def _row(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> AgentOrder | None:
    async with session_for_tenant(tenant_id) as db:
        return await db.scalar(select(AgentOrder).where(AgentOrder.id == order_id).execution_options(populate_existing=True))


async def _written(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> str:
    """The row's version: it moves with every write to it, and with nothing else."""
    async with session_for_tenant(tenant_id) as db:
        return await db.scalar(text("SELECT xmin::text FROM agent_orders WHERE id = :id"), {"id": order_id})


async def _runs_of(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> list[AgentRun]:
    async with session_for_tenant(tenant_id) as db:
        rows = await db.scalars(select(AgentRun).where(AgentRun.order_id == order_id).order_by(AgentRun.started_at))
        return list(rows.all())


async def _order_runs(tenant_id: uuid.UUID = HOME) -> list[AgentRun]:
    """Every order's run in the organization, oldest first: not the person's runs the orders were kept from."""
    async with session_for_tenant(tenant_id) as db:
        rows = await db.scalars(select(AgentRun).where(AgentRun.order_id.is_not(None)).order_by(AgentRun.started_at))
        return list(rows.all())


def _of(action: str, key: str, value: Any, tenant_id: uuid.UUID = HOME) -> list[dict]:
    return [
        row
        for row in trail(tenant_id, action)
        if (row.get(key) if key == "target_id" else row["metadata"].get(key)) == str(value)
    ]


def _paused(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> list[dict]:
    return _of("agent.order.paused", "target_id", order_id, tenant_id)


def _started(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> list[dict]:
    return _of("agent.run.started", "order_id", order_id, tenant_id)


async def _spent(
    tokens: int,
    *,
    account_id: str,
    order_id: uuid.UUID | bool | None = True,
    outcome: str | None = "answered",
    provider: str = "openai_compatible",
    ago: timedelta = timedelta(hours=1),
    tenant_id: uuid.UUID = HOME,
) -> uuid.UUID:
    """A run's row as one that ended `ago`: an order's (of `order_id`, or of an order since
    deleted), or with `order_id=None` a person's. `outcome=None` leaves it running."""
    run_id, now = uuid.uuid4(), datetime.now(UTC)
    of = uuid.uuid4() if order_id is True else order_id
    async with session_for_tenant(tenant_id) as db:
        await runs.start(db, run_id, account_id=account_id, question="planted", permissions=["device:read"], order_id=of)
        ended = {"outcome": outcome, "finished_at": now - ago} if outcome else {}
        values = {"started_at": now - ago - timedelta(seconds=30), "provider": provider, "input_tokens": tokens, **ended}
        await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(**values))
        await db.commit()
    return run_id


def _grants(monkeypatch) -> list[uuid.UUID]:
    """The orders the worker asks a grant for, in order. The grant is then made as it would be."""
    asked, real = [], run_grant.acting_for_order

    def counted(order_id, run_id):
        asked.append(order_id)
        return real(order_id, run_id)

    monkeypatch.setattr(run_grant, "acting_for_order", counted)
    return asked


class Gate:
    """Holds the first worker after its claim and before its grant: inside the critical section,
    with the claim not yet committed and the organization's lock held. Each later worker passes."""

    def __init__(self, monkeypatch) -> None:
        self.reached, self.go, self.runs = asyncio.Event(), asyncio.Event(), []
        real = run_grant.acting_for_order

        @asynccontextmanager
        async def gated(order_id, run_id):
            self.runs.append(run_id)
            if len(self.runs) == 1:
                self.reached.set()
                await self.go.wait()
            async with real(order_id, run_id) as grant:
                yield grant

        monkeypatch.setattr(run_grant, "acting_for_order", gated)


async def _tick() -> bool:
    return await asyncio.wait_for(worker.tick(app), PATIENCE)


def _one(items: list, what: str) -> Any:
    """The one item there should be: that there is exactly one is checked."""
    assert len(items) == 1, f"{len(items)} {what}, where one was due: {items}"
    return items[0]


async def _answer(request) -> int | str:
    """A request's status, or what it raised: an answer a check can compare, whichever it was."""
    try:
        return (await request).status_code
    except Exception as fault:
        return f"raised {type(fault).__name__}: {fault}"


async def _blocked(task: asyncio.Task, *shapes: str) -> bool:
    """Whether a statement matching every LIKE pattern in `shapes`, or with none an advisory lock,
    comes to wait on a lock before `task` ends. Read from a session of its own, each time from a
    fresh activity snapshot."""
    if shapes:
        matched = " AND ".join(f"query LIKE :shape{n}" for n in range(len(shapes)))
        waiting = text(
            "SELECT EXISTS(SELECT FROM pg_stat_activity WHERE datname = current_database()"
            f" AND wait_event_type = 'Lock' AND {matched})"
        )
    else:
        waiting = text(
            "SELECT EXISTS(SELECT FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            " AND database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
        )
    shaped = {f"shape{n}": shape for n, shape in enumerate(shapes)}
    loop = asyncio.get_running_loop()
    deadline = loop.time() + PATIENCE
    async with session_for_tenant(HOME) as db:
        while not task.done() and loop.time() < deadline:
            await db.execute(text("SELECT pg_stat_clear_snapshot()"))
            if await db.scalar(waiting, shaped):
                return True
            await asyncio.sleep(0.02)
    return False


def _disable(admin, account_id: str, status: str = "disabled"):
    return admin.patch(f"/api/accounts/{account_id}", json={"status": status})


async def _enabled(account_id: str) -> None:
    """The account active again, on its row, whatever a test left."""
    await change(update(Account).where(Account.id == account_id).values(status="active"))


async def _findings_of(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> list[AgentFinding]:
    async with session_for_tenant(tenant_id) as db:
        return list((await db.scalars(select(AgentFinding).where(AgentFinding.order_id == order_id))).all())


async def _settled(task: asyncio.Task, within: float = 10.0) -> Any:
    """What a pass came to, once it has ended; that it ended within `within` seconds is checked."""
    done, _ = await asyncio.wait({task}, timeout=within)
    assert task in done, "the pass did not end: it is waiting for something that will not come"
    return task.result()


# --- Off, and not due -----------------------------------------------------------------------------


async def _withheld() -> None:
    """The build as it ships. The organization's row still says on, as an earlier build stored it."""
    del FEATURE_FLAG_REGISTRY[run_grant.ORDER_SETTING]  # `worked` put it there, and its end takes it for gone


OFF = {
    "standing orders": lambda: setting(False),
    "standing orders, withheld": _withheld,
    "Ask": lambda: _switch(AGENT_FLAG, False),
    "AI features": lambda: _switch(AI_FEATURES_FLAG, False),
    "the consent": lambda: _consent(False),
    "no card": lambda: _card(None),
    "a card elsewhere": lambda: _card("https://models.example.com/v1"),
}


@pytest.mark.parametrize("off", OFF)
async def test_an_organization_with_anything_off_runs_no_order_and_writes_nothing_on_it(worked, monkeypatch, off) -> None:
    server = _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    asked = _grants(monkeypatch)
    await OFF[off]()
    version = await _written(order_id)
    assert await _tick() is False
    assert asked == [] and server.bodies == [] and await _runs_of(order_id) == [] and _started(order_id) == []
    assert await _written(order_id) == version, "a pass that runs nothing writes nothing on the order"


async def test_only_an_active_unexpired_unclaimed_order_whose_time_has_come_asks_for_a_grant(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        later = await keep(browser, renewed=True)  # due 24 hours after the keep
        order_id = await _order(browser)
    asked, now = _grants(monkeypatch), datetime.now(UTC)
    for state in (
        {"state": orders.PAUSED, "state_reason": orders.NO_CHECKED_ANSWER},
        {"state": orders.STOPPED, "state_reason": orders.BY_ADMINISTRATOR, "stopped_at": now},
        {"state": orders.ACTIVE, "state_reason": None, "expires_at": now - timedelta(seconds=1)},
        {"expires_at": now + timedelta(days=1), "claimed_until": now + timedelta(minutes=2)},  # another process holds it
    ):
        await _set(order_id, **state)
        assert await _tick() is False and asked == [], state
    await _set(order_id, claimed_until=now - timedelta(seconds=1))  # that claim ran out
    assert await _tick() is True and asked == [order_id]
    assert await _runs_of(later) == []


async def test_the_order_that_has_waited_longest_runs_first_and_one_order_a_pass(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        newer, older = await _order(browser), await _order(browser)
    await _due(older, ago=timedelta(hours=2))
    await _due(newer, ago=timedelta(hours=1))
    assert await _tick() is True
    assert [row.order_id for row in await _order_runs()] == [older]
    _stands_in(monkeypatch, answers())
    assert await _tick() is True
    assert [row.order_id for row in await _order_runs()] == [older, newer]


# --- The claim, forced ----------------------------------------------------------------------------


async def test_two_workers_on_one_order_make_one_run(worked, monkeypatch) -> None:
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    gate = Gate(monkeypatch)
    first = asyncio.create_task(worker.tick(app))
    await asyncio.wait_for(gate.reached.wait(), PATIENCE)

    # A second process, with places of its own, runs a whole pass while the first holds its claim.
    places = runs._held
    monkeypatch.setattr(runs, "_held", {})
    other = asyncio.create_task(worker.tick(app))
    try:
        await asyncio.sleep(0.5)
        assert not other.done(), "the second claim waits for the first to commit"
        assert await _runs_of(order_id) == []
        gate.go.set()
        assert await _settled(other) is False, "the second found the order claimed"
    finally:
        gate.go.set()
        server.go.set()
        monkeypatch.setattr(runs, "_held", places)
    assert await _settled(first, PATIENCE) is True
    assert len(gate.runs) == 1, "the second asked for no grant"
    row = _one(await _runs_of(order_id), "runs of the order")
    assert row.id == gate.runs[0] and row.outcome == "answered" and len(_started(order_id)) == 1


async def test_two_processes_cannot_both_spend_the_last_of_the_budget(worked, monkeypatch) -> None:
    # The first run's model holds its reply until the second process's places are put back, so its
    # place is given back where it was taken.
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as browser:
        first_order, second_order = await _order(browser), await _order(browser)
    await _due(first_order, ago=timedelta(hours=2))
    # Room for one more run: the first's row, while it runs, counts as a whole one.
    await _spent(worker.DAILY_TOKENS - 2 * worker.RESERVE + 1, account_id=worked.asker_id)
    gate = Gate(monkeypatch)
    first = asyncio.create_task(worker.tick(app))
    await asyncio.wait_for(gate.reached.wait(), PATIENCE)

    # A second process, with places of its own, whose pass found the other order.
    places, real_due = runs._held, orders.due

    async def the_other(db, now):
        found = await real_due(db, now)  # the first claim is not committed, so the first order is read
        return orders.Due(second_order, found.account_id, found.question)

    monkeypatch.setattr(runs, "_held", {})
    monkeypatch.setattr(orders, "due", the_other)
    other = asyncio.create_task(worker.tick(app))
    try:
        await asyncio.sleep(0.5)
        assert not other.done(), "the second's budget is read after the first's claim and row are committed"
        gate.go.set()
        assert await _settled(other) is False
    finally:
        gate.go.set()
        monkeypatch.setattr(runs, "_held", places)
        monkeypatch.setattr(orders, "due", real_due)
        server.go.set()
    assert await _settled(first, PATIENCE) is True
    assert len(await _runs_of(first_order)) == 1 and await _runs_of(second_order) == []
    assert (await _row(second_order)).last_outcome == orders.BUDGET


async def test_a_hold_keeps_the_first_word_and_never_pauses_a_stopped_order(worked) -> None:
    async with signed_in(worked.asker) as browser:
        stopped, paused = await keep(browser, renewed=True), await keep(browser, renewed=True)
    await _set(stopped, state=orders.STOPPED, state_reason=orders.BY_ADMINISTRATOR, stopped_at=datetime.now(UTC))
    await _set(paused, state=orders.PAUSED, state_reason="generation")
    async with session_for_tenant(HOME) as db:
        for order_id in (stopped, paused):
            as_read = orders.Claim(until=datetime.now(UTC), renewed_at=(await _row(order_id)).renewed_at)
            assert await orders.hold(db, order_id, "membership", as_read) is False
        with pytest.raises(ValueError, match="not a word an order waits under"):
            await orders.hold(db, paused, "setting_off", as_read)
    assert [((row := await _row(order_id)).state, row.state_reason) for order_id in (stopped, paused)] == [
        (orders.STOPPED, orders.BY_ADMINISTRATOR),
        (orders.PAUSED, "generation"),
    ]


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_removal_between_the_claim_and_the_grant_holds_the_order(worked, monkeypatch, caplog, factor) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.run_grant")
    prove, _, removal = FACTORS[factor]
    server = _stands_in(monkeypatch, answers())
    async with client() as proved, signed_in(worked.admin) as admin:
        await prove(proved, worked)
        order_id = await _order(proved)
        gate = Gate(monkeypatch)
        ticking = asyncio.create_task(worker.tick(app))
        await asyncio.wait_for(gate.reached.wait(), PATIENCE)
        await remove(admin, worked, removal)  # commits while the worker holds its claim
        gate.go.set()
        assert await asyncio.wait_for(ticking, PATIENCE) is False
    refused = _one(gate.runs, "grants asked for")
    after = await _row(order_id)
    assert (after.state, after.state_reason, after.claimed_until) == (orders.PAUSED, "session_ended", None)
    assert await _runs_of(order_id) == [] and _started(order_id) == [] and server.bodies == []
    record = _one(_paused(order_id), "pause records")
    assert (record["actor_type"], record["actor_id"], record["tenant_id"], record["target_type"]) == (
        "system",
        None,
        str(HOME),
        "agent_order",
    )
    assert record["metadata"] == {"reason": "session_ended", "author_account_id": worked.asker_id, "run_id": str(refused)}
    logged = [r for r in caplog.records if r.getMessage().startswith("standing order's run not started")]
    assert [(r.reason, r.run_id) for r in logged] == [("session_ended", str(refused))]
    # Held until its author renews it: the next pass asks for nothing.
    await _due(order_id)
    assert await _tick() is False and gate.runs == [refused] and len(_paused(order_id)) == 1


# Each refusal comes about between the claim and the grant: while the claim is held, the order's row
# is locked to every other writer, so what changes there is the time, or a row of another table.
EXPIRY = timedelta(seconds=2)


async def _expired(order_id: uuid.UUID) -> None:
    """The order's expiry, set before the pass to just after it, has passed."""
    ends = (await _row(order_id)).expires_at
    await asyncio.sleep(max(0.0, (ends - datetime.now(UTC)).total_seconds()) + 0.05)


REFUSED_BUT_NOT_HELD = {
    # The order's own row says it has ended, so nothing is written on it.
    "order_ended": (lambda order_id: _set(order_id, expires_at=datetime.now(UTC) + EXPIRY), _expired),
    # It runs once the switch is on again.
    "setting_off": (lambda _: asyncio.sleep(0), lambda _: setting(False)),
}


@pytest.mark.parametrize("word", REFUSED_BUT_NOT_HELD)
async def test_a_refusal_that_is_not_the_author_s_to_put_right_lets_the_claim_go_and_writes_nothing(
    worked, monkeypatch, caplog, word
) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.run_grant")
    before, between = REFUSED_BUT_NOT_HELD[word]
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await before(order_id)
    version = await _written(order_id)
    gate = Gate(monkeypatch)
    ticking = asyncio.create_task(worker.tick(app))
    await asyncio.wait_for(gate.reached.wait(), PATIENCE)
    await asyncio.wait_for(between(order_id), PATIENCE)
    gate.go.set()
    assert await asyncio.wait_for(ticking, PATIENCE) is False
    assert [r.reason for r in caplog.records if r.getMessage().startswith("standing order's run not started")] == [word]
    assert await _written(order_id) == version, "the claim was rolled back and nothing was written"
    after = await _row(order_id)
    assert after.claimed_until is None and _paused(order_id) == [] and await _runs_of(order_id) == []
    if word == "setting_off":
        await setting(True)
        assert await _tick() is True and len(await _runs_of(order_id)) == 1


async def test_a_password_change_holds_the_order_under_its_word_with_one_record(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    asked = _grants(monkeypatch)
    await change(
        update(Account).where(Account.id == worked.asker_id).values(credential_generation=Account.credential_generation + 1)
    )
    assert await _tick() is False and asked == [order_id]
    after = await _row(order_id)
    assert (after.state, after.state_reason, after.claimed_until) == (orders.PAUSED, "generation", None)
    record = _one(_paused(order_id), "pause records")
    assert record["metadata"]["reason"] == "generation" and await _runs_of(order_id) == []


async def test_a_renewal_committed_between_a_refused_grant_and_the_hold_keeps_the_order_active(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
        before = await _row(order_id)
        # Kept under a credential generation the account no longer holds: the grant is refused `generation`.
        await _set(order_id, credential_generation=before.credential_generation + 7)
        asked, renewed, real_hold = _grants(monkeypatch), [], orders.hold

        async def after_a_renewal(db, held_id, reason, claimed):
            await renew(browser, held_id)  # the author's renewal commits after the refusal's rollback
            renewed.append(reason)
            return await real_hold(db, held_id, reason, claimed)

        monkeypatch.setattr(orders, "hold", after_a_renewal)
        assert await _tick() is False
    assert asked == [order_id] and renewed == ["generation"]
    after = await _row(order_id)
    assert (after.state, after.state_reason, after.claimed_until) == (orders.ACTIVE, None, None), "the renewal stands"
    assert after.renewed_at > before.renewed_at and _paused(order_id) == []
    # It is the order its author renewed, and it runs.
    monkeypatch.setattr(orders, "hold", real_hold)
    await _due(order_id)
    assert await _tick() is True and len(await _runs_of(order_id)) == 1


async def test_a_claim_made_after_a_wait_for_the_organization_s_lock_holds_the_whole_claim(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    made, real_claim = [], orders.claim

    async def seen(*args, **kwargs):
        made.append(await real_claim(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(orders, "claim", seen)
    async with session_for_tenant(HOME) as holder:
        await orders._lock(holder)  # as a keep or a renewal holds it
        ticking = asyncio.create_task(worker.tick(app))
        await asyncio.sleep(2)
        assert not ticking.done() and made == [], "the claim waits for the organization's lock"
        let_go = datetime.now(UTC)
        await holder.commit()
    assert await _settled(ticking, PATIENCE) is True
    claimed = _one(made, "claims")
    assert claimed.until >= let_go + timedelta(seconds=worker.claim_seconds()), "the wait took from the claim"
    assert len(await _runs_of(order_id)) == 1


# --- A stop, and the pod's one place --------------------------------------------------------------


async def test_an_administrator_s_stop_while_the_order_runs_is_kept(worked, monkeypatch) -> None:
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    before = await _row(order_id)
    ticking = asyncio.create_task(worker.tick(app))
    await asyncio.wait_for(server.reached.wait(), PATIENCE)
    async with signed_in(worked.admin) as admin:
        stopped = await admin.post(f"{ORDERS}/{order_id}/stop", headers=NAMED_HOME)
        assert stopped.status_code == 200, stopped.text
    server.go.set()
    assert await asyncio.wait_for(ticking, PATIENCE) is True
    row = _one(await _runs_of(order_id), "runs of the order")
    after = await _row(order_id)
    assert row.outcome is not None
    assert (after.state, after.state_reason, after.claimed_until) == (orders.STOPPED, orders.BY_ADMINISTRATOR, None)
    assert after.stopped_at is not None and before.stopped_at is None
    # Nothing of the run is written on it, and the release found no claim of its own.
    assert (after.last_run_id, after.last_outcome, after.next_run_at, after.misses, after.ask_again) == (
        before.last_run_id,
        before.last_outcome,
        before.next_run_at,
        before.misses,
        before.ask_again,
    )
    assert await _tick() is False and len(await _runs_of(order_id)) == 1


async def _delete_order(worked, admin, order_id) -> None:
    async with signed_in(worked.asker) as author:
        assert (await author.delete(f"{ORDERS}/{order_id}", headers=NAMED_HOME)).status_code == 204


async def _stop_order(worked, admin, order_id) -> None:
    assert (await admin.post(f"{ORDERS}/{order_id}/stop", headers=NAMED_HOME)).status_code == 200


async def _disable_author(worked, admin, order_id) -> None:
    assert (await _disable(admin, worked.asker_id)).status_code == 200


async def _orders_off(worked, admin, order_id) -> None:
    await setting(False)


async def _remove_card(worked, admin, order_id) -> None:
    assert (await admin.delete(CARD_ROUTE)).status_code == 204


async def _nothing(worked, admin, order_id) -> None:
    pass


# What happens after an order's run has read its last, how the run then ends and the log line's word.
AFTER_THE_LAST_READ = {
    "nothing": (_nothing, orders.ANSWERED, None),
    "standing orders off": (_orders_off, "access_ended", "setting_off"),
    "the order stopped": (_stop_order, "access_ended", "order_ended"),
    "the order deleted": (_delete_order, "access_ended", "order_ended"),
    "its author disabled": (_disable_author, "access_ended", "order_ended"),
    "the card removed": (_remove_card, "card_changed", None),
}


@pytest.mark.parametrize("what", AFTER_THE_LAST_READ)
async def test_an_order_that_may_not_be_read_for_is_not_sent_to_the_model_either(worked, monkeypatch, caplog, what) -> None:
    """The rule each read is held to is asked before each model call too, so what a run has read is
    not sent on once its order, its author, the switch or the card says no. It is not a miss."""
    act, outcome, reason = AFTER_THE_LAST_READ[what]
    server = _stands_in(monkeypatch, answers())
    read, go, real = asyncio.Event(), asyncio.Event(), ToolBridge.call

    async def call(bridge, *given, **named):
        result = await real(bridge, *given, **named)
        read.set()
        await go.wait()
        return result

    monkeypatch.setattr(ToolBridge, "call", call)
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    ticking = asyncio.create_task(worker.tick(app))
    try:
        await asyncio.wait_for(read.wait(), PATIENCE)
        async with signed_in(worked.admin) as admin:
            await act(worked, admin, order_id)
        go.set()
        assert await _settled(ticking, PATIENCE) is True
    finally:
        go.set()
        await _enabled(worked.asker_id)
    # From the audit trail: a deleted order's run no longer names it on its row.
    ended = _one(_of("agent.run.ended", "order_id", order_id), "end records")
    calls = 2 if what == "nothing" else 1
    assert (ended["outcome"], ended["metadata"]["model_calls"], ended["metadata"]["tool_calls"]) == (outcome, calls, 1)
    assert len(server.bodies) == calls, "what the last read returned was sent on"
    after = await _row(order_id)
    assert after is None or after.misses == 0
    said = [line for line in caplog.records if "ended before its next model call" in line.getMessage()]
    named = [(reason, ended["target_id"], str(order_id))] if reason else []
    assert [(line.reason, line.run_id, line.order_id) for line in said] == named
    assert not any("nothing was read" in line.getMessage() for line in said), "it had read"


# --- An administrator's disable of the author, while a run starts or runs -------------------------


async def test_a_disable_between_the_claim_and_the_grant_ends_the_order_and_its_run_records_nothing(worked, monkeypatch) -> None:
    """The claim holds the order's row until it commits with the run's row, so the disable's stop
    waits for it, then stops the order and clears the claim. What the run then comes to is not
    written on the order, and the order never runs again."""
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    before = await _row(order_id)
    gate = Gate(monkeypatch)
    ticking = asyncio.create_task(worker.tick(app))
    try:
        async with signed_in(worked.admin) as admin:
            await asyncio.wait_for(gate.reached.wait(), PATIENCE)
            disabling = asyncio.create_task(_answer(_disable(admin, worked.asker_id)))
            waited = await _blocked(disabling, "UPDATE agent_orders %")
            gate.go.set()
            disabled = await _settled(disabling, PATIENCE)
            await _settled(ticking, PATIENCE)
    finally:
        gate.go.set()
        await _enabled(worked.asker_id)
    assert waited, "the disable's stop did not wait for the claim on the order's row"
    assert disabled == 200, disabled
    after = await _row(order_id)
    assert (after.state, after.state_reason, after.claimed_until) == (orders.STOPPED, orders.ACCOUNT_DISABLED, None)
    assert (after.last_run_id, after.last_outcome, after.next_run_at, after.misses, after.ask_again) == (
        before.last_run_id,
        before.last_outcome,
        before.next_run_at,
        before.misses,
        before.ask_again,
    )
    assert await _findings_of(order_id) == [] and _paused(order_id) == []
    assert await _tick() is False and len(await _runs_of(order_id)) <= 1


async def test_a_disable_while_the_order_runs_ends_it_and_the_run_records_nothing(worked, monkeypatch) -> None:
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    before = await _row(order_id)
    ticking = asyncio.create_task(worker.tick(app))
    try:
        await asyncio.wait_for(server.reached.wait(), PATIENCE)
        async with signed_in(worked.admin) as admin:
            disabled = await _answer(_disable(admin, worked.asker_id))
        server.go.set()
        await _settled(ticking, PATIENCE)
    finally:
        server.go.set()
        await _enabled(worked.asker_id)
    assert disabled == 200, disabled
    run = _one(await _runs_of(order_id), "runs of the order")
    assert run.outcome is not None and run.outcome != orders.ANSWERED, "its read after the disable was refused"
    after = await _row(order_id)
    assert (after.state, after.state_reason, after.claimed_until) == (orders.STOPPED, orders.ACCOUNT_DISABLED, None)
    assert (after.last_run_id, after.last_outcome, after.next_run_at, after.misses, after.ask_again) == (
        before.last_run_id,
        before.last_outcome,
        before.next_run_at,
        before.misses,
        before.ask_again,
    )
    assert await _findings_of(order_id) == [] and _paused(order_id) == []
    assert await _tick() is False and len(await _runs_of(order_id)) == 1


async def test_a_keep_while_the_worker_starts_the_same_author_s_other_order_waits_for_it_and_both_finish(
    worked, monkeypatch
) -> None:
    """The worker holds the organization's lock while its run's row is written, and that row's
    reference to the author's account waits on any FOR UPDATE of the account's row. The keep takes
    the lock before the row, so it waits for the worker holding nothing the worker needs."""
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        due = await _order(browser)
        async with session_for_tenant(HOME) as db:
            run_id = await answered(db, worked.asker_id)
        gate = Gate(monkeypatch)
        ticking = asyncio.create_task(worker.tick(app))
        keeping = None
        try:
            await asyncio.wait_for(gate.reached.wait(), PATIENCE)
            keeping = asyncio.create_task(_answer(browser.post(ORDERS, json={"runId": str(run_id)}, headers=NAMED_HOME)))
            waited = await _blocked(keeping)
            gate.go.set()
            kept = await _settled(keeping, PATIENCE)
            ticked = await _settled(ticking, PATIENCE)
        finally:
            gate.go.set()
            for task in (keeping, ticking):
                if task is not None and not task.done():
                    task.cancel()
    assert waited, "the keep did not wait for the organization's lock the worker holds"
    assert kept == 201, f"the keep did not finish: {kept}"
    assert ticked is True and len(await _runs_of(due)) == 1, "the worker's start did not finish"


async def test_while_a_person_s_question_holds_the_place_no_order_starts(worked, monkeypatch) -> None:
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
        asked = await _ask(browser)
        assert asked.status_code == 202, asked.text
        await asyncio.wait_for(server.reached.wait(), PATIENCE)
        grants = _grants(monkeypatch)
        version = await _written(order_id)
        assert await _tick() is False
        assert grants == [] and await _runs_of(order_id) == [] and await _written(order_id) == version
        server.go.set()
        await _ended(browser, asked.json()["id"], within=PATIENCE)


async def test_while_an_order_runs_everyone_is_told_the_agent_is_busy_and_only_its_author_reads_or_stops_it(
    worked, monkeypatch
) -> None:
    server = _stands_in(monkeypatch, held())
    async with signed_in(worked.asker) as author, signed_in(worked.viewer) as viewer, signed_in(worked.admin) as admin:
        order_id = await _order(author)
        ticking = asyncio.create_task(worker.tick(app))
        await asyncio.wait_for(server.reached.wait(), PATIENCE)
        row = _one(await _runs_of(order_id), "runs of the order")
        for browser in (author, viewer, admin):
            refused = await _ask(browser)
            assert (refused.status_code, refused.json()) == (429, {"detail": routes.OTHER_RUN, "reason": "other_run"})
        # Another person and an administrator get the one 404, whether they read it or stop it.
        for browser in (viewer, admin):
            for method, path in (("GET", f"/api/agent/runs/{row.id}"), ("POST", f"/api/agent/runs/{row.id}/stop")):
                got = await browser.request(method, path, headers=NAMED_HOME)
                assert (got.status_code, got.content) == (404, ABSENT_BYTES), (method, got.text)
        shown = await author.get(f"/api/agent/runs/{row.id}", headers=NAMED_HOME)
        assert shown.status_code == 200 and shown.json()["status"] == "running"
        stopped = await author.post(f"/api/agent/runs/{row.id}/stop", headers=NAMED_HOME)
        assert stopped.status_code == 200 and stopped.json()["outcome"] == runs.STOPPED, stopped.text
    assert await asyncio.wait_for(ticking, PATIENCE) is True
    after = await _row(order_id)
    # Its author's stop is not a miss, and the order waits its 24 hours.
    assert (after.last_run_id, after.last_outcome, after.misses, after.ask_again, after.claimed_until) == (
        row.id,
        runs.STOPPED,
        0,
        False,
        None,
    )
    assert after.next_run_at > datetime.now(UTC) + timedelta(hours=23)


# --- The budget -----------------------------------------------------------------------------------


async def test_the_budget_counts_the_order_runs_of_the_last_day_and_a_run_whose_use_is_unknown_as_a_whole_one(
    worked, elsewhere
) -> None:
    asker = worked.asker_id

    async def spent() -> int:
        async with session_for_tenant(HOME) as db:
            return await runs.order_tokens(db, datetime.now(UTC) - orders.INTERVAL)

    assert await spent() == 0
    await _spent(1_000, account_id=asker)
    assert await spent() == 1_000
    await _spent(5_000, account_id=asker, order_id=None)  # a person's question
    await _spent(7_000, account_id=asker, ago=timedelta(hours=25))  # more than a day ago
    await _spent(9_000, account_id=asker, tenant_id=elsewhere)  # another organization's
    assert await spent() == 1_000
    await _spent(3, account_id=asker, outcome=None)  # still running, or left so
    await _spent(4, account_id=asker, outcome=runs.INTERRUPTED, provider="")  # settled, with nothing of what it did
    assert await spent() == 1_000 + 2 * runs.MAX_INPUT_TOKENS
    await _spent(300, account_id=asker, outcome=runs.INTERRUPTED)  # interrupted by its own process, which kept its counts
    assert await spent() == 1_300 + 2 * runs.MAX_INPUT_TOKENS


@pytest.mark.parametrize(("used", "ran"), [(900_001, False), (900_000, True)])
async def test_an_order_runs_only_while_a_whole_run_is_left_of_the_day_s_budget(worked, monkeypatch, used, ran) -> None:
    server = _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await _spent(used, account_id=worked.asker_id)
    before = await _row(order_id)
    assert await _tick() is ran
    after = await _row(order_id)
    if ran:
        assert len(await _runs_of(order_id)) == 1
        return
    assert await _runs_of(order_id) == [] and server.bodies == [] and _started(order_id) == []
    # Not a miss, not a run, and still due: only the word.
    assert (after.last_outcome, after.misses, after.next_run_at, after.claimed_until, after.last_run_id) == (
        orders.BUDGET,
        before.misses,
        before.next_run_at,
        None,
        before.last_run_id,
    )
    version = await _written(order_id)
    assert await _tick() is False
    assert await _written(order_id) == version, "the word is written only when it changes"


async def test_an_organization_out_of_budget_does_not_hold_up_the_next(worked, elsewhere, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        here = await _order(browser)
        await switch(browser, elsewhere)
        there = await _order(browser, elsewhere)
    await _spent(950_000, account_id=worked.asker_id)
    tenants = sorted(await operational_tenant_ids(), key=str)
    worker._last = tenants[tenants.index(HOME) - 1]  # home's turn comes first
    assert await _tick() is True
    assert (await _row(here)).last_outcome == orders.BUDGET and await _runs_of(here) == []
    assert len(await _runs_of(there, elsewhere)) == 1 and worker._last == elsewhere


async def test_the_budget_s_word_is_never_written_on_an_order_stopped_after_it_was_found_due(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    before = await _row(order_id)
    await _spent(950_000, account_id=worked.asker_id)
    real_claim = orders.claim

    async def stopped_first(db, claimed_id, **kwargs):
        await _set(claimed_id, state=orders.STOPPED, state_reason=orders.BY_ADMINISTRATOR, stopped_at=datetime.now(UTC))
        return await real_claim(db, claimed_id, **kwargs)

    monkeypatch.setattr(orders, "claim", stopped_first)
    assert await _tick() is False
    after = await _row(order_id)
    assert (after.state, after.last_outcome) == (orders.STOPPED, before.last_outcome) and before.last_outcome != orders.BUDGET


async def test_an_organization_whose_turn_fails_holds_up_no_other_in_this_pass_or_the_next(
    worked, elsewhere, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.ERROR, logger=worker.logger.name)
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        here = await _order(browser)
        await switch(browser, elsewhere)
        there = await _order(browser, elsewhere)
    real_card = routes._card

    async def unreadable_at_home(db):
        if bound_tenant_id(db) == HOME:
            raise HTTPException(status_code=503, detail="The AI card's stored key cannot be read.")
        return await real_card(db)

    monkeypatch.setattr(routes, "_card", unreadable_at_home)
    tenants = sorted(await operational_tenant_ids(), key=str)
    for _ in range(2):
        worker._last = tenants[tenants.index(HOME) - 1]  # home's turn comes first
        await _due(there, elsewhere)
        try:
            ran = await _tick()
        except HTTPException:
            pytest.fail("one organization's fault ended the pass")
        assert ran is True and worker._last == elsewhere
    assert len(await _runs_of(there, elsewhere)) == 2
    assert await _runs_of(here) == [] and (await _row(here)).claimed_until is None
    failed = [r for r in caplog.records if r.getMessage().startswith("a standing order's turn failed in this organization")]
    assert [(r.tenant_id, "HTTPException at test_agent_worker_db.py:" in r.getMessage()) for r in failed] == [(str(HOME), True)]


# --- When the process stops, or is killed ---------------------------------------------------------


async def test_an_order_interrupted_by_a_stop_of_the_process_is_owed_one_run_and_a_second_interruption_waits(
    worked, monkeypatch
) -> None:
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    for again in (False, True):
        server = _stands_in(monkeypatch, held())
        before = await _row(order_id)
        ticking = asyncio.create_task(worker.tick(app))
        await asyncio.wait_for(server.reached.wait(), PATIENCE)
        claimed = datetime.now(UTC)
        await worker.stop(ticking)
        assert ticking.cancelled()
        last = (await _runs_of(order_id))[-1]
        after = await _row(order_id)
        assert last.outcome == runs.INTERRUPTED and runs._held == {} and run_grant._live == {}
        assert (after.last_run_id, after.last_outcome, after.misses, after.claimed_until) == (last.id, runs.INTERRUPTED, 0, None)
        if not again:
            assert after.ask_again is True and after.next_run_at == before.next_run_at, "still due, once"
        else:
            assert after.ask_again is False and after.next_run_at > claimed + timedelta(hours=23)
    # Owed once and run to its end, the order waits its 24 hours and owes nothing.
    await _set(order_id, ask_again=True, next_run_at=datetime.now(UTC) - timedelta(minutes=1))
    _stands_in(monkeypatch, answers())
    assert await _tick() is True
    after = await _row(order_id)
    assert after.ask_again is False and after.next_run_at > datetime.now(UTC) + timedelta(hours=23)
    assert len(await _runs_of(order_id)) == 3


async def test_a_run_left_by_a_killed_process_is_settled_counted_and_its_order_runs_again(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    # What a killed process leaves: its row still running, minutes old, and a claim that has run out.
    left = await _spent(0, account_id=worked.asker_id, order_id=order_id, outcome=None, provider="", ago=timedelta(minutes=4))
    await _set(order_id, claimed_until=datetime.now(UTC) - timedelta(seconds=1))
    assert await _tick() is True
    both = await _runs_of(order_id)
    assert len(both) == 2, f"the left row and one new run, where there are {len(both)}"
    first, second_run = both
    assert (first.id, first.outcome, second_run.outcome) == (left, runs.INTERRUPTED, "answered")
    ended = _one(_of("agent.run.ended", "target_id", left), "end records")
    assert (ended["actor_type"], ended["outcome"]) == ("system", runs.INTERRUPTED)
    assert ended["metadata"] == {
        "model_calls": 0,
        "tool_calls": 0,
        "order_id": str(order_id),
        "author_account_id": worked.asker_id,
        "author": worked.asker_id,  # the process that knew the email is gone
    }
    async with session_for_tenant(HOME) as db:
        assert await runs.order_tokens(db, datetime.now(UTC) - orders.INTERVAL) == runs.MAX_INPUT_TOKENS + second_run.input_tokens


async def test_an_order_due_for_days_runs_once_and_next_a_day_after_that_run(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await _due(order_id, ago=timedelta(days=3))
    began = datetime.now(UTC)
    assert await _tick() is True
    assert await _tick() is False
    after = await _row(order_id)
    assert len(await _runs_of(order_id)) == 1 and after.ask_again is False
    assert began + orders.INTERVAL <= after.next_run_at <= datetime.now(UTC) + orders.INTERVAL


# --- What a run writes ----------------------------------------------------------------------------


async def test_the_third_miss_in_a_row_pauses_the_order_and_only_that_writes_its_record(worked, monkeypatch) -> None:
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await _set(order_id, misses=1)
    # A stop that is the model server's own is not a miss, and writes nothing.
    _stands_in(monkeypatch, Server(says("unused"), status=500))
    assert await _tick() is True
    assert ((await _row(order_id)).misses, _paused(order_id)) == (1, [])
    for misses, state in ((2, orders.ACTIVE), (3, orders.PAUSED)):
        await _due(order_id)
        _stands_in(monkeypatch, missing())
        assert await _tick() is True
        after = await _row(order_id)
        assert (after.misses, after.state) == (misses, state), after.last_outcome
    last = (await _runs_of(order_id))[-1]
    assert (after.state_reason, after.last_outcome) == (orders.NO_CHECKED_ANSWER, "answer_refused")
    record = _one(_paused(order_id), "pause records")
    assert (record["actor_type"], record["actor_id"], record["target_type"]) == ("system", None, "agent_order")
    assert record["metadata"] == {
        "reason": orders.NO_CHECKED_ANSWER,
        "author_account_id": worked.asker_id,
        "run_id": str(last.id),
    }
    await _due(order_id)
    assert await _tick() is False and len(_paused(order_id)) == 1, "paused, it does not run, and writes nothing more"


async def test_an_order_s_run_is_recorded_under_the_system_names_its_order_and_its_author_and_never_its_question(
    worked, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await _set(order_id, question=f"Which provider is {CONNECTION}? {MARK}")
    recorded = []
    real = findings.record

    async def watched(db, order, run_id):
        recorded.append((order, run_id))
        return await real(db, order, run_id)

    monkeypatch.setattr(findings, "record", watched)
    assert await _tick() is True
    row = _one(await _runs_of(order_id), "runs of the order")
    assert row.question.endswith(MARK) and row.account_id == worked.asker_id and recorded == [(order_id, row.id)]
    start = _one(_of("agent.run.started", "target_id", row.id), "start records")
    end = _one(_of("agent.run.ended", "target_id", row.id), "end records")
    for record in (start, end):
        assert (record["actor_type"], record["actor_id"], record["tenant_id"]) == ("system", None, str(HOME))
        named = {key: record["metadata"][key] for key in ("order_id", "author_account_id", "author")}
        assert named == {"order_id": str(order_id), "author_account_id": worked.asker_id, "author": worked.asker}
    assert (end["outcome"], end["metadata"]["model_calls"], end["metadata"]["tool_calls"]) == (
        row.outcome,
        row.model_calls,
        row.tool_calls,
    )
    assert MARK not in audit_path_for(str(HOME)).read_text() and MARK not in caplog.text


async def test_a_finding_the_worker_records_sends_nothing_anywhere(worked, monkeypatch) -> None:
    since = datetime.now(UTC)
    async with session_for_tenant(HOME) as db:
        destination = Destination(
            name="order worker test", type="generic_webhook", url="https://siem.example/events", enabled=True
        )
        db.add(destination)
        await db.commit()
        destination_id = destination.id
    try:
        _stands_in(monkeypatch, answers())
        async with signed_in(worked.asker) as browser:
            order_id = await _order(browser)
        assert await _tick() is True
        row = _one(await _runs_of(order_id), "runs of the order")
        async with session_for_tenant(HOME) as db:
            kept = (await db.scalars(select(AgentFinding).where(AgentFinding.order_id == order_id))).all()
        assert [finding.run_id for finding in kept] == [row.id], "the run wrote a finding"

        async def nothing_new() -> None:
            async with session_for_tenant(HOME) as db:
                await outbox.fan_out_pending(db)  # what would put an event in the destination's queue
                await db.commit()
                events = await db.scalar(select(func.count()).select_from(EventOutbox).where(EventOutbox.created_at >= since))
                queued = select(func.count()).select_from(OutboxDelivery).join(EventOutbox)
                queued = await db.scalar(
                    queued.where(OutboxDelivery.destination_id == destination_id, EventOutbox.created_at >= since)
                )
            assert (events, queued) == (0, 0)

        await nothing_new()
        # Again: the record asked for once more writes nothing, and the next pass runs nothing.
        async with session_for_tenant(HOME) as db:
            assert await findings.record(db, order_id, row.id) is None
        assert await _tick() is False
        await nothing_new()
    finally:
        async with session_for_tenant(HOME) as db:
            await db.execute(delete(OutboxDelivery).where(OutboxDelivery.destination_id == destination_id))
            await db.execute(delete(Destination).where(Destination.id == destination_id))
            await db.commit()


# --- Thirty days on -------------------------------------------------------------------------------


async def test_stopped_and_expired_orders_go_thirty_days_on_with_their_findings_and_nothing_else_does(worked, elsewhere) -> None:
    now, days = datetime.now(UTC), lambda n: datetime.now(UTC) - timedelta(days=n)
    made: dict[str, uuid.UUID] = {}
    async with signed_in(worked.asker) as browser:
        for name, values in (
            ("stopped 31 days ago", {"state": orders.STOPPED, "state_reason": orders.BY_ADMINISTRATOR, "stopped_at": days(31)}),
            ("expired 31 days ago", {"expires_at": days(31)}),
            ("stopped 29 days ago", {"state": orders.STOPPED, "state_reason": orders.BY_ADMINISTRATOR, "stopped_at": days(29)}),
            ("expired 29 days ago", {"expires_at": days(29)}),
            ("stopped before its time was kept", {"state": orders.STOPPED, "stopped_at": None, "expires_at": days(31)}),
        ):
            made[name] = await keep(browser, renewed=True)
            await _set(made[name], **values)
        made["renewed"] = await keep(browser, renewed=True)
        await switch(browser, elsewhere)
        far = await keep(browser, renewed=True)
        await _set(far, elsewhere, state=orders.STOPPED, stopped_at=days(31))
    async with session_for_tenant(HOME) as db:
        for order_id in made.values():
            db.add(AgentFinding(order_id=order_id, run_id=uuid.uuid4(), account_id=worked.asker_id, kind="changed", changes=[],
                                permissions=[], provider="openai_compatible", model="m", tools=[], created_at=now))  # fmt: skip
        await db.commit()
        assert await orders.purge(db) == 3
    gone = {"stopped 31 days ago", "expired 31 days ago", "stopped before its time was kept"}
    for name, order_id in made.items():
        assert ((await _row(order_id)) is None) == (name in gone), name
    async with session_for_tenant(HOME) as db:
        left = set((await db.scalars(select(AgentFinding.order_id))).all())
    assert left == {order_id for name, order_id in made.items() if name not in gone}
    assert await _row(far, elsewhere) is not None, "another organization's are its own night's"
    await main._purge_agent_orders(elsewhere)
    assert await _row(far, elsewhere) is None


async def test_a_failing_order_cleanup_keeps_no_other_purge_from_running(worked, monkeypatch, caplog) -> None:
    caplog.set_level(logging.ERROR, logger="app.main")
    tenants = await operational_tenant_ids()
    ran: dict[str, int] = {}

    def counted(name: str):
        async def step(*_: Any) -> int:
            ran[name] = ran.get(name, 0) + 1
            return 0

        return step

    async def failing(_db) -> int:
        raise RuntimeError("the order purge failed")

    monkeypatch.setattr(orders, "purge", failing)
    for name in ("_forget_closed_cases", "_purge_change_log", "_tidy_agent_runs", "purge_runs", "purge_closed_alerts"):
        monkeypatch.setattr(main, name, counted(name))
    try:
        await main.run_cleanup()
    except RuntimeError:
        pytest.fail("the order purge's failure stopped the night's cleanup")
    assert ran == dict.fromkeys(
        ("_forget_closed_cases", "_purge_change_log", "_tidy_agent_runs", "purge_runs", "purge_closed_alerts"), len(tenants)
    )
    failed = [record for record in caplog.records if record.getMessage().startswith("standing order cleanup failed")]
    assert len(failed) == len(tenants)


async def test_the_nightly_cleanup_deletes_a_stopped_order_thirty_days_on(worked) -> None:
    async with signed_in(worked.asker) as browser:
        order_id = await keep(browser, renewed=True)
    await _set(
        order_id, state=orders.STOPPED, state_reason=orders.BY_ADMINISTRATOR, stopped_at=datetime.now(UTC) - timedelta(days=31)
    )
    await main.run_cleanup()
    assert await _row(order_id) is None


async def test_the_order_column_and_the_stop_time_are_on_the_tables_the_migration_made(worked) -> None:
    async with session_for_tenant(HOME) as db:
        columns = {
            (table, column)
            for table, column in (
                await db.execute(
                    text(
                        "SELECT table_name, column_name FROM information_schema.columns "
                        "WHERE table_name IN ('agent_runs', 'agent_orders') AND column_name IN ('order_id', 'stopped_at')"
                    )
                )
            ).all()
        }
        indexed = await db.scalar(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_agent_runs_tenant_order_started'"))
    assert columns == {("agent_runs", "order_id"), ("agent_orders", "stopped_at")}
    assert "WHERE (order_id IS NOT NULL)" in indexed


async def test_a_person_s_question_has_no_order_and_its_end_record_is_still_its_person_s(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        asked = await _ask(browser)
        assert asked.status_code == 202, asked.text
        await _ended(browser, asked.json()["id"], within=PATIENCE)
    async with session_for_tenant(HOME) as db:
        row = await db.get(AgentRun, uuid.UUID(asked.json()["id"]))
    assert row.order_id is None
    end = _one(_of("agent.run.ended", "target_id", row.id), "end records")
    assert (end["actor_type"], end["actor_id"]) == ("account", worked.asker_id)
    assert not {"order_id", "author_account_id", "author"} & set(end["metadata"])


def _unused() -> tuple:
    """Names imported for a fixture's sake only."""
    return (Provider, sign_in)
