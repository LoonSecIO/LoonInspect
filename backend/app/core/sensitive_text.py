"""Tenant-scoped storage for fleet text that holds secrets: one current body per owner (#976). An
owner is a kind of subject and its id on one connection, since Jamf numbers its objects per kind.
A collector writes here. Only a module registered as a reader in `tests/test_ai_structure.py` reads back."""

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import SensitiveText


def _owner(connection_id: int, subject_kind: str, subject_id: str) -> tuple:
    row = SensitiveText
    return (row.mdm_connection_id == connection_id, row.subject_kind == subject_kind, row.subject_id == subject_id)


async def replace_current_text(
    db: AsyncSession, connection_id: int, subject_kind: str, subject_id: str, body: str | None
) -> None:
    """Replace or clear one owner's body in the caller's own transaction."""
    if body is None:
        await db.execute(delete(SensitiveText).where(*_owner(connection_id, subject_kind, subject_id)))
        return

    owner = {"mdm_connection_id": connection_id, "subject_kind": subject_kind, "subject_id": subject_id}
    write = insert(SensitiveText).values(**owner, body=body)
    key = list(SensitiveText.__table__.primary_key.columns)
    await db.execute(write.on_conflict_do_update(index_elements=key, set_={"body": write.excluded.body}))


async def read_current_text(db: AsyncSession, connection_id: int, subject_kind: str, subject_id: str) -> str | None:
    return await db.scalar(select(SensitiveText.body).where(*_owner(connection_id, subject_kind, subject_id)))
