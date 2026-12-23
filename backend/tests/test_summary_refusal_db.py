"""Only a proven pre-send refusal can move Automatic work to a different service."""

import asyncio
import itertools
import os
from datetime import timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.ai import host_detect
from app.core.database import session_for_tenant
from app.models.schema import (
    AIProviderConfig,
    AIUsageAttempt,
    AIUsageWork,
    DataSharingSettings,
    EventOutbox,
    InventorySummaryJob,
    InventorySummarySettings,
)
from app.observations.history_capture import summary_history_reason
from app.summaries import dispatch, service
from app.summaries.provenance import destination_id
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit
from tests.test_inventory_summary_db import summary_db as summary_db

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]

APPLE = "127.0.0.1"
PRIVATE = "192.168.1.2"


async def prepare(db, monkeypatch, *, automatic=True, other=PRIVATE, discovery=False):
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    await db.execute(update(InventorySummarySettings).values(automatic=automatic, interval_seconds=0))
    db.add(
        AIProviderConfig(
            provider="openai_compatible",
            base_url=f"https://{other}/v1",
            host_reach="custom",
            model="local",
            ollama_policy={"preferences": ["local"], "fallback": "local"} if discovery else None,
        )
    )
    await db.commit()
    await emit(db, snapshot())
    await service.collect(db)
    await emit(db, snapshot(version="2"))
    await service.collect(db)
    return (await db.scalars(select(InventorySummaryJob))).one()


def refuse():
    raise httpx.ConnectError("All connection attempts failed") from ConnectionRefusedError()


def answer():
    return httpx.Response(200, json={"model": "reported", "choices": [{"message": {"content": "Chrome changed version."}}]})


async def test_second_worker_skips_refused_endpoint_while_first_is_still_answering(summary_db, monkeypatch):
    db, tenant = summary_db
    first = await prepare(db, monkeypatch)
    source = await emit(db, snapshot(version="3"))
    await service.collect(db)
    second = await db.scalar(select(InventorySummaryJob).where(InventorySummaryJob.source_id == source))
    deadline = second.expires_at
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def send(request):
        calls.append(request.url.host)
        if request.url.host == APPLE:
            refuse()
        started.set()
        await release.wait()
        return answer()

    transport = httpx.MockTransport(send)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(service.work_one(tenant, transport=transport))
        await started.wait()
        try:
            assert not await service.work_one(tenant, transport=transport)
        finally:
            release.set()
    await db.refresh(first)
    await db.refresh(second)
    assert calls == [APPLE, PRIVATE]
    assert first.status == "completed"
    assert (second.reason, second.attempts, second.expires_at) == ("waiting_for_service", 0, deadline)
    clock = second.next_attempt_at
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(second)
    assert calls == [APPLE, PRIVATE, PRIVATE]
    assert (second.status, second.attempts, second.expires_at) == ("completed", 1, deadline)


async def test_new_jobs_skip_only_until_thirty_seconds_after_the_actual_refusal(summary_db, monkeypatch):
    db, tenant = summary_db
    await prepare(db, monkeypatch)
    origin = clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    calls = []

    def send(request):
        nonlocal clock
        calls.append((request.url.host, (clock - origin).total_seconds()))
        if len(calls) == 1:
            clock += timedelta(seconds=2)
            refuse()
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    for version, offset in (("3", 3), ("4", 31), ("5", 32), ("6", 33)):
        clock = origin + timedelta(seconds=offset)
        await emit(db, snapshot(version=version))
        await service.collect(db)
        assert await service.work_one(tenant, transport=transport)
    assert calls == [(APPLE, 0), (PRIVATE, 2), (PRIVATE, 3), (PRIVATE, 31), (APPLE, 32), (APPLE, 33)]


