# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""An administrator's disable of an account ends every standing order it holds (#1169, ruled
2026-12-22), on Postgres with row-level security on.

The disable goes through Accounts, as an administrator's does. Its orders stop in the disable's own
transaction, in every organization, under their own word, so an account enabled again before the
orders' next run still finds them stopped. A keep in flight happens wholly before the disable or
wholly after it. The worker's side of it, a disable while an order's run starts or runs, is in
`tests/agent/test_agent_worker_db.py`. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import orders
from app.core import audit as audit_module
from app.core.database import session_for_tenant, unscoped_session
from app.core.tenant_jobs import operational_tenant_ids
from app.main import app
from app.models.schema import Account, AccountTenant, AgentFinding, AgentOrder, Tenant, UserSession
from tests.agent.test_agent_orders_db import answered
from tests.agent.test_agent_route_db import HOME as NAMED_HOME
from tests.agent.test_agent_route_db import _stands_in, ready, signed_in  # noqa: F401
from tests.agent.test_agent_worker_db import (  # noqa: F401
    HOME,
    ORDERS,
    PATIENCE,
    _answer,
    _blocked,
    _disable,
    _enabled,
    _grants,
    _of,
    _one,
    _order,
    _row,
    _set,
    _settled,
    _tick,
    answers,
    elsewhere,
    worked,
)
from tests.test_run_grant_db import ORIGIN, change, people, second, sign_in  # noqa: F401
from tests.test_run_grant_order_db import keep, switch

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

STOPPED_BY_IT = (orders.STOPPED, orders.ACCOUNT_DISABLED)


