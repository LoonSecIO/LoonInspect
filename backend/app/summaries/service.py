"""Consume committed inventory snapshots and deliver independently timed summaries (#594)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.ai.adapters import LISTENER_UNVERIFIED, AdapterError, CompletionRequest, complete
from app.ai.providers import HostReach, Provider, apple_model_refused
from app.api.ai import judged_endpoint
from app.changes.derive import load_policy
from app.core import apple_requirements
from app.core.ai import AIFeaturesDisabled, AIRefused, ai_features_enabled, require_ai
from app.core.ai_configs import get_config, list_configs, saved_config
from app.core.ai_usage import accepted, interrupt_attempts, prune, queue_event, recorder
from app.core.auth import as_utc
from app.core.database import session_for_tenant
from app.core.ollama import hold_memory_limit, is_ollama, select_model, sibling_key, unload_finished
from app.core.outbound_errors import is_connection_refused
from app.core.outbox import enqueue_event
from app.core.tenant_jobs import operational_tenant_ids, tenant_job
from app.core.uuid7 import uuid7
from app.core.wire import ENVELOPE
from app.core.wire_vocabulary import INVENTORY_SUMMARY_EVENT_TYPE, device_id_of
from app.models.schema import DataSharingSettings, EventOutbox, FeatureFlag
from app.models.schema import InventorySummaryJob as Job
from app.models.schema import InventorySummaryMetric as Metric
from app.models.schema import InventorySummarySettings as Settings
from app.models.schema import InventorySummaryState as State
from app.observations.history_capture import retain_summary
from app.summaries import dispatch
from app.summaries.diagnostics import REASONS, safe_exception
from app.summaries.eligibility import eligible_targets, name_is_down
from app.summaries.evidence import (
    EXTENSION_ATTRIBUTES,
    PROMPT_VERSION,
    SYSTEM,
    InvalidSummary,
    checked_reply,
    compact,
    compare,
    digest,
    prompt,
)
from app.summaries.provenance import destination_id
from app.summaries.reuse import automatic_key, reusable

logger = logging.getLogger(__name__)
EVENT = INVENTORY_SUMMARY_EVENT_TYPE
TTL = timedelta(hours=1)
MAX_PENDING = 1000
TERMINAL = ("completed", "cached", "no_updates", "baseline", "incomplete", "dropped", "failed")


def now():
    return datetime.now(UTC)


def config_key(settings, config):
    return digest([settings.provider, settings.preprompt, str(config.updated_at) if config else None, PROMPT_VERSION])


def bucket(moment):
    return as_utc(moment).replace(second=0, microsecond=0)


async def count_outcome(db, provider, status, *, reason=None, at=None):
    statement = insert(Metric).values(
        provider=provider, bucket_at=bucket(at or now()), status=status, reason=reason or "none", count=1
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "provider", "bucket_at", "status", "reason"],
            set_={"count": Metric.count + 1},
        )
    )


def log_drop(source_id, reason, **extra):
    logger.warning(
        "inventory summary not produced; " + REASONS[reason], extra={"source_event_id": source_id, "reason": reason, **extra}
    )


async def finish(db, job, status, summary=None, reason=None, *, config=None):
    """Persist outcome; emit only successful briefings of meaningful changes."""
    job.status, job.summary, job.reason, job.finished_at = status, summary, reason, now()
    meta = job.correlation["deviceMeta"]
    state = await db.get(State, (job.tenant_id, digest([meta["connectionID"], device_id_of(meta)])))
    if state and state.source_id == job.source_id:
        state.summary_status, state.short_summary = status, summary
    model = (job.reported_model or job.requested_model) if status in ("completed", "cached") else None
    await retain_summary(db, job.source_id, status, summary, job.provider, reason, model=model, correlation=job.correlation)
    await queue_event(
        db,
        job.provider,
        reason if reason == "expired" else status,
        job.finished_at,
        work_id=job.id,
        config=config,
        arrived_at=job.created_at,
        deadline_at=job.expires_at,
        requested=job.requested_model or "",
        reason=reason,
    )
    await count_outcome(db, "automatic" if job.automatic else job.provider, status, reason=reason, at=job.created_at)
    if status in ("dropped", "failed"):
        log_drop(job.source_id, reason, summary_id=str(job.id), age_seconds=(now() - as_utc(job.created_at)).total_seconds())
    if status in ("completed", "cached") and job.evidence["kind"] == "changed":
        body = {
            "event": EVENT,
            "summaryID": str(job.id),
            "sourceEventID": job.source_id,
            "occurredAt": job.source_at.isoformat(),
            "sourceEnqueuedAt": job.correlation["sourceEnqueuedAt"],
            "generatedAt": job.finished_at.isoformat(),
            "queuedAt": job.created_at.isoformat(),
            "expiresAt": job.expires_at.isoformat(),
            "deviceMeta": job.correlation["deviceMeta"],
            "summaryStatus": status,
            "summaryProvider": job.provider,
            **({"requestedModel": job.requested_model} if job.requested_model else {}),
            **({"reportedModel": job.reported_model} if job.reported_model else {}),
            "promptVersion": PROMPT_VERSION,
            "shortSummary": summary,
            "evidence": job.evidence,
            "advisory": True,
            "corpusAsOf": job.correlation.get("corpusAsOf", []),
            "evidenceScope": [
                "applications",
                "os_version_build",
                "disk_encryption",
                "selected_security_fields",
                "extension_attributes",
            ],
            ENVELOPE: {**job.correlation.get(ENVELOPE, {}), "time": job.source_at.timestamp()},
        }

        # Optional values are absent, recursively, under the frozen wire convention.
        def present(value):
            if isinstance(value, dict):
                return {k: present(v) for k, v in value.items() if v is not None}
            if isinstance(value, list):
                return [present(v) for v in value]
            return value

        await enqueue_event(db, EVENT, present(body))
    await db.commit()


async def cached_job(db, key):
    """A manual job's stored answer, while inference consent stands. An earlier completion is no permission
    to publish it again, so without consent the job goes on to the gate, which drops it as `consent_missing`."""
    if not await db.scalar(select(DataSharingSettings.ai_inference)):
        return None
    return await db.scalar(
        select(Job).where(Job.cache_key == key, Job.status == "completed").order_by(Job.finished_at.desc()).limit(1)
    )


async def use_cache(db, job, cached, *, config=None):
    job.provider = cached.provider
    job.destination_id = cached.destination_id
    job.requested_model = cached.requested_model
    job.reported_model = cached.reported_model
    await finish(db, job, "cached", cached.summary, config=config)


def awaiting_intake(settings):
    """Inventory receipts the worker will compare, also shown as pending in device history."""
    return and_(
        EventOutbox.event_type == "device.inventory",
        EventOutbox.created_at >= settings.enabled_at,
        EventOutbox.created_at >= now() - timedelta(days=7),
        EventOutbox.summary_collected_at.is_(None),
    )


async def collect(db):
    await prune(db, now().date())
    settings = await db.scalar(select(Settings).with_for_update(skip_locked=True))
    if not settings:
        await db.commit()
        return
    # retention-clock: summary-jobs — receipts/cache expire even while AI is disabled.
    await db.execute(delete(Job).where(Job.created_at < now() - timedelta(days=8), Job.status.in_(TERMINAL)))
    # retention-clock: summary-metrics — minute counters cover the 24-hour dashboard.
    await db.execute(delete(Metric).where(Metric.bucket_at < now() - timedelta(hours=25)))
    if not settings.enabled or not await ai_features_enabled(db):
        await db.commit()
        return
    # The Change Log policy gates which extension attributes are evidence (#644): a muted
    # definition, or one the current level would not log, never reaches the facts. Read once
    # per pass, so the gate costs one query for five hundred snapshots.
    policy = await load_policy(db)
    # A per-event receipt marker survives out-of-order transaction commits. An integer
    # high-water mark would silently skip a lower ID committed after a higher one.
    events = (
        await db.scalars(
            select(EventOutbox).where(awaiting_intake(settings)).order_by(EventOutbox.created_at, EventOutbox.id).limit(500)
        )
    ).all()
    for event in events:
        await db.refresh(event, with_for_update=True)
        if event.summary_collected_at is not None:
            continue
        clock = now()
        event.summary_collected_at = clock
        mode = "automatic" if settings.automatic else settings.provider
        intake_reason = None
        state = None
        payload = event.payload
        meta = payload.get("deviceMeta") or {}
        try:
            if not meta.get("connectionID") or not device_id_of(meta):
                raise ValueError("identity")
            source_at = datetime.fromisoformat(payload["occurredAt"].replace("Z", "+00:00"))
            if source_at.tzinfo is None:
                raise ValueError("timezone")
            current = compact(payload, extension_attributes=policy.extension_attribute_summarised)
        except (ValueError, KeyError, TypeError, AttributeError):
            log_drop(event.id, "invalid_observation")
            await count_outcome(db, mode, "dropped", reason="invalid_observation")
        else:
            device_key = digest([meta["connectionID"], device_id_of(meta)])
            state = await db.get(State, (event.tenant_id, device_key))
            if state and source_at < as_utc(state.source_at):
                log_drop(event.id, "stale_observation")
                await count_outcome(db, mode, "dropped", reason="stale_observation")
            else:
                evidence = compare(state.facts if state else None, current)
                if state:
                    # Apps and extension attributes are lists the observation states whole, so
                    # the new list replaces the old; a scalar section merges, because a field
                    # this read did not carry is unknown, not gone.
                    state.facts = {
                        **state.facts,
                        **{
                            section: values
                            if section in ("apps", EXTENSION_ATTRIBUTES)
                            else {**state.facts.get(section, {}), **values}
                            for section, values in current.items()
                        },
                    }
                    state.source_at = source_at
                else:
                    state = State(device_key=device_key, facts=current, source_at=source_at)
                    db.add(state)
                state.source_id = event.id
                kind = evidence["kind"]
                work_id = uuid7() if kind == "changed" else None
                config = await saved_config(db, Provider(mode)) if kind == "changed" and not settings.automatic else None
                if kind == "changed":
                    await queue_event(
                        db,
                        mode,
                        "received",
                        clock,
                        work_id=work_id,
                        config=config,
                        deadline_at=as_utc(event.created_at) + TTL,
                    )
                if kind != "changed":
                    status = "no_updates" if kind == "unchanged" else kind
                    state.summary_status = status
                    state.short_summary = "No updates" if status == "no_updates" else None
                    await count_outcome(db, mode, status)
                elif as_utc(event.created_at) + TTL <= clock:
                    state.summary_status, state.short_summary = "dropped", None
                    intake_reason = "expired"
                    log_drop(event.id, "expired")
                    await queue_event(db, mode, "expired", clock, work_id=work_id, config=config)
                    await count_outcome(db, mode, "dropped", reason="expired")
                else:
                    key = automatic_key(settings) if settings.automatic else config_key(settings, config)
                    cache_key = digest([key, evidence])
                    # Only the worker can verify the original private destination before reuse.
                    cached = None if settings.automatic or (config and config.ollama_policy) else await cached_job(db, cache_key)
                    pending = await db.scalar(
                        select(func.count()).select_from(Job).where(Job.status.in_(("pending", "processing")))
                    )
                    if not cached and pending >= MAX_PENDING:
                        state.summary_status, state.short_summary = "dropped", None
                        intake_reason = "capacity"
                        log_drop(event.id, "capacity")
                        await queue_event(db, mode, "capacity", clock, work_id=work_id, config=config)
                        await count_outcome(db, mode, "dropped", reason="capacity")
                    else:
                        job = Job(
                            id=work_id,
                            source_id=event.id,
                            created_at=clock,
                            expires_at=as_utc(event.created_at) + TTL,
                            source_at=source_at,
                            provider=mode,
                            automatic=settings.automatic,
                            config_key=key,
                            cache_key=cache_key,
                            evidence=evidence,
                            correlation={
                                "deviceMeta": meta,
                                "sourceEnqueuedAt": as_utc(event.created_at).isoformat(),
                                ENVELOPE: payload.get(ENVELOPE, {}),
                                "corpusAsOf": sorted(
                                    {
                                        item.get("vuln", {}).get("corpusAsOf")
                                        for item in (payload.get("app") or [])
                                        if item.get("vuln", {}).get("corpusAsOf")
                                    }
                                ),
                            },
                            status="pending",
                        )
                        db.add(job)
                        state.summary_status, state.short_summary = "pending", None
                        if cached:
                            await db.flush()
                            await use_cache(db, job, cached)
        # An intake cache hit already wrote the original provider and model in finish().
        if state and state.source_id == event.id and state.summary_status != "cached":
            await retain_summary(db, event.id, state.summary_status, state.short_summary, mode, intake_reason)
        await db.commit()
        await db.refresh(settings, with_for_update=True)
        if not settings.enabled:
            break
    await db.commit()


async def work_one(tenant_id, *, transport=None):
    """One job, then the Ollama memory check its call earned. The check runs after the job's
    session has closed: it can wait a minute for a model to unload, and holds nothing meanwhile."""
    await unload_finished()
    answered = {}
    try:
        return await _work_one(tenant_id, answered, transport)
    finally:
        if answered:
            try:
                async with tenant_job(tenant_id) as db:
                    await hold_memory_limit(db, **answered, transport=transport)
            except Exception as exc:
                logger.error(
                    "Ollama memory limit check failed unexpectedly; inventory summaries continue without the limit. "
                    "Report the error type and stack locations.",
                    extra=safe_exception(exc),
                )


class _NoLongerEligible(Exception):
    """The job changed while waiting for a model slot or an answer."""


async def _checked_targets(db, job, settings, *, reserve=False, held=None):
    await db.refresh(settings, with_for_update=reserve)
    if not settings.enabled or not await ai_features_enabled(db):
        raise _NoLongerEligible("disabled")
    if not await db.scalar(select(DataSharingSettings.ai_inference)):
        raise _NoLongerEligible("consent_missing")
    if not settings.automatic or automatic_key(settings) != job.config_key:
        raise _NoLongerEligible("configuration_changed")
    targets = await eligible_targets(db, held=held)
    if now() >= as_utc(job.expires_at):
        raise _NoLongerEligible("expired")
    return targets


async def _recheck(db, job, settings, held):
    if not dispatch.still_eligible(job, await _checked_targets(db, job, settings, held=held)):
        raise _NoLongerEligible("configuration_changed")


async def _recheck_manual(db, job):
    """The manual choice this job was queued under still stands: the same questions, in the same order, as
    the check after the answer."""
    settings = await db.scalar(select(Settings))
    if not await db.scalar(select(DataSharingSettings.ai_inference)):
        raise _NoLongerEligible("consent_missing")
    if not settings or not settings.enabled or not await ai_features_enabled(db):
        raise _NoLongerEligible("disabled")
    if settings.automatic or config_key(settings, await saved_config(db, Provider(settings.provider))) != job.config_key:
        raise _NoLongerEligible("configuration_changed")
    # The call's own time limit stands still while a Mac sleeps. The deadline does not.
    if now() >= as_utc(job.expires_at):
        raise _NoLongerEligible("expired")


async def _only_its_name_was_down(db, job):
    """A pinned retry whose card is unedited, but whose name did not resolve a moment ago. That is an outage to
    wait out: calling it a changed setting would send the administrator to look for an edit nobody made."""
    for config in await list_configs(db):
        if dispatch.on_same_card(job, config):
            return await name_is_down(config.base_url) or dispatch.still_eligible(job, await eligible_targets(db))
    return False


class _LeaseLost(Exception):
    """Another worker has this job now, so nothing more may be sent or written for it here."""


async def _hold(db, job_id, lease, *, lock=True):
    """Raise unless this worker still has the job. The lock keeps it so until the outcome is committed.

    A Mac that sleeps through a call can wake after its two-minute lease. By then the other worker may
    have finished the job, and writing over it would send a second event for one change.
    """
    held = select(Job.status, Job.next_attempt_at).where(Job.id == job_id)
    with db.no_autoflush:
        row = (await db.execute(held.with_for_update() if lock else held)).one_or_none()
    if row is None or row.status != "processing" or as_utc(row.next_attempt_at) != lease:
        raise _LeaseLost


def _pause(job, target, reason):
    seconds = int(dispatch.record_fault(job, target, now(), reason).total_seconds())
    logger.warning(
        "Automatic leaves an AI service alone for a while: it answered with an error, or Ollama has no usable model. "
        "Queued summaries go to the other private service or wait. Test its card in Settings > AI. "
        "Saving a corrected card ends the pause.",
        extra={"provider": target.provider.value, "reason": reason, "pause_seconds": seconds},
    )


async def _work_one(tenant_id, answered, transport):
    async with tenant_job(tenant_id) as db:
        settings = await db.scalar(select(Settings).with_for_update())
        clock = now()
        if not settings:
            return False
        # An abandoned lease can be retried after two minutes; its original TTL stands.
        twin = aliased(Job)
        competing = exists(
            select(twin.id).where(
                twin.id != Job.id, twin.cache_key == Job.cache_key, twin.status == "processing", twin.next_attempt_at > clock
            )
        )
        original = aliased(Job)
        stored = and_(
            Job.automatic,
            Job.attempts == 0,
            exists(
                select(original.id).where(original.cache_key == Job.cache_key, original.status == "completed", original.automatic)
            ),
        )
        job = await db.scalar(
            select(Job)
            .where(Job.status.in_(("pending", "processing")), Job.next_attempt_at <= clock, ~competing)
            # An answer already stored needs no service, so it does not wait behind jobs that do.
            .order_by(stored.desc(), Job.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not job:
            return False
        # The eligible job is locked and any processing lease has expired. Close a
        # crashed worker's prior attempt before retry, cache reuse or terminal refusal;
        # otherwise it disappears from history and can keep this retry looking queued.
        await interrupt_attempts(db, [job.id], clock)
        if as_utc(job.expires_at) <= clock:
            # Preserve the last wait for history and later imports before
            # finish records the common expiry outcome in the queue and metrics.
            if job.automatic and job.status == "pending" and job.reason in (None, dispatch.WAITING, dispatch.PAUSED):
                # Most of a long queue ends without a worker ever reaching it. A paused service
                # explains those as much as the few at its head.
                if fault := await dispatch.paused_service(db, job, clock):
                    waited = {"expiredWaitingForPausedService": True, "pausedProvider": fault.provider}
                else:
                    unavailable = job.reason or dispatch.queue_waited(job, as_utc(job.expires_at))
                    waited = {"expiredWaitingForService": True} if unavailable else {}
                job.correlation = {**job.correlation, **waited}
            await finish(db, job, "dropped", reason="expired")
            return True
        if not settings.enabled or not await ai_features_enabled(db):
            await finish(db, job, "dropped", reason="disabled")
            return True
        if settings.automatic != job.automatic:
            await finish(db, job, "dropped", reason="configuration_changed")
            return True

        async def reserve(candidate):
            # Only load a key after eligibility, Apple requirements, listener
            # ownership and capacity have been checked for this exact card.
            card = await get_config(db, candidate.provider)
            if card is None or card.updated_at != candidate.config.updated_at:
                raise _NoLongerEligible("configuration_changed")
            if now() >= as_utc(job.expires_at):
                raise _NoLongerEligible("expired")
            if job.provider != candidate.provider.value:
                job.requested_model = job.reported_model = job.destination_id = None
            dispatch.pin_target(job, candidate)
            return card

        async def alternative(refused):
            # Serialize the new reservation with the other worker. Never
            # transfer a lease that another worker could already have taken.
            targets = await _checked_targets(db, job, settings, reserve=True)
            at = now()
            if at >= as_utc(job.next_attempt_at):
                return None
            candidate = await dispatch.choose_target(db, job, targets, at, refused=refused)
            if candidate is None:
                return None
            return candidate, await reserve(candidate)

        target = None
        # An ambiguous failure, a prior build's retry or a recovered lease
        # may have sent the prompt. A later refusal cannot undo that.
        can_move = (
            job.automatic
            and job.status == "pending"
            and (
                (not job.attempts and not job.correlation.get("automaticRoute"))
                or job.correlation.get("refusedAttempts") == job.attempts
            )
        )
        if job.automatic:
            if automatic_key(settings) != job.config_key:
                await finish(db, job, "dropped", reason="configuration_changed")
                return True
            if not await db.scalar(select(DataSharingSettings.ai_inference)):
                await finish(db, job, "dropped", reason="consent_missing")
                return True
            targets = await eligible_targets(db)
            cached = await reusable(db, job, targets, at=clock)
            if cached is not None:
                # An earlier completion is evidence of a prior decision, never permission
                # to publish it again. Recheck the origin after reading the candidate.
                origin = next(t for t in targets if dispatch.still_eligible(cached, (t,)))
                latest = await eligible_targets(db, held=origin)
                original = next((t for t in latest if dispatch.still_eligible(cached, (t,))), None)
                if now() >= as_utc(job.expires_at):
                    await finish(db, job, "dropped", reason="expired")
                elif original is None:
                    await finish(db, job, "dropped", reason="configuration_changed")
                else:
                    await use_cache(db, job, cached, config=original.config)
                return True
            try:
                target = await dispatch.choose_target(db, job, targets, clock, unsent=can_move and job.attempts > 0)
            except dispatch.RouteChanged:
                if await _only_its_name_was_down(db, job):
                    await dispatch.defer_job(db, job, clock)
                    return True
                await finish(db, job, "dropped", reason="configuration_changed")
                return True
            if target is None:
                # A pinned retry considered only its original service. Keep
                # draining so fresh work can use the other one. A fresh job
                # already tried every route, so stop until the next tick.
                pinned_retry = bool(job.correlation.get("automaticRoute"))
                own = dispatch.own_service_only(job)
                usable = [t for t in targets if dispatch.still_eligible(job, (t,))] if own else targets
                await dispatch.defer_job(db, job, clock, usable)
                return pinned_retry
            try:
                config = await reserve(target)
            except _NoLongerEligible as exc:
                await finish(db, job, "dropped", reason=str(exc))
                return True
        else:
            config = await get_config(db, Provider(settings.provider))
            if not config or config_key(settings, config) != job.config_key:
                await finish(db, job, "dropped", reason="configuration_changed")
                return True
            # An Apple card an older build saved naming `pcc`: never dialled, no share-log row (#738).
            if apple_model_refused(Provider(settings.provider), config.model):
                await finish(db, job, "failed", reason="apple_model_refused")
                return True
            # Apple's three requirements (#1185): the same place, the same rule. Nothing is dialled, no
            # share-log row is written, and the job says why rather than trying the other card.
            if Provider(settings.provider) is Provider.apple_fm:
                card = apple_requirements.card_of(config.base_url, config.host_reach, config.model)
                if not (await apple_requirements.judge(card, config.verified_window)).met:
                    await finish(db, job, "failed", reason="apple_requirements_unmet")
                    return True
            cached = None if config.ollama_policy else await cached_job(db, job.cache_key)
            if cached:
                await use_cache(db, job, cached)
                return True
        return await _deliver(db, job, settings, target, config, clock, alternative if can_move else None, answered, transport)


async def _deliver(db, job, settings, target, config, clock, alternative, answered, transport):
    """The leased job's call and its outcome, unless another worker has taken the job over meanwhile."""
    job_id = job.id
    try:
        return await _exchange(db, job, settings, target, config, clock, alternative, answered, transport)
    except _LeaseLost:
        await db.rollback()
        logger.warning(
            "inventory summary call outlasted its two-minute lease and another worker took the job over; this result was "
            "discarded. Expected after this computer slept. Otherwise check the service's response times in AI Activity.",
            extra={"summary_id": str(job_id)},
        )
        return True


