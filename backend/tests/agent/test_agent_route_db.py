"""The agent's routes on Postgres (#1169), row-level security on: a real person signs in, asks,
polls and stops, and the run reads the API through its grant. Only the model server is a stand-in.

Each test has accounts of its own (`tests/test_run_grant_db.py`'s `people`), and the asker's
organization has the switch, AI features, the consent and a local card for as long as the test
lasts. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update

from app.agent import run
from app.agent import runs as agent_runs
from app.ai import adapters
from app.ai.providers import Provider, effective_reach
from app.api import agent as routes
from app.core import run_grant
from app.core.ai_configs import keep_window, save_config
from app.core.database import session_for_tenant
from app.core.feature_flags import AGENT_FLAG, AI_FEATURES_FLAG
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.main import app
from app.mcp.dispatch import APIError, Dispatcher
from app.models.schema import (
    AccountRole,
    AgentRun,
    AIProviderConfig,
    AIUsageAttempt,
    AIUsageCoverage,
    AIUsageDaily,
    AIUsageWork,
    DataSharingSettings,
    FeatureFlag,
    MdmConnection,
    ShareLog,
)
from tests.agent.test_agent_run import answer, asks, says
from tests.test_run_grant import ASKER
from tests.test_run_grant_db import change, client, minted, people, second, set_policy, sign_in, trail  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

MODEL = run.AGENT_MODELS[1]
# A local address nothing listens at: the stand-in answers in its place, and nothing is dialled.
CARD = "http://127.0.0.1:9/v1"
CONNECTION = "the route test's jamf"
QUESTION = "Which provider is the route test's connection?"
PROVIDER = {"kind": "value", "cites": {"call": 1, "record": CONNECTION, "field": "provider"}, "says": "jamf"}
HOME = {"X-Expected-Tenant-ID": str(OPERATIONAL_TENANT_ID)}
ABSENT = {"detail": "Run not found", "reason": "not_found"}
ABSENT_BYTES = b'{"detail":"Run not found","reason":"not_found"}'
CHANGED = (409, {"detail": routes.ORGANIZATION_CHANGED, "reason": "organization_changed"})


class Server:
    """A stand-in model server. With `hold`, a reply waits until the test lets it go; the first
    `free` replies do not wait."""

    def __init__(self, *replies: Any, hold: bool = False, status: int = 200, free: int = 0) -> None:
        self.replies, self.status, self.free = list(replies), status, free
        self.bodies: list[dict[str, Any]] = []
        self.reached, self.go = asyncio.Event(), asyncio.Event()
        if not hold:
            self.go.set()
        self.transport = httpx.MockTransport(self.handle)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        if len(self.bodies) > self.free:
            self.reached.set()
            await self.go.wait()
        return httpx.Response(self.status, json=self.replies.pop(0) if len(self.replies) > 1 else self.replies[0])


def answers() -> Server:
    """A model that lists the connections and then answers from the list."""
    return Server(asks(("list_connections", {})), says(answer(PROVIDER)))


async def _in_home(statement) -> None:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(statement)
        await db.commit()


async def _switch(key: str, on: bool, tenant_id: uuid.UUID = OPERATIONAL_TENANT_ID) -> None:
    async with session_for_tenant(tenant_id) as db:
        await db.execute(delete(FeatureFlag).where(FeatureFlag.key == key))
        if on:
            db.add(FeatureFlag(key=key, enabled=True))
        await db.commit()


async def _consent(on: bool, tenant_id: uuid.UUID = OPERATIONAL_TENANT_ID) -> None:
    from app.core.sharing import get_or_create_settings

    async with session_for_tenant(tenant_id) as db:
        (await get_or_create_settings(db)).ai_inference = on
        await db.commit()


async def _card(base_url: str | None = CARD, model: str = MODEL, tenant_id: uuid.UUID = OPERATIONAL_TENANT_ID) -> None:
    """The organization's OpenAI-compatible card as saved, or none."""
    async with session_for_tenant(tenant_id) as db:
        await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == Provider.openai_compatible.value))
        if base_url:
            await save_config(
                db,
                Provider.openai_compatible,
                host_reach=None,
                base_url=base_url,
                model=model,
                reasoning_effort=None,
                api_key=None,
                clear_key=False,
                updated_by=None,
                service_label="Local stand-in",
                service_kind="ollama",
            )
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def ready(people, monkeypatch):  # noqa: F811
    """The asker's organization with everything a run needs, and one connection to ask about.
    Afterwards nothing of it is left, and no run or grant is still held."""
    await _sweep()  # what a run of these tests that was stopped part-way left
    SINCE.append(datetime.now(UTC))
    await _switch(AGENT_FLAG, True)
    await _switch(AI_FEATURES_FLAG, True)
    await _consent(True)
    await _card()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(MdmConnection(name=CONNECTION, provider="jamf", base_url="https://route-test.example.com", is_active=False))
        await db.commit()
    try:
        yield people
    finally:
        await agent_runs.stop_all()
        left = dict(agent_runs._held), dict(run_grant._live)
        agent_runs._held.clear()
        run_grant._live.clear()
        await _switch(AGENT_FLAG, False)
        await _switch(AI_FEATURES_FLAG, False)
        await _consent(False)
        await _card(None)
        await _sweep()
        SINCE.clear()
        assert left == ({}, {}), "a test left a run or a grant held"


# When the test in progress began: the share log names no feature, so its rows are told by their time.
SINCE: list[datetime] = []
MARKED = "ZQ-FLEET-MARKER"


async def _sweep() -> None:
    """Remove what these tests write in the operational organization, and only that: the connection
    they ask about, every run's row, and the agent's own usage and share-log rows."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(delete(MdmConnection).where(MdmConnection.name.in_([CONNECTION, MARKED])))
        await db.execute(delete(AgentRun))
        for model in (AIUsageAttempt, AIUsageWork, AIUsageDaily):
            await db.execute(delete(model).where(model.feature == run.FEATURE))
        if SINCE:
            await db.execute(delete(ShareLog).where(ShareLog.occurred_at >= SINCE[0]))
        await db.commit()


def _stands_in(monkeypatch, server: Server) -> Server:
    monkeypatch.setattr(routes, "transport_override", server.transport)
    return server


def _answering(monkeypatch, names: dict[str, Any]) -> list[str]:
    """Lookups of these names answered here: with a list of addresses, or by raising what is given.
    Any other name is looked up as before. The names asked for are returned as they come."""
    loop, asked = asyncio.get_running_loop(), []
    real = loop.getaddrinfo

    async def lookup(host, port, **given):
        if host not in names:
            return await real(host, port, **given)
        asked.append(host)
        if isinstance(names[host], BaseException):
            raise names[host]
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in names[host]]

    monkeypatch.setattr(loop, "getaddrinfo", lookup)
    return asked


async def _until(true, within: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + within
    while not true():
        assert asyncio.get_running_loop().time() < deadline, "it did not come true"
        await asyncio.sleep(0.02)


@asynccontextmanager
async def signed_in(email: str):
    """A browser signed in as this person, closed afterwards."""
    browser = client()
    try:
        yield await sign_in(browser, email)
    finally:
        await browser.aclose()


async def _ended(browser: httpx.AsyncClient, run_id: str, within: float = 10.0) -> dict:
    """Poll as the page does until the run has ended."""
    deadline = asyncio.get_running_loop().time() + within
    while True:
        shown = await browser.get(f"/api/agent/runs/{run_id}")
        assert shown.status_code == 200, shown.text
        if shown.json()["status"] == "ended":
            return shown.json()
        assert asyncio.get_running_loop().time() < deadline, "the run did not end"
        await asyncio.sleep(0.02)


async def _rows(tenant_id: uuid.UUID = OPERATIONAL_TENANT_ID) -> list[AgentRun]:
    async with session_for_tenant(tenant_id) as db:
        return list((await db.scalars(select(AgentRun).order_by(AgentRun.started_at))).all())


async def _all(model) -> list[Any]:
    """The rows of the agent's own that the test in progress wrote: usage rows name their feature,
    and the share log's are told by their time."""
    mine = model.occurred_at >= SINCE[0] if model is ShareLog else model.feature == run.FEATURE
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return list((await db.scalars(select(model).where(mine))).all())


