"""Tenant-scoped subjects and concurrent edits shared by the reader and route checks."""

import asyncio

from sqlalchemy import text

from app.mdm.jamf import contract
from app.models.schema import DeviceExtensionAttribute
from tests.test_changes_prompt_db import _change
from tests.test_explain_attribute_db import mac
from tests.test_explain_change_db import NOW, record


async def change_subject(db, connection):
    identity = {"bundleId": f"org.example.fixture{connection.id}"}
    change = _change(connection.id, subject_id="31", entry_identity=identity, entry_label="private-item-789")
    db.add(change)
    for i in range(7):
        db.add(_change(connection.id, subject_id=f"peer-{i}", entry_identity=identity, observed_at=change.observed_at))
    await db.commit()
    return {"kind": "change", "subject": {"changeId": change.id}}


async def attribute_subject(db, connection, definition):
    device = await mac(db, connection)
    await record(db, connection, contract.canonicalize_extension_attribute_definition(definition), NOW)
    await db.commit()
    return {"kind": "attribute_value", "subject": {"deviceId": device.id, "key": f"ea:{connection.id}:{definition['id']}"}}


async def group_subject(db, connection, *, criteria=None, answer="reader-only sample"):
    target = await attribute_subject(db, connection, {"id": "9", "name": "Linked answer"})
    device_id = target["subject"]["deviceId"]
    if criteria is None:
        criteria = [{"priority": 1, "name": "Linked answer", "searchType": "is", "value": "sample"}]
    await record(db, connection, contract.canonicalize_smart_group({"id": 7, "name": "Fixture", "criteria": criteria}), NOW)
    db.add(DeviceExtensionAttribute(device_id=device_id, definition_id="9", values=[answer], source="general"))
    raw = {"id": "17", "groupMemberships": [{"groupId": "7"}]}
    await record(db, connection, contract.canonicalize_computer(raw, ["group_memberships"]), NOW)
    await db.commit()
    return {"kind": "group_membership", "subject": {"deviceId": device_id, "key": f"group:{connection.id}:7"}}


async def quarantine(admin, connection):
    policy = {"name": "Hidden", "kind": "webhook", "sections": ["extension_attributes"], "quarantinedExtensionAttributes": ["9"]}
    assert (await admin.post(f"/api/mdm/connections/{connection.id}/collections", json=policy)).status_code == 201


async def wait_for_blocked_reader(db):
    blockers = text("SELECT EXISTS(SELECT FROM pg_stat_activity WHERE pg_backend_pid() = ANY(pg_blocking_pids(pid)))")
    async with asyncio.timeout(3):
        while not await db.scalar(blockers):  # noqa: ASYNC110 — another session must actually be waiting for this one
            await asyncio.sleep(0.01)