@pytest.mark.parametrize("discovery", [True, False])
async def test_compatible_refusal_can_move_to_apple(summary_db, monkeypatch, discovery):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, discovery=discovery)
    eligible = service.eligible_targets

    async def compatible_first(session, **held):
        return tuple(reversed(await eligible(session, **held)))

    monkeypatch.setattr(service, "eligible_targets", compatible_first)
    calls = []

    def send(request):
        calls.append((request.url.host, request.method))
        if request.url.host == PRIVATE:
            refuse()
        return answer()

    assert await service.work_one(tenant, transport=httpx.MockTransport(send))
    await db.refresh(job)
    assert calls == [(PRIVATE, "GET" if discovery else "POST"), (APPLE, "POST")]
    # Model listing has no inventory and is not an inference attempt.
    assert (job.provider, job.requested_model, job.attempts, job.status) == (
        "apple_fm",
        "system",
        1 if discovery else 2,
        "completed",
    )
    assert (await db.get(AIUsageWork, job.id)).provider == "apple_fm"
    await emit(db, snapshot(version="3"))
    await service.collect(db)
    assert await service.work_one(tenant, transport=httpx.MockTransport(send))
    assert calls[1:] == [(APPLE, "POST"), (APPLE, "POST")]


async def test_refused_discovery_without_an_alternative_waits_without_sending_inventory(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, discovery=True)
    deadline, clock = job.expires_at, service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    apple = AIProviderConfig.provider == "apple_fm"
    original = await db.scalar(select(AIProviderConfig.base_url).where(apple))
    await db.execute(update(AIProviderConfig).where(apple).values(base_url="https://8.8.8.8/v1"))
    await db.commit()
    calls = []

    def send(request):
        calls.append((request.url.host, request.method))
        if request.url.host == PRIVATE:
            refuse()
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.attempts, job.reason, job.expires_at) == ("pending", 0, "waiting_for_service", deadline)
    clock = job.next_attempt_at
    assert not await service.work_one(tenant, transport=transport)
    assert calls == [(PRIVATE, "GET")]
    await db.execute(update(AIProviderConfig).where(apple).values(base_url=original))
    await db.commit()
    await db.refresh(job)
    clock = job.next_attempt_at
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [(PRIVATE, "GET"), (APPLE, "POST")]
    assert (job.status, job.attempts, job.expires_at) == ("completed", 1, deadline)


async def test_late_discovery_refusal_does_not_release_an_expired_lease(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, discovery=True)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    eligible = service.eligible_targets

    async def compatible_first(session, **held):
        return tuple(reversed(await eligible(session, **held)))

    def send(request):
        nonlocal clock
        assert (request.url.host, request.method) == (PRIVATE, "GET")
        clock += timedelta(minutes=2)
        refuse()

    monkeypatch.setattr(service, "eligible_targets", compatible_first)
    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.provider, job.attempts) == ("processing", "openai_compatible", 0)
    assert job.correlation.get("automaticRoute")
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.provider, job.reason, job.attempts) == ("openai_compatible", "waiting_for_service", 0)


async def occupy(db, provider, clock):
    """Another worker's call in progress on `provider`, for longer than any of these tests run."""
    held = InventorySummaryJob(
        source_id=await emit(db, snapshot(), device="held"),
        created_at=clock,
        source_at=clock,
        expires_at=clock + timedelta(hours=1),
        provider=provider,
        automatic=True,
        config_key="other",
        cache_key="other",
        evidence={},
        correlation={},
        status="processing",
        next_attempt_at=clock + timedelta(minutes=50),
    )
    db.add(held)
    await db.commit()
    return held


async def test_refused_job_waits_for_a_busy_service_without_spending_its_attempts(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    origin = clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    held = await occupy(db, "openai_compatible", clock)
    calls = []

    def send(request):
        calls.append(request.url.host)
        if request.url.host == APPLE:
            refuse()
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE] and job.status == "pending"
    # The refusal proved nothing was sent, so the healthy service is worth waiting for.
    # Trying the stopped one again at 30 and 60 seconds would use up all three attempts.
    for seconds in range(30, 300, 5):
        clock = origin + timedelta(seconds=seconds)
        await service.drain(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE]
    assert (job.status, job.reason, job.attempts) == ("pending", "waiting_for_service", 1)
    held.status = "completed"
    await db.commit()
    clock += timedelta(seconds=5)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE, PRIVATE]
    assert (job.provider, job.attempts, job.status) == ("openai_compatible", 2, "completed")
    assert (job.requested_model, job.destination_id) == ("local", destination_id(f"https://{PRIVATE}/v1", PRIVATE))


