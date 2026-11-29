"""A configured synthetic provider and durable receipt assertions for Explain clicks."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest_asyncio
from sqlalchemy import delete

from app.ai import adapters
from app.api import explain
from app.core.config import settings as deployment
from app.models.schema import AIUsageAttempt, AIUsageWork, ExplainSettings
from tests.explain_reader_fixtures import change_subject
from tests.test_changes_prompt_db import Recorder, _ai_rows, _reset, _saved, _switches
from tests.test_departure_db import connection  # noqa: F401


@pytest_asyncio.fixture(loop_scope="session")
async def click(db, connection, monkeypatch):  # noqa: F811
    await _reset(db)
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    monkeypatch.setattr(deployment, "apple_fm_host_endpoint", "http://host.docker.internal:1976/v1")
    monkeypatch.setattr(deployment, "apple_fm_host_version", "27.3.1")
    await explain.save(explain.ExplainOptions(enabled=True, provider="apple_fm"), db)
    target = await change_subject(db, connection)
    recorder = Recorder()
    recorder.on_exchange = None

    async def fm(req):
        response = httpx.Response(200, json={"data": [{"id": "system"}]}) if req.method == "GET" else recorder(req)
        if recorder.on_exchange:
            await recorder.on_exchange(req)
        return response

    monkeypatch.setattr(explain, "transport_override", httpx.MockTransport(fm))
    yield target, recorder
    await db.execute(delete(ExplainSettings))
    for table in (AIUsageAttempt, AIUsageWork):
        await db.execute(delete(table).where(table.feature == "explain"))
    await db.commit()
    await _reset(db)


async def disclosed_fields(db, provider):
    (request,) = provider.requests
    wire = json.loads(request.content)
    fields = {field for fact in json.loads(wire["messages"][-1]["content"])["facts"] for field in fact}
    (receipt,) = [row for row in await _ai_rows(db) if row.payload["feature"] == "explain"]
    assert receipt.payload == {"feature": "explain", "model": wire["model"], "fields": sorted(fields)}
    assert receipt.occurred_at <= provider.called_at
    return fields


def observe_handoff(client, path, monkeypatch, *, reject=False):
    sent = asyncio.Event()
    # HTTPX returns only after the ASGI app exits, including its post-send accounting.
    app = client._transport.app

    async def observe(scope, receive, send):
        async def forward(message):
            final = scope["path"] == path and message["type"] == "http.response.body" and not message.get("more_body")
            if final and reject:
                raise OSError("test transport closed before delivery")
            await send(message)
            if final:
                sent.set()

        await app(scope, receive, forward)

    monkeypatch.setattr(client._transport, "app", observe)
    return sent


@asynccontextmanager
async def disconnect_when_queued(client, monkeypatch):
    """Disconnect after the request body is consumed and the model waits for Apple capacity."""
    lane = adapters._SerialLane()
    monkeypatch.setitem(adapters._serial_slots, asyncio.get_running_loop(), lane)
    await lane.acquire(adapters.CompletionRequest(base_url="http://fixture", model="system", prompt="hold"))
    queued, acquire = asyncio.Event(), lane.acquire

    async def wait_for_capacity(request):
        queued.set()
        await acquire(request)

    app = client._transport.app

    async def browser(scope, receive, send):
        body_delivered = False

        async def receive_click():
            nonlocal body_delivered
            if body_delivered:
                await queued.wait()
                return {"type": "http.disconnect"}
            message = await receive()
            body_delivered = not message.get("more_body", False)
            return message

        await app(scope, receive_click, send)

    monkeypatch.setattr(lane, "acquire", wait_for_capacity)
    monkeypatch.setattr(client._transport, "app", browser)
    try:
        async with asyncio.timeout(3):
            yield
    finally:
        await lane.release()
