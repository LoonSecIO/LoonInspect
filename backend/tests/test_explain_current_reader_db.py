"""Fresh credentials, evidence, and scope at each repeatable-read decision."""

import asyncio

import pytest
from fastapi import HTTPException, Request, Response
from sqlalchemy import event, select, text

from app.api import explain
from app.core import auth, explain_attribute
from app.core.database import bound_tenant_id, session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID, get_tenant_id
from app.models.schema import DeviceExtensionAttribute, ExplainSettings, MdmConnection
from app.schemas.explain import AttributeRequest, ChangeRequest, GroupRequest
from tests.deadline_fixtures import deadlines  # noqa: F401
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


@pytest.mark.parametrize("stage", ["regex", "plain", "history"])
async def test_timeout_is_local_to_the_scoped_read(db, admin, connection, monkeypatch, deadlines, stage):  # noqa: F811
    from app.core.database import engine

    data = await attribute_subject(db, connection, {"id": "9", "name": "Filter"})
    db.add(DeviceExtensionAttribute(device_id=data["subject"]["deviceId"], definition_id="9", values=["x"], source="general"))
    await db.commit()
    scope = {"connectionId": connection.id, "rules": [{"field": "ea", "key": "9", "operator": "matches_regex", "value": "x"}]}
    payload = AttributeRequest(**data, deviceScope=None if stage == "plain" else scope)
    await explain.save(explain.ExplainOptions(), db)
    prepare = explain_attribute.prepare_scope
    budget, sleep = 80, text("SELECT pg_sleep(:seconds)")
    monkeypatch.setattr(explain, "LOCAL_READ_SECONDS", budget)
    in_read, at_return = [], []

    # First a read that finishes: its reader commits and its connection goes back to the pool.
    # The regex statement bound has to end with that transaction. Set for the reader's session
    # it would stay on the connection and cut off the next borrower's statements. The timed-out
    # reads below cannot show that, because the pool discards a connection whose statement was
    # cancelled.
    async def bounded_scope(reader, criteria):
        registry = await prepare(reader, criteria)
        in_read.append(await reader.scalar(text("SHOW statement_timeout")))
        return registry

    def returned_to_pool(pooled, record):
        at_return.append(pooled.run_async(lambda driver: driver.fetchval("SHOW statement_timeout")))

    event.listen(engine.sync_engine, "checkin", returned_to_pool)
    try:
        with monkeypatch.context() as finished:
            finished.setattr(explain_attribute, "prepare_scope", bounded_scope)
            await read(db, admin, payload)
    finally:
        event.remove(engine.sync_engine, "checkin", returned_to_pool)
    assert in_read == ["0" if stage == "plain" else "5s"]
    assert at_return and set(at_return) == {"0"}

    # The read's budget ends while Postgres sleeps inside the statement, as it did at 0.3 s.
    # That budget also raced the statements before the sleep, and with a starved database it
    # ended inside one of them: `history` got the scope query's 408 (measured 2026-12-18). Now
    # the budget is far longer than that work can take, and it is spent once the sleeping
    # statement has gone to Postgres. The sleep stays shorter than the regex statement bound,
    # so a read with no deadline of its own returns and fails the test.
    async def sleep_in_postgres(reader):
        await reader.execute(sleep, {"seconds": 0})  # prepared here, so the next run is one exchange
        spent = asyncio.create_task(deadlines.spend(budget))  # runs when this task waits on Postgres
        await reader.execute(sleep, {"seconds": 2})
        await spent

    async def slow_scope(reader, criteria):
        await prepare(reader, criteria)
        await sleep_in_postgres(reader)

    async def slow_history(reader, *args):
        await sleep_in_postgres(reader)

    if stage == "history":
        monkeypatch.setattr(explain_attribute, "_last_change", slow_history)
    else:
        monkeypatch.setattr(explain_attribute, "prepare_scope", slow_scope)
    with pytest.raises(HTTPException if stage == "regex" else explain.LocalReadTimeout) as timeout:
        await read(db, admin, payload)
    if stage == "regex":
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


async def test_reset_at_database_checkout_has_a_safe_diagnostic(db, admin):  # noqa: F811
    from app.core.database import engine

    def lost_connection(*args):
        raise ConnectionResetError("test database reset during checkout")

    event.listen(engine.sync_engine, "checkout", lost_connection)
    try:
        with pytest.raises(HTTPException) as unavailable:
            await read(db, admin, ChangeRequest(kind="change", subject={"changeId": 1}))
        assert unavailable.value.status_code == 503 and "database health" in unavailable.value.detail
    finally:
        event.remove(engine.sync_engine, "checkout", lost_connection)
