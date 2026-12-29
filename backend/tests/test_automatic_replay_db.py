"""Restart the real summary worker against a disposable Postgres and two fake model services."""

import asyncio
import errno
import json
import os
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.ai import host_detect
from app.core.outbox import enqueue_events
from app.core.tenant_jobs import tenant_job
from app.models.schema import AIProviderConfig, EventOutbox, InventorySummarySettings
from app.models.schema import InventorySummaryJob as Job
from app.observations.history_capture import summary_history_reason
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


def reverse_order(monkeypatch, when=lambda: True):
    """Offer the services in the opposite order while `when()` holds.

    A job that had lost its pin would go to whichever free service comes first. With the original
    service first anyway, a test could not tell the two apart.
    """
    eligible = service.eligible_targets

    async def targets(session, **held):
        found = await eligible(session, **held)
        return tuple(reversed(found)) if when() else found

    monkeypatch.setattr(service, "eligible_targets", targets)


async def prepare(db, count):
    setting = await db.scalar(select(InventorySummarySettings))
    setting.automatic = True
    setting.interval_seconds = 0  # No real model to pace in this test.
    db.add(AIProviderConfig(provider="openai_compatible", base_url=PRIVATE, host_reach="custom", model="local"))
    # A hosted card is saved throughout. No request below may name it.
    db.add(AIProviderConfig(provider="anthropic", base_url="https://api.anthropic.com", model="hosted"))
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
        facts = json.loads(request.content)["messages"][-1]["content"]
        if not failed:
            failed.extend((host, facts))
            raise httpx.ConnectError("simulated outage")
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
    reverse_order(monkeypatch)
    for _ in range(COUNT // 2):
        assert await service.work_one(tenant, transport=restarted)
    original, facts = failed
    assert len(completed) == COUNT and completed[facts] == original
    async with tenant_job(tenant) as fresh:
        await submit(fresh, batch)
        delivered = await deliveries(fresh)
        assert committed <= set(delivered)
        assert {source for source, _ in delivered} == sources
        assert len(delivered) == len({receipt for _, receipt in delivered}) == COUNT
        assert list(await fresh.scalars(select(Job.status))) == ["completed"] * COUNT
    assert not await service.work_one(tenant, transport=restarted)


async def test_same_changes_on_other_macs_use_the_stored_answers(summary_db):
    """The replay above stops at intake, which sees no change. Here every change is new to its Mac."""
    db, tenant = summary_db
    _, sources = await prepare(db, COUNT)
    calls = []

    def send(request):
        calls.append(request.url.host)
        return answer(request)

    transport = httpx.MockTransport(send)
    while await service.work_one(tenant, transport=transport):
        pass
    assert len(calls) == COUNT
    await submit(db, observations(COUNT, service.now(), baseline=True, macs="twin"))
    twins = await submit(db, observations(COUNT, service.now(), macs="twin"))
    while await service.work_one(tenant, transport=transport):
        pass
    assert len(calls) == COUNT, "a stored answer was requested again"
    await db.rollback()
    rows = (await db.execute(select(Job.source_id, Job.status, Job.attempts))).all()
    assert {row.source_id for row in rows if row.status == "completed"} == sources
    assert {(row.source_id, row.attempts) for row in rows if row.status == "cached"} == {(source, 0) for source in twins}
    delivered = await deliveries(db)
    assert {source for source, _ in delivered} == sources | twins
    assert len(delivered) == len({receipt for _, receipt in delivered}) == 2 * COUNT


async def test_invalid_reply_fails_once_and_is_never_offered_to_the_other_service(summary_db):
    db, tenant = summary_db
    await prepare(db, 1)
    calls = []

    def send(request):
        calls.append(request.url.host)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome now has 987654 findings."}}]})

    await service.drain(tenant, transport=httpx.MockTransport(send))
    assert (await db.execute(select(Job.status, Job.reason, Job.attempts))).one() == ("failed", "unsupported_number", 1)
    assert len(calls) == 1 and not await deliveries(db)


async def test_both_services_refuse_and_one_returns_before_expiry(summary_db, monkeypatch):
    """Most jobs wait out the outage. The few that try a service again can use up their three attempts."""
    db, tenant = summary_db
    minutes, count = (10, 40) if COUNT == 500 else (2, 8)
    await prepare(db, count)
    deadlines = select(Job.source_id, Job.expires_at)
    original = dict((await db.execute(deadlines)).all())
    origin = clock = service.now()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(service, "now", lambda: clock)
    down, calls = {"127.0.0.1", "192.168.1.2"}, []

    def send(request):
        assert request.url.host in {"127.0.0.1", "192.168.1.2"}
        calls.append(request.url.host)
        if request.url.host in down:
            raise httpx.ConnectError("connect failed") from ConnectionRefusedError(errno.ECONNREFUSED, "refused")
        return answer(request)

    transport = httpx.MockTransport(send)
    for tick in range(minutes * 12):
        clock = origin + timedelta(seconds=5 * tick)
        await service.drain(tenant, transport=transport)
    await db.rollback()
    assert not await deliveries(db)
    # Each service is tried once every 30 seconds, however long the queue is.
    assert len(calls) <= 2 * (2 * minutes + 1)
    down.remove("192.168.1.2")
    clock += timedelta(seconds=65)
    await service.drain(tenant, transport=transport)
    await db.rollback()
    rows = (await db.execute(select(Job.status, Job.attempts, Job.reason))).all()
    failed = [row for row in rows if row.status == "failed"]
    assert set(failed) == {("failed", 3, "unreachable")}
    assert len(failed) <= minutes, "about one job a minute is lost, and no more"
    assert [row.status for row in rows].count("completed") == count - len(failed)
    assert dict((await db.execute(deadlines)).all()) == original
    assert len(await deliveries(db)) == count - len(failed)


@pytest.mark.parametrize("other", ["fixed-choice", "refuses", "answers-404", "rejected-text"])
async def test_a_service_that_fails_fast_costs_little_beside_a_fixed_choice(summary_db, monkeypatch, other):
    """One healthy service takes five seconds a summary. The other fails at once, all the way through.

    Two workers, as in the app: one holds the healthy service while the other looks for more work.
    """
    db, tenant = summary_db
    count = 400 if COUNT == 500 else 24
    await prepare(db, count)
    if other == "fixed-choice":
        await db.execute(delete(Job))
        await db.execute(update(InventorySummarySettings).values(automatic=False, provider="apple_fm"))
        await db.commit()
        await submit(db, observations(count, service.now() + timedelta(seconds=1), again=True))
    deadlines = select(Job.source_id, Job.expires_at)
    original = dict((await db.execute(deadlines)).all())
    assert len(original) == count
    origin = clock = service.now()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(service, "now", lambda: clock)
    working, finish, failing = asyncio.Event(), asyncio.Event(), []

    async def send(request):
        if request.url.host == "127.0.0.1":
            working.set()
            await finish.wait()
            return answer(request)
        assert request.url.host == "192.168.1.2"
        failing.append((clock - origin).total_seconds())
        if other == "refuses":
            raise httpx.ConnectError("connect failed") from ConnectionRefusedError(errno.ECONNREFUSED, "refused")
        if other == "rejected-text":
            text = {"message": {"content": "Chrome now has 987654 findings."}}
            return httpx.Response(200, json={"choices": [text]})
        return httpx.Response(404)

    transport = httpx.MockTransport(send)
    ticks = 0
    while await db.scalar(select(Job.id).where(Job.status.in_(("pending", "processing"))).limit(1)):
        await db.rollback()
        assert ticks < count + 60, "the queue is not moving"
        working.clear()
        finish.clear()
        async with asyncio.timeout(10), asyncio.TaskGroup() as workers:
            busy = workers.create_task(service.work_one(tenant, transport=transport))
            waiting = workers.create_task(working.wait())
            await asyncio.wait({busy, waiting}, return_when=asyncio.FIRST_COMPLETED)
            # Everything else that can be done while the healthy service is on its five seconds. With a
            # fixed choice that is nothing: a second worker waits for the same service.
            if other != "fixed-choice":
                await service.drain(tenant, transport=transport)
            clock += timedelta(seconds=5)
            finish.set()
            working.set()
        ticks += 1
    await db.rollback()
    rows = (await db.execute(select(Job.status, Job.reason))).all()
    completed = rows.count(("completed", None))
    failed = rows.count(("failed", "unsupported_number" if other == "rejected-text" else "http_status"))
    assert completed + failed == count and dict((await db.execute(deadlines)).all()) == original
    assert len(await deliveries(db)) == completed
    # The healthy service is never left idle for long: a tick for each summary, and a few to finish.
    assert ticks <= count + 5
    if other == "answers-404":
        # One summary each time a pause ends: after 30 seconds, 1, 2 and 4 minutes, then every 5.
        assert failing[:2] == [0, 30] and failed == len(failing) <= (10 if COUNT == 500 else 3)
    elif other == "rejected-text":
        # Ten in a row before the first pause, then the same schedule.
        assert failing[:10] == [0] * 10 and failing[10:11] == [30] and failed == len(failing) <= 19
    else:
        assert failed == 0 and len(failing) <= ticks * 5 / 30 + 2
    print(f"FIGURES {other}: {completed} completed, {failed} failed, {ticks * 5} s, {len(failing)} calls to the failing service")


@pytest.mark.parametrize("services", [2, 1], ids=["both-fail", "one-left"])
@pytest.mark.parametrize("repaired", [True, False], ids=["repaired", "never-repaired"])
async def test_only_failing_services_leave_the_queue_waiting_until_its_deadline(summary_db, monkeypatch, services, repaired):
    """Every service answers 401. A fixed choice fails the whole queue at once. Automatic loses one job a pause."""
    db, tenant = summary_db
    count = 40  # More than two services can fail in an hour.
    await prepare(db, count)
    if services == 1:
        await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
        await db.commit()
    deadlines = select(Job.source_id, Job.expires_at)
    original = dict((await db.execute(deadlines)).all())
    origin = clock = service.now()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(service, "now", lambda: clock)
    rejected, calls, picks = True, [], 0
    work_one = service.work_one

    async def counted(*args, **kwargs):
        nonlocal picks
        picks += 1
        return await work_one(*args, **kwargs)

    monkeypatch.setattr(service, "work_one", counted)

    def send(request):
        assert request.url.host in {"127.0.0.1", "192.168.1.2"}
        calls.append(request.url.host)
        return httpx.Response(401) if rejected else answer(request)

    transport = httpx.MockTransport(send)
    for seconds in range(0, 1800 if repaired else 3630, 10):
        clock, before, spent = origin + timedelta(seconds=seconds), picks, len(calls)
        await service.drain(tenant, transport=transport)
        # Each pass looks at one job more than it can send. It never walks the waiting queue.
        assert clock >= min(original.values()) or picks - before <= len(calls) - spent + 1
    await db.rollback()
    # After 30 seconds, 1, 2 and 4 minutes, then every 5: 9 tries in half an hour, 15 in an hour.
    assert len(calls) <= services * (9 if repaired else 15)
    if repaired:
        waits = select(Job.reason, Job.attempts).where(Job.reason.like("waiting%"))
        assert set((await db.execute(waits)).all()) == {("waiting_for_paused_service", 0)}
        await db.rollback()
        rejected = False
        clock += timedelta(minutes=5)
        await service.drain(tenant, transport=transport)
    rows = (await db.execute(select(Job.status, Job.reason, Job.attempts))).all()
    failed = rows.count(("failed", "http_status", 1))
    rest = ("completed", None, 1) if repaired else ("dropped", "expired", 0)
    assert failed + rows.count(rest) == count and dict((await db.execute(deadlines)).all()) == original
    if not repaired:
        # Every one of them, although a worker had looked at only the first in the queue before then.
        dropped = (await db.scalars(select(Job.correlation).where(Job.status == "dropped"))).all()
        assert {summary_history_reason("expired", c) for c in dropped} == {"expired_waiting_for_paused_service"}
        assert {c["pausedProvider"] for c in dropped} <= {"apple_fm", "openai_compatible"}
    print(f"FIGURES 401 from {services}, repaired={repaired}: {failed} failed, {count - failed} {rest[0]}, {picks} picks")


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
    # On a retry the other service is free and offered first, so only the pin keeps the job here.
    reverse_order(monkeypatch, when=lambda: ms % 90_100 in (30_000, 90_000))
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
    reverse_order(monkeypatch)

    def retry(request):
        calls.append(request.url.host)
        return answer(request)

    assert await service.work_one(tenant, transport=httpx.MockTransport(retry))
    assert len(calls) == 2 and calls[0] == calls[1]
    assert len(await deliveries(db)) == 1


async def test_builtin_retry_with_expired_measurement_is_a_configuration_change(summary_db, monkeypatch, real_apple_requirements):
    from app.ai.providers import BUILTIN_APPLE
    from app.core import apple_requirements as requirements
    from app.summaries import dispatch, eligibility

    db, tenant = summary_db
    version = "27.2"

    async def host_facts(_card):
        return True, version, "Apple M2"

    pin = eligibility.pinned_address

    async def network_only(url):
        assert url != BUILTIN_APPLE
        return await pin(url)

    monkeypatch.setattr("app.api.ai.is_native_mac_app", lambda: True)
    monkeypatch.setattr(requirements, "host_facts", host_facts)
    monkeypatch.setattr(eligibility, "pinned_address", network_only)
    apple = await db.scalar(select(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm"))
    apple.base_url = BUILTIN_APPLE
    card = requirements.card_of(apple.base_url, apple.host_reach, apple.model)
    apple.verified_window = requirements.to_store(card, version, "Apple M2", requirements.Measurement("at_least"))
    await prepare(db, 1)
    target = next(t for t in await eligibility.eligible_targets(db) if t.base == BUILTIN_APPLE)
    job = await db.scalar(select(Job).where(Job.automatic))
    dispatch.pin_target(job, target)
    job.attempts = 1
    await db.commit()

    version = "27.3"
    assert await service.work_one(tenant, transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP")))
    await db.refresh(job)
    assert (job.status, job.reason) == ("dropped", "configuration_changed")