def _stops(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> list[dict]:
    return _of("agent.order.stopped", "target_id", order_id, tenant_id)


async def _theirs(account_id: str, tenant_id: uuid.UUID = HOME) -> list[AgentOrder]:
    async with session_for_tenant(tenant_id) as db:
        return list((await db.scalars(select(AgentOrder).where(AgentOrder.account_id == account_id))).all())


async def _bound(db) -> str:
    return await db.scalar(text("SELECT current_setting('looninspect.tenant_id')"))


# --- Every order, in every organization ---------------------------------------------------------


@pytest.mark.parametrize("membership", ["held", "removed"])
async def test_a_disable_stops_every_order_the_account_holds_in_every_organization_with_one_record_each(
    worked, elsewhere, membership
) -> None:
    """Active, paused, and in another organization, where the person is a member or was one: each is
    stopped under the disable's word, and each organization's trail has its own order's record.
    Another person's order, and one an administrator stopped already, are as they were."""
    earlier = datetime.now(UTC) - timedelta(days=2)
    async with signed_in(worked.asker) as browser, signed_in(worked.admin) as admin:
        active = await keep(browser, renewed=True)
        paused = await keep(browser, renewed=True)
        await _set(paused, state=orders.PAUSED, state_reason=orders.NO_CHECKED_ANSWER)
        already = await keep(browser, renewed=True)
        await _set(already, state=orders.STOPPED, state_reason=orders.BY_ADMINISTRATOR, stopped_at=earlier)
        await switch(browser, elsewhere)
        there = await keep(browser, renewed=True)
        anothers = await keep(admin, renewed=True)
        member = (AccountTenant.account_id == worked.asker_id, AccountTenant.tenant_id == elsewhere)
        if membership == "removed":  # the order stays, held under `membership`, and no row names the place
            await change(delete(AccountTenant).where(*member))
        try:
            before = datetime.now(UTC)
            assert (await _disable(admin, worked.asker_id)).status_code == 200
            after = datetime.now(UTC)
        finally:
            await _enabled(worked.asker_id)
            if membership == "removed":
                await change(
                    AccountTenant.__table__.insert().values(account_id=worked.asker_id, tenant_id=elsewhere, roles=["admin"])
                )

    ended = {active: HOME, paused: HOME, there: elsewhere}
    for order_id, tenant_id in ended.items():
        row = await _row(order_id, tenant_id)
        assert (row.state, row.state_reason, row.claimed_until) == (*STOPPED_BY_IT, None), (order_id, tenant_id)
        assert before <= row.stopped_at <= after
        record = _one(_stops(order_id, tenant_id), "stop records in the order's own organization")
        assert (record["actor_type"], record["actor_id"], record["tenant_id"], record["target_type"]) == (
            "system",
            None,
            str(tenant_id),
            "agent_order",
        )
        assert record["metadata"] == {"reason": orders.ACCOUNT_DISABLED, "author_account_id": worked.asker_id}
    assert _stops(there, HOME) == [], "an organization's trail names only its own orders"
    # The administrator's address and browser stay in the organization they acted in, as on the
    # disable's own record; a record in another organization carries neither, and the same request id.
    home, away = _one(_stops(active), "stop records"), _one(_stops(there, elsewhere), "stop records")
    disabled = [r for r in _of("account.disabled", "target_id", worked.asker_id) if r["request_id"] == home["request_id"]]
    client = (_one(disabled, "disable records")["ip"], disabled[0]["user_agent"])
    assert all(client) and (home["ip"], home["user_agent"]) == client, (home, client)
    assert (away["ip"], away["user_agent"], away["request_id"]) == (None, None, home["request_id"]), away
    untouched = await _row(already)
    assert (untouched.state, untouched.state_reason, untouched.stopped_at) == (orders.STOPPED, orders.BY_ADMINISTRATOR, earlier)
    assert _stops(already) == [] and _stops(anothers) == []
    assert (await _row(anothers)).state == orders.ACTIVE


async def test_the_walk_binds_each_organization_and_leaves_the_caller_bound_as_it_was(worked, elsewhere) -> None:
    async with signed_in(worked.asker) as browser:
        here = await keep(browser, renewed=True)
        await switch(browser, elsewhere)
        there = await keep(browser, renewed=True)
    async with session_for_tenant(HOME) as db:
        ended = await orders.end_for_account(db, worked.asker_id)
        assert await _bound(db) == str(HOME), "the walk left the caller bound to another organization"
        # And the caller's own organization is the one its next statement reads.
        assert await db.scalar(select(AgentOrder.state).where(AgentOrder.id == here)) == orders.STOPPED
        await db.rollback()
    assert sorted(ended) == sorted([(HOME, here), (elsewhere, there)])
    assert (await _row(here)).state == (await _row(there, elsewhere)).state == orders.ACTIVE, (
        "nothing is written until the caller commits"
    )


# --- Enabled again before the next run ----------------------------------------------------------


async def test_an_account_enabled_again_before_the_next_run_finds_its_orders_stopped_and_unrenewable(worked, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)  # due now
    try:
        async with signed_in(worked.admin) as admin:
            assert (await _disable(admin, worked.asker_id)).status_code == 200
            assert (await _disable(admin, worked.asker_id, "active")).status_code == 200
    finally:
        await _enabled(worked.asker_id)
    asked = _grants(monkeypatch)
    assert await _tick() is False and asked == [], "the next pass found a stopped order due"
    assert ((row := await _row(order_id)).state, row.state_reason) == STOPPED_BY_IT
    async with signed_in(worked.asker) as again:
        renewed = await again.post(f"{ORDERS}/{order_id}/renew", headers=NAMED_HOME)
    assert (renewed.status_code, renewed.json()["reason"], renewed.json()["detail"]) == (
        409,
        "stopped",
        orders.REFUSALS["stopped"],
    )
    assert ((row := await _row(order_id)).state, row.state_reason) == STOPPED_BY_IT


async def test_an_order_a_disable_ended_goes_thirty_days_after_the_disable_with_its_findings(worked) -> None:
    async with signed_in(worked.asker) as browser:
        order_id = await keep(browser, renewed=True)
    async with session_for_tenant(HOME) as db:
        made = {"kind": "changed", "changes": [], "permissions": [], "provider": "openai_compatible", "model": "m", "tools": []}
        db.add(
            AgentFinding(order_id=order_id, run_id=uuid.uuid4(), account_id=worked.asker_id, created_at=datetime.now(UTC), **made)
        )
        await db.commit()
    try:
        async with signed_in(worked.admin) as admin:
            assert (await _disable(admin, worked.asker_id)).status_code == 200
    finally:
        await _enabled(worked.asker_id)

    async def purged() -> bool:
        async with session_for_tenant(HOME) as db:
            await orders.purge(db)
        return await _row(order_id) is None

    await _set(order_id, stopped_at=AgentOrder.stopped_at - timedelta(days=29))
    assert not await purged(), "deleted before thirty days from the disable"
    await _set(order_id, stopped_at=AgentOrder.stopped_at - timedelta(days=2))
    assert await purged(), "not deleted thirty days after the disable"
    async with session_for_tenant(HOME) as db:
        assert await db.scalar(select(func.count()).select_from(AgentFinding).where(AgentFinding.order_id == order_id)) == 0


# --- A failure stops nothing --------------------------------------------------------------------


def _failing_in(tenant_id: uuid.UUID):
    """`orders._end_here` that fails in one organization, after its own write there."""
    real = orders._end_here

    async def ending(db, account_id, now):
        stopped = await real(db, account_id, now)
        if await _bound(db) == str(tenant_id):
            raise RuntimeError("planted: the walk failed here")
        return stopped

    return ending


async def test_a_walk_that_fails_in_one_organization_leaves_the_account_active_and_every_order_as_it_was(
    worked, elsewhere, monkeypatch
) -> None:
    async with signed_in(worked.asker) as browser:
        here = await keep(browser, renewed=True)
        await switch(browser, elsewhere)
        there = await keep(browser, renewed=True)
    # The organization walked second fails, so the first's stop was written and is undone with the rest.
    monkeypatch.setattr(orders, "_end_here", _failing_in(max(HOME, elsewhere)))
    raw = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url=ORIGIN)
    async with raw as admin:
        await sign_in(admin, worked.admin)
        refused = await _disable(admin, worked.asker_id)
    assert refused.status_code == 500
    for named in (here, there, HOME, elsewhere, worked.asker_id):
        assert str(named) not in refused.text, f"the answer names {named}"
    async with session_for_tenant(HOME) as db:
        account = await db.scalar(select(Account).where(Account.id == worked.asker_id).execution_options(populate_existing=True))
        live = await db.scalar(
            select(func.count())
            .select_from(UserSession)
            .where(UserSession.account_id == worked.asker_id, UserSession.revoked_at.is_(None))
        )
    assert account.status == "active" and live > 0, "the disable stood without its orders' stop"
    assert (await _row(here)).state == (await _row(there, elsewhere)).state == orders.ACTIVE
    assert _stops(here) == [] and _stops(there, elsewhere) == []

    # Called directly, the failure leaves the caller bound to its own organization.
    monkeypatch.setattr(orders, "_end_here", _failing_in(elsewhere))
    async with session_for_tenant(HOME) as db:
        with pytest.raises(RuntimeError, match="planted"):
            await orders.end_for_account(db, worked.asker_id)
        assert await _bound(db) == str(HOME), "the failure left the caller bound to the organization it failed in"
        await db.rollback()


