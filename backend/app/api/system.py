from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import participation
from app.core.ai import AI_SHARE_TIER
from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.config import settings
from app.core.database import get_db
from app.core.exclusion_candidates import build_candidates
from app.core.permissions import Permission
from app.core.sharing import (
    ExchangeRefused,
    build_exchange_request,
    get_or_create_settings,
    remember_tier,
    send_exchange_now,
)
from app.core.storage import measure_storage
from app.core.update_check import disclosed, dismiss_notice, read_update_status
from app.core.version import get_app_version, get_mac_app_identity
from app.models.schema import ShareLog
from app.schemas.system import (
    DataSharingOut,
    DataSharingUpdate,
    ExclusionCandidatesOut,
    SendExchangeIn,
    SendExchangeOut,
    ShareLogEntryOut,
    StorageOut,
    UpdateStatusOut,
    VersionOut,
)

router = APIRouter(prefix="/api/system", tags=["system"])

# A test stands in for the collector by setting this; production leaves it None.
transport_override: httpx.AsyncBaseTransport | None = None


@router.get("/version", response_model=VersionOut)
async def version() -> VersionOut:
    """The build this instance is running. Authenticated but unprivileged: anyone who
    can sign in should be able to answer "what am I running?" when they file a bug.
    Behind-ness stays behind SYSTEM_READ below — that is the sensitive half."""
    app_version, app_build = get_mac_app_identity() if settings.instance_kind == "mac-app" else (None, None)
    return VersionOut(version=get_app_version(), kind=settings.instance_kind, app_version=app_version, app_build=app_build)


