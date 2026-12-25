"""One device sweep of an Addigy organization (#1228): the order of the reads, its failures and its commits.

The sibling of app.mdm.service.sweep_jamf_connection, and everything after a Mac is interpreted is that module's own:
the ledger, the device rows, the events, the census and the failure tolerance are shared, so an Addigy Mac is judged by
the same rules. What differs is what Addigy has: a token that must belong to the chosen organization, one list of
policies and one of facts before the Macs, and an app list that is a separate read for each Mac.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import collecting_departures, derive_and_record
from app.core.config import settings
from app.core.diagnostics import error_text
from app.core.runs import RunReclaimed, beat, note_progress
from app.core.runs import log as run_log
from app.core.vuln_library import read_tenant_tier
from app.mdm.addigy import contract
from app.mdm.addigy.client import AddigyClient
from app.mdm.addigy.connection import client_for_run
from app.mdm.addigy.errors import (
    APPS_REFUSED,
    AddigyError,
    AddigyPermissionRefused,
    AddigyUnexpected,
    AddigyUnreachable,
)
from app.mdm.census import _log_collapsed_departures, _reconcile_departures, _reconcile_device_census
from app.mdm.credentials import CredentialUnusable
from app.mdm.jamf.client import COMPUTER_PLATFORM
from app.mdm.service import (
    ConnectionSyncResult,
    SweepFailureThresholdExceeded,
    ingest_observation,
    set_sync_status,
    sweep_failures_allowed,
    sync_state,
)
from app.models.schema import MdmConnection, ObservationSpan, Run
from app.observations.contract import (
    SUBJECT_COMPUTER,
    SUBJECT_COMPUTER_GROUP,
    SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
    Observation,
)
from app.observations.departure import COLLAPSE_RATIO, MIN_POPULATION_FOR_COLLAPSE, open_departures
from app.observations.ledger import current_span, current_spans, ensure_aperture, record_observation
from app.observations.read import _section
from app.schemas.payload import SyncStatus

logger = logging.getLogger(__name__)

_PROGRESS_EVERY = 100
_FAILURE_ERROR_CHARS = 300
# How far an app list may trail the facts beside it before a run says so. MDM refreshes the list and the agent the facts,
# so a Mac that cannot be reached by push keeps reporting facts while its app list stands still.
_APPS_BEHIND = timedelta(days=7)
# How many Macs that the list did not name one sweep asks for by ID, and how many of those answers in a row may be no use
# before it stops asking. The rest count as present, so a larger deletion departs over several sweeps (#1345).
_UNLISTED_ASKED_AT_MOST = 500
_UNLISTED_FAILURES_IN_A_ROW = 3


@dataclass
class _Tally:
    """What one sweep saw, for the lines that close it."""

    outcomes: Counter[str] = field(default_factory=Counter)
    devices: int = 0
    processed: int = 0
    failed: int = 0
    seen: set[str] = field(default_factory=set)
    macs: list[str] = field(default_factory=list)
    lineage: dict[tuple[str, str], str] = field(default_factory=dict)
    foreign: set[str] = field(default_factory=set)  # agent IDs Addigy listed under another organization
    unidentified: int = 0
    facts_failed: int = 0
    macs_with_failures: int = 0
    without_apps: int = 0
    apps_unusable: int = 0
    apps_behind: int = 0
    apps_refused: bool = False


async def sweep_addigy_connection(
    db: AsyncSession,
    connection: MdmConnection,
    *,
    trigger: str,
    collection_id: int | None = None,
    run: Run | None = None,
) -> ConnectionSyncResult:
    """Read every Mac of the connection's organization. Reports a failure rather than raising, as the Jamf sweep does."""
    connection_id = connection.id  # read now: the handlers' rollback expires the row (#125)
    client: AddigyClient | None = None
    tally = _Tally()

    async def failed(error: str, *, standing: bool = False) -> ConnectionSyncResult:
        await db.rollback()
        await db.refresh(connection)
        await set_sync_status(db, connection, SyncStatus.failed)
        return ConnectionSyncResult(
            connection_id=connection_id,
            ok=False,
            error=error,
            collection_id=collection_id,
            standing=standing,
            device_count=tally.devices,
            devices_processed=tally.processed,
            devices_failed=tally.failed,
            observations={**tally.outcomes, **({"requests": client.request_count} if client else {})},
        )

    log = {"connection_id": connection_id, "collection_id": collection_id, "trigger": trigger}
    try:
        await read_tenant_tier(db)
        client = client_for_run(connection)
        group_count = await _stream(db, connection, client, tally, trigger=trigger, run=run)
    except RunReclaimed:
        raise
    except (CredentialUnusable, AddigyError) as exc:
        # Each says what happened and what to check, in words that hold no value of Addigy's.
        logger.warning("addigy sweep stopped: %s", exc, extra=log)
        return await failed(str(exc), standing=getattr(exc, "standing", True))
    except SweepFailureThresholdExceeded as exc:
        logger.error("addigy sweep failed: device failures exceeded the threshold", extra=log)
        return await failed(str(exc))
    except Exception as exc:
        await db.rollback()
        logger.exception("addigy sweep failed", extra=log)
        return await failed(error_text(exc))

    result = ConnectionSyncResult(
        connection_id=connection_id,
        collection_id=collection_id,
        device_count=tally.devices,
        devices_processed=tally.processed,
        devices_failed=tally.failed,
        observations=dict(tally.outcomes),
        group_count=group_count,
        # The Macs were recorded and their apps were not, so the collection did not do what it was asked to: it reads as
        # failed, and "last success" keeps the last time the app lists were current.
        ok=not tally.apps_refused,
        error=APPS_REFUSED if tally.apps_refused else None,
        standing=tally.apps_refused,
    )
    if tally.apps_refused:
        await set_sync_status(db, connection, SyncStatus.failed)
    logger.info("addigy sweep finished", extra={**log, "device_count": tally.devices, "ok": result.ok})
    return result