# --- A keep in flight ---------------------------------------------------------------------------


async def test_a_keep_holding_the_account_row_when_the_disable_comes_is_stopped_by_it(worked, monkeypatch) -> None:
    """The keep has taken the account's row and not written yet; the disable waits for it, then its
    walk finds the order the keep made."""
    async with session_for_tenant(HOME) as db:
        run_id = await answered(db, worked.asker_id)
    real, inside, go = orders.keep, asyncio.Event(), asyncio.Event()

    async def held(*args):
        inside.set()
        await go.wait()
        return await real(*args)

    monkeypatch.setattr(orders, "keep", held)
    keeping = disabling = None
    try:
        async with signed_in(worked.asker) as browser, signed_in(worked.admin) as admin:
            keeping = asyncio.create_task(browser.post(ORDERS, json={"runId": str(run_id)}, headers=NAMED_HOME))
            await asyncio.wait_for(inside.wait(), PATIENCE)
            disabling = asyncio.create_task(_answer(_disable(admin, worked.asker_id)))
            waited = await _blocked(disabling, "UPDATE accounts %")
            go.set()
            kept, disabled = await _settled(keeping, PATIENCE), await _settled(disabling, PATIENCE)
    finally:
        go.set()
        for task in (keeping, disabling):
            if task is not None and not task.done():
                task.cancel()
        await _enabled(worked.asker_id)
    assert waited, "the disable did not wait for the keep's hold on the account's row"
    assert (kept.status_code, disabled) == (201, 200), kept.text
    order_id = uuid.UUID(kept.json()["id"])
    assert ((row := await _row(order_id)).state, row.state_reason) == STOPPED_BY_IT
    _one(_stops(order_id), "stop records")


async def test_a_keep_that_comes_while_the_disable_is_being_written_waits_and_is_refused(worked, monkeypatch) -> None:
    """The disable has walked every organization and not committed; a keep that signed in before
    it waits on the account's row, then finds the account disabled, and writes nothing."""
    async with session_for_tenant(HOME) as db:
        run_id = await answered(db, worked.asker_id)
    real, inside, go = orders.end_for_account, asyncio.Event(), asyncio.Event()

    async def held(*args):
        ended = await real(*args)
        inside.set()
        await go.wait()
        return ended

    monkeypatch.setattr(orders, "end_for_account", held)
    keeping = disabling = None
    try:
        async with signed_in(worked.asker) as browser, signed_in(worked.admin) as admin:
            disabling = asyncio.create_task(_answer(_disable(admin, worked.asker_id)))
            await asyncio.wait_for(inside.wait(), PATIENCE)
            keeping = asyncio.create_task(_answer(browser.post(ORDERS, json={"runId": str(run_id)}, headers=NAMED_HOME)))
            waited = await _blocked(keeping, "SELECT accounts.%", "%FOR UPDATE%")
            go.set()
            disabled, kept = await _settled(disabling, PATIENCE), await _settled(keeping, PATIENCE)
    finally:
        go.set()
        for task in (keeping, disabling):
            if task is not None and not task.done():
                task.cancel()
        await _enabled(worked.asker_id)
    assert waited, "the keep did not wait on the account's row the disable holds"
    assert (disabled, kept) == (200, 401)
    assert await _theirs(worked.asker_id) == [], "a keep the disable overtook wrote an order"


