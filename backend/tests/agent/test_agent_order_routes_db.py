# ruff: noqa: F811 — imported fixtures are injected by pytest.
"""The standing orders' routes on Postgres (#1169), row-level security on, in two organizations:
real people sign in and keep, list, renew, read findings and delete, and an administrator lists
and stops, each through the application's own routes.

How a row is made. An order: by `POST /api/agent/orders`, from a question asked of a stand-in
model server or from a run made by `tests/agent/test_agent_orders_db.py`'s `answered`, which goes
through `runs.start` and `runs.finish` and is held to a run's shape by a test there. A finding: by
`findings.record`, the call the worker will make. The switch: by its own PATCH route in the tests
about it; the fixture writes the row, and one test holds the two to be one thing. The people and
the second organization are `tests/test_run_grant_db.py`'s, and removing an account removes its
runs, its orders and their findings. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi.routing import iter_route_contexts
from sqlalchemy import delete, select, text, update

from app.agent import findings, orders, run
from app.agent import runs as agent_runs
from app.api import agent_orders as routes
from app.core import run_grant
from app.core.audit import AuditAction, audit_path_for
from app.core.auth import MFA_ENROLMENT_REQUIRED
from app.core.database import session_for_tenant
from app.core.feature_flags import (
    AGENT_FLAG,
    AGENT_STANDING_ORDERS_FLAG,
    AI_FEATURES_FLAG,
    FEATURE_FLAG_REGISTRY,
    WITHHELD_FLAGS,
)
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.main import app
from app.models.schema import (
    Account,
    AccountRole,
    AccountTenant,
    AgentFinding,
    AgentOrder,
    AgentRun,
    ApiToken,
    AuthIdentity,
    DataSharingSettings,
    FeatureFlag,
    LoginAttempt,
    MdmConnection,
    UserSession,
)
from tests.agent.test_agent_findings_db import FINANCE, OLD_MACS, _counted, _ran, _read_with
from tests.agent.test_agent_order_routes import LISTED_KEYS, ORDER_KEYS, SEVEN
from tests.agent.test_agent_orders_db import QUESTION, RAN, READS, SERIAL, answered, ended
from tests.agent.test_agent_route_db import (
    CONNECTION,
    MODEL,
    Server,
    _consent,
    _ended,
    _stands_in,
    _switch,
    ready,  # noqa: F401
    signed_in,
)
from tests.agent.test_agent_route_db import HOME as AT_HOME
from tests.agent.test_agent_route_db import QUESTION as ASKED
from tests.agent.test_agent_run import answer as answers_with
from tests.agent.test_agent_run import asks, says
from tests.test_run_grant import answered as sent
from tests.test_run_grant import carrying, no_run_left_live  # noqa: F401
from tests.test_run_grant_db import (  # noqa: F401
    NEW,
    PASSWORD,
    SIGNED_OUT,
    a_run,
    change,
    client,
    minted,
    people,
    second,
    set_policy,
    sign_in,
    trail,
)
from tests.test_run_grant_order_db import FACTORS, made_at, marked, not_started, remove, running, switch, the_order, with_a_code

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

HOME = OPERATIONAL_TENANT_ID
ORDERS = "/api/agent/orders"
KEY = AGENT_STANDING_ORDERS_FLAG
NEEDS = (KEY, AGENT_FLAG, AI_FEATURES_FLAG)
NEXT_SERIAL = "SYNENG008"
MARK = "ZQ-ORDER-MARKER"
NO_STORE = "no-store"
# How long a test waits for a request that should be on its way, on a runner with other work. No passing run waits it out.
PATIENCE = 60


def _refusal(word: str) -> tuple[int, dict[str, str]]:
    status, sentence = routes.REFUSALS[word]
    return status, {"detail": sentence, "reason": word}


def _said(response: httpx.Response) -> tuple[int, Any]:
    return response.status_code, response.json() if response.content else None


def _wire(word: str) -> bytes:
    """A refusal's body as it is sent, byte for byte."""
    return json.dumps(_refusal(word)[1], separators=(",", ":"), ensure_ascii=False).encode()


def _at(moment: str) -> datetime:
    return datetime.fromisoformat(moment)


# --- The organizations and the people -------------------------------------------------------------


@pytest.fixture
def offered(monkeypatch):
    """The orders' switch as a registry key, which it is not in the build as it ships (`WITHHELD_FLAGS`)."""
    monkeypatch.setitem(FEATURE_FLAG_REGISTRY, KEY, WITHHELD_FLAGS[KEY])


@pytest_asyncio.fixture(loop_scope="session")
async def on(people, offered):
    """The operational organization with everything a keep needs on: the orders' switch, the
    agent's, AI features and the AI-inference consent. No card: no route here calls a model. An
    order a stopped run of this file left goes first, so the limits have room."""
    await change(delete(AgentOrder).where(AgentOrder.author_label.like("run-grant-%")))
    for key in NEEDS:
        await _switch(key, True)
    await _consent(True)
    try:
        yield people
    finally:
        for key in NEEDS:
            await _switch(key, False)
        await _consent(False)


@pytest_asyncio.fixture(loop_scope="session")
async def there(second, on):
    """The second organization with the same four on. Its orders, runs and switches go before it does."""
    for key in NEEDS:
        await _switch(key, True, second)
    await _consent(True, second)
    try:
        yield second
    finally:
        async with session_for_tenant(second) as db:
            for model in (AgentFinding, AgentOrder, AgentRun, FeatureFlag, DataSharingSettings):
                await db.execute(delete(model))
            await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def fourth(people):
    """One more person at home, a viewer, made as the others are and removed the same way: an
    organization's limit is more than three people can reach."""
    from app.core.bootstrap import create_account

    email = f"run-grant-fourth-{uuid.uuid4().hex[:10]}@example.com"
    async with session_for_tenant(HOME) as db:
        account, _ = await create_account(db, email=email, display_name=email, password=PASSWORD, roles=("viewer",))
        await db.commit()
    try:
        yield SimpleNamespace(email=email, id=account.id)
    finally:
        async with session_for_tenant(HOME) as db:
            for model in (UserSession, ApiToken, AccountTenant, AuthIdentity, AccountRole):
                await db.execute(delete(model).where(model.account_id == account.id))
            await db.execute(delete(Account).where(Account.id == account.id))
            await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
            await db.commit()


# --- What the tests do and read -------------------------------------------------------------------


async def _run(account_id: str, tenant_id: uuid.UUID = HOME, **how: Any) -> str:
    """An answered run of the person's in that organization, as a run returns one: its id."""
    async with session_for_tenant(tenant_id) as db:
        return str(await answered(db, account_id, **how))


async def _keep(browser: httpx.AsyncClient, account_id: str, tenant_id: uuid.UUID = HOME, **how: Any) -> dict:
    """An order kept through the route from a new answered run of the person's: the route's answer."""
    kept = await browser.post(ORDERS, json={"runId": await _run(account_id, tenant_id, **how)})
    assert kept.status_code == 201, kept.text
    return kept.json()


async def _record(order_id: str, run_id: str | uuid.UUID, tenant_id: uuid.UUID = HOME) -> findings.Recorded | None:
    """What the worker will call when an order's run has ended."""
    async with session_for_tenant(tenant_id) as db:
        return await findings.record(db, uuid.UUID(order_id), uuid.UUID(str(run_id)))


async def _differs(order: dict, account_id: str, value: str = NEXT_SERIAL, tenant_id: uuid.UUID = HOME) -> str:
    """The order's next run answers with another value, and it is recorded: the run's id."""
    run_id = await _run(account_id, tenant_id, value=value, call=2)
    assert (await _record(order["id"], run_id, tenant_id)).finding is not None
    return run_id


def _columns(row: Any) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


async def _held(tenant_id: uuid.UUID = HOME) -> tuple[list[dict], list[dict]]:
    """Every order and every finding the organization holds, whoever's, each column of each."""
    async with session_for_tenant(tenant_id) as db:
        kept = await db.scalars(select(AgentOrder).order_by(AgentOrder.id))
        found = await db.scalars(select(AgentFinding).order_by(AgentFinding.id))
        return [_columns(row) for row in kept], [_columns(row) for row in found]


def _written(tenant_id: uuid.UUID = HOME) -> list[dict]:
    """The organization's audit records of standing orders, as written to disk, in order."""
    path = audit_path_for(str(tenant_id))
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    return [row for row in rows if row["action"].startswith("agent.order.")]


def _records(order_id: str, tenant_id: uuid.UUID = HOME) -> list[tuple[str, dict]]:
    return [(row["action"], row) for row in _written(tenant_id) if row["target_id"] == order_id]


def _seven(order_id: Any, run_id: Any) -> list[tuple[str, str, dict | None]]:
    """A request for each of the seven routes, naming this order and this run."""
    return [
        ("POST", ORDERS, {"runId": str(run_id)}),
        ("GET", ORDERS, None),
        ("GET", f"{ORDERS}/all", None),
        ("POST", f"{ORDERS}/{order_id}/renew", None),
        ("DELETE", f"{ORDERS}/{order_id}", None),
        ("GET", f"{ORDERS}/{order_id}/findings", None),
        ("POST", f"{ORDERS}/{order_id}/stop", None),
    ]


async def _each(browser: httpx.AsyncClient, order_id: Any, run_id: Any, **headers: str) -> list[httpx.Response]:
    asked = _seven(order_id, run_id)
    return [await browser.request(method, path, json=body, headers=headers or None) for method, path, body in asked]


