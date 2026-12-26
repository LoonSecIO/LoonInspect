"""One computer from Jamf (#1245): the webhook that names it, the read by its Jamf ID, and what a failed read says.

A webhook (app.api.webhooks, app.mdm.service.ingest_webhook) and **Update this device** (app.mdm.device_refresh) each
read a single computer. They reach these through app.mdm.factory and import nothing from app.mdm.jamf for it. The run,
its time limit, the write lock and the ledger stay with them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.mdm.jamf.client import (
    REACTIVE_WEBHOOK_EVENTS,
    JamfClient,
    JamfWebhookEvent,
    normalize_computer,
    parse_webhook_event,
)
from app.mdm.jamf.contract import V0_SECTIONS, canonicalize_computer, with_extension_attribute_carriers
from app.mdm.jamf.errors import (
    WEBHOOK_COMPUTER,
    computer_read_error,
    fetch_error,
    refused_read_error,
    refused_value_error,
)
from app.mdm.jamf.inventory import capture_aperture, log_unanswered, note_unanswered
from app.models.schema import Run
from app.observations.contract import Aperture, Observation
from app.schemas.payload import NormalizedDevice

# The name these lines were logged under before they moved here (#1245): a log search on it still finds them.
logger = logging.getLogger("app.mdm.service")


def warrants_a_read(payload: dict) -> bool:
    """Whether this webhook names a computer to read, for a caller that must know before it takes a slot. Says nothing."""
    event = parse_webhook_event(payload)
    return event.event_name in REACTIVE_WEBHOOK_EVENTS and event.jamf_id is not None


def event_to_read(payload: dict, *, connection_id: int) -> JamfWebhookEvent | None:
    """The event, when it names a computer to read. None when it does not, with a log line that says which kind of
    nothing it was."""
    event = parse_webhook_event(payload)
    if event.event_name not in REACTIVE_WEBHOOK_EVENTS:
        # Dropped by name, not by accident: a ComputerCheckIn is a heartbeat times
        # the whole fleet, and reacting would mint a run and burn three API reads
        # per heartbeat (#76). Nothing has been fetched, no client has been built and no
        # run row exists yet — so this drop is free even on a connection whose stored
        # credential is unusable (#477).
        logger.info(
            "jamf webhook event does not warrant a fetch; dropped by design",
            extra={"connection_id": connection_id, "event": event.event_name, "jamf_id": event.jamf_id},
        )
        return None
    if event.jamf_id is None:
        logger.info(
            "jamf webhook carried a rejected computer id; check the sender's id format"
            if event.id_present
            else "jamf webhook carried no computer id; nothing to ingest",
            extra={
                "connection_id": connection_id,
                "event": event.event_name,
                "id_present": event.id_present,
                "id_type": event.id_type,
                "id_length": event.id_length,
            },
        )
        return None
    return event


def sections_to_read(sections: Iterable[str] | None) -> tuple[str, ...]:
    """The sections one computer is read under: a webhook collection's own, or the whole contract when it names none."""
    if not sections:
        return tuple(V0_SECTIONS)
    # Closed for the same reason sweep_jamf_connection closes the sweep's (#197).
    return with_extension_attribute_carriers(sections)


async def read_computer(
    client: JamfClient, http: httpx.AsyncClient, jamf_id: str, *, sections: Sequence[str], quarantine: Iterable[str]
) -> tuple[Aperture, dict]:
    """The computer's whole record by its Jamf ID, and the aperture it was read under."""
    aperture = await capture_aperture(client, http, sections=sections, quarantined_extension_attributes=quarantine)
    return aperture, await client.fetch_computer_detail(http, jamf_id)


def interpret_computer(
    raw: dict, sections: Sequence[str], quarantined_extension_attributes: Iterable[str]
) -> tuple[Observation, Callable[[], NormalizedDevice]]:
    """The two readings of one raw record: the observation the ledger hashes, and the view the current-state tables
    take, built when it is asked for.

    Both under the same sections: the current-state tables must not consume more of the record than the run declared
    it read (#93). And the same quarantine, so a quarantined EA is absent from both layers (#197)."""
    quarantined = tuple(quarantined_extension_attributes)
    return (
        canonicalize_computer(raw, sections, quarantined_extension_attributes=quarantined),
        lambda: normalize_computer(raw, sections, quarantined_extension_attributes=quarantined),
    )


async def log_unanswered_sections(db: AsyncSession, run: Run, raw: dict, sections: Sequence[str]) -> None:
    """One read's version of the sweep's line for a list section Jamf answered without (#1265), and of its line for an
    extension attribute list (#1320)."""
    await log_unanswered(db, run, note_unanswered(None, raw, sections))


def refresh_failure(exc: BaseException, *, jamf_id: str) -> str | None:
    """What a failed update of one computer says when a value of its record or Jamf's answer was the cause, else None."""
    # A value of this Mac's the database would not store: the connection is fine, and a
    # retry reads the same value. Say which value and where in Jamf Pro it is.
    return refused_value_error(exc, jamf_id=jamf_id) or computer_read_error(exc)


def webhook_failure(exc: BaseException, *, jamf_id: str) -> str:
    """The same for a webhook's run, which records every failure under some sentence. A read Jamf Pro refused names
    the privilege the API Role needs, in the words Update this device uses (#1378)."""
    return refused_value_error(exc, jamf_id=jamf_id) or refused_read_error(exc, read=WEBHOOK_COMPUTER) or fetch_error(exc)
