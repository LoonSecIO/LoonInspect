# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""A standing order's grant without a database (#1169): that a grant names a session or an order
and never both, who may make an order's, what its start record says, how long it lasts, and that
nothing a client sends, builds by hand or copies is one.

The order's row and its author's account are stood in here: the two reads the sign-in makes for
an order (`auth.order_facts`, `auth.order_standing`) answer from this file, and the session the
entry opens is never used. `tests/test_run_grant_order_db.py` runs the real reads against
Postgres. A run is started the way the worker will start one: under the system actor for one
organization, which is what a scheduled job for that organization has.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import inspect
import json
import logging
import secrets
import typing
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from app.core import auth, feature_flags, run_grant
from app.core.auth import MCP_DISPATCH_MARKER
from app.core.context import ANONYMOUS, SYSTEM, Actor, reset_actor, set_actor, system_actor_for
from app.core.logging import ContextFilter
from app.core.permissions import ROLE_PERMISSIONS, Permission
from app.core.run_grant import RUN_GRANT_KEY, OrderNotGranted, RunGrant, RunRefused
from app.core.tenancy import get_tenant_id
from app.main import app
from app.mcp.dispatch import Dispatcher
from tests.test_run_grant import (  # noqa: F401
    MARKER_KEY,
    Recorder,
    answered,
    carrying,
    no_run_left_live,
    offers,
    person,
    refusals,
    run_principal,
    trail,
)

SIGNED_OUT = (401, {"detail": "Not authenticated"})
VIEWER_READS = sorted(permission.value for permission in ROLE_PERMISSIONS["viewer"] & run_grant.RUN_PERMISSIONS)


@contextlib.contextmanager
def as_job(organization: uuid.UUID):
    """What a scheduled job for one organization has that a request never does: the system actor for it."""
    token = set_actor(system_actor_for(organization))
    try:
        yield
    finally:
        reset_actor(token)


@contextlib.asynccontextmanager
async def no_database(_organization: uuid.UUID):
    yield None


@pytest.fixture(autouse=True)
def binds_no_organization(monkeypatch: pytest.MonkeyPatch):
    """Every read in this file is refused, or stood in, before the sign-in binds an organization to
    read the database in. One that got that far was judged as something these tests say it is not."""

    async def bound(_db, tenant_id: uuid.UUID) -> None:
        pytest.fail(f"the sign-in went on to read the database, in {tenant_id}")

    monkeypatch.setattr(auth, "act_as_tenant", bound)


@pytest.fixture
def order(monkeypatch: pytest.MonkeyPatch):
    """One order of one organization and its author, whose home is another. `refused` is the word
    the sign-in's reread answers with; None passes it. `roles` is what the author holds now."""
    organization, home = uuid.uuid4(), uuid.uuid4()
    account = SimpleNamespace(id=str(uuid.uuid4()), email=f"author-{secrets.token_hex(4)}@example.com", tenant_id=home)
    row = SimpleNamespace(
        account_id=account.id,
        home_tenant_id=home,
        credential_generation=7,
        # What a row could hold: the viewer's reads, a permission that is not a read, and a word that is none.
        permissions=[*VIEWER_READS, Permission.DEVICE_SYNC.value, "nothing:known"],
    )
    made = SimpleNamespace(
        id=uuid.uuid4(), organization=organization, account=account, row=row, refused=None, roles=frozenset(Permission), asked=[]
    )

    async def facts(_db, order_id: uuid.UUID):
        made.asked.append(get_tenant_id())
        return row if order_id == made.id else None

    async def standing(_db, grant: RunGrant):
        made.asked.append(grant)
        if made.refused is not None:
            return None, frozenset(), made.refused
        return account, grant.permissions & made.roles, None

    monkeypatch.setattr(auth, "order_facts", facts)
    monkeypatch.setattr(auth, "order_standing", standing)
    monkeypatch.setattr(run_grant, "session_for_tenant", no_database)
    return made


@contextlib.asynccontextmanager
async def running(order, run_id: uuid.UUID | None = None):
    """A run of this order, started as the worker will, for as long as the block lasts."""
    try:
        with as_job(order.organization):
            async with run_grant.acting_for_order(order.id, run_id or uuid.uuid4()) as grant:
                yield grant
    except OrderNotGranted as refused:
        pytest.fail(f"the order's run was not started: {refused.reason}")


