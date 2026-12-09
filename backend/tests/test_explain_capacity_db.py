# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""Explain under load: a click waiting for model capacity holds no database connection, and one
account's clicks go to the model one at a time while someone else's go ahead.

A click reads the provider card on the request's own session before it asks the model. With that
read's transaction left open, every click queued for one of the process's two model slots held a
pooled connection while doing nothing, so a burst of clicks held the whole pool: the click at the
model could not get the connection it needed next, it ran out of time and was told `unreachable`,
and every other request waited for a connection too. Each account also has one model call at a
time (`app.ai.adapters.MAX_CALLS_PER_ACCOUNT`): its next click is told `busy` at once, with the
verified facts, instead of queueing behind its first.

Explain is pointed at a pinned `openai_compatible` card (the two-slot path), answered by a mock
transport that holds each completion until told to answer. `pg_stat_activity` is read on a
separate autocommit connection while the clicks are in flight.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import socket
import time
from collections import Counter

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.ai import adapters
from app.ai.providers import Wire
from app.core.context import SYSTEM, set_actor
from tests.explain_http_fixtures import click  # noqa: F401
from tests.test_changes_prompt_db import _reply
from tests.test_departure_db import connection  # noqa: F401
from tests.test_patching_policy_db import accounts, admin, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
URL = "/api/explain"
MODEL, SUMMARY = "explain-capacity-model", "Application changed."


class HeldModel:
    """An OpenAI-compatible endpoint: lists its one model at once, and answers a completion when
    `release` is set. `answering` is how many completions it is holding right now."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.answering = 0
        self.completions = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": MODEL, "max_model_len": 8192}]})
        self.completions += 1
        self.answering += 1
        try:
            await self.release.wait()
        finally:
            self.answering -= 1
        return httpx.Response(200, json=_reply(json.dumps({"summary": SUMMARY, "inference": None})))


@pytest_asyncio.fixture(loop_scope="session")
async def held_model(click, admin, monkeypatch):
    from app.api import explain

    target, _ = click
    # The card needs an address: a loopback port bound here and never listened on, so nothing can
    # answer at it. The transport below is what the route is given instead.
    nobody = socket.socket()
    nobody.bind(("127.0.0.1", 0))
    try:
        card = {"model": MODEL, "baseUrl": f"http://127.0.0.1:{nobody.getsockname()[1]}/v1"}
        assert (await admin.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200
        chosen = await admin.put(URL + "/settings", json={"enabled": True, "provider": "openai_compatible"})
        assert chosen.status_code == 200, chosen.text
        model = HeldModel()
        monkeypatch.setattr(explain, "transport_override", httpx.MockTransport(model))
        yield target, model
    finally:
        nobody.close()


async def _until(condition, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the clicks never reached the model"
        await asyncio.sleep(0.01)


async def _idle_in_a_transaction() -> list[str]:
    """The last statement of every other connection to this database sitting in an open
    transaction doing nothing."""
    from app.core.database import engine

    async with engine.connect() as plain:
        observer = await plain.execution_options(isolation_level="AUTOCOMMIT")
        rows = await observer.execute(
            text(
                "SELECT left(regexp_replace(query, '\\s+', ' ', 'g'), 48) FROM pg_stat_activity"
                " WHERE datname = current_database() AND pid <> pg_backend_pid() AND state = 'idle in transaction'"
            )
        )
        return [row[0] for row in rows]


def _told(answer: httpx.Response) -> str:
    assert answer.status_code == 200, answer.text
    body = answer.json()
    return "answered" if body["summary"] == SUMMARY else body["reason"]


async def test_clicks_waiting_for_a_model_slot_hold_no_database_connection(viewer, admin, held_model, monkeypatch):
    target, model = held_model
    assert await _idle_in_a_transaction() == [], "not a clean start"
    slots = adapters._wire_slots()
    waiting, acquire = 0, slots.acquire

    async def queued():
        nonlocal waiting
        waiting += 1
        try:
            return await acquire()
        finally:
            waiting -= 1

    # Other work holds both slots first (it has no account, so it is not one of the two below).
    elsewhere = [contextvars.copy_context() for _ in range(adapters.MAX_CONCURRENT_CALLS)]
    for context in elsewhere:
        context.run(set_actor, SYSTEM)
    hold = adapters.CompletionRequest(base_url="https://fixture.invalid", model=MODEL, prompt="hold")
    holders = [
        asyncio.create_task(adapters.complete(Wire.openai_chat, hold, transport=httpx.MockTransport(model)), context=context)
        for context in elsewhere
    ]
    await _until(lambda: model.answering == adapters.MAX_CONCURRENT_CALLS)
    monkeypatch.setattr(slots, "acquire", queued)

    clicks = [asyncio.create_task(person.post(URL, json=target)) for person in (viewer, admin)]
    try:
        await _until(lambda: waiting == len(clicks))
        held = await _idle_in_a_transaction()
    finally:
        model.release.set()
    assert held == [], f"clicks waiting for a model slot held {len(held)} connection(s): {sorted(Counter(held).items())}"
    await asyncio.gather(*holders)
    assert [_told(answer) for answer in await asyncio.gather(*clicks)] == ["answered", "answered"]


async def test_a_second_click_from_one_account_is_told_busy_at_once_and_someone_elses_is_answered(viewer, admin, held_model):
    target, model = held_model
    first = asyncio.create_task(viewer.post(URL, json=target))
    await _until(lambda: model.answering == 1)
    try:
        async with asyncio.timeout(3):  # refused, not queued: the model has not answered the first
            second = await viewer.post(URL, json=target)
        assert _told(second) == "busy" and model.completions == 1
        assert second.json()["facts"], "a busy click still shows the verified facts"
        someone_else = asyncio.create_task(admin.post(URL, json=target))
        await _until(lambda: model.answering == 2)
    finally:
        model.release.set()
    assert [_told(answer) for answer in await asyncio.gather(first, someone_else)] == ["answered", "answered"]


async def test_a_burst_of_clicks_from_one_viewer_is_answered_or_told_busy_never_unreachable(viewer, held_model):
    target, model = held_model
    model.release.set()
    told = Counter(_told(answer) for answer in await asyncio.gather(*(viewer.post(URL, json=target) for _ in range(20))))
    assert told["answered"] >= 1 and set(told) <= {"answered", "busy"}, dict(told)
    assert await _idle_in_a_transaction() == []