async def _stream(
    db: AsyncSession, connection: MdmConnection, client: AddigyClient, tally: _Tally, *, trigger: str, run: Run | None
) -> int:
    async with client.http() as http, collecting_departures() as collapsed:
        # Before anything is read or written: the token's own organization has to be the one this connection names.
        await client.require_own_organization(http)
        aperture = contract.build_aperture(host=client.host, organization_id=client.organization_id)
        aperture_digest = await ensure_aperture(db, connection_id=connection.id, aperture=aperture)
        connection.last_successful_auth_at = datetime.now(UTC)
        await db.commit()
        await _say(db, run, "info", f"reading Addigy organization {client.organization_id}", sections=list(contract.SECTIONS))

        definitions = await _unless_refused(
            db, run, client.fetch_fact_definitions(http), "Each Mac keeps the custom facts it had."
        )
        attributes = None if definitions is None else contract.custom_facts(definitions)
        listed = await _unless_refused(
            db, run, client.fetch_policies(http), "Policies keep the names they had, and none is counted as gone."
        )
        policies = None if listed is None else contract.policy_names(listed)
        # Groups and attribute definitions first, for the reason the Jamf sweep gives (#136): a Mac's membership is judged
        # against the definitions of this sweep, not the last one's.
        await _observe_groups(db, connection, policies, aperture_digest, trigger, tally)
        await _observe(
            db,
            connection,
            SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
            [contract.attribute_observation(row) for row in (attributes or {}).values()],
            aperture_digest,
            trigger,
            tally,
        )
        verdicts = await _reconcile_departures(db, connection, run, groups=policies, definitions=attributes)
        if attributes is not None and verdicts[SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION].skipped:
            # The census would not believe that these facts are gone, so their values on each Mac are not removed either.
            attributes = None
            await _say(
                db,
                run,
                "warning",
                "Addigy's list of custom facts came back empty or far shorter than before, so each Mac keeps the custom facts "
                "it had. Check that the token has View Custom Facts.",
            )
        if run is not None:
            await beat(db, run)

        asked = list(dict.fromkeys([*contract.FACTS, *(attributes or {})]))

        async def take(device: Mapping) -> None:
            await _take(
                db,
                connection,
                client,
                http,
                device,
                tally,
                aperture_digest=aperture_digest,
                trigger=trigger,
                run=run,
                attributes=attributes,
                policies=policies or {},
            )

        async for device in client.iter_devices(http, asked):
            await take(device)
        await _ask_for_the_unlisted(
            db, connection, tally, lambda agent_id: client.fetch_device(http, asked, agent_id), take, run=run
        )

        if run is not None:
            await _log_collapsed_departures(db, run, collapsed)
        await _close_lines(db, run, client, tally)
        await _reconcile_device_census(
            db,
            connection,
            run,
            observed_ids=tally.macs,
            observed_lineage=tally.lineage,
            selector=None,
            devices_failed=tally.failed,
        )
    await sync_state(db, connection)
    await db.commit()
    return len(policies or {})