async def not_started(order, order_id: uuid.UUID | None = None) -> OrderNotGranted:
    with as_job(order.organization), pytest.raises(OrderNotGranted) as refused:
        async with run_grant.acting_for_order(order_id or order.id, uuid.uuid4()):
            pytest.fail("a run started")
    assert run_grant._live == {}
    return refused.value


# --- a session or an order ---------------------------------------------------------------------


async def test_a_grant_that_names_both_or_neither_is_refused_by_the_sign_in_itself(order, caplog) -> None:
    """Neither way of making a grant makes one. One put in the table by hand is still refused, from
    memory, on the one listed route that asks for no permission of its own."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as asked:
        assert (run_grant.stands_on(asked), asked.order_id) == ("session", None)
    async with running(order) as kept:
        assert (run_grant.stands_on(kept), kept.session_id) == ("order", None)

    both = {"order_id": order.id}
    for change in ({"session_id": None}, {"session_id": ""}, both):
        hollow = dataclasses.replace(asked, run_id=uuid.uuid4(), **change)
        assert run_grant.stands_on(hollow) is None
        run_grant._live[hollow.run_id] = hollow
        assert await answered("GET", "/api/system/version", carrying(hollow)) == SIGNED_OUT
        assert run_grant.live(hollow) is None
    # One with nothing to read with is refused at the same step, whichever of the two it names.
    nothing = {"permissions": frozenset()}
    for change in (nothing, nothing | {"session_id": None, "order_id": order.id}):
        empty = dataclasses.replace(asked, run_id=uuid.uuid4(), **change)
        assert run_grant.stands_on(empty) is not None
        run_grant._live[empty.run_id] = empty
        assert await answered("GET", "/api/system/version", carrying(empty)) == SIGNED_OUT
        assert run_grant.live(empty) is None
    assert refusals(caplog) == [("incomplete", True)] * 5
    assert order.asked[2:] == [], "none of them is judged as an order's: the order is not read"


async def test_an_orders_grant_built_by_hand_or_copied_is_not_a_grant(order, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with running(order) as grant:
        built = RunGrant(**{field.name: getattr(grant, field.name) for field in dataclasses.fields(grant)})
        assert built is not grant and built != grant, "equal fields do not make it the same grant"
        named = {"order_id": grant.order_id, "run_id": grant.run_id}
        not_grants = [dataclasses.replace(grant), built, str(grant.order_id), grant.order_id, named, order.row]
        # Were one of these taken for the grant, the order's reread would answer for it. It answers no,
        # so that would show as the run ending, and as another word than the one each is refused with.
        order.refused = "order_ended"
        for offered in not_grants:
            assert await answered("GET", "/api/devices", carrying(offered)) == SIGNED_OUT
        assert run_grant.live(grant) is grant, "a forged grant does not end the real one"
        assert refusals(caplog) == [("not_live", False)] * len(not_grants)
    assert await answered("GET", "/api/devices", carrying(grant)) == SIGNED_OUT, "after its run, a grant is nothing"


async def test_one_run_holds_one_grant_a_persons_or_an_orders(order, trail, monkeypatch: pytest.MonkeyPatch) -> None:
    run_id = uuid.uuid4()
    with run_grant.acting_for(person(), run_id) as asked, as_job(order.organization):
        with pytest.raises(ValueError, match="already holds a grant"):
            async with run_grant.acting_for_order(order.id, run_id):
                pytest.fail("a second grant under one run's id")
        assert run_grant.live(asked) is asked and order.asked == [], "refused before the order is read"
    async with running(order, run_id) as kept:
        with pytest.raises(ValueError, match="already holds a grant"), run_grant.acting_for(person(), run_id):
            pytest.fail("a second grant under one run's id")
        assert run_grant.live(kept) is kept

    # Two starts of one run at the same moment. Both are past the first look before either holds a
    # grant, since the order's reads give way to other tasks; the one that finishes them second is refused.
    reread, checking, both, gate, finish = auth.order_standing, [], asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def held(db, grant: RunGrant):
        checking.append(grant)
        if len(checking) == 2:
            both.set()
        await gate.wait()
        return await reread(db, grant)

    async def one_start() -> RunGrant:
        async with running(order, run_id) as grant:
            await finish.wait()
            return grant

    monkeypatch.setattr(auth, "order_standing", held)
    before = len(trail(order.organization))
    starts = {asyncio.create_task(one_start()), asyncio.create_task(one_start())}
    try:
        await asyncio.wait_for(both.wait(), 5)
        assert run_grant._live == {}, "both are inside their checks, and neither holds a grant yet"
        gate.set()
        refused, going = await asyncio.wait(starts, timeout=1, return_when=asyncio.FIRST_COMPLETED)
        assert len(refused) == 1 and len(going) == 1, "the second start of one run was not refused"
        assert isinstance(next(iter(refused)).exception(), ValueError)
        assert len(run_grant._live) == 1 and len(trail(order.organization)) == before + 1, "one grant, one start record"
    finally:
        gate.set()
        finish.set()
        ended = await asyncio.gather(*starts, return_exceptions=True)
    (granted,) = [grant for grant in ended if isinstance(grant, RunGrant)]
    assert granted.run_id == run_id and run_grant._live == {}


# --- who may make one ----------------------------------------------------------------------------


def test_no_principal_of_any_kind_builds_an_orders_grant(trail) -> None:
    """`acting_for` is the only entry a principal fits, and what it makes names a session. The
    order's entry takes the order's id and the run's and nothing else: no person, account, role or
    permission can be handed to it."""
    with run_grant.acting_for(person(frozenset(Permission)), uuid.uuid4()) as grant:
        assert (run_grant.stands_on(grant), grant.order_id) == ("session", None)
    token = SimpleNamespace(id="tok_1", name="a token", scopes=[])
    for principal in (person(auth_method="api_token", session=None, token=token), run_principal()):
        with pytest.raises(RunRefused), run_grant.acting_for(principal, uuid.uuid4()):
            pytest.fail("a run started")

    entry = inspect.signature(run_grant.acting_for_order)
    assert list(entry.parameters) == ["order_id", "run_id"]
    assert all(parameter.default is inspect.Parameter.empty for parameter in entry.parameters.values())
    hints = typing.get_type_hints(run_grant.acting_for_order.__wrapped__)
    assert (hints["order_id"], hints["run_id"]) == (uuid.UUID, uuid.UUID)


async def test_the_orders_entry_refuses_any_caller_but_a_tenant_job(order, monkeypatch: pytest.MonkeyPatch) -> None:
    def read(*_args):
        pytest.fail("the order was read before the caller was judged")

    monkeypatch.setattr(auth, "order_facts", read)
    monkeypatch.setattr(run_grant, "session_for_tenant", read)
    author, here = order.account, order.organization
    callers = [
        Actor(type="account", id=author.id, label=author.email, tenant_id=here, account_id=author.id),
        Actor(type="api_token", id="tok_1", label=f"{author.email} via token 'a token'", tenant_id=here, account_id=author.id),
        Actor(type=run_grant.ACTOR_TYPE, id=str(uuid.uuid4()), label="a run", tenant_id=here, account_id=author.id),
        ANONYMOUS,
        SYSTEM,  # a job that acts for no one organization
    ]
    for caller in callers:
        token = set_actor(caller)
        try:
            with pytest.raises(OrderNotGranted) as refused:
                async with run_grant.acting_for_order(order.id, uuid.uuid4()):
                    pytest.fail(f"a run started for {caller.type}")
        finally:
            reset_actor(token)
        assert (refused.value.reason, refused.value.detail) == ("not_the_worker", run_grant.NOT_THE_WORKER)
        assert run_grant._live == {}


def test_only_the_worker_names_the_orders_entry() -> None:
    """The entry is the worker's alone. A module that calls it has to be put on this list first."""
    root = Path(run_grant.__file__).resolve().parents[1]
    naming = {path.relative_to(root).as_posix() for path in root.rglob("*.py") if "acting_for_order" in path.read_text()}
    assert "core/run_grant.py" in naming
    assert naming <= {"core/run_grant.py", "agent/worker.py"}, f"the order's entry is named in: {sorted(naming)}"