async def test_a_renewal_that_comes_while_the_disable_is_being_written_waits_and_is_refused(worked, monkeypatch) -> None:
    """The disable has stopped the order and not committed; a renewal that signed in before it waits
    on the order's row, then finds the order stopped. The order stays stopped under the disable's
    word, and no renewal is recorded."""
    async with signed_in(worked.asker) as browser:
        order_id = await keep(browser, renewed=True)
    renewals = len(_of("agent.order.renewed", "target_id", order_id))
    real, inside, go = orders.end_for_account, asyncio.Event(), asyncio.Event()

    async def held(*args):
        ended = await real(*args)
        inside.set()
        await go.wait()
        return ended

    monkeypatch.setattr(orders, "end_for_account", held)
    renewing = disabling = None
    try:
        async with signed_in(worked.asker) as browser, signed_in(worked.admin) as admin:
            disabling = asyncio.create_task(_answer(_disable(admin, worked.asker_id)))
            await asyncio.wait_for(inside.wait(), PATIENCE)
            renewing = asyncio.create_task(_answer(browser.post(f"{ORDERS}/{order_id}/renew", headers=NAMED_HOME)))
            waited = await _blocked(renewing, "UPDATE agent_orders %")
            go.set()
            disabled, renewed = await _settled(disabling, PATIENCE), await _settled(renewing, PATIENCE)
    finally:
        go.set()
        for task in (renewing, disabling):
            if task is not None and not task.done():
                task.cancel()
        await _enabled(worked.asker_id)
    assert waited, "the renewal did not wait on the order's row the disable holds"
    assert (disabled, renewed) == (200, 409)
    row = await _row(order_id)
    assert (row.state, row.state_reason) == STOPPED_BY_IT
    assert len(_of("agent.order.renewed", "target_id", order_id)) == renewals, "a refused renewal was recorded"


async def test_the_walk_reaches_an_organization_no_scheduled_job_visits(worked, elsewhere) -> None:
    """The jobs walk the operational organizations alone. The disable walks every one: an order in an
    organization of another kind is stopped and recorded there too."""
    async with signed_in(worked.asker) as browser:
        await switch(browser, elsewhere)
        there = await keep(browser, renewed=True)
    async with unscoped_session() as unscoped:
        await unscoped.execute(update(Tenant).where(Tenant.id == elsewhere).values(kind="root"))
        await unscoped.commit()
    assert elsewhere not in await operational_tenant_ids()
    try:
        async with signed_in(worked.admin) as admin:
            assert (await _disable(admin, worked.asker_id)).status_code == 200
    finally:
        await _enabled(worked.asker_id)
    row = await _row(there, elsewhere)
    assert (row.state, row.state_reason) == STOPPED_BY_IT
    _one(_stops(there, elsewhere), "stop records in an organization no job visits")


class _Full:
    """An audit trail whose disk is full."""

    def info(self, *_args, **_kwargs) -> None:
        raise OSError("No space left on device")


async def test_a_stop_record_that_cannot_be_written_is_logged_and_the_disable_stands(
    worked, elsewhere, monkeypatch, caplog
) -> None:
    async with signed_in(worked.asker) as browser:
        here = await keep(browser, renewed=True)
        await switch(browser, elsewhere)
        there = await keep(browser, renewed=True)
    real = audit_module._audit_logger
    caplog.set_level(logging.ERROR, logger=audit_module.__name__)
    try:
        # A client that answers an error with the 500 a browser gets, so a write that raised is told apart.
        raw = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url=ORIGIN)
        async with raw as admin:
            await sign_in(admin, worked.admin)
            monkeypatch.setattr(audit_module, "_audit_logger", lambda key: _Full() if key == str(elsewhere) else real(key))
            disabled = (await _disable(admin, worked.asker_id)).status_code
        monkeypatch.setattr(audit_module, "_audit_logger", real)
        async with session_for_tenant(HOME) as db:
            status = await db.scalar(select(Account.status).where(Account.id == worked.asker_id))
    finally:
        await _enabled(worked.asker_id)
    assert (disabled, status) == (200, "disabled")
    for order_id, tenant_id in ((here, HOME), (there, elsewhere)):
        row = await _row(order_id, tenant_id)
        assert (row.state, row.state_reason) == STOPPED_BY_IT, tenant_id
    _one(_stops(here), "stop records where the trail could be written")
    assert _stops(there, elsewhere) == []
    failed = [r for r in caplog.records if r.getMessage() == "audit write failed"]
    assert [getattr(r, "audit_action", None) for r in failed] == ["agent.order.stopped"], caplog.records


