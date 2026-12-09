# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""One person's backlog of Prompt bar questions does not time out someone else's question.

The process has two model slots, and a question's deadline counts the time it waits for one. Each
account has one model call at a time (`app.ai.adapters.MAX_CALLS_PER_ACCOUNT`), so a viewer who
sends four questions at once has one asked and three told `busy` straight away, with the sentence
that says to wait for the first; the other slot stays free for anyone else.

Through the running route on the fixtures of `tests/test_changes_prompt_db.py`: the viewer and the
admin are the two people, the two-slot `openai_compatible` card is saved, the model is a mock
transport that takes a second to answer, and the route's 30-second deadline is scaled to 3.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time

import httpx
import pytest
import pytest_asyncio

from app.ai.adapters import ACCOUNT_BUSY
from tests.test_changes_prompt_db import (  # noqa: F401 — fixtures
    WIRESHARK,
    _reply,
    _switches,
    accounts,
    clean,
    client,
    db,
    seeded,
    viewer,
)

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
MODEL_SECONDS, DEADLINE_SECONDS = 1.0, 3.0


@pytest_asyncio.fixture(loop_scope="session")
async def model(db, clean, seeded, client, monkeypatch):
    """AI on, the two-slot card saved, a model that answers in a second, the deadline scaled to 3 s.
    Returns the questions in the order they reached the model."""
    await _switches(db, flag=True, consent=True)
    # The card's address is a loopback port bound here and never listened on, so nothing can answer
    # at it and its destination check looks up no name; the transport below answers instead.
    nobody = socket.socket()
    nobody.bind(("127.0.0.1", 0))
    card = {"model": "capacity-model", "baseUrl": f"http://127.0.0.1:{nobody.getsockname()[1]}/v1"}
    saved = await client.put("/api/system/ai/configs/openai_compatible", json=card)
    assert saved.status_code == 200, saved.text
    arrived: list[str] = []

    async def answer(request: httpx.Request) -> httpx.Response:
        arrived.append(json.loads(request.content)["messages"][-1]["content"])
        await asyncio.sleep(MODEL_SECONDS)
        return httpx.Response(200, json=_reply(json.dumps(WIRESHARK)))

    monkeypatch.setattr("app.api.changes_prompt.transport_override", httpx.MockTransport(answer))
    monkeypatch.setattr("app.api.changes_prompt.CALL_TIMEOUT_SECONDS", DEADLINE_SECONDS)
    try:
        yield arrived
    finally:
        nobody.close()


async def _ask(person: httpx.AsyncClient, question: str) -> tuple[str, dict | None, float]:
    started = time.monotonic()
    answer = await person.post("/api/changes/prompt", json={"question": question, "provider": "openai_compatible"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    return body["outcome"], body["error"], time.monotonic() - started


async def test_one_viewers_backlog_is_told_busy_and_someone_elses_question_is_answered(viewer, client, model):
    backlog = [asyncio.create_task(_ask(viewer, f"which computers installed wireshark, backlog {n}")) for n in range(4)]
    await asyncio.sleep(0.2)
    outcome, error, seconds = await _ask(client, "which computers installed wireshark, asked by someone else")
    assert (outcome, error) == ("applied", None) and seconds < DEADLINE_SECONDS, (outcome, error, seconds)

    served = await asyncio.gather(*backlog)
    assert sorted(outcome for outcome, _, _ in served) == ["applied", "error", "error", "error"]
    refused = [(error, seconds) for outcome, error, seconds in served if outcome == "error"]
    assert all(error == {"kind": "busy", "message": ACCOUNT_BUSY, "status": None} for error, _ in refused), refused
    assert all(seconds < MODEL_SECONDS for _, seconds in refused), "refused at once, not queued"
    assert len(model) == 2 and sum("someone else" in question for question in model) == 1
