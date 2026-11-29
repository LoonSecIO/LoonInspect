"""Tenant settings and reader-visible availability for Explain."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.explain_evidence import KINDS, EvidenceKind, Source, build_evidence, disclosure_by_source
from app.ai.providers import Provider
from app.core.ai import ai_features_enabled
from app.core.ai_configs import saved_config
from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.database import get_db
from app.core.explain_attribute import FIELDS_BY_SOURCE as ATTRIBUTE_FIELDS
from app.core.explain_attribute import attribute_facts
from app.core.explain_change import FIELDS_BY_SOURCE, change_facts
from app.core.explain_group import FIELDS_BY_SOURCE as GROUP_FIELDS
from app.core.explain_group import group_facts
from app.core.permissions import Permission
from app.models.schema import DataSharingSettings, ExplainSettings
from app.schemas.explain import ChangeRequest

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
    selected = await options(db)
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
