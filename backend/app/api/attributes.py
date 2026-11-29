"""Browse the tenant's inventory attribute registry."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.derive import merge_policy_settings
from app.core.attribute_registry import Attribute, attributes, visible_definitions
from app.core.audit import AuditAction, audit
from app.core.auth import require
from app.core.database import get_db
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
