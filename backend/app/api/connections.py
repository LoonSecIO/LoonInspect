"""The MDM connection's HTTP surface: create, test, read, edit, sync, re-emit, delete.

Owns what an operator may do to a connection row and the refusals that go with it — a base URL that
resolves somewhere it may not (app.core.egress), credentials that must be re-entered before that URL
moves, a sync already running (app.core.runs). The work itself is elsewhere: the sweep is
app.mdm.service, what to collect and when is app.api.collections over app.mdm.collections, and the
request and response shapes are app.schemas.connections. The provider enum holds one value today
(#79); a second MDM adds its credential schema and its test call behind this seam, not another router.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import ValidationError
from pydantic.alias_generators import to_camel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import AuditAction, audit
from app.core.auth import Principal, current_principal, require
from app.core.config import settings
from app.core.context import Actor, reset_actor, set_actor
from app.core.database import get_db, session_for_tenant
from app.core.diagnostics import error_text
from app.core.egress import BlockedBaseUrl, refuse_blocked_resolution, validate_mdm_base_url
from app.core.permissions import Permission
from app.core.runs import (
    LOCK_DEVICE_SWEEP,
    LOCK_RE_EMIT,
    STATUS_RUNNING,
    TRIGGER_MANUAL,
    RunReclaimed,
    acquire,
    ends_at_stop,
    entered,
    finish,
)
from app.core.tenancy import reset_tenant_id, set_tenant_id
from app.mdm.collections import ensure_default_collections, run_enabled_collections
from app.mdm.credentials import (
    CREDENTIAL_SCHEMAS,
    credential_fingerprint,
    credential_problem,
    fingerprint_field,
    secret_fields,
)
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.sign_in import SIGN_INS
from app.mdm.reemit import re_emit_connection
from app.mdm.service import set_sync_status, sync_result_kwargs
from app.models.schema import (
    Destination,
    Device,
    DeviceExtensionAttribute,
    InstalledApp,
    MdmConnection,
    MdmSyncState,
    Run,
)
from app.schemas.connections import (
    MdmConnectionCreate,
    MdmConnectionOut,
    MdmConnectionTestRequest,
    MdmConnectionTestResult,
    MdmConnectionUpdate,
    MdmReEmitRequest,
    MdmSyncTriggerResult,
    PatchManagementProvider,
    validate_jamf_specific_fields,
    validate_patch_provider_available,
)
from app.schemas.payload import MdmProvider, SyncStatus

logger = logging.getLogger(__name__)

# The fields a held Jamf sign-in is built from, plus whether the connection is active at
# all: an update touching any of them retires the held sign-in at once (#412).
_SIGN_IN_FIELDS = frozenset({"base_url", "credentials", "user_agent_override", "token_cache_mode", "is_active"})

router = APIRouter(prefix="/api/mdm/connections", tags=["connections"])


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _credentials_dict(conn: MdmConnection) -> dict[str, str]:
    if not conn.credentials_encrypted:
        return {}
    try:
        return json.loads(conn.credentials_encrypted)
    except (json.JSONDecodeError, TypeError):
        return {}


def _same_base_url(supplied: str, stored: str) -> bool:
    """Whether `supplied` names the server the connection already points at.

    Only the trailing slash is normalized away, because that is the one difference
    JamfClient itself erases (`base_url.rstrip("/")`) — two spellings that produce the
    same request. Deliberately no case-folding, no percent-decoding, no host parsing:
    this is a security comparison, an unrecognized-but-equivalent spelling costs the
    admin one re-typed secret, and every cleverer normalization is another place a
    lookalike could be argued equal.
    """
    return supplied.strip().rstrip("/") == stored.strip().rstrip("/")


# How much of an upstream answer may come back to the caller. Small on purpose: 500
# characters is more than every Jamf OAuth error body ("invalid_client" and friends are
# under 100) and far less than a page worth harvesting.
_DETAIL_MAX_CHARS = 500


def _upstream_detail(response: httpx.Response) -> str:
    """What of a rejection may be shown to whoever asked for it.

    Diagnosability is the point of this endpoint — the difference between "401" and
    "401, invalid_client" is the difference between a fixable credential and a ticket —
    but base_url is caller-supplied, so whatever this returns is a read of a server the
    caller chose. app.core.egress decides *where* the request may go; this bounds how
    much of the answer comes back: a JSON body truncated to _DETAIL_MAX_CHARS, and for
    anything else the status, the content type and the size only.

    Rejected: echoing nothing but the status line. It is the airtight answer and it
    makes the one endpoint whose job is diagnosis useless at it. Rejected too: echoing
    any content type up to the cap — an HTML error page from something that is not Jamf
    is exactly the read this must not hand over, and its first 500 characters are the
    part with the server banner in them.
    """
    content_type = response.headers.get("content-type", "")
    status_line = f"HTTP {response.status_code}"
    if "json" not in content_type.split(";")[0].lower():
        return (
            f"{status_line}\nThe response was {content_type or 'of no declared type'}, "
            f"{len(response.content)} bytes. Jamf answers this endpoint with JSON, so the "
            "body is not shown — whatever is at this URL, it is not a Jamf Pro API."
        )
    body = response.text
    if len(body) > _DETAIL_MAX_CHARS:
        body = f"{body[:_DETAIL_MAX_CHARS]}\n[truncated at {_DETAIL_MAX_CHARS} characters]"
    return f"{status_line}\n{body}"


def _validate_credentials(provider: MdmProvider, credentials: dict[str, str]) -> dict[str, str]:
    schema_cls = CREDENTIAL_SCHEMAS.get(provider)
    if schema_cls is None:
        return credentials
    try:
        validated = schema_cls.model_validate(credentials)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return validated.model_dump()


def _normalize_credential_keys(provider: MdmProvider, raw: dict[str, str]) -> dict[str, str]:
    """Map camelCase wire keys (or already-canonical field names) to the schema's
    canonical (snake_case) field names, so merging with stored credentials overwrites
    the same key instead of adding a duplicate under the other casing."""
    schema_cls = CREDENTIAL_SCHEMAS.get(provider)
    if schema_cls is None:
        return raw
    alias_to_name = {(field.alias or name): name for name, field in schema_cls.model_fields.items()}
    return {alias_to_name.get(key, key): value for key, value in raw.items()}


def _to_out(conn: MdmConnection) -> MdmConnectionOut:
    credentials = _credentials_dict(conn)
    return MdmConnectionOut(
        id=conn.id,
        name=conn.name,
        provider=conn.provider,
        base_url=conn.base_url,
        is_active=conn.is_active,
        patch_management_provider=conn.patch_management_provider,
        loonsecio_data_sharing_enabled=conn.loonsecio_data_sharing_enabled,
        credential_fields_set=[to_camel(key) for key, value in credentials.items() if value],
        has_webhook_secret=bool(conn.webhook_secret_encrypted),
        has_loonsecio_license_key=bool(conn.loonsecio_license_key_encrypted),
        user_agent_override=conn.user_agent_override,
        sweep_page_size=conn.sweep_page_size,
        token_cache_mode=conn.token_cache_mode,
        capability_devices=conn.capability_devices,
        capability_users=conn.capability_users,
        capability_webhooks=conn.capability_webhooks,
        capability_jamf_pro=conn.capability_jamf_pro,
        last_successful_auth_at=conn.last_successful_auth_at,
        credentials_rotated_at=conn.credentials_rotated_at,
        credentials_fingerprint=conn.credentials_fingerprint,
        # Validated here rather than remembered anywhere (#393): the sweep's refusal and
        # this row's sentence come out of one function, so the page cannot say a
        # connection is fine while every sweep of it refuses.
        credential_problem=credential_problem(MdmProvider(conn.provider), conn.name, conn.credentials_encrypted),
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


async def _refuse_blocked_destination(base_url: str) -> None:
    """The half of the egress rule that needs an event loop (app.core.egress).

    Scheme, shape and literal addresses are settled in the schema, where they bind the
    row rather than the route. What a *hostname* resolves to cannot be: resolving is
    async, and a pydantic validator is not. So it runs here, on the two routes that
    write the column — the same reason #208's guard is a route-level check rather than
    a schema one.
    """
    try:
        await refuse_blocked_resolution(base_url)
    except BlockedBaseUrl as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _get_or_404(connection_id: int, db: AsyncSession, *, for_update: bool = False) -> MdmConnection:
    """The row, or a 404. `for_update` locks it until the request's transaction ends, for an
    edit whose judgement depends on what the row holds (see `update_connection`)."""
    if for_update:
        connection = await db.get(MdmConnection, connection_id, with_for_update=True, populate_existing=True)
    else:
        connection = await db.get(MdmConnection, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection


@router.post(
    "",
    response_model=MdmConnectionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Permission.CONNECTION_WRITE))],
)
async def create_connection(payload: MdmConnectionCreate, db: AsyncSession = Depends(get_db)) -> MdmConnectionOut:
    await _refuse_blocked_destination(payload.base_url)
    validated_credentials = _validate_credentials(payload.provider, payload.credentials)

    connection = MdmConnection(
        name=payload.name,
        provider=payload.provider.value,
        base_url=payload.base_url,
        is_active=payload.is_active,
        credentials_encrypted=json.dumps(validated_credentials) if validated_credentials else None,
        webhook_secret_encrypted=payload.webhook_secret,
        patch_management_provider=payload.patch_management_provider.value,
        loonsecio_license_key_encrypted=payload.loonsecio_license_key,
        loonsecio_data_sharing_enabled=payload.loonsecio_data_sharing_enabled,
        user_agent_override=payload.user_agent_override,
        sweep_page_size=payload.sweep_page_size,
        token_cache_mode=payload.token_cache_mode,
        capability_devices=payload.capability_devices,
        capability_users=payload.capability_users,
        capability_webhooks=payload.capability_webhooks,
        capability_jamf_pro=payload.capability_jamf_pro,
    )

    fp_field = fingerprint_field(payload.provider)
    if fp_field and validated_credentials.get(fp_field):
        connection.credentials_rotated_at = _utcnow()
        connection.credentials_fingerprint = credential_fingerprint(validated_credentials[fp_field])

    db.add(connection)
    try:
        await db.commit()
    except IntegrityError as exc:
        # Names are unique per tenant (uq_mdm_connection_tenant_name) and nothing checked
        # before this insert, so even a sequential duplicate was a 500 (#134).
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A connection with that name already exists") from exc
    await db.refresh(connection)

    # A connection that observes nothing happen reads as broken: the defaults are real
    # rows — a full device sweep, the group catalog, the webhook scope — visible and
    # editable under the connection (docs/ingest-scheduling.md §3.2).
    if await ensure_default_collections(db, connection):
        await db.commit()

    audit(
        AuditAction.CONNECTION_CREATED,
        target_type="mdm_connection",
        target_id=connection.id,
        name=connection.name,
        provider=connection.provider,
        # Field *names* only. Deliberately not called `credential_fields_set`: redact()
        # matches on "credential" and would blank out the one detail worth keeping.
        #
        # credentials_fingerprint is NOT recorded. It is a truncated hash now (#316),
        # not three characters of the plaintext it used to be, but nothing is gained by
        # a second copy of secret-derived material in a long-lived file on a shared
        # volume: the field names already answer which credentials were set.
        fields_set=sorted(validated_credentials.keys()),
    )
    return _to_out(connection)


# Credential-tier, not write-tier: this exercises the live secret and will fall back
# to the *stored* one when the payload omits it, so it lets the caller use a credential
# they may not be able to see. That's the line CONNECTION_CREDENTIAL_READ draws — and
# the fallback is pinned to the stored base_url, because a credential you may use but
# never read must not be steerable to a host of your choosing (see below).
@router.post(
    "/test",
    response_model=MdmConnectionTestResult,
    dependencies=[Depends(require(Permission.CONNECTION_CREDENTIAL_READ))],
)
async def test_connection(payload: MdmConnectionTestRequest, db: AsyncSession = Depends(get_db)) -> MdmConnectionTestResult:
    existing: MdmConnection | None = None
    if payload.connection_id is not None:
        existing = await db.get(MdmConnection, payload.connection_id)

    # Recorded because it's the case where the caller exercised a credential they were
    # never shown — the reason this endpoint sits behind CONNECTION_CREDENTIAL_READ.
    used_stored_secret = not payload.client_secret

    def _audit_test(outcome: str, **extra: object) -> None:
        audit(
            AuditAction.CONNECTION_TESTED,
            outcome=outcome,
            target_type="mdm_connection",
            target_id=payload.connection_id,
            provider=payload.provider.value,
            # The URL the caller *asked* for, not the one used: on the refusal below
            # that difference is the whole event.
            base_url=payload.base_url,
            used_stored_secret=used_stored_secret,
            **extra,
        )

    # Before the stored secret is so much as read: this endpoint dials whatever it is
    # given and reports what came back, which is a read primitive against anything the
    # container can reach unless the destination is bounded first (#131). Checked
    # against the payload's URL rather than the resolved one because the two can only
    # differ by a trailing slash — the pin below refuses every other difference.
    #
    # A result, not the schema's 422: "why did this fail" is the entire product of this
    # endpoint, and the form renders a 422 as a generic failure.
    try:
        validate_mdm_base_url(payload.base_url)
        await refuse_blocked_resolution(payload.base_url)
    except BlockedBaseUrl as exc:
        _audit_test("refused", reason="blocked_base_url")
        return MdmConnectionTestResult(success=False, message=str(exc))

    client_secret = payload.client_secret
    base_url = payload.base_url

    stored_secret = _credentials_dict(existing).get("client_secret") if existing else None

    if not client_secret and existing is not None and stored_secret:
        # The stored secret goes to the stored URL or it goes nowhere. Accepting the
        # payload's base_url here made this endpoint the read path the product
        # otherwise refuses to have: name an existing connection, omit the secret,
        # point base_url at a listener you control, and the client-credentials POST
        # delivers the secret you were never shown (#132).
        #
        # Rejected: silently substituting the stored URL. That answers "connected" for
        # a URL the admin believes they just tested, which is a worse lie than a
        # refusal. Rejected too: enforcing this in MdmConnectionTestRequest — the rule
        # is "equals the value on that row", and the schema has no row to compare
        # against. A schema-shaped proxy (connectionId and baseUrl are mutually
        # exclusive) would also forbid the legitimate stored-secret-against-stored-URL
        # test the UI actually sends.
        if not _same_base_url(payload.base_url, existing.base_url):
            _audit_test("refused", reason="stored_secret_foreign_base_url")
            return MdmConnectionTestResult(
                success=False,
                message=(
                    "The stored client secret can only be tested against this connection's "
                    "saved URL. Save the new URL first, or enter the client secret to test it."
                ),
            )
        client_secret = stored_secret
        base_url = existing.base_url

    if not client_secret:
        return MdmConnectionTestResult(success=False, message="Enter a client secret to test.")

    user_agent_override = payload.user_agent_override or (existing.user_agent_override if existing else None)
    jamf_client = JamfClient(
        base_url=base_url,
        client_id=payload.client_id,
        client_secret=client_secret,
        user_agent_override=user_agent_override,
    )

    try:
        token_info = await jamf_client.test_connection()
    except httpx.HTTPStatusError as exc:
        _audit_test("failure", reason="rejected", status_code=exc.response.status_code)
        return MdmConnectionTestResult(
            success=False,
            message=f"Jamf rejected the request ({exc.response.status_code}).",
            detail=_upstream_detail(exc.response),
        )
    except httpx.RequestError as exc:
        _audit_test("failure", reason="unreachable")
        return MdmConnectionTestResult(success=False, message=f"Could not reach {base_url}.", detail=str(exc)[:_DETAIL_MAX_CHARS])
    except ValueError:
        # A 200 whose body is not a JSON object — i.e. something that is not Jamf's
        # token endpoint. Before this it left the route as an unhandled JSONDecodeError
        # (or an AttributeError on a JSON array), which is a 500 the operator cannot
        # act on. Nothing of the body is echoed: on the success path there is no error
        # to diagnose, only a URL that is not what the admin thinks it is.
        _audit_test("failure", reason="not_a_token_response")
        return MdmConnectionTestResult(
            success=False,
            message=f"{base_url} answered, but not with a Jamf token response.",
        )

    if existing is not None:
        existing.last_successful_auth_at = _utcnow()
        await db.commit()

    _audit_test("success")
    return MdmConnectionTestResult(
        success=True,
        message="Connected — received a short-lived access token.",
        detail=json.dumps(token_info, indent=2),
    )


@router.get(
    "",
    response_model=list[MdmConnectionOut],
    dependencies=[Depends(require(Permission.CONNECTION_READ))],
)
async def list_connections(db: AsyncSession = Depends(get_db)) -> list[MdmConnectionOut]:
    result = await db.execute(select(MdmConnection))
    return [_to_out(conn) for conn in result.scalars().all()]


@router.get(
    "/{connection_id}",
    response_model=MdmConnectionOut,
    dependencies=[Depends(require(Permission.CONNECTION_READ))],
)
async def get_connection(connection_id: int, db: AsyncSession = Depends(get_db)) -> MdmConnectionOut:
    connection = await _get_or_404(connection_id, db)
    return _to_out(connection)


def _require_credential_re_entry_to_move(connection: MdmConnection, data: dict) -> None:
    """Refuse to point a stored secret at a host the caller never proved they hold it for.

    Moving `base_url` retargets every later use of the stored credential, so on its own
    CONNECTION_WRITE was a read path for a secret this product otherwise never returns:
    set the URL to a listener you control and wait. Waiting is all it takes — a manual
    `POST /{id}/sync` needs DEVICE_SYNC, but the nightly sweep asks no permission at
    all, so the token exchange arrives at the attacker's host either way and the
    client-credentials POST carries the secret in its body (#132). POST /test got the
    same pin in #200; this one guards the row instead of one sink, which is the only
    version that also covers the scheduler and `POST /collections/{id}/run`.

    Rejected: gating `base_url` on CONNECTION_CREDENTIAL_READ. That tier means "may use
    the secret, may never see it" (see the comment on POST /test), and a holder who can
    move the URL converts use into read — so the permission drawing the line would be
    the one defeating it. Rejected too: clearing the stored secret on a URL change. It
    is safe, but it fails towards an outage nobody is told about — a typo in the URL
    field disarms the connection until a sweep reports it — and it ends with the
    operator re-entering the secret regardless, which is what this asks for up front.

    A *wrong* secret is accepted, deliberately: what then travels to the new host is
    the value the caller typed, and the stored one is overwritten rather than revealed.
    This proves possession, not correctness — `POST /test` is where correctness is
    answered. Nor is destroying a credential a new power; CONNECTION_WRITE could always
    overwrite it, or delete the connection outright.
    """
    if "base_url" not in data or _same_base_url(data["base_url"], connection.base_url):
        return

    provider = MdmProvider(connection.provider)
    stored = _credentials_dict(connection)
    supplied = _normalize_credential_keys(
        provider, {key: value for key, value in (data.get("credentials") or {}).items() if value}
    )

    unproven = sorted(field for field in secret_fields(provider) if stored.get(field) and not supplied.get(field))
    if not unproven:
        return

    audit(
        AuditAction.CONNECTION_UPDATED,
        outcome="refused",
        target_type="mdm_connection",
        target_id=connection.id,
        name=connection.name,
        # The URL the caller asked for. On a refusal that is the whole event — the
        # record is what turns a blocked exfiltration attempt into a detection.
        base_url=data["base_url"],
        reason="base_url_moved_without_credential",
        # Field names, never values (as everywhere else in this router).
        unproven_fields=unproven,
    )
    raise HTTPException(
        status_code=422,
        detail=(
            "Changing this connection's URL requires re-entering its "
            f"{', '.join(to_camel(field) for field in unproven)}. The stored credential is "
            "only ever sent to the URL it was saved against."
        ),
    )


def _refuse_cleared_credentials(credentials: dict[str, str] | None) -> None:
    """PATCH rotates credentials and never clears them (#137). Before this the difference
    was silent: `webhookSecret: null` cleared the secret while `credentials: null` — or a
    field sent as "" — was dropped on the floor and the response said nothing. Now the
    one thing PATCH will not do is refused in words."""
    if credentials is None or any(not value for value in credentials.values()):
        raise HTTPException(
            status_code=422,
            detail=(
                "Credentials cannot be cleared: send a new value to rotate a field, or delete "
                "the connection. Only webhookSecret and loonsecioLicenseKey clear on null."
            ),
        )


@router.patch(
    "/{connection_id}",
    response_model=MdmConnectionOut,
    dependencies=[Depends(require(Permission.CONNECTION_WRITE))],
)
async def update_connection(
    connection_id: int, payload: MdmConnectionUpdate, db: AsyncSession = Depends(get_db)
) -> MdmConnectionOut:
    """Partial update: a field absent is left as it is.

    `credentials` are merged field by field and can be rotated but never cleared — an
    explicit null, or an empty value for any field, is refused (422); delete the
    connection to remove them. `webhookSecret` and `loonsecioLicenseKey` are the optional
    secrets: an explicit null clears either. Moving `baseUrl` requires re-entering the
    secret credential fields, because a stored credential is only ever sent to the URL it
    was saved against.
    """
    # Locked until the commit, so the move is judged, the credentials merged and the
    # fingerprint stamped on the row this edit writes. Read unlocked, two edits sent
    # together each passed on a row the other was changing: one moved the URL with a typed
    # secret, the other kept the stored URL and, after the move committed, wrote back the
    # credentials it had read, the stored secret among them. The original secret ended up
    # pinned to the new URL under the typed one's fingerprint. Locked, the second edit
    # waits for the first and is judged on what it left; one that has become a move is
    # refused in the same words. FOR UPDATE, not NO KEY UPDATE: an edit may rename the
    # connection and the name is a key (uq_mdm_connection_tenant_name), so a weaker lock
    # upgraded at the write could deadlock with a sweep holding the row's KEY SHARE. The
    # lock spans one await, the destination check, which app.core.egress bounds at two
    # seconds.
    data = payload.model_dump(exclude_unset=True, mode="json")
    connection = await _get_or_404(connection_id, db, for_update=True)

    if "credentials" in data:
        _refuse_cleared_credentials(data["credentials"])
    _require_credential_re_entry_to_move(connection, data)
    if "base_url" in data:
        await _refuse_blocked_destination(data["base_url"])

    if "name" in data:
        connection.name = data["name"]
    if "provider" in data:
        connection.provider = data["provider"]
    if "base_url" in data:
        if connection.tracking_settings and not _same_base_url(data["base_url"], connection.base_url):
            # A sweep of the prior host cannot establish present coverage on the new URL.
            connection.tracking_coverage = {}
            connection.tracking_settings = {**connection.tracking_settings, "revision": str(uuid.uuid4())}
        connection.base_url = data["base_url"]
    if "is_active" in data:
        connection.is_active = data["is_active"]
    if "webhook_secret" in data:
        connection.webhook_secret_encrypted = data["webhook_secret"]
    if "patch_management_provider" in data:
        try:
            validate_patch_provider_available(PatchManagementProvider(data["patch_management_provider"]))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        connection.patch_management_provider = data["patch_management_provider"]
    if "loonsecio_license_key" in data:
        connection.loonsecio_license_key_encrypted = data["loonsecio_license_key"]
    if "loonsecio_data_sharing_enabled" in data:
        connection.loonsecio_data_sharing_enabled = data["loonsecio_data_sharing_enabled"]
    if "user_agent_override" in data:
        connection.user_agent_override = data["user_agent_override"]
    if "sweep_page_size" in data:
        connection.sweep_page_size = data["sweep_page_size"]
    if "token_cache_mode" in data:
        connection.token_cache_mode = data["token_cache_mode"]
    if "capability_devices" in data:
        connection.capability_devices = data["capability_devices"]
    if "capability_users" in data:
        connection.capability_users = data["capability_users"]
    if "capability_webhooks" in data:
        connection.capability_webhooks = data["capability_webhooks"]
    if "capability_jamf_pro" in data:
        connection.capability_jamf_pro = data["capability_jamf_pro"]

    credential_fields_changed: list[str] = []

    if data.get("credentials"):
        provider = MdmProvider(connection.provider)
        existing_credentials = _credentials_dict(connection)
        incoming = _normalize_credential_keys(provider, {k: v for k, v in data["credentials"].items() if v})
        merged = {**existing_credentials, **incoming}
        validated = _validate_credentials(provider, merged)

        credential_fields_changed = sorted(key for key, value in incoming.items() if existing_credentials.get(key) != value)

        fp_field = fingerprint_field(provider)
        if fp_field and validated.get(fp_field) != existing_credentials.get(fp_field):
            connection.credentials_rotated_at = _utcnow()
            connection.credentials_fingerprint = credential_fingerprint(validated[fp_field])

        connection.credentials_encrypted = json.dumps(validated)

    try:
        validate_jamf_specific_fields(
            MdmProvider(connection.provider),
            PatchManagementProvider(connection.patch_management_provider),
            connection.capability_jamf_pro,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        await db.commit()
    except IntegrityError as exc:
        # A rename onto a name another connection holds hits the same constraint as a
        # duplicate create, one route over.
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A connection with that name already exists") from exc
    await db.refresh(connection)

    audit(
        AuditAction.CONNECTION_UPDATED,
        target_type="mdm_connection",
        target_id=connection.id,
        name=connection.name,
        changed=sorted(data.keys()),
    )

    if credential_fields_changed:
        # Separate event, and a higher-signal one: rotating a Jamf secret is the kind
        # of thing a detection rule should fire on independently of routine edits.
        # Field names only — never values, and never the fingerprint (see above).
        audit(
            AuditAction.CONNECTION_CREDENTIALS_UPDATED,
            target_type="mdm_connection",
            target_id=connection.id,
            name=connection.name,
            changed_fields=credential_fields_changed,
        )

    if _SIGN_IN_FIELDS & data.keys():
        # Retired now rather than at the next run: a Perpetual cache renewal would
        # otherwise keep signing in with the credentials, address or mode this edit just
        # replaced until something used the connection again (#412). The next run builds
        # a new held sign-in from the row as it stands.
        await SIGN_INS.forget(str(connection.tenant_id), connection.id)

    return _to_out(connection)


@ends_at_stop
async def _run_connection_sync(connection_id: int, actor: Actor, tenant_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Background worker for a manually triggered sync.

    Runs outside the request, so it opens its own session — the request's is closed by
    the time this executes — and re-establishes the triggering actor, which otherwise
    would not survive into the background task's context and would leave the sync's
    audit trail attributed to nobody.

    The tenant is passed in for the same reason and carries more weight: the request's
    context is gone by now, so a session opened here would reach the database with no
    tenant bound and every query against a tenant-scoped table would fail. Taking it
    as an argument means the tenant the sync runs as is the tenant that asked for it,
    fixed at enqueue time.

    The run is acquired in the request rather than here, because the response has to
    carry its jobID — the caller is handed an id to poll before this task has started.
    So this takes the id and reloads the row; the lock is already held by the time the
    202 goes out, which is also what makes a second click land on the first run's log
    instead of starting a duplicate pull.
    """
    token = set_actor(actor)
    tenant_token = set_tenant_id(tenant_id)
    try:
        async with session_for_tenant(tenant_id) as db:
            connection = await db.get(MdmConnection, connection_id)
            run = await db.get(Run, job_id)
            if connection is None or run is None:
                return
            async with entered(run):
                try:
                    result = await run_enabled_collections(db, connection, trigger=TRIGGER_MANUAL, run=run)
                except RunReclaimed:
                    # Already handled where it was detected: the reclaim closed the
                    # run, run_one_collection recorded the abort on the collection row,
                    # and any remaining sweeps were abandoned with it. Nothing to
                    # finish — the row's verdict is the reclaim's — and nothing to
                    # re-raise: a reclaimed run is an understood outcome, not a crash
                    # for the task machinery to report.
                    await db.rollback()
                    logger.warning(
                        "manual sync aborted: its run was reclaimed mid-flight",
                        extra={"connection_id": connection_id, "job_id": str(job_id)},
                    )
                    return
                except Exception as exc:
                    # The lock is this run row. An unhandled failure that left it
                    # `running` would block the connection until the heartbeat went
                    # stale — recoverable, but five minutes of silence for something
                    # already known to be over.
                    await db.rollback()
                    # Rollback expires run, including its id. Reload by the job id
                    # already passed to this worker before finish reads ORM state.
                    reloaded = await db.get(Run, job_id)
                    if reloaded is not None:
                        await finish(db, reloaded, ok=False, error=error_text(exc))
                    raise
                await finish(db, run, **sync_result_kwargs(result))
    finally:
        reset_tenant_id(tenant_token)
        reset_actor(token)


@router.post(
    "/{connection_id}/sync",
    response_model=MdmSyncTriggerResult,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.DEVICE_SYNC))],
)
async def trigger_sync(
    connection_id: int,
    background_tasks: BackgroundTasks,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> MdmSyncTriggerResult:
    """Pull inventory now instead of waiting for the nightly sweep.

    Returns 202 immediately and runs in the background: a full fleet pull paginates
    through every device and would otherwise hold the request open past any sensible
    timeout. The response carries the jobID to poll — `GET /api/runs/{jobId}` for state,
    `GET /api/runs/{jobId}/log` for the engine lines.

    **Contention returns 202, not 409.** Clicking "Run now" during a cron sweep means
    "is my fleet syncing?", and showing the running sweep's log answers that better than
    an error does. `started` says which happened, so the UI can say "joined the sweep
    already in progress" rather than implying this click caused it
    (docs/ingest-scheduling.md §4.2).
    """
    connection = await _get_or_404(connection_id, db)

    if not connection.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Connection is not active")

    # Acquiring here, in the request, is what closes the race the old check-then-set
    # left open: two clicks arriving together both INSERT, the index rejects one, and
    # the loser is handed the winner's jobID instead of starting a second pull against
    # the same Jamf server.
    acquisition = await acquire(
        db,
        connection,
        trigger=TRIGGER_MANUAL,
        lock_class=LOCK_DEVICE_SWEEP,
        actor_label=principal.account.email,
    )

    if not acquisition.started:
        return MdmSyncTriggerResult(
            connection_id=connection.id,
            job_id=acquisition.run.id,
            status=SyncStatus.syncing.value,
            started=False,
        )

    # The connection-level status the Connections list renders. Derived from the run
    # now rather than being the lock itself — kept because the UI reads it, and set
    # here so it flips the moment the lock is taken rather than when the task starts.
    await set_sync_status(db, connection, SyncStatus.syncing)

    audit(
        AuditAction.CONNECTION_SYNC_TRIGGERED,
        target_type="mdm_connection",
        target_id=connection.id,
        name=connection.name,
        provider=connection.provider,
        job_id=str(acquisition.run.id),
    )

    background_tasks.add_task(
        _run_connection_sync,
        connection.id,
        Actor(
            type="api_token" if principal.token else "account",
            id=principal.token.id if principal.token else principal.account.id,
            label=(
                f"{principal.account.email} via token {principal.token.name!r}" if principal.token else principal.account.email
            ),
            tenant_id=principal.tenant_id,
        ),
        principal.tenant_id,
        acquisition.run.id,
    )

    return MdmSyncTriggerResult(
        connection_id=connection.id,
        job_id=acquisition.run.id,
        status=SyncStatus.syncing.value,
        started=True,
    )


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.CONNECTION_WRITE))],
)
async def delete_connection(connection_id: int, db: AsyncSession = Depends(get_db)) -> None:
    """Remove a connection and everything collected through it.

    **Deleting a connection deletes its fleet.** Six of the eight foreign keys into
    `mdm_connections` already declare ON DELETE CASCADE — collections, runs and their
    logs, observation spans, apertures, org units, change rows — so this has always
    been a history-destroying act, and `JamfOrgUnit`'s docstring says so outright. The
    two keys that did not were the accident, not the intent: `mdm_sync_state`'s plain
    FK turned every delete into a raw 500 the moment a connection had ever *started* a
    sync (`set_sync_status` writes that row before the first page is fetched), and
    `devices`' plain FK meant the ORM would have nullified the fleet instead —
    device rows, apps, extension attributes and all, surviving forever attached to no
    connection, in `/api/devices` but out of every `devices.*` posture key (#185).

    Refusing instead (409, "delete its devices first") was rejected because there is no
    endpoint that deletes a device: the instruction would name a step the operator
    cannot take. Marking the connection departed was rejected as front-running #135,
    which has not been ruled — and a departed connection still holds live credentials,
    which is not what "delete" was asked for.

    What survives, deliberately: `event_outbox` rows already emitted (the wire is an
    append-only record of what was reported, and deleting a connection must not rewrite
    history a SIEM already indexed), `posture_snapshot` (tenant history; its run
    reference is ON DELETE SET NULL by design), `app_catalog`, and the content-addressed
    `observation_sections`/`observation_entries`, which are per-tenant and shared across
    connections.

    The child rows are removed with explicit statements rather than by adding ON DELETE
    CASCADE in a migration. Postgres runs a referential cascade as an internal RI action
    that bypasses row-level security; these run on the request's tenant-scoped session,
    so RLS constrains them the way it constrains every other write in this router.
    """
    connection = await _get_or_404(connection_id, db)
    name, provider = connection.name, connection.provider
    tenant_id = str(connection.tenant_id)

    # A live sweep is writing devices and spans under this connection right now, and
    # deleting the run row out from under it is the expired-instance sad path (#125) in
    # a new place. Gated on the heartbeat, not on `status == 'running'` alone: a run
    # whose process died sits `running` until the next acquisition reclaims it, and
    # "start a sync before you can delete it" is not an instruction to hand anyone.
    # After the stale window the connection becomes deletable on its own.
    cutoff = _utcnow() - timedelta(seconds=settings.run_stale_after_seconds)
    live_run = (
        (
            await db.execute(
                select(Run.id)
                .where(
                    Run.mdm_connection_id == connection_id,
                    Run.status == STATUS_RUNNING,
                    Run.heartbeat_at >= cutoff,
                )
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if live_run is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            # Names the job and the next step. "Conflict" on its own tells a cold
            # operator nothing, and this is the one refusal on the delete path.
            detail=(
                f"A sync is running on this connection (job {live_run}). "
                f"Wait for it to finish — GET /api/runs/{live_run} reports when it has — "
                "then delete the connection."
            ),
        )

    device_ids = select(Device.id).where(Device.mdm_connection_id == connection_id)
    await db.execute(delete(InstalledApp).where(InstalledApp.device_id.in_(device_ids)))
    await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(device_ids)))
    devices_removed = (await db.execute(delete(Device).where(Device.mdm_connection_id == connection_id))).rowcount
    await db.execute(delete(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id))
    await db.delete(connection)
    await db.commit()
    # Its held sign-in goes with it — a Perpetual cache renewal must not outlive the row (#412).
    await SIGN_INS.forget(tenant_id, connection_id)

    audit(
        AuditAction.CONNECTION_DELETED,
        target_type="mdm_connection",
        target_id=connection_id,
        name=name,
        provider=provider,
        # A 204 carries no body, so the size of what went with it is recorded here or
        # nowhere.
        devices_deleted=devices_removed,
    )