async def test_the_seven_requests_these_tests_send_are_the_seven_routes_the_application_serves() -> None:
    served = sorted(
        (method, context.path)
        for context in iter_route_contexts(app.routes)
        if context.path.startswith(ORDERS)
        for method in context.methods
    )
    assert sorted((method, path) for method, path, _ in _seven("{order_id}", uuid.uuid4())) == served == SEVEN


# --- A. The whole path ---------------------------------------------------------------------------


async def test_a_person_asks_keeps_lists_renews_reads_findings_and_deletes(ready, offered, monkeypatch) -> None:
    """From a real question to a deleted order. The model server is the only stand-in."""
    await _switch(KEY, True)
    try:
        active = {"kind": "value", "cites": {"call": 1, "record": CONNECTION, "field": "isActive"}, "says": "false"}
        _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answers_with(active))))
        async with signed_in(ready.asker) as asker:
            asked = await asker.post("/api/agent/runs", json={"question": ASKED}, headers=AT_HOME)
            assert asked.status_code == 202, asked.text
            first = await _ended(asker, asked.json()["id"])
            assert first["outcome"] == "answered"
            ran = first["trail"][0]["ran"]

            before = datetime.now(UTC)
            kept = await asker.post(ORDERS, json={"runId": first["id"]})
            assert kept.status_code == 201, kept.text
            order = kept.json()
            assert set(order) == ORDER_KEYS
            assert (order["question"], order["state"], order["fromRunId"]) == (ASKED, "active", first["id"])
            assert (order["stateReason"], order["stateLabel"], order["expired"], order["misses"]) == (None, None, False, 0)
            assert (order["renewedAt"], order["lastRunId"], order["lastRunAt"], order["lastOutcome"]) == (None,) * 4
            created = _at(order["createdAt"])
            assert before <= created <= datetime.now(UTC)
            assert (_at(order["expiresAt"]) - created, _at(order["nextRunAt"]) - created) == (orders.LIFE, orders.INTERVAL)
            assert _at(order["lastAnsweredAt"]) == _at(first["endedAt"])

            # The row stands for the session as it was at the press, and holds the run's own answer.
            row = await the_order(uuid.UUID(order["id"]))
            assert (row.account_id, row.author_label) == (ready.asker_id, ready.asker)
            assert (row.tenant_id, row.home_tenant_id) == (HOME, HOME)
            async with session_for_tenant(HOME) as db:
                account = await db.get(Account, ready.asker_id)
                session = await db.scalar(select(UserSession).where(UserSession.account_id == ready.asker_id))
            assert (row.auth_method, row.credential_generation) == (session.auth_method, account.credential_generation)
            assert row.auth_method == "password", "how the session signed in, and never the principal's word for a session"
            assert row.permissions == sorted(permission.value for permission in run_grant.RUN_PERMISSIONS)
            [fact] = row.last_answer
            assert (fact["record"], fact["field"], fact["value"], fact["ran"]) == (CONNECTION, "isActive", False, ran)

            assert _said(await asker.get(ORDERS)) == (200, {"orders": [order]})
            assert _said(await asker.get(f"{ORDERS}/{order['id']}/findings")) == (200, {"findings": []})

            # The fleet changes, the question is asked again, and what the worker will record is recorded.
            await change(update(MdmConnection).where(MdmConnection.name == CONNECTION).values(is_active=True))
            _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answers_with(active | {"says": "true"}))))
            again = await asker.post("/api/agent/runs", json={"question": ASKED}, headers=AT_HOME)
            second_run = await _ended(asker, again.json()["id"])
            assert second_run["outcome"] == "answered", second_run
            recorded = await _record(order["id"], second_run["id"])
            assert recorded.outcome == "answered" and recorded.finding is not None

            shown = await asker.get(f"{ORDERS}/{order['id']}/findings")
            assert shown.status_code == 200, shown.text
            [finding] = shown.json()["findings"]
            assert finding == {
                "id": str(recorded.finding),
                "createdAt": finding["createdAt"],
                "withheld": None,
                "kind": "changed",
                "runId": second_run["id"],
                "changes": [
                    {
                        "tool": "list_connections",
                        "record": CONNECTION,
                        "field": "isActive",
                        "how": "changed",
                        "before": [{"value": False, "ran": ran, "coverage": {}}],
                        "after": [{"value": True, "ran": second_run["trail"][0]["ran"], "coverage": {}}],
                    }
                ],
                "provider": "openai_compatible",
                "model": MODEL,
                "tools": ["list_connections"],
            }
            [listed] = (await asker.get(ORDERS)).json()["orders"]
            assert (listed["lastRunId"], listed["lastOutcome"]) == (second_run["id"], "answered")
            assert listed["lastOutcomeLabel"] == agent_runs.LABELS["answered"]
            assert _at(listed["lastAnsweredAt"]) == _at(second_run["endedAt"])

            renewed = await asker.post(f"{ORDERS}/{order['id']}/renew")
            assert renewed.status_code == 200, renewed.text
            again_kept = renewed.json()
            assert _at(again_kept["expiresAt"]) - _at(again_kept["renewedAt"]) == orders.LIFE
            assert _at(again_kept["renewedAt"]) > created
            same = set(ORDER_KEYS) - {"renewedAt", "expiresAt"}
            assert {key: again_kept[key] for key in same} == {key: listed[key] for key in same}

            gone = await asker.delete(f"{ORDERS}/{order['id']}")
            assert (gone.status_code, gone.content) == (204, b"")
            assert _said(await asker.get(ORDERS)) == (200, {"orders": []})
            assert _said(await asker.get(f"{ORDERS}/{order['id']}/findings")) == _refusal("no_order")
            assert await _held() == ([], []), "the order went, and its findings with it"
        assert [action for action, _ in _records(order["id"])] == [
            *("agent.order.created", "agent.order.renewed", "agent.order.deleted")
        ], "its keep, its renewal and its end, in the order they happened"
    finally:
        await change(update(MdmConnection).where(MdmConnection.name == CONNECTION).values(is_active=False))
        await _switch(KEY, False)


async def test_the_switch_turned_on_through_its_own_route_is_the_one_the_grant_reads(on) -> None:
    await _switch(KEY, False)  # as an organization starts: no row
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer:

        async def switch_is() -> dict:
            [entry] = [flag for flag in (await asker.get("/api/feature-flags")).json() if flag["key"] == KEY]
            return entry

        assert await switch_is() == {**await switch_is(), "label": "Standing orders", "enabled": False}
        run_id = await _run(on.asker_id)
        assert _said(await asker.post(ORDERS, json={"runId": run_id})) == _refusal("orders_off")
        # Turning it on is the administrator's: the page's own route, with its own permission.
        assert (await viewer.patch(f"/api/feature-flags/{KEY}", json={"enabled": True})).status_code == 403
        assert (await switch_is())["enabled"] is False
        turned = await asker.patch(f"/api/feature-flags/{KEY}", json={"enabled": True})
        assert turned.status_code == 200 and turned.json()["enabled"] is True

        order = (await asker.post(ORDERS, json={"runId": run_id})).json()
        assert order["fromRunId"] == run_id, order
        async with running(uuid.UUID(order["id"])) as grant:  # the grant reads the row that route wrote
            assert grant.order_id == uuid.UUID(order["id"])

        assert (await asker.patch(f"/api/feature-flags/{KEY}", json={"enabled": False})).json()["enabled"] is False
        assert await not_started(uuid.UUID(order["id"])) == "setting_off"
        assert _said(await asker.post(f"{ORDERS}/{order['id']}/renew")) == _refusal("orders_off")
        assert _said(await asker.post(ORDERS, json={"runId": await _run(on.asker_id)})) == _refusal("orders_off")

        # The row this file's fixture writes is that same row: the page shows it on, and both read it.
        await _switch(KEY, True)
        assert (await switch_is())["enabled"] is True
        assert (await asker.post(f"{ORDERS}/{order['id']}/renew")).status_code == 200
        async with running(uuid.UUID(order["id"])):
            pass
    updated = [row for row in trail(HOME, AuditAction.FEATURE_FLAG_UPDATED) if row["target_id"] == KEY]
    assert [row["metadata"]["enabled"] for row in updated[-2:]] == [True, False]


# --- B. The switch -------------------------------------------------------------------------------


async def test_the_build_as_it_ships_lists_no_switch_for_standing_orders_and_sets_none(on, monkeypatch) -> None:
    await _switch(KEY, False)  # no row
    monkeypatch.delitem(FEATURE_FLAG_REGISTRY, KEY)
    records = _written()
    async with signed_in(on.asker) as asker:
        listed = {flag["key"] for flag in (await asker.get("/api/feature-flags")).json()}
        assert AGENT_FLAG in listed and KEY not in listed
        turned = await asker.patch(f"/api/feature-flags/{KEY}", json={"enabled": True})
        assert _said(turned) == (404, {"detail": "Unknown feature flag"})
    async with session_for_tenant(HOME) as db:
        assert await db.scalar(select(FeatureFlag.key).where(FeatureFlag.key == KEY)) is None
    assert _written() == records, "a refused switch left a record"


