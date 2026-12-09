from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import AuditAction, audit
from app.core.auth import Principal, current_principal, require
from app.core.database import get_db
from app.core.egress import (
    BlockedDestinationUrl,
    destination_for_log,
    refuse_destination_resolution,
    validate_destination_url,
)
from app.core.outbox import dead_letter_expires_at, redrive_failed, send_test_event
from app.core.permissions import Permission
from app.core.posture import outbox_failed_window_where
from app.models.schema import Destination, EventOutbox, OutboxDelivery
from app.schemas.destinations import (
    DestinationCreate,
    DestinationOut,
    DestinationRedriveOut,
    DestinationTestOut,
    DestinationUpdate,
    resolve_auth_type,
)

router = APIRouter(prefix="/api/destinations", tags=["destinations"])


async def _health(db: AsyncSession, destination_ids: list[int]) -> dict[int, dict]:
    """Per-destination delivery health, in two grouped queries rather than N+1.

    `outbox_deliveries.last_error` carries the delivery status and next check. New
    attempts withhold upstream response text and raw exception strings, which can echo
    credentials or inventory. Older persisted errors are not rewritten by this read.

    The dead-letter deadline and the 24-hour window ride that first query rather than adding
    one each: both are aggregates of the rows it already groups, and the group is split by
    status, so the `failed` group carries them. The join is to the event because the deadline
    is the *event's* age — the purge keeps the event, and the delivery goes with it. It drops
    no delivery from the counts it already served: `outbox_event_id` is a non-null foreign key,
    and the purge deletes deliveries before the events they hang off.
    """
    if not destination_ids:
        return {}

    now = datetime.now(UTC)
    counts = await db.execute(
        select(
            OutboxDelivery.destination_id,
            OutboxDelivery.status,
            func.count(),
            func.min(EventOutbox.created_at),
            func.count().filter(outbox_failed_window_where(now)),
        )
        .join(EventOutbox, EventOutbox.id == OutboxDelivery.outbox_event_id)
        .where(OutboxDelivery.destination_id.in_(destination_ids))
        .group_by(OutboxDelivery.destination_id, OutboxDelivery.status)
    )
    health: dict[int, dict] = {
        i: {"last_error": None, "pending_count": 0, "failed_count": 0, "failed_24h": 0, "dead_letter_oldest_expires_at": None}
        for i in destination_ids
    }
    for destination_id, status_value, count, oldest_produced_at, failed_in_window in counts:
        if status_value == "pending":
            health[destination_id]["pending_count"] = count
        elif status_value == "failed":
            health[destination_id]["failed_count"] = count
            health[destination_id]["failed_24h"] = failed_in_window
            # The oldest governs: its event is the first the purge stops protecting.
            health[destination_id]["dead_letter_oldest_expires_at"] = dead_letter_expires_at(oldest_produced_at)

    # The most recent error per destination: one row each, newest attempt first.
    latest = await db.execute(
        select(OutboxDelivery.destination_id, OutboxDelivery.last_error)
        .where(
            OutboxDelivery.destination_id.in_(destination_ids),
            OutboxDelivery.last_error.is_not(None),
        )
        .distinct(OutboxDelivery.destination_id)
        .order_by(OutboxDelivery.destination_id, OutboxDelivery.last_attempted_at.desc())
    )
    for destination_id, last_error in latest:
        health[destination_id]["last_error"] = last_error
    return health


# Stands for a path and query that were left out of a URL.
_WITHHELD = "/…"


def _url_for(url: str, principal: Principal) -> str:
    """A path or query can be the credential (a webhook's ingest ID), so the whole URL goes
    only to a caller who may use stored credentials. Everyone else gets where it sends."""
    if Permission.CONNECTION_CREDENTIAL_READ in principal.permissions:
        return url
    parts = urlsplit(url)
    if parts.path in ("", "/") and not parts.query:
        return url
    return destination_for_log(url) + _WITHHELD


def _to_out(destination: Destination, principal: Principal, health: dict | None = None) -> DestinationOut:
    return DestinationOut(
        id=destination.id,
        name=destination.name,
        type=destination.type,
        url=_url_for(destination.url, principal),
        allow_insecure_http=destination.allow_insecure_http,
        auth_type=destination.auth_type,
        auth_header_name=destination.auth_header_name,
        elastic_index=destination.elastic_index,
        has_secret=bool(destination.auth_secret_encrypted),
        enabled=destination.enabled,
        subscribed_events=destination.subscribed_events,
        last_error=(health or {}).get("last_error"),
        pending_count=(health or {}).get("pending_count", 0),
        failed_count=(health or {}).get("failed_count", 0),
        failed_24h=(health or {}).get("failed_24h", 0),
        dead_letter_oldest_expires_at=(health or {}).get("dead_letter_oldest_expires_at"),
        last_success_at=destination.last_success_at,
        last_failure_at=destination.last_failure_at,
        created_at=destination.created_at,
        updated_at=destination.updated_at,
    )