@ends_at_stop
async def _run_connection_re_emit(
    connection_id: int, destination_id: int | None, actor: Actor, tenant_id: uuid.UUID, job_id: uuid.UUID
) -> None:
    """Background worker for a re-emit (#356) — the shape of `_run_connection_sync`, for
    the same reasons: the request's session and context are gone, the run was acquired
    in the request so the 202 could carry its jobID, and the tenant rides as an argument."""
    token = set_actor(actor)
    tenant_token = set_tenant_id(tenant_id)
    try:
        async with session_for_tenant(tenant_id) as db:
            connection = await db.get(MdmConnection, connection_id)
            run = await db.get(Run, job_id)
            if connection is None or run is None:
                return
            async with entered(run):
                try:
                    result = await re_emit_connection(db, connection, run=run, destination_id=destination_id)
                except RunReclaimed:
                    await db.rollback()
                    logger.warning(
                        "re-emit aborted: its run was reclaimed mid-flight",
                        extra={"connection_id": connection_id, "job_id": str(job_id)},
                    )
                    return
                except Exception as exc:
                    await db.rollback()
                    # Rollback expires run, including its id. Reload by the job id
                    # already passed to this worker before finish reads ORM state.
                    reloaded = await db.get(Run, job_id)
                    if reloaded is not None:
                        await finish(db, reloaded, ok=False, error=error_text(exc))
                    raise
                await finish(
                    db,
                    run,
                    ok=result.devices_failed == 0,
                    device_count=result.device_count,
                    devices_processed=result.devices_processed,
                    devices_failed=result.devices_failed,
                    observations={"reEmitted": result.devices_processed, "skipped": result.devices_skipped},
                    error=None if result.devices_failed == 0 else f"{result.devices_failed} device(s) could not be re-emitted",
                )
    finally:
        reset_tenant_id(tenant_token)
        reset_actor(token)


