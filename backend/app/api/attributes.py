"""Browse the tenant's inventory attribute registry."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.attribute_registry import Attribute, attributes
from app.core.auth import require
from app.core.database import get_db
from app.core.permissions import Permission

router = APIRouter(prefix="/api/attributes", tags=["attributes"])


@router.get("", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def list_attributes(db: AsyncSession = Depends(get_db)) -> list[Attribute]:
    return await attributes(db)