async def _refuse_blocked_destination(url: str) -> None:
    """The half of the egress rule that needs an event loop (app.core.egress, #131).
    Scheme, shape and literal addresses are settled in the schema, where they bind the
    row; what a hostname resolves to is judged here, on the two routes that write the
    column — and again by the outbox at delivery, which is what covers a row stored
    before the rule."""
    try:
        await refuse_destination_resolution(url)
    except BlockedDestinationUrl as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


async def _get_or_404(db: AsyncSession, destination_id: int, *, for_update: bool = False) -> Destination:
    """The row, or a 404. `for_update` locks it until the request's transaction ends, for an
    edit whose judgement depends on what the row holds (see `update_destination`)."""
    if for_update:
        # NO KEY UPDATE: an edit changes no key column of this table, and the weaker lock
        # leaves a fan-out inserting this destination's deliveries (KEY SHARE) unblocked.
        destination = await db.get(Destination, destination_id, with_for_update={"key_share": True}, populate_existing=True)
    else:
        destination = await db.get(Destination, destination_id)
    if destination is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination not found")
    return destination


def _secret_must_go(destination: Destination, data: dict) -> bool:
    """A stored secret is only ever sent to the URL it was saved against, as for an MDM
    connection (#132). Moving the URL without the secret is refused while the destination
    would go on sending it, and drops it when it would not (authType none), so that turning
    authentication back on cannot send an old secret to the new place."""
    moved = "url" in data and data["url"] != destination.url
    if not moved or not destination.auth_secret_encrypted or data.get("auth_secret"):
        return False
    if data.get("auth_type", destination.auth_type) == "none":
        return True

    audit(
        AuditAction.DESTINATION_UPDATED,
        outcome="refused",
        target_type="destination",
        target_id=destination.id,
        name=destination.name,
        url=destination_for_log(data["url"]),
        reason="url_moved_without_secret",
    )
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            "Changing this destination's URL requires re-entering its authSecret. The stored secret is "
            "only ever sent to the URL it was saved against."
        ),
    )


