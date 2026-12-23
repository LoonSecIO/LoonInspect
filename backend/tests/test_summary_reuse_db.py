"""Original Automatic dispatches, independent device histories and bounded replay (#1238)."""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.ai import adapters, host_detect
from app.models.schema import AIProviderConfig, AIUsageWork, DataSharingSettings, EventOutbox
from app.models.schema import InventorySummaryJob as Job
from app.models.schema import InventorySummarySettings as Settings
from app.summaries import service
from app.summaries.dispatch import pin_target
from app.summaries.eligibility import eligible_targets
from app.summaries.evidence import digest
from app.summaries.provenance import destination_id
from app.summaries.reuse import automatic_key, reusable
from app.summaries.service import collect, now, work_one
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit
from tests.test_inventory_summary_db import summary_db as summary_db

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_original_completion_must_still_be_authorized_valid_and_in_lifetime(summary_db, db):
    session, _ = summary_db
    targets = await eligible_targets(session)
    target = targets[0]
    clock = now()
    evidence = {"facts": "Chrome version 2"}
    key = automatic_key(await session.scalar(select(Settings)))
    common = {"automatic": True, "evidence": evidence, "config_key": key, "cache_key": digest([key, evidence])}
    pending = Job(**common, status="pending", correlation={})
    origin = Job(
        **common,
        source_id=await emit(session, snapshot()),
        correlation={"automaticUnverifiedFallback": False},
        source_at=clock,
        created_at=clock - timedelta(minutes=2),
        finished_at=clock - timedelta(minutes=1),
        expires_at=clock + timedelta(minutes=58),
        status="completed",
        summary="Chrome updated to version 2.",
        requested_model=target.config.model,
        destination_id=destination_id(target.base, target.connect_ip),
    )
    pin_target(origin, target)
    session.add(origin)
    await session.commit()
    assert await reusable(session, pending, targets, at=clock) is origin
    # Another real tenant cannot see that result even with the same evidence, policy and destination.
    assert await reusable(db, pending, targets, at=clock) is None
    assert await reusable(session, pending, targets, at=origin.created_at + timedelta(days=8)) is None
    for field, invalid in [
        ("automatic", False),
        ("status", "cached"),
        ("status", "failed"),
        ("destination_id", None),
        ("summary", "Chrome updated to version 999."),
        ("summary", ""),
    ]:
        original = getattr(origin, field)
        setattr(origin, field, invalid)
        await session.flush()
        assert await reusable(session, pending, targets, at=clock) is None
        setattr(origin, field, original)
    await session.flush()
    await session.execute(update(DataSharingSettings).values(ai_inference=False))
    assert await reusable(session, pending, await eligible_targets(session), at=clock) is None


async def test_mac_queues_unstarted_work_until_a_local_listener_is_available(summary_db, monkeypatch):
    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True, interval_seconds=0))
    db.add(
        AIProviderConfig(provider="openai_compatible", base_url="http://127.0.0.1:8090/v1", host_reach="custom", model="local")
    )
    await db.commit()
    available = set()
    calls = []

    async def listening(address, port):
        assert address == "127.0.0.1"
        return port in available

    def reply(request):
        calls.append(request.url.port)
        return httpx.Response(200, json={"model": "local", "choices": [{"message": {"content": "Chrome changed version."}}]})

    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)
    monkeypatch.setattr(host_detect, "listening_in_this_account", listening)
    transport = httpx.MockTransport(reply)
    await emit(db, snapshot())
    await collect(db)
    await emit(db, snapshot(version="2"))
    await collect(db)
    assert len(await eligible_targets(db)) == 2  # Saved cards survive an outage.
    deadline = await db.scalar(select(Job.expires_at))
    assert not await work_one(tenant, transport=transport)
    waiting = (await db.execute(select(Job.reason, Job.attempts, Job.expires_at))).one()
    assert tuple(waiting) == ("waiting_for_service", 0, deadline)
    assert not calls

    available.add(8090)
    await db.execute(update(Job).values(next_attempt_at=now()))
    await db.commit()
    assert await work_one(tenant, transport=transport)
    await emit(db, snapshot(version="3"))
    await collect(db)
    assert await work_one(tenant, transport=transport)
    assert calls == [8090, 8090]
    results = (await db.execute(select(Job.status, Job.provider, Job.attempts))).all()
    assert [tuple(row) for row in results] == [("completed", "openai_compatible", 1)] * 2


