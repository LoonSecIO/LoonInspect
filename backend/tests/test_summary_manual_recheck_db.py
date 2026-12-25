"""A manual choice is asked again after a summary has waited for its turn, before anything is sent."""

import asyncio
import os
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.ai import adapters, host_detect
from app.core.database import session_for_tenant
from app.models.schema import (
    AIProviderConfig,
    AIUsageAttempt,
    DataSharingSettings,
    EventOutbox,
    FeatureFlag,
    InventorySummaryJob,
    InventorySummarySettings,
)
from app.summaries import service
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit
from tests.test_inventory_summary_db import summary_db as summary_db

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]

HOSTED, APPLE = "openai_compatible", "apple_fm"
# Reserved for documentation (RFC 5737), and only ever given to a mock transport.
ADDRESS = "https://203.0.113.10/v1"
CHANGES = {
    "consent withdrawn": "consent_missing",
    "AI features off": "disabled",
    "summaries off": "disabled",
    "Automatic chosen": "configuration_changed",
    "preference edited": "configuration_changed",
    "card replaced": "configuration_changed",
    "card removed": "configuration_changed",
}


class Service:
    """The far end: a chat server that also lists the model it has loaded, as Ollama does."""

    def __init__(self):
        self.paths = []

    async def __call__(self, request):
        self.paths.append(request.url.path)
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "local", "digest": "a"}]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome changed version."}}]})


async def queued(db, monkeypatch, *, provider=HOSTED, loaded_model=False, devices=("1",)):
    """One changed Mac per device, waiting for the worker under a manual choice."""
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    if provider == HOSTED:
        policy = {"preferences": ["local"], "fallback": None} if loaded_model else None
        db.add(
            AIProviderConfig(
                provider=HOSTED, base_url=ADDRESS, host_reach="custom", model="m", api_key_encrypted="k", ollama_policy=policy
            )
        )
    await db.execute(update(InventorySummarySettings).values(provider=provider, interval_seconds=0))
    await db.commit()
    for version in ("1", "2"):
        for device in devices:
            await emit(db, snapshot(version=version), device=device)
        await service.collect(db)


async def change(tenant, what, provider=HOSTED):
    """What an administrator saves in Settings, in a session of its own."""
    card = AIProviderConfig.provider == provider
    statement = {
        "consent withdrawn": update(DataSharingSettings).values(ai_inference=False),
        "AI features off": update(FeatureFlag).where(FeatureFlag.key == "ai_features").values(enabled=False),
        "summaries off": update(InventorySummarySettings).values(enabled=False),
        "Automatic chosen": update(InventorySummarySettings).values(automatic=True),
        "preference edited": update(InventorySummarySettings).values(preprompt="Lead with security changes."),
        "card replaced": update(AIProviderConfig).where(card).values(model="another", updated_at=service.now()),
        "card removed": delete(AIProviderConfig).where(card),
    }[what]
    async with session_for_tenant(tenant) as admin:
        await admin.execute(statement)
        await admin.commit()


async def work_behind_other_calls(monkeypatch, tenant, far_end, while_waiting):
    """One worker pass that finds both model slots taken, `while_waiting` once it queues, then the slots freed."""
    slots, waiting = adapters._wire_slots(), asyncio.Event()
    acquire, quiet = slots.acquire, slots.quiet.wait

    # A call that waits behind people's calls asks for quiet first, and any other for a slot.
    async def observed_quiet():
        waiting.set()
        return await quiet()

    async def observed_acquire():
        waiting.set()
        return await acquire()

    async with asyncio.timeout(20), asyncio.TaskGroup() as tasks, slots, slots:
        monkeypatch.setattr(slots.quiet, "wait", observed_quiet)
        monkeypatch.setattr(slots, "acquire", observed_acquire)
        tasks.create_task(service.work_one(tenant, transport=httpx.MockTransport(far_end)))
        await waiting.wait()
        await while_waiting()
        assert far_end.paths == []


async def ended(db):
    await db.rollback()
    jobs = await db.scalars(select(InventorySummaryJob).order_by(InventorySummaryJob.source_id))
    return [(job.status, job.reason) for job in jobs]


async def published(db):
    return len((await db.scalars(select(EventOutbox.id).where(EventOutbox.event_type == service.EVENT))).all())


@pytest.mark.parametrize("what", CHANGES)
@pytest.mark.parametrize("provider", [HOSTED, APPLE])
async def test_nothing_is_sent_once_the_choice_changed_while_the_summary_waited(summary_db, monkeypatch, provider, what):
    db, tenant = summary_db
    await queued(db, monkeypatch, provider=provider)
    far_end = Service()
    await work_behind_other_calls(monkeypatch, tenant, far_end, lambda: change(tenant, what, provider))
    assert far_end.paths == []
    assert await ended(db) == [("dropped", CHANGES[what])]
    # AI Activity says the call was stopped before it left.
    (attempt,) = (await db.scalars(select(AIUsageAttempt))).all()
    assert (attempt.outcome, attempt.dispatched_at) == ("interrupted", None)


