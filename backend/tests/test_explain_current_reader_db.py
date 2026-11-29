"""Fresh credentials, evidence, and scope at each repeatable-read decision."""

import asyncio

import pytest
from fastapi import HTTPException, Request, Response
from sqlalchemy import select, text

from app.api import explain
from app.core import auth, explain_attribute
from app.core.database import bound_tenant_id, session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID, get_tenant_id
from app.models.schema import ExplainSettings, MdmConnection
from app.schemas.explain import AttributeRequest, ChangeRequest, GroupRequest
from tests.explain_reader_fixtures import attribute_subject, change_subject, group_subject, quarantine, wait_for_blocked_reader
from tests.test_departure_db import connection  # noqa: F401
from tests.test_tenant_switch_db import accounts, admin, pytestmark, second_tenant  # noqa: F401


def click_request(client):
    post = client.build_request("POST", "/api/explain")
    return Request(
        {"type": "http", "method": "POST", "path": "/api/explain", "headers": [(k.lower(), v) for k, v in post.headers.raw]}
    )


async def read(db, client, payload):
    return await explain.current_reader(db, click_request(client), Response(), payload, bound_tenant_id(db))


@pytest.mark.parametrize("kind", ["change", "attribute_value", "group_membership"])
async def test_one_snapshot_despite_concurrent_edits(db, admin, connection, monkeypatch, kind):  # noqa: F811
    if kind == "change":
        payload = ChangeRequest(**await change_subject(db, connection))
    elif kind == "attribute_value":
        payload = AttributeRequest(**await attribute_subject(db, connection, {"id": "9", "name": "Visible"}))
    else:
        payload = GroupRequest(**await group_subject(db, connection))
    await explain.save(explain.ExplainOptions(), db)
    build = explain.build_evidence
    changed = False

    async def edit_after_snapshot(*args, **kwargs):
        nonlocal changed
        reader = args[1]
        assert await reader.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        if not changed:
            changed = True
            if kind == "change":
                await explain.save(explain.ExplainOptions(sources=[]), db)
            else:
                await quarantine(admin, connection)
        return await build(*args, **kwargs)

    monkeypatch.setattr(explain, "build_evidence", edit_after_snapshot)
    _, old, _, _ = await read(db, admin, payload)
    assert old.facts
    if kind == "attribute_value":
        assert "Visible" in str(old.for_reader())
        with pytest.raises(HTTPException) as denial:
            await read(db, admin, payload)
        assert (denial.value.status_code, denial.value.detail) == (404, "subject_unavailable")
    else:
        _, new, _, _ = await read(db, admin, payload)
        if kind == "change":
            assert new is None
        else:
            assert "reader-only sample" in str(old.for_reader()) and "reader-only sample" not in str(new.for_reader())


async def test_row_wait_precedes_credential_and_missing_subject(db, admin, connection):  # noqa: F811
    await explain.save(explain.ExplainOptions(), db)
    subject = ChangeRequest(kind="change", subject={"changeId": 2147483647})
    await db.scalar(select(ExplainSettings).with_for_update())
    # A second reader connection is required: the writer owns this test session.
    async with session_for_tenant(bound_tenant_id(db)) as caller:
        pending = asyncio.create_task(read(caller, admin, subject))
        try:
            await wait_for_blocked_reader(db)
            assert (await admin.post("/api/auth/logout")).status_code == 204
        finally:
            await db.commit()
        with pytest.raises(HTTPException) as denied:
            await pending
        assert denied.value.status_code == 401


@pytest.mark.parametrize("regex", [True, False])
async def test_timeout_is_local_to_the_scoped_read(db, admin, connection, monkeypatch, regex):  # noqa: F811
    data = await attribute_subject(db, connection, {"id": "9", "name": "Filter"})
    scope = {"connectionId": connection.id, "rules": [{"field": "ea", "key": "9", "operator": "matches_regex", "value": "x"}]}
    payload = AttributeRequest(**data, deviceScope=scope if regex else None)
    await explain.save(explain.ExplainOptions(), db)
    prepare = explain_attribute.prepare_scope

    async def slow_scope(reader, criteria):
        await prepare(reader, criteria)
        await reader.execute(text("SELECT pg_sleep(2)"))

    monkeypatch.setattr(explain_attribute, "prepare_scope", slow_scope)
    monkeypatch.setattr(explain, "LOCAL_READ_SECONDS", 0.3)
    with pytest.raises(HTTPException if regex else explain.LocalReadTimeout) as timeout:
        await read(db, admin, payload)
    if regex:
        assert timeout.value.status_code == 408 and "Simplify" in timeout.value.detail
    assert not db.info.get("scope_regex") and await db.scalar(text("SHOW statement_timeout")) == "0"


async def test_cancelled_home_lookup_restores_switched_tenant(db, admin, second_tenant, monkeypatch):  # noqa: F811
    assert (await admin.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})).status_code == 200
    admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
    async with session_for_tenant(second_tenant) as caller:
        connection = await caller.scalar(select(MdmConnection))
        target = ChangeRequest(**await change_subject(caller, connection))
        rebind = auth.act_as_tenant

        async def slow_home(reader, tenant):
            await rebind(reader, tenant)
            if tenant == OPERATIONAL_TENANT_ID:
                await asyncio.Event().wait()

        with monkeypatch.context() as scoped:
            scoped.setattr(auth, "act_as_tenant", slow_home)
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.2):
                    await read(caller, admin, target)
        assert get_tenant_id() == bound_tenant_id(caller) == second_tenant
        _, evidence, _, _ = await read(caller, admin, target)
        assert any(fact.reference and fact.reference.key == str(target.subject.changeId) for fact in evidence.facts)
