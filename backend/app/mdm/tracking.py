"""Observe optional definitions alongside a full sweep. Every resource has its own baseline."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import derive_and_record
from app.core.runs import RunReclaimed, beat, fence_write, log, note_progress
from app.mdm.definition_script import write_standalone_script
from app.mdm.jamf import blueprints, objects
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.contract import (
    DEFINITION_SCRIPT_DIGEST,
    DEFINITION_SECTION,
    Observation,
    SectionContent,
    canonical_json,
    digest,
)
from app.mdm.tracked_types import CollectionResult, TrackedObject
from app.models.schema import MdmConnection, Run
from app.observations.ledger import current_spans, record_observation

SWITCH = {
    "profile_scope": "profileScope",
    "profile_types": "profileTypes",
    "script": "scripts",
    "blueprint": "blueprints",
    "blueprint_status": "blueprints",
}
PLATFORM = ("blueprint", "blueprint_status")


def as_observation(kind: str, item: TrackedObject, environment: str | None) -> Observation:
    subject_id = item.id
    if kind in PLATFORM:
        if not environment:
            raise ValueError("A Blueprint needs a Platform environment")
        subject_id = f"{environment}:{item.id}"
    body = dict(item.fields)
    if kind == "script" and item.source is not None:
        body[DEFINITION_SCRIPT_DIGEST] = digest("jamf-script", item.source)
    section = SectionContent(
        name=DEFINITION_SECTION,
        digest=digest(f"section:{DEFINITION_SECTION}", canonical_json(body)),
        body=body,
    )
    return Observation(subject_kind=kind, subject_id=subject_id, label=item.name, sections={DEFINITION_SECTION: section})


async def _record(
    db: AsyncSession,
    connection: MdmConnection,
    collected: CollectionResult,
    aperture: str,
    trigger: str,
    now: datetime,
) -> Counter:
    kind = collected.kind
    counts = Counter()
    spans = await current_spans(db, connection_id=connection.id, subject_kind=kind)
    for item in collected.objects:
        note_progress()
        observation = as_observation(kind, item, connection.platform_environment_id)
        previous, loaded = spans.take(observation.subject_id)
        if kind == "script" and item.source is None and previous is not None:
            # A failed detail read cannot erase the previous source or simulate
            # edits to metadata omitted from the list response.
            continue
        result = await record_observation(
            db,
            connection_id=connection.id,
            observation=observation,
            aperture_digest=aperture,
            trigger=trigger,
            collected_at=now,
            current=previous,
            current_loaded=loaded,
        )
        counts[f"{kind}_{result.outcome}"] += 1
        if kind == "script" and item.source is not None and result.outcome != "stale":
            await write_standalone_script(db, connection.id, item.id, item.source)
        if result.outcome == "changed":
            await derive_and_record(
                db,
                connection=connection,
                observation=observation,
                result=result,
                trigger=trigger,
                collected_at=now,
                aperture_digest=aperture,
            )
    return counts


async def track_definitions(
    db: AsyncSession,
    connection: MdmConnection,
    client: JamfClient,
    http: httpx.AsyncClient,
    aperture: str,
    trigger: str,
    outcomes: Counter,
    run: Run | None,
) -> None:
    settings = connection.tracking_settings or {}
    requested = {k for k, flag in SWITCH.items() if settings.get(flag)}
    if not requested:
        return

    async def progress() -> None:
        note_progress()
        if run is not None:
            await beat(db, run)

    async def profiles() -> list[CollectionResult]:
        return await objects.collect_profiles(
            client, http, scope="profile_scope" in requested, payload_types="profile_types" in requested, between_waves=progress
        )

    async def scripts() -> list[CollectionResult]:
        return [await objects.collect_scripts(client, http, between_waves=progress)]

    async def platform() -> list[CollectionResult]:
        # Check the settings revision in the same query as the deferred secret.
        # Never send a rotated credential with the previous integration identity.
        secret = await db.scalar(
            select(MdmConnection.platform_secret_encrypted).where(
                MdmConnection.id == connection.id,
                MdmConnection.tracking_settings == settings,
                MdmConnection.is_active.is_(True),
                MdmConnection.base_url == connection.base_url,
                MdmConnection.provider == connection.provider,
            )
        )
        if not secret:
            return [
                CollectionResult(k, "unavailable", reason="Check the saved Platform integration and retry.") for k in PLATFORM
            ]
        await db.commit()
        return await blueprints.collect_blueprints(
            region=settings["region"],
            environment_id=connection.platform_environment_id,
            client_id=settings["clientId"],
            client_secret=secret,
            between_waves=progress,
        )

    for kinds, collect in ((("profile_scope", "profile_types"), profiles), (("script",), scripts), (PLATFORM, platform)):
        enabled = [k for k in kinds if k in requested]
        if not enabled:
            continue
        await progress()
        try:
            results = await collect()
        except RunReclaimed:
            raise
        except Exception:
            # A provider or parser may include the response in its exception.
            # Keep each optional failure out of the regular inventory error path.
            results = [
                CollectionResult(k, "failed", reason="Read failed. Check API availability and the saved integration, then retry.")
                for k in enabled
            ]
        for result in results:
            now = datetime.now(UTC)
            # Settings may have changed while paging. Do not publish results for a
            # replaced environment or a switch the operator just turned off.
            current = await db.scalar(
                select(MdmConnection.id)
                .where(
                    MdmConnection.id == connection.id,
                    MdmConnection.tracking_settings == settings,
                    MdmConnection.is_active.is_(True),
                    MdmConnection.base_url == connection.base_url,
                    MdmConnection.provider == connection.provider,
                )
                .with_for_update()
            )
            if current is None:
                await db.commit()
                if run:
                    await log(db, run, "warning", "Tracking settings changed during collection. Start a fresh sweep.")
                return
            fence_write(db)
            counts = Counter()
            if result.objects:
                try:
                    async with db.begin_nested():
                        counts = await _record(db, connection, result, aperture, trigger, now)
                except RunReclaimed:
                    raise
                except Exception:
                    result = CollectionResult(
                        result.kind,
                        "failed",
                        discovered=result.discovered,
                        reason="Could not save observations. Check database availability and retry the sweep.",
                    )
            outcomes.update(counts)
            coverage = {
                "state": result.state,
                "reason": result.reason,
                "checkedAt": now.isoformat(),
                "observed": sum(counts.values()),
                "discovered": result.discovered,
            }
            connection.tracking_coverage = {**(connection.tracking_coverage or {}), result.kind: coverage}
            if result.state != "complete":
                outcomes[f"{result.kind}_incomplete"] += 1
            if run is None:
                await db.commit()
            else:
                await log(
                    db,
                    run,
                    "info" if result.state == "complete" else "warning",
                    f"Jamf {result.kind.replace('_', ' ')} tracking: {result.state}",
                    **coverage,
                )