@router.get(
    "/update-status",
    response_model=UpdateStatusOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def update_status(db: AsyncSession = Depends(get_db)) -> UpdateStatusOut:
    """Whether this build lacks the latest published release (#407) — a release, not
    `main`, which is staging. Authenticated on purpose: the sign-in page must not
    advertise that an instance is behind. When the check cannot answer, `reason` says
    why, for the Updates block on Settings > Support. It also says what the check sends
    and to whom (#819): who is asked, the body the last check sent and the one the next
    would carry, when that is owed, and whether the once-only notice is pending. All of
    it is read from the stored check and the database: this route asks no one."""
    status = await read_update_status(db)
    return UpdateStatusOut(
        enabled=status.enabled,
        current_version=status.current_version,
        update_available=status.update_available,
        latest_sha=status.latest_sha,
        checked_at=status.checked_at,
        latest_tag=status.latest_tag,
        release_url=status.release_url,
        reason=status.reason,
        **await disclosed(db, datetime.now(UTC)),
    )


@router.post(
    "/update-status/dismiss-notice",
    response_model=UpdateStatusOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def dismiss_update_notice(db: AsyncSession = Depends(get_db)) -> UpdateStatusOut:
    """Dismiss, for good, the once-only notice that the update check now asks LoonSec
    and is counted (#819; `noticePending`). The notice is the instance's, so this is for
    every administrator. SYSTEM_WRITE, like the sharing choices beside it, and audited
    with whether this call cleared it: a second call changes nothing and answers the same."""
    cleared = await dismiss_notice(db)
    audit(AuditAction.UPDATE_NOTICE_DISMISSED, target_type="update_check", cleared=cleared)
    return await update_status(db)


async def _sharing_out(db: AsyncSession, row) -> DataSharingOut:
    # AI-inference rows share the log but are not exchanges; "last exchange" must
    # not start reporting an inference call as one.
    last = (
        await db.execute(select(ShareLog).where(ShareLog.tier != AI_SHARE_TIER).order_by(desc(ShareLog.occurred_at)).limit(1))
    ).scalar_one_or_none()
    return DataSharingOut(
        tier=row.tier,
        submission_uuid=str(row.submission_uuid),
        exclude_globs=list(row.exclude_globs or []),
        env_disabled=not settings.community_sharing,
        ai_inference=row.ai_inference,
        last_exchange_at=last.occurred_at if last else None,
        last_exchange_outcome=last.outcome if last else None,
        last_exchange_reveals_shed=bool(last.reveals_shed) if last else False,
        last_exchange_promotions_shed=bool(last.promotions_shed) if last else False,
        last_exchange_error=last.error if last else None,
        participation=participation.summary(row),
    )


@router.get(
    "/storage",
    response_model=StorageOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def storage(db: AsyncSession = Depends(get_db)) -> StorageOut:
    """What the database holds, table by table, and the clock each one is on (#786): sizes and
    row estimates as Postgres holds them for this database, every tenant in it, beside the
    retention setting in force. SYSTEM_READ, like the update status: how big an instance is, is
    the operator's question. Reads only; nothing here purges or vacuums."""
    return await measure_storage(db)


@router.get(
    "/data-sharing",
    response_model=DataSharingOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def get_data_sharing(db: AsyncSession = Depends(get_db)) -> DataSharingOut:
    return await _sharing_out(db, await get_or_create_settings(db))


@router.put(
    "/data-sharing",
    response_model=DataSharingOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def update_data_sharing(payload: DataSharingUpdate, db: AsyncSession = Depends(get_db)) -> DataSharingOut:
    """Persisted even while COMMUNITY_SHARING=false: the env override wins at
    exchange time, but an operator's recorded choice should survive the override
    being lifted rather than silently resetting.

    Turning sharing off marks a held contribution receipt for withdrawal in the same
    transaction (#622): uploads stop here at once, and the scheduler withdraws it."""
    await get_or_create_settings(db)
    # Locked, so an exchange finishing now cannot store a receipt this change never sees.
    row = await participation.locked_row(db)
    previous_tier = row.tier
    if payload.tier is not None:
        row.tier = payload.tier.value
    if previous_tier != "off" and row.tier == "off":
        participation.mark_withdrawal(row)
    if payload.exclude_globs is not None:
        row.exclude_globs = [g.strip() for g in payload.exclude_globs if g.strip()]
    if payload.ai_inference is not None:
        row.ai_inference = payload.ai_inference
    row.updated_at = datetime.now(UTC)
    await db.commit()
    # A tier changed here takes effect on the next page, not at tomorrow's exchange: the
    # corpus gate reads a per-tenant cache and this is one of the two places it moves
    # (#248, docs/vulnerabilities.md §8).
    remember_tier(row)

    audit(
        AuditAction.SHARING_SETTINGS_UPDATED,
        target_type="data_sharing",
        tier=row.tier,
        exclude_glob_count=len(row.exclude_globs or []),
        ai_inference=row.ai_inference,
    )
    return await _sharing_out(db, row)


@router.post(
    "/data-sharing/reset-uuid",
    response_model=DataSharingOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def reset_submission_uuid(db: AsyncSession = Depends(get_db)) -> DataSharingOut:
    """The disclosure page promises the pseudonymous identity is resettable; this is
    that promise. The old UUID's snapshots age out server-side on their own; its
    contribution receipts are withdrawn before the new identity uploads (#622)."""
    await get_or_create_settings(db)
    row = await participation.locked_row(db)
    row.submission_uuid = uuid.uuid4()
    participation.mark_withdrawal(row)
    row.updated_at = datetime.now(UTC)
    await db.commit()

    audit(AuditAction.SHARING_UUID_RESET, target_type="data_sharing")
    return await _sharing_out(db, row)


@router.get(
    "/data-sharing/preview",
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def preview_exchange(db: AsyncSession = Depends(get_db)) -> dict:
    """The literal next exchange request, from live data, through the same builder
    the exchange job uses — the preview cannot drift from the wire."""
    row = await get_or_create_settings(db)
    return await build_exchange_request(db, row)


@router.get(
    "/data-sharing/exclusion-candidates",
    response_model=ExclusionCandidatesOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def exclusion_candidates(
    glob: Annotated[list[str] | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> ExclusionCandidatesOut:
    """Bundle IDs no public source here knows, and what each glob matches (#483).

    Read-only and modelless, so it sits behind SYSTEM_READ beside the preview rather than
    behind the AI flag; accepting a suggestion is a separate call to the audited PUT above.
    `glob` repeated is the box as it is being typed — omitted, the stored list answers.
    """
    row = await get_or_create_settings(db)
    return await build_candidates(db, glob if glob is not None else list(row.exclude_globs or []))


@router.post(
    "/data-sharing/send",
    response_model=SendExchangeOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def send_exchange(db: AsyncSession = Depends(get_db), expected: SendExchangeIn | None = None) -> SendExchangeOut:
    """Send now (#408): this organization's exchange, immediately, through the code path
    the daily one uses, answered with the share-log row it wrote — the preview shows the
    future, this shows what just left.

    SYSTEM_WRITE, like the tier and the UUID reset: sending off the box is an
    administrator's decision, while seeing what would go stays SYSTEM_READ. A failed
    exchange is still a 200 — the row is the answer and its `error` says what went wrong.
    A 409 is a refusal before anything was attempted (the environment override, an off
    tier, an exchange already running or a change to the supplied tier or exclusions).
    The optional request body checks the saved settings without changing them.
    """
    try:
        check = (expected.tier.value, expected.exclude_globs) if expected is not None else None
        row = await send_exchange_now(db, expected=check, transport=transport_override)
    except ExchangeRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    audit(
        AuditAction.SHARING_EXCHANGE_SENT,
        outcome="success" if row.outcome == "sent" else "failure",
        target_type="data_sharing",
        tier=row.tier,
        endpoint=row.endpoint,
        exchange_outcome=row.outcome,
    )
    return SendExchangeOut(
        exchange=ShareLogEntryOut.model_validate(row),
        settings=await _sharing_out(db, await get_or_create_settings(db)),
    )


@router.get(
    "/share-log",
    # Response, not PlainTextResponse: the endpoint builds its own response, so the class only
    # decides what /openapi.json says, and the 200 below names the media type that is served.
    response_class=Response,
    responses={200: {"content": {"application/x-ndjson": {"schema": {"type": "string"}}}}},
    dependencies=[Depends(require(Permission.AUDIT_READ))],
)
async def download_share_log(
    days: int = Query(default=90, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    """The share log as NDJSON — byte-accurate history of what left this tenant.
    AUDIT_READ on purpose: the auditor role exists precisely for "prove to me what
    this thing does", and nothing in here is secret (it already left)."""
    import json

    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        (await db.execute(select(ShareLog).where(ShareLog.occurred_at >= since).order_by(ShareLog.occurred_at))).scalars().all()
    )
    lines = [
        json.dumps(
            {
                "occurredAt": row.occurred_at.isoformat(),
                "tier": row.tier,
                # scheduled | manual on exchange rows (#408); null on AI rows, which are
                # not exchanges. Two rows on one day are how a Send now reads here.
                "trigger": row.trigger,
                "endpoint": row.endpoint,
                "outcome": row.outcome,
                "payload": row.payload,
                # True = the 413 path ran, so `payload` above is a superset of the body
                # the server accepted: its reveals never left. The auditor's question
                # ("exactly what left the box") needs this beside the payload, not a
                # rewritten payload — see docs/data-sharing.md, "The share log".
                "revealsShed": row.reveals_shed,
                # The same for promoted applications (#793): true = `payload`'s `promotions`
                # array was dropped to a 413 and did not leave.
                "promotionsShed": row.promotions_shed,
                "revealRequests": row.reveal_requests,
                "error": row.error,
            },
            separators=(",", ":"),
        )
        for row in rows
    ]
    return PlainTextResponse(
        "\n".join(lines) + ("\n" if lines else ""),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="share-log.ndjson"'},
    )