def _records(action: str, account_id: str) -> list[dict]:
    """The organization's audit records of one action that this test's person is the actor of."""
    return [row for row in trail(OPERATIONAL_TENANT_ID, action) if row["actor_id"] == account_id]


async def _ask(browser: httpx.AsyncClient, question: str = QUESTION, headers: dict | None = HOME) -> httpx.Response:
    return await browser.post("/api/agent/runs", json={"question": question}, headers=headers or {})


def _nothing_held() -> bool:
    return agent_runs._held == {} and run_grant._live == {}


def _described(name: str) -> set[str]:
    """The keys the API description gives one of the routes' shapes."""
    return set(app.openapi()["components"]["schemas"][name]["properties"])


# --- A question to an answer -------------------------------------------------------------------


async def test_a_question_starts_a_run_and_the_poll_reads_its_answer(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, answers())
    async with signed_in(ready.asker) as browser:
        started = await browser.post("/api/agent/runs", json={"question": QUESTION}, headers=HOME)
        assert started.status_code == 202, started.text
        assert started.headers["cache-control"] == "no-store"
        first = started.json()
        assert (first["status"], first["outcome"], first["answer"], first["trail"]) == ("running", None, None, [])
        assert first["question"] == QUESTION

        done = await _ended(browser, first["id"])

    # As served, a run is whole: every key the API description gives it, running or ended.
    assert set(first) == set(done) == _described("AgentRunOut")
    assert set(done["counts"]) == _described("AgentCountsOut") and set(done["trail"][0]) == _described("AgentTrailOut")
    assert set(done["answer"]) == _described("AgentAnswerOut") and set(done["answer"]["facts"][0]) == _described("AgentFactOut")

    assert (done["id"], done["status"], done["outcome"], done["outcomeLabel"]) == (first["id"], "ended", "answered", "Answered")
    assert [fact["text"] for fact in done["answer"]["facts"]] == [f"{CONNECTION}: provider is jamf"]
    assert [fact["value"] for fact in done["answer"]["facts"]] == ["jamf"]
    assert done["refusal"] is None and done["answer"]["likelyCause"] is None
    assert [(entry["call"], entry["tool"], entry["ok"]) for entry in done["trail"]] == [(1, "list_connections", True)]
    assert (done["counts"]["modelCalls"], done["counts"]["toolCalls"]) == (2, 1)
    assert (done["provider"], done["model"]) == ("openai_compatible", MODEL)
    assert len(server.bodies) == 2
    assert agent_runs._held == {} and run_grant._live == {}

    # One id: the row, the work AI Activity shows and every attempt under it, and both audit records.
    (row,) = await _rows()
    assert str(row.id) == done["id"] and row.account_id == ready.asker_id
    assert [str(work.id) for work in await _all(AIUsageWork)] == [done["id"]]
    assert {str(attempt.work_id) for attempt in await _all(AIUsageAttempt)} == {done["id"]}
    (begun,), (over,) = _records("agent.run.started", ready.asker_id), _records("agent.run.ended", ready.asker_id)
    assert (begun["target_type"], begun["target_id"]) == (over["target_type"], over["target_id"]) == ("agent_run", done["id"])
    assert (over["actor_type"], over["actor_label"], over["outcome"]) == ("account", ready.asker, "answered")
    assert over["metadata"] == {"model_calls": 2, "tool_calls": 1}
    # The start is recorded before anything leaves, and the end after the last call left.
    sent = sorted(share.occurred_at for share in await _all(ShareLog))
    stamp = lambda record: datetime.fromisoformat(record["occurred_at"].replace("Z", "+00:00"))  # noqa: E731
    assert len(sent) == 2 and stamp(begun) <= sent[0] and sent[-1] <= stamp(over)


# --- Who may ask, and what must be on first ------------------------------------------------------


async def test_with_the_switch_off_each_route_answers_409_and_reads_nothing(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, answers())
    async with signed_in(ready.asker) as browser:
        kept = (await _ended(browser, (await _ask(browser)).json()["id"]))["id"]
        await _switch(AGENT_FLAG, False)
        refused = [
            await _ask(browser),
            await browser.get(f"/api/agent/runs/{kept}"),
            await browser.post(f"/api/agent/runs/{kept}/stop"),
        ]
        off = (409, {"detail": routes.FLAG_OFF, "reason": "agent_off"})
        assert [(answer.status_code, answer.json()) for answer in refused] == [off] * 3
        assert {answer.headers["cache-control"] for answer in refused} == {"no-store"}
        # A page of another organization is told so first: this switch would be the other's.
        other_page = await browser.get(f"/api/agent/runs/{kept}", headers={"X-Expected-Tenant-ID": str(uuid.uuid4())})
        assert (other_page.status_code, other_page.json()) == CHANGED

        # The row is kept, and it reads again once the switch is back on.
        await _switch(AGENT_FLAG, True)
        assert (await browser.get(f"/api/agent/runs/{kept}")).json()["outcome"] == "answered"
    assert len(await _rows()) == 1 and len(server.bodies) == 2
    assert len(_records("agent.run.started", ready.asker_id)) == 1


async def test_a_personal_api_token_is_refused_on_each_route(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, answers())
    token = await minted(ready.asker_id, ["device:read", "connection:read"])
    run_id, began = uuid.uuid4(), datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    async with client() as caller:
        caller.headers["Authorization"] = f"Bearer {token}"
        refused = [
            await _ask(caller),
            await caller.get(f"/api/agent/runs/{run_id}"),
            await caller.post(f"/api/agent/runs/{run_id}/stop"),
        ]
    no_session = (403, {"detail": run_grant.SESSION_ONLY, "reason": "not_a_session"})
    assert [(answer.status_code, answer.json()) for answer in refused] == [no_session] * 3
    # Each refusal is in the trail, under the token's own actor.
    denied = [row for row in trail(OPERATIONAL_TENANT_ID, "authz.denied") if row["occurred_at"] >= began]
    assert {row["metadata"]["reason"] for row in denied} == {"session_only"}
    assert sorted(row["target_id"] for row in denied) == sorted(
        ["/api/agent/runs", f"/api/agent/runs/{run_id}", f"/api/agent/runs/{run_id}/stop"]
    )
    assert await _rows() == [] and server.bodies == [] and _nothing_held()