async def _exchange(db, job, settings, target, config, clock, alternative, answered, transport):
    """At most one immediate change of service per worker turn, on the same job.

    Each handler that writes an outcome holds the lease first (`_hold`).
    """

    async def before_send():
        # A session of its own. This runs inside the call's deadline, which may cancel it in the middle
        # of a query, and on the job's session it would hold the job's row until the answer came back.
        async with session_for_tenant(job.tenant_id) as fresh:
            await _hold(fresh, job.id, lease, lock=False)
            if target:
                await _recheck(fresh, job, await fresh.scalar(select(Settings)), target)
            else:
                await _recheck_manual(fresh, job)

    switched = False
    while True:
        job.status = "processing"
        job.next_attempt_at = lease = clock + timedelta(minutes=2)
        await db.commit()
        job_id = job.id
        start = time.monotonic()
        try:
            provider = Provider(job.provider)
            if target:
                wire, base, destination, host = target.wire, target.base, target.destination, target.host
            else:
                wire, base, destination, host = await judged_endpoint(
                    provider,
                    HostReach(config.host_reach) if config.host_reach else None,
                    config.base_url,
                    carries_key=bool(config.api_key_encrypted),
                )

            pinned = {"connect_ip": target.connect_ip} if target else {}
            selection = await select_model(
                db,
                provider=provider,
                pinned=config.model,
                policy=config.ollama_policy,
                base=base,
                destination=destination,
                host=host,
                key=config.api_key_encrypted,
                transport=transport,
                gate_at_admission=True,
                before_send=before_send,
                # A manual card's discovery keeps its place in the queue. Behind people's calls it could
                # outwait its five seconds, and without a fallback model that fails the summary for good.
                background=target is not None,
                **({"report_refusal": True, **pinned} if target else {}),
            )
            await _hold(db, job_id, lease)
            # Discovery sends no inventory. Don't immediately dial the same
            # refused socket again with a fallback model.
            if target and selection.get("connection_refused"):
                dispatch.record_refusal(job, target, now())
                alternate = await alternative(target) if alternative and not switched else None
                if alternate:
                    target, config = alternate
                    switched, clock = True, now()
                    continue
                if now() >= as_utc(job.next_attempt_at):
                    # Another worker may have reclaimed the expired lease.
                    return True
                if alternative and not job.attempts:
                    # Release only a new reservation, never a recovered lease
                    # or a pin from an earlier inference attempt.
                    reservation = ("automaticRoute", "automaticCard")
                    job.correlation = {k: v for k, v in job.correlation.items() if k not in reservation}
                    job.provider = "automatic"
                await dispatch.defer_job(db, job, now())
                return True
            model = selection["model"]
            if not model:
                if target:
                    _pause(job, target, "ollama_model_unavailable")
                await finish(db, job, "failed", reason="ollama_model_unavailable")
                return True
            if target:
                job.correlation = {
                    **job.correlation,
                    "automaticUnverifiedFallback": selection.get("reason") == "discovery_failed_fallback",
                }
            elif config.ollama_policy:
                # A fallback after failed discovery lacks a verified digest. Keep that answer private to this job.
                identity = selection["digest"] or (str(job.id) if selection["reason"] == "discovery_failed_fallback" else model)
                job.cache_key = digest([job.config_key, job.evidence, model, identity])
                cached = await cached_job(db, job.cache_key)
                if cached:
                    await use_cache(db, job, cached)
                    return True
            job.requested_model = model
            await queue_event(
                db,
                job.provider,
                "retry" if job.attempts else "started",
                clock,
                max(0, int((clock - as_utc(job.created_at)).total_seconds() * 1000)),
                work_id=job.id,
                config=config,
                arrived_at=job.created_at,
                deadline_at=job.expires_at,
                requested=model,
            )
            job.attempts += 1
            await require_ai(
                db,
                feature="inventory_summary",
                destination=destination,
                fields=[
                    "app_names",
                    "app_versions",
                    "finding_counts",
                    "posture_changes",
                    "extension_attribute_names",
                    "extension_attribute_values",
                    "customer_preprompt",
                ],
                model=model,
            )
            text = prompt(job.evidence, settings.preprompt)
            request = CompletionRequest(
                record_usage=recorder(
                    db,
                    "inventory_summary",
                    provider.value,
                    model,
                    config=config,
                    work_id=job.id,
                    attempt_number=job.attempts,
                    fallback="fallback" in selection.get("reason", ""),
                ),
                base_url=base,
                model=model,
                prompt=text,
                system=SYSTEM,
                api_key=config.api_key_encrypted,
                host_header=host,
                max_tokens=180,
                temperature=0,
                reasoning_effort=None if provider is Provider.apple_fm else config.reasoning_effort,
                serial=provider is Provider.apple_fm,
                background=True,
                **pinned,
                minimum_interval=settings.interval_seconds if provider is Provider.apple_fm else 0,
            )
            # Read from the card before the call: the memory check runs once this session has closed.
            ollama = (
                {"base": base, "destination": destination, "host": host, "model": model, "api_key": sibling_key(config), **pinned}
                if is_ollama(config, base)
                else {}
            )
            # Capture the actual request before an in-flight edit can change the card.
            job.destination_id = destination_id(request.base_url, request.connect_ip)
            result = await complete(
                wire,
                request,
                transport=transport,
                timeout_seconds=min(60, (as_utc(job.expires_at) - now()).total_seconds()),
                before_send=before_send,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            if target:
                dispatch.record_answer(job, target)
            try:
                await _hold(db, job_id, lease)
            except _LeaseLost:
                await accepted(result, "skipped")
                raise
            job.reported_model = result.model[:200] if result.model else None
            if target:
                # The saved connection may have been edited while the inference was in flight.
                try:
                    await _recheck(db, job, settings, target)
                except _NoLongerEligible as exc:
                    await accepted(result, "expired" if str(exc) == "expired" else "skipped")
                    raise
            # The model grew by this answer whether or not the reply below is usable.
            answered.update(ollama)
            answer = checked_reply(result.content, job.evidence["facts"])
            job.latency_ms = elapsed
            if target:
                dispatch.record_accepted(job, target)
                await finish(db, job, "completed", answer)
                await accepted(result)
                return True

            # Recheck consent/config after the network hop; never publish a stale setting's result.
            await db.refresh(settings)
            latest = await saved_config(db, Provider(settings.provider))
            from app.core.sharing import get_or_create_settings

            consent = await get_or_create_settings(db)
            await db.refresh(consent)
            flag_on = await db.scalar(select(FeatureFlag.enabled).where(FeatureFlag.key == "ai_features"))
            if not consent.ai_inference:
                await finish(db, job, "dropped", reason="consent_missing")
            elif not settings.enabled or not flag_on:
                await finish(db, job, "dropped", reason="disabled")
            elif settings.automatic or config_key(settings, latest) != job.config_key:
                await finish(db, job, "dropped", reason="configuration_changed")
            elif now() >= as_utc(job.expires_at):
                await finish(db, job, "dropped", reason="expired")
            else:
                await finish(db, job, "completed", answer)
                await accepted(result)
            if job.status != "completed":
                await accepted(result, "expired" if job.reason == "expired" else "skipped")
        except _LeaseLost:
            raise
        except _NoLongerEligible as exc:
            await _hold(db, job_id, lease)
            await finish(db, job, "dropped", reason=str(exc))
        except InvalidSummary as exc:
            if target and (pause := dispatch.record_rejection(job, target, now())):
                logger.warning(
                    "The last ten calls to one AI service gave no usable summary. While another private service does better, "
                    "Automatic prefers that one for a while. Choose another model in Settings > AI. " + REASONS[str(exc)],
                    extra={"provider": target.provider.value, "reason": str(exc), "pause_seconds": int(pause.total_seconds())},
                )
            await accepted(result, "unusable")
            await finish(db, job, "failed", reason=str(exc))
        except HTTPException as exc:
            # Model discovery answers an unproved listener on this Mac as an HTTP refusal for the
            # routes; here it keeps its own reason, which names what to start.
            cause = exc.__cause__
            reason = (
                LISTENER_UNVERIFIED
                if isinstance(cause, AdapterError) and cause.kind == LISTENER_UNVERIFIED
                else "endpoint_refused"
            )
            logger.warning(
                "inventory summary endpoint refused; " + REASONS[reason],
                extra={"summary_id": str(job_id), "http_status": exc.status_code, "reason": reason},
            )
            await _hold(db, job_id, lease)
            await finish(db, job, "failed", reason=reason)
        except AIRefused as exc:
            await _hold(db, job_id, lease)
            await finish(db, job, "dropped", reason="disabled" if isinstance(exc, AIFeaturesDisabled) else "consent_missing")
        except AdapterError as exc:
            reason = "overload" if exc.status == 429 else exc.kind
            await _hold(db, job_id, lease)
            job.reason = reason
            job.overloads += int(reason == "overload")
            job.latency_ms = int((time.monotonic() - start) * 1000)
            logger.warning(
                "inventory summary attempt failed; " + REASONS[reason], extra={"summary_id": str(job.id), "reason": reason}
            )
            refused = target is not None and reason == "unreachable" and is_connection_refused(exc.__cause__)
            if target:
                dispatch.record_no_reply(job, target)
            if refused:
                dispatch.record_refusal(job, target, now())
            elif target is not None and dispatch.cannot_answer(exc):
                _pause(job, target, reason)
            if job.attempts < 3 and (exc.status == 429 or exc.kind in ("timeout", "unreachable")):
                if alternative and refused:
                    refused_by = sorted({*job.correlation.get("refusedBy", ()), job.provider})
                    job.correlation = {**job.correlation, "refusedAttempts": job.attempts, "refusedBy": refused_by}
                    if not switched:
                        try:
                            alternate = await alternative(target)
                        except _NoLongerEligible as policy:
                            await finish(db, job, "dropped", reason=str(policy))
                            return True
                        if alternate:
                            target, config = alternate
                            switched, clock = True, now()
                            continue
                job.status = "pending"
                job.next_attempt_at = now() + timedelta(seconds=30 * job.attempts)
                await queue_event(db, job.provider, "waiting_retry", now(), work_id=job.id, reason=reason)
                await db.commit()
            else:
                await finish(db, job, "failed", reason=reason)
        except Exception as exc:
            # Never expose upstream content/keys through an error string or exception log.
            logger.error(
                "inventory summary failed; " + REASONS["internal_error"], extra={"summary_id": str(job_id), **safe_exception(exc)}
            )
            await db.rollback()
            await _hold(db, job_id, lease)
            job = await db.get(Job, job_id)
            if job:
                await finish(db, job, "failed", reason="internal_error")

        return True


async def drain(tenant, *, transport=None, max_jobs=1000):
    """Drain local completions without spending a five-second slot on each cache hit."""
    deadline = time.monotonic() + 30
    for _ in range(max_jobs):
        if time.monotonic() >= deadline or not await work_one(tenant, transport=transport):
            break


async def tick():
    for tenant in await operational_tenant_ids():
        try:
            async with tenant_job(tenant) as db:
                await collect(db)
            await asyncio.gather(drain(tenant), drain(tenant))
        except Exception as exc:
            logger.error(
                "inventory summary worker failed; " + REASONS["internal_error"],
                extra={"tenant_id": str(tenant), **safe_exception(exc)},
            )


async def run_worker():
    """Wait after completion, so slow inference cannot produce scheduler overlap warnings."""
    while True:
        try:
            await tick()
        except Exception as exc:
            logger.error("inventory summary scheduling failed; " + REASONS["internal_error"], extra=safe_exception(exc))
        await asyncio.sleep(5)
