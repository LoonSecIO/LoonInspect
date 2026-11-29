"""The model attempt and its HTTP disposition before the public route is registered."""

import asyncio

import httpx
import pytest
from fastapi import HTTPException, Request
from sqlalchemy import select

from app.api import explain
from app.models.schema import AIUsageAttempt, AIUsageWork
from app.schemas.explain import ChangeRequest, ExplainAnswer
from tests.explain_http_fixtures import click, disclosed_fields, disconnect_when_queued, observe_handoff  # noqa: F401
from tests.test_changes_prompt_db import _ai_rows, _reply
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_current_reader_db import read
from tests.test_explain_settings_db import accounts, admin, pytestmark  # noqa: F401


@pytest.mark.parametrize("disposition", ["visible", "withheld", "send_failed"])
async def test_attempt_finishes_after_body_handoff(db, admin, click, monkeypatch, disposition):  # noqa: F811
    target, provider = click
    provider.body = _reply('{"summary":"Application changed.","inference":null}')
    answer = ExplainAnswer(provider="apple_fm")

    async def refresh():
        return await read(db, admin, ChangeRequest(**target))

    async with asyncio.timeout(5) as deadline:
        pending = await explain.complete_click(db, answer, deadline, refresh)
    assert answer.model == "system" and answer.omittedFacts == 0
    assert await disclosed_fields(db, provider)
    work = select(AIUsageWork.outcome).filter_by(feature="explain")
    assert await db.scalar(work) == "validating"
    if disposition != "withheld":
        answer.summary = pending.reply.summary
    response = explain.MeteredAnswer(answer, [(b"x-test", b"preserved")], pending)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=response), base_url="http://test") as client:
        sent = observe_handoff(client, "/", monkeypatch, reject=disposition == "send_failed")
        if disposition == "send_failed":
            with pytest.raises(OSError):
                await client.get("/")
        else:
            received = await client.get("/")
            assert received.headers["x-test"] == "preserved" and received.json()["summary"] == answer.summary
    assert sent.is_set() == (disposition != "send_failed")
    assert await db.scalar(work) == ("completed" if disposition == "visible" else "unusable")


async def test_deadline_during_predispatch_reader(db, click):  # noqa: F811
    _, provider = click
    answer = ExplainAnswer(provider="apple_fm")
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(5) as deadline:

            async def refresh():
                deadline.reschedule(asyncio.get_running_loop().time())
                await asyncio.Event().wait()

            await explain.complete_click(db, answer, deadline, refresh)
    assert answer.reason == "budget_exhausted" and not provider.requests
    attempt = await db.scalar(select(AIUsageAttempt).filter_by(feature="explain"))
    assert attempt.outcome == "waiting_timeout" and attempt.dispatched_at is None


async def test_disconnect_cancels_queued_attempt(db, admin, click, monkeypatch):  # noqa: F811
    target, provider = click

    async def refresh():
        return await read(db, admin, ChangeRequest(**target))

    async def attempt(scope, receive, send):
        request = Request(scope, receive)
        await request.body()
        async with explain.while_connected(request), asyncio.timeout(5) as deadline:
            await explain.complete_click(db, ExplainAnswer(provider="apple_fm"), deadline, refresh)

    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=attempt), base_url="http://test") as client,
        disconnect_when_queued(client, monkeypatch),
    ):
        with pytest.raises(HTTPException) as disconnected:
            await client.post("/", json=target)
    assert disconnected.value.status_code == 499 and not provider.requests
    assert not [row for row in await _ai_rows(db) if row.payload["feature"] == "explain"]
    attempt_row = await db.scalar(select(AIUsageAttempt).filter_by(feature="explain"))
    assert attempt_row.outcome == "interrupted" and attempt_row.dispatched_at is None