async def test_a_grant_that_refuses_after_the_routes_own_checks_is_answered_with_its_word(ready, monkeypatch) -> None:
    """The route asks the grant's two questions of a person first, and the grant decides again when
    it is made. A refusal it gives then is answered as the route's own, and the place taken for the
    run is given back."""
    server = _stands_in(monkeypatch, answers())

    def refuses(principal, run_id):
        raise run_grant.RunRefused("no_read_permissions", "a sentence of the grant's own")

    monkeypatch.setattr(run_grant, "acting_for", refuses)
    async with signed_in(ready.asker) as browser:
        asked = await _ask(browser)
    status, sentence = routes.REFUSALS["no_read_permissions"]
    assert (asked.status_code, asked.json()) == (status, {"detail": sentence, "reason": "no_read_permissions"})
    assert await _rows() == [] and server.bodies == [] and _nothing_held()
    assert _records("agent.run.started", ready.asker_id) == []


async def test_an_mcp_connections_credential_is_refused_on_each_route(ready, monkeypatch) -> None:
    """A credential made for an MCP client is good at the MCP endpoint and nowhere else. The sign-in
    check refuses it before any of these routes runs, so its answer is that check's own."""
    server = _stands_in(monkeypatch, answers())
    token = await minted(ready.asker_id, ["mcp:connect", "device:read"], name="an MCP client")
    run_id = uuid.uuid4()
    async with client() as caller:
        caller.headers["Authorization"] = f"Bearer {token}"
        refused = [
            await _ask(caller),
            await caller.get(f"/api/agent/runs/{run_id}"),
            await caller.post(f"/api/agent/runs/{run_id}/stop"),
        ]
    not_here = (403, {"detail": "MCP connection credentials can only be used through the MCP endpoint."})
    assert [(answer.status_code, answer.json()) for answer in refused] == [not_here] * 3, "no word of these routes' own"
    assert await _rows() == [] and server.bodies == [] and _nothing_held()


async def test_a_session_that_owes_its_second_factor_is_refused_on_each_route_by_the_sign_in_check(ready, monkeypatch) -> None:
    """The organization asks everyone for two-step sign-in and this person has not set it up. The
    sign-in check refuses every route but the ones that set it up, these three among the refused,
    with its own sentence and no reason word of these routes. Nothing of a run is read or written."""
    from app.core.auth import MFA_ENROLMENT_REQUIRED

    server = _stands_in(monkeypatch, answers())
    run_id = uuid.uuid4()
    await set_policy("everyone")
    try:
        async with signed_in(ready.asker) as asker:
            refused = [
                await _ask(asker),
                await asker.get(f"/api/agent/runs/{run_id}"),
                await asker.post(f"/api/agent/runs/{run_id}/stop"),
            ]
    finally:
        await set_policy("off")
    assert [(answer.status_code, answer.json()) for answer in refused] == [(403, {"detail": MFA_ENROLMENT_REQUIRED})] * 3
    assert await _rows() == [] and server.bodies == [] and _nothing_held()
    assert _records("agent.run.started", ready.asker_id) == []


async def test_a_person_with_none_of_the_read_permissions_starts_no_run(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, answers())
    await change(delete(AccountRole).where(AccountRole.account_id == ready.viewer_id))
    async with signed_in(ready.viewer) as browser:
        refused = await _ask(browser)
    assert (refused.status_code, refused.json()) == (
        403,
        {"detail": run_grant.NO_READ_PERMISSIONS, "reason": "no_read_permissions"},
    )
    assert await _rows() == [] and server.bodies == [] and _nothing_held(), "and the place it took is free again"
    assert _records("agent.run.started", ready.viewer_id) == [] == _records("agent.run.ended", ready.viewer_id)


@pytest.mark.parametrize("lacking", ["ai features", "the consent", "a card", "a local card", "a free place"])
async def test_a_person_who_may_not_ask_learns_nothing_of_the_ai_the_card_or_the_place(ready, monkeypatch, lacking) -> None:
    """Whatever else would refuse the start, a person with no read permission is told only that."""
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    await change(delete(AccountRole).where(AccountRole.account_id == ready.viewer_id))
    async with signed_in(ready.asker) as asker, signed_in(ready.viewer) as viewer:
        if lacking == "a free place":
            assert (await _ask(asker)).status_code == 202
            await asyncio.wait_for(server.reached.wait(), 5)
        else:
            without = {"ai features": _ai_off, "the consent": _consent_off, "a card": _no_card, "a local card": _card_elsewhere}
            await without[lacking](ready)
            assert (await _ask(asker)).status_code == 409, "the organization does lack it"
        refused = await _ask(viewer)
        assert (refused.status_code, refused.json()) == (
            403,
            {"detail": run_grant.NO_READ_PERMISSIONS, "reason": "no_read_permissions"},
        )
        server.go.set()
        await _until(_nothing_held)
    assert _records("agent.run.started", ready.viewer_id) == []


async def _no_header(_) -> dict:
    return {}


async def _another_organization(_) -> dict:
    return {"X-Expected-Tenant-ID": str(uuid.uuid4())}


async def _ai_off(_) -> dict:
    await _switch(AI_FEATURES_FLAG, False)
    return HOME


async def _consent_off(_) -> dict:
    await _consent(False)
    return HOME


async def _no_card(_) -> dict:
    await _card(None)
    return HOME


async def _card_elsewhere(_) -> dict:
    await _card("https://models.example.com/v1")
    return HOME


async def _card_by_a_private_name(_) -> dict:
    await _card("http://ollama:11434/v1")
    return HOME


REFUSED_FIRST = [
    (_no_header, routes.ORGANIZATION_CHANGED, "organization_changed"),
    (_another_organization, routes.ORGANIZATION_CHANGED, "organization_changed"),
    (_ai_off, routes.AI_OFF, "ai_off"),
    (_consent_off, routes.AI_OFF, "ai_off"),
    (_no_card, routes.NO_CARD, "no_card"),
    (_card_elsewhere, routes.NOT_LOCAL, "card_not_local"),
    (_card_by_a_private_name, routes.NOT_LOCAL, "card_not_local"),
]


@pytest.mark.parametrize(
    ("without", "sentence", "word"), REFUSED_FIRST, ids=[without.__name__.strip("_") for without, *_ in REFUSED_FIRST]
)
async def test_a_start_that_lacks_something_answers_409_and_writes_nothing(ready, monkeypatch, without, sentence, word) -> None:
    server = _stands_in(monkeypatch, answers())
    headers = await without(ready)
    async with signed_in(ready.asker) as browser:
        refused = await _ask(browser, headers=headers)
    assert (refused.status_code, refused.json()) == (409, {"detail": sentence, "reason": word})
    assert await _rows() == [] and server.bodies == [] and _nothing_held()
    assert _records("agent.run.started", ready.asker_id) == []


NAMED = "http://models.internal:11434/v1"
NOT_LOCAL_BY_ADDRESS = [
    (NAMED, ["93.184.216.34"]),
    (NAMED, ["10.0.0.5", "93.184.216.34"]),
    (NAMED, socket.gaierror()),
    (NAMED, TimeoutError()),
    ("http://169.254.169.254/v1", None),
]


@pytest.mark.parametrize(
    ("base_url", "answer"),
    NOT_LOCAL_BY_ADDRESS,
    ids=["a public answer", "one public answer of two", "no answer", "a lookup that timed out", "a link-local literal"],
)
async def test_a_card_whose_name_reads_as_private_and_does_not_answer_so_starts_no_run(
    ready, monkeypatch, base_url, answer
) -> None:
    """The egress rule takes `.internal` by its ending and a link-local literal as private. What the
    name answers with decides: one address that is not local, or no answer, and nothing starts."""
    server = _stands_in(monkeypatch, answers())
    await _card(base_url)
    asked = _answering(monkeypatch, {"models.internal": answer})
    async with signed_in(ready.asker) as browser:
        refused = await _ask(browser)
    assert (refused.status_code, refused.json()) == (409, {"detail": routes.NOT_LOCAL, "reason": "card_not_local"})
    assert asked == ([] if answer is None else ["models.internal"]), "looked up once, before anything is taken or written"
    assert await _rows() == [] and server.bodies == [] and _nothing_held()
    assert _records("agent.run.started", ready.asker_id) == []


