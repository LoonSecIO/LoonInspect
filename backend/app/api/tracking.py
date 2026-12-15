"""Per-connection opt-in Jamf definition tracking. No endpoint performs a provider request."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool
from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.crypto import StoredValueUnreadable
from app.core.database import get_db, get_snapshot_db
from app.core.permissions import Permission
from app.core.sensitive_text import read_current_text
from app.mdm.jamf.contract import DEFINITION_SCRIPT_DIGEST, DEFINITION_SECTION
from app.mdm.profile_evidence import profile_evidence
from app.mdm.tracking import PLATFORM, SWITCH
from app.models.schema import MdmConnection, ObservationSection, ObservationSpan

router = APIRouter(
    prefix="/api/mdm/connections/{connection_id}/tracking",
    tags=["collections"],
    dependencies=[Depends(require(Permission.CONNECTION_WRITE))],
)
Kind = Literal["script", "profile_scope", "profile_types", "blueprint", "blueprint_status"]


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Switches(_Model):
    profile_scope: StrictBool
    profile_types: StrictBool
    scripts: StrictBool
    blueprints: StrictBool
    region: Literal["us", "eu", "apac"] | None = None
    environment_id: UUID | None = None
    client_id: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"^[!-~]+$")


class SettingsUpdate(Switches):
    client_secret: SecretStr | None = Field(default=None, min_length=1, max_length=4096)
    clear_platform: StrictBool = False


class Coverage(_Model):
    state: str
    discovered: int | None
    observed: int
    reason: str | None
    checked_at: datetime


class SettingsOut(Switches):
    has_secret: bool
    coverage: dict[str, Coverage]


class ObjectOut(_Model):
    id: str
    name: str
    fields: dict
    observed_at: datetime
    has_source: bool
    present: bool | None


class ProfileEvidence(_Model):
    scope: Literal["included", "excluded", "outside", "unknown"]
    installed: bool | None
    scope_observed_at: datetime
    inventory_observed_at: datetime | None
    target_groups: list[str]
    excluded_groups: list[str]
    direct_target: bool
    direct_exclusion: bool
    all_computers: bool
    limited: bool
    complete: bool


async def _connection(db: AsyncSession, connection_id: int, *, edit: bool = False) -> MdmConnection:
    query = select(MdmConnection).where(MdmConnection.id == connection_id, MdmConnection.provider == "jamf")
    if edit:
        query = query.with_for_update().execution_options(populate_existing=True)
    connection = await db.scalar(query)
    if connection is None:
        raise HTTPException(404, "Jamf Pro connection not found.")
    return connection


def _settings(connection: MdmConnection) -> SettingsOut:
    saved = connection.tracking_settings or {}
    return SettingsOut(
        **{key: saved.get(key, False) for key in set(SWITCH.values())},
        region=saved.get("region"),
        environment_id=connection.platform_environment_id,
        client_id=saved.get("clientId"),
        has_secret=bool(connection.platform_environment_id),
        coverage=connection.tracking_coverage or {},
    )


@router.get("")
async def get_tracking(connection_id: int, db: AsyncSession = Depends(get_db)) -> SettingsOut:
    return _settings(await _connection(db, connection_id))


@router.put("")
async def save_tracking(connection_id: int, payload: SettingsUpdate, db: AsyncSession = Depends(get_db)) -> SettingsOut:
    connection = await _connection(db, connection_id, edit=True)
    saved = connection.tracking_settings or {}
    identity = (saved.get("region"), connection.platform_environment_id, saved.get("clientId"))
    secret = payload.client_secret.get_secret_value() if payload.client_secret is not None else None
    if payload.clear_platform:
        if payload.blueprints or secret is not None:
            raise HTTPException(422, "Turn off Blueprints before clearing the Platform integration.")
        new_identity = (None, None, None)
        connection.platform_secret_encrypted = None
    else:
        new_identity = (payload.region, str(payload.environment_id) if payload.environment_id else None, payload.client_id)
        if not any(new_identity):
            new_identity = identity
        if payload.blueprints or any(new_identity) or secret is not None:
            if not all(new_identity):
                raise HTTPException(422, "Enter a region, environment ID and client ID for the Platform integration.")
            if secret is not None and (not secret.strip() or "\x00" in secret):
                raise HTTPException(422, "Enter a valid Platform client secret.")
            if new_identity != identity and not secret:
                raise HTTPException(422, "Re-enter the Platform client secret for this integration.")
            if secret:
                connection.platform_secret_encrypted = secret

    region, connection.platform_environment_id, client_id = new_identity
    flags = payload.model_dump(by_alias=True, include={"profile_scope", "profile_types", "scripts", "blueprints"})
    # Preserve the last observation, but require a fresh read before asserting
    # presence or showing source after a disabled interval or credential rotation.
    reset = {kind for kind, flag in SWITCH.items() if flags[flag] and not saved.get(flag)}
    if new_identity != identity or secret:
        reset.update(PLATFORM)
    if reset:
        connection.tracking_coverage = {k: v for k, v in (connection.tracking_coverage or {}).items() if k not in reset}
    connection.tracking_settings = {**flags, "region": region, "clientId": client_id, "revision": str(uuid4())}
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "This Platform environment is already associated with another Jamf Pro connection.") from exc
    audit(
        AuditAction.CONNECTION_UPDATED,
        target_type="mdm_connection",
        target_id=connection_id,
        changed=[f"tracking.{k}" for k, v in flags.items() if v != saved.get(k, False)],
    )
    if secret or payload.clear_platform:
        audit(
            AuditAction.CONNECTION_CREDENTIALS_UPDATED,
            target_type="mdm_connection",
            target_id=connection_id,
            changed_fields=["platform_integration"],
        )
    return _settings(connection)


def _query(connection: MdmConnection, kind: Kind):
    span = ObservationSpan
    section = ObservationSection
    query = (
        select(span, section.body)
        .join(section, section.digest == span.section_digests[DEFINITION_SECTION].astext)
        .where(
            span.mdm_connection_id == connection.id,
            span.subject_kind == kind,
            span.is_current,
            section.section == DEFINITION_SECTION,
        )
    )
    if kind in PLATFORM:
        query = query.where(span.subject_id.startswith(f"{connection.platform_environment_id}:"))
    return query


def _view(connection: MdmConnection, span: ObservationSpan, body: dict) -> ObjectOut:
    coverage = (connection.tracking_coverage or {}).get(span.subject_kind, {})
    active = (connection.tracking_settings or {}).get(SWITCH[span.subject_kind])
    present = None
    if active and coverage.get("checkedAt"):
        if datetime.fromisoformat(coverage["checkedAt"]) == span.last_collected_at:
            present = True
        elif coverage.get("state") == "complete":
            present = False
    fields = dict(body)
    marker = fields.pop(DEFINITION_SCRIPT_DIGEST, None)
    fields.pop("activationDigest", None)
    return ObjectOut(
        id=span.subject_id,
        name=span.label or span.subject_id,
        fields=fields,
        observed_at=span.last_collected_at,
        present=present,
        has_source=bool(present and marker and span.subject_kind == "script"),
    )


@router.get("/objects")
async def tracked_objects(connection_id: int, kind: Kind, db: AsyncSession = Depends(get_snapshot_db)) -> list[ObjectOut]:
    connection = await _connection(db, connection_id)
    query = _query(connection, kind).order_by(ObservationSpan.label, ObservationSpan.subject_id)
    return [_view(connection, span, body) for span, body in await db.execute(query)]


async def _object(db: AsyncSession, connection: MdmConnection, kind: Kind, object_id: str) -> ObjectOut:
    query = _query(connection, kind).where(ObservationSpan.subject_id == object_id)
    result = (await db.execute(query)).one_or_none()
    if not result:
        raise HTTPException(404, "Definition unavailable. Check its collection settings and last sweep.")
    return _view(connection, *result)


@router.get("/scripts/{script_id}")
async def script_source(
    connection_id: int, script_id: str, response: Response, db: AsyncSession = Depends(get_snapshot_db)
) -> str:
    connection = await _connection(db, connection_id)
    script = await _object(db, connection, "script", script_id)
    if script.has_source:
        try:
            source = await read_current_text(db, connection.id, "script", script_id)
        except StoredValueUnreadable:
            raise HTTPException(503, "Cannot open the stored source. Run a full sweep with script tracking enabled.") from None
        if source is not None:
            response.headers["Cache-Control"] = "no-store"
            return source
    raise HTTPException(404, "Source unavailable. Check Read Scripts and the last full sweep.")


@router.get("/profiles/{profile_id}/explain")
async def explain_profile(
    connection_id: int,
    profile_id: str,
    computer_id: str = Query(alias="computerId", pattern=r"^[1-9][0-9]{0,18}$"),
    db: AsyncSession = Depends(get_snapshot_db),
) -> ProfileEvidence:
    connection = await _connection(db, connection_id)
    profile = await _object(db, connection, "profile_scope", profile_id)
    current = profile.present is True and connection.tracking_coverage["profile_scope"]["state"] == "complete"
    facts = await profile_evidence(db, connection_id, computer_id, profile_id, profile.fields, current=current)
    return ProfileEvidence(**facts, scope_observed_at=profile.observed_at)
