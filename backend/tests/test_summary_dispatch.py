"""Automatic dispatch, using held slots and synthetic services only (#1236)."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.ai import adapters
from app.ai.providers import Provider, Wire
from app.core import ollama
from app.summaries import dispatch

BASE = "https://private.test:11434/v1"
IP = "192.168.20.10"
REQUEST = adapters.CompletionRequest(BASE, "private", "Question", connect_ip=IP)


def target(provider=Provider.openai_compatible, ip=IP):
    card = SimpleNamespace(service_id="fixture", updated_at="revision")
    return SimpleNamespace(provider=provider, base=BASE, address=(ip, 11434), config=card)


async def test_only_unstarted_jobs_can_move_and_lost_leases_remain_pinned():
    first, other = target(), target(Provider.apple_fm, "127.0.0.1")
    clock = datetime.now(UTC)
    db = SimpleNamespace(scalars=AsyncMock(return_value=[first.provider.value]))
    job = SimpleNamespace(id=1, tenant_id="one", attempts=0, status="pending", correlation={"deviceMeta": {"source": "fixture"}})
    routes = [first, other]
    assert await dispatch.choose_target(db, job, routes, clock) is other
    assert await dispatch.choose_target(db, job, [first], clock) is None
    dispatch.pin_target(job, other)
    assert job.correlation["deviceMeta"] == {"source": "fixture"}
    assert BASE not in str(job.correlation) and "127.0.0.1" not in str(job.correlation)
    db.scalars.return_value = []
    job.status = "processing"
    assert await dispatch.choose_target(db, job, routes, clock) is other
    assert dispatch.still_eligible(job, routes)
    job.status, job.attempts = "pending", 1
    assert not dispatch.still_eligible(job, [target(other.provider, "127.0.0.2")])
    other.config.updated_at = "edited"
    assert not dispatch.still_eligible(job, routes)
    with pytest.raises(dispatch.RouteChanged):
        await dispatch.choose_target(db, job, routes, clock)


async def test_refusal_is_scoped_to_tenant_and_socket_and_skips_do_not_extend_it(monkeypatch):
    monkeypatch.setattr(dispatch, "_refused_until", {})
    clock = datetime.now(UTC)
    db = SimpleNamespace(scalars=AsyncMock(return_value=[]))
    job = SimpleNamespace(id=1, tenant_id="one", attempts=0, status="pending", correlation={})
    original = target()
    alias = target(Provider.apple_fm)
    moved = target(ip="192.168.20.11")
    other_port = target()
    other_port.address = (IP, 443)
    dispatch.record_refusal(job, original, clock)
    before = clock + timedelta(seconds=30, microseconds=-1)
    assert await dispatch.choose_target(db, job, [alias], before) is None
    assert await dispatch.choose_target(db, job, [moved], before) is moved
    assert await dispatch.choose_target(db, job, [other_port], before) is other_port
    assert await dispatch.choose_target(db, job, [alias], before, refused=moved) is None
    job.tenant_id = "two"
    assert await dispatch.choose_target(db, job, [original], before) is original
    job.tenant_id = "one"
    assert await dispatch.choose_target(db, job, [original], clock + timedelta(seconds=30)) is original
    assert not dispatch._refused_until


async def test_refusal_history_is_bounded_and_retains_the_most_recent_refusals(monkeypatch):
    monkeypatch.setattr(dispatch, "_refused_until", {})
    monkeypatch.setattr(dispatch, "_MAX_COOLDOWNS", 2)
    clock = datetime.now(UTC)
    job = SimpleNamespace(tenant_id="one")
    first, second, third = (target(ip=f"192.168.20.{i}") for i in range(1, 4))
    for service in (first, second, first, third):
        dispatch.record_refusal(job, service, clock)
    assert list(dispatch._refused_until) == [("one", first.address), ("one", third.address)]
    dispatch.record_refusal(job, second, clock + timedelta(seconds=30))
    assert list(dispatch._refused_until) == [("one", second.address)]


@pytest.mark.parametrize("serial", [True, False])
async def test_human_gets_the_next_slot_even_when_a_summary_was_already_queued(serial):
    started, resume = asyncio.Event(), asyncio.Event()
    calls = []

    async def answer(request):
        calls.append(json.loads(request.content)["messages"][-1]["content"])
        if len(calls) == 1:
            started.set()
            await resume.wait()
        return httpx.Response(200, json={"choices": [{"message": {"content": "Done"}}]})

    async def send(name, background=True):
        req = replace(REQUEST, prompt=name, serial=serial, background=background)
        return await adapters.complete(Wire.openai_chat, req, transport=httpx.MockTransport(answer))

    # Hold the other global wire slot so only one call can start, even for a
    # compatible server that has no serial lane.
    async with asyncio.timeout(2), adapters._wire_slots(), asyncio.TaskGroup() as tasks:
        tasks.create_task(send("first"))
        await started.wait()
        tasks.create_task(send("second"))
        await asyncio.sleep(0)
        tasks.create_task(send("person", background=False))
        await asyncio.sleep(0)
        assert len(calls) == 1
        resume.set()
    assert calls == ["first", "person", "second"]


async def test_cancelling_a_waiter_does_not_block_background_admission():
    slots = adapters._wire_slots()

    async def interactive():
        async with slots:
            pytest.fail("all slots are still held")

    async with asyncio.timeout(2), slots:
        async with slots:
            pending = asyncio.create_task(interactive())
            await asyncio.sleep(0)
            assert slots.interactive_waiters == 1
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert slots.interactive_waiters == 0
        async with slots.background():
            assert slots.locked()


async def test_recheck_after_capacity_wait_can_refuse_before_sending_any_data():
    calls = []

    async def refuse():
        calls.append("recheck")
        raise dispatch.RouteChanged

    slots = adapters._wire_slots()
    async with asyncio.timeout(2), slots:
        async with slots:
            task = asyncio.create_task(
                adapters.complete(
                    Wire.openai_chat,
                    replace(REQUEST, background=True),
                    transport=httpx.MockTransport(calls.append),
                    before_send=refuse,
                )
            )
            await asyncio.sleep(0)
            assert not calls
        with pytest.raises(dispatch.RouteChanged):
            await task
    assert calls == ["recheck"]


async def test_discovery_and_memory_checks_keep_the_approved_destination(monkeypatch):
    paths = []

    def answer(request):
        assert request.url.host == IP and request.headers["host"] == "private.test:11434"
        paths.append(request.url.path)
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"done": True})
        entry = {"name": "private", "runner": "mlx", "size": 2**32, "digest": "fixture"}
        if request.url.path == "/api/tags":
            entry["size"] = 2**30
        return httpx.Response(200, json={"models": [] if "/api/generate" in paths else [entry]})

    gate = AsyncMock()
    monkeypatch.setattr(ollama, "metadata_admission", lambda *_: gate)
    monkeypatch.setattr(ollama, "MEMORY_CHECK_EVERY", 1)
    monkeypatch.setattr(ollama.deployment, "ollama_memory_growth_limit_gib", 1)
    wire = {"base": BASE, "host": None, "destination": BASE, "connect_ip": IP, "transport": httpx.MockTransport(answer)}
    recheck = AsyncMock()
    choice = await ollama.select_model(
        None,
        provider=Provider.openai_compatible,
        pinned="private",
        policy={"preferences": ["private"]},
        key=None,
        gate_at_admission=True,
        before_send=recheck,
        **wire,
    )
    assert recheck.await_count == 2 and choice["model"] == "private"
    await ollama.hold_memory_limit(None, model="private", **wire)
    assert paths == ["/api/ps", "/api/show", "/api/ps", "/api/tags", "/api/generate", "/api/ps"]
    assert gate.await_count == len(paths)
