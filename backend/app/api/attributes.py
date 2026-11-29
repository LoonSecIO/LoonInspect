"""Browse the tenant's inventory attribute registry."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import merge_policy_settings
from app.core.attribute_breakdown import Breakdown, breakdown
from app.core.attribute_history import History, history
from app.core.attribute_registry import (
    Attribute,
    AttributeDefinition,
    attribute_definition,
    attributes,
    definition_query,
    visible_definitions,
)
from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.crypto import StoredValueUnreadable
from app.core.database import get_db, get_snapshot_db
from app.core.device_scope import parse_scope
from app.core.device_scope_queries import get_scope_snapshot_db, prepare_scope
from app.core.permissions import Permission
from app.core.sensitive_text import read_current_text
from app.mdm.jamf.contract import DEFINITION_SCRIPT_DIGEST, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import ObservationSection, ObservationSpan

router = APIRouter(prefix="/api/attributes", tags=["attributes"])


@router.get("", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def list_attributes(db: AsyncSession = Depends(get_db)) -> list[Attribute]:
    return await attributes(db)


class Chartability(BaseModel):
    chartable: StrictBool


@router.put("/ea/{connection_id}/{definition_id}/chartability", dependencies=[Depends(require(Permission.SYSTEM_WRITE))])
async def set_chartability(
    connection_id: int, definition_id: str, payload: Chartability, db: AsyncSession = Depends(get_db)
) -> Chartability:
    visible = visible_definitions().where(
        ObservationSpan.mdm_connection_id == connection_id, ObservationSpan.subject_id == definition_id
    )
    if await db.scalar(visible) is None:
        raise HTTPException(404, "Extension attribute unavailable. Check its connection, definition and collection quarantine.")
    key = f"ea:{connection_id}:{definition_id}"
    await merge_policy_settings(db, {key: payload.chartable})
    await db.commit()
    audit(AuditAction.EA_CHARTABILITY_UPDATED, target_type="extension_attribute", target_id=key, chartable=payload.chartable)
    return payload


@router.get("/{key}/breakdown", response_model_exclude_unset=True, dependencies=[Depends(require(Permission.DEVICE_READ))])
async def attribute_breakdown(
    key: str,
    device_scope: str | None = Query(None, alias="deviceScope", max_length=12000),
    exact: bool = False,
    limit: int = Query(25, ge=1, le=1000),
    db: AsyncSession = Depends(get_scope_snapshot_db),
) -> Breakdown:
    scope = parse_scope(device_scope)
    await prepare_scope(db, scope)
    return await breakdown(db, key, scope, limit, exact)


@router.get("/{key}/history", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def attribute_history(
    key: str,
    device_scope: str | None = Query(None, alias="deviceScope", max_length=12000),
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_scope_snapshot_db),
) -> History:
    scope = parse_scope(device_scope)
    await prepare_scope(db, scope)
    return await history(db, key, scope, days)


@router.get("/{key}", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def get_definition(key: str, db: AsyncSession = Depends(get_db)) -> AttributeDefinition:
    return await attribute_definition(db, key)


@router.get("/{key}/script", dependencies=[Depends(require(Permission.CONNECTION_WRITE))])
async def current_script(key: str, response: Response, db: AsyncSession = Depends(get_snapshot_db)) -> str:
    query = definition_query(key)
    if query is not None:
        owner = (
            await db.execute(
                query.with_only_columns(ObservationSpan.mdm_connection_id, ObservationSpan.subject_id).where(
                    ObservationSection.body.has_key(DEFINITION_SCRIPT_DIGEST)
                )
            )
        ).one_or_none()
        if owner is not None:
            try:
                body = await read_current_text(db, owner[0], SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, owner[1])
            except StoredValueUnreadable:
                raise HTTPException(
                    503, "Stored script cannot be opened. Run an EA-enabled sweep to refresh its encrypted body."
                ) from None
            if body is not None:
                response.headers["Cache-Control"] = "no-store"
                return body
    raise HTTPException(404, "Current script unavailable. Check its connection, EA collection and quarantine.")
