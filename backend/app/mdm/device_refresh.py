"""A bounded, manual Jamf read for one device, through the normal ingestion pipeline."""

import asyncio
import logging
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import collecting_departures
from app.core.diagnostics import cause_without_text, database_error_message
from app.core.runs import LOCK_DEVICE_REFRESH, TRIGGER_MANUAL, acquire, beat, entered, finish
from app.core.vuln_library import read_tenant_tier
from app.core.vuln_selection import CorpusSelectionRefused
from app.mdm.census import _log_collapsed_departures
from app.mdm.concurrency import IngestBusy
from app.mdm.credentials import CredentialUnusable
from app.mdm.factory import (
    get_mdm_client,
    log_unanswered_sections,
    network_cause,
    read_computer,
    refresh_failure,
    refused_read_sentences,
)
from app.mdm.service import ingest_computer, webhook_scope
from app.models.schema import MdmConnection, Run
from app.observations.ledger import ensure_aperture

logger = logging.getLogger(__name__)


class DeviceRefreshError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


async def refresh_device(db: AsyncSession, connection: MdmConnection, external_id: str, *, actor_label: str) -> dict:
    """Fetch exactly one computer under the connection's targeted-read aperture.

    The refresh has its own run class, so it cannot advance the full-fleet census or
    last-sweep stamp. One refresh per connection is allowed at a time; a competing
    request is refused rather than claiming another device's refresh as its own.
    """
    connection_id = connection.id  # read now: the handler's rollback expires the row (#125)
    acquisition = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_REFRESH, actor_label=actor_label)
    if not acquisition.started:
        raise DeviceRefreshError(409, "Another device update is running on this connection. Try again when it finishes.")
    run = acquisition.run
    job_id = run.id
    async with entered(run), collecting_departures() as collapsed:
        try:
            async with asyncio.timeout(60):
                await read_tenant_tier(db)
                sections, quarantine = await webhook_scope(db, connection)
                client = get_mdm_client(connection)
                await db.commit()
                async with client.http() as http:
                    aperture, raw = await read_computer(
                        client, http, quote(external_id, safe=""), sections=sections, quarantine=quarantine
                    )
                if str(raw.get("id", "")) != external_id:
                    raise DeviceRefreshError(502, "Jamf returned a different computer. No inventory was updated.")
                await beat(db, run)
                aperture_digest = await ensure_aperture(db, connection_id=connection.id, aperture=aperture)
                result = await ingest_computer(
                    db,
                    connection,
                    raw,
                    aperture_digest=aperture_digest,
                    trigger=TRIGGER_MANUAL,
                    sections=sections,
                    quarantined_extension_attributes=quarantine,
                )
                await _log_collapsed_departures(db, run, collapsed)
                await log_unanswered_sections(db, run, raw, sections)
        except asyncio.CancelledError:
            await db.rollback()
            reloaded = await db.get(Run, job_id)
            if reloaded is not None:
                await finish(
                    db,
                    reloaded,
                    ok=False,
                    device_count=1,
                    devices_failed=1,
                    error="The device update was interrupted. Retry the read.",
                )
            raise
        except Exception as exc:
            cause = cause_without_text(exc) if isinstance(exc, TimeoutError) else network_cause(exc)
            if isinstance(exc, DeviceRefreshError):
                error = exc
            elif isinstance(exc, TimeoutError):
                error = DeviceRefreshError(504, "Jamf did not finish the device update within 60 seconds. Try again.")
            elif isinstance(exc, CredentialUnusable):
                # Its own sentence, as a sweep records it: it names the connection and what to change, and the day's one
                # alarm is found by this text. A Base URL no save would accept (`BaseUrlRefused`) is one of these.
                error = DeviceRefreshError(409, str(exc))
            elif isinstance(exc, CorpusSelectionRefused):
                # Not Jamf's: the selected intelligence this read binds first (#932). Its own
                # sentence and status, as every other route answers it.
                error = DeviceRefreshError(503, str(exc))
            elif said := refresh_failure(exc, jamf_id=external_id):
                error = DeviceRefreshError(502, said)
            elif isinstance(exc, IngestBusy):
                error = DeviceRefreshError(502, str(exc))
            elif said := database_error_message(exc):
                error = DeviceRefreshError(502, said)
            else:
                cause = cause_without_text(exc)
                error = DeviceRefreshError(
                    502,
                    f"LoonInspect could not update this device ({type(exc).__name__}). Try again; if it repeats, the container "
                    f"log holds the cause beside this run's ID, {job_id}.",
                )
            # The answer and the run carry the sentence. The log repeats it and adds the cause where the sentence cannot
            # hold it: a network failure, what the time limit cut short, or a failure nobody named (#1267). Never a
            # traceback, whose last line is the exception's own text (`cause_without_text`).
            logger.warning(
                "Update this device failed: %s",
                error,
                extra={"connection_id": connection_id, "run_id": str(job_id), "jamf_id": external_id, "cause": cause},
            )
            await db.rollback()
            reloaded = await db.get(Run, job_id)
            if reloaded is not None:
                await finish(
                    db,
                    reloaded,
                    ok=False,
                    device_count=1,
                    devices_failed=1,
                    error=str(error),
                    # The same on every press until a person changes it (#393).
                    standing=isinstance(exc, CredentialUnusable) or bool(refused_read_sentences(exc)),
                    also_said_as=refused_read_sentences(exc),
                )
            if error is exc:
                raise
            raise error from exc
        await finish(db, run, ok=True, device_count=1, devices_processed=1, observations={result.outcome: 1})
        return {"jobId": str(job_id), "outcome": result.outcome}