async def _ask_for_the_unlisted(
    db: AsyncSession,
    connection: MdmConnection,
    tally: _Tally,
    fetch: Callable[[str], Awaitable[dict | None]],
    take: Callable[[Mapping], Awaitable[None]],
    *,
    run: Run | None,
) -> None:
    """Each Mac on record that the list did not name, asked for by its ID before the census may count it as gone.

    Only Addigy's answer that it has no such device lets one depart. A Mac whose answer was no use, or that was not asked
    for, is counted present. A refused token or a throttle still ends the sweep, before any census."""
    unlisted = await _on_record_and_unlisted(db, connection, tally)
    await db.commit()  # the reads below can take minutes, and no transaction waits on Addigy
    gone = present = in_a_row = 0
    failures: list[tuple[str, str]] = []
    for agent_id in unlisted[:_UNLISTED_ASKED_AT_MOST]:
        note_progress()
        if run is not None:
            await beat(db, run)  # a mass deletion is a long run of these, and a silent run reads as a dead one
        try:
            device = await fetch(agent_id)
        except (AddigyUnexpected, AddigyUnreachable) as exc:
            failures.append((agent_id, str(exc)))
            in_a_row += 1
            if in_a_row == _UNLISTED_FAILURES_IN_A_ROW:
                break
            continue
        in_a_row = 0
        if device is None:
            gone += 1
        else:
            present += 1
            await take(device)
    asked = gone + present + len(failures)
    tally.macs += [agent_id for agent_id, _ in failures] + unlisted[asked:]
    if not unlisted:
        return
    await _say(
        db,
        run,
        "info",
        f"Addigy's list did not name {_macs(len(unlisted))} on record, so this sweep asked Addigy for {asked} by agent ID: "
        f"{gone} no longer in Addigy, {present} still there and read that way",
        unlisted=len(unlisted),
        asked=asked,
        gone=gone,
        present=present,
        failed=len(failures),
    )
    if failures:
        agent_id, why = failures[0]
        await _say(
            db,
            run,
            "warning",
            f"Could not be checked: {_macs(len(failures))} that Addigy's list did not name. Counted as present, not departed. "
            f"The next sweep asks again. The first was agent ID {agent_id}: {why}",
            addigyAgentId=agent_id,
        )
    if not_asked := len(unlisted) - asked:
        stopped = f"it stopped after {_UNLISTED_FAILURES_IN_A_ROW} answers in a row were no use"
        why = stopped if in_a_row == _UNLISTED_FAILURES_IN_A_ROW else f"a sweep asks for at most {_UNLISTED_ASKED_AT_MOST}"
        await _say(
            db,
            run,
            "warning",
            f"Not asked for: {_macs(not_asked)} that Addigy's list did not name, because {why}. Counted as present, not "
            "departed. The next sweep goes on; use Sync now to go on at once.",
            notAsked=not_asked,
        )


async def _on_record_and_unlisted(db: AsyncSession, connection: MdmConnection, tally: _Tally) -> list[str]:
    """The Macs this connection has on record, less those already counted as gone, that the list did not name. Nobody when
    the list is one the census will refuse, empty or under half the fleet: it departs nobody whatever the answers are."""
    span = ObservationSpan
    on_record = await db.scalars(
        select(span.subject_id).where(
            span.mdm_connection_id == connection.id, span.subject_kind == SUBJECT_COMPUTER, span.is_current
        )
    )
    gone = {subject for _, subject in await open_departures(db, subject_kind=SUBJECT_COMPUTER, connection_id=connection.id)}
    population, listed = set(on_record) - gone, len(set(tally.macs))
    if not listed or (len(population) >= MIN_POPULATION_FOR_COLLAPSE and listed < COLLAPSE_RATIO * len(population)):
        return []
    return sorted(population - tally.seen - tally.foreign)  # another organization's Mac has left this one: no need to ask


async def _held(db: AsyncSession, connection: MdmConnection, agent_id: str) -> contract.Held:
    """What the ledger holds for one Mac, read only when a fact did not come."""
    span = await current_span(db, connection_id=connection.id, subject_kind=SUBJECT_COMPUTER, subject_id=agent_id)
    digests = dict(span.section_digests or {}) if span is not None else {}
    sections = {}
    for name in contract.SCALAR_SECTIONS:
        if name in digests:
            sections[name] = (await _section(db, name, digests[name]))[0] or {}
    entries = (
        (await _section(db, "extension_attributes", digests["extension_attributes"]))[1]
        if "extension_attributes" in digests
        else ()
    )
    return contract.Held(sections, {str(entry.body["definitionId"]): entry.body.get("values") or [] for entry in entries})