async def test_a_run_dials_the_one_address_its_cards_name_was_pinned_to_whatever_the_name_answers_later(
    ready, monkeypatch
) -> None:
    """The name is looked up when the question is asked. It answers with a private address then, and
    with a public one from the first model call on: every call of the run still goes to the first."""
    names, dialled = {"models.internal": ["10.0.0.5"]}, []

    class Watched(Server):
        async def handle(self, request: httpx.Request) -> httpx.Response:
            dialled.append((request.url.host, request.url.port, request.headers["host"]))
            names["models.internal"] = ["93.184.216.34"]
            return await super().handle(request)

    server = _stands_in(monkeypatch, Watched(asks(("list_connections", {})), says(answer(PROVIDER))))
    await _card(NAMED)
    asked = _answering(monkeypatch, names)
    async with signed_in(ready.asker) as browser:
        started = await _ask(browser)
        assert started.status_code == 202, started.text
        done = await _ended(browser, started.json()["id"])
    assert done["outcome"] == "answered" and len(server.bodies) == 2
    assert dialled == [("10.0.0.5", 11434, "models.internal:11434")] * 2, "the pinned address, under the card's own name"
    assert asked and asked[0] == "models.internal", "the pin's lookup, when the question was asked"
    # The share log names the card as the administrator saved it, never the address.
    assert {share.endpoint for share in await _all(ShareLog)} == {"http://models.internal:11434"}


@pytest.mark.parametrize(
    "address", ["http://localhost:9/v1", "http://host.docker.internal:9/v1", "http://10.1.2.3:9/v1", "http://[::1]:9/v1"]
)
async def test_a_card_at_this_machine_or_a_private_network_may_run_the_agent(ready, monkeypatch, address) -> None:
    _stands_in(monkeypatch, Server(says(answer())))
    _answering(monkeypatch, {"host.docker.internal": ["192.168.65.254", "fdc4:f303:9324::254"]})  # as a container sees it
    await _card(address)
    async with signed_in(ready.asker) as browser:
        started = await _ask(browser)
        assert started.status_code == 202, started.text
        assert (await _ended(browser, started.json()["id"]))["outcome"] == "no_answer"


# --- Every ending closes the row, the grant and the place -----------------------------------------


def _refused_by_the_check() -> Server:
    wrong = PROVIDER | {"says": "fleet"}
    return Server(asks(("list_connections", {})), says(answer(wrong)))


ENDINGS = [
    ("no_answer", lambda: Server(says(answer())), MODEL),
    ("answer_refused", _refused_by_the_check, MODEL),
    ("model_error", lambda: Server({"error": "down"}, status=500), MODEL),
    ("model_not_listed", answers, "a-model-nobody-listed"),
]


@pytest.mark.parametrize(("outcome", "model_server", "model"), ENDINGS, ids=[word for word, _, _ in ENDINGS])
async def test_each_ending_is_on_the_row_with_its_label_and_leaves_nothing_held(
    ready, monkeypatch, outcome, model_server, model
) -> None:
    _stands_in(monkeypatch, model_server())
    await _card(model=model)
    async with signed_in(ready.asker) as browser:
        done = await _ended(browser, (await _ask(browser)).json()["id"])
    assert (done["outcome"], done["outcomeLabel"]) == (outcome, agent_runs.LABELS[outcome])
    # No answer and a refused one each carry the check's own reason and sentence, and no fact.
    assert done["answer"] is None and (done["refusal"] is not None) == (outcome in ("no_answer", "answer_refused"))
    if done["refusal"]:
        assert set(done["refusal"]) == {"reason", "fact", "message"}
    assert _nothing_held()
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"]) == (done["id"], outcome)


async def test_a_fault_ends_the_run_as_an_error_of_the_products_own(ready, monkeypatch, caplog) -> None:
    async def broken(*_, **__):
        raise RuntimeError("the run broke")

    monkeypatch.setattr(routes, "run_question", broken)
    caplog.set_level(logging.ERROR, logger="app.api.agent")
    async with signed_in(ready.asker) as browser:
        done = await _ended(browser, (await _ask(browser)).json()["id"])
    assert (done["outcome"], done["outcomeLabel"]) == ("internal_error", run.INTERNAL_ERROR_LABEL)
    assert (done["answer"], done["detail"], done["trail"]) == (None, None, [])
    assert _nothing_held() and [row["outcome"] for row in _records("agent.run.ended", ready.asker_id)] == ["internal_error"]
    assert "an agent run failed: RuntimeError at test_agent_route_db.py:" in caplog.text
    assert f"(run {done['id']})" in caplog.text, "the fault's type, where it was raised and the run"
    assert "the run broke" not in caplog.text and QUESTION not in caplog.text, "never the fault's text"


@pytest.mark.parametrize("row_written", [False, True])
async def test_a_start_that_fails_after_its_grant_leaves_no_grant_no_place_and_no_running_row(
    ready, monkeypatch, caplog, row_written
) -> None:
    def broken(*_, **__):
        raise RuntimeError("the start broke")

    # Before the row is written, or after it and before the task exists.
    monkeypatch.setattr(routes, "_asked_from", broken) if row_written else monkeypatch.setattr(agent_runs, "start", broken)
    caplog.set_level(logging.INFO)
    async with signed_in(ready.asker) as browser:
        with pytest.raises(RuntimeError, match="the start broke"):
            await _ask(browser)
    assert _nothing_held()
    # The request log has the fault, as for every route: its type, its text and where it was raised.
    failed = [record for record in caplog.records if (record.name, record.levelname) == ("app.request", "ERROR")]
    assert len(failed) == 1 and "RuntimeError: the start broke" in caplog.text
    assert QUESTION not in caplog.text, "and nothing logged on the way holds the question"
    (begun,), (over,) = _records("agent.run.started", ready.asker_id), _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"]) == (begun["target_id"], "internal_error")
    written = [(str(row.id), row.outcome, row.finished_at is not None) for row in await _rows()]
    assert written == ([(begun["target_id"], "internal_error", True)] if row_written else [])


async def test_the_task_is_handed_a_cut_of_the_request_and_never_the_request(ready, monkeypatch) -> None:
    seen = {}

    async def watched(place, grant, card, address, question, asked_from, application):
        seen.update(asked_from=asked_from, grant=grant, place=place, address=address)

    monkeypatch.setattr(routes, "_answer", watched)
    async with signed_in(ready.asker) as browser:
        browser.headers["User-Agent"] = "the asking browser"
        started = await _ask(browser)
        assert started.status_code == 202
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    cut = seen["asked_from"]
    assert set(cut) <= {"type", "asgi", "http_version", "scheme", "server", "client", "headers"}
    assert dict(cut["headers"]) == {b"user-agent": b"the asking browser"}, "no cookie, no CSRF token, no state"
    assert run_grant.RUN_GRANT_KEY not in cut and seen["grant"].run_id == seen["place"].run_id
    assert seen["address"] == "127.0.0.1", "and the one address the card was pinned to"
    assert _nothing_held(), "the stand-in task returned, and its end closed the grant and the place"


