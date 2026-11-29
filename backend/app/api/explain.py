"""Tenant settings and reader-visible availability for Explain."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.explain_evidence import KINDS, EvidenceKind, Source, build_evidence, disclosure_by_source
from app.ai.providers import Provider
from app.core.ai import ai_features_enabled
from app.core.ai_configs import saved_config
from app.core.audit import AuditAction, audit
from app.core.auth import authenticate, require
from app.core.database import begin_snapshot, get_db, session_for_tenant
from app.core.device_scope_queries import REGEX_TIMEOUT, guard_scope_queries
from app.core.explain_attribute import FIELDS_BY_SOURCE as ATTRIBUTE_FIELDS
from app.core.explain_attribute import attribute_facts
from app.core.explain_change import FIELDS_BY_SOURCE, change_facts
from app.core.explain_group import FIELDS_BY_SOURCE as GROUP_FIELDS
from app.core.explain_group import group_facts
from app.core.permissions import Permission
from app.core.tenancy import set_tenant_id
from app.models.schema import DataSharingSettings, ExplainSettings
from app.schemas.explain import ChangeRequest

LOCAL_READ_SECONDS = 5
read_devices = require(Permission.DEVICE_READ)

router = APIRouter(prefix="/api/explain", tags=["explain"])


class ExplainOptions(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    enabled: bool = False
    provider: Provider | None = None
    sources: list[Source] = Field(default_factory=lambda: ["inventory", "change_log", "definitions"])


class ExplainStatus(BaseModel):
    available: bool
    reason: Literal["flag_off", "consent_off", "setting_off", "no_provider"] | None
    provider: Provider | None


async def options(db: AsyncSession = Depends(get_db), *, lock=False) -> ExplainOptions:
    query = select(ExplainSettings).execution_options(populate_existing=True)
    row = await db.scalar(query.with_for_update(read=True) if lock else query)
    return ExplainOptions.model_validate(row) if row else ExplainOptions()


class ExplainSettingsView(ExplainOptions):
    disclosure: dict[Source, list[str]]


@router.get("/settings", dependencies=[Depends(require(Permission.SYSTEM_READ))])
async def read_settings(db: AsyncSession = Depends(get_db)) -> ExplainSettingsView:
    selected = await options(db)
    return ExplainSettingsView(**selected.model_dump(), disclosure=disclosure_by_source())


@router.put("/settings", dependencies=[Depends(require(Permission.SYSTEM_WRITE))])
async def save(payload: ExplainOptions, db: AsyncSession = Depends(get_db)) -> ExplainOptions:
    if payload.provider and not await saved_config(db, payload.provider):
        raise HTTPException(409, detail="no_provider")
    values = payload.model_dump(mode="json")
    write = insert(ExplainSettings).values(**values)
    await db.execute(write.on_conflict_do_update(index_elements=[ExplainSettings.tenant_id], set_=values))
    await db.commit()
    audit(AuditAction.AI_CONFIG_SAVED, target_type="explain_settings", enabled=payload.enabled, provider=payload.provider)
    return payload


@router.get("/status", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def status(db: AsyncSession = Depends(get_db)) -> ExplainStatus:
    return await availability(db, await options(db))


async def availability(db, selected):
    reason = None
    if not await ai_features_enabled(db):
        reason = "flag_off"
    elif not await db.scalar(select(DataSharingSettings.ai_inference)):
        reason = "consent_off"
    elif not selected.enabled:
        reason = "setting_off"
    elif not selected.provider or not await saved_config(db, selected.provider):
        reason = "no_provider"
    return ExplainStatus(available=reason is None, reason=reason, provider=selected.provider)


async def _change(db: AsyncSession, change_id: int, *, settings=None):
    return await change_facts(db, change_id, (settings or await options(db)).sources)


KINDS["change"] = EvidenceKind(FIELDS_BY_SOURCE, _change)


async def _attribute(db: AsyncSession, device_id: int, key: str, *, device_scope=None, settings=None):
    return await attribute_facts(db, device_id, key, settings or await options(db), device_scope)


KINDS["attribute_value"] = EvidenceKind(ATTRIBUTE_FIELDS, _attribute)


async def _group(db: AsyncSession, device_id: int, key: str, *, device_scope=None, settings=None):
    return await group_facts(db, device_id, key, settings or await options(db), device_scope)


KINDS["group_membership"] = EvidenceKind(GROUP_FIELDS, _group)


async def subject_copy(db, payload, settings):
    if not settings.sources:
        return None, None
    subject = payload.subject
    try:
        if isinstance(payload, ChangeRequest):
            return await build_evidence(payload.kind, db, subject.changeId, settings=settings), None
        return await build_evidence(
            payload.kind, db, subject.deviceId, subject.key, device_scope=payload.deviceScope, settings=settings
        ), None
    except ValueError as exc:
        if str(exc) in {"change_unavailable", "attribute_subject_unavailable", "group_subject_unavailable"}:
            raise HTTPException(404, "subject_unavailable") from exc
        if str(exc) not in {"change_log_disabled", "inventory_disabled"}:
            raise
        return None, str(exc)


class LocalReadTimeout(Exception):
    """Current inventory or access could not be verified before the local deadline."""


async def current_reader(db, request: Request, response: Response, payload, tenant):
    """Read credentials, source choices, subject visibility and evidence in one acting-tenant snapshot."""
    reading_scope = False
    try:
        async with asyncio.timeout(LOCAL_READ_SECONDS):
            # Release the calling session before borrowing a fresh connection. A cancelled
            # credential lookup in the reader cannot leave the caller bound to the home tenant.
            await db.reset()
            async with session_for_tenant(tenant) as reader:
                # Wait for an existing settings writer before taking the snapshot. begin_snapshot
                # releases this lock, so the inventory read cannot block settings edits.
                await options(reader, lock=True)
                for _ in range(2):
                    await begin_snapshot(reader)
                    transaction = reader.get_transaction()
                    await authenticate(request, response, reader)
                    if read_devices(request).tenant_id != tenant:
                        raise HTTPException(403, "Insufficient permissions")
                    if reader.get_transaction() is transaction:
                        break
                    # Authentication can commit a periodic credential touch once per minute.
                    await reader.reset()
                else:
                    raise HTTPException(503, "Explain could not verify current access. Check the session and retry.")
                settings = await options(reader)
                saved = await saved_config(reader, settings.provider) if settings.provider else None
                try:
                    async with guard_scope_queries(reader):
                        evidence, reason = await subject_copy(reader, payload, settings)
                except asyncio.CancelledError:
                    reading_scope = reader.info.get("scope_regex", False)
                    raise
                if evidence:
                    reason = (await availability(reader, settings)).reason
                await reader.commit()
                return settings, evidence, reason, saved
    except TimeoutError as exc:
        if reading_scope:
            raise HTTPException(408, REGEX_TIMEOUT) from exc
        raise LocalReadTimeout from exc
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) in {"55P03", "57014"}:
            raise LocalReadTimeout from exc
        raise HTTPException(503, "Explain could not read current inventory. Check database health and retry.") from exc
    finally:
        set_tenant_id(tenant)