async def test_a_stored_answer_does_not_wait_behind_jobs_no_service_can_take(summary_db, monkeypatch):
    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True, interval_seconds=0))
    await db.commit()
    available = True

    async def listening(address, port):
        return available

    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)
    monkeypatch.setattr(host_detect, "listening_in_this_account", listening)

    def reply(request):
        assert available, "nothing is listening"
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome changed version."}}]})

    transport = httpx.MockTransport(reply)
    for device in ("1", "2"):
        await emit(db, snapshot(), device=device)
    await collect(db)
    await emit(db, snapshot(version="2"))
    await collect(db)
    assert await work_one(tenant, transport=transport)
    available = False
    for version in ("3", "4"):
        await emit(db, snapshot(version=version))
        await collect(db)
    same = await emit(db, snapshot(version="2"), device="2")
    await collect(db)
    await asyncio.gather(service.drain(tenant, transport=transport), service.drain(tenant, transport=transport))
    rows = (await db.execute(select(Job.source_id, Job.status, Job.attempts).order_by(Job.created_at, Job.id))).all()
    assert [status for _, status, _ in rows] == ["completed", "pending", "pending", "cached"]
    assert (rows[-1].source_id, rows[-1].attempts) == (same, 0)


async def test_one_failed_lookup_does_not_throw_a_stored_answer_away(summary_db, monkeypatch):
    from app.core.egress import BlockedBaseUrl
    from app.summaries import eligibility

    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True, interval_seconds=0))
    await db.commit()
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"choices": [{"message": {"content": "Chrome changed version."}}]})
    )
    for device in ("1", "2"):
        await emit(db, snapshot(), device=device)
    await collect(db)
    await emit(db, snapshot(version="2"))
    await collect(db)
    assert await work_one(tenant, transport=transport)
    await emit(db, snapshot(version="2"), device="2")
    await collect(db)
    lookup, looked = eligibility.pinned_address, []

    async def pinned_address(url):
        looked.append(url)
        if len(looked) == 2:  # The check made again after the stored answer was found.
            raise BlockedBaseUrl("could not be resolved") from OSError("temporary failure in name resolution")
        return await lookup(url)

    monkeypatch.setattr(eligibility, "pinned_address", pinned_address)
    assert await work_one(tenant, transport=transport)
    assert sorted(await db.scalars(select(Job.status))) == ["cached", "completed"]


@pytest.mark.parametrize("workers", [1, 2])
async def test_pinned_retries_do_not_end_the_pass_while_another_service_is_free(summary_db, monkeypatch, workers):
    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True, interval_seconds=0))
    db.add(AIProviderConfig(provider="openai_compatible", base_url="https://192.168.1.2/v1", host_reach="custom", model="local"))
    await db.commit()
    devices = range(1, workers + 2)
    for device in devices:
        await emit(db, snapshot(), device=str(device))
    await collect(db)
    for device in devices:
        await emit(db, snapshot(version=f"2.{device}"), device=str(device))
    await collect(db)

    # One due Apple retry for each worker, then a fresh job. Freeze the
    # clock so a second pass cannot hide a worker stopping prematurely.
    apple = next(t for t in await eligible_targets(db) if t.provider.value == "apple_fm")
    clock = now()
    monkeypatch.setattr(service, "now", lambda: clock)
    jobs = (await db.scalars(select(Job).order_by(Job.created_at, Job.id))).all()
    assert len(jobs) == workers + 1
    deadlines = [job.expires_at for job in jobs]
    for i, job in enumerate(jobs[:-1]):
        pin_target(job, apple)
        job.created_at = clock - timedelta(seconds=45 - i)
        job.attempts, job.reason = 1, "unreachable"
        job.next_attempt_at = clock - timedelta(seconds=1)
    await db.commit()

    async def stopped(address, port):
        assert (address, port) == ("127.0.0.1", 1976)
        return False

    calls = []

    def reply(request):
        calls.append(request.url.host)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome changed version."}}]})

    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)
    monkeypatch.setattr(host_detect, "listening_in_this_account", stopped)
    transport = httpx.MockTransport(reply)
    await asyncio.gather(*(service.drain(tenant, transport=transport) for _ in range(workers)))
    for job in jobs:
        await db.refresh(job)
    assert [job.expires_at for job in jobs] == deadlines
    for job in jobs[:-1]:
        assert (job.provider, job.reason, job.attempts) == ("apple_fm", "waiting_for_service", 1)
        assert job.next_attempt_at == clock + timedelta(seconds=5)
    assert calls == ["192.168.1.2"]
    assert (jobs[-1].status, jobs[-1].provider) == ("completed", "openai_compatible")


