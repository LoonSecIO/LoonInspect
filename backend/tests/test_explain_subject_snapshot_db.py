"""A registered builder receives the exact policy snapshot its caller will authorize."""

import pytest
from fastapi import HTTPException

from app.api.explain import ExplainOptions, subject_copy
from app.core import explain_attribute
from app.core.database import bound_tenant_id, session_for_tenant
from app.mdm.jamf import contract
from app.models.schema import Collection, MdmConnection
from app.schemas.explain import AttributeRequest, ChangeRequest, GroupRequest
from app.schemas.patch_plans import DeviceScope
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_attribute_db import mac
from tests.test_explain_change_db import NOW, fleet, record  # noqa: F401
from tests.test_explain_settings_db import pytestmark  # noqa: F401


async def test_snapshot_controls_facts_and_references_for_every_subject(fleet):  # noqa: F811
    db, add, span = fleet
    conn = await db.get(MdmConnection, span.mdm_connection_id)
    device = await mac(db, conn)
    row = add()
    await record(db, conn, contract.canonicalize_extension_attribute_definition({"id": "9", "name": "Fixture"}), NOW)
    await record(db, conn, contract.canonicalize_static_group({"id": "7", "name": "Manual"}), NOW)
    await db.flush()
    change = ChangeRequest(kind="change", subject={"changeId": row.id})
    ea = AttributeRequest(kind="attribute_value", subject={"deviceId": device.id, "key": f"ea:{conn.id}:9"})
    group = GroupRequest(kind="group_membership", subject={"deviceId": device.id, "key": f"group:{conn.id}:7"})
    for target, required, field in (
        (change, "change_log", "previous"),
        (ea, "inventory", "attribute_label"),
        (group, "inventory", "membership_basis"),
    ):
        full, reason = await subject_copy(db, target, ExplainOptions())
        assert reason is None and field in {fact.kind for fact in full.facts}
        narrow, reason = await subject_copy(db, target, ExplainOptions(sources=[required]))
        assert reason is None and field not in {fact.kind for fact in narrow.facts}
        assert field not in narrow.for_model(context_tokens=8192, reserve_tokens=512).fields
        assert await subject_copy(db, target, ExplainOptions(sources=[])) == (None, None)
        disabled = ["inventory"] if required == "change_log" else ["change_log"]
        assert await subject_copy(db, target, ExplainOptions(sources=disabled)) == (None, f"{required}_disabled")
    absent = ChangeRequest(kind="change", subject={"changeId": 2147483647})
    missing_group = GroupRequest(kind="group_membership", subject={"deviceId": device.id, "key": f"group:{conn.id}:missing"})
    foreign = DeviceScope(connection_id=conn.id + 1)
    for target in (
        absent,
        missing_group,
        ea.model_copy(update={"deviceScope": foreign}),
        group.model_copy(update={"deviceScope": foreign}),
    ):
        with pytest.raises(HTTPException) as error:
            await subject_copy(db, target, ExplainOptions())
        assert (error.value.status_code, error.value.detail) == (404, "subject_unavailable")


async def test_quarantine_committed_during_definition_lookup(db, connection, monkeypatch):  # noqa: F811
    device = await mac(db, connection)
    await record(db, connection, contract.canonicalize_extension_attribute_definition({"id": "9", "name": "Visible"}), NOW)
    await db.commit()
    subject = AttributeRequest(kind="attribute_value", subject={"deviceId": device.id, "key": f"ea:{connection.id}:9"})
    visible, reason = await subject_copy(db, subject, ExplainOptions())
    assert reason is None and "Visible" in {fact.value for fact in visible.facts}
    read_definition = explain_attribute._definition_facts

    async def quarantine_then_read(*args):
        async with session_for_tenant(bound_tenant_id(db)) as writer:
            writer.add(
                Collection(mdm_connection_id=connection.id, name="Hidden", kind="webhook", quarantined_extension_attributes=["9"])
            )
            await writer.commit()
        return await read_definition(*args)

    monkeypatch.setattr(explain_attribute, "_definition_facts", quarantine_then_read)
    with pytest.raises(HTTPException) as error:
        await subject_copy(db, subject, ExplainOptions())
    assert (error.value.status_code, error.value.detail) == (404, "subject_unavailable")