@pytest.mark.parametrize(("provider", "loaded_model"), [(HOSTED, False), (HOSTED, True), (APPLE, False)])
async def test_a_summary_that_waited_under_an_unchanged_choice_is_sent_once(summary_db, monkeypatch, provider, loaded_model):
    db, tenant = summary_db
    await queued(db, monkeypatch, provider=provider, loaded_model=loaded_model)
    far_end = Service()
    await work_behind_other_calls(monkeypatch, tenant, far_end, lambda: asyncio.sleep(0))
    assert far_end.paths == [*(["/api/ps", "/api/show"] if loaded_model else []), "/v1/chat/completions"]
    assert await ended(db) == [("completed", None)] and await published(db) == 1


@pytest.mark.parametrize("what", CHANGES)
async def test_ollama_is_not_asked_for_its_models_once_the_choice_changed(summary_db, monkeypatch, what):
    db, tenant = summary_db
    await queued(db, monkeypatch, loaded_model=True)
    far_end = Service()
    await work_behind_other_calls(monkeypatch, tenant, far_end, lambda: change(tenant, what))
    assert far_end.paths == []
    assert await ended(db) == [("dropped", CHANGES[what])]


async def test_a_loaded_model_card_without_consent_names_the_consent_and_not_the_endpoint(summary_db, monkeypatch):
    db, tenant = summary_db
    await queued(db, monkeypatch, loaded_model=True)
    await change(tenant, "consent withdrawn")
    far_end = Service()
    assert await service.work_one(tenant, transport=httpx.MockTransport(far_end))
    assert far_end.paths == []
    assert await ended(db) == [("dropped", "consent_missing")]


async def test_a_manual_card_finds_its_loaded_model_while_people_keep_the_slots_busy(summary_db, monkeypatch):
    """Discovery keeps its place in the queue. Behind every person's call it would outwait its five seconds, and
    a card with no fallback model fails the summary for good."""
    db, tenant = summary_db
    await queued(db, monkeypatch, loaded_model=True)
    far_end, slots = Service(), adapters._wire_slots()
    async with asyncio.timeout(20), asyncio.TaskGroup() as tasks:
        working = asyncio.Event()

        async def person():
            while "/api/show" not in far_end.paths and not worker.done():
                async with slots:
                    working.set()
                    await asyncio.sleep(0.01)

        async def work():
            await working.wait()
            await service.work_one(tenant, transport=httpx.MockTransport(far_end))

        worker = tasks.create_task(work())
        for _ in range(5):
            tasks.create_task(person())
    assert await ended(db) == [("completed", None)]


@pytest.mark.parametrize("provider", [HOSTED, APPLE])
async def test_a_mac_that_slept_past_the_deadline_sends_nothing_when_it_wakes(summary_db, monkeypatch, provider):
    """The call's own time limit stands still while a Mac sleeps. The deadline is on the wall clock."""
    db, tenant = summary_db
    await queued(db, monkeypatch, provider=provider)
    clock = service.now

    async def sleep():
        monkeypatch.setattr(service, "now", lambda: clock() + timedelta(hours=2))

    far_end = Service()
    await work_behind_other_calls(monkeypatch, tenant, far_end, sleep)
    assert far_end.paths == []
    assert await ended(db) == [("dropped", "expired")]


@pytest.mark.parametrize("consent", [True, False], ids=["consent stands", "consent withdrawn"])
@pytest.mark.parametrize("where", ["intake", "worker", "after discovery"])
async def test_a_stored_answer_is_published_again_only_while_consent_stands(summary_db, monkeypatch, where, consent):
    db, tenant = summary_db
    devices = ("1",) if where == "intake" else ("1", "2")
    await queued(db, monkeypatch, loaded_model=where == "after discovery", devices=devices)
    if where == "intake":
        await emit(db, snapshot(version="1"), device="2")
        await service.collect(db)
    far_end = Service()
    assert await service.work_one(tenant, transport=httpx.MockTransport(far_end))

    async def respond(request):
        if where == "after discovery" and not consent and request.url.path == "/api/show":
            await change(tenant, "consent withdrawn")
        return await far_end(request)

    if where != "after discovery" and not consent:
        await change(tenant, "consent withdrawn")
    if where == "intake":
        await emit(db, snapshot(version="2"), device="2")
        await service.collect(db)
    while await service.work_one(tenant, transport=httpx.MockTransport(respond)):
        pass
    assert far_end.paths.count("/v1/chat/completions") == 1
    assert await ended(db) == [("completed", None), ("cached", None) if consent else ("dropped", "consent_missing")]
    assert await published(db) == (2 if consent else 1)


async def test_consent_withdrawn_part_way_through_an_intake_pass_stops_the_rest_of_it(summary_db, monkeypatch):
    db, tenant = summary_db
    await queued(db, monkeypatch)
    far_end, use_cache = Service(), service.use_cache
    assert await service.work_one(tenant, transport=httpx.MockTransport(far_end))

    async def withdrawn_after_the_first(*args, **kwargs):
        await use_cache(*args, **kwargs)
        await change(tenant, "consent withdrawn")

    monkeypatch.setattr(service, "use_cache", withdrawn_after_the_first)
    for version in ("1", "2"):
        for device in ("2", "3"):
            await emit(db, snapshot(version=version), device=device)
        await service.collect(db)
    assert await ended(db) == [("completed", None), ("cached", None), ("pending", None)]
    assert await published(db) == 2