async def _unless_refused(db: AsyncSession, run: Run | None, read: Awaitable[list[dict]], kept: str) -> list[dict] | None:
    """A list the Macs can be read without, or None when the token may not read it, which the run's log says."""
    try:
        return await read
    except AddigyPermissionRefused as exc:
        await _say(db, run, "warning", f"{exc} {kept}")
        return None


async def _observe_groups(
    db: AsyncSession,
    connection: MdmConnection,
    policies: Mapping[str, str | None] | None,
    aperture_digest: str,
    trigger: str,
    tally: _Tally,
) -> None:
    status = "denied" if policies is None else "observed" if policies else "empty"
    # Addigy has no smart groups, so that half of the catalog is read and empty. `census` is stamped by the reconcile.
    connection.group_catalog_status = {"smart": "empty", "static": status}
    observations = [contract.policy_observation(policy_id, name) for policy_id, name in (policies or {}).items()]
    await _observe(db, connection, SUBJECT_COMPUTER_GROUP, observations, aperture_digest, trigger, tally)


async def _observe(
    db: AsyncSession,
    connection: MdmConnection,
    subject_kind: str,
    observations: Iterable[Observation],
    aperture_digest: str,
    trigger: str,
    tally: _Tally,
) -> None:
    spans = await current_spans(db, connection_id=connection.id, subject_kind=subject_kind)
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
        if result.outcome == "changed" and subject_kind == SUBJECT_COMPUTER_GROUP:
            await derive_and_record(db, connection=connection, observation=observation, result=result, trigger=trigger)
        prefix = "group" if subject_kind == SUBJECT_COMPUTER_GROUP else "ea_definition"
        tally.outcomes[f"{prefix}_{result.outcome}"] += 1
    await db.commit()


async def _take(
    db: AsyncSession,
    connection: MdmConnection,
    client: AddigyClient,
    http: httpx.AsyncClient,
    device: Mapping,
    tally: _Tally,
    *,
    aperture_digest: str,
    trigger: str,
    run: Run | None,
    attributes: Mapping[str, Mapping] | None,
    policies: Mapping[str, str | None],
) -> None:
    """One listed device: its apps, its record, and the failure accounting of one that would not store."""
    agent_id = str(device.get("agentid") or "")
    if not agent_id or agent_id in tally.seen:
        return
    if not client.owns(device):
        tally.foreign.add(agent_id)
        return
    tally.seen.add(agent_id)
    mac = contract.is_mac(device)
    if mac is False:
        return
    # Counted present before it is read: a Mac Addigy lists has not left, whatever becomes of its record.
    tally.macs.append(agent_id)
    if mac is None:
        tally.unidentified += 1
        return
    note_progress()
    tally.devices += 1
    apps = await _apps(client, http, agent_id, device, tally)
    serial = None
    try:
        held = contract.NOTHING_HELD
        if failed := contract.failed_facts(device, attributes or ()):
            tally.facts_failed += failed
            tally.macs_with_failures += 1
            held = await _held(db, connection, agent_id)
        record = contract.to_record(device, apps, attributes=attributes, policies=policies, held=held)
        serial = record["hardware"]["serialNumber"]
        if serial and record["udid"]:
            tally.lineage[(serial, record["udid"])] = agent_id
        observation, view = contract.interpret(record)
        result = await ingest_observation(
            db,
            connection,
            observation,
            view,
            platform=COMPUTER_PLATFORM,
            aperture_digest=aperture_digest,
            trigger=trigger,
        )
    except (RunReclaimed, asyncio.CancelledError):
        raise
    except Exception as exc:
        # One Mac must not end the sweep (#92): what it half wrote is rolled back, and the rest go on.
        tally.failed += 1
        await db.rollback()
        await db.refresh(connection)
        failure = f"{type(exc).__name__}: {error_text(exc)}"[:_FAILURE_ERROR_CHARS]
        logger.warning(
            "device failed; sweep continues",
            extra={"connection_id": connection.id, "addigy_agent_id": agent_id, "error": failure},
        )
        if run is not None:
            await db.refresh(run)
        await _say(
            db, run, "warning", "device failed; sweep continues", addigyAgentId=agent_id, serialNumber=serial, error=failure
        )
        allowed = sweep_failures_allowed(tally.devices)
        if tally.failed > allowed:
            raise SweepFailureThresholdExceeded(
                f"{tally.failed} of {tally.devices} devices failed, over the tolerance of {allowed} (max of "
                f"sweep_failure_max_absolute={settings.sweep_failure_max_absolute}, sweep_failure_max_percent="
                f"{settings.sweep_failure_max_percent}% of devices attempted); stopping rather than going through the rest "
                "of the organization",
                devices_attempted=tally.devices,
                devices_processed=tally.processed,
                devices_failed=tally.failed,
            ) from exc
    else:
        tally.processed += 1
        tally.outcomes[result.outcome] += 1
    if run is not None:
        await beat(db, run)
        if tally.devices % _PROGRESS_EVERY == 0:
            await _say(db, run, "info", "devices processed", deviceCount=tally.devices, outcomes=dict(tally.outcomes))


