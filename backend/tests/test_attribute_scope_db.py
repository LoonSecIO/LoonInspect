"""Exercise registry comparisons through the device list and the saved report."""

import csv
import json
from io import StringIO

from sqlalchemy import select

from app.mdm.jamf.contract import canonicalize_computer, canonicalize_extension_attribute_definition, canonicalize_static_group
from app.models.schema import Collection, Device, DeviceExtensionAttribute, InstalledApp
from app.observations.ledger import record_observation
from tests.patch_plan_fixtures import accounts, admin, flag_off, github, inventory, pytestmark, viewer  # noqa: F401
from tests.test_sweep_costs_db import statements


async def test_registry_conditions_and_page_answers(db, admin, viewer, inventory, flag_off):  # noqa: F811
    connection, app_hash, _ = inventory
    ids = select(Device.external_id, Device.id).where(Device.mdm_connection_id == connection, Device.platform == "macos")
    devices = dict((await db.execute(ids)).all())

    async def observe(observation):
        await record_observation(
            db, connection_id=connection, observation=observation, aperture_digest="fixture", trigger="sweep"
        )

    ea = f"ea:{connection}:19"
    group_key = f"group:{connection}:41"
    await observe(canonicalize_static_group({"id": "41", "name": "Pilot group"}))
    await observe(canonicalize_computer({"id": "3", "groupMemberships": [{"groupId": "17"}, {}]}, ["group_memberships"]))
    boolean = "field:general.remoteManagement.managed"
    for subject, managed in (("1", False), ("2", True)):
        await observe(
            canonicalize_computer(
                {
                    "id": subject,
                    "general": {"remoteManagement": {"managed": managed}},
                    "hardware": {"openRamSlots": int(managed)},
                    "groupMemberships": [{"groupId": "41"}, {}] if subject == "1" else [],
                }
            )
        )
    await observe(canonicalize_extension_attribute_definition({"id": "19", "name": "Update Ring", "dataType": "STRING"}))
    for subject, answers in (("1", ["Pilot", "50%", " "]), ("2", ["Beta"]), ("3", [])):
        db.add(
            DeviceExtensionAttribute(
                device_id=devices[subject], definition_id="19", name="Update Ring", values=answers, source="general"
            )
        )
    await db.commit()

    def rule(key, operator, value):
        return {"field": "attribute", "key": key, "operator": operator, "value": value}

    async def listing(key, rules, connection_id=connection):
        scope = {"connectionId": connection_id, "rules": rules}
        return await viewer.get("/api/devices", params={"deviceScope": json.dumps(scope), "withAttribute": key})

    async def assert_csv_parity(response):
        exported = await viewer.get("/api/devices/export.csv", params=response.request.url.params)
        assert exported.status_code == 200
        rows = csv.DictReader(StringIO(exported.text))
        assert len(rows.fieldnames) == 14 and rows.fieldnames[-1] == "Connection"
        assert [row["Serial number"] for row in rows] == [row["serialNumber"] for row in response.json()["items"]]

    for key in (boolean, ea):
        with statements() as seen:
            response = await listing(key, [rule(key, "unknown", "")])
        assert response.status_code == 200
        lookups = [
            sql
            for sql in seen
            if sql.startswith("SELECT observation_spans.mdm_connection_id, observation_spans.subject_id, observation_spans.label")
        ]
        assert len(lookups) == int(key == ea)
        if lookups:
            assert "(observation_spans.mdm_connection_id, observation_spans.subject_id) IN" in lookups[0]
            assert "collections.quarantined_extension_attributes" in lookups[0]

    for key, target, expected in (
        (boolean, "false", {"1": [False], "2": [True], "3": None}),
        ("field:hardware.openRamSlots", "0", {"1": [0], "2": [1], "3": None}),
        (ea, "Pilot", {"1": ["Pilot", "50%", " "], "2": ["Beta"], "3": []}),
        (group_key, "in", {"1": ["in"], "2": ["not_in"], "3": ["unknown"]}),
    ):
        for operator, ids in ((None, "123"), ("is", "1"), ("is_not", "2"), ("unknown", "3")):
            response = await listing(key, [rule(key, operator, "" if operator == "unknown" else target)] if operator else [])
            assert response.status_code == 200, response.text
            rows = {row["externalId"]: row["attributeValues"] for row in response.json()["items"]}
            assert rows == {i: expected[i] for i in ids}
            await assert_csv_parity(response)
    for operator, value, ids in (("is_not", "not_in", "1"), ("is_not", "unknown", "12"), ("is", "unknown", "3")):
        response = (await listing(group_key, [rule(group_key, operator, value)])).raise_for_status()
        assert {row["externalId"] for row in response.json()["items"]} == set(ids)
        await assert_csv_parity(response)
    for operator, expected in (("is", "1"), ("is_not", "2")):
        group = {"field": "group", "key": str(connection), "operator": operator, "value": "41"}
        for answer, device in (("Pilot", "1"), ("Beta", "2")):
            result = await listing(ea, [group, rule(ea, "is", answer)])
            assert [row["externalId"] for row in result.json()["items"]] == ([device] if device == expected else [])
            await assert_csv_parity(result)
    response = await listing(ea, [rule(ea, "contains", "%")])
    assert [row["externalId"] for row in response.json()["items"]] == ["1"]
    whitespace = await listing(ea, [rule(ea, "is", " ")])
    assert whitespace.json()["total"] == 1
    assert (await listing(boolean, [rule(boolean, "contains", "true")])).status_code == 422
    assert (await listing("field:definition.scriptDigest", [])).status_code == 422

    # The same ID on another Jamf connection cannot borrow an answer.
    remote = await db.scalar(
        select(Device).join(InstalledApp).where(InstalledApp.app_hash == app_hash, InstalledApp.version == "88")
    )
    db.add(DeviceExtensionAttribute(device_id=remote.id, definition_id="19", name="Other", values=["Pilot"], source="general"))
    await db.commit()
    response = await listing(ea, [rule(ea, "unknown", "")], remote.mdm_connection_id)
    assert response.json()["items"] and all(row["attributeValues"] is None for row in response.json()["items"])
    for operator, value in (("unknown", ""), ("is_not", "in")):
        response = (await listing(group_key, [rule(group_key, operator, value)], remote.mdm_connection_id)).raise_for_status()
        assert response.json()["total"] == 0
        await assert_csv_parity(response)
    scope = {"connectionId": connection, "rules": [rule(ea, "is", "Pilot")]}
    response = await admin.post("/api/application-patch-plans", json={"scope": scope, "appHashes": [app_hash]})
    assert response.status_code == 201, response.text
    assert "Update Ring" in response.json()["snapshot"]["scopeDescription"][-1]
    proposal = {"question": "Use this filter", "scope": scope}
    response = await admin.post("/api/application-patch-plans/propose-scope", json=proposal)
    assert response.status_code == 422 and "Edit the device filter manually" in response.text
    legacy = await listing(ea, [{"field": "ea", "key": "Update Ring", "value": "Pilot"}])
    assert legacy.json()["total"] == 1
    db.add(
        Collection(
            mdm_connection_id=connection, name="EA quarantine", kind="device_sweep", quarantined_extension_attributes=["19"]
        )
    )
    await db.commit()
    for key, rules in ((ea, []), (boolean, [rule(ea, "unknown", "")])):
        denied = await listing(key, rules)
        assert denied.status_code == 422 and "collection quarantine" in denied.json()["detail"]
        exported = await viewer.get("/api/devices/export.csv", params=denied.request.url.params)
        assert exported.status_code == (422 if rules else 200)
        if rules:
            assert exported.json() == denied.json()