# --- what it is made from, and its start record ------------------------------------------------


async def test_an_orders_grant_is_made_from_its_row_and_asked_of_the_sign_ins_own_reread(order) -> None:
    order.roles = frozenset({Permission.DEVICE_READ, Permission.CONNECTION_READ, Permission.DEVICE_SYNC})
    async with running(order) as grant:
        where_read, asked = order.asked
        assert where_read == order.organization, "the row is read in the organization the job acts for"
        # What the reread was asked: the row's own values and no other, with the reads cut to the seven.
        assert (asked.order_id, asked.session_id, asked.run_id) == (order.id, None, grant.run_id)
        assert (asked.account_id, asked.home_tenant_id, asked.acting_tenant_id) == (
            order.account.id,
            order.account.tenant_id,
            order.organization,
        )
        assert asked.credential_generation == order.row.credential_generation == 7
        assert sorted(permission.value for permission in asked.permissions) == VIEWER_READS
        # What it holds: the same, the author's email as it stands, and the reads the author still holds.
        assert grant.permissions == {Permission.DEVICE_READ}, "a role the order was not kept with adds nothing"
        assert dataclasses.replace(asked, email=grant.email, permissions=grant.permissions) != grant  # eq is identity
        for field in dataclasses.fields(grant):
            if field.name not in ("email", "permissions"):
                assert getattr(grant, field.name) == getattr(asked, field.name), field.name
        assert grant.email == order.account.email
        assert grant.actor() == Actor(
            type="agent_run",
            id=str(grant.run_id),
            label=f"{order.account.email} via agent run {grant.run_id}",
            tenant_id=order.organization,
            account_id=order.account.id,
        )
    assert get_tenant_id() is None, "the organization the checks read in is not left behind"


