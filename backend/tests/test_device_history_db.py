# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""History source correlation, real ingestion, preferences and RLS on Postgres (#605)."""

import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select

from tests.test_device_observation_db import connection  # noqa: F401
from tests.test_inventory_summary_db import summary_db  # noqa: F401
from tests.test_tenant_switch_db import accounts, admin, second_tenant  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def ingest(db, connection, jamf):
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Device

    result = await run_enabled_collections(db, connection, trigger="sweep")
    assert result.ok
    return await db.scalar(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"]))


async def test_live_ingest_timeline_preferences_and_source_receipts(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import DeviceHistoryPreference as Pref
    from app.models.schema import EventOutbox
    from app.observations.history_capture import retain_summary

    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    timeline = (await admin.get(url)).json()
    assert len(timeline["items"]) == 1
    key = timeline["items"][0]["id"]
    detail = (await admin.get(url + "/point", params={"point": key})).json()
    assert len(detail["values"]) == 6 and detail["baseline"]
    assert next(v for v in detail["values"] if v["key"] == "applications.count")["value"] == len(jamf.real["applications"])
    await ingest(db, connection, jamf)
    assert await db.scalar(select(func.count()).select_from(Point).where(Point.device_id == device.id)) == 1
    point = await db.scalar(select(Point).where(Point.device_id == device.id))
    await retain_summary(db, point.source_id + 1000000, "completed", "Wrong source")
    await db.refresh(point)
    assert point.summary is None
    await retain_summary(db, point.source_id, "completed", "A source-correlated summary.", "apple_fm", model="system")
    await db.commit()
    await db.refresh(point)
    assert (point.summary_provider, point.summary_model) == ("apple_fm", "system")
    detail = (await admin.get(url + "/point", params={"point": key})).json()
    assert detail["summary"]["text"] == "A source-correlated summary."
    assert (detail["summary"]["provider"], detail["summary"]["model"]) == ("apple_fm", "system")
    # Durable even when its delivery/summary queues are gone.
    await db.execute(delete(EventOutbox).where(EventOutbox.id == point.source_id))
    await db.commit()
    assert (await admin.get(url + "/point", params={"point": key})).json()["summary"] == detail["summary"]
    try:
        saved = await admin.put(url + "/preferences", json={"point": key, "slots": ["security.firewallEnabled"]})
        assert saved.status_code == 200, saved.text
        assert len((await admin.get(url + "/point", params={"point": key})).json()["values"]) == 1
        assert (
            await admin.put(url + "/preferences", json={"point": key, "slots": ["security.firewallEnabled"] * 7})
        ).status_code == 422
        assert (await admin.put(url + "/preferences", json={"point": key, "slots": ["invented.field"]})).status_code == 422
    finally:
        await db.execute(delete(Pref))
        await db.commit()


async def test_only_an_inventory_receipt_awaiting_comparison_is_pending(summary_db):
    from app.api.device_history import summary_for
    from app.models.schema import DeviceHistoryPoint, EventOutbox, InventorySummarySettings
    from app.summaries import service
    from tests.test_inventory_summary import snapshot
    from tests.test_inventory_summary_db import emit

    db, _ = summary_db
    source = await emit(db, snapshot())
    old_source = await emit(db, snapshot(), age=3 * 3600)
    point = DeviceHistoryPoint(source_id=source, summary_status="unavailable")

    def old(source_id):
        return DeviceHistoryPoint(source_id=source_id, summary_status="unavailable")

    pending = await summary_for(db, point)
    assert (pending["status"], pending["reason"]) == ("pending", "awaiting_comparison")
    assert (await db.get(EventOutbox, source)).summary_collected_at is None
    assert (await summary_for(db, old(old_source)))["status"] == "unavailable"
    assert (await summary_for(db, old(None)))["status"] == "unavailable"
    assert (await summary_for(db, old(source + 100000)))["status"] == "unavailable"
    settings = await db.scalar(select(InventorySummarySettings))
    settings.enabled_at = service.now() - timedelta(days=12)
    await db.flush()
    outside = await emit(db, snapshot(), age=8 * 86400)
    assert (await summary_for(db, old(outside)))["status"] == "unavailable"
    await service.collect(db)
    assert (await summary_for(db, point))["status"] == "unavailable"  # Collected without a retained point.
    settings.enabled = False
    await db.flush()
    assert (await summary_for(db, point))["status"] == "disabled"


async def test_automatic_queue_explains_untried_jobs_and_retains_the_wait_at_expiry(summary_db, monkeypatch):
    from app.api.device_history import summary_for
    from app.models.schema import AIProviderConfig, DeviceHistoryPoint, InventorySummaryJob, InventorySummarySettings
    from app.observations.history_capture import summary_history_reason
    from app.summaries import dispatch, service
    from app.summaries.eligibility import eligible_targets
    from tests.test_inventory_summary import snapshot
    from tests.test_inventory_summary_db import emit

    db, tenant = summary_db
    settings = await db.scalar(select(InventorySummarySettings))
    settings.automatic = True
    await db.commit()
    await emit(db, snapshot())
    await service.collect(db)
    for version in ("2", "3"):
        await emit(db, snapshot(version=version))
        await service.collect(db)
    first, second = (await db.scalars(select(InventorySummaryJob).order_by(InventorySummaryJob.source_id))).all()
    point = DeviceHistoryPoint(source_id=second.source_id, summary_status="pending")
    assert (await summary_for(db, point))["reason"] == "queued_for_service"
    (target,) = await eligible_targets(db)
    await db.execute(delete(AIProviderConfig))
    await db.commit()
    clock = service.now()
    monkeypatch.setattr(service, "now", lambda: clock)
    assert not await service.work_one(tenant)  # No eligible route, so this pass stops at the first job.
    await db.refresh(first)
    await db.refresh(second)
    assert first.reason == dispatch.WAITING and second.reason is None
    waiting = await summary_for(db, point)
    assert (waiting["reason"], waiting["expiresAt"]) == (dispatch.WAITING, second.expires_at)
    assert not dispatch.queue_waited(InventorySummaryJob(tenant_id=uuid.uuid4()), clock)
    assert not dispatch.queue_waited(second, clock + timedelta(minutes=2))
    dispatch.record_answer(first, target)
    assert (await summary_for(db, point))["reason"] == "queued_for_service"
    clock = first.expires_at - timedelta(seconds=3)
    assert not await service.work_one(tenant)
    clock = second.expires_at + timedelta(seconds=1)
    assert await service.work_one(tenant)
    assert await service.work_one(tenant)
    await db.refresh(second)
    assert second.attempts == 0 and second.reason == "expired"
    assert summary_history_reason(second.reason, second.correlation) == "expired_waiting_for_service"


async def test_wait_reason_and_deadline_follow_only_the_corresponding_job(summary_db):
    from app.api.device_history import summary_for
    from app.models.schema import DeviceHistoryPoint, InventorySummaryJob

    db, _ = summary_db
    clock = datetime.now(UTC)
    point = DeviceHistoryPoint(source_id=101, summary_status="pending", summary_provider="automatic")
    job = InventorySummaryJob(
        source_id=101,
        expires_at=clock + timedelta(minutes=38),
        source_at=clock,
        provider="automatic",
        automatic=True,
        config_key="key",
        cache_key="key",
        evidence={},
        correlation={},
        status="pending",
        reason="waiting_for_service",
    )
    db.add(job)
    await db.flush()
    waiting = await summary_for(db, point)
    assert waiting["reason"] == "waiting_for_service" and waiting["expiresAt"] == job.expires_at
    assert waiting["model"] is None
    other = await summary_for(db, DeviceHistoryPoint(source_id=102, summary_status="pending"))
    assert other["expiresAt"] is None and other["reason"] is None
    # The worker leaves the last attempt's reason on the row while the retry runs.
    job.status, job.reason = "processing", "timeout"
    await db.flush()
    active = await summary_for(db, point)
    assert active["status"] == "processing" and active["reason"] is None
    point.summary_status, point.summary_reason = job.status, job.reason = "dropped", "expired"
    await db.flush()
    expired = await summary_for(db, point)
    assert expired["reason"] == "expired" and expired["expiresAt"] == job.expires_at
    await db.delete(job)
    await db.flush()
    assert (await summary_for(db, point))["reason"] == "expired"


async def test_every_queued_summary_names_the_paused_service_and_its_error(summary_db):
    from app.api.device_history import summary_for
    from app.models.schema import AIProviderConfig, DeviceHistoryPoint, InventorySummaryJob
    from app.summaries import dispatch
    from app.summaries.eligibility import eligible_targets

    db, _ = summary_db
    (target,) = await eligible_targets(db)
    clock = datetime.now(UTC)
    jobs = [
        InventorySummaryJob(
            source_id=source,
            expires_at=clock + timedelta(hours=1),
            source_at=clock,
            provider="automatic" if automatic else "apple_fm",
            automatic=automatic,
            config_key="key",
            cache_key=str(source),
            evidence={},
            correlation={},
            status="pending",
        )
        for source, automatic in ((201, True), (202, False))
    ]
    db.add_all(jobs)
    await db.flush()
    queued, manual = (DeviceHistoryPoint(source_id=job.source_id, summary_status="pending") for job in jobs)
    assert (await summary_for(db, queued))["reason"] == "queued_for_service"
    dispatch.record_fault(jobs[0], target, clock, "http_status")
    # No worker has looked at this job yet. It waits for the same service as the head of the queue.
    waiting = await summary_for(db, queued)
    assert (waiting["status"], waiting["reason"]) == ("pending", "waiting_for_paused_service")
    assert (waiting["provider"], waiting["cause"]) == ("apple_fm", "http_status")
    assert waiting["expiresAt"] == jobs[0].expires_at
    untouched = await summary_for(db, manual)
    assert (untouched["reason"], untouched["cause"]) == (None, None)
    # A retry that can only go back to another card is not waiting for this one.
    jobs[0].correlation = {"automaticRoute": "elsewhere", "automaticCard": "another card"}
    await db.flush()
    assert (await summary_for(db, queued))["cause"] is None
    jobs[0].correlation, jobs[0].reason = {}, "waiting_for_paused_service"
    # The administrator corrects the card. It must not be blamed for the rest of the pause.
    card = await db.scalar(select(AIProviderConfig))
    card.updated_at = clock + timedelta(seconds=10)
    await db.flush()
    corrected = await summary_for(db, queued)
    assert (corrected["reason"], corrected["cause"]) == ("waiting_for_service", None)
    dispatch.record_answer(jobs[0], target)


@pytest.mark.parametrize("waiting", [True, False], ids=["no-free-service", "never-picked-up"])
async def test_expiry_preserves_the_cause_and_counts_one_drop(summary_db, monkeypatch, caplog, waiting):
    from app.api.device_history import summary_for
    from app.models.schema import AIUsageWork, DeviceHistoryPoint, EventOutbox, InventorySummaryJob, InventorySummaryMetric
    from app.observations.history_capture import summary_history_reason
    from app.summaries import service
    from tests.test_inventory_summary import snapshot
    from tests.test_inventory_summary_db import emit

    db, tenant = summary_db
    source_id = await emit(db, snapshot())
    enqueued = (await db.get(EventOutbox, source_id)).created_at
    deadline = enqueued + service.TTL
    job = InventorySummaryJob(
        source_id=source_id,
        created_at=enqueued + timedelta(minutes=3),
        source_at=enqueued - timedelta(hours=2),
        expires_at=deadline,
        next_attempt_at=deadline,
        provider="automatic",
        automatic=True,
        config_key="key",
        cache_key="key",
        evidence={},
        correlation={"deviceMeta": {"connectionID": 1, "jamfProID": "1"}},
        status="pending",
        reason="waiting_for_service" if waiting else None,
    )
    db.add(job)
    await db.commit()
    clock = deadline + timedelta(seconds=5)
    monkeypatch.setattr(service, "now", lambda: clock)
    assert await service.work_one(tenant)
    assert not await service.work_one(tenant)
    await db.refresh(job)
    assert (job.status, job.reason, job.attempts) == ("dropped", "expired", 0)
    assert (await db.get(AIUsageWork, job.id)).outcome == "expired"
    metric = (await db.scalars(select(InventorySummaryMetric))).one()
    assert (metric.status, metric.reason, metric.count) == ("dropped", "expired", 1)
    assert len([r for r in caplog.records if getattr(r, "source_event_id", None) == source_id]) == 1
    expected = "expired_waiting_for_service" if waiting else "expired"
    saved_reason = summary_history_reason(job.reason, job.correlation)
    assert saved_reason == expected
    point = DeviceHistoryPoint(source_id=source_id, collected_at=enqueued, summary_status=job.status, summary_reason=saved_reason)
    assert (await summary_for(db, point))["expiresAt"] == deadline
    # Normal retention removes the job, leaving no live reason or deadline.
    clock += timedelta(days=9)
    await service.collect(db)
    assert await db.scalar(select(InventorySummaryJob.id)) is None
    retained = await summary_for(db, point)
    assert retained["reason"] == expected
    if waiting:
        assert retained["expiresAt"] == deadline
    else:
        assert retained["expiresAt"] is None


async def test_imported_service_expiry_survives_removing_the_job(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import InventorySummaryJob
    from app.observations.history_import import import_retained
    from app.summaries.service import TTL

    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    point = await db.scalar(select(Point).where(Point.device_id == device.id))
    source_id, deadline = point.source_id, point.collected_at + TTL
    job = InventorySummaryJob(
        source_id=source_id,
        source_at=point.observed_at,
        expires_at=deadline,
        provider="automatic",
        automatic=True,
        config_key="key",
        cache_key="key",
        evidence={},
        correlation={"expiredWaitingForPausedService": True, "pausedProvider": "openai_compatible"},
        status="dropped",
        reason="expired",
    )
    await db.delete(point)
    db.add(job)
    await db.commit()
    try:
        await import_retained(db)
        imported = await db.scalar(select(Point).where(Point.source_id == source_id))
        assert (imported.summary_reason, imported.summary_provider) == (
            "expired_waiting_for_paused_service",
            "openai_compatible",
        )
    finally:
        await db.delete(job)
        await db.commit()

    # Read in a new request after cleanup, with no queue row to consult.
    key = (await admin.get(url)).json()["items"][0]["id"]
    response = await admin.get(url + "/point", params={"point": key})
    assert response.status_code == 200, response.text
    reopened = response.json()["summary"]
    assert (reopened["status"], reopened["reason"]) == ("dropped", "expired_waiting_for_paused_service")
    assert reopened["provider"] == "openai_compatible"
    assert datetime.fromisoformat(reopened["expiresAt"]) == deadline


async def test_import_keeps_the_model_that_answered(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import InventorySummaryJob
    from app.observations.history_import import import_retained

    device = await ingest(db, connection, jamf)
    point = await db.scalar(select(Point).where(Point.device_id == device.id))
    source_id = point.source_id
    job = InventorySummaryJob(
        source_id=source_id,
        source_at=point.observed_at,
        expires_at=point.collected_at + timedelta(hours=1),
        provider="openai_compatible",
        requested_model="asked-for",
        reported_model="answered-with",
        config_key="key",
        cache_key="key",
        evidence={},
        correlation={},
        status="completed",
        summary="Chrome updated to version 2.",
    )
    await db.delete(point)
    db.add(job)
    await db.commit()
    try:
        await import_retained(db)
        imported = await db.scalar(select(Point).where(Point.source_id == source_id))
        assert (imported.summary_provider, imported.summary_model) == ("openai_compatible", "answered-with")
    finally:
        await db.delete(job)
        await db.commit()


async def test_twenty_slots_can_be_saved_but_twenty_one_are_refused(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPreference as Pref

    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    key = (await admin.get(url)).json()["items"][0]["id"]
    detail = (await admin.get(url + "/point", params={"point": key})).json()
    choices = [c["key"] for c in detail["choices"] if c["enabled"]]
    try:
        assert (await admin.put(url + "/preferences", json={"point": key, "slots": choices[:20]})).status_code == 200
        assert len((await admin.get(url + "/point", params={"point": key})).json()["values"]) == 20
        assert (await admin.put(url + "/preferences", json={"point": key, "slots": choices[:21]})).status_code == 422
    finally:
        await db.execute(delete(Pref))
        await db.commit()


async def test_group_slot_uses_each_points_coverage(admin, db, connection):
    from app.changes.derive import merge_policy_settings
    from app.mdm.service import ingest_computer
    from app.models.schema import ChangePolicy, Device, DeviceHistoryPoint, DeviceHistoryPreference, ObservationSpan
    from app.summaries.evidence import digest

    # Legacy spans have a NULL coverage flag. The differently covered empty lists share the same section digest.
    cases = [
        ({"groupMemberships": [{"groupId": "1", "smartGroup": False}]}, "present", False),
        ({}, "not_observed", None),
        ({"groupMemberships": None}, "not_observed", None),
        ({"groupMemberships": []}, "empty", None),
        ({"groupMemberships": []}, "not_observed", None),
        ({"groupMemberships": [{"groupId": "2"}, {"groupId": True, "smartGroup": True}]}, "not_observed", None),
        ({"groupMemberships": {}}, "not_observed", None),
        (None, "outside_aperture", None),
        ({"groupMemberships": [{"groupId": 1, "smartGroup": False}]}, "present", False),
        ({"groupMemberships": [{"groupId": "1", "smartGroup": False}, {"groupId": 1, "smartGroup": False}]}, "present", False),
        ({"groupMemberships": [{"groupId": "1", "smartGroup": False}, {"groupId": 1, "smartGroup": True}]}, "not_observed", None),
        ({"groupMemberships": [{"groupId": "1", "smartGroup": False}, {"smartGroup": True}]}, "present", False),
    ]
    start = datetime.now(UTC) - timedelta(days=len(cases))
    for day, (groups, _, _) in enumerate(cases):
        at = start + timedelta(days=day)
        raw = {"id": "17", "general": {"name": f"Mac {day}", "reportDate": at.isoformat()}, **(groups or {})}
        sections = ["general"] if groups is None else ["general", "group_memberships"]
        result = await ingest_computer(
            db, connection, raw, sections=sections, aperture_digest="+".join(sections), trigger="sweep"
        )
        if day in (0, 4):
            span = await db.get(ObservationSpan, result.span_id)
            span.group_memberships_complete = None
            await db.execute(delete(DeviceHistoryPoint).where(DeviceHistoryPoint.span_id == span.id))
        await db.commit()

    device_id = await db.scalar(select(Device.id).filter_by(mdm_connection_id=connection.id, external_id="17"))
    url = f"/api/devices/{device_id}/history"
    points = [p["id"] for p in reversed((await admin.get(url)).raise_for_status().json()["items"])]
    assert len(points) == len(cases)
    assert points[0].startswith("s:") and points[4].startswith("s:")

    async def detail(point):
        return (await admin.get(url + "/point", params={"point": point})).raise_for_status().json()

    account_id = (await admin.get("/api/auth/me")).raise_for_status().json()["id"]
    preference = select(DeviceHistoryPreference).filter_by(account_id=account_id)
    original = await db.scalar(preference)
    original_slots = original.slots if original else None
    prior_policy = await db.scalar(select(ChangePolicy))
    overrides = prior_policy.overrides if prior_policy else None
    policy = await merge_policy_settings(db, {"entries": {"group_membership.smartGroup": True}})
    await db.commit()
    try:
        choices = [c for c in (await detail(points[-1]))["choices"] if c.get("kind") == "group_membership"]
        assert [c["identity"] for c in choices] == [{"groupId": "1"}]
        canonical_key = choices[0]["key"]
        save_url = url + "/preferences"
        (await admin.put(save_url, json={"point": points[-1], "slots": [canonical_key]})).raise_for_status()
        # The original writer could save both representations. The first slot keeps its key and position.
        pref = (await db.scalars(preference.execution_options(populate_existing=True))).one()
        (string_slot,) = pref.slots
        slot = "entry:" + digest([connection.id, "group_membership", {"groupId": 1}, "smartGroup"])
        pref.slots = [{**string_slot, "key": slot, "identity": {"groupId": 1}}, string_slot]
        await db.commit()
        expected = [{"state": state, "value": value} for _, state, value in cases]
        for i, point in enumerate(points):
            body = await detail(point)
            (value,) = body["values"]
            assert value["key"] == slot
            assert {key: value[key] for key in ("state", "value")} == expected[i]
            assert value["before"] == (expected[i - 1] if i else None)
            (sample,) = [c for c in body["choices"] if c.get("kind") == "group_membership" and c["identity"] == {"groupId": "1"}]
            assert sample["key"] == slot and sample["sample"] == expected[i]
            previous = (await admin.get(url + "/previous", params={"point": point, "slot": slot})).raise_for_status().json()
            prior = next((j for j in reversed(range(i)) if expected[j] != expected[i]), None)
            if prior is None:
                assert previous["previous"] is None
            else:
                assert {k: previous["previous"][k] for k in ("id", "state", "value")} == {"id": points[prior], **expected[prior]}
        stale = {"point": points[-1], "slots": [slot, canonical_key]}
        assert (await admin.put(save_url, json=stale)).status_code == 422
        saved = (await admin.put(save_url, json={**stale, "slots": [canonical_key]})).raise_for_status().json()
        assert saved["slots"] == [slot]
        assert (await detail(points[-1]))["values"][0]["key"] == slot
    finally:
        if original_slots is None:
            await db.execute(delete(DeviceHistoryPreference).filter_by(account_id=account_id))
        else:
            await db.refresh(original)
            original.slots = original_slots
        if overrides is None:
            await db.delete(policy)
        else:
            policy.overrides = overrides
        await db.commit()


async def test_legacy_states_and_pagination_do_not_invent_assessments(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import ObservationSpan as Span

    device = await ingest(db, connection, jamf)
    await db.execute(delete(Point).where(Point.device_id == device.id))
    span = await db.scalar(select(Span).where(Span.mdm_connection_id == connection.id, Span.subject_id == device.external_id))
    for i in range(13):
        db.add(
            Span(
                mdm_connection_id=connection.id,
                subject_kind="computer",
                subject_id=device.external_id,
                contract_version=span.contract_version,
                aperture_digest=span.aperture_digest,
                head_digest=span.head_digest,
                section_digests=span.section_digests,
                first_observed_at=span.first_observed_at - timedelta(days=i + 1),
                last_observed_at=span.last_observed_at - timedelta(days=i + 1),
                first_collected_at=span.first_collected_at - timedelta(days=i + 1),
                last_collected_at=span.last_collected_at - timedelta(days=i + 1),
                last_trigger="sweep",
                is_current=False,
            )
        )
    await db.commit()
    url = f"/api/devices/{device.id}/history"
    first = (await admin.get(url)).json()
    second = (await admin.get(url, params={"page": 2})).json()
    assert len(first["items"]) == 12 and first["hasMore"]
    assert len(second["items"]) == 2 and not second["hasMore"]
    point = (await admin.get(url + "/point", params={"point": first["items"][0]["id"]})).json()
    assert point["assessment"] is None and not point["baseline"]
    assert next(v for v in point["values"] if v["key"] == "findings.total")["state"] == "not_recorded"


async def test_previous_different_value_walks_back_past_equal_states_and_pages(admin, db, connection, jamf, monkeypatch):
    """#617: from the selected state, never Latest; equal states skipped; missing evidence is its own state."""
    from app.api import device_history
    from app.models.schema import Device, ObservationSection
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import ObservationSpan as Span

    device = await ingest(db, connection, jamf)
    real = await db.scalar(select(Span).where(Span.mdm_connection_id == connection.id, Span.subject_id == device.external_id))
    copied = {c.key: getattr(real, c.key) for c in Span.__table__.c if c.key not in ("id", "section_digests", "is_current")}
    spans, tag = {}, uuid.uuid4().hex
    for on in (True, False):  # FileVault from its own section content, so the lookup reads sections, not only points.
        digest = f"v0:617-{on}-{tag}"
        spans[on] = Span(**copied, section_digests={**real.section_digests, "disk_encryption": digest}, is_current=False)
        db.add_all([ObservationSection(digest=digest, section="disk_encryption", body={"fileVault2Enabled": on}), spans[on]])
    await db.flush()
    keys = []  # Newest first, all older than the ingested state: 13 equal states, then a change across the page edge.
    for age, (on, total) in enumerate([(True, 7)] * 13 + [(False, 4), (False, None), (True, 4)], 1):
        at = real.first_observed_at - timedelta(days=age)
        point = Point(device_id=device.id, span_id=spans[on].id, observed_at=at, collected_at=at + timedelta(hours=1))
        point.assessment = {} if total is None else {"total": total}  # {}: no assessment was retained at this point
        db.add(point)
        await db.flush()
        keys.append(f"p:{point.id}")
    await db.commit()
    url = f"/api/devices/{device.id}/history"

    async def previous(point, slot="disk_encryption.fileVault2Enabled"):
        response = await admin.get(url + "/previous", params={"point": point, "slot": slot})
        return response.json() if response.status_code == 200 else response.status_code

    found = (await previous(keys[0]))["previous"]  # Past the first page of twelve, by its observed clock.
    assert (found["id"], found["value"], found["page"]) == (keys[13], False, 2)
    page = (await admin.get(url, params={"page": 2})).json()["items"]
    assert next(p for p in page if p["id"] == keys[13])["observedAt"] == found["observedAt"] != found["collectedAt"]
    assert [(await previous(k, "findings.total"))["previous"]["value"] for k in (keys[0], keys[14])] == [4, 4]
    assert (await previous(keys[13]))["previous"]["id"] == keys[15]
    missing = (await previous(keys[13], "findings.total"))["previous"]
    assert (missing["id"], missing["state"], missing["value"]) == (keys[14], "not_recorded", None)
    assert await previous(keys[15]) == {"previous": None, "searched": 0, "complete": True}
    monkeypatch.setattr(device_history, "SCAN", 5)
    assert await previous(keys[0]) == {"previous": None, "searched": 5, "complete": False}
    # Another device's observation, and a value no state records, answer as absent ones do.
    other = select(Device.id).where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.synthetic["id"])
    foreign = f"p:{await db.scalar(select(Point.id).where(Point.device_id == other.scalar_subquery()))}"
    assert [await previous(foreign), await previous(keys[0], "invented.value")] == [404, 404]


async def test_same_user_has_separate_tenant_layout_and_foreign_points_are_404(admin, db, connection, jamf, second_tenant):
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import DeviceHistoryPreference as Pref

    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    point = (await admin.get(url)).json()["items"][0]["id"]
    assert (
        await admin.put(url + "/preferences", json={"point": point, "slots": ["security.firewallEnabled"]})
    ).status_code == 200
    try:
        response = await admin.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})
        assert response.status_code == 200
        admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
        assert (await admin.get(url)).status_code == 404
        assert (await admin.get(url + "/point", params={"point": point})).status_code == 404
        assert (await admin.get(url + "/previous", params={"point": point, "slot": "applications.count"})).status_code == 404
        account_id = response.json()["id"]
        async with session_for_tenant(second_tenant) as other:
            assert await other.scalar(select(Point).where(Point.device_id == device.id)) is None
            assert await other.get(Pref, (second_tenant, account_id)) is None
            # The same account can save a different preference in its acting tenant.
            other.add(Pref(account_id=account_id, slots=[]))
            await other.commit()
        await admin.post("/api/auth/switch-tenant", json={"tenantId": str(OPERATIONAL_TENANT_ID)})
        admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
        body = (await admin.get(url + "/point", params={"point": point})).json()
        assert [v["key"] for v in body["values"]] == ["security.firewallEnabled"]
    finally:
        async with session_for_tenant(second_tenant) as other:
            await other.execute(delete(Pref))
            await other.commit()
        await db.execute(delete(Pref))
        await db.commit()


async def test_retained_import_is_idempotent_and_uses_stored_counts(admin, db, connection, jamf):
    from app.models.schema import DeviceHistoryPoint as Point
    from app.models.schema import EventOutbox
    from app.observations.history_import import import_retained

    device = await ingest(db, connection, jamf)
    point = await db.scalar(select(Point).where(Point.device_id == device.id))
    original = point.assessment
    source_id = point.source_id
    await db.execute(delete(Point).where(Point.device_id == device.id))
    await db.commit()
    await import_retained(db)
    imported = await db.scalar(select(Point).where(Point.source_id == source_id))
    assert imported and imported.assessment == {k: v for k, v in original.items() if k != "lastCheckIn"}
    assert "lastCheckIn" not in imported.assessment, "The event did not retain this clock; never backfill today's value."
    before = await db.scalar(select(func.count()).select_from(Point))
    await import_retained(db)
    assert await db.scalar(select(func.count()).select_from(Point)) == before
    # A receipt without a device inventory clock cannot manufacture a historical point.
    event = await db.get(EventOutbox, source_id)
    event.payload = {**event.payload, "deviceMeta": {**event.payload["deviceMeta"], "lastReportDate": None}}
    await db.execute(delete(Point).where(Point.device_id == device.id))
    await db.commit()
    await import_retained(db)
    assert await db.scalar(select(Point).where(Point.source_id == source_id)) is None


async def test_two_users_in_one_tenant_do_not_share_layouts(admin, db, connection, jamf):
    from app.core.bootstrap import create_account
    from app.models.schema import Account, LoginAttempt
    from app.models.schema import DeviceHistoryPreference as Pref
    from tests.test_tenant_switch_db import _signed_in

    credentials = ("history-reader@example.com", "history-reader-password")
    if not await db.scalar(select(Account).where(Account.email == credentials[0])):
        await create_account(db, email=credentials[0], display_name="History reader", password=credentials[1], roles=("viewer",))
    await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == credentials[0]))
    await db.commit()
    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    point = (await admin.get(url)).json()["items"][0]["id"]
    assert (await admin.put(url + "/preferences", json={"point": point, "slots": []})).status_code == 200
    reader = await _signed_in(credentials)
    try:
        body = (await reader.get(url + "/point", params={"point": point})).json()
        assert len(body["values"]) == 6
        assert (await reader.put(url + "/preferences", json={"point": point, "slots": ["applications.count"]})).status_code == 200
        assert (await admin.get(url + "/point", params={"point": point})).json()["values"] == []
    finally:
        await reader.aclose()
        await db.execute(delete(Pref))
        await db.commit()


@asynccontextmanager
async def _loop_watch():
    """Every other request the process serves, stood in for by a coroutine that wants to run every
    10 ms. `stall["longest"]` is the longest it was kept waiting, in seconds."""
    stall = {"longest": 0.0}

    async def tick():
        last = time.perf_counter()
        while True:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            stall["longest"], last = max(stall["longest"], now - last), now

    ticker = asyncio.create_task(tick())
    await asyncio.sleep(0.05)
    try:
        yield stall
        await asyncio.sleep(0.05)
    finally:
        ticker.cancel()


async def test_a_mac_with_thousands_of_applications_opens_with_the_loop_free_and_a_bounded_list(admin, db, connection, jamf):
    """Opening the device page reads the newest history point. For a Mac with 2,000 applications
    (8,000 choices) the read leaves the event loop free, lists at most 1,000 choices and counts
    the rest; a search reaches an application past the bound, and that value can be saved."""
    from app.models.schema import DeviceHistoryPreference as Pref

    one = jamf.real["applications"][0]
    jamf.real["applications"] = [
        {**one, "name": f"Bulk {n:04d}.app", "path": f"/Applications/Bulk {n:04d}.app", "bundleId": f"com.example.bulk{n:04d}"}
        for n in range(2000)
    ]
    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/history"
    point = (await admin.get(url)).json()["items"][0]["id"]
    async with _loop_watch() as stall:
        opened = await admin.get(url + "/point", params={"point": point})
    assert opened.status_code == 200, opened.text
    detail = opened.json()
    assert stall["longest"] < 0.5, f"one read of a 2,000-application Mac held the event loop {stall['longest']:.2f}s"
    assert len(detail["choices"]) == 1000 < detail["choicesTotal"]  # The bound the page and the docs state.
    assert {"applications", "extension_attributes"} <= {c["section"] for c in detail["choices"] if c.get("kind")}
    assert all("sample" in c for c in detail["choices"])
    listed = {c["name"] for c in detail["choices"] if c.get("kind") == "application"}
    beyond = next(f"Bulk {n:04d}.app" for n in range(2000) if f"Bulk {n:04d}.app" not in listed)
    searched = (await admin.get(url + "/point", params={"point": point, "q": beyond.upper()})).json()
    assert searched["choicesTotal"] == len(searched["choices"]) == 4  # Its four fields, and nothing else.
    version = next(c for c in searched["choices"] if c["field"] == "version")
    assert version["sample"] == {"state": "present", "value": one["version"]}
    try:
        saved = await admin.put(url + "/preferences", json={"point": point, "slots": [version["key"]]})
        assert saved.status_code == 200, saved.text
        (value,) = (await admin.get(url + "/point", params={"point": point})).json()["values"]
        assert [value[k] for k in ("key", "name", "state", "value")] == [version["key"], beyond, "present", one["version"]]
    finally:
        await db.execute(delete(Pref))
        await db.commit()