# --- One at a time, and stopping one --------------------------------------------------------------


async def test_one_run_on_a_pod_and_the_next_person_is_told_to_wait(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    async with signed_in(ready.asker) as asker, signed_in(ready.admin) as other:
        first = await _ask(asker)
        assert first.status_code == 202
        await asyncio.wait_for(server.reached.wait(), 5)

        again, someone = await _ask(asker), await _ask(other)
        going = first.json()["id"]
        # The person's own refusal names their run, which they can read; the other person's names nothing.
        assert (again.status_code, again.json()) == (429, {"detail": routes.OWN_RUN, "reason": "own_run", "runId": going})
        assert (await asker.get(f"/api/agent/runs/{going}")).json()["status"] == "running"
        assert (someone.status_code, someone.json()) == (429, {"detail": routes.OTHER_RUN, "reason": "other_run"})
        assert going not in someone.text + str(someone.headers), "nothing of another person's run"
        assert again.headers["cache-control"] == "no-store" == someone.headers["cache-control"]
        assert f"{run.RUN_SECONDS:g} seconds" in routes.OTHER_RUN
        assert len(await _rows()) == 1, "a refused start wrote no row"

        server.go.set()
        await _ended(asker, first.json()["id"])
        after = await _ask(other)
        assert after.status_code == 202, "the place was given back"
        await _ended(other, after.json()["id"])
    assert _nothing_held()


async def test_the_person_who_asked_stops_their_run_and_nobody_else_does(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    async with signed_in(ready.asker) as asker, signed_in(ready.admin) as other:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)
        (grant,) = run_grant._live.values()

        theirs = await other.post(f"/api/agent/runs/{run_id}/stop")
        assert (theirs.status_code, theirs.json()) == (404, ABSENT) and run_grant.live(grant) is grant

        stopped = await asker.post(f"/api/agent/runs/{run_id}/stop")
        assert stopped.status_code == 200 and stopped.headers["cache-control"] == "no-store"
        done = stopped.json()
        assert (done["status"], done["outcome"], done["outcomeLabel"]) == ("ended", "stopped", agent_runs.LABELS["stopped"])
        assert (done["answer"], done["refusal"], done["trail"]) == (None, None, [])
        assert _nothing_held() and run_grant.live(grant) is None

        # The grant reads nothing more, and a run that has ended comes back as it is.
        dispatcher = Dispatcher(app)
        with pytest.raises(APIError) as refused:
            await dispatcher.read(ASKER, grant, "GET", "/api/system/version")
        await dispatcher.close()
        assert refused.value.status == 401
        again, read = await asker.post(f"/api/agent/runs/{run_id}/stop"), await asker.get(f"/api/agent/runs/{run_id}")
        assert again.json() == done == read.json()
    assert [row["outcome"] for row in _records("agent.run.ended", ready.asker_id)] == ["stopped"]
    await asyncio.gather(*run._closing)
    (work,) = await _all(AIUsageWork)
    assert (str(work.id), work.outcome, work.reason) == (run_id, "failed", "interrupted")


async def test_a_stopped_run_keeps_the_calls_it_had_made_and_its_counts(ready, monkeypatch) -> None:
    """The person who stops a run sees what ran, and what it read is counted: on the row, on the
    read and in the end record. Pressed twice, the stop is still one ending."""
    # The model asks for one tool and is answered; its second call is the one the stop cuts off.
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True, free=1))
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)
        first, second = await asyncio.gather(*(asker.post(f"/api/agent/runs/{run_id}/stop") for _ in range(2)))
        assert (first.status_code, second.status_code) == (200, 200)
        done = first.json()
        assert done == second.json() == (await asker.get(f"/api/agent/runs/{run_id}")).json()
    assert (done["outcome"], done["outcomeLabel"]) == ("stopped", agent_runs.LABELS["stopped"])
    assert (done["answer"], done["refusal"], done["detail"]) == (None, None, None), "no word of the run's own"
    assert [(call["call"], call["tool"], call["ok"]) for call in done["trail"]] == [(1, "list_connections", True)]
    counts = done["counts"]
    # One model call was answered and counted. The one cut off returned nothing to count.
    assert (counts["modelCalls"], counts["toolCalls"], counts["inputTokens"], counts["outputTokens"]) == (1, 1, 1000, 20)
    assert counts["seconds"] > 0 and (done["provider"], done["model"]) == ("openai_compatible", MODEL)
    (row,) = await _rows()
    assert (row.outcome, row.input_tokens, row.model_calls, len(row.trail)) == ("stopped", 1000, 1, 1)
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"], over["metadata"]) == (run_id, "stopped", {"model_calls": 1, "tool_calls": 1})
    assert _nothing_held()


async def test_when_another_process_settles_the_row_first_the_end_record_says_what_the_row_says(ready, monkeypatch) -> None:
    """Two processes on one database. This one holds the run; another, which does not and takes the
    run's time to be up, settles the row in the instant the person stops it. The settle is first,
    so the stop's write waits for it and ends nothing. The settle wrote the row, so it writes the
    record; the task whose write ended nothing writes none. One record, with the row's word."""
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    async with signed_in(ready.asker) as asker, session_for_tenant(OPERATIONAL_TENANT_ID) as other:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)

        reached, go, commit = asyncio.Event(), asyncio.Event(), other.commit

        async def held_before_its_commit() -> None:
            reached.set()
            await go.wait()
            await commit()

        with monkeypatch.context() as elsewhere:  # the other process: it holds no run, and its clock says time is up
            elsewhere.setattr(other, "commit", held_before_its_commit)
            elsewhere.setattr(agent_runs, "_held", {})
            elsewhere.setattr(agent_runs, "longest_run_seconds", lambda: 0.0)
            settling = asyncio.create_task(agent_runs.settle(other, only=uuid.UUID(run_id)))
            await asyncio.wait_for(reached.wait(), 5)  # the settle has changed the row and not committed
        assert agent_runs.held(uuid.UUID(run_id)) is not None, "this process still holds the run"

        stopping = asyncio.create_task(asker.post(f"/api/agent/runs/{run_id}/stop"))
        waited, _ = await asyncio.wait({stopping}, timeout=0.5)
        assert not waited, "the stop's write waits for the settle: both name the one row"
        go.set()
        assert await asyncio.wait_for(settling, 5) == 1
        stopped = await asyncio.wait_for(stopping, 10)
        done = stopped.json()
    assert stopped.status_code == 200 and (done["status"], done["outcome"]) == ("ended", "interrupted")
    assert [row.outcome for row in await _rows()] == ["interrupted"], "the first ending holds"
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"]) == (run_id, "interrupted"), "the record says what the row says"
    assert over["metadata"] == {"model_calls": 0, "tool_calls": 0} and _nothing_held()


async def test_the_application_stopping_ends_a_held_run_as_interrupted(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)
        assert await agent_runs.stop_all() == 1
        done = (await asker.get(f"/api/agent/runs/{run_id}")).json()
    assert (done["outcome"], done["outcomeLabel"]) == ("interrupted", agent_runs.LABELS["interrupted"])
    assert _nothing_held() and [row["outcome"] for row in _records("agent.run.ended", ready.asker_id)] == ["interrupted"]
    await asyncio.gather(*run._closing)
    assert [(work.outcome, work.reason) for work in await _all(AIUsageWork)] == [("failed", "interrupted")]