@pytest.mark.parametrize("fault", ["access", "missing", "option", "server", "format", "model"])
async def test_service_that_cannot_answer_does_not_take_the_whole_queue(summary_db, monkeypatch, fault):
    """It fails in milliseconds while the healthy service is busy, so nothing else would slow the queue down."""
    db, tenant = summary_db
    await prepare(db, monkeypatch)
    if fault == "model":
        card = AIProviderConfig.provider == "openai_compatible"
        await db.execute(update(AIProviderConfig).where(card).values(ollama_policy={"preferences": ["local"]}))
        await db.commit()
    for version in "345678":
        await emit(db, snapshot(version=version))
        await service.collect(db)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    held = await occupy(db, "apple_fm", clock)
    broken, calls = True, []

    def send(request):
        assert request.url.host == PRIVATE
        if fault == "model" and request.method == "GET":
            models = [] if broken else [{"name": "local", "model": "local", "digest": "a", "size": 1}]
            return httpx.Response(200, json={"models": models})
        if request.url.path.endswith("/api/show"):
            return httpx.Response(200, json={"capabilities": ["completion"]})
        calls.append(request.url.host)
        if not broken:
            return answer()
        return httpx.Response(
            {"access": 401, "missing": 404, "option": 400, "server": 500}.get(fault, 200), json={"unexpected": True}
        )

    transport = httpx.MockTransport(send)
    states = select(InventorySummaryJob.status).where(InventorySummaryJob.id != held.id)
    origin, failures = clock, []
    for seconds in range(0, 215, 5):
        clock = origin + timedelta(seconds=seconds)
        await service.drain(tenant, transport=transport)
        failures.append(list(await db.scalars(states)).count("failed"))
        await db.rollback()
    # The wait says that a service is paused after an error, not only that none is free.
    waits = select(InventorySummaryJob.reason, InventorySummaryJob.attempts).where(InventorySummaryJob.reason.like("waiting%"))
    assert set((await db.execute(waits)).all()) == {("waiting_for_paused_service", 0)}
    # One job each time the pause ends, after 30 seconds, one minute, then two.
    assert [seconds * 5 for seconds, count in enumerate(failures) if count != failures[seconds - 1]] == [0, 30, 90, 210]
    broken = False
    clock += timedelta(minutes=4)
    await service.drain(tenant, transport=transport)
    assert sorted(await db.scalars(states)) == [*["completed"] * 3, *["failed"] * 4]
    # A failed job is never handed to the other service, and an answer ends the pause.
    assert len(calls) == (3 if fault == "model" else 7) and not [key for key in dispatch._faulty if key[0] == tenant]


async def test_a_rate_limit_keeps_its_own_timer_and_never_adds_to_the_pause(summary_db, monkeypatch):
    db, tenant = summary_db
    await prepare(db, monkeypatch)
    await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
    await db.commit()
    for version in "345":
        await emit(db, snapshot(version=version))
        await service.collect(db)
    origin = clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    statuses, calls = [401, 429, 429, 200, 200, 200], []

    def send(request):
        calls.append((clock - origin).total_seconds())
        status = statuses[len(calls) - 1]
        return answer() if status == 200 else httpx.Response(status)

    transport = httpx.MockTransport(send)
    for seconds in range(0, 125, 5):
        clock = origin + timedelta(seconds=seconds)
        await service.drain(tenant, transport=transport)
        if calls[-1] == 30:
            # The rate limit left the pause the error started as it was: over, and not longer.
            assert [(fault.until, fault.pause) for key, fault in dispatch._faulty.items() if key[0] == tenant] == [
                (origin + timedelta(seconds=30), timedelta(seconds=30))
            ]
    # The error pauses the service for 30 seconds. The limited job retries after its usual 30 and 60.
    assert calls[:4] == [0, 30, 60, 120]
    rows = (await db.execute(select(InventorySummaryJob.status, InventorySummaryJob.attempts))).all()
    assert sorted(rows) == [("completed", 1), ("completed", 1), ("completed", 3), ("failed", 1)]


