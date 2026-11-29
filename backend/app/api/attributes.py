"""Browse the tenant's inventory attribute registry."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import merge_policy_settings
from app.core.attribute_breakdown import Breakdown, breakdown
from app.core.attribute_history import History, history
from app.core.attribute_registry import Attribute, AttributeDefinition, attribute_definition, attributes, visible_definitions
from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.database import get_db
from app.core.device_scope import parse_scope
from app.core.device_scope_queries import get_scope_snapshot_db, prepare_scope
from app.core.permissions import Permission
from app.models.schema import ObservationSpan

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