async def _apps(
    client: AddigyClient, http: httpx.AsyncClient, agent_id: str, device: Mapping, tally: _Tally
) -> list[dict] | None:
    """One Mac's apps, or None when there is no list to record: refused, moving while it was read, or not reported by MDM
    yet. A Mac always has apps, so an empty list is one Addigy does not have, never a Mac with none."""
    if tally.apps_refused:
        return None
    try:
        apps = await client.fetch_apps(http, agent_id)
    except AddigyPermissionRefused:
        tally.apps_refused = True  # the token's, so every other Mac's answer too: ask once
        return None
    except AddigyUnexpected:
        tally.apps_unusable += 1
        return None
    if apps is None:
        tally.apps_unusable += 1
        return None
    if not apps:
        tally.without_apps += 1
        return None
    reported = _when(device.get("agent_audit_date") or device.get("audit_date"))
    listed = max((when for app in apps if (when := _when(app.get("last_updated")))), default=None)
    if reported and listed and reported - listed > _APPS_BEHIND:
        tally.apps_behind += 1
    return apps


def _when(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else None
    except ValueError:
        return None
    return parsed if parsed and parsed.tzinfo else None


async def _close_lines(db: AsyncSession, run: Run | None, client: AddigyClient, tally: _Tally) -> None:
    if tally.apps_refused:
        await _say(db, run, "warning", f"{APPS_REFUSED} Each Mac keeps the app list it had, and nothing was recorded as removed.")
    if tally.without_apps:
        await _say(
            db,
            run,
            "warning",
            f"Addigy has no app list yet for {_macs(tally.without_apps)}, so each keeps the list it had. The list comes "
            "through MDM: in Addigy, check that the Mac is enrolled in MDM and has checked in.",
            macs=tally.without_apps,
        )
    if tally.apps_unusable:
        await _say(
            db,
            run,
            "warning",
            f"Addigy's app list for {_macs(tally.apps_unusable)} failed or changed while it was read, so each keeps the list it "
            "had. The next sweep reads it again; if it repeats, check Addigy's status page.",
            macs=tally.apps_unusable,
        )
    if tally.apps_behind:
        await _say(
            db,
            run,
            "warning",
            f"The app list of {_macs(tally.apps_behind)} is more than {_APPS_BEHIND.days} days older than the rest of its "
            "inventory. MDM refreshes the app list: check that the Mac can reach Apple's push service.",
            macs=tally.apps_behind,
        )
    if tally.facts_failed:
        await _say(
            db,
            run,
            "info",
            f"{tally.facts_failed} fact{'' if tally.facts_failed == 1 else 's'} failed or did not come on "
            f"{_macs(tally.macs_with_failures)}, and each keeps the value it last had. In Addigy, open the Mac's facts to see "
            "which show an error.",
            facts=tally.facts_failed,
            macs=tally.macs_with_failures,
        )
    if tally.unidentified:
        await _say(
            db,
            run,
            "warning",
            f"{_macs(tally.unidentified, 'device')} not recorded: Addigy does not know the model yet, so LoonInspect cannot "
            "tell whether it is a Mac. It is read once the device has reported to Addigy.",
            devices=tally.unidentified,
        )
    if tally.foreign:
        await _say(
            db,
            run,
            "warning",
            f"Addigy listed {_macs(len(tally.foreign), 'device')} of another organization, and none was recorded. This "
            f"connection reads organization {client.organization_id} only; add a connection for each other organization.",
            devices=len(tally.foreign),
        )
    await _say(
        db,
        run,
        "info",
        "sweep complete",
        deviceCount=tally.devices,
        otherDevices=len(tally.seen) - len(tally.macs),
        outcomes=dict(tally.outcomes),
        requests=client.request_count,
        **({"devicesFailed": tally.failed} if tally.failed else {}),
    )


def _macs(count: int, noun: str = "Mac") -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


async def _say(db: AsyncSession, run: Run | None, level: str, message: str, **fields: object) -> None:
    if run is not None:
        await run_log(db, run, level, message, **fields)