async def test_a_retry_waiting_for_its_own_service_does_not_blame_the_paused_one(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)

    def send(request):
        if request.url.host == APPLE:
            raise httpx.ReadTimeout("late")
        return httpx.Response(401)

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.provider, job.reason) == ("apple_fm", "timeout")
    # The other service now answers 401 and is paused. Correcting it would do nothing for this job.
    await emit(db, snapshot(version="3"))
    await service.collect(db)
    clock += timedelta(seconds=20)
    await service.drain(tenant, transport=transport)
    assert [fault.provider for (owner, _), fault in dispatch._faulty.items() if owner == tenant] == ["openai_compatible"]
    held = await occupy(db, "apple_fm", clock)
    held.next_attempt_at = held.expires_at = clock + timedelta(hours=3)
    await db.commit()
    clock = job.next_attempt_at
    await service.drain(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.provider, job.reason) == ("pending", "apple_fm", "waiting_for_service")
    # Nor when its hour ends, with the other service paused once more.
    clock = job.expires_at - timedelta(seconds=10)
    await emit(db, snapshot(version="4"), age=(service.now() - clock).total_seconds())
    await service.collect(db)
    await service.drain(tenant, transport=transport)
    clock = job.expires_at
    await service.drain(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.reason, job.provider) == ("dropped", "expired", "apple_fm")
    assert summary_history_reason(job.reason, job.correlation) == "expired_waiting_for_service"


async def test_editing_the_card_ends_the_pause_for_a_service_that_could_not_answer(summary_db, monkeypatch):
    db, tenant = summary_db
    await prepare(db, monkeypatch)
    await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
    await emit(db, snapshot(version="3"))
    await service.collect(db)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    accepted = False

    def send(request):
        return answer() if accepted else httpx.Response(401)

    transport = httpx.MockTransport(send)
    states = select(InventorySummaryJob.status)
    await service.drain(tenant, transport=transport)
    assert sorted(await db.scalars(states)) == ["failed", "pending"]
    # The administrator corrects the key. Nothing should make them wait to see it work.
    accepted = True
    card = await db.scalar(select(AIProviderConfig).where(AIProviderConfig.provider == "openai_compatible"))
    card.updated_at = clock + timedelta(seconds=1)
    await db.commit()
    clock += timedelta(seconds=5)
    await service.drain(tenant, transport=transport)
    assert sorted(await db.scalars(states)) == ["completed", "failed"]


REJECTED = "Chrome now has 987654 findings."


async def replies(db, tenant, monkeypatch, texts, *, apple, seconds=(0,)):
    """Fourteen queued changes, and what became of them after a pass at each of `seconds`. Apple is as `apple` says."""
    job = await prepare(db, monkeypatch)
    for version in range(3, 16):
        await emit(db, snapshot(version=str(version)))
        await service.collect(db)
    origin = clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    held = await occupy(db, "apple_fm", clock) if apple in ("busy", "busy-and-poor") else None
    if apple == "off":
        await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
        await db.commit()
    if apple == "busy-and-poor":
        target = next(t for t in await service.eligible_targets(db) if t.provider.value == "apple_fm")
        for used in (True, True, False, True, False, True, False, False, False, False):
            dispatch._remember(job, target, used)
    calls = []

    def send(request):
        calls.append((request.url.host, int((clock - origin).total_seconds())))
        text = next(texts) if request.url.host == PRIVATE else REJECTED
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    for second in seconds:
        clock = origin + timedelta(seconds=second)
        await service.drain(tenant, transport=httpx.MockTransport(send))
    rows = select(InventorySummaryJob.status, InventorySummaryJob.attempts)
    found = sorted((await db.execute(rows.where(InventorySummaryJob.id != held.id) if held else rows)).all())
    await db.rollback()
    return found, calls


