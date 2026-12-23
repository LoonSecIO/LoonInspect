"""The Jamf half of the object census: the group and extension-attribute definitions one connection holds (#1244).

The catalog refresh and a device sweep's catalog pass, both in app.mdm.service, call the two `_observe_` functions
here. Each reads one kind of definition from Jamf, decides what Jamf's answer means (a denied, unreadable or
ambiguous list is never an empty one), records each definition through app.observations.ledger, and returns the ids
the census saw, or None when the read cannot say what departed. app.mdm.census, the half any provider shares, turns
those ids into departures without knowing whose they are.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import derive_and_record
from app.core.runs import beat
from app.core.runs import log as run_log
from app.mdm.definition_script import input_and_body, write_definition_script
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.contract import (
    DEFINITION_SCRIPT_DIGEST,
    DEFINITION_SECTION,
    SUBJECT_COMPUTER_GROUP,
    SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
    canonicalize_extension_attribute_definition,
    canonicalize_smart_group,
    canonicalize_static_group,
)
from app.models.schema import Collection, MdmConnection, ObservationSection, ObservationSpan, Run
from app.observations.ledger import current_spans, record_observation


async def _observe_groups(
    db: AsyncSession,
    connection: MdmConnection,
    client: JamfClient,
    http: httpx.AsyncClient,
    aperture_digest: str,
    trigger: str,
    outcomes: Counter[str],
    run: Run | None = None,
) -> tuple[list[str] | None, int]:
    """Observe readable definitions; reconcile departures only from a complete group census."""
    observed: list[str] = []
    heartbeat = None if run is None else lambda: beat(db, run)
    smart = await client.fetch_smart_groups(http, between_waves=heartbeat)
    static = await client.fetch_static_groups(http, between_waves=heartbeat)
    if smart and static and {row["id"] for row in smart}.intersection(row["id"] for row in static):
        connection.group_catalog_status = {"smart": "ambiguous", "static": "ambiguous"}
        if run is not None:
            await run_log(db, run, "warning", "Group ID appears in both Jamf lists; check group types and rerun the catalog.")
        return None, 0
    status = dict(connection.group_catalog_status or {})
    # A new pair of catalog reads has to pass departure reconciliation before it can establish current names.
    status.pop("census", None)
    for kind, records in (("smart", smart), ("static", static)):
        if records is not None:
            status[kind] = "observed" if records else "empty"
        elif kind in client.denied_group_reads or status.get(kind) == "denied":
            status[kind] = "denied"
        else:
            status[kind] = "unreadable"
    connection.group_catalog_status = status
    if run is not None:
        for kind, records in (("Smart", smart), ("Static", static)):
            if records is None:
                await run_log(
                    db,
                    run,
                    "warning",
                    f"{kind} group definitions unreadable; group departures skipped. "
                    f"Check Read {kind} Computer Groups on the Jamf API role and verify the v3 group pages are complete.",
                )
    # One select for the whole census, not one per group (#569): at 300 groups and the
    # default 25 passes a day, asking per object was 7,500 selects a day for objects that
    # rarely move. `ingest_computer` already hands `record_observation` the span it loaded;
    # a census can load them all at once because it names every subject of the kind.
    spans = await current_spans(db, connection_id=connection.id, subject_kind=SUBJECT_COMPUTER_GROUP)
    observations = [canonicalize_smart_group(group) for group in smart or []]
    observations.extend(canonicalize_static_group(group) for group in static or [])
    for observation in observations:
        current, current_loaded = spans.take(observation.subject_id)
        result = await record_observation(
            db,
            connection_id=connection.id,
            observation=observation,
            aperture_digest=aperture_digest,
            trigger=trigger,
            current=current,
            current_loaded=current_loaded,
        )
        if result.outcome == "changed":
            await derive_and_record(db, connection=connection, observation=observation, result=result, trigger=trigger)
        outcomes[f"group_{result.outcome}"] += 1
        observed.append(observation.subject_id)
    return (observed if smart is not None and static is not None else None), len(observed)


async def _observe_extension_attribute_definitions(
    db: AsyncSession,
    connection: MdmConnection,
    client: JamfClient,
    http: httpx.AsyncClient,
    aperture_digest: str,
    trigger: str,
    outcomes: Counter[str],
    *,
    collect_scripts: bool = False,
    quarantine: Iterable[str] = (),
) -> list[str] | None:
    """The extension-attribute census (#178), the mirror of `_observe_groups`: every
    definition Jamf holds, recorded as its own subject in the ledger, so a definition's
    departure has something to be absent from (#181). Recorded in the catalog pass for
    the reason group definitions are — definitions are then never older than the values
    that reference them.

    Only a script edit derives a field change here.

    None when the definitions could not be read at all — a missing privilege, an older
    Jamf Pro — which the caller logs as a skipped census. It is deliberately not zero.
    """
    # Serialize catalog and device sweeps from the read through departure reconciliation.
    await db.execute(select(MdmConnection.id).where(MdmConnection.id == connection.id).with_for_update(key_share=True))
    census = await client.fetch_computer_extension_attributes(http)
    if census is None:
        return None
    definitions, complete = census
    # The same one-select-per-census seam as `_observe_groups` (#569), for the same reason.
    spans = await current_spans(db, connection_id=connection.id, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION)
    span = ObservationSpan
    tracked_scripts = (
        select(span.subject_id)
        .join(ObservationSection, ObservationSection.digest == span.section_digests[DEFINITION_SECTION].astext)
        .where(
            span.mdm_connection_id == connection.id,
            span.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
            span.is_current,
            ObservationSection.body.has_key(DEFINITION_SCRIPT_DIGEST),
        )
    )
    tracked_subjects = set(await db.scalars(tracked_scripts))
    blocked = set(quarantine)
    for ids in await db.scalars(
        select(Collection.quarantined_extension_attributes).where(Collection.mdm_connection_id == connection.id)
    ):
        blocked.update(ids or ())
    observed: list[str] = []
    for raw_definition in definitions:
        subject = str(raw_definition["id"])
        observed.append(subject)  # Present even when its contents could not be observed.
        tracked = subject in tracked_subjects
        if subject in blocked or (not collect_scripts and tracked):
            continue
        script, body = input_and_body(raw_definition)
        if (script and body is None) or (script is None and tracked):
            continue
        observation = canonicalize_extension_attribute_definition(raw_definition, script_body=body if collect_scripts else None)
        current, current_loaded = spans.take(observation.subject_id)
        result = await record_observation(
            db,
            connection_id=connection.id,
            observation=observation,
            aperture_digest=aperture_digest,
            trigger=trigger,
            current=current,
            current_loaded=current_loaded,
        )
        outcomes[f"ea_definition_{result.outcome}"] += 1
        if collect_scripts and result.outcome != "stale" and (script or tracked):
            await write_definition_script(db, connection.id, subject, body)
            if result.outcome == "changed":
                await derive_and_record(
                    db,
                    connection=connection,
                    observation=observation,
                    result=result,
                    trigger=trigger,
                    definition_script_only=True,
                )
    return observed if complete else None


async def _log_definition_census(db: AsyncSession, run: Run, observed: list[str] | None) -> None:
    if observed is None:
        await run_log(db, run, "warning", "extension attribute definitions not readable; census skipped")
    else:
        await run_log(db, run, "info", "extension attribute definitions observed", definitionCount=len(observed))