async def test_the_start_of_an_orders_run_is_handed_to_the_trail_before_the_grant_exists(order, trail, monkeypatch) -> None:
    run_id, live_at_the_write = uuid.uuid4(), []
    real = run_grant.audit

    def audit(*args, **fields):
        live_at_the_write.append(dict(run_grant._live))
        return real(*args, **fields)

    monkeypatch.setattr(run_grant, "audit", audit)
    async with running(order, run_id) as grant:
        assert live_at_the_write == [{}], "the record is written once, while no grant for the run exists"
        (record,) = trail(order.organization)
        assert trail(order.account.tenant_id) == [], "written to the organization the order reads, not the author's home"
    assert trail(order.organization) == [record], "the end of a run writes nothing here"
    assert (record["action"], record["outcome"], record["tenant_id"]) == ("agent.run.started", "success", str(order.organization))
    # Nobody asked, so the actor is the system's for that organization: never the author, whose act this is not.
    assert (record["actor_type"], record["actor_id"], record["actor_label"]) == ("system", SYSTEM.id, SYSTEM.label)
    assert (record["target_type"], record["target_id"]) == ("agent_run", str(run_id))
    facts = record["metadata"]
    assert facts.keys() == {"order_id", "author_account_id", "author", "permissions", "expires_at", "lifetime_seconds"}
    assert (facts["order_id"], facts["author_account_id"], facts["author"]) == (
        str(order.id),
        order.account.id,
        order.account.email,
    )
    assert facts["permissions"] == VIEWER_READS and facts["lifetime_seconds"] == run_grant.lifetime_seconds()
    assert facts["expires_at"] == grant.expires_at.isoformat().replace("+00:00", "Z") and facts["expires_at"].endswith("Z")
    written = json.dumps(record)
    assert "[REDACTED]" not in written and "session" not in written and "generation" not in written

    # A refused order starts nothing: no record, no grant.
    order.refused = "generation"
    assert (await not_started(order)).reason == "generation"
    assert trail(order.organization) == [record]


