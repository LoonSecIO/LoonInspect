"""Walk production change encodings and census intervals through the authenticated history route."""

import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from app.changes.derive import derive_and_record, merge_policy_settings
from app.core.config import settings
from app.core.database import session_for_tenant
from app.mdm.jamf.contract import (
    EXTENSION_ATTRIBUTE_CARRIERS,
    SECTIONS,
    canonicalize_computer,
    canonicalize_extension_attribute_definition,
)
from app.models.schema import Collection, Device, DeviceExtensionAttribute, MdmConnection, SubjectDeparture
from app.observations.ledger import record_observation
from tests.test_route_sweep_db import _client, tenants  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]

# The five display sections with their extension attribute lists, each empty. The contract reads a Mac's attributes only
# from an answer that carries all six lists (#1320), so a record here that reports attributes carries these too.
DISPLAY_LISTS = {SECTIONS[name].response_key: {"extensionAttributes": []} for name in EXTENSION_ATTRIBUTE_CARRIERS}


async def test_history_from_observations_and_census(tenants, monkeypatch):  # noqa: F811
    tenant = tenants["t2"]
    marker = uuid.uuid4().hex
    now = datetime.now(UTC)
    baseline = (now - timedelta(days=20)).replace(hour=0, minute=0, second=0, microsecond=0)
    async with session_for_tenant(tenant["tenant_id"]) as db:
        source = MdmConnection(name=marker, provider="jamf", base_url="https://jamf.example.invalid")
        db.add(source)
        await db.flush()
        cid = source.id

        async def observe(observation, stamp, source=source):
            cid = source.id
            result = await record_observation(
                db, connection_id=cid, observation=observation, aperture_digest=marker, collected_at=stamp, trigger="sweep"
            )
            await derive_and_record(
                db, connection=source, observation=observation, result=result, collected_at=stamp, trigger="sweep"
            )

        await observe(canonicalize_extension_attribute_definition({"id": marker, "name": "Choices"}), baseline)

        async def device(connection, subject, managed=True):
            mac = Device(
                mdm_connection_id=connection,
                external_id=subject,
                mdm_provider="jamf",
                serial_number=subject,
                hostname=subject,
                managed=managed,
            )
            db.add(mac)
            await db.flush()
            return mac

        for subject, enrollment in (("old", 0), ("late", 2), ("gone", 0), ("outside", 0)):
            mac = await device(cid, subject, subject != "outside")
            edits = [(enrollment, 0, "A", [])]
            if subject == "old":
                edits += [
                    (1, 0, "B", ["one"]),
                    (1, 1, "C", ["two", "two", "three"]),
                    (2, 0, "C", None),
                    (3, 0, "C", [str(n) for n in range(14)]),
                ]
            for offset, hour, model, answers in edits:
                raw = DISPLAY_LISTS | {
                    "id": subject,
                    "hardware": {"modelIdentifier": model, "extensionAttributes": []},
                    "extensionAttributes": [] if answers is None else [{"definitionId": marker, "values": answers}],
                }
                await observe(canonicalize_computer(raw), baseline + timedelta(days=offset, hours=hour))
            if subject == "old":
                await observe(canonicalize_computer({"id": subject}, ["general"]), now)
            db.add(DeviceExtensionAttribute(device_id=mac.id, definition_id=marker, values=answers, source="general"))
        for subject, gone, returned in (("gone", 2, None), ("late", 4, 6)):
            db.add(
                SubjectDeparture(
                    mdm_connection_id=cid,
                    subject_kind="computer",
                    subject_id=subject,
                    departed_at=baseline + timedelta(days=gone),
                    returned_at=baseline + timedelta(days=returned) if returned else None,
                )
            )
        peer = MdmConnection(name=marker + "-peer", provider="jamf", base_url="https://peer.example.invalid")
        db.add(peer)
        await db.flush()
        peer_id = peer.id
        mac = await device(peer_id, "old")
        db.add(DeviceExtensionAttribute(device_id=mac.id, definition_id=marker, values=["foreign-value"], source="general"))
        await record_observation(
            db,
            connection_id=peer_id,
            observation=canonicalize_computer(DISPLAY_LISTS | {"id": "old", "extensionAttributes": []}),
            collected_at=baseline,
            aperture_digest=marker,
            trigger="sweep",
        )
        # Both connections use the same definition ID and label. Include an empty-answer
        # removal and addition on a Mac whose departure tail has since expired.
        for connection, subject in ((source, "gone"), (source, "outside"), (peer, "old")):
            for minutes, present in ((1, True), (1440, False), (2879, True), (2880, False)):
                entries = [{"definitionId": marker, "name": "Choices", "values": []}] if present else []
                obs = canonicalize_computer(DISPLAY_LISTS | {"id": subject, "extensionAttributes": entries})
                await observe(obs, baseline + timedelta(minutes=minutes), connection)
        await db.commit()
    scope = {"connectionId": cid, "rules": [{"field": "managed", "value": "true"}]}
    params = {"deviceScope": json.dumps(scope), "days": 30}
    async with _client(tenant) as client:

        async def read(key, **extra):
            response = await client.get(f"/api/attributes/{key}/history", params=params | extra)
            assert response.status_code == 200, response.text
            return response.json()

        result = await read("field:hardware.modelIdentifier")
        query = {
            "since": (baseline + timedelta(days=1)).isoformat(),
            "until": (baseline + timedelta(days=2)).isoformat(),
            "deviceScope": json.dumps({"rules": [{"field": "managed", "value": "true"}]}),
            "attributeKey": f"ea:{cid}:{marker}",
        }

        async def changes(**extra):
            return (await client.get("/api/changes", params=query | extra)).raise_for_status().json()

        feed = await changes()
        assert {(r["mdmConnectionId"], r["subjectId"]) for r in feed["items"]} == {(cid, "gone"), (cid, "old")}
        assert [r["change"] for r in feed["items"] if r["subjectId"] == "gone"] == ["added", "removed"]
        assert feed["total"] == 4 and feed["devicesTotal"] == 2
        page = await changes(page=2, pageSize=1)
        assert page["total"] == 4 and page["items"] == feed["items"][1:2]
        scalar = await changes(attributeKey="field:hardware.modelIdentifier")
        assert [r["newValue"]["value"] for r in scalar["items"]] == ["C", "B"]
        async with _client(tenants["t1"]) as foreign:
            assert (await foreign.get("/api/changes", params=query)).status_code == 422
        by_date = {row["day"]: row for row in result["days"]}

        def day(offset):
            return by_date[(baseline.date() + timedelta(days=offset)).isoformat()]

        assert day(1)["total"] == 2
        assert dict(zip(result["values"], day(1)["counts"], strict=True))["C"] == 1
        assert "B" not in result["values"]
        assert [day(n)["total"] for n in (2, 4, 6)] == [2, 1, 2]
        narrow = await read("field:hardware.modelIdentifier", days=3)
        for row in narrow["days"]:
            wide = by_date[row["day"]]
            assert row["notReported"] == wide["notReported"] == int(row["day"] == now.date().isoformat())
            assert dict(zip(narrow["values"], row["counts"], strict=True)) == dict(
                zip(result["values"], wide["counts"], strict=True)
            )
        assert (await read("field:hardware.openRamSlots"))["reason"] == "not_tracked"
        assert (await read("field:hardware.serialNumber"))["reason"] == "not_chartable"
        assert (await read("field:operating_system.version"))["reason"] == "no_changes_recorded"
        monkeypatch.setattr(settings, "change_log_retention_days", 3)
        short = await read("field:hardware.modelIdentifier")
        assert short["since"] == (now.date() - timedelta(days=3)).isoformat() and len(short["days"]) == 4
        monkeypatch.setattr(settings, "change_log_retention_days", 0)

        key = f"ea:{cid}:{marker}"
        path = f"/api/attributes/{key}/history"
        assert (await client.get(path, params=params)).status_code == 403
        toggle = f"/api/attributes/ea/{cid}/{marker}/chartability"
        assert (await client.put(toggle, json={"chartable": True})).is_success
        result = await read(key)
        assert result["reason"] == "too_many_values" and len(result["values"]) == 12
        by_date = {row["day"]: row for row in result["days"]}
        assert day(1)["other"] == 1 and day(1)["noValue"] == 1
        assert day(2)["notReported"] == 1 and day(2)["noValue"] == 1
        assert day(3)["other"] == 1 and sum(day(3)["counts"]) == 12
        peer_only = await read(key, deviceScope=json.dumps({"connectionId": peer_id}))
        assert peer_only["values"] == [] and peer_only["days"][-1]["notReported"] == 1
        assert peer_only["reason"] == "no_changes_recorded"
        assert (await client.get(f"/api/attributes/ea:{peer_id}:{marker}/history")).status_code == 404
        async with _client(tenants["t1"]) as foreign:
            assert (await foreign.get(path, params=params)).status_code == 404
        async with session_for_tenant(tenant["tenant_id"]) as db:
            await merge_policy_settings(db, {"entries": {"extension_attribute.added": False}})
            await db.commit()
        assert (await read(key))["reason"] == "not_tracked"
        async with session_for_tenant(tenant["tenant_id"]) as db:
            await merge_policy_settings(db, {"mutedExtensionAttributes": [marker]})
            await db.commit()
        assert (await read(key))["reason"] == "muted"
        async with session_for_tenant(tenant["tenant_id"]) as db:
            db.add(Collection(mdm_connection_id=cid, name=marker, kind="webhook", quarantined_extension_attributes=[marker]))
            await db.commit()
        assert (await client.get(path, params=params)).status_code == 404
    async with session_for_tenant(tenant["tenant_id"]) as db:
        ours = Device.mdm_connection_id.in_([cid, peer_id])
        await db.execute(
            delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(select(Device.id).where(ours)))
        )
        await db.execute(delete(Device).where(ours))
        await db.execute(delete(MdmConnection).where(MdmConnection.id.in_([cid, peer_id])))
        await db.commit()
