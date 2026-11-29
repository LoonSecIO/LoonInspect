import os
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from app.core.config import settings
from app.core.database import session_for_tenant
from app.core.rekey import RekeySummary, rekey_session
from app.core.sensitive_text import read_current_text, replace_current_text
from app.core.tenancy import OPERATIONAL_TENANT_ID, ROOT_TENANT_ID
from app.models.schema import MdmConnection

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def new_connection(db):
    connection = MdmConnection(name=f"script-test-{uuid4()}", provider="jamf", base_url="https://example.invalid")
    db.add(connection)
    await db.flush()
    return connection


async def test_only_current_body_survives_per_owner(db):
    first, second = await new_connection(db), await new_connection(db)
    for connection, subject in ((first, "a"), (first, "b"), (second, "a")):
        await replace_current_text(db, connection.id, subject, "shared")
    async with db.begin_nested() as transaction:
        await replace_current_text(db, first.id, "a", "rolled back")
        await transaction.rollback()
    assert await read_current_text(db, first.id, "a") == "shared"
    await replace_current_text(db, first.id, "a", "edited")
    assert await read_current_text(db, first.id, "a") == "edited"
    assert await read_current_text(db, first.id, "b") == "shared"
    assert await read_current_text(db, second.id, "a") == "shared"
    await replace_current_text(db, first.id, "a", None)
    assert await read_current_text(db, first.id, "a") is None
    first_id = first.id
    await db.delete(first)
    await db.flush()
    assert await read_current_text(db, first_id, "b") is None
    assert await read_current_text(db, second.id, "a") == "shared"


async def test_current_body_repairs_corrupt_ciphertext(db):
    connection = await new_connection(db)
    await replace_current_text(db, connection.id, "a", "current")
    await db.execute(text("UPDATE sensitive_text SET body = 'broken' WHERE mdm_connection_id = :id"), {"id": connection.id})
    await replace_current_text(db, connection.id, "a", "current")
    assert await read_current_text(db, connection.id, "a") == "current"


async def test_encryption_rotation_and_isolation(db, monkeypatch):
    connection = await new_connection(db)
    connection_id = connection.id
    previous_key = Fernet.generate_key().decode()
    body = "synthetic rotation sample"
    with monkeypatch.context() as temp:
        temp.setattr(settings, "encryption_key", previous_key)
        await replace_current_text(db, connection_id, "a", body)
        await db.commit()
    stored = text("SELECT body FROM sensitive_text WHERE mdm_connection_id = :id AND subject_id = 'a'")
    try:
        before = await db.scalar(stored, {"id": connection_id})
        assert before.startswith("k1:") and body not in before
        async with session_for_tenant(ROOT_TENANT_ID) as other:
            assert await read_current_text(other, connection_id, "a") is None
        monkeypatch.setattr(settings, "encryption_key_previous", previous_key)
        summary = RekeySummary()
        await rekey_session(db, summary)
        assert summary.rewritten >= 1
        assert await db.scalar(stored, {"id": connection_id}) != before
        monkeypatch.setattr(settings, "encryption_key_previous", None)
        assert await read_current_text(db, connection_id, "a") == body
    finally:
        await db.delete(connection)
        await db.commit()


async def test_rotation_cannot_restore_a_concurrently_replaced_script(db, monkeypatch):
    connection = await new_connection(db)
    connection_id = connection.id
    previous_key = Fernet.generate_key().decode()
    with monkeypatch.context() as temp:
        temp.setattr(settings, "encryption_key", previous_key)
        await replace_current_text(db, connection_id, "a", "superseded")
        await db.commit()

    execute = db.execute
    replaced = False

    async def replace_after_rotation_read(statement, *args, **kwargs):
        nonlocal replaced
        rows = await execute(statement, *args, **kwargs)
        if 'AS stored FROM "sensitive_text"' in str(statement):
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as writer:
                await replace_current_text(writer, connection_id, "a", "replacement")
                await writer.commit()
            replaced = True
        return rows

    try:
        monkeypatch.setattr(settings, "encryption_key_previous", previous_key)
        monkeypatch.setattr(db, "execute", replace_after_rotation_read)
        await rekey_session(db, RekeySummary())
        assert replaced
        assert await read_current_text(db, connection_id, "a") == "replacement"
    finally:
        await db.delete(connection)
        await db.commit()