async def test_ten_rejected_replies_in_a_row_leave_the_queue_to_the_other_service(summary_db, monkeypatch):
    db, tenant = summary_db
    # The rest wait for the busy service without an attempt. One tries again after 30 seconds, one a minute later.
    found, calls = await replies(db, tenant, monkeypatch, itertools.repeat(REJECTED), apple="busy", seconds=range(0, 95, 5))
    assert calls == [(PRIVATE, 0)] * 10 + [(PRIVATE, 30), (PRIVATE, 90)]
    assert found == [("failed", 1)] * 12 + [("pending", 0)] * 2


async def test_an_accepted_reply_starts_the_count_again(summary_db, monkeypatch):
    db, tenant = summary_db
    texts = itertools.chain([REJECTED] * 9, ["Chrome changed version."], itertools.repeat(REJECTED))
    found, _ = await replies(db, tenant, monkeypatch, texts, apple="busy")
    assert found == [("completed", 1)] + [("failed", 1)] * 13


@pytest.mark.parametrize("apple", ["off", "bad", "busy-and-poor"])
async def test_rejected_replies_never_hold_up_a_queue_with_nowhere_better_to_go(summary_db, monkeypatch, apple):
    """One service, two that both return rejected text, and a second that does little better than the first."""
    db, tenant = summary_db
    found, calls = await replies(db, tenant, monkeypatch, itertools.repeat(REJECTED), apple=apple)
    assert found == [("failed", 1)] * 14 and len(calls) == 14


async def test_a_stopped_mac_listener_is_nowhere_better_to_go(summary_db, monkeypatch):
    db, tenant = summary_db

    async def listening(address, port):
        return False

    async def in_the_mac_app(*args, **kwargs):
        monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)
        monkeypatch.setattr(host_detect, "listening_in_this_account", listening)
        return await drain(*args, **kwargs)

    drain = service.drain
    monkeypatch.setattr(service, "drain", in_the_mac_app)
    found, calls = await replies(db, tenant, monkeypatch, itertools.repeat(REJECTED), apple="stopped")
    assert found == [("failed", 1)] * 14 and calls == [(PRIVATE, 0)] * 14


async def test_saving_the_card_ends_the_pause_after_rejected_replies(summary_db, monkeypatch):
    db, tenant = summary_db
    drain, passes = service.drain, []

    async def saved_before_the_second_pass(*args, **kwargs):
        passes.append(1)
        if len(passes) == 2:
            card = AIProviderConfig.provider == "openai_compatible"
            await db.execute(update(AIProviderConfig).where(card).values(model="better", updated_at=service.now()))
            await db.commit()
        return await drain(*args, **kwargs)

    monkeypatch.setattr(service, "drain", saved_before_the_second_pass)
    texts = itertools.chain([REJECTED] * 10, itertools.repeat("Chrome changed version."))
    found, _ = await replies(db, tenant, monkeypatch, texts, apple="busy", seconds=(0, 5))
    assert found == [("completed", 1)] * 4 + [("failed", 1)] * 10


async def test_job_released_after_a_refused_listing_sees_the_paused_service(summary_db, monkeypatch):
    """Ollama refuses while it is asked for its models. The job is anyone's again, so Apple's error explains its wait."""
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, discovery=True)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    apple, _ = await service.eligible_targets(db)
    dispatch.record_fault(job, apple, clock, "http_status")

    def send(request):
        assert request.url.host == PRIVATE and request.method == "GET"
        refuse()

    assert await service.work_one(tenant, transport=httpx.MockTransport(send))
    await db.refresh(job)
    assert not job.correlation.get("automaticRoute") and not job.attempts
    assert (await dispatch.paused_service(db, job, clock)).provider == "apple_fm"


