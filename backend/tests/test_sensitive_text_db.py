import os
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from app.core.config import settings
from app.core.database import session_for_tenant
from app.core.rekey import RekeySummary, encrypted_columns, rekey_session
from app.core.sensitive_text import read_current_text, replace_current_text
from app.core.tenancy import OPERATIONAL_TENANT_ID, ROOT_TENANT_ID
from app.mdm.jamf.contract import SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION as EA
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
    for connection, kind, subject in ((first, EA, "a"), (first, EA, "b"), (first, "script", "a"), (second, EA, "a")):
        await replace_current_text(db, connection.id, kind, subject, "shared")
    async with db.begin_nested() as transaction:
        await replace_current_text(db, first.id, EA, "a", "rolled back")
        await transaction.rollback()
    assert await read_current_text(db, first.id, EA, "a") == "shared"
    await replace_current_text(db, first.id, EA, "a", "edited")
    assert await read_current_text(db, first.id, EA, "a") == "edited"
    assert await read_current_text(db, first.id, EA, "b") == "shared"
    assert await read_current_text(db, second.id, EA, "a") == "shared"
    await replace_current_text(db, first.id, EA, "a", None)
    assert await read_current_text(db, first.id, EA, "a") is None
    for kind, subject in ((EA, "b"), ("script", "a")):  # the same number under another kind, and a sibling
        assert await read_current_text(db, first.id, kind, subject) == "shared"
    first_id = first.id
    await db.delete(first)
    await db.flush()
    assert await read_current_text(db, first_id, EA, "b") is None
    assert await read_current_text(db, second.id, EA, "a") == "shared"


async def test_current_body_repairs_corrupt_ciphertext(db):
    connection = await new_connection(db)
    await replace_current_text(db, connection.id, EA, "a", "current")
    await db.execute(text("UPDATE sensitive_text SET body = 'broken' WHERE mdm_connection_id = :id"), {"id": connection.id})
    await replace_current_text(db, connection.id, EA, "a", "current")
    assert await read_current_text(db, connection.id, EA, "a") == "current"


async def test_encryption_rotation_and_isolation(db, monkeypatch):
    connection = await new_connection(db)
    connection_id = connection.id
    previous_key = Fernet.generate_key().decode()
    body = "synthetic rotation sample"
    with monkeypatch.context() as temp:
        temp.setattr(settings, "encryption_key", previous_key)
        await replace_current_text(db, connection_id, EA, "a", body)
        await db.commit()
    stored = text("SELECT body FROM sensitive_text WHERE mdm_connection_id = :id AND subject_id = 'a'")
    try:
        before = await db.scalar(stored, {"id": connection_id})
        assert before.startswith("k1:") and body not in before
        async with session_for_tenant(ROOT_TENANT_ID) as other:
            assert await read_current_text(other, connection_id, EA, "a") is None
        monkeypatch.setattr(settings, "encryption_key_previous", previous_key)
        summary = RekeySummary()
        await rekey_session(db, summary)
        assert summary.rewritten >= 1
        assert await db.scalar(stored, {"id": connection_id}) != before
        monkeypatch.setattr(settings, "encryption_key_previous", None)
        assert await read_current_text(db, connection_id, EA, "a") == body
    finally:
        await db.delete(connection)
        await db.commit()


async def _stored_values(db) -> int:
    """How many encrypted values this session can see, which is how many one rotation pass reads."""
    count = 'SELECT count(*) FROM "{}" WHERE "{}" IS NOT NULL'
    return sum([await db.scalar(text(count.format(table.name, column.name))) for table, column in encrypted_columns()])


@pytest.mark.parametrize("case", ["writer on the current key", "writer still on the old key", "no rewrite ever takes"])
async def test_rotation_cannot_restore_a_concurrently_replaced_script(db, monkeypatch, case):
    """Another process replaces a value between rotation's read and its rewrite. The replacement survives and ends
    under the current key, even when written under the old one. A value that can never be moved ends the pass in
    an error naming its column, since startup waits on it."""
    connection = await new_connection(db)
    connection_id = connection.id
    previous_key = Fernet.generate_key().decode()
    with monkeypatch.context() as temp:
        temp.setattr(settings, "encryption_key", previous_key)
        await replace_current_text(db, connection_id, EA, "a", "superseded")
        await db.commit()

    execute = db.execute
    replaced, stuck = False, case.startswith("no rewrite")

    async def replace_after_rotation_read(statement, *args, **kwargs):
        nonlocal replaced
        if stuck and str(statement).startswith('UPDATE "sensitive_text"'):
            return SimpleNamespace(rowcount=0)
        rows = await execute(statement, *args, **kwargs)
        if 'AS stored FROM "sensitive_text"' in str(statement):
            lane_key = settings.encryption_key
            monkeypatch.setattr(settings, "encryption_key", lane_key if "current" in case else previous_key)
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as writer:
                await replace_current_text(writer, connection_id, EA, "a", "replacement")
                await writer.commit()
            monkeypatch.setattr(settings, "encryption_key", lane_key)
            replaced = True
        return rows

    try:
        monkeypatch.setattr(settings, "encryption_key_previous", previous_key)
        read_by_the_pass, summary = await _stored_values(db), RekeySummary()
        monkeypatch.setattr(db, "execute", replace_after_rotation_read)
        with pytest.raises(RuntimeError, match=r"sensitive_text\.body") if stuck else nullcontext():
            await rekey_session(db, summary)
        assert replaced and (stuck or summary.rewritten + summary.current + summary.unreadable == read_by_the_pass)
        monkeypatch.setattr(settings, "encryption_key_previous", previous_key if stuck else None)
        assert await read_current_text(db, connection_id, EA, "a") == "replacement"
    finally:
        await db.delete(connection)
        await db.commit()