async def test_an_orders_grant_lasts_as_long_as_a_persons_and_stops_at_either_clock(order, monkeypatch, caplog) -> None:
    clock = [1000.0]
    monkeypatch.setattr(run_grant, "_now", lambda: clock[0])
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as asked:
        pass
    async with running(order) as grant:
        assert grant.deadline == asked.deadline == 1000.0 + run_grant.lifetime_seconds()
        assert abs((grant.expires_at - asked.expires_at).total_seconds()) <= 1 and grant.expires_at.microsecond == 0
        clock[0] = grant.deadline - 0.001
        # Still judged: an unlisted route is refused for being unlisted, which comes after the clock.
        assert (await answered("GET", "/api/auth/me", carrying(grant)))[0] == 403
        assert run_grant.live(grant) is grant
        clock[0] = grant.deadline
        assert await answered("GET", "/api/devices", carrying(grant)) == SIGNED_OUT
        assert run_grant.live(grant) is None and refusals(caplog) == [("deadline", True)]
    caplog.clear()
    clock[0] = 1000.0
    async with running(order) as grant:
        monkeypatch.setattr(run_grant, "_wall_now", lambda: grant.expires_at)
        assert await answered("GET", "/api/devices", carrying(grant)) == SIGNED_OUT, (
            "the timer stands still; the wall clock does not"
        )
        assert run_grant.live(grant) is None and refusals(caplog) == [("deadline", True)]


# --- carried, refused, and offered ---------------------------------------------------------------


async def test_the_dispatchers_read_serves_a_scope_with_no_asking_request() -> None:
    """The worker has no request to cut a scope from. It hands the dispatcher one it made: a
    request id for the run and nothing else, and the read is whole."""
    inner, grant = Recorder(), object()
    dispatcher = Dispatcher(inner)
    made = {"type": "http", "headers": [(b"x-request-id", b"order-run-1169")]}
    assert await dispatcher.read(made, grant, "GET", "/api/devices", params={"pageSize": 1}) == {}
    (scope,) = inner.scopes
    assert scope[RUN_GRANT_KEY] is grant and scope[MARKER_KEY] is MCP_DISPATCH_MARKER
    assert {key: scope[key] for key in ("type", "http_version", "scheme", "server", "client")} == {
        "type": "http",
        "http_version": "1.1",
        "scheme": "http",
        "server": None,
        "client": None,
    }
    assert (scope["method"], scope["path"], scope["query_string"], scope["state"]) == ("GET", "/api/devices", b"pageSize=1", {})
    assert scope["headers"] == [(b"host", b"localhost"), (b"accept", b"application/json"), (b"x-request-id", b"order-run-1169")]
    await dispatcher.close()


async def test_a_refused_read_of_an_orders_run_logs_the_run_the_order_and_the_next_check(order, caplog) -> None:
    caplog.set_level(logging.WARNING)
    caplog.handler.addFilter(ContextFilter())
    # Every word the reread can answer with has a sentence for an order, and the two that are the order's own are new.
    assert {"order_ended", "setting_off"} <= auth._ORDER_REFUSALS.keys() and not {
        "order_ended",
        "setting_off",
    } & auth._RUN_REFUSALS.keys()
    assert {"inactive", "generation", "membership", "no_permissions", "second_factor_owed"} <= auth._ORDER_REFUSALS.keys()
    assert all("standing order" in sentence for sentence in auth._ORDER_REFUSALS.values())
    assert auth.order_refusal("deadline") == auth._RUN_REFUSALS["deadline"], (
        "a word with no sentence of the order's keeps the run's"
    )

    # In flight: the order's sentence, the run as the line's actor, and the order named beside the run.
    async with running(order) as grant:
        order.refused = "setting_off"
        assert await answered("GET", "/api/system/version", carrying(grant)) == SIGNED_OUT
        assert run_grant.live(grant) is None
    (line,) = [record for record in caplog.records if hasattr(record, "run_ended")]
    assert line.getMessage() == "agent run's read refused: " + auth._ORDER_REFUSALS["setting_off"]
    assert (line.reason, line.run_ended, line.run_id) == ("setting_off", True, str(grant.run_id))
    assert (getattr(line, "order_id", None), line.account_id) == (str(order.id), order.account.id)
    assert (line.actor_type, line.actor_label) == ("agent_run", f"{order.account.email} via agent run {grant.run_id}")

    # A person's run has no order, and its line has no such field.
    caplog.clear()
    with run_grant.acting_for(person(), uuid.uuid4()) as asked:
        assert await answered("GET", "/api/devices", {RUN_GRANT_KEY: asked}) == SIGNED_OUT
    (line,) = [record for record in caplog.records if hasattr(record, "run_ended")]
    assert line.reason == "not_dispatched" and not hasattr(line, "order_id")

    # Before a run: one line from the entry, with the word the worker keeps, and no run is named as an actor.
    caplog.clear()
    order.refused = "generation"
    refused = await not_started(order)
    (line,) = [record for record in caplog.records if record.name == "app.core.run_grant"]
    assert (
        line.getMessage()
        == "standing order's run not started: " + auth._ORDER_REFUSALS["generation"]
        == ("standing order's run not started: " + refused.detail)
    )
    assert (line.reason, line.order_id, line.account_id) == ("generation", str(order.id), order.account.id)
    assert uuid.UUID(line.run_id) and line.actor_type == "system"

    # An order the organization does not hold: the same word as one that has ended, and no account to name.
    caplog.clear()
    nobodys = uuid.uuid4()
    assert (await not_started(order, nobodys)).reason == "order_ended"
    (line,) = [record for record in caplog.records if record.name == "app.core.run_grant"]
    assert (line.reason, line.order_id, line.account_id) == ("order_ended", str(nobodys), None)


