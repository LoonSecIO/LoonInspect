# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""The Prompt bar in the Mac app asks only a model server of this macOS account.

Every user account on a Mac shares 127.0.0.1, so a card saved at a loopback port reaches whichever
account's program holds it. In the Mac app the question and the saved key go to a listener this
account opened, and nowhere else: where no program of this account listens, the answer is an
error that says so and the endpoint receives nothing. A container is not asked.

Through the running route on the fixtures of `tests/test_changes_prompt_db.py`. The listeners are
opened by this test on free loopback ports; the well-known ports are never named.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys

import httpx
import pytest

from app.ai import host_detect
from app.ai.adapters import LISTENER_NOT_THIS_ACCOUNT, LISTENER_UNVERIFIED
from tests.test_changes_prompt_db import (  # noqa: F401 — fixtures
    ADMIN,
    QUESTION,
    WIRESHARK,
    _ask,
    _reply,
    _switches,
    accounts,
    clean,
    client,
    db,
    endpoint,
    seeded,
)

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
KEY = "mac-listener-made-up-key"


@pytest.fixture
def mac_app(monkeypatch):
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)
    monkeypatch.setattr(host_detect, "_listeners", {})


async def _card(db, base_url: str) -> None:
    from app.ai.providers import Provider
    from app.core.ai_configs import save_config

    await _switches(db, flag=True, consent=True)
    await save_config(
        db,
        Provider.openai_compatible,
        host_reach=None,
        base_url=base_url,
        model="qwen3.5:2b-mlx",
        reasoning_effort="none",
        api_key=KEY,
        clear_key=False,
        updated_by=ADMIN[0],
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="lsof's answer is the Mac app's, so it is read on macOS")
async def test_the_question_and_key_go_to_a_listener_this_account_opened(client, db, clean, seeded, mac_app):
    received: list[tuple[str, dict[str, str], str]] = []

    async def own_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        request_line, *lines = head.strip().split("\r\n")
        headers = {name.lower(): value.strip() for name, value in (line.split(":", 1) for line in lines)}
        body = (await reader.readexactly(int(headers.get("content-length", "0")))).decode()
        received.append((request_line, headers, body))
        reply = json.dumps(_reply(json.dumps(WIRESHARK))).encode()
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\n")
        writer.write(f"content-length: {len(reply)}\r\n\r\n".encode() + reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(own_server, "127.0.0.1", 0)
    try:
        await _card(db, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1")
        answer = await _ask(client, provider="openai_compatible")
    finally:
        server.close()
        await server.wait_closed()
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied", answer.text
    ((request_line, headers, body),) = received
    assert request_line.startswith("POST /v1/chat/completions")
    assert headers["authorization"] == f"Bearer {KEY}" and QUESTION in body


async def test_nothing_is_sent_where_no_program_of_this_account_listens(client, db, clean, seeded, endpoint, mac_app):
    nobody = socket.socket()
    nobody.bind(("127.0.0.1", 0))
    port = nobody.getsockname()[1]
    try:
        await _card(db, f"http://127.0.0.1:{port}/v1")
        answer = await _ask(client, provider="openai_compatible")
    finally:
        nobody.close()
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["outcome"] == "error" and body["error"]["kind"] == LISTENER_UNVERIFIED, body
    if sys.platform == "darwin":
        assert body["error"]["message"] == LISTENER_NOT_THIS_ACCOUNT.format(where=f"127.0.0.1:{port}", port=port)
    assert body["error"]["message"].startswith(f"Nothing was sent to 127.0.0.1:{port}:")
    assert endpoint.requests == []


async def test_a_container_sends_without_asking_whose_listener_it_is(client, db, clean, seeded, endpoint, monkeypatch):
    async def never(address, port):
        raise AssertionError("a container's loopback is its own")

    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(host_detect, "listening_in_this_account", never)
    nobody = socket.socket()
    nobody.bind(("127.0.0.1", 0))
    try:
        await _card(db, f"http://127.0.0.1:{nobody.getsockname()[1]}/v1")
        answer = await _ask(client, provider="openai_compatible")
    finally:
        nobody.close()
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied", answer.text
    (request,) = endpoint.requests
    assert request.headers["authorization"] == f"Bearer {KEY}" and QUESTION in request.content.decode()


async def test_settings_send_and_load_models_say_the_same_sentence(client, db, clean, seeded, endpoint, mac_app, monkeypatch):
    from app.api import ai

    monkeypatch.setattr(ai, "transport_override", httpx.MockTransport(endpoint))
    nobody = socket.socket()
    nobody.bind(("127.0.0.1", 0))
    port = nobody.getsockname()[1]
    card = {"baseUrl": f"http://127.0.0.1:{port}/v1", "model": "qwen3.5:2b-mlx", "apiKey": KEY}
    try:
        await _switches(db, flag=True, consent=True)
        sent = await client.post("/api/system/ai/test", json={"provider": "openai_compatible", "prompt": "hello", **card})
        listed = await client.post("/api/system/ai/models", json={"provider": "openai_compatible", **card})
    finally:
        nobody.close()
    for answer in (sent, listed):
        assert answer.status_code == 200, answer.text
        assert answer.json()["error"]["kind"] == LISTENER_UNVERIFIED, answer.text
        assert answer.json()["error"]["message"].startswith(f"Nothing was sent to 127.0.0.1:{port}:")
    assert endpoint.requests == []
