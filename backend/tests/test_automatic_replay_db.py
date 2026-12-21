"""Restart the real summary worker against a disposable Postgres and two fake model services."""

import asyncio
import errno
import json
import os
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.ai import host_detect
from app.core.outbox import enqueue_events
from app.core.tenant_jobs import tenant_job
from app.models.schema import AIProviderConfig, EventOutbox, InventorySummarySettings
from app.models.schema import InventorySummaryJob as Job
from app.summaries import service
from tests.test_automatic_replay import observations
from tests.test_inventory_summary_db import summary_db as summary_db

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]

PRIVATE = "https://192.168.1.2/v1"
HOSTED = "https://8.8.8.8/v1"
COUNT = 500 if os.environ.get("RUN_AUTOMATIC_500") == "1" else 8


async def submit(db, payloads):
    events = await enqueue_events(db, "device.inventory", payloads)
    await db.commit()
    await service.collect(db)
    return {event.id for event in events}


async def prepare(db, count):
    setting = await db.scalar(select(InventorySummarySettings))
    setting.automatic = True
    setting.interval_seconds = 0  # No real model to pace in this test.
    db.add(AIProviderConfig(provider="openai_compatible", base_url=PRIVATE, host_reach="custom", model="local"))
    await db.commit()
    await submit(db, observations(count, service.now(), baseline=True))
    batch = observations(count, service.now())
    sources = await submit(db, batch)
    assert len(set(await db.scalars(select(Job.cache_key).where(Job.automatic)))) == count
    return batch, sources


async def deliveries(db):
    rows = await db.scalars(select(EventOutbox.payload).where(EventOutbox.event_type == service.EVENT))
    return [(row["sourceEventID"], row["summaryID"]) for row in rows]


def answer(request):
    body = json.loads(request.content)
    result = {"message": {"content": "Chrome changed version."}, "finish_reason": "stop"}
    return httpx.Response(200, json={"model": body["model"], "choices": [result]})


