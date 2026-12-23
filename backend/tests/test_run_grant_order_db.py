# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""A standing order's grant on Postgres with row-level security (#1169): what an order's run reads
with nobody signed in, where, and each thing that ends it, in flight and before the next run.

Gated on RUN_DB_TESTS. An order is kept and renewed with `app.agent.orders`, from the principal the
sign-in makes for a real session. A run is started the way the worker will start one: inside one
organization's `tenant_job`. Each act on the author goes through the product's own route where
there is one (a disable, a reset, a password change, a role change, a removed second factor or
passkeys); a membership, an emptied role list, the order's expiry and the organization's switch
are changed on the row, since no route does those today. The switch's key is not in the registry
yet, so no route can set it. A clock that was ahead at a sign-in and has been set back since is a
later `created_at` on that session's row, written before the order is kept from it.

The people and the second organization are `tests/test_run_grant_db.py`'s; removing an account
removes its orders and runs.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update

from app.agent import orders
from app.core import auth, run_grant
from app.core.audit import audit_path_for
from app.core.auth import Principal
from app.core.context import SYSTEM, get_actor, system_actor_for
from app.core.database import session_for_tenant
from app.core.logging import ContextFilter
from app.core.run_grant import OrderNotGranted
from app.core.tenancy import OPERATIONAL_TENANT_ID, get_tenant_id
from app.core.tenant_jobs import tenant_job
from app.models.schema import (
    Account,
    AccountRole,
    AccountTenant,
    AgentFinding,
    AgentOrder,
    AgentRun,
    ApiToken,
    AuthIdentity,
    FeatureFlag,
    MdmConnection,
    Tenant,
    UserSession,
)
from tests.agent.test_agent_orders_db import answered as an_answered_run
from tests.agent.test_agent_orders_db import order_row
from tests.soft_passkey import SoftPasskey
from tests.test_run_grant import answered, carrying, no_run_left_live, refusals  # noqa: F401
from tests.test_run_grant_db import (  # noqa: F401
    NEW,
    ORIGIN,
    PASSWORD,
    REFUSED_A_VIEWER,
    SIGNED_OUT,
    VIEWER_READS,
    a_run,
    asking,
    change,
    client,
    ended,
    minted,
    people,
    read,
    second,
    set_policy,
    sign_in,
    trail,
)

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
HOME = OPERATIONAL_TENANT_ID
EVERY_READ = sorted(permission.value for permission in run_grant.RUN_PERMISSIONS)
KEPT_WITH = sorted(permission.value for permission in VIEWER_READS)  # what the kept run of these tests read with


async def author(browser: httpx.AsyncClient) -> tuple[orders.Author, uuid.UUID]:
    """The person signed in on this browser, as a route that keeps or renews an order hands them
    on, and the organization their session acts in."""
    principal = await asking(browser)
    who = orders.Author(
        account_id=principal.account.id,
        home_tenant_id=principal.home_tenant_id,
        label=principal.account.email,
        auth_method=principal.session.auth_method,
        session_created_at=principal.session.created_at,
        credential_generation=principal.account.credential_generation,
        permissions=frozenset(permission.value for permission in principal.permissions),
    )
    return who, principal.tenant_id


async def keep(browser: httpx.AsyncClient, *, renewed: bool = False) -> uuid.UUID:
    """An order kept from an answered run of this browser's person, where their session acts. The
    kept run read with a viewer's three permissions, so the order holds those; `renewed` then
    writes every read its author holds now."""
    who, where = await author(browser)
    async with session_for_tenant(where) as db:
        order = await orders.keep(db, await an_answered_run(db, who.account_id), who)
        if renewed:
            await orders.renew(db, order.id, who)
        return order.id


async def renew(browser: httpx.AsyncClient, order_id: uuid.UUID) -> None:
    who, where = await author(browser)
    async with session_for_tenant(where) as db:
        await orders.renew(db, order_id, who)