async def test_the_switch_turned_off_ends_a_run_in_progress_at_its_next_model_call(ready, monkeypatch) -> None:
    """Off, the three routes refuse, its own person's stop included. So the run ends itself: it reads
    the switch before each model call, and the call after the switch went off is never sent."""
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True))
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)  # the first model call is with the model
        await _switch(AGENT_FLAG, False)
        off = (409, {"detail": routes.FLAG_OFF, "reason": "agent_off"})
        for refused in (await asker.get(f"/api/agent/runs/{run_id}"), await asker.post(f"/api/agent/runs/{run_id}/stop")):
            assert (refused.status_code, refused.json()) == off
        assert agent_runs.held(uuid.UUID(run_id)) is not None, "the refused stop stopped nothing"

        server.go.set()  # the reply comes back and its tool call runs; the next model call is the one not sent
        await _until(_nothing_held)
        assert len(server.bodies) == 1
        await _switch(AGENT_FLAG, True)
        done = (await asker.get(f"/api/agent/runs/{run_id}")).json()
    assert (done["status"], done["outcome"], done["outcomeLabel"]) == ("ended", "agent_off", agent_runs.LABELS["agent_off"])
    assert done["detail"] == routes.FLAG_OFF == run.AGENT_OFF and (done["answer"], done["refusal"]) == (None, None)
    assert [(call["call"], call["tool"], call["ok"]) for call in done["trail"]] == [(1, "list_connections", True)]
    assert (done["counts"]["modelCalls"], done["counts"]["toolCalls"], done["counts"]["inputTokens"]) == (1, 1, 1000)
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"], over["metadata"]) == (run_id, "agent_off", {"model_calls": 1, "tool_calls": 1})
    assert len(await _all(ShareLog)) == 1, "the call that was not sent is in no share log"
    assert [(work.outcome, work.reason) for work in await _all(AIUsageWork)] == [("skipped", "agent_off")]


CARD_ROUTE = "/api/system/ai/configs/openai_compatible"
OLD_KEY = "the-old-card's-fake-key"


async def _save(admin: httpx.AsyncClient, base_url: str = CARD, **more: Any) -> None:
    """The card as an administrator saves it on Settings > AI."""
    saved = await admin.put(CARD_ROUTE, json={"baseUrl": base_url, "model": MODEL, **more})
    assert saved.status_code == 200, saved.text


async def _remove(admin: httpx.AsyncClient) -> None:
    removed = await admin.delete(CARD_ROUTE)
    assert removed.status_code == 204, removed.text


CARD_CHANGES = {
    "removed": _remove,
    "another key": lambda admin: _save(admin, apiKey="another-fake-key"),
    "its key removed": lambda admin: _save(admin, clearKey=True),
    "another address": lambda admin: _save(admin, "http://127.0.0.1:10/v1", apiKey="another-fake-key"),
    "saved again as it was": _save,
}


@pytest.mark.parametrize("change", CARD_CHANGES)
async def test_a_card_saved_or_removed_while_a_run_uses_it_ends_the_run_at_the_next_call(ready, monkeypatch, change) -> None:
    """A saved card is an administrator's permission to dial it. The run reads the card's stamp
    before each model call, so the server the card no longer names is sent nothing more."""
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True))
    async with signed_in(ready.asker) as asker, signed_in(ready.admin) as admin:
        await _save(admin, apiKey=OLD_KEY)
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)  # the first model call is with the model
        await CARD_CHANGES[change](admin)
        server.go.set()  # the reply comes back and its tool call runs; the next model call is the one not sent
        done = await _ended(asker, run_id)
    assert len(server.bodies) == 1 and len(await _all(ShareLog)) == 1, "nothing was sent, and nothing logged as sent"
    assert (done["outcome"], done["outcomeLabel"]) == ("card_changed", "Stopped: the model card was changed or removed")
    assert done["detail"] == routes.CARD_CHANGED and "127.0.0.1" not in done["detail"] and done["answer"] is None
    assert [(call["call"], call["tool"], call["ok"]) for call in done["trail"]] == [(1, "list_connections", True)]
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["outcome"], over["metadata"]) == ("card_changed", {"model_calls": 1, "tool_calls": 1})
    assert [(work.outcome, work.reason) for work in await _all(AIUsageWork)] == [("skipped", "card_changed")]


async def test_a_window_measured_while_a_run_uses_the_card_does_not_end_the_run(ready, monkeypatch) -> None:
    """A measurement is written on the card and is no save: no administrator changed what they stand behind."""
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True))
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)
        card = {"base_url": CARD, "model": MODEL, "host_reach": effective_reach(Provider.openai_compatible, None).value}
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            assert await keep_window(db, Provider.openai_compatible, **card, window={**card, "tokens": 32_768})
        server.go.set()
        done = await _ended(asker, run_id)
    assert done["outcome"] == "answered" and len(server.bodies) == 2


@pytest.mark.parametrize("removed", [True, False], ids=["removed", "left as it is"])
async def test_a_card_that_prefers_a_loaded_model_is_asked_nothing_once_it_is_removed(ready, monkeypatch, removed) -> None:
    """Which model is loaded is asked of the card's server with its key, before any model call."""
    judged, go, real, arrived = asyncio.Event(), asyncio.Event(), routes.judged_endpoint, []

    async def judge(*given, **named):
        found = await real(*given, **named)
        judged.set()
        await go.wait()
        return found

    def ollama(request: httpx.Request) -> httpx.Response:
        arrived.append(request.url.path)
        loaded = {"/api/ps": {"models": [{"name": MODEL}]}, "/api/show": {"capabilities": ["completion"]}}
        return httpx.Response(200, json=loaded.get(request.url.path) or says(answer()))

    async with signed_in(ready.asker) as asker, signed_in(ready.admin) as admin:
        await _save(admin, apiKey=OLD_KEY, ollamaPolicy={"preferences": [MODEL], "fallback": MODEL})
        monkeypatch.setattr(routes, "judged_endpoint", judge)
        monkeypatch.setattr(routes, "transport_override", httpx.MockTransport(ollama))
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(judged.wait(), 5)
        if removed:
            await _remove(admin)
        go.set()
        done = await _ended(asker, run_id)
    ended = (done["outcome"], done["detail"], done["counts"]["modelCalls"])
    if removed:
        assert arrived == [] and await _all(ShareLog) == [] and ended == ("card_changed", routes.CARD_CHANGED, 0)
    else:
        assert arrived == ["/api/ps", "/api/show", "/v1/chat/completions"] and ended == ("no_answer", None, 1)