@pytest.mark.parametrize("when", ["before-send", "after-answer", "retry", "one-lookup"])
async def test_a_name_that_does_not_resolve_right_now_is_not_a_changed_setting(summary_db, monkeypatch, when):
    from app.core.egress import BlockedBaseUrl
    from app.summaries import eligibility

    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
    await db.commit()
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    resolving, lookup, select_model = True, eligibility.pinned_address, service.select_model
    retried = when in ("retry", "one-lookup")

    async def pinned_address(url):
        nonlocal resolving
        if not resolving:
            resolving = when == "one-lookup"  # It resolves again before anything can ask twice.
            raise BlockedBaseUrl("could not be resolved") from OSError("temporary failure in name resolution")
        return await lookup(url)

    async def selected(*args, **kwargs):
        nonlocal resolving
        resolving = when != "before-send"
        return await select_model(*args, **kwargs)

    monkeypatch.setattr(eligibility, "pinned_address", pinned_address)
    monkeypatch.setattr(service, "select_model", selected)
    calls = []

    def send(request):
        nonlocal resolving
        calls.append(request.url.host)
        if retried and len(calls) == 1:
            raise httpx.ReadTimeout("late")
        resolving = when != "after-answer"
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    if retried:
        clock, resolving = job.next_attempt_at, False
        assert await service.work_one(tenant, transport=transport)
        await db.refresh(job)
        assert (job.status, job.reason, job.attempts) == ("pending", "waiting_for_service", 1)
        clock, resolving = job.next_attempt_at, True
        assert await service.work_one(tenant, transport=transport)
        await db.refresh(job)
    # The address checked when the job was reserved is the one the request is pinned to.
    assert calls == [PRIVATE] * (2 if retried else 1)
    assert (job.status, job.reason, job.provider) == ("completed", None, "openai_compatible")


@pytest.mark.parametrize("card", ["removed", "unresolvable"])
async def test_refused_job_is_not_tied_to_the_card_that_refused_it(summary_db, monkeypatch, card):
    from app.core.egress import BlockedBaseUrl
    from app.summaries import eligibility

    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    origin = clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    held = await occupy(db, "openai_compatible", clock)
    calls = []

    def send(request):
        calls.append(request.url.host)
        if request.url.host == APPLE:
            refuse()
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    if card == "removed":
        await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm"))
    lookup = eligibility.pinned_address

    async def pinned_address(url):
        if card == "unresolvable" and APPLE in url:
            raise BlockedBaseUrl("could not be resolved") from OSError("temporary failure in name resolution")
        return await lookup(url)

    monkeypatch.setattr(eligibility, "pinned_address", pinned_address)
    await db.commit()
    clock = origin + timedelta(seconds=30)
    await service.drain(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.reason, job.attempts) == ("pending", "waiting_for_service", 1)
    held.status = "completed"
    await db.commit()
    clock += timedelta(seconds=5)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE, PRIVATE] and (job.status, job.provider) == ("completed", "openai_compatible")


@pytest.mark.parametrize("automatic", [True, False], ids=["automatic", "manual"])
@pytest.mark.parametrize("ends", ["answer", "timeout", "crash", "invalid", "no-model", "before-send"])
async def test_a_worker_that_wakes_after_its_lease_leaves_the_other_workers_answer_alone(
    summary_db, monkeypatch, ends, automatic
):
    """A Mac that sleeps through a call can wake after the two-minute lease, with the job already done by the other worker."""
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, automatic=automatic)
    policy = {"preferences": ["local"]} if ends == "no-model" else None
    card = AIProviderConfig.provider == "openai_compatible"
    await db.execute(update(AIProviderConfig).where(card).values(ollama_policy=policy))
    await db.execute(update(AIProviderConfig).where(~card).values(model="pcc"))
    if not automatic:
        await db.execute(update(InventorySummarySettings).values(provider="openai_compatible"))
        # The queued job was made for the Apple card. Make one for this card.
        await db.execute(delete(InventorySummaryJob))
        await db.commit()
        await emit(db, snapshot(version="3"))
        await service.collect(db)
        job = (await db.scalars(select(InventorySummaryJob))).one()
    await db.commit()
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    slept, prompts, require = False, [], service.require_ai

    async def sleep_through_the_lease():
        """The other worker takes the job and finishes it."""
        nonlocal clock, slept
        if slept:
            return False
        slept = True
        clock += timedelta(minutes=10)
        assert await service.work_one(tenant, transport=transport)
        return True

    async def admitted(*args, **kwargs):
        admission = await require(*args, **kwargs)
        if ends == "before-send":
            await sleep_through_the_lease()
        return admission

    async def send(request):
        if request.url.path.endswith("/api/show"):
            return httpx.Response(200, json={"capabilities": ["completion"]})
        if request.method == "GET":
            late = await sleep_through_the_lease()
            return httpx.Response(200, json={"models": [] if late else [{"name": "local", "model": "local", "digest": "a"}]})
        prompts.append(request.url.host)
        if await sleep_through_the_lease():
            if ends == "timeout":
                raise httpx.ReadTimeout("late")
            if ends == "crash":
                raise RuntimeError("unexpected")
            if ends == "invalid":
                return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome now has 987654 findings."}}]})
        return answer()

    monkeypatch.setattr(service, "require_ai", admitted)
    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    clock += timedelta(minutes=5)
    assert not await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.reason, job.summary) == ("completed", None, "Chrome changed version.")
    events = (await db.scalars(select(EventOutbox).where(EventOutbox.event_type == service.EVENT))).all()
    assert len(events) == 1
    assert (await db.get(AIUsageWork, job.id)).outcome == "completed"
    # A worker that no longer has the job sends nothing more for it.
    assert len(prompts) == (1 if ends in ("no-model", "before-send") else 2)