async def test_a_failure_after_the_commit_leaves_the_disable_and_its_stops_recorded(worked, monkeypatch) -> None:
    """The records are written straight after the commit. A failure later in the request, after the
    disable and the stops stand, leaves them recorded."""
    async with signed_in(worked.asker) as browser:
        order_id = await keep(browser, renewed=True)
    real = AsyncSession.refresh

    async def failing(self, instance, *args, **kwargs):
        if isinstance(instance, Account):
            raise RuntimeError("the refresh failed")
        return await real(self, instance, *args, **kwargs)

    raw = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url=ORIGIN)
    try:
        async with raw as admin:
            await sign_in(admin, worked.admin)
            monkeypatch.setattr(AsyncSession, "refresh", failing)
            answered_with = (await _disable(admin, worked.asker_id)).status_code
            monkeypatch.setattr(AsyncSession, "refresh", real)
    finally:
        await _enabled(worked.asker_id)
    assert answered_with == 500
    row = await _row(order_id)
    assert (row.state, row.state_reason) == STOPPED_BY_IT
    _one(_of("account.disabled", "target_id", worked.asker_id), "disable records")
    _one(_stops(order_id), "stop records")


MEANWHILE = ("a disable and an enable", "a status written on the row")


@pytest.mark.parametrize("meanwhile", MEANWHILE)
async def test_a_keep_that_signed_in_before_a_disable_and_an_enable_writes_nothing(worked, monkeypatch, meanwhile) -> None:
    """Both commit while the keep waits to write: the account is active again, and past the
    generation the keep's session signed in under, so the keep is refused, as its session was.
    An account whose row says it is not active, by whatever wrote it, is refused the same way."""
    async with session_for_tenant(HOME) as db:
        run_id = await answered(db, worked.asker_id)
    real, inside, go = orders.lock, asyncio.Event(), asyncio.Event()

    async def held(db) -> None:
        inside.set()
        await go.wait()
        await real(db)

    async def meanwhile_done(admin) -> list[int]:
        if meanwhile == MEANWHILE[0]:
            return [(await _disable(admin, worked.asker_id, status)).status_code for status in ("disabled", "active")]
        await change(update(Account).where(Account.id == worked.asker_id).values(status="disabled"))
        return []

    monkeypatch.setattr(orders, "lock", held)
    keeping = changing = None
    try:
        async with signed_in(worked.asker) as browser, signed_in(worked.admin) as admin:
            keeping = asyncio.create_task(_answer(browser.post(ORDERS, json={"runId": str(run_id)}, headers=NAMED_HOME)))
            await asyncio.wait_for(inside.wait(), PATIENCE)
            # The keep waits for the organization's lock holding no lock of the account's.
            changing = asyncio.create_task(meanwhile_done(admin))
            done, _ = await asyncio.wait({changing}, timeout=PATIENCE)
            assert changing in done, "the account's row waited for the keep: it took the row before the organization's lock"
            assert changing.result() in ([200, 200], []), changing.result()
            go.set()
            kept = await _settled(keeping, PATIENCE)
    finally:
        go.set()
        for task in (keeping, changing):
            if task is not None and not task.done():
                task.cancel()
        await _enabled(worked.asker_id)
    assert kept == 401, kept
    assert await _theirs(worked.asker_id) == [], "a keep that signed in before the disable wrote an order"


# --- Nothing else ends an order -----------------------------------------------------------------


async def test_a_password_change_still_pauses_the_order_and_writes_no_stop(worked, monkeypatch) -> None:
    """The ruling ends orders on a disable alone. A password change moves the generation, as a
    disable does, and the order waits for its author's renewal as before."""
    _stands_in(monkeypatch, answers())
    async with signed_in(worked.asker) as browser:
        order_id = await _order(browser)
    await change(
        update(Account).where(Account.id == worked.asker_id).values(credential_generation=Account.credential_generation + 1)
    )
    assert await _tick() is False
    assert ((row := await _row(order_id)).state, row.state_reason) == (orders.PAUSED, "generation")
    assert _stops(order_id) == []