async def the_order(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> AgentOrder | None:
    async with session_for_tenant(tenant_id) as db:
        return await order_row(db, order_id)


async def setting(on: bool | None, tenant_id: uuid.UUID = HOME) -> None:
    """The organization's switch for standing orders: on, off, or with None no row at all."""
    async with session_for_tenant(tenant_id) as db:
        await db.execute(delete(FeatureFlag).where(FeatureFlag.key == run_grant.ORDER_SETTING))
        if on is not None:
            db.add(FeatureFlag(key=run_grant.ORDER_SETTING, enabled=on))
        await db.commit()


async def switch(browser: httpx.AsyncClient, tenant_id: uuid.UUID) -> None:
    switched = await browser.post("/api/auth/switch-tenant", json={"tenantId": str(tenant_id)})
    assert switched.status_code == 200, switched.text
    browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")


@pytest_asyncio.fixture(loop_scope="session")
async def orders_on(people):
    """The switch on at home. An order a stopped run of this file left is removed first, so the
    organization's limit has room."""
    await change(delete(AgentOrder).where(AgentOrder.author_label.like("run-grant-%")))
    await setting(True)
    yield
    await setting(None)


@pytest_asyncio.fixture(loop_scope="session")
async def there(second, orders_on):
    """The second organization with its switch on. Its orders, runs and switch go before it does."""
    await setting(True, second)
    try:
        yield second
    finally:
        async with session_for_tenant(second) as db:
            for model in (AgentFinding, AgentOrder, AgentRun, FeatureFlag):
                await db.execute(delete(model))
            await db.commit()
        # An order at home that a test gave the second organization as its author's home.
        await change(delete(AgentOrder).where(AgentOrder.home_tenant_id == second))


def started(tenant_id: uuid.UUID, run_id: uuid.UUID) -> list[dict]:
    return [row for row in trail(tenant_id, "agent.run.started") if row["target_id"] == str(run_id)]


@asynccontextmanager
async def running(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME):
    """A run of this order for as long as the block lasts, started inside one organization's job."""
    try:
        async with tenant_job(tenant_id), run_grant.acting_for_order(order_id, uuid.uuid4()) as grant:
            yield grant
    except OrderNotGranted as refused:
        pytest.fail(f"the order's run was not started: {refused.reason}")


async def not_started(order_id: uuid.UUID, tenant_id: uuid.UUID = HOME) -> str:
    """The word the entry refuses this order with. Nothing is registered and no start is recorded."""
    run_id = uuid.uuid4()
    live = dict(run_grant._live)
    with pytest.raises(OrderNotGranted) as refused:
        async with tenant_job(tenant_id), run_grant.acting_for_order(order_id, run_id):
            pytest.fail("a run started")
    assert run_grant._live == live and started(tenant_id, run_id) == [] and started(HOME, run_id) == []
    assert refused.value.detail == auth.order_refusal(refused.value.reason)
    return refused.value.reason


async def reads(grant, read) -> bool:
    return isinstance(await read(grant, "/api/system/version"), dict)


# --- what an order's run reads, and where -------------------------------------------------------


async def test_an_orders_run_reads_what_its_author_may_now_cut_to_what_the_order_holds(people, orders_on, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker:
        await sign_in(asker, people.asker)
        order_id = await keep(asker)
        assert (await asker.post("/api/auth/logout")).status_code == 204
    # Nobody is signed in. The order stands in for the sign-in.
    async with running(order_id) as grant:
        assert (grant.order_id, grant.session_id, run_grant.stands_on(grant)) == (order_id, None, "order")
        assert (grant.account_id, grant.email) == (people.asker_id, people.asker)
        assert grant.home_tenant_id == grant.acting_tenant_id == HOME
        assert grant.permissions == VIEWER_READS, "what the kept run read with, though its author is an administrator"
        assert isinstance(await read(grant, "/api/devices", pageSize=1), dict)
        assert await reads(grant, read), "the one listed route that names no permission"
        for path in REFUSED_A_VIEWER:
            assert await read(grant, path) == 403, path
        assert run_grant.live(grant) is grant, "a missing permission refuses the read and the run goes on"
    assert refusals(caplog) == [], "none of these was a refusal of the run itself"
    denied = trail(HOME, "authz.denied", grant)
    assert [row["target_id"] for row in denied] == REFUSED_A_VIEWER
    for row in denied:
        assert (row["actor_type"], row["actor_id"]) == ("agent_run", str(grant.run_id))
        assert row["actor_label"] == f"{people.asker} via agent run {grant.run_id}"

    # Renewed, it holds every read its author holds at that press.
    async with client() as asker:
        await sign_in(asker, people.asker)
        await renew(asker, order_id)
    async with running(order_id) as grant:
        assert grant.permissions == run_grant.RUN_PERMISSIONS
        assert isinstance(await read(grant, "/api/mdm/connections"), list)


async def test_an_orders_run_reads_the_orders_organization_and_never_another(people, there, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker:
        await sign_in(asker, people.asker)
        await switch(asker, there)
        order_id = await keep(asker, renewed=True)
    row = await the_order(order_id, there)
    assert (row.tenant_id, row.home_tenant_id) == (there, HOME) and await the_order(order_id) is None

    async with running(order_id, there) as grant:
        assert (grant.home_tenant_id, grant.acting_tenant_id) == (HOME, there)
        assert [found["name"] for found in await read(grant, "/api/mdm/connections")] == ["the second's jamf"]
        assert started(there, grant.run_id) and not started(HOME, grant.run_id)

        # Its roles are the membership's there, read at each call. The author's home roles never stand in.
        await change(update(AccountTenant).where(AccountTenant.tenant_id == there).values(roles=["viewer"]))
        assert await read(grant, "/api/mdm/connections") == 403
        assert isinstance(await read(grant, "/api/devices", pageSize=1), dict)
        (denied,) = trail(there, "authz.denied", grant)
        assert (denied["tenant_id"], denied["actor_type"]) == (str(there), "agent_run")
        await change(update(AccountTenant).where(AccountTenant.tenant_id == there).values(roles=["admin"]))

        # The switch is the order's organization's. The author's home has no say either way.
        await setting(None)
        assert [found["name"] for found in await read(grant, "/api/mdm/connections")] == ["the second's jamf"]
        await setting(True)
        await setting(False, there)
        assert await read(grant, "/api/devices", pageSize=1) == 401 and ended(grant, caplog, "setting_off")
    assert await not_started(order_id, there) == "setting_off"
    await setting(True, there)
    # A job for the author's home does not reach it: there, no such order exists.
    assert await not_started(order_id, HOME) == "order_ended"
    async with running(order_id, there) as grant:
        assert await reads(grant, read)


# --- each thing that ends it --------------------------------------------------------------------

ENDS = {
    "the account is disabled": "order_ended",  # a disable stops the order itself (orders.end_for_account)
    "an administrator resets the password": "generation",
    "the author changes their password": "generation",
    "the membership is removed": "membership",
    "every read role is removed": "no_permissions",
    "the author deletes the order": "order_ended",
    "an administrator stops the order": "order_ended",
    "the order expires": "order_ended",
    "the setting is turned off": "setting_off",
}
ELSEWHERE = "the membership is removed"  # a membership is a row only where the author's home is another organization


async def end_it(end: str, order_id: uuid.UUID, where: uuid.UUID, people, asker: httpx.AsyncClient, admin: httpx.AsyncClient):
    """Do the one thing. What comes back undoes it, where anything does: called, it puts the fact
    back as it was."""
    account = f"/api/accounts/{people.asker_id}"
    this_order = AgentOrder.id == order_id

    async def on_the_order(**values) -> None:
        async with session_for_tenant(where) as db:
            await db.execute(update(AgentOrder).where(this_order).values(**values))
            await db.commit()

    async def nothing() -> None:
        return None

    if end == "the account is disabled":
        assert (await admin.patch(account, json={"status": "disabled"})).status_code == 200
        return lambda: admin.patch(account, json={"status": "active"})
    if end == "an administrator resets the password":
        assert (await admin.post(f"{account}/reset-password", json={"newPassword": NEW})).status_code == 204
        return nothing
    if end == "the author changes their password":
        changed = await asker.post("/api/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": NEW})
        assert changed.status_code == 204, changed.text
        return nothing
    if end == "the membership is removed":
        await change(delete(AccountTenant).where(AccountTenant.tenant_id == where))
        return lambda: change(
            AccountTenant.__table__.insert().values(account_id=people.asker_id, tenant_id=where, roles=["admin"])
        )
    if end == "every read role is removed":
        await change(delete(AccountRole).where(AccountRole.account_id == people.asker_id))
        return lambda: change(AccountRole.__table__.insert().values(account_id=people.asker_id, role="admin"))
    if end == "the author deletes the order":
        async with session_for_tenant(where) as db:
            assert await orders.discard(db, order_id, people.asker_id)
        return nothing
    if end == "an administrator stops the order":
        async with session_for_tenant(where) as db:
            assert await orders.stop(db, order_id)
        return nothing
    if end == "the order expires":
        await on_the_order(expires_at=datetime.now(UTC))
        return lambda: on_the_order(expires_at=datetime.now(UTC) + orders.LIFE)
    if end == "the setting is turned off":
        await setting(False, where)
        return lambda: setting(True, where)
    assert end == "the order is paused", end
    await on_the_order(state=orders.PAUSED)
    return lambda: on_the_order(state=orders.ACTIVE)


@asynccontextmanager
async def an_order(people, there, end: str):
    """The asker's order, the organization it reads, and the two browsers an act needs."""
    where = there if end == ELSEWHERE else HOME
    async with client() as asker, client() as admin:
        await sign_in(asker, people.asker)
        await sign_in(admin, people.admin)
        if where != HOME:
            await switch(asker, where)
        yield await keep(asker), where, asker, admin


@pytest.mark.parametrize("end", ENDS)
async def test_each_end_of_an_orders_grant_ends_a_run_in_flight_at_its_next_call(people, there, read, caplog, end) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with an_order(people, there, end) as (order_id, where, asker, admin), running(order_id, where) as grant:
        for _ in range(2):
            assert await reads(grant, read)
        undo = await end_it(end, order_id, where, people, asker, admin)
        assert await read(grant, "/api/system/version") == 401
        assert ended(grant, caplog, ENDS[end]), refusals(caplog)
        # Put back a moment later, it does not bring the run back.
        await undo()
        assert await read(grant, "/api/system/version") == 401 and refusals(caplog)[-1] == ("not_live", False)


@pytest.mark.parametrize("end", [*ENDS, "the order is paused"])
async def test_each_end_of_an_orders_grant_starts_no_next_run(people, there, read, end) -> None:
    async with an_order(people, there, end) as (order_id, where, asker, admin):
        async with running(order_id, where) as grant:
            assert await reads(grant, read)
        undo = await end_it(end, order_id, where, people, asker, admin)
        assert await not_started(order_id, where) == ENDS.get(end, "order_ended")
        await undo()
        if end == "the account is disabled":
            # Enabled again, the order stays stopped: the disable ended it, and no renewal brings it back.
            assert await not_started(order_id, where) == "order_ended"
            row = await the_order(order_id, where)
            assert (row.state, row.state_reason) == (orders.STOPPED, orders.ACCOUNT_DISABLED)
        elif end in ("the membership is removed", "every read role is removed", "the order expires", "the order is paused"):
            # Nothing here moved the generation, so the fact put back is the whole of it: the next run starts.
            async with running(order_id, where) as grant:
                assert await reads(grant, read)


@pytest.mark.parametrize("how", ["the author changes their password", "an administrator resets the password"])
async def test_a_password_change_or_a_reset_holds_the_order_until_its_author_renews(people, orders_on, read, caplog, how) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with an_order(people, None, how) as (order_id, where, asker, admin):
        before = await the_order(order_id)
        # A run made before the change, which asks for nothing until after the renewal.
        async with running(order_id) as made_before:
            await end_it(how, order_id, where, people, asker, admin)
            for _ in range(2):  # held, and asked again it is held the same
                assert await not_started(order_id) == "generation"
            held = await the_order(order_id)
            assert (held.state, held.state_reason, held.credential_generation, held.expires_at) == (
                orders.ACTIVE,
                None,
                before.credential_generation,
                before.expires_at,
            ), "the grant writes nothing to the order; marking it as waiting is the worker's"

            async with client() as again:
                await sign_in(again, people.asker, NEW)
                await renew(again, order_id)
            renewed = await the_order(order_id)
            assert renewed.credential_generation > before.credential_generation
            async with running(order_id) as grant:
                assert grant.credential_generation == renewed.credential_generation and await reads(grant, read)

            # The renewal is for runs made after it. The one made before did not come through.
            assert await read(made_before, "/api/system/version") == 401 and ended(made_before, caplog, "order_ended")


# --- roles --------------------------------------------------------------------------------------


async def test_a_lowered_role_reads_nothing_it_lost_in_flight_or_at_the_next_run(people, orders_on, read) -> None:
    account = f"/api/accounts/{people.asker_id}"
    async with client() as asker, client() as admin:
        await sign_in(asker, people.asker)
        await sign_in(admin, people.admin)
        order_id = await keep(asker, renewed=True)
        assert (await the_order(order_id)).permissions == EVERY_READ

        async with running(order_id) as grant:
            assert isinstance(await read(grant, "/api/mdm/connections"), list)
            assert (await admin.patch(account, json={"roles": ["viewer"]})).status_code == 200
            assert await read(grant, "/api/mdm/connections") == 403
            assert isinstance(await read(grant, "/api/devices", pageSize=1), dict) and run_grant.live(grant) is grant
            # Given back while the run lasts, this run reads it again: it holds what the order holds.
            assert (await admin.patch(account, json={"roles": ["admin"]})).status_code == 200
            assert isinstance(await read(grant, "/api/mdm/connections"), list)
            assert (await admin.patch(account, json={"roles": ["viewer"]})).status_code == 200

        # The next run is made with what its author holds then, and says so in its start record.
        async with running(order_id) as grant:
            assert grant.permissions == VIEWER_READS
            (record,) = started(HOME, grant.run_id)
            assert record["metadata"]["permissions"] == KEPT_WITH
            assert await read(grant, "/api/mdm/connections") == 403
            # A role gained during a run adds nothing to that run, as for a person's.
            assert (await admin.patch(account, json={"roles": ["admin"]})).status_code == 200
            assert await read(grant, "/api/mdm/connections") == 403
        # The order was not narrowed by any of it: with the role back, the run after reads as before.
        assert (await the_order(order_id)).permissions == EVERY_READ
        async with running(order_id) as grant:
            assert grant.permissions == run_grant.RUN_PERMISSIONS and isinstance(await read(grant, "/api/mdm/connections"), list)


async def test_a_role_gained_after_the_keep_widens_nothing_until_a_renewal(people, orders_on, read) -> None:
    async with client() as viewer, client() as admin:
        await sign_in(viewer, people.viewer)
        await sign_in(admin, people.admin)
        order_id = await keep(viewer)
        assert (await the_order(order_id)).permissions == KEPT_WITH
        assert (await admin.patch(f"/api/accounts/{people.viewer_id}", json={"roles": ["admin"]})).status_code == 200
        assert (await viewer.get("/api/mdm/connections")).status_code == 200, "their own session does hold it now"

        async with running(order_id) as grant:
            assert grant.permissions == VIEWER_READS
            assert await read(grant, "/api/mdm/connections") == 403
            assert isinstance(await read(grant, "/api/devices", pageSize=1), dict)
            assert (await the_order(order_id)).permissions == KEPT_WITH, "no run widens its order"

            await renew(viewer, order_id)
            assert (await the_order(order_id)).permissions == EVERY_READ
            # No password was changed, so the renewal ends no run in flight, and it widens none.
            assert isinstance(await read(grant, "/api/devices", pageSize=1), dict), "a plain renewal ended a run in flight"
            assert await read(grant, "/api/mdm/connections") == 403, "a renewal widened a run in flight"
        async with running(order_id) as later:
            assert later.permissions == run_grant.RUN_PERMISSIONS
            assert isinstance(await read(later, "/api/mdm/connections"), list)


# --- whose order, and one fact at a time --------------------------------------------------------


async def test_another_organizations_order_and_another_persons_order_are_refused(people, there, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker, client() as viewer:
        await sign_in(asker, people.asker)
        await sign_in(viewer, people.viewer)
        mine, theirs = await keep(asker), await keep(viewer)
        await switch(asker, there)
        elsewhere = await keep(asker)

    # By the entry: a job reaches its own organization's orders and no other's, whoever wrote them.
    assert await not_started(elsewhere, HOME) == "order_ended"
    assert await not_started(mine, there) == "order_ended"
    assert await not_started(theirs, there) == "order_ended"
    assert await not_started(uuid.uuid4()) == "order_ended"

    # By the sign-in, for a grant put in the table by hand from a real one.
    async with running(mine) as real, running(theirs) as other:
        assert (other.account_id, other.email, other.order_id) == (people.viewer_id, people.viewer, theirs)
        forgeries = [
            {"order_id": theirs},  # my account, another person's order
            {"account_id": people.viewer_id, "email": people.viewer},  # another person's account, my order
            {"order_id": elsewhere},  # an order of another organization, read here
            {"acting_tenant_id": there},  # my order, read in another organization
            {"home_tenant_id": there},  # my order, under another home
        ]
        for changed in forgeries:
            forged = dataclasses.replace(real, run_id=uuid.uuid4(), **changed)
            run_grant._live[forged.run_id] = forged
            assert await read(forged, "/api/devices", pageSize=1) == 401, changed
            assert ended(forged, caplog, "order_ended"), (changed, refusals(caplog))
        assert isinstance(await read(real, "/api/devices", pageSize=1), dict) and await reads(other, read)


def _set(model, **values):
    """An UPDATE of the order's row or of its author's account. A value that is a function is
    called with the grant, the people and the second organization."""

    def statement(order_id, grant, p, t):
        row = AgentOrder.id == order_id if model is AgentOrder else Account.id == grant.account_id
        made = {name: value(grant, p, t) if callable(value) else value for name, value in values.items()}
        return update(model).where(row).values(**made)

    return statement


_SWITCH = FeatureFlag.key == run_grant.ORDER_SETTING
_NEXT = lambda g, p, t: g.credential_generation + 1  # noqa: E731
# One fact changed in the database and nothing else, so each of the sign-in's checks for an order
# is shown to refuse on its own, whatever the operation that would cause it also does.
ALONE = {
    "the order's row is gone": ("order_ended", lambda o, g, p, t: delete(AgentOrder).where(AgentOrder.id == o)),
    "the order is another account's": ("order_ended", _set(AgentOrder, account_id=lambda g, p, t: p.viewer_id)),
    "the order names another home": ("order_ended", _set(AgentOrder, home_tenant_id=lambda g, p, t: t)),
    "the order is paused": ("order_ended", _set(AgentOrder, state=orders.PAUSED)),
    "the order is stopped": ("order_ended", _set(AgentOrder, state=orders.STOPPED)),
    "the order has expired": ("order_ended", _set(AgentOrder, expires_at=lambda g, p, t: datetime.now(UTC))),
    "the order holds a later generation": ("order_ended", _set(AgentOrder, credential_generation=_NEXT)),
    "the switch is off": ("setting_off", lambda o, g, p, t: update(FeatureFlag).where(_SWITCH).values(enabled=False)),
    "the switch has no row": ("setting_off", lambda o, g, p, t: delete(FeatureFlag).where(_SWITCH)),
    "the account is disabled": ("inactive", _set(Account, status="disabled")),
    "the account's generation moved": ("generation", _set(Account, credential_generation=_NEXT)),
    "every role is gone": (
        "no_permissions",
        lambda o, g, p, t: delete(AccountRole).where(AccountRole.account_id == g.account_id),
    ),
    "an administrator's removal ended the author's sign-ins": (
        "session_ended",
        _set(Account, sessions_ended_at=lambda g, p, t: datetime.now(UTC)),
    ),
    "the organization now asks for a second factor": (
        "second_factor_owed",
        lambda o, g, p, t: update(Tenant).where(Tenant.id == HOME).values(mfa_required="everyone"),
    ),
}
# The next run is made from the row as it then stands, so three of these facts read differently
# there. An order that is another person's is that person's order. One that holds a generation its
# author's account does not, or names a home the account is not in, is refused by the account's own check.
AT_THE_NEXT_RUN = {
    "the order is another account's": None,
    "the order names another home": "inactive",
    "the order holds a later generation": "generation",
}


@pytest.mark.parametrize("fact", ALONE)
async def test_each_fact_the_sign_in_rereads_for_an_order_refuses_on_its_own(people, there, read, caplog, fact) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    caplog.handler.addFilter(ContextFilter())
    reason, statement = ALONE[fact]
    async with client() as asker:
        await sign_in(asker, people.asker)
        order_id = await keep(asker)
    async with running(order_id) as grant:
        for _ in range(2):
            assert await reads(grant, read)
        await change(statement(order_id, grant, people, there))
        assert await answered("GET", "/api/system/version", carrying(grant)) == (401, SIGNED_OUT)
        assert ended(grant, caplog, reason), refusals(caplog)
        (line,) = [record for record in caplog.records if hasattr(record, "run_ended")]
        assert (line.run_id, getattr(line, "order_id", None), line.account_id) == (
            str(grant.run_id),
            str(order_id),
            people.asker_id,
        )
        assert line.getMessage() == "agent run's read refused: " + auth.order_refusal(reason)
        # The line is the run's, though the read began in a job's context, under the system actor.
        assert (line.actor_type, line.actor_label) == ("agent_run", f"{people.asker} via agent run {grant.run_id}")
    # The same fact refuses the next run, with the same word unless the row itself now says otherwise.
    word = AT_THE_NEXT_RUN.get(fact, reason)
    if word is not None:
        assert await not_started(order_id) == word
    else:
        async with running(order_id) as next_run:
            assert (next_run.account_id, next_run.email) == (people.viewer_id, people.viewer)
            assert next_run.permissions == VIEWER_READS


# --- the audit trail, and what is written -------------------------------------------------------


async def test_the_start_of_an_orders_run_is_in_the_trail_under_the_system_actor_before_its_first_read(
    people, there, read
) -> None:
    async with client() as asker:
        await sign_in(asker, people.asker)
        await switch(asker, there)
        order_id = await keep(asker)
    async with running(order_id, there) as grant:
        (record,) = started(there, grant.run_id)
        assert started(HOME, grant.run_id) == [], "in the organization the order reads, not the author's home"
        assert isinstance(await read(grant, "/api/devices", pageSize=1), dict)
        assert await read(grant, "/api/mdm/connections") == 403
    assert started(there, grant.run_id) == [record], "one record for a run, and none at its end"
    assert (record["actor_type"], record["actor_id"], record["actor_label"]) == ("system", SYSTEM.id, SYSTEM.label)
    assert (record["tenant_id"], record["outcome"]) == (str(there), "success")
    assert (record["target_type"], record["target_id"]) == ("agent_run", str(grant.run_id))
    assert record["metadata"] == {
        "order_id": str(order_id),
        "author_account_id": people.asker_id,
        "author": people.asker,
        "permissions": KEPT_WITH,
        "expires_at": grant.expires_at.isoformat().replace("+00:00", "Z"),
        "lifetime_seconds": run_grant.lifetime_seconds(),
    }
    # What the run then does is under its own actor, which names the author.
    (denied,) = trail(there, "authz.denied", grant)
    assert (denied["actor_type"], denied["actor_label"]) == ("agent_run", f"{people.asker} via agent run {grant.run_id}")


async def _rows(account_id: str) -> dict[str, list[tuple]]:
    """Every row a run could be thought to touch: the author's account, roles, sign-ins and
    sessions, and each order, run and finding of theirs."""
    found = {}
    async with session_for_tenant(HOME) as db:
        for model in (Account, AccountRole, AuthIdentity, UserSession, AgentOrder, AgentRun, AgentFinding):
            table = model.__table__
            mine = table.c.id == account_id if model is Account else table.c.account_id == account_id
            rows = await db.execute(select(table).where(mine).order_by(*table.primary_key.columns))
            found[model.__name__] = [tuple(row) for row in rows]
    return found


def _audit_lines() -> list[dict]:
    path = audit_path_for(str(HOME))
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


async def test_an_orders_run_writes_nothing_but_its_start_record(people, orders_on, read) -> None:
    async with client() as asker:
        await sign_in(asker, people.asker)
        order_id = await keep(asker)
        # Long enough ago that a request of the author's own would slide their session.
        long_ago = datetime.now(UTC) - timedelta(hours=2)
        slid = update(UserSession).where(UserSession.account_id == people.asker_id)
        await change(slid.values(last_seen_at=long_ago, expires_at=long_ago + timedelta(hours=3)))
        rows, lines = await _rows(people.asker_id), _audit_lines()
        assert rows["AgentOrder"] and rows["UserSession"] and rows["AgentRun"] and rows["Account"]

        async with running(order_id) as grant:
            for path in ("/api/devices", "/api/system/version", "/api/alerts"):
                sent: list[tuple[bytes, bytes]] = []
                status, _ = await answered("GET", path, carrying(grant), sent=sent)
                assert status == 200 and not [name for name, _ in sent if name.lower() == b"set-cookie"], path
            assert await _rows(people.asker_id) == rows
            # A refused read ends the run and writes nothing either.
            await setting(False)
            assert await read(grant, "/api/system/version") == 401
        assert await not_started(order_id) == "setting_off"
        assert await _rows(people.asker_id) == rows
        (record,) = _audit_lines()[len(lines) :]
        assert (record["action"], record["target_id"]) == ("agent.run.started", str(grant.run_id))


async def test_building_an_orders_grant_leaves_the_jobs_session_and_organization_as_they_were(people, there, read) -> None:
    """The author's account is at home and the order is in the second organization, so the checks
    bind both. The job's own session and context are in neither's way."""
    async with client() as asker:
        await sign_in(asker, people.asker)
        await switch(asker, there)
        order_id = await keep(asker)

    async def seen(db) -> tuple:
        names = list(await db.scalars(select(MdmConnection.name)))
        return names, await db.scalar(select(Account.id).where(Account.id == people.asker_id)), get_tenant_id(), get_actor()

    as_a_job = (["the second's jamf"], None, there, system_actor_for(there))
    async with tenant_job(there) as db:
        assert await seen(db) == as_a_job, "the author's account is not readable where the order lives"
        async with run_grant.acting_for_order(order_id, uuid.uuid4()) as grant:
            assert await seen(db) == as_a_job
            assert await reads(grant, read)
            assert (get_tenant_id(), get_actor()) == as_a_job[2:], "a read of the run leaves the job as it was too"
        assert await seen(db) == as_a_job
        # And after a refusal, which stops between the two bindings or after both.
        for refuse, word in (
            (lambda: setting(False, there), "setting_off"),
            (lambda: set_policy("everyone", there), "second_factor_owed"),
        ):
            await refuse()
            with pytest.raises(OrderNotGranted) as refused:
                async with run_grant.acting_for_order(order_id, uuid.uuid4()):
                    pytest.fail("a run started")
            assert refused.value.reason == word and await seen(db) == as_a_job
            await setting(True, there)
    assert get_tenant_id() is None


async def test_a_persons_run_does_not_read_the_setting_and_an_orders_run_names_no_session(
    people, orders_on, read, monkeypatch
) -> None:
    made: list[Principal] = []
    real = auth._authenticate_run

    async def seen(db, request):
        principal = await real(db, request)
        made.append(principal)
        return principal

    monkeypatch.setattr(auth, "_authenticate_run", seen)
    async with client() as asker:
        await sign_in(asker, people.asker)
        order_id = await keep(asker)
        # The switch off: a person's own question is asked and read as before. An order's is not started.
        for off in (False, None):
            await setting(off)
            async with a_run(asker) as asked:
                assert await reads(asked, read)
            assert await not_started(order_id) == "setting_off"
        await setting(True)
        # A person's run stands on the session that asked, with the switch on as with it off.
        async with a_run(asker) as asked:
            assert (run_grant.stands_on(asked), asked.order_id) == ("session", None)
            assert (await asker.post("/api/auth/logout")).status_code == 204
            assert await read(asked, "/api/system/version") == 401

    # Every session of the author's is gone, row and all, and the order's run reads.
    await change(delete(UserSession).where(UserSession.account_id == people.asker_id))
    made.clear()
    async with running(order_id) as grant:
        assert grant.session_id is None and await reads(grant, read)
    (as_run,) = made
    assert (as_run.auth_method, as_run.session, as_run.token) == ("agent_run", None, None)
    assert (as_run.account.id, as_run.permissions, as_run.tenant_id) == (people.asker_id, grant.permissions, HOME)
    assert not as_run.mfa_enrolment_required
    # The principal a read of an order's run makes starts no run of its own.
    with pytest.raises(run_grant.RunRefused) as raised, run_grant.acting_for(as_run, uuid.uuid4()):
        pytest.fail("a run started")
    assert raised.value.reason == "not_a_session"


# --- the second factor --------------------------------------------------------------------------


async def with_a_code(browser: httpx.AsyncClient, people) -> None:
    """Sign in with the password and an authenticator code, as an account that confirmed one does."""
    secret = pyotp.random_base32()
    async with session_for_tenant(HOME) as db:
        db.add(
            AuthIdentity(
                account_id=people.asker_id,
                provider="totp",
                subject=people.asker_id,
                secret_encrypted=secret,
                confirmed_at=datetime.now(UTC),
            )
        )
        await db.commit()
    stepped = await browser.post("/api/auth/login", json={"email": people.asker, "password": PASSWORD})
    assert stepped.status_code == 202, stepped.text
    code = {"challenge": stepped.json()["challenge"], "code": pyotp.TOTP(secret).now()}
    assert (await browser.post("/api/auth/login/mfa", json=code)).status_code == 200
    browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")


async def with_a_passkey(browser: httpx.AsyncClient, people) -> None:
    """Sign in with the password and add a passkey: that session is one a passkey answers for."""
    await sign_in(browser, people.asker)
    options = await browser.post("/api/auth/passkeys/options", json={"currentPassword": PASSWORD})
    assert options.status_code == 200, options.text
    credential = SoftPasskey().create(options.json()["publicKey"], origin=ORIGIN)
    assert (await browser.post("/api/auth/passkeys", json={"name": "Laptop", "credential": credential})).status_code == 201


# How the author proves a factor, what their session's row then says, and the route an administrator removes it with.
FACTORS = {
    "an authenticator code": (with_a_code, "password+totp", "mfa"),
    "a passkey": (with_a_passkey, "password+passkey", "passkeys"),
}


@pytest.mark.parametrize("factor", FACTORS)
async def test_an_order_answers_the_second_factor_policy_as_the_session_that_kept_it_would(
    people, orders_on, read, caplog, factor
) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    prove, method, _ = FACTORS[factor]
    async with client() as plain, client() as proved:
        await sign_in(plain, people.asker)  # a password and nothing else
        by_password = await keep(plain)
        await prove(proved, people)  # the same person, on a session that proved a factor
        with_factor = await keep(proved)
        assert ((await the_order(by_password)).auth_method, (await the_order(with_factor)).auth_method) == ("password", method)
        for order_id in (by_password, with_factor):  # no policy asks, so neither sign-in owes anything
            async with running(order_id) as grant:
                assert await reads(grant, read)

        await set_policy("everyone")
        owed = [(await asking(browser)).mfa_enrolment_required for browser in (plain, proved)]
        assert owed == [True, False]
        # Each order is answered as the session that kept it is.
        assert await not_started(by_password) == "second_factor_owed"
        async with running(with_factor) as grant:
            assert await reads(grant, read)
            # How the order's sign-in was made is read from its row at each call; the grant does not carry it.
            await change(update(AgentOrder).where(AgentOrder.id == with_factor).values(auth_method="password"))
            assert await read(grant, "/api/system/version") == 401 and ended(grant, caplog, "second_factor_owed")
        # Renewed from the session that proved a factor, the first order answers as that session does.
        await renew(proved, by_password)
        assert (await the_order(by_password)).auth_method == method
        async with running(by_password) as grant:
            assert await reads(grant, read)


# --- an administrator's removal of the second factor or the passkeys ------------------------------


async def remove(admin: httpx.AsyncClient, people, removal: str) -> None:
    """An administrator removes the asker's second factor, or their passkeys, through the product's route."""
    assert (await admin.delete(f"/api/accounts/{people.asker_id}/{removal}")).status_code == 204


async def marked(people) -> tuple[datetime | None, int]:
    """The asker's account: when a removal last ended its sign-ins, and its credential generation."""
    async with session_for_tenant(HOME) as db:
        columns = select(Account.sessions_ended_at, Account.credential_generation).where(Account.id == people.asker_id)
        return tuple((await db.execute(columns)).one())


async def made_at(browser: httpx.AsyncClient) -> datetime:
    """When this browser's session was made, as its row holds it."""
    return (await asking(browser)).session.created_at


def last_refusal(caplog) -> str:
    return [record for record in caplog.records if hasattr(record, "run_ended")][-1].getMessage()


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_removed_second_factor_or_removed_passkeys_holds_the_order_whatever_the_policy(
    people, orders_on, read, caplog, factor
) -> None:
    """An administrator's removal ends every session the author has, and the sign-in the order
    stands in for is one of them. No policy asks for a second factor here, and the order still
    reads nothing, in flight or at its next run. The removal moves no credential generation and
    writes nothing to the order."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    prove, _, removal = FACTORS[factor]
    async with client() as writer, client() as admin:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        before, kept_from = await the_order(order_id), await made_at(writer)
        unmarked, generation = await marked(people)
        assert unmarked is None, "nothing is marked before a removal"
        assert before.session_created_at == kept_from, "the order holds when its session was made"

        async with running(order_id) as grant:
            assert await reads(grant, read)
            await remove(admin, people, removal)
            assert (await writer.get("/api/auth/me")).status_code == 401, "the session that kept the order is ended"
            ended_at, generation_now = await marked(people)
            assert ended_at is not None and ended_at >= kept_from, "the removal marks the account"
            assert generation_now == generation, "a removed factor is not a containment: the generation stays"
            # In flight: refused at its next call, in the order's own words.
            assert await read(grant, "/api/system/version") == 401 and ended(grant, caplog, "session_ended")
            said = last_refusal(caplog)
            assert "standing order" in said and "renews it from a new sign-in" in said
            assert said == "agent run's read refused: " + auth.order_refusal("session_ended")
        for _ in range(2):  # held, and asked again it is held the same
            assert await not_started(order_id) == "session_ended"
        # The policy does not come into it: where one asks, the word is the same.
        await set_policy("everyone")
        assert await not_started(order_id) == "session_ended"
        await set_policy("off")
        # Setting a factor up again and signing in with it lifts nothing: only a renewal does.
        async with client() as back:
            await prove(back, people)
            assert await not_started(order_id) == "session_ended"
        held = await the_order(order_id)
        assert (held.state, held.state_reason, held.credential_generation, held.expires_at, held.session_created_at) == (
            orders.ACTIVE,
            None,
            before.credential_generation,
            before.expires_at,
            before.session_created_at,
        ), "neither the removal nor the grant writes to the order; marking it as waiting is the worker's"


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_removal_holds_the_accounts_orders_in_every_organization_and_nobody_elses(
    people, there, read, caplog, factor
) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    prove, _, removal = FACTORS[factor]
    async with client() as writer, client() as viewer, client() as admin:
        await prove(writer, people)
        await sign_in(viewer, people.viewer)
        await sign_in(admin, people.admin)
        at_home, theirs = await keep(writer), await keep(viewer)
        await switch(writer, there)
        elsewhere = await keep(writer)
        row = await the_order(elsewhere, there)
        assert (row.tenant_id, row.home_tenant_id) == (there, HOME)

        async with running(elsewhere, there) as far, running(theirs) as other:
            assert await reads(far, read) and await reads(other, read)
            await remove(admin, people, removal)
            # The mark is on the account, at its home. The order in the other organization is held by it too.
            assert await read(far, "/api/devices", pageSize=1) == 401 and ended(far, caplog, "session_ended")
            assert await reads(other, read), "another person's order is not this account's"
        assert await not_started(at_home) == "session_ended"
        assert await not_started(elsewhere, there) == "session_ended"
        async with running(theirs) as other:
            assert await reads(other, read)
        async with session_for_tenant(HOME) as db:
            others = select(Account.sessions_ended_at).where(Account.id.in_([people.viewer_id, people.admin_id]))
            assert list(await db.scalars(others)) == [None, None], "nobody else's account is marked"


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_renewal_from_a_new_sign_in_lifts_the_hold_and_a_second_removal_holds_it_again(
    people, orders_on, read, factor
) -> None:
    prove, _, removal = FACTORS[factor]
    async with client() as writer, client() as admin, client() as again, client() as third, client() as fourth:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        # A run made before the removal, which asks for nothing until after the renewal.
        async with running(order_id) as made_before:
            await remove(admin, people, removal)
            assert await not_started(order_id) == "session_ended"
            first, _ = await marked(people)

            # The author signs in again, with the password, and renews: the order stands in for that sign-in now.
            await sign_in(again, people.asker)
            await renew(again, order_id)
            renewed = await the_order(order_id)
            assert renewed.session_created_at == await made_at(again) and renewed.session_created_at > first
            assert renewed.auth_method == "password"
            async with running(order_id) as grant:
                assert await reads(grant, read)
            # The removal moved no generation, so the renewal ends no run: one made before the removal that
            # had not asked yet reads on for what is left of its time (docs/auth-design.md §4.11).
            assert await reads(made_before, read)

        # The author sets a factor up again, and an administrator removes it again: that ends the sign-in
        # the order was renewed from, and the order is held as it was the first time.
        await prove(third, people)
        await remove(admin, people, removal)
        assert (await again.get("/api/auth/me")).status_code == 401
        assert (await marked(people))[0] > first
        assert await not_started(order_id) == "session_ended"
        await sign_in(fourth, people.asker)
        await renew(fourth, order_id)
        async with running(order_id) as grant:
            assert await reads(grant, read)


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_renewal_from_a_session_the_removal_ended_does_not_lift_the_hold(people, orders_on, read, factor) -> None:
    """A press the sign-in passed a moment before the removal, which writes a moment after it. The
    order takes when its session was made and never the time of the press, so that renewal leaves
    the order held, and an order kept by such a press is held from its first run."""
    prove, _, removal = FACTORS[factor]
    async with client() as writer, client() as admin:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        who, where = await author(writer)  # as a route is handed them, before the removal
        async with session_for_tenant(where) as db:
            another_run = await an_answered_run(db, who.account_id)
        await remove(admin, people, removal)
        ended_at, _ = await marked(people)

        async with session_for_tenant(where) as db:
            await orders.renew(db, order_id, who)
            late = (await orders.keep(db, another_run, who)).id
        renewed, kept_late = await the_order(order_id), await the_order(late)
        assert renewed.renewed_at > ended_at and kept_late.created_at > ended_at, "both were written after the removal"
        assert renewed.session_created_at == kept_late.session_created_at == who.session_created_at <= ended_at
        assert await not_started(order_id) == "session_ended"
        assert await not_started(late) == "session_ended"


async def test_the_hold_reaches_every_session_the_removal_ended_whatever_the_clock_did(people, orders_on, read) -> None:
    """The server's clock was ahead when the author signed in and has been set back since, so the
    session the order was kept from carries a time later than the removal's own. The mark is the
    latest moment any ended session was made, so that order is held, at the mark as before it; and
    a later removal, made when the ended rows are gone, does not move the mark back."""
    prove, _, removal = FACTORS["an authenticator code"]
    ahead = datetime.now(UTC) + timedelta(hours=1)
    async with client() as writer, client() as admin, client() as again:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        await change(update(UserSession).where(UserSession.account_id == people.asker_id).values(created_at=ahead))
        order_id = await keep(writer)
        assert (await the_order(order_id)).session_created_at == ahead

        await remove(admin, people, removal)
        first, _ = await marked(people)
        assert first == ahead, "the latest moment an ended session was made, not the removal's own time"
        assert await not_started(order_id) == "session_ended"

        # A day on, the hourly cleanup has removed the ended rows. The author sets a factor up again and it is removed again.
        await change(delete(UserSession).where(UserSession.account_id == people.asker_id))
        await prove(again, people)
        assert await made_at(again) < ahead
        await remove(admin, people, removal)
        assert (await marked(people))[0] == first, "the mark never moves back"
        assert await not_started(order_id) == "session_ended"


async def test_a_removal_holds_an_order_whose_own_session_is_long_gone(people, orders_on, read) -> None:
    """The order was kept from a session that has since ended and been purged, and the author's
    other session is older than that one. The removal's own time is in the mark, so the order is
    held though no session row left on the account is as late as the order's."""
    prove, _, removal = FACTORS["a passkey"]
    async with client() as elder, client() as writer, client() as admin:
        await prove(elder, people)  # signed in first, and still signed in when the passkeys are removed
        await sign_in(writer, people.asker)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        kept_from = await made_at(writer)
        assert await made_at(elder) < kept_from
        # The author signs out there, and a day on the hourly cleanup removes the row. Here it is removed at once.
        assert (await writer.post("/api/auth/logout")).status_code == 204
        await change(delete(UserSession).where(UserSession.account_id == people.asker_id, UserSession.revoked_at.is_not(None)))
        async with running(order_id) as grant:
            assert await reads(grant, read), "a sign-out is not a removal: the order runs on"

        await remove(admin, people, removal)
        assert (await marked(people))[0] > kept_from
        assert await not_started(order_id) == "session_ended"


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_removal_leaves_the_accounts_api_tokens_and_its_generation_as_they_were(people, orders_on, factor) -> None:
    prove, _, removal = FACTORS[factor]
    token = {"Authorization": "Bearer " + await minted(people.asker_id, ["device:read"])}

    async def tokens() -> list[tuple]:
        async with session_for_tenant(HOME) as db:
            table = ApiToken.__table__
            rows = await db.execute(select(table.c.id, table.c.revoked_at, table.c.credential_generation, table.c.expires_at))
            return [tuple(row) for row in rows]

    async with client() as writer, client() as admin, client() as api:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        assert (await api.get("/api/devices", params={"pageSize": 1}, headers=token)).status_code == 200
        before, (_, generation) = await tokens(), await marked(people)

        await remove(admin, people, removal)
        assert await not_started(order_id) == "session_ended"
        # A token is not a sign-in. The removal ends the sessions and holds the orders, and the token reads as before.
        assert (await api.get("/api/devices", params={"pageSize": 1}, headers=token)).status_code == 200
        assert await tokens() == before and (await marked(people))[1] == generation


async def test_a_persons_own_run_is_as_before_after_a_removal(people, read, caplog) -> None:
    """The mark is an order's to read. A person's run stands on its own session's row, as it did:
    one in flight ends with the removal, in a person's words, and one asked from a new sign-in
    reads, even where a clock set back has left the mark later than that sign-in."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    prove, _, removal = FACTORS["a passkey"]
    ahead = datetime.now(UTC) + timedelta(hours=1)
    async with client() as writer, client() as admin, client() as again:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        await change(update(UserSession).where(UserSession.account_id == people.asker_id).values(created_at=ahead))
        async with a_run(writer) as asked:
            assert await reads(asked, read)
            await remove(admin, people, removal)
            assert await read(asked, "/api/system/version") == 401 and ended(asked, caplog, "session_ended")
            assert last_refusal(caplog) == "agent run's read refused: " + auth._RUN_REFUSALS["session_ended"]
        assert (await marked(people))[0] == ahead

        await sign_in(again, people.asker)
        assert await made_at(again) < ahead, "a sign-in made after the removal, and before the mark"
        async with a_run(again) as asked:
            assert await reads(asked, read), "a person's run was refused by the mark, which is not theirs to answer"


@pytest.mark.parametrize("factor", FACTORS)
async def test_where_the_policy_asks_a_removal_reads_session_ended_and_a_renewal_with_no_factor_second_factor_owed(
    people, orders_on, read, caplog, factor
) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    prove, method, removal = FACTORS[factor]
    async with client() as writer, client() as admin, client() as plain, client() as proved:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        async with running(order_id) as grant:
            assert await reads(grant, read)
            await remove(admin, people, removal)
            await set_policy("everyone")
            # Both would refuse it now. The ended sign-in is asked first: its sentence names the removal.
            assert await read(grant, "/api/system/version") == 401 and ended(grant, caplog, "session_ended")
        assert await not_started(order_id) == "session_ended"

        # Renewed from a new sign-in that proved no factor, the hold is lifted and the policy's own word is next.
        await sign_in(plain, people.asker)
        await renew(plain, order_id)
        assert await not_started(order_id) == "second_factor_owed"
        # Renewed from one that proved a factor, it reads.
        await prove(proved, people)
        await renew(proved, order_id)
        assert (await the_order(order_id)).auth_method == method
        async with running(order_id) as grant:
            assert await reads(grant, read)


async def test_the_accounts_own_standing_is_asked_before_the_hold(people, orders_on, read) -> None:
    prove, _, removal = FACTORS["an authenticator code"]
    async with client() as writer, client() as admin, client() as again:
        await prove(writer, people)
        await sign_in(admin, people.admin)
        order_id = await keep(writer)
        await remove(admin, people, removal)
        assert await not_started(order_id) == "session_ended"
        # And the hold is asked before what the account may read: with every read role gone, the word still names the removal.
        await change(delete(AccountRole).where(AccountRole.account_id == people.asker_id))
        assert await not_started(order_id) == "session_ended"
        await change(AccountRole.__table__.insert().values(account_id=people.asker_id, role="admin"))

        # An account that is not active says so, held or not, and one past the order's generation says
        # that. Written on the row: a disable through Accounts stops the order outright, before either is asked.
        asker = Account.id == people.asker_id
        await change(update(Account).where(asker).values(status="disabled"))
        assert await not_started(order_id) == "inactive"
        moved = Account.credential_generation + 1
        await change(update(Account).where(asker).values(status="active", credential_generation=moved))
        assert await not_started(order_id) == "generation"
        # One renewal from a new sign-in answers both: it writes the generation and the session's time again.
        await sign_in(again, people.asker)
        await renew(again, order_id)
        async with running(order_id) as grant:
            assert await reads(grant, read)


async def test_a_persons_own_removal_of_a_passkey_holds_no_order(people, orders_on, read) -> None:
    """My Account removes one's own passkey and ends the sessions it signed in. It marks nothing:
    the order runs on where no policy asks for a second factor, and is refused where one does,
    because its sign-in no longer has the passkey that answered."""
    key = SoftPasskey()

    async def passkey_sign_in(browser: httpx.AsyncClient) -> None:
        options = await browser.post("/api/auth/login/passkey/options")
        answer = {"credential": key.get(options.json()["publicKey"], origin=ORIGIN)}
        assert (await browser.post("/api/auth/login/passkey", json=answer)).status_code == 200
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")

    async with client() as writer, client() as elsewhere:
        await sign_in(elsewhere, people.asker)  # the same person, signed in on another machine
        options = await elsewhere.post("/api/auth/passkeys/options", json={"currentPassword": PASSWORD})
        assert options.status_code == 200, options.text
        credential = key.create(options.json()["publicKey"], origin=ORIGIN)
        added = await elsewhere.post("/api/auth/passkeys", json={"name": "Laptop", "credential": credential})
        assert added.status_code == 201, added.text
        await passkey_sign_in(elsewhere)  # recent proof, for the removal below
        await passkey_sign_in(writer)  # the session that keeps the order is one the passkey signed in
        order_id = await keep(writer)
        assert (await the_order(order_id)).auth_method == "passkey"

        assert (await elsewhere.delete(f"/api/auth/passkeys/{added.json()['id']}")).status_code == 204
        assert (await writer.get("/api/auth/me")).status_code == 401, "the session that kept the order ended with its passkey"
        assert (await marked(people))[0] is None, "a person's own removal marks nothing"
        async with running(order_id) as grant:
            assert await reads(grant, read)
        await set_policy("everyone")
        assert await not_started(order_id) == "second_factor_owed"