async def test_job_both_services_refused_uses_whichever_one_qualifies_next(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    down, calls = True, []

    def send(request):
        calls.append(request.url.host)
        if down:
            refuse()
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE, PRIVATE] and job.provider == "openai_compatible"
    # The administrator removes the card that refused last. No service ever received this job.
    await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == "openai_compatible"))
    await db.commit()
    clock, down = job.next_attempt_at, False
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE, PRIVATE, APPLE] and (job.status, job.provider) == ("completed", "apple_fm")


async def test_no_row_lock_is_held_while_a_service_answers(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)

    async def send(request):
        async with session_for_tenant(tenant) as other:
            # Raises at once if the worker's own transaction still holds the row.
            row = select(InventorySummaryJob.status).where(InventorySummaryJob.id == job.id).with_for_update(nowait=True)
            assert await other.scalar(row) == "processing"
        return answer()

    assert await service.work_one(tenant, transport=httpx.MockTransport(send))
    await db.refresh(job)
    assert job.status == "completed"


@pytest.mark.parametrize("withdrawn", [False, True])
async def test_a_rejected_reply_still_counts_toward_the_memory_check(summary_db, monkeypatch, withdrawn):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    await db.execute(update(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm").values(model="pcc"))
    await db.commit()
    check = AsyncMock()
    monkeypatch.setattr(service, "hold_memory_limit", check)
    monkeypatch.setattr(service, "is_ollama", lambda config, base: True)

    async def send(request):
        if withdrawn:
            async with session_for_tenant(tenant) as other:
                await other.execute(update(DataSharingSettings).values(ai_inference=False))
                await other.commit()
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome now has 987654 findings."}}]})

    assert await service.work_one(tenant, transport=httpx.MockTransport(send))
    await db.refresh(job)
    # An answer grew the model whether or not it was usable. Withdrawn consent still ends every call.
    assert check.await_count == int(not withdrawn)
    expected = ("dropped", "consent_missing") if withdrawn else ("failed", "unsupported_number")
    assert (job.status, job.reason) == expected


async def test_refusal_switches_immediately_with_one_receipt_and_both_attempts(summary_db, monkeypatch):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    deadline, clock = job.expires_at, service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    calls = []

    def send(request):
        calls.append((request.url.host, service.now()))
        if request.url.host == APPLE:
            refuse()
        assert request.url.host == PRIVATE
        return answer()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    assert calls == [(APPLE, clock), (PRIVATE, clock)]
    assert not await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert (job.status, job.provider, job.attempts, job.reason) == ("completed", "openai_compatible", 2, None)
    assert job.expires_at == deadline and job.destination_id == destination_id(f"https://{PRIVATE}/v1", PRIVATE)
    assert (job.requested_model, job.reported_model) == ("local", "reported")
    work = await db.get(AIUsageWork, job.id)
    attempts = (
        await db.scalars(select(AIUsageAttempt).where(AIUsageAttempt.work_id == job.id).order_by(AIUsageAttempt.attempt_number))
    ).all()
    assert [(a.attempt_number, a.provider, a.outcome) for a in attempts] == [
        (1, "apple_fm", "unavailable"),
        (2, "openai_compatible", "answered"),
    ]
    assert attempts[0].service_id != attempts[1].service_id
    assert (work.provider, work.service_id, work.requested, work.outcome) == (
        job.provider,
        attempts[1].service_id,
        "local",
        "completed",
    )
    event = (await db.scalars(select(EventOutbox).where(EventOutbox.event_type == service.EVENT))).one().payload
    assert event["sourceEventID"] == job.source_id and event["summaryProvider"] == job.provider
    assert event["summaryID"] == str(job.id) and event["reportedModel"] == "reported"


@pytest.mark.parametrize("case", ["unproven", "timeout", "read", "rate", "access", "manual", "hosted", "lease"])
async def test_uncertain_delivery_or_ineligible_route_never_switches(summary_db, monkeypatch, case):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch, automatic=case != "manual", other="8.8.8.8" if case == "hosted" else PRIVATE)
    if case == "lease":
        from app.summaries.eligibility import eligible_targets

        dispatch.pin_target(job, (await eligible_targets(db))[0])
        job.status = "processing"
        await db.commit()
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    calls = []

    def send(request):
        calls.append(request.url.host)
        if len(calls) == 1:
            if case == "unproven":
                raise httpx.ConnectError("connection refused")
            if case == "timeout":
                raise httpx.ReadTimeout("late")
            if case == "read":
                raise httpx.ReadError("late") from ConnectionRefusedError()
            if case in ("rate", "access"):
                return httpx.Response(429 if case == "rate" else 403)
        refuse()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == [APPLE]
    assert ((tenant, (APPLE, 1976)) in dispatch._refused_until) == (case in ("hosted", "lease"))
    if case == "access":
        assert job.status == "failed"
        return
    assert (job.status, job.next_attempt_at) == ("pending", clock + timedelta(seconds=30))
    clock = job.next_attempt_at
    assert await service.work_one(tenant, transport=transport)
    assert calls == [APPLE, APPLE]


@pytest.mark.parametrize("stop", ["consent", "deadline", "hosted", "both"])
async def test_second_choice_rechecks_current_policy_and_bounds_attempts(summary_db, monkeypatch, stop):
    db, tenant = summary_db
    job = await prepare(db, monkeypatch)
    deadline, clock = job.expires_at, service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    calls = []

    async def send(request):
        nonlocal clock
        calls.append(request.url.host)
        if stop == "deadline":
            clock = deadline
        elif stop in ("consent", "hosted"):
            async with session_for_tenant(tenant) as other:
                if stop == "consent":
                    await other.execute(update(DataSharingSettings).values(ai_inference=False))
                else:
                    await other.execute(
                        update(AIProviderConfig)
                        .where(AIProviderConfig.provider == "openai_compatible")
                        .values(base_url="https://8.8.8.8/v1")
                    )
                await other.commit()
        refuse()

    transport = httpx.MockTransport(send)
    assert await service.work_one(tenant, transport=transport)
    await db.refresh(job)
    assert calls == ([APPLE, PRIVATE] if stop == "both" else [APPLE])
    assert job.expires_at == deadline
    if stop in ("deadline", "consent"):
        assert (job.status, job.reason) == ("dropped", "expired" if stop == "deadline" else "consent_missing")
    else:
        assert job.status == "pending" and job.next_attempt_at > clock
        assert not await service.work_one(tenant, transport=transport)
        if stop == "both":
            clock = job.next_attempt_at
            assert await service.work_one(tenant, transport=transport)
            await db.refresh(job)
            assert job.status == "failed" and job.attempts == len(calls) == 3
            # The terminal refusal also cools the second socket. A fresh
            # job can try Apple again but must skip the second service.
            await emit(db, snapshot(version="3"))
            await service.collect(db)
            assert await service.work_one(tenant, transport=transport)
            assert calls == [APPLE, PRIVATE, PRIVATE, APPLE]