@router.post(
    "/{connection_id}/re-emit",
    response_model=MdmSyncTriggerResult,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.DESTINATION_WRITE))],
)
async def trigger_re_emit(
    connection_id: int,
    background_tasks: BackgroundTasks,
    payload: MdmReEmitRequest | None = None,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> MdmSyncTriggerResult:
    """Emit the current inventory snapshot of every device on this connection, regardless
    of delta (#356) — the half of an outage a redrive cannot reach.

    Gated on `destination:write` like the redrive: it re-sends tenant data to a
    destination, and the operator who may return dead letters to the queue is the one
    who may resend the fleet. No redrive is required first — after a purge there may be
    nothing left to redrive. Optionally scoped to one destination, which must exist and
    be enabled: a scoped re-emit for a disabled destination would enqueue a fleet of
    snapshots that fan-out never delivers.

    Returns 202 with the run's jobID, like `POST /{id}/sync`; a second click while one is
    in flight joins it (`started: false`). A running sweep does not block it: the re-emit
    holds its own lock class, reads the ledger, and never touches Jamf.
    """
    connection = await _get_or_404(connection_id, db)
    destination_id = payload.destination_id if payload else None
    if destination_id is not None:
        destination = await db.get(Destination, destination_id)
        if destination is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination not found")
        if not destination.enabled:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Destination is disabled")

    acquisition = await acquire(
        db,
        connection,
        trigger=TRIGGER_MANUAL,
        lock_class=LOCK_RE_EMIT,
        actor_label=principal.account.email,
    )
    if not acquisition.started:
        return MdmSyncTriggerResult(
            connection_id=connection.id, job_id=acquisition.run.id, status=SyncStatus.syncing.value, started=False
        )

    audit(
        AuditAction.CONNECTION_RE_EMIT_TRIGGERED,
        target_type="mdm_connection",
        target_id=connection.id,
        name=connection.name,
        provider=connection.provider,
        destination_id=destination_id,
        job_id=str(acquisition.run.id),
    )

    background_tasks.add_task(
        _run_connection_re_emit,
        connection.id,
        destination_id,
        Actor(type="account", id=principal.account.id, label=principal.account.email, tenant_id=principal.tenant_id),
        principal.tenant_id,
        acquisition.run.id,
    )
    return MdmSyncTriggerResult(
        connection_id=connection.id, job_id=acquisition.run.id, status=SyncStatus.syncing.value, started=True
    )