def test_the_setting_the_grant_reads_is_the_ruled_key() -> None:
    """The registry gains the key with the orders' routes. Until then no organization can turn it
    on; when it does, the key must be this one, or the switch on the page moves nothing here."""
    assert run_grant.ORDER_SETTING == "agent_standing_orders"
    for_orders = {key for key in feature_flags.FEATURE_FLAG_REGISTRY if "order" in key}
    assert for_orders <= {run_grant.ORDER_SETTING}, f"a switch for standing orders under another key: {for_orders}"


def order_offers(grant: RunGrant) -> list[dict]:
    """Every place a client can put an order's id, beside each place it can put a run's."""
    named, run = str(grant.order_id), str(grant.run_id)
    return [
        *offers(grant.run_id),
        *offers(grant.order_id),
        {"headers": {"X-Looninspect-Order": named, "X-Looninspect-Run-Grant": run}},
        {"headers": {"Authorization": f"Order {named}"}},
        {"params": {"order_id": named, "run_id": run}},
        {"json": {"order_id": named, "run_id": run, RUN_GRANT_KEY: {"order_id": named, "run_id": run}}},
    ]


@pytest.mark.parametrize("over", ["the suite's HTTP client", "a real socket"])
async def test_nothing_a_client_sends_is_an_orders_grant(over: str, order) -> None:
    scopes: list[dict] = []

    async def seen(scope, receive, send) -> None:
        if scope["type"] == "http":
            scopes.append(scope)
        await app(scope, receive, send)

    async with running(order) as grant:
        # Were a request of a client's judged as this run's, the order's reread would be asked, and the run ended.
        order.refused = "order_ended"
        server = serving = None
        if over == "a real socket":
            server = uvicorn.Server(
                uvicorn.Config(seen, host="127.0.0.1", port=0, lifespan="off", log_config=None, access_log=False)
            )
            serving = asyncio.create_task(server.serve())
            async with asyncio.timeout(10):
                while not server.started:  # noqa: ASYNC110 — uvicorn sets a flag when it is listening and gives no event
                    await asyncio.sleep(0.01)
            port = server.servers[0].sockets[0].getsockname()[1]
            client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}")
        else:
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seen), base_url="https://looninspect.example.com")
        try:
            async with client:
                for path in ("/api/devices", "/api/system/version"):
                    for offer in order_offers(grant):
                        client.cookies.clear()
                        for name, value in offer.pop("cookies", {}).items():
                            client.cookies.set(name, value)
                        response = await client.request("GET", path, **offer)
                        assert (response.status_code, response.json()) == SIGNED_OUT, offer
        finally:
            if server is not None:
                server.should_exit = True
                async with asyncio.timeout(10):
                    await serving
        assert len(scopes) == 2 * len(order_offers(grant))
        for scope in scopes:
            # What a server puts in a scope is its own; what a client sent is bytes inside `headers`,
            # `query_string` and the body. No scope has either key, so no request was judged as a run.
            assert RUN_GRANT_KEY not in scope and MARKER_KEY not in scope
            assert not any(isinstance(value, RunGrant) or value is MCP_DISPATCH_MARKER for value in scope.values())
        assert run_grant.live(grant) is grant, "and nothing a client sent ended the run either"
        assert len(order.asked) == 2, "the order was read to make the grant, and for no request a client sent"
