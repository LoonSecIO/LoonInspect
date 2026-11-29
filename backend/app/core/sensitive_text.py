"""Tenant-scoped storage for the current script of an extension attribute definition."""

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import SensitiveText


async def replace_current_text(db: AsyncSession, connection_id: int, subject_id: str, body: str | None) -> None:
    """Replace or clear the script in the caller's definition-update transaction."""
    if body is None:
        await db.execute(
            delete(SensitiveText).where(SensitiveText.mdm_connection_id == connection_id, SensitiveText.subject_id == subject_id)
        )
        return

    write = insert(SensitiveText).values(mdm_connection_id=connection_id, subject_id=subject_id, body=body)
    await db.execute(
        write.on_conflict_do_update(
            index_elements=[SensitiveText.tenant_id, SensitiveText.mdm_connection_id, SensitiveText.subject_id],
            set_={"body": write.excluded.body},
        )
    )


async def read_current_text(db: AsyncSession, connection_id: int, subject_id: str) -> str | None:
    return await db.scalar(
        select(SensitiveText.body).where(SensitiveText.mdm_connection_id == connection_id, SensitiveText.subject_id == subject_id)
    )