async def test_a_run_whose_ending_could_not_be_written_is_recorded_once_when_its_row_is_settled(
    ready, monkeypatch, caplog
) -> None:
    """The database refuses the run's last write. The task records no end it did not write; the row
    stays running, and whoever settles it writes the one record, under the word the row then holds."""
    _stands_in(monkeypatch, answers())

    async def refused(db, *given):
        raise RuntimeError(f"[parameters: {QUESTION}]")

    caplog.set_level(logging.ERROR, logger="app.api.agent")
    async with signed_in(ready.asker) as asker:
        with monkeypatch.context() as down:
            down.setattr(agent_runs, "finish", refused)
            run_id = (await _ask(asker)).json()["id"]
            await _until(_nothing_held)
        assert _records("agent.run.ended", ready.asker_id) == [] and [row.outcome for row in await _rows()] == [None]
        assert "an agent run's ending was not written: RuntimeError at test_agent_route_db.py:" in caplog.text
        assert f"(run {run_id})" in caplog.text and QUESTION not in caplog.text and "parameters" not in caplog.text
        assert (await asker.get(f"/api/agent/runs/{run_id}")).json()["status"] == "running", "not yet past a run's time"

        long_ago = datetime.now(UTC) - timedelta(seconds=agent_runs.longest_run_seconds() + 5)
        await _in_home(update(AgentRun).where(AgentRun.id == uuid.UUID(run_id)).values(started_at=long_ago))
        read = (await asker.get(f"/api/agent/runs/{run_id}")).json()
        assert (read["status"], read["outcome"]) == ("ended", "interrupted")
        assert (await asker.get(f"/api/agent/runs/{run_id}")).json() == read
    (over,) = _records("agent.run.ended", ready.asker_id)
    assert (over["target_id"], over["outcome"], over["actor_type"], over["target_type"]) == (
        run_id,
        "interrupted",
        "account",
        "agent_run",
    )
    assert over["metadata"] == {"model_calls": 0, "tool_calls": 0}
    (begun,) = _records("agent.run.started", ready.asker_id)
    assert begun["target_id"] == run_id, "one start, one end"


async def test_the_mac_apps_sentence_that_names_the_cards_port_is_not_stored_or_shown(ready, monkeypatch, caplog) -> None:
    """In the Mac app the door proves which account listens at a loopback port, and its refusal
    names the host and the port for whoever runs the Mac. The run ends as a model error without it."""
    server = _stands_in(monkeypatch, answers())
    sentence = adapters.LISTENER_NOT_THIS_ACCOUNT.format(where="127.0.0.1:9", port=9)

    async def nobody_of_this_account(url, connect_ip):
        raise adapters.AdapterError(adapters.LISTENER_UNVERIFIED, sentence)

    monkeypatch.setattr(adapters, "_proven_listener", nobody_of_this_account)
    caplog.set_level(logging.WARNING, logger="app.api.agent")
    async with signed_in(ready.asker) as asker:
        done = await _ended(asker, (await _ask(asker)).json()["id"])
    assert (done["outcome"], done["detail"]) == ("model_error", None) and server.bodies == []
    (row,) = await _rows()
    assert row.detail is None and "127.0.0.1" not in json.dumps(done) and ":9" not in json.dumps(done)
    assert f"an agent run's ending named its card's address and is kept without it: {sentence}" in caplog.text


async def test_a_task_cancelled_before_it_ran_a_line_still_closes_everything(ready, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    made = asyncio.create_task

    def cancelled_at_once(coroutine, **given):
        task = made(coroutine, **given)
        if str(given.get("name", "")).startswith("agent-run-"):
            task.cancel()
        return task

    monkeypatch.setattr(routes.asyncio, "create_task", cancelled_at_once)
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        monkeypatch.undo()
        done = await _ended(asker, run_id)
    await asyncio.gather(*routes._settling)  # the row's ending and its record are written after the task
    assert done["outcome"] == "interrupted" and _nothing_held()
    assert [row["outcome"] for row in _records("agent.run.ended", ready.asker_id)] == ["interrupted"]


async def _left_running(account_id: str, seconds_ago: float) -> str:
    """A row as a process that stopped leaves it: running, and held by nothing."""
    run_id = uuid.uuid4()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await agent_runs.start(db, run_id, account_id=account_id, question=QUESTION, permissions=["device:read"])
        started = datetime.now(UTC) - timedelta(seconds=seconds_ago)
        await db.execute(update(AgentRun).where(AgentRun.id == run_id).values(started_at=started))
        await db.commit()
    return str(run_id)


async def test_a_run_left_by_a_process_that_stopped_reads_as_interrupted_once_its_time_is_up(ready) -> None:
    longest = agent_runs.longest_run_seconds()
    old, young = await _left_running(ready.asker_id, longest + 5), await _left_running(ready.asker_id, longest - 30)
    async with signed_in(ready.asker) as asker:
        assert (await asker.get(f"/api/agent/runs/{young}")).json()["status"] == "running"
        elsewhere = await asker.post(f"/api/agent/runs/{young}/stop")
        assert (elsewhere.status_code, elsewhere.json()) == (409, {"detail": routes.ELSEWHERE, "reason": "held_elsewhere"})
        assert longest <= 180, "the sentence says three minutes"

        read = (await asker.get(f"/api/agent/runs/{old}")).json()
        assert (read["status"], read["outcome"]) == ("ended", "interrupted")
    assert {str(row.id): row.outcome for row in await _rows()} == {old: "interrupted", young: None}
    # The read that settled the row wrote its end record: no task is left to.
    ended = [(row["target_id"], row["outcome"]) for row in _records("agent.run.ended", ready.asker_id)]
    assert ended == [(old, "interrupted")]


async def test_a_read_and_a_stop_from_a_page_of_another_organization_touch_nothing(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, Server(says(answer()), hold=True))
    elsewhere = {"X-Expected-Tenant-ID": str(uuid.uuid4())}
    async with signed_in(ready.asker) as asker:
        run_id = (await _ask(asker)).json()["id"]
        await asyncio.wait_for(server.reached.wait(), 5)
        # The caller's own run and an id nobody holds: the same answer, so it says nothing of either.
        for named in (run_id, uuid.uuid4()):
            read = await asker.get(f"/api/agent/runs/{named}", headers=elsewhere)
            stop = await asker.post(f"/api/agent/runs/{named}/stop", headers=elsewhere)
            assert [(answer.status_code, answer.json()) for answer in (read, stop)] == [CHANGED] * 2
        assert agent_runs.held(uuid.UUID(run_id)) is not None, "that stop stopped nothing"

        # Naming the session's own organization reads, and so does naming none.
        for headers in (HOME, {}):
            assert (await asker.get(f"/api/agent/runs/{run_id}", headers=headers)).json()["status"] == "running"
        stopped = await asker.post(f"/api/agent/runs/{run_id}/stop", headers=HOME)
        assert (stopped.status_code, stopped.json()["outcome"]) == (200, "stopped")
    assert _nothing_held()


# --- Who reads a run -------------------------------------------------------------------------------


async def test_a_run_is_read_by_the_person_who_asked_in_the_organization_they_asked_in(ready, second, monkeypatch) -> None:  # noqa: F811
    _stands_in(monkeypatch, answers())
    async with session_for_tenant(second) as db:
        db.add(FeatureFlag(key=AGENT_FLAG, enabled=True))
        await db.commit()
    try:
        async with signed_in(ready.asker) as asker, signed_in(ready.admin) as other:
            run_id = (await _ended(asker, (await _ask(asker)).json()["id"]))["id"]
            nobody = uuid.uuid4()
            for path in (f"/api/agent/runs/{run_id}", f"/api/agent/runs/{nobody}"):
                answered = await other.get(path)
                assert (answered.status_code, answered.content) == (404, ABSENT_BYTES)
            assert (await other.post(f"/api/agent/runs/{run_id}/stop")).content == ABSENT_BYTES

            # The same person, acting in another organization: the row is not there to read.
            switched = await asker.post("/api/auth/switch-tenant", json={"tenantId": str(second)})
            assert switched.status_code == 200, switched.text
            asker.headers["X-CSRF-Token"] = asker.cookies.get("loon_csrf", "")
            there = await asker.get(f"/api/agent/runs/{run_id}")
            assert (there.status_code, there.content) == (404, ABSENT_BYTES)
        assert await _rows(second) == [] and [str(row.id) for row in await _rows()] == [run_id]
    finally:
        async with session_for_tenant(second) as db:
            await db.execute(delete(FeatureFlag))
            await db.commit()


async def test_a_run_asked_in_an_organization_that_is_not_the_persons_home_reads_writes_and_ends_there(
    ready,
    second,  # noqa: F811
    monkeypatch,
) -> None:
    """The person's home is the operational organization. They switch to a second one and ask
    there. Home is left with AI off and no card, so a task or an ending that bound home in place of
    the organization asked in would end the run as `ai_off`, or never end its row."""
    theirs = "the second's jamf"
    fact = {"kind": "value", "cites": {"call": 1, "record": theirs, "field": "provider"}, "says": "jamf"}
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(fact))))
    for key in (AGENT_FLAG, AI_FEATURES_FLAG):
        await _switch(key, True, second)
    await _consent(True, second)
    await _card(tenant_id=second)
    await _switch(AI_FEATURES_FLAG, False)
    await _card(None)
    try:
        async with signed_in(ready.asker) as asker:
            switched = await asker.post("/api/auth/switch-tenant", json={"tenantId": str(second)})
            assert switched.status_code == 200, switched.text
            asker.headers["X-CSRF-Token"] = asker.cookies.get("loon_csrf", "")
            started = await _ask(asker, headers={"X-Expected-Tenant-ID": str(second)})
            assert started.status_code == 202, started.text
            run_id = started.json()["id"]
            done = await _ended(asker, run_id)
        assert done["outcome"] == "answered" and len(server.bodies) == 2
        # Its reads were the second organization's: the connection it found is the one there.
        assert [fact["text"] for fact in done["answer"]["facts"]] == [f"{theirs}: provider is jamf"]
        assert CONNECTION not in json.dumps(server.bodies), "nothing of home's reached the model"
        # Its row, started and ended, is there and not at home.
        assert [(str(row.id), row.outcome) for row in await _rows(second)] == [(run_id, "answered")]
        assert await _rows() == []
        # So are the share-log rows of its two calls and its work in AI Activity.
        async with session_for_tenant(second) as there:
            shared = list((await there.scalars(select(ShareLog))).all())
            work = list((await there.scalars(select(AIUsageWork))).all())
        assert len(shared) == 2 and [(str(row.id), row.outcome) for row in work] == [(run_id, "completed")]
        assert await _all(ShareLog) == [] and await _all(AIUsageWork) == []
        # And both audit records, with the person as their actor.
        for action, outcome in (("agent.run.started", "success"), ("agent.run.ended", "answered")):
            (record,) = [row for row in trail(second, action) if row["target_id"] == run_id]
            assert (record["actor_id"], record["outcome"]) == (ready.asker_id, outcome)
            assert [row for row in trail(OPERATIONAL_TENANT_ID, action) if row["target_id"] == run_id] == []
        assert _nothing_held()
    finally:
        async with session_for_tenant(second) as there:
            for model in (AgentRun, AIUsageAttempt, AIUsageWork, AIUsageDaily, AIUsageCoverage, ShareLog):
                await there.execute(delete(model))
            for model in (AIProviderConfig, FeatureFlag, DataSharingSettings):
                await there.execute(delete(model))
            await there.commit()