async def test_identical_changes_racing_across_workers_make_one_call_and_two_receipts(summary_db):
    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True))
    await db.commit()
    for device in ("1", "2"):
        await emit(db, snapshot(), device=device)
    await collect(db)
    sources = {await emit(db, snapshot(version="2"), device=device): device for device in ("1", "2")}
    await collect(db)
    calls = []
    started, resume = asyncio.Event(), asyncio.Event()

    async def reply(request):
        calls.append(request)
        started.set()
        await resume.wait()
        return httpx.Response(
            200, json={"model": "system-reported", "choices": [{"message": {"content": "Chrome updated to version 2."}}]}
        )

    transport = httpx.MockTransport(reply)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(work_one(tenant, transport=transport))
        await started.wait()
        # Another worker sees the active lease and cannot claim its twin.
        assert not await work_one(tenant, transport=transport)
        resume.set()

    # A fresh worker session can use the committed result even with the service now offline.
    offline = httpx.MockTransport(lambda _: pytest.fail("cache hit must not dial a service"))
    assert await work_one(tenant, transport=offline)
    await collect(db)
    assert not await work_one(tenant, transport=offline)
    assert len(calls) == 1
    jobs = (await db.scalars(select(Job))).all()
    assert sorted(job.status for job in jobs) == ["cached", "completed"]
    for job in jobs:
        assert job.provider == "apple_fm" and job.reported_model == "system-reported"
        assert job.destination_id == destination_id("http://127.0.0.1:1976/v1", "127.0.0.1")
    work = (await db.scalars(select(AIUsageWork))).all()
    assert len(work) == 2
    assert {row.provider for row in work} == {"apple_fm"}
    assert len({(row.service_id, row.service_label) for row in work}) == 1
    events = (await db.scalars(select(EventOutbox.payload).where(EventOutbox.event_type == "device.inventory.summary"))).all()
    assert len(events) == 2
    assert {event["sourceEventID"]: event["deviceMeta"]["jamfProID"] for event in events} == sources
    assert all(event["reportedModel"] == "system-reported" and event["summaryProvider"] == "apple_fm" for event in events)


@pytest.mark.parametrize("while_waiting", [True, False], ids=["wire-wait", "in-flight"])
@pytest.mark.parametrize("reason", ["consent_missing", "configuration_changed"])
async def test_worker_rechecks_the_destination_and_consent(summary_db, monkeypatch, while_waiting, reason):
    db, tenant = summary_db
    await db.execute(update(Settings).values(automatic=True))
    await db.commit()
    await emit(db, snapshot())
    await collect(db)
    await emit(db, snapshot(version="2"))
    await collect(db)
    calls = []

    async def change():
        if reason == "consent_missing":
            await db.execute(update(DataSharingSettings).values(ai_inference=False))
        else:
            await db.execute(update(AIProviderConfig).values(base_url="http://127.0.0.1:1977/v1", updated_at=now()))
        await db.commit()

    async def reply(request):
        calls.append(request)
        if not while_waiting:
            await change()
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome updated to version 2."}}]})

    transport = httpx.MockTransport(reply)
    if while_waiting:
        slots, waiting = adapters._wire_slots(), asyncio.Event()
        background = slots.background

        @asynccontextmanager
        async def observe_wait():
            waiting.set()
            async with background():
                yield

        monkeypatch.setattr(slots, "background", observe_wait)
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks, slots, slots:
            tasks.create_task(work_one(tenant, transport=transport))
            await waiting.wait()
            await change()
    else:
        await work_one(tenant, transport=transport)
    assert len(calls) == (0 if while_waiting else 1)
    await db.rollback()
    result = await db.scalar(select(Job))
    assert (result.status, result.reason, result.summary) == ("dropped", reason, None)
    assert await db.scalar(select(EventOutbox.id).where(EventOutbox.event_type == "device.inventory.summary")) is None
