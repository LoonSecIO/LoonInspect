"""Automatic reservations, waiting and actual service attribution in Postgres (#1236)."""

import os
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.ai.providers import Provider
from app.core.ai_usage import queue_event
from app.models.schema import AIUsageWork as Work
from app.models.schema import InventorySummaryJob as Job
from app.summaries import dispatch
from app.summaries.service import now
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit
from tests.test_inventory_summary_db import summary_db as summary_db
from tests.test_summary_dispatch import target

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_available_services_change_as_leases_and_retry_timers_expire(summary_db):
    db, _ = summary_db
    clock = now()
    first, second = target(), target(Provider.apple_fm, "127.0.0.1")
    routes = [first, second]
    jobs = []
    for source in (await emit(db, snapshot(), device="1"), await emit(db, snapshot(), device="2")):
        job = Job(
            id=uuid.uuid4(),
            source_id=source,
            created_at=clock,
            expires_at=clock + timedelta(seconds=45),
            source_at=clock,
            provider="automatic",
            config_key="fixture",
            cache_key=str(source),
            status="pending",
            next_attempt_at=clock,
            correlation={},
            evidence={},
        )
        db.add(job)
        jobs.append(job)
    await db.flush()
    held, waiting = jobs
    assert await dispatch.choose_target(db, held, routes, clock) is first
    dispatch.pin_target(held, first)
    held.status = "processing"
    held.next_attempt_at = clock + timedelta(minutes=2)
    await db.commit()
    assert await dispatch.choose_target(db, waiting, routes, clock) is second
    held.status = "pending"
    held.reason = "unreachable"
    held.next_attempt_at = clock + timedelta(seconds=30)
    await db.commit()
    assert await dispatch.choose_target(db, waiting, routes, clock) is second
    assert await dispatch.choose_target(db, waiting, [first], clock) is None
    await dispatch.defer_job(db, waiting, clock)
    await dispatch.defer_job(db, waiting, clock + timedelta(seconds=43))
    assert waiting.attempts == 0 and waiting.reason == dispatch.WAITING
    assert waiting.next_attempt_at == waiting.expires_at == clock + timedelta(seconds=45)
    assert await dispatch.choose_target(db, waiting, routes, clock + timedelta(seconds=30)) is first


async def test_receipt_names_the_service_at_first_dispatch_even_after_a_card_edit(summary_db):
    db, _ = summary_db
    clock, work_id = now(), uuid.uuid4()
    await queue_event(db, "automatic", "received", clock, work_id=work_id)
    config = target().config
    config.service_label = "Original"
    await queue_event(db, "openai_compatible", "started", clock, work_id=work_id, config=config)
    config.service_label = "Edited"
    await queue_event(db, "openai_compatible", "retry", clock, work_id=work_id, config=config)
    await db.commit()
    work = await db.scalar(select(Work).where(Work.id == work_id))
    assert (work.provider, work.service_label) == ("openai_compatible", "Original")