async def test_restart_halfway_through_distinct_changes_then_replay_all(summary_db, monkeypatch):
    db, tenant = summary_db
    batch, sources = await prepare(db, COUNT)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    failed, completed = [], {}

    def send(request):
        host = request.url.host
        assert host in {"127.0.0.1", "192.168.1.2"}
        if not failed:
            failed.append(host)
            raise httpx.ConnectError("simulated outage")
        facts = json.loads(request.content)["messages"][-1]["content"]
        assert facts not in completed, "a committed result was requested again"
        completed[facts] = host
        return answer(request)

    # A generic connection error gives no proof of refusal. The failed job
    # stays on its original service while other jobs use the free one.
    first = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=first)
    assert failed and not completed
    for _ in range(COUNT // 2):
        assert await service.work_one(tenant, transport=first)
    assert len(completed) == COUNT // 2 and failed[0] not in completed.values()
    committed = set(await deliveries(db))
    assert len(committed) == COUNT // 2
    await db.rollback()

    # Discard the worker session and transport. Re-offer every snapshot through
    # the collector with the same source metadata. Only pending work should run.
    clock += timedelta(seconds=31)
    async with tenant_job(tenant) as fresh:
        await submit(fresh, batch)
        assert set(await deliveries(fresh)) == committed
    restarted = httpx.MockTransport(send)
    for _ in range(COUNT // 2):
        assert await service.work_one(tenant, transport=restarted)
    assert len(completed) == COUNT and failed[0] in completed.values()
    async with tenant_job(tenant) as fresh:
        await submit(fresh, batch)
        delivered = await deliveries(fresh)
        assert committed <= set(delivered)
        assert {source for source, _ in delivered} == sources
        assert len(delivered) == len({receipt for _, receipt in delivered}) == COUNT
        assert list(await fresh.scalars(select(Job.status))) == ["completed"] * COUNT
    assert not await service.work_one(tenant, transport=restarted)


async def test_connection_refusal_moves_the_same_job_to_a_private_service_immediately(summary_db, monkeypatch):
    """During a sustained outage, only one job every 30 seconds sees a refusal."""
    db, tenant = summary_db
    count = 120 if COUNT == 500 else 12
    _, sources = await prepare(db, count)
    deadlines = select(Job.source_id, Job.expires_at)
    original = dict((await db.execute(deadlines)).all())
    origin = clock = service.now()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(service, "now", lambda: clock)
    calls = []
    completed = set()

    def send(request):
        facts = json.loads(request.content)["messages"][-1]["content"]
        calls.append((request.url.host, facts))
        if request.url.host == "127.0.0.1":
            raise httpx.ConnectError("connect failed") from ConnectionRefusedError(errno.ECONNREFUSED, "refused")
        assert request.url.host == "192.168.1.2"
        return answer(request)

    transport = httpx.MockTransport(send)
    for index in range(count):
        # The first job at each cooldown boundary must switch in the same worker turn.
        elapsed = 5 * index
        clock = origin + timedelta(seconds=elapsed)
        calls.clear()
        assert await service.work_one(tenant, transport=transport)
        expected = ["127.0.0.1", "192.168.1.2"] if elapsed % 30 == 0 else ["192.168.1.2"]
        assert [host for host, _ in calls] == expected
        facts = calls[-1][1]
        assert calls[0][1] == facts and facts not in completed
        completed.add(facts)

    assert not await service.work_one(tenant, transport=transport)
    assert dict((await db.execute(deadlines)).all()) == original
    rows = (await db.execute(select(Job.provider, Job.status, Job.attempts))).all()
    refusals = 20 if COUNT == 500 else 2
    assert len(rows) == count
    assert rows.count(("openai_compatible", "completed", 2)) == refusals
    assert rows.count(("openai_compatible", "completed", 1)) == count - refusals
    delivered = await deliveries(db)
    assert {source for source, _ in delivered} == sources
    assert len(delivered) == len({receipt for _, receipt in delivered}) == count


async def test_ambiguous_connection_errors_stay_pinned_while_other_work_continues(summary_db, monkeypatch):
    """Without proof of refusal, the original retry timers and route still apply."""
    db, tenant = summary_db
    windows = 40 if COUNT == 500 else 2
    await prepare(db, 3 * windows)
    origin = service.now()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(service, "now", lambda: origin + timedelta(milliseconds=ms))
    failures, healthy = [], []

    def send(request):
        if request.url.host == "127.0.0.1":
            failures.append(ms)
            raise httpx.ConnectError("simulated service outage")
        assert request.url.host == "192.168.1.2"
        healthy.append(ms)
        return answer(request)

    transport = httpx.MockTransport(send)
    for window in range(windows):
        # One fresh job 100 ms after each terminal failure. The other service
        # takes a job during each cooldown. Keep all calls in the first hour.
        for offset in (0, 1_000, 30_000, 31_000, 90_000):
            ms = window * 90_100 + offset
            if ms < 3_600_000:
                assert await service.work_one(tenant, transport=transport)

    assert failures[:4] == [0, 30_000, 90_000, 90_100]
    assert healthy[:2] == [1_000, 31_000]
    # With 40 windows the last retry would fall just beyond the hour.
    pending = int(windows == 40)
    failed = windows - pending
    rows = (await db.execute(select(Job.provider, Job.status, Job.attempts))).all()
    assert rows.count(("apple_fm", "failed", 3)) == failed
    assert rows.count(("apple_fm", "pending", 2)) == pending
    assert len(failures) == 3 * failed + 2 * pending
    assert rows.count(("openai_compatible", "completed", 1)) == len(healthy) == 2 * windows
    assert len(await deliveries(db)) == len(healthy)


@pytest.mark.parametrize("restore", [True, False])
async def test_no_eligible_service_waits_without_spending_attempts_or_using_hosted(summary_db, monkeypatch, restore):
    db, tenant = summary_db
    await prepare(db, 1)
    deadline = await db.scalar(select(Job.expires_at))
    # Remove Apple eligibility and leave a saved hosted destination in place.
    await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
    compatible = update(AIProviderConfig).where(AIProviderConfig.provider == "openai_compatible")
    await db.execute(compatible.values(base_url=HOSTED))
    await db.commit()
    calls = []

    def send(request):
        calls.append(request.url.host)
        return answer(request)

    transport = httpx.MockTransport(send)
    await service.work_one(tenant, transport=transport)
    state = select(Job.status, Job.attempts, Job.expires_at)
    assert (await db.execute(state)).one() == ("pending", 0, deadline)
    assert not calls
    if restore:
        await db.execute(compatible.values(base_url=PRIVATE))
    await db.commit()
    clock = deadline - timedelta(minutes=1) if restore else deadline + timedelta(seconds=1)
    monkeypatch.setattr(service, "now", lambda: clock)
    assert await service.work_one(tenant, transport=transport)
    if restore:
        assert (await db.execute(state)).one() == ("completed", 1, deadline)
        assert calls == ["192.168.1.2"]
    else:
        assert (await db.execute(state)).one() == ("dropped", 0, deadline)
        assert await db.scalar(select(Job.reason)) == "expired"
        assert not calls and not await deliveries(db)


async def test_worker_interrupted_after_dispatch_can_repeat_only_on_its_original_service(summary_db, monkeypatch):
    db, tenant = summary_db
    await prepare(db, 1)
    started = asyncio.Event()
    calls = []

    async def interrupted(request):
        calls.append(request.url.host)
        started.set()
        await asyncio.Event().wait()

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        worker = tasks.create_task(service.work_one(tenant, transport=httpx.MockTransport(interrupted)))
        await started.wait()
        worker.cancel()
    assert not await deliveries(db)
    clock = (await db.scalar(select(Job.next_attempt_at))) + timedelta(seconds=1)
    await db.rollback()
    monkeypatch.setattr(service, "now", lambda: clock)

    def retry(request):
        calls.append(request.url.host)
        return answer(request)

    assert await service.work_one(tenant, transport=httpx.MockTransport(retry))
    assert len(calls) == 2 and calls[0] == calls[1]
    assert len(await deliveries(db)) == 1