async def test_an_answer_is_refused_to_its_asker_once_they_hold_less_than_it_was_read_with(ready, monkeypatch) -> None:
    _stands_in(monkeypatch, answers())
    async with signed_in(ready.asker) as asker, signed_in(ready.admin) as admin:
        run_id = (await _ended(asker, (await _ask(asker)).json()["id"]))["id"]
        assert (await admin.patch(f"/api/accounts/{ready.asker_id}", json={"roles": ["viewer"]})).status_code == 200
        lowered = await asker.get(f"/api/agent/runs/{run_id}")
        assert (lowered.status_code, lowered.json()) == (
            403,
            {"detail": routes.PERMISSIONS_LOWERED, "reason": "permissions_lowered"},
        )
        assert (await asker.post(f"/api/agent/runs/{run_id}/stop")).status_code == 403

        assert (await admin.patch(f"/api/accounts/{ready.asker_id}", json={"roles": ["admin"]})).status_code == 200
        assert (await asker.get(f"/api/agent/runs/{run_id}")).json()["outcome"] == "answered"


# --- Where the text is, and where it is not --------------------------------------------------------


async def test_a_question_and_what_it_read_are_in_the_runs_row_and_nowhere_else(ready, monkeypatch, caplog) -> None:
    from app.core.audit import audit_path_for

    asked, value = "Which provider has ZQ-ASKED-MARKER?", MARKED
    await change(update(MdmConnection).where(MdmConnection.name == CONNECTION).values(name=value))
    fact = PROVIDER | {"cites": PROVIDER["cites"] | {"record": value}}
    _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(fact))))
    caplog.set_level(logging.DEBUG)
    try:
        async with signed_in(ready.asker) as asker:
            done = await _ended(asker, (await _ask(asker, asked)).json()["id"])
    finally:
        await change(update(MdmConnection).where(MdmConnection.name == value).values(name=CONNECTION))
    assert done["outcome"] == "answered" and done["question"] == asked and value in done["answer"]["facts"][0]["text"]

    kept = [json.dumps(row.payload) for row in await _all(ShareLog)]
    for model in (AIUsageAttempt, AIUsageWork, AIUsageDaily):
        kept += [repr({name: getattr(row, name) for name in row.__table__.c.keys()}) for row in await _all(model)]  # noqa: SIM118
    elsewhere = "\n".join([*kept, audit_path_for(str(OPERATIONAL_TENANT_ID)).read_text(), caplog.text])
    assert kept and "ZQ-ASKED-MARKER" not in elsewhere and value not in elsewhere


async def test_explicit_https_router_runs_a_pinned_tool_model_with_the_saved_key(ready, monkeypatch):
    names = {"router.example.com": ["93.184.216.34"]}
    _answering(monkeypatch, names)
    seen = []

    class Router(Server):
        async def handle(self, request):
            seen.append((request.url.host, request.headers["host"], request.headers["authorization"]))
            names["router.example.com"] = ["93.184.216.35"]
            return await super().handle(request)

    server = _stands_in(monkeypatch, Router(asks(("list_connections", {})), says(answer(PROVIDER))))
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await save_config(
            db,
            Provider.openai_compatible,
            host_reach="custom",
            base_url="https://router.example.com/v1",
            model="provider/tool-model",
            reasoning_effort=None,
            api_key="fixture",
            clear_key=False,
            updated_by=None,
            allow_ask=True,
        )
    async with signed_in(ready.asker) as browser:
        started = await _ask(browser)
        assert started.status_code == 202, started.text
        assert (await _ended(browser, started.json()["id"]))["outcome"] == "answered"
        names["router.example.com"] = ["93.184.216.34", "169.254.169.254"]
        assert (await _ask(browser)).json()["reason"] == "card_not_local"
    assert seen == [("93.184.216.34", "router.example.com", "Bearer fixture")] * 2
    assert all(b["model"] == "provider/tool-model" and "reasoning_effort" not in b for b in server.bodies)
    assert {row.endpoint for row in await _all(ShareLog)} == {"https://router.example.com"}