@router.get("", response_model=list[DestinationOut], dependencies=[Depends(require(Permission.DESTINATION_READ))])
async def list_destinations(
    principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> list[DestinationOut]:
    result = await db.execute(select(Destination).order_by(Destination.id))
    destinations = list(result.scalars().all())
    health = await _health(db, [d.id for d in destinations])
    return [_to_out(d, principal, health.get(d.id)) for d in destinations]


@router.post(
    "",
    response_model=DestinationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def create_destination(
    payload: DestinationCreate, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> DestinationOut:
    await _refuse_blocked_destination(payload.url)
    destination = Destination(
        name=payload.name,
        type=payload.type,
        url=payload.url,
        allow_insecure_http=payload.allow_insecure_http,
        auth_type=payload.auth_type,
        auth_header_name=payload.auth_header_name,
        auth_secret_encrypted=payload.auth_secret,
        elastic_index=payload.elastic_index,
        enabled=payload.enabled,
        subscribed_events=payload.subscribed_events,
    )
    db.add(destination)
    await db.commit()
    await db.refresh(destination)

    audit(
        AuditAction.DESTINATION_CREATED,
        target_type="destination",
        target_id=destination.id,
        name=destination.name,
        type=destination.type,
        url=destination_for_log(destination.url),
    )
    return _to_out(destination, principal)


@router.patch(
    "/{destination_id}",
    response_model=DestinationOut,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def update_destination(
    destination_id: int,
    payload: DestinationUpdate,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> DestinationOut:
    # Locked until the commit, so `_secret_must_go` judges the row this edit writes. Read
    # unlocked, an edit moving the URL of a destination that held no secret could pass,
    # wait on the destination check below while another edit gave the destination a secret,
    # and then write only its URL: the new secret went to the moved URL. Locked, the second
    # edit waits for the first and is judged on what it left. The lock spans that one
    # await, which app.core.egress bounds at two seconds.
    destination = await _get_or_404(db, destination_id, for_update=True)
    data = payload.model_dump(exclude_unset=True)

    # `type` is immutable, so only here is the pairing knowable. Without this an
    # operator could PATCH a working splunk_hec destination to authType "none" and
    # silently stop every delivery it makes.
    if "auth_type" in data:
        try:
            data["auth_type"] = resolve_auth_type(destination.type, data["auth_type"])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if (data.get("url") or "").endswith(_WITHHELD):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This URL was shortened when it was shown to you. Send the full URL, or leave url out.",
        )
    if "url" in data or "allow_insecure_http" in data:
        try:
            url = validate_destination_url(
                data.get("url", destination.url) or "",
                allow_insecure=data.get("allow_insecure_http", destination.allow_insecure_http),
            )
        except BlockedDestinationUrl as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        await _refuse_blocked_destination(url)
        if "url" in data:
            data["url"] = url
    if _secret_must_go(destination, data):
        destination.auth_secret_encrypted = None
    if "allow_insecure_http" in data:
        destination.allow_insecure_http = data["allow_insecure_http"]

    if "name" in data:
        destination.name = data["name"]
    if "url" in data:
        destination.url = data["url"]
    if "auth_type" in data:
        destination.auth_type = data["auth_type"]
    if "auth_header_name" in data:
        destination.auth_header_name = data["auth_header_name"]
    if data.get("auth_secret"):
        destination.auth_secret_encrypted = data["auth_secret"]
    if "elastic_index" in data:
        destination.elastic_index = data["elastic_index"]
    if "enabled" in data:
        destination.enabled = data["enabled"]
    if "subscribed_events" in data:
        destination.subscribed_events = data["subscribed_events"]

    await db.commit()
    await db.refresh(destination)

    audit(
        AuditAction.DESTINATION_UPDATED,
        target_type="destination",
        target_id=destination.id,
        changed=sorted(k for k in data if k != "auth_secret"),
        # Where it sends now; the origin only, the path and query can carry a credential.
        url=destination_for_log(destination.url),
        secret_rotated=bool(data.get("auth_secret")),
    )
    return _to_out(destination, principal)


@router.post(
    "/{destination_id}/test",
    response_model=DestinationTestOut,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def test_destination(destination_id: int, db: AsyncSession = Depends(get_db)) -> DestinationTestOut:
    """Send one synthetic event down the real delivery path and report what came back.

    Closes the setup loop. Before this the only way to learn whether a destination was
    configured correctly was to wait for a sweep, watch nothing arrive in the SIEM, and
    open psql — the product offered no way to prove delivery worked, and the onboarding
    page's own headline is "Get your fleet into Splunk".

    Always 200: the upstream verdict is the payload, not the status of this call. A
    refused delivery is a successful test that reports a refusal.
    """
    destination = await _get_or_404(db, destination_id)
    outcome = await send_test_event(destination)

    audit(
        AuditAction.DESTINATION_UPDATED,
        target_type="destination",
        target_id=destination.id,
        tested=True,
        delivered=outcome.ok,
    )
    if outcome.ok:
        return DestinationTestOut(
            ok=True, detail="Delivered. The destination accepted a test event.", status_code=outcome.status_code
        )
    return DestinationTestOut(
        ok=False,
        detail=outcome.error or "Delivery failed with no detail from the destination.",
        status_code=outcome.status_code,
    )


@router.post(
    "/{destination_id}/redrive",
    response_model=DestinationRedriveOut,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def redrive_destination(destination_id: int, db: AsyncSession = Depends(get_db)) -> DestinationRedriveOut:
    """Return this destination's dead letters to the queue (#91).

    A delivery that spent its ten attempts stays `failed` until an operator says
    otherwise; this is the saying. Every failed delivery for the destination becomes
    pending, due now, with a fresh attempt budget, and the next delivery ticks drain it
    behind whatever is already due. Delivery is at-least-once, so events the destination
    did receive before its outage arrive again: on Splunk, `deviceMeta.eventID` is stable
    across a re-send and is the dedup key (docs/splunk-setup.md §7).

    What it cannot do: re-send an event the purge has already taken. Dead letters are
    kept for `dead_letter_retention_days` (30 by default); an outage left unattended
    longer than that is a gap only a re-emit of current state can close.
    """
    destination = await _get_or_404(db, destination_id)
    redriven = await redrive_failed(db, destination.id)
    await db.commit()

    audit(
        AuditAction.DESTINATION_REDRIVEN,
        target_type="destination",
        target_id=destination.id,
        name=destination.name,
        redriven=redriven,
    )
    return DestinationRedriveOut(redriven=redriven)


@router.delete(
    "/{destination_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def delete_destination(destination_id: int, db: AsyncSession = Depends(get_db)) -> None:
    destination = await _get_or_404(db, destination_id)
    name = destination.name

    # Cascade pending deliveries so a deleted destination stops being retried — the
    # worker also handles a vanished destination defensively, but there's no reason to
    # leave dead rows sitting in the table.
    await db.execute(delete(OutboxDelivery).where(OutboxDelivery.destination_id == destination_id))
    await db.delete(destination)
    await db.commit()

    audit(AuditAction.DESTINATION_DELETED, target_type="destination", target_id=destination_id, name=name)