@pytest.mark.parametrize("off", ["no row", "a row that says off", "a row that says on, withheld"])
async def test_with_standing_orders_off_keep_and_renew_answer_409_and_the_other_five_answer(on, monkeypatch, off) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer:
        mine = await _keep(asker, on.asker_id)
        await _differs(mine, on.asker_id)
        theirs = await _keep(viewer, on.viewer_id)
        fresh = await _run(on.asker_id)

        if off == "a row that says on, withheld":  # the build as it ships, over a row an earlier build stored
            monkeypatch.delitem(FEATURE_FLAG_REGISTRY, KEY)
        else:
            await _switch(KEY, False)
        if off == "a row that says off":
            async with session_for_tenant(HOME) as db:
                db.add(FeatureFlag(key=KEY, enabled=False))
                await db.commit()
        before, records = await _held(), _written()

        kept = await asker.post(ORDERS, json={"runId": fresh})
        renewed = await asker.post(f"{ORDERS}/{mine['id']}/renew")
        assert _said(kept) == _said(renewed) == _refusal("orders_off")
        assert kept.status_code == 409
        assert (await _held(), _written()) == (before, records), "a refused keep or renewal wrote something"

        # What is kept is still read, by its author and by an administrator.
        listed = await asker.get(ORDERS)
        assert listed.status_code == 200, "a person's own list reads no switch"
        assert [order["id"] for order in listed.json()["orders"]] == [mine["id"]]
        [finding] = (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()["findings"]
        assert finding["kind"] == "changed"
        everyone = await asker.get(f"{ORDERS}/all")
        assert everyone.status_code == 200 and {row["id"] for row in everyone.json()["orders"]} == {mine["id"], theirs["id"]}
        # And still stopped and deleted.
        stopped = await asker.post(f"{ORDERS}/{theirs['id']}/stop")
        assert (stopped.status_code, stopped.json()["state"]) == (200, "stopped")
        assert (await asker.delete(f"{ORDERS}/{mine['id']}")).status_code == 204
        assert [row["id"] for row in (await _held())[0]] == [uuid.UUID(theirs["id"])]


async def test_keep_and_renew_need_the_agent_ai_features_and_the_consent_each_with_its_word(on) -> None:
    async def turn(what: str, to: bool) -> None:
        await (_consent(to) if what == "the consent" else _switch(what, to))

    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        await _differs(mine, on.asker_id)
        fresh = await _run(on.asker_id)

        async def pressed() -> list[tuple[int, Any]]:
            return [
                _said(await asker.post(ORDERS, json={"runId": fresh})),
                _said(await asker.post(f"{ORDERS}/{mine['id']}/renew")),
            ]

        for lacking, word in ((AGENT_FLAG, "agent_off"), (AI_FEATURES_FLAG, "ai_off"), ("the consent", "ai_off")):
            await turn(lacking, False)
            before, records = await _held(), _written()
            assert await pressed() == [_refusal(word)] * 2, lacking
            assert (await _held(), _written()) == (before, records), f"refused for {lacking}, and something was written"
            # The other five read none of it.
            assert (await asker.get(ORDERS)).status_code == 200
            assert len((await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()["findings"]) == 1
            assert (await asker.get(f"{ORDERS}/all")).status_code == 200
            await turn(lacking, True)

        # Asked in one order: the orders' own switch, then the agent's, then AI.
        for off in (AI_FEATURES_FLAG, AGENT_FLAG, KEY):
            await turn(off, False)
        for word, then_on in (("orders_off", KEY), ("agent_off", AGENT_FLAG), ("ai_off", AI_FEATURES_FLAG)):
            assert await pressed() == [_refusal(word)] * 2
            await turn(then_on, True)

        # With all four on again both presses pass, so each refusal above was its switch's.
        assert [status for status, _ in await pressed()] == [201, 200]


async def test_turning_the_switch_off_and_on_changes_no_order_and_no_finding(on) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer:
        mine = await _keep(asker, on.asker_id)
        await _differs(mine, on.asker_id)
        await _keep(viewer, on.viewer_id)
        before, records = await _held(), _written()
        mine_listed, their_listed = (await asker.get(ORDERS)).json(), (await viewer.get(ORDERS)).json()
        found = (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()

        for enabled in (False, True):
            turned = await asker.patch(f"/api/feature-flags/{KEY}", json={"enabled": enabled})
            assert turned.status_code == 200
            assert await _held() == before, "the switch moved a row: off deletes nothing and the 30 days keep counting"
            assert ((await asker.get(ORDERS)).json(), (await viewer.get(ORDERS)).json()) == (mine_listed, their_listed)
            assert (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json() == found
        assert _written() == records, "turning the switch wrote an order's record"


# --- C. Who --------------------------------------------------------------------------------------


async def test_a_personal_api_token_is_refused_on_each_of_the_seven(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
    fresh = await _run(on.asker_id)
    everything = sorted({*READS, "feature-flag:write", "connection:read"})
    token = await minted(on.asker_id, everything, name="a personal token")
    before, records = await _held(), _written()
    async with client() as caller:
        caller.headers["Authorization"] = f"Bearer {token}"
        assert (await caller.get("/api/devices", params={"pageSize": 1})).status_code == 200, "the token is good elsewhere"
        # The reads on their own first: they are what would answer a token that got past the session check.
        reads = [await caller.get(path) for path in (ORDERS, f"{ORDERS}/all", f"{ORDERS}/{mine['id']}/findings")]
        assert [_said(answer) for answer in reads] == [_refusal("not_a_session")] * 3
        refused = await _each(caller, mine["id"], fresh)
    assert [_said(answer) for answer in refused] == [_refusal("not_a_session")] * 7
    assert all(answer.headers.get("cache-control") == NO_STORE for answer in refused)
    assert (await _held(), _written()) == (before, records)
    denied = [row for row in trail(HOME, "authz.denied") if row["metadata"].get("reason") == "session_only"]
    assert [(row["metadata"]["method"], row["target_id"]) for row in denied[-7:]] == [
        (method, path) for method, path, _ in _seven(mine["id"], fresh)
    ], "each is the product's own refusal of a token, with its record"


async def test_an_mcp_connections_credential_is_refused_on_each(on) -> None:
    """A credential made for an MCP client is good at the MCP endpoint and nowhere else. The sign-in
    check refuses it before any of these routes runs, so its answer is that check's own."""
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
    fresh = await _run(on.asker_id)
    token = await minted(on.asker_id, ["mcp:connect", "device:read"], name="an MCP client")
    before, records = await _held(), _written()
    async with client() as caller:
        caller.headers["Authorization"] = f"Bearer {token}"
        refused = await _each(caller, mine["id"], fresh)
    not_here = (403, {"detail": "MCP connection credentials can only be used through the MCP endpoint."})
    assert [_said(answer) for answer in refused] == [not_here] * 7, "no word of these routes' own"
    assert (await _held(), _written()) == (before, records)


async def test_a_session_that_owes_its_second_factor_is_refused_on_each_by_the_sign_in_check(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        fresh = await _run(on.asker_id)
        before, records = await _held(), _written()
        await set_policy("everyone")
        try:
            refused = await _each(asker, mine["id"], fresh)
        finally:
            await set_policy("off")
        assert [_said(answer) for answer in refused] == [(403, {"detail": MFA_ENROLMENT_REQUIRED})] * 7
        assert (await _held(), _written()) == (before, records)
        assert (await asker.get(ORDERS)).status_code == 200, "and with the policy off again the session reads"


async def test_a_signed_out_caller_reaches_none_of_the_seven(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
    fresh = await _run(on.asker_id)
    before = await _held()
    async with client() as nobody:
        refused = await _each(nobody, mine["id"], fresh)
    assert [_said(answer) for answer in refused] == [(401, SIGNED_OUT)] * 7
    assert await _held() == before


async def test_each_write_without_its_csrf_token_is_refused_and_writes_nothing(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        fresh = await _run(on.asker_id)
        before, records = await _held(), _written()
        writes = [asked for asked in _seven(mine["id"], fresh) if asked[0] != "GET"]
        assert len(writes) == 4
        held_token = asker.headers.pop("X-CSRF-Token")
        try:
            for token in (None, "not-the-sessions-token"):
                headers = {"X-CSRF-Token": token} if token else None
                for method, path, body in writes:
                    refused = await asker.request(method, path, json=body, headers=headers)
                    assert _said(refused) == (403, {"detail": "Invalid CSRF token"}), f"{method} {path} with {token!r}"
            assert (await _held(), _written()) == (before, records)
        finally:
            asker.headers["X-CSRF-Token"] = held_token
        assert (await asker.post(f"{ORDERS}/{mine['id']}/renew")).status_code == 200, "with its token the same press passes"


async def test_a_page_of_another_organization_touches_nothing(on, second) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        fresh = await _run(on.asker_id)
        before, records = await _held(), _written()
        refused = await _each(asker, mine["id"], fresh, **{"X-Expected-Tenant-ID": str(second)})
        assert [_said(answer) for answer in refused] == [_refusal("organization_changed")] * 7
        assert all(answer.headers.get("cache-control") == NO_STORE for answer in refused)
        assert (await _held(), _written()) == (before, records)

        # A page that names the session's own organization, or none, is answered.
        for headers in ({"X-Expected-Tenant-ID": str(HOME)}, None):
            assert [order["id"] for order in (await asker.get(ORDERS, headers=headers)).json()["orders"]] == [mine["id"]]
        named = await asker.post(f"{ORDERS}/{mine['id']}/renew", headers={"X-Expected-Tenant-ID": str(HOME)})
        assert named.status_code == 200


async def test_only_a_holder_of_the_permission_lists_or_stops_every_order(on) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        mine = await _keep(asker, on.asker_id)
        theirs = await _keep(viewer, on.viewer_id)
        before, records = await _held(), _written()

        refused = [
            await viewer.get(f"{ORDERS}/all"),
            await viewer.post(f"{ORDERS}/{mine['id']}/stop"),
            await viewer.post(f"{ORDERS}/{theirs['id']}/stop"),  # not even their own, by this route
            await viewer.post(f"{ORDERS}/{uuid.uuid4()}/stop"),  # and nothing is said of whether an id exists
        ]
        assert [_said(answer) for answer in refused] == [_refusal("not_an_administrator")] * 4
        assert refused[0].status_code == 403
        assert (await _held(), _written()) == (before, records)
        denied = [row for row in trail(HOME, "authz.denied") if row["actor_id"] == on.viewer_id]
        assert [row["metadata"]["missing_permissions"] for row in denied[-4:]] == [["feature-flag:write"]] * 4

        # Another administrator, who kept neither, does both.
        everyone = await admin.get(f"{ORDERS}/all")
        assert everyone.status_code == 200 and {row["id"] for row in everyone.json()["orders"]} == {mine["id"], theirs["id"]}
        assert (await admin.post(f"{ORDERS}/{theirs['id']}/stop")).status_code == 200


async def test_a_runs_grant_reads_no_orders_route(on, caplog) -> None:
    """A run reads through the routes its tools name, and these are not among them: neither a
    person's run nor an order's own reaches an order."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        fresh = await _run(on.asker_id)
        before, records = await _held(), _written()
        async with a_run(asker) as persons, running(uuid.UUID(mine["id"])) as orders_own:
            for grant in (persons, orders_own):
                for method, path, _ in _seven(mine["id"], fresh):
                    status, body = await sent(method, path, carrying(grant))
                    assert status == 403 and body == {"detail": run_grant.ROUTE_REFUSED}, f"{method} {path}: {status} {body}"
                assert run_grant.live(grant) is grant, "a route it may not use refuses the read and the run goes on"
            refused = [row for row in trail(HOME, "authz.denied") if row["metadata"].get("reason") == "agent_run_route"]
            assert len(refused) >= 14
        assert (await _held(), _written()) == (before, records)


async def test_a_malformed_id_or_body_is_refused_and_all_is_never_taken_for_an_id(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        before, records = await _held(), _written()
        fresh = await _run(on.asker_id)
        bodies = ({}, {"runId": "not an id"}, {"question": QUESTION}, {"runId": fresh, "question": QUESTION}, {"run_id": fresh})
        for body in bodies:
            assert (await asker.post(ORDERS, json=body)).status_code == 422, body
        for method, path in (
            ("GET", f"{ORDERS}/not-an-id/findings"),
            ("POST", f"{ORDERS}/not-an-id/renew"),
            ("POST", f"{ORDERS}/not-an-id/stop"),
            ("DELETE", f"{ORDERS}/not-an-id"),
            # The administrator's list is at `all`, beside the ids: no route that takes an id takes it for one.
            ("DELETE", f"{ORDERS}/all"),
            ("POST", f"{ORDERS}/all/renew"),
            ("POST", f"{ORDERS}/all/stop"),
            ("GET", f"{ORDERS}/all/findings"),
        ):
            assert (await asker.request(method, path)).status_code == 422, f"{method} {path}"
        assert (await _held(), _written()) == (before, records)
        assert [order["id"] for order in (await asker.get(f"{ORDERS}/all")).json()["orders"]] == [mine["id"]]


# --- D. Keeping ----------------------------------------------------------------------------------


async def test_a_keep_is_refused_for_each_reason_with_its_word_and_writes_nothing(on) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer:
        async with session_for_tenant(HOME) as db:
            unanswered = [str(await ended(db, on.asker_id, outcome)) for outcome in ("answer_refused", "no_answer", "stopped")]
        stale = await _run(on.asker_id, ago=orders.KEPT_WITHIN + timedelta(minutes=1))
        once = await _keep(asker, on.asker_id)
        lost = await _run(on.viewer_id)
        before, records = await _held(), _written()

        async def keep(browser: httpx.AsyncClient, run_id: str) -> tuple[int, Any]:
            return _said(await browser.post(ORDERS, json={"runId": run_id}))

        assert await keep(asker, str(uuid.uuid4())) == _refusal("no_run")
        for run_id in unanswered:
            assert await keep(asker, run_id) == _refusal("not_answered")
        assert await keep(asker, stale) == _refusal("too_old")
        assert await keep(asker, once["fromRunId"]) == _refusal("already_kept")
        # The viewer's run read with three permissions. They hold none of them now.
        await change(delete(AccountRole).where(AccountRole.account_id == on.viewer_id))
        assert await keep(viewer, lost) == _refusal("permissions_lowered")
        assert [_refusal(word)[0] for word in ("no_run", "not_answered", "too_old", "already_kept", "permissions_lowered")] == [
            *(404, 409, 409, 409, 403)
        ]
        assert (await _held(), _written()) == (before, records), "a refused keep wrote something"


async def test_another_persons_run_another_organizations_and_nobodys_answer_the_same_bytes(on, there) -> None:
    async with signed_in(on.asker) as asker:
        anothers = await _run(on.viewer_id)
        elsewhere = await _run(on.asker_id, there)  # the asker's own, in the organization they are not acting in
        nobodys = str(uuid.uuid4())
        refused = [await asker.post(ORDERS, json={"runId": run_id}) for run_id in (anothers, elsewhere, nobodys)]
        assert [(answer.status_code, answer.content) for answer in refused] == [(404, _wire("no_run"))] * 3
        assert await _held() == ([], []) == await _held(there)

        # The other way: acting there, their run at home is nobody's.
        await switch(asker, there)
        at_home = await _run(on.asker_id)
        from_there = await asker.post(ORDERS, json={"runId": at_home})
        assert (from_there.status_code, from_there.content) == (404, _wire("no_run"))
        assert (await asker.post(ORDERS, json={"runId": elsewhere})).status_code == 201, "and their run there is kept there"
        assert (len((await _held())[0]), len((await _held(there))[0])) == (0, 1)


async def test_the_fourth_keep_for_a_person_and_the_eleventh_for_an_organization_are_refused(on, fourth) -> None:
    async with (
        signed_in(on.asker) as asker,
        signed_in(on.viewer) as viewer,
        signed_in(on.admin) as admin,
        signed_in(fourth.email) as last,
    ):
        assert (await admin.get(f"{ORDERS}/all")).json() == {"orders": []}, "another file left an order in this organization"
        mine = [await _keep(asker, on.asker_id) for _ in range(orders.PER_PERSON)]
        over = await asker.post(ORDERS, json={"runId": await _run(on.asker_id)})
        assert _said(over) == _refusal("person_limit") and str(orders.PER_PERSON) in over.json()["detail"]

        for browser, account_id in ((viewer, on.viewer_id), (admin, on.admin_id)):
            for _ in range(orders.PER_PERSON):
                await _keep(browser, account_id)
        await _keep(last, fourth.id)
        assert len((await admin.get(f"{ORDERS}/all")).json()["orders"]) == orders.PER_ORGANIZATION == 10
        eleventh = await last.post(ORDERS, json={"runId": await _run(fourth.id)})
        assert _said(eleventh) == _refusal("organization_limit"), "the person has room and the organization has none"
        assert len((await _held())[0]) == 10

        # A stopped order counts for neither limit, and a deleted one is gone.
        assert (await admin.post(f"{ORDERS}/{mine[0]['id']}/stop")).status_code == 200
        await _keep(last, fourth.id)
        assert _said(await asker.post(ORDERS, json={"runId": await _run(on.asker_id)})) == _refusal("organization_limit")
        assert (await asker.delete(f"{ORDERS}/{mine[1]['id']}")).status_code == 204
        await _keep(asker, on.asker_id)
        assert _said(await asker.post(ORDERS, json={"runId": await _run(on.asker_id)})) == _refusal("organization_limit")


async def _waiting_for_a_lock() -> bool:
    async with session_for_tenant(HOME) as db:
        return bool(await db.scalar(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")))


async def _at_once(first, second) -> tuple[httpx.Response, httpx.Response, bool]:
    """Two keeps at once, with the overlap forced: the first is held inside its critical section,
    after it has taken the organization's lock and counted, and the second is sent while it is
    there. Returns both answers, and whether the second waited for the first."""
    counted, inside, let_go, loop = orders._room, asyncio.Event(), asyncio.Event(), asyncio.get_running_loop()

    async def held(db, account_id, now) -> None:
        await counted(db, account_id, now)
        if not inside.is_set():
            inside.set()
            await let_go.wait()

    orders._room = held
    one = asyncio.create_task(first())
    try:
        await asyncio.wait_for(inside.wait(), PATIENCE)
        two = asyncio.create_task(second())
        deadline = loop.time() + PATIENCE
        while not two.done() and not await _waiting_for_a_lock():
            assert loop.time() < deadline, "the second keep neither answered nor waited"
            await asyncio.sleep(0.02)
        waited = not two.done()
    finally:
        let_go.set()
        answers = await one, await two
        orders._room = counted
    return *answers, waited


async def test_two_keeps_at_once_from_two_browsers_cannot_both_pass_a_limit(on, fourth) -> None:
    """Two requests that are merely sent together pass with no lock at all, one after the other.
    Here the first is stopped between its count and its write, which is the only moment the lock is for."""
    async with (
        signed_in(on.asker) as asker,
        signed_in(on.asker) as other_browser,
        signed_in(on.viewer) as viewer,
        signed_in(on.admin) as admin,
        signed_in(fourth.email) as last,
    ):
        # One person, two browsers, one place left for the person.
        for _ in range(orders.PER_PERSON - 1):
            await _keep(asker, on.asker_id)
        runs = [await _run(on.asker_id) for _ in range(2)]
        one, two, waited = await _at_once(
            lambda: asker.post(ORDERS, json={"runId": runs[0]}),
            lambda: other_browser.post(ORDERS, json={"runId": runs[1]}),
        )
        assert waited, "the second keep did not wait for the first: both counted the same rows"
        assert (one.status_code, _said(two)) == (201, _refusal("person_limit"))
        assert len((await asker.get(ORDERS)).json()["orders"]) == orders.PER_PERSON

        # Two people, one place left for the organization. Each has room of their own.
        for _ in range(orders.PER_PERSON):
            await _keep(viewer, on.viewer_id)
        for browser, account_id in ((admin, on.admin_id), (admin, on.admin_id), (last, fourth.id)):
            await _keep(browser, account_id)
        assert len((await _held())[0]) == orders.PER_ORGANIZATION - 1
        runs = [await _run(on.admin_id), await _run(fourth.id)]
        one, two, waited = await _at_once(
            lambda: admin.post(ORDERS, json={"runId": runs[0]}),
            lambda: last.post(ORDERS, json={"runId": runs[1]}),
        )
        assert waited, "the second keep did not wait for the first: both counted the same rows"
        assert (one.status_code, _said(two)) == (201, _refusal("organization_limit"))
        assert len((await _held())[0]) == orders.PER_ORGANIZATION


# --- E. Renewing ---------------------------------------------------------------------------------


async def test_a_renewal_writes_the_sessions_sign_in_generation_and_permissions_again(on) -> None:
    async with signed_in(on.asker) as by_password:
        mine = await _keep(by_password, on.asker_id)
        order_id = uuid.UUID(mine["id"])
        kept = await the_order(order_id)
        assert (kept.auth_method, kept.permissions, kept.renewed_at) == ("password", sorted(READS), None)

        # Three runs in a row give no checked answer, and the third pauses it.
        for _ in range(findings.MISSES_TO_PAUSE):
            async with session_for_tenant(HOME) as db:
                missed = await ended(db, on.asker_id, "no_answer")
            await _record(mine["id"], missed)
        [paused] = (await by_password.get(ORDERS)).json()["orders"]
        assert (paused["state"], paused["stateReason"], paused["misses"]) == ("paused", "no_checked_answer", 3)
        assert paused["stateLabel"] == orders.REASONS["no_checked_answer"][1]
        assert (paused["lastOutcome"], paused["lastOutcomeLabel"]) == ("no_answer", agent_runs.LABELS["no_answer"])

    # The same person signs in again, this time with a second factor.
    async with client() as proved:
        await with_a_code(proved, on)
        async with session_for_tenant(HOME) as db:
            account = await db.get(Account, on.asker_id)
            newest = select(UserSession).where(UserSession.account_id == on.asker_id).order_by(UserSession.created_at.desc())
            session = (await db.scalars(newest)).first()
        assert session.auth_method == "password+totp" != kept.auth_method

        before = datetime.now(UTC)
        renewed = await proved.post(f"{ORDERS}/{mine['id']}/renew")
        assert renewed.status_code == 200, renewed.text
        row = await the_order(order_id)
        assert (row.auth_method, row.credential_generation) == (session.auth_method, session.credential_generation)
        assert row.credential_generation == account.credential_generation
        # Every read its author holds now: an administrator's, where the kept run read with a viewer's three.
        assert row.permissions == sorted(permission.value for permission in run_grant.RUN_PERMISSIONS) != sorted(READS)
        assert (row.state, row.state_reason, row.misses, row.author_label) == ("active", None, 0, on.asker)
        assert before <= row.renewed_at <= datetime.now(UTC) and row.expires_at - row.renewed_at == orders.LIFE
        assert (row.created_at, row.next_run_at, row.from_run_id) == (kept.created_at, kept.next_run_at, kept.from_run_id)

        body = renewed.json()
        assert (body["state"], body["stateReason"], body["stateLabel"], body["misses"]) == ("active", None, None, 0)
        assert (_at(body["renewedAt"]), _at(body["expiresAt"])) == (row.renewed_at, row.expires_at)
        assert body == (await proved.get(ORDERS)).json()["orders"][0]
        [(_, record)] = [found for found in _records(mine["id"]) if found[0] == "agent.order.renewed"]
        assert record["metadata"] == {
            "expires_at": row.expires_at.isoformat().replace("+00:00", "Z"),
            "permissions": row.permissions,
        }
        async with running(order_id) as grant:
            assert grant.credential_generation == account.credential_generation
            assert grant.permissions == run_grant.RUN_PERMISSIONS


async def test_a_renewal_is_refused_for_a_stopped_order_no_read_role_and_an_expired_order_with_no_room(on) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        # Stopped by an administrator.
        stopped = await _keep(asker, on.asker_id)
        assert (await admin.post(f"{ORDERS}/{stopped['id']}/stop")).status_code == 200
        before, records = await _held(), _written()
        refused = await asker.post(f"{ORDERS}/{stopped['id']}/renew")
        assert _said(refused) == _refusal("stopped") and refused.status_code == 409
        assert (await _held(), _written()) == (before, records)
        assert (await asker.delete(f"{ORDERS}/{stopped['id']}")).status_code == 204

        # Its author holds no read permission any more.
        theirs = await _keep(viewer, on.viewer_id)
        await change(delete(AccountRole).where(AccountRole.account_id == on.viewer_id))
        before, records = await _held(), _written()
        refused = await viewer.post(f"{ORDERS}/{theirs['id']}/renew")
        assert _said(refused) == _refusal("no_read_permissions") and refused.status_code == 403
        assert (await _held(), _written()) == (before, records)

        # Expired, and its place was taken meanwhile.
        expired = await _keep(asker, on.asker_id)
        this = AgentOrder.id == uuid.UUID(expired["id"])
        await change(update(AgentOrder).where(this).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        [shown] = (await asker.get(ORDERS)).json()["orders"]
        assert shown["expired"] is True and shown["state"] == "active"
        [seen] = [row for row in (await admin.get(f"{ORDERS}/all")).json()["orders"] if row["id"] == expired["id"]]
        assert seen["expired"] is True, "and the administrator's list says so too"
        newer = [await _keep(asker, on.asker_id) for _ in range(orders.PER_PERSON)]  # an expired order takes no place
        before, records = await _held(), _written()
        assert _said(await asker.post(f"{ORDERS}/{expired['id']}/renew")) == _refusal("person_limit")
        assert (await _held(), _written()) == (before, records)
        assert (await asker.delete(f"{ORDERS}/{newer[0]['id']}")).status_code == 204
        renewed = await asker.post(f"{ORDERS}/{expired['id']}/renew")
        assert renewed.status_code == 200 and renewed.json()["expired"] is False


async def test_an_order_held_by_a_reset_is_granted_again_only_after_its_author_renews_from_a_new_sign_in(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        mine = await _keep(viewer, on.viewer_id)
        order_id = uuid.UUID(mine["id"])
        kept = await the_order(order_id)
        async with running(order_id) as grant:
            assert grant.credential_generation == kept.credential_generation

        reset = await admin.post(f"/api/accounts/{on.viewer_id}/reset-password", json={"newPassword": NEW})
        assert reset.status_code == 204, reset.text
        assert await not_started(order_id) == "generation"
        # The session that kept it ended with the reset: it renews nothing.
        assert _said(await viewer.post(f"{ORDERS}/{mine['id']}/renew")) == (401, SIGNED_OUT)
        assert await not_started(order_id) == "generation"
        assert _columns(await the_order(order_id)) == _columns(kept)

        async with client() as again:
            await sign_in(again, on.viewer, NEW)
            renewed = await again.post(f"{ORDERS}/{mine['id']}/renew")
            assert renewed.status_code == 200, renewed.text
        row = await the_order(order_id)
        async with session_for_tenant(HOME) as db:
            now = await db.scalar(select(Account.credential_generation).where(Account.id == on.viewer_id))
        assert row.credential_generation == now > kept.credential_generation
        async with running(order_id) as grant:
            assert grant.credential_generation == now


# --- E2. An administrator removes the author's second factor or passkeys ---------------------------
#
# That removal ends every sign-in the account has and marks the account with when the newest of
# them was made. An order is held while the session it was kept or last renewed from was made at
# or before the mark, so what these routes hand on is that session's own time.


@pytest.mark.parametrize("factor", FACTORS)
async def test_an_order_held_by_a_removed_factor_is_granted_again_only_after_its_author_renews_from_a_new_sign_in(
    on, factor
) -> None:
    prove, _, removal = FACTORS[factor]
    async with client() as writer, signed_in(on.admin) as admin:
        await prove(writer, on)
        mine = await _keep(writer, on.asker_id)
        order_id = uuid.UUID(mine["id"])
        kept, kept_from = await the_order(order_id), await made_at(writer)
        async with running(order_id) as grant:
            assert grant.account_id == on.asker_id

        await remove(admin, on, removal)
        assert await not_started(order_id) == "session_ended"
        # The session that kept it ended with the removal: it renews nothing.
        assert _said(await writer.post(f"{ORDERS}/{mine['id']}/renew")) == (401, SIGNED_OUT)
        assert await not_started(order_id) == "session_ended"
        assert _columns(await the_order(order_id)) == _columns(kept), "the removal writes nothing to the order"

        async with client() as again:
            await sign_in(again, on.asker)
            renewed = await again.post(f"{ORDERS}/{mine['id']}/renew")
            assert renewed.status_code == 200, renewed.text
            # Granted again: the sign-in it now stands for was made after the removal.
            async with running(order_id) as grant:
                assert grant.account_id == on.asker_id
            row, (ended_at, _) = await the_order(order_id), await marked(on)
            # Each press handed on when its own session was made, and never when it was pressed.
            assert kept.session_created_at == kept_from < kept.created_at and kept_from <= ended_at
            assert row.session_created_at == await made_at(again) > ended_at
            assert row.session_created_at < row.renewed_at


@pytest.mark.parametrize("factor", FACTORS)
async def test_an_order_renewed_before_a_removal_is_held_by_it(on, factor) -> None:
    """Renewed from a second sign-in of its author, the order stands for that sign-in. The removal
    ends that one with every other, so the order is held although it was renewed a moment before."""
    prove, _, removal = FACTORS[factor]
    async with client() as writer, client() as later, signed_in(on.admin) as admin:
        await sign_in(writer, on.asker)
        mine = await _keep(writer, on.asker_id)
        order_id, kept_from = uuid.UUID(mine["id"]), await made_at(writer)
        await prove(later, on)  # the same person, signed in again and with a factor
        renewed = await later.post(f"{ORDERS}/{mine['id']}/renew")
        assert renewed.status_code == 200, renewed.text
        before, renewed_from = await the_order(order_id), await made_at(later)
        async with running(order_id) as grant:
            assert grant.account_id == on.asker_id

        await remove(admin, on, removal)
        assert await not_started(order_id) == "session_ended"
        ended_at, _ = await marked(on)
        assert before.session_created_at == renewed_from > kept_from and renewed_from <= ended_at
        assert before.session_created_at < before.renewed_at, "the time of the sign-in, not of the press"
        assert _columns(await the_order(order_id)) == _columns(before), "the removal writes nothing to the order"
        assert [(await browser.get(ORDERS)).status_code for browser in (writer, later)] == [401, 401]


async def _overtaken(presses, meanwhile) -> list[httpx.Response]:
    """Presses that have passed the sign-in and written nothing yet, held there while `meanwhile`
    runs whole, then let go. Each is stopped where it asks for its switches, which is before the
    route builds its author. Their answers, in order."""
    asks, let_go, loop, waiting = routes._on, asyncio.Event(), asyncio.get_running_loop(), []

    async def held(db) -> None:
        waiting.append(db)
        await let_go.wait()
        await asks(db)

    routes._on = held
    sent = [asyncio.create_task(press()) for press in presses]
    try:
        deadline = loop.time() + PATIENCE
        while len(waiting) < len(sent):
            assert loop.time() < deadline and not any(press.done() for press in sent), "a press did not reach its switches"
            await asyncio.sleep(0.02)
        await meanwhile()
    finally:
        let_go.set()
        answers = [await press for press in sent]
        routes._on = asks
    return answers


@pytest.mark.parametrize("factor", FACTORS)
async def test_a_keep_and_a_renewal_that_a_removal_overtook_leave_their_orders_held(on, factor) -> None:
    """Each press passed the sign-in a moment before the removal and writes a moment after it.
    A route that handed on the time of the press would give both orders a sign-in made after the
    removal, and neither would be held. Sent one after the other they would show nothing: the
    presses are stopped between the sign-in and the write, which is the only moment this is about."""
    prove, _, removal = FACTORS[factor]
    async with client() as writer, signed_in(on.admin) as admin:
        await prove(writer, on)
        mine = await _keep(writer, on.asker_id)
        order_id, another, made = uuid.UUID(mine["id"]), await _run(on.asker_id), await made_at(writer)

        renewed, kept = await _overtaken(
            [lambda: writer.post(f"{ORDERS}/{mine['id']}/renew"), lambda: writer.post(ORDERS, json={"runId": another})],
            lambda: remove(admin, on, removal),
        )
        assert (renewed.status_code, kept.status_code) == (200, 201), "each had passed the sign-in before the removal"
        late = uuid.UUID(kept.json()["id"])
        assert await not_started(order_id) == "session_ended"
        assert await not_started(late) == "session_ended", "an order kept by such a press is held from its first run"

        ended_at, _ = await marked(on)
        rows = await the_order(order_id), await the_order(late)
        assert rows[0].renewed_at > ended_at and rows[1].created_at > ended_at, "both were written after the removal"
        assert rows[0].session_created_at == rows[1].session_created_at == made <= ended_at
        assert (await writer.get(ORDERS)).status_code == 401, "and the session that pressed is ended"


# --- F. Not yours --------------------------------------------------------------------------------


def _own_three(order_id: Any) -> list[tuple[str, str]]:
    """The three routes that name an order and are its author's alone."""
    return [("POST", f"{ORDERS}/{order_id}/renew"), ("DELETE", f"{ORDERS}/{order_id}"), ("GET", f"{ORDERS}/{order_id}/findings")]


@pytest.mark.parametrize("switches", ["on", "off"])
async def test_another_persons_order_another_organizations_and_nobodys_answer_the_same_bytes_on_each_route(
    on, there, switches
) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer, signed_in(on.asker) as away:
        anothers = await _keep(viewer, on.viewer_id)
        await _differs(anothers, on.viewer_id)
        await switch(away, there)
        elsewhere = await _keep(away, on.asker_id, there)
        await _differs(elsewhere, on.asker_id, tenant_id=there)
        nobodys = str(uuid.uuid4())
        if switches == "off":
            for key in NEEDS:
                await _switch(key, False)
        before, records = (await _held(), await _held(there)), (_written(), _written(there))

        for which in range(3):
            answers = [
                await asker.request(*_own_three(order_id)[which]) for order_id in (anothers["id"], elsewhere["id"], nobodys)
            ]
            assert [(answer.status_code, answer.content) for answer in answers] == [(404, _wire("no_order"))] * 3, (
                f"{_own_three('{order_id}')[which]} with the switches {switches}"
            )
            assert all(answer.headers.get("cache-control") == NO_STORE for answer in answers)
        # An administrator's stop reaches another person's order here, and no other organization's.
        stops = [await asker.post(f"{ORDERS}/{order_id}/stop") for order_id in (elsewhere["id"], nobodys)]
        assert [(answer.status_code, answer.content) for answer in stops] == [(404, _wire("no_order_here"))] * 2
        assert ((await _held(), await _held(there)), (_written(), _written(there))) == (before, records)

        # Each is still its author's, where it was kept.
        if switches == "on":
            assert (await viewer.post(f"{ORDERS}/{anothers['id']}/renew")).status_code == 200
            assert (await away.post(f"{ORDERS}/{elsewhere['id']}/renew")).status_code == 200
        assert len((await viewer.get(f"{ORDERS}/{anothers['id']}/findings")).json()["findings"]) == 1
        assert len((await away.get(f"{ORDERS}/{elsewhere['id']}/findings")).json()["findings"]) == 1


async def test_an_administrator_cannot_renew_delete_or_read_the_findings_of_someone_elses_order(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id)
        await _differs(theirs, on.viewer_id)
        before, records = await _held(), _written()

        answers = [await admin.request(method, path) for method, path in _own_three(theirs["id"])]
        assert [(answer.status_code, answer.content) for answer in answers] == [(404, _wire("no_order"))] * 3
        assert (await admin.get(ORDERS)).json() == {"orders": []}, "an administrator's own list is their own"
        assert (await _held(), _written()) == (before, records)
        # What an administrator has is the list of every order, and the stop.
        assert [row["id"] for row in (await admin.get(f"{ORDERS}/all")).json()["orders"]] == [theirs["id"]]


async def test_a_member_of_two_organizations_sees_in_each_only_what_was_kept_there(on, there) -> None:
    async with signed_in(on.asker) as at_home, signed_in(on.asker) as away:
        await switch(away, there)
        here = await _keep(at_home, on.asker_id)
        await _differs(here, on.asker_id)
        yonder = await _keep(away, on.asker_id, there)
        await _differs(yonder, on.asker_id, tenant_id=there)

        for browser, own, other in ((at_home, here, yonder), (away, yonder, here)):
            assert [order["id"] for order in (await browser.get(ORDERS)).json()["orders"]] == [own["id"]]
            assert [row["id"] for row in (await browser.get(f"{ORDERS}/all")).json()["orders"]] == [own["id"]]
            assert len((await browser.get(f"{ORDERS}/{own['id']}/findings")).json()["findings"]) == 1
            for method, path in _own_three(other["id"]):
                assert _said(await browser.request(method, path)) == _refusal("no_order"), f"{method} {path}"
            assert _said(await browser.post(f"{ORDERS}/{other['id']}/stop")) == _refusal("no_order_here")
        # A page names the organization its session acts in, which for the second browser is not its home.
        assert (await away.get(ORDERS, headers={"X-Expected-Tenant-ID": str(there)})).status_code == 200
        assert _said(await away.get(ORDERS, headers={"X-Expected-Tenant-ID": str(HOME)})) == _refusal("organization_changed")

        # Kept away from home, the row lives there and names the home its author's account is in.
        row = await the_order(uuid.UUID(yonder["id"]), there)
        assert (row.tenant_id, row.home_tenant_id, row.account_id) == (there, HOME, on.asker_id)
        assert await the_order(uuid.UUID(yonder["id"])) is None and await the_order(uuid.UUID(here["id"]), there) is None
        async with running(uuid.UUID(yonder["id"]), there) as grant:
            assert (grant.home_tenant_id, grant.acting_tenant_id) == (HOME, there)
        assert [row["tenant_id"] for _, row in _records(yonder["id"], there)] == [str(there)]
        assert _records(yonder["id"]) == [] and _records(here["id"], there) == []


# --- G. Findings ---------------------------------------------------------------------------------


async def test_the_author_reads_a_changed_value_with_each_side_as_the_trails_text(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        later = await _differs(mine, on.asker_id)
        shown = await asker.get(f"{ORDERS}/{mine['id']}/findings")
        assert shown.status_code == 200, shown.text
        [finding] = shown.json()["findings"]
        [stored] = (await _held())[1]
        assert finding == {
            "id": str(stored["id"]),
            "createdAt": finding["createdAt"],
            "withheld": None,
            "kind": "changed",
            "runId": later,
            "changes": [
                {
                    "tool": "get_device",
                    "record": "syn-eng-07",
                    "field": "serialNumber",
                    "how": "changed",
                    "before": [{"value": SERIAL, "ran": RAN, "coverage": {}}],
                    "after": [{"value": NEXT_SERIAL, "ran": RAN, "coverage": {}}],
                }
            ],
            "provider": "openai_compatible",
            "model": run.AGENT_MODELS[0],
            "tools": ["get_device"],
        }
        assert _at(finding["createdAt"]) == stored["created_at"]
        # `ran` is the stored text, byte for byte, and it is text on the wire.
        [change_stored] = stored["changes"]
        sides = (finding["changes"][0]["before"][0], finding["changes"][0]["after"][0])
        assert [side["ran"] for side in sides] == [change_stored["before_read"]["ran"], change_stored["after_read"]["ran"]]
        assert all(type(side["ran"]) is str for side in sides) and f'"ran":{json.dumps(RAN)}' in shown.text

        # The same answer again makes no finding, and the next that differs is listed first.
        same = await _run(on.asker_id, value=NEXT_SERIAL, call=3)
        assert (await _record(mine["id"], same)).finding is None
        back = await _run(on.asker_id, value=SERIAL)
        assert (await _record(mine["id"], back)).finding is not None
        newest, older = (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()["findings"]
        assert (newest["runId"], older["id"]) == (back, finding["id"])
        assert (newest["changes"][0]["before"][0]["value"], newest["changes"][0]["after"][0]["value"]) == (NEXT_SERIAL, SERIAL)


async def test_facts_that_appear_or_drop_out_read_as_stated_differently_and_say_which(on) -> None:
    async with signed_in(on.asker) as asker:
        async with session_for_tenant(HOME) as db:
            counted = str(await _counted(db, on.asker_id, (OLD_MACS, 4)))
            narrower = await _counted(db, on.asker_id, (FINANCE, 1))
        kept = await asker.post(ORDERS, json={"runId": counted})
        assert kept.status_code == 201, kept.text
        assert (await _record(kept.json()["id"], narrower)).finding is not None

        [finding] = (await asker.get(f"{ORDERS}/{kept.json()['id']}/findings")).json()["findings"]
        assert finding["kind"] == "stated_differently"
        dropped, appeared = sorted(finding["changes"], key=lambda change: change["how"] == "now_stated")
        assert dropped == {
            "tool": "list_devices",
            "record": "list_devices",
            "field": "total",
            "how": "no_longer_stated",
            "before": [{"value": 4, "ran": _ran(OLD_MACS), "coverage": {}}],
            "after": [],
        }
        assert appeared == {
            "tool": "list_devices",
            "record": "list_devices",
            "field": "total",
            "how": "now_stated",
            "before": [],
            "after": [{"value": 1, "ran": _ran(FINANCE), "coverage": {}}],
        }
        assert not [change for change in finding["changes"] if change["how"] == "changed"]


async def test_answers_read_with_different_permissions_read_as_not_compared_with_no_changes(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        async with session_for_tenant(HOME) as db:
            narrower = await _read_with(db, await answered(db, on.asker_id, value=NEXT_SERIAL), ["device:read"])
        assert (await _record(mine["id"], narrower)).finding is not None
        [finding] = (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()["findings"]
        assert (finding["kind"], finding["changes"], finding["withheld"]) == ("not_compared", [], None)
        assert (finding["runId"], finding["tools"]) == (str(narrower), ["get_device"])
        assert NEXT_SERIAL not in json.dumps(finding), "nothing was compared, so no value is said to differ"


async def test_a_finding_read_with_more_than_its_author_holds_is_withheld_and_given_back_with_the_role(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id)
        await _differs(theirs, on.viewer_id)
        path = f"{ORDERS}/{theirs['id']}/findings"
        whole = await viewer.get(path)
        [finding] = whole.json()["findings"]
        assert finding["withheld"] is None and SERIAL in whole.text and NEXT_SERIAL in whole.text

        # They lose every role. The finding was read with three permissions they no longer hold.
        await change(delete(AccountRole).where(AccountRole.account_id == on.viewer_id))
        withheld = await viewer.get(path)
        assert _said(withheld) == (
            200,
            {
                "findings": [
                    {
                        "id": finding["id"],
                        "createdAt": finding["createdAt"],
                        "withheld": "permissions_lowered",
                        "kind": None,
                        "runId": None,
                        "changes": None,
                        "provider": None,
                        "model": None,
                        "tools": None,
                    }
                ]
            },
        )
        assert SERIAL not in withheld.text and NEXT_SERIAL not in withheld.text and "get_device" not in withheld.text
        assert len((await _held())[1]) == 1, "nothing is deleted"

        # Given the role again by an administrator, through the product's own route, they read it again.
        assert (await admin.patch(f"/api/accounts/{on.viewer_id}", json={"roles": ["viewer"]})).status_code == 200
        assert (await viewer.get(path)).json() == whole.json()


async def test_the_route_gives_the_newest_thirty(on) -> None:
    async with signed_in(on.asker) as asker:
        mine = await _keep(asker, on.asker_id)
        runs = []
        for number in range(findings.KEPT + 2):
            runs.append(await _differs(mine, on.asker_id, value=f"SERIAL-{number:02d}"))
        given = (await asker.get(f"{ORDERS}/{mine['id']}/findings")).json()["findings"]
        assert len(given) == findings.KEPT == 30
        assert [finding["runId"] for finding in given] == runs[::-1][: findings.KEPT], "the newest first, and the oldest two gone"
        moments = [_at(finding["createdAt"]) for finding in given]
        assert moments == sorted(moments, reverse=True)
        assert given[0]["changes"][0]["after"][0]["value"] == f"SERIAL-{findings.KEPT + 1:02d}"


# --- H. The administrator ------------------------------------------------------------------------


async def test_the_administrators_list_and_stop_return_no_value_of_any_answer_or_finding(on) -> None:
    first, later = f"{MARK}-FIRST", f"{MARK}-LATER"
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id, value=first)
        later_run = await _differs(theirs, on.viewer_id, value=later)
        # The values are there to be read: their author reads both.
        own = (await viewer.get(f"{ORDERS}/{theirs['id']}/findings")).text
        assert first in own and later in own

        listed = await admin.get(f"{ORDERS}/all")
        stopped = await admin.post(f"{ORDERS}/{theirs['id']}/stop")
        assert (listed.status_code, stopped.status_code) == (200, 200)
        [row] = listed.json()["orders"]
        assert set(row) == LISTED_KEYS == set(stopped.json())
        assert row == {
            "id": theirs["id"],
            "author": on.viewer,
            "question": QUESTION,
            "state": "active",
            "stateReason": None,
            "stateLabel": None,
            "expired": False,
            "createdAt": theirs["createdAt"],
            "expiresAt": theirs["expiresAt"],
            "lastOutcome": "answered",
            "lastOutcomeLabel": agent_runs.LABELS["answered"],
            "lastRunAt": row["lastRunAt"],
        }
        assert stopped.json() == row | {
            "state": "stopped",
            "stateReason": "administrator",
            "stateLabel": "Stopped by an administrator",
        }
        never = (MARK, theirs["fromRunId"], later_run, on.viewer_id, "device:read", "get_device", RAN, "syn-eng-07")
        for answer in (listed, stopped):
            assert not [word for word in never if word in answer.text], "the administrator was told more than the row's words"


async def test_a_stop_holds_is_recorded_once_and_a_second_stop_changes_nothing(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id)
        order_id = uuid.UUID(theirs["id"])
        await change(update(AgentOrder).where(AgentOrder.id == order_id).values(claimed_until=datetime.now(UTC)))
        async with running(order_id):
            pass

        stopped = await admin.post(f"{ORDERS}/{theirs['id']}/stop")
        assert stopped.status_code == 200, stopped.text
        row = await the_order(order_id)
        assert (row.state, row.state_reason, row.claimed_until) == ("stopped", "administrator", None)
        assert await not_started(order_id) == "order_ended", "a stopped order's run is not granted"
        [(action, record)] = [found for found in _records(theirs["id"]) if found[0] != "agent.order.created"]
        assert action == "agent.order.stopped"
        assert (record["actor_id"], record["actor_label"], record["outcome"]) == (on.admin_id, on.admin, "success")
        assert (record["target_type"], record["metadata"]) == ("agent_order", {"reason": "administrator", "author": on.viewer})

        before, records = await _held(), _written()
        again = await admin.post(f"{ORDERS}/{theirs['id']}/stop")
        assert _said(again) == _said(stopped), "stopped already: answered as it is"
        assert (await _held(), _written()) == (before, records), "a second stop wrote a row or a record"


async def test_a_stopped_order_stays_with_its_author_who_reads_and_deletes_it_and_cannot_renew_it(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id)
        await _differs(theirs, on.viewer_id)
        assert (await admin.post(f"{ORDERS}/{theirs['id']}/stop")).status_code == 200

        [shown] = (await viewer.get(ORDERS)).json()["orders"]
        assert (shown["id"], shown["state"], shown["stateReason"]) == (theirs["id"], "stopped", "administrator")
        assert shown["stateLabel"] == "Stopped by an administrator"
        assert len((await viewer.get(f"{ORDERS}/{theirs['id']}/findings")).json()["findings"]) == 1
        assert _said(await viewer.post(f"{ORDERS}/{theirs['id']}/renew")) == _refusal("stopped")
        # It takes none of their three places.
        for _ in range(orders.PER_PERSON):
            await _keep(viewer, on.viewer_id)
        assert (await viewer.delete(f"{ORDERS}/{theirs['id']}")).status_code == 204
        assert theirs["id"] not in [row["id"] for row in (await admin.get(f"{ORDERS}/all")).json()["orders"]]
        assert (await _held())[1] == [], "its findings went with it"


async def test_an_administrator_of_one_organization_neither_lists_nor_stops_anothers(on, there) -> None:
    async with signed_in(on.asker) as at_home, signed_in(on.asker) as away, signed_in(on.admin) as admin:
        await switch(away, there)
        here = await _keep(at_home, on.asker_id)
        yonder = await _keep(away, on.asker_id, there)
        before, records = (await _held(), await _held(there)), (_written(), _written(there))

        # An administrator at home, who is no member of the other organization.
        assert [row["id"] for row in (await admin.get(f"{ORDERS}/all")).json()["orders"]] == [here["id"]]
        absent = await admin.post(f"{ORDERS}/{uuid.uuid4()}/stop")
        foreign = await admin.post(f"{ORDERS}/{yonder['id']}/stop")
        assert (foreign.status_code, foreign.content) == (absent.status_code, absent.content) == (404, _wire("no_order_here"))
        # An administrator of both, acting in one: the other's order is as absent.
        assert [row["id"] for row in (await away.get(f"{ORDERS}/all")).json()["orders"]] == [yonder["id"]]
        assert _said(await away.post(f"{ORDERS}/{here['id']}/stop")) == _refusal("no_order_here")
        assert (await _held(), await _held(there)) == before
        assert (_written(), _written(there)) == records, "a refused stop wrote a record"


# --- I. The text ---------------------------------------------------------------------------------


async def test_a_kept_question_and_its_values_are_in_no_log_and_no_audit_record(ready, offered, monkeypatch, caplog) -> None:
    """A real question with a mark in it, answered from a record with a mark in its name. Each of
    the seven routes then runs, and neither mark is in a log line or an audit record."""
    asked, value, next_value = f"Which provider has {MARK}-ASKED?", f"{MARK}-VALUE", f"{MARK}-LATER"

    def names(record: str) -> dict:
        return {"kind": "value", "cites": {"call": 1, "record": record, "field": "name"}, "says": record}

    await _switch(KEY, True)
    await change(update(MdmConnection).where(MdmConnection.name == CONNECTION).values(name=value))
    try:
        _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answers_with(names(value)))))
        async with signed_in(ready.asker) as asker, signed_in(ready.admin) as admin:
            done = await _ended(
                asker, (await asker.post("/api/agent/runs", json={"question": asked}, headers=AT_HOME)).json()["id"]
            )
            assert done["outcome"] == "answered" and done["answer"]["facts"][0]["value"] == value, done
            caplog.clear()
            caplog.set_level(logging.DEBUG, logger="app")
            since = len(audit_path_for(str(HOME)).read_text().splitlines())

            kept = await asker.post(ORDERS, json={"runId": done["id"]})
            assert kept.status_code == 201 and kept.json()["question"] == asked
            order = kept.json()
            # The record is renamed, the question is asked again, and the worker's call records what differs.
            await change(update(MdmConnection).where(MdmConnection.name == value).values(name=next_value))
            _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answers_with(names(next_value)))))
            again = await asker.post("/api/agent/runs", json={"question": asked}, headers=AT_HOME)
            later = (await _ended(asker, again.json()["id"]))["id"]
            assert (await _record(order["id"], later)).finding is not None
            answers = [
                await asker.get(ORDERS),
                await asker.get(f"{ORDERS}/{order['id']}/findings"),
                await asker.post(f"{ORDERS}/{order['id']}/renew"),
                await admin.get(f"{ORDERS}/all"),
                await admin.post(f"{ORDERS}/{order['id']}/stop"),
                await asker.post(ORDERS, json={"runId": done["id"]}),  # refused: kept already
                await admin.post(f"{ORDERS}/{order['id']}/renew"),  # refused: not theirs
                await asker.delete(f"{ORDERS}/{order['id']}"),
            ]
            assert [answer.status_code for answer in answers] == [200, 200, 200, 200, 200, 409, 404, 204]
            found, listed = answers[1].text, answers[0].text
            assert value in found and next_value in found and asked in listed, "the marks are there for their author to read"
    finally:
        await change(update(MdmConnection).where(MdmConnection.name.in_([value, next_value])).values(name=CONNECTION))
        await _switch(KEY, False)

    written = audit_path_for(str(HOME)).read_text().splitlines()[since:]
    # Every order record the routes write. The worker's pause is written by no route; what it holds is
    # held to its ids and its word in tests/agent/test_agent_worker_db.py.
    routes_write = {str(action) for action in AuditAction if "agent.order." in action} - {"agent.order.paused"}
    assert {json.loads(line)["action"] for line in written} >= routes_write
    logged = [
        json.dumps({key: repr(held) for key, held in vars(record).items()}) + record.getMessage() for record in caplog.records
    ]
    assert logged, "nothing was logged, so nothing was checked"
    for line in (*written, *logged):
        assert MARK not in line, f"a kept question or a value is in a log line or an audit record: {line[:300]}"
    assert later not in "".join(line for line in written if '"agent.order.' in line), "a later run's id is in no order's record"


async def test_each_audit_record_holds_ids_and_words(on) -> None:
    async with signed_in(on.viewer) as viewer, signed_in(on.admin) as admin:
        theirs = await _keep(viewer, on.viewer_id)
        row = await the_order(uuid.UUID(theirs["id"]))
        assert _said(await viewer.post(ORDERS, json={"runId": theirs["fromRunId"]})) == _refusal("already_kept")
        assert (await viewer.post(f"{ORDERS}/{theirs['id']}/renew")).status_code == 200
        renewed = await the_order(uuid.UUID(theirs["id"]))
        assert (await admin.post(f"{ORDERS}/{theirs['id']}/stop")).status_code == 200
        assert _said(await viewer.post(f"{ORDERS}/{theirs['id']}/renew")) == _refusal("stopped")
        assert _said(await admin.delete(f"{ORDERS}/{theirs['id']}")) == _refusal("no_order")  # not the administrator's
        assert (await viewer.delete(f"{ORDERS}/{theirs['id']}")).status_code == 204
        assert _said(await viewer.delete(f"{ORDERS}/{theirs['id']}")) == _refusal("no_order")  # gone already

    def moment(at: datetime) -> str:
        return at.isoformat().replace("+00:00", "Z")

    records = _records(theirs["id"])
    assert [action for action, _ in records] == [
        *("agent.order.created", "agent.order.renewed", "agent.order.stopped", "agent.order.deleted")
    ], "one record for each write that held, and none for a refusal"
    created, again, stopped, deleted = (record for _, record in records)
    for record, actor in ((created, on.viewer), (again, on.viewer), (stopped, on.admin), (deleted, on.viewer)):
        assert (record["target_type"], record["target_id"], record["outcome"]) == ("agent_order", theirs["id"], "success")
        assert (record["actor_type"], record["actor_label"], record["tenant_id"]) == ("account", actor, str(HOME))
    assert created["metadata"] == {
        "run_id": theirs["fromRunId"],
        "expires_at": moment(row.expires_at),
        "permissions": sorted(READS),
    }
    assert again["metadata"] == {"expires_at": moment(renewed.expires_at), "permissions": sorted(READS)}
    assert stopped["metadata"] == {"reason": "administrator", "author": on.viewer}
    assert deleted["metadata"] == {}, "a delete's record names the order and who deleted it, and nothing else"
    assert QUESTION not in json.dumps([record for _, record in records])


async def test_every_answer_of_the_seven_says_no_store(on) -> None:
    async with signed_in(on.asker) as asker, signed_in(on.viewer) as viewer:
        mine = await _keep(asker, on.asker_id)
        answers = await _each(asker, mine["id"], await _run(on.asker_id))
        # In `_seven`'s order the delete comes before the last two, which then answer for an order that is gone.
        assert [answer.status_code for answer in answers] == [201, 200, 200, 200, 204, 404, 404]
        refused = [
            await viewer.get(f"{ORDERS}/all"),
            await asker.post(ORDERS, json={"runId": str(uuid.uuid4())}),
            await asker.get(ORDERS, headers={"X-Expected-Tenant-ID": str(uuid.uuid4())}),
        ]
        assert [answer.status_code for answer in refused] == [403, 404, 409]
        await _switch(KEY, False)
        refused.append(await asker.post(ORDERS, json={"runId": await _run(on.asker_id)}))
        assert refused[-1].status_code == 409
        for answer in (*answers, *refused):
            assert answer.headers.get("cache-control") == NO_STORE, f"{answer.request.method} {answer.request.url.path}"
