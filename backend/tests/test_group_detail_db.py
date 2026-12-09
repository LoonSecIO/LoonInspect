"""Observed definitions and membership through the authenticated group and chart endpoints."""

import json
import os
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from app.changes.derive import derive_and_record, merge_policy_settings
from app.core.database import session_for_tenant
from app.mdm.jamf.contract import (
    canonicalize_computer,
    canonicalize_extension_attribute_definition,
    canonicalize_smart_group,
    canonicalize_static_group,
)
from app.models.schema import Collection, Device, DeviceChange, MdmConnection
from app.observations.departure import reconcile_census
from app.observations.ledger import record_observation
from tests.test_route_sweep_db import _client, tenants  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_observed_groups_and_utc_membership(tenants):  # noqa: F811
    owner = tenants["t2"]
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=13)
    criteria = [
        {
            "priority": 1,
            "name": "Operating System Version",
            "andOr": "and",
            "searchType": "is",
            "value": "sample",
            "openingParen": True,
        },
        {"priority": 2, "name": "Rollout", "andOr": "or", "searchType": "like", "value": "sample", "closingParen": True},
    ]
    async with session_for_tenant(owner["tenant_id"]) as db:
        source = MdmConnection(name=uuid.uuid4().hex, provider="jamf", base_url="https://group.example.invalid")
        db.add(source)
        await db.flush()
        cid = source.id

        async def observe(observation, hours=0, connection=source):
            event = {"observation": observation, "collected_at": start + timedelta(hours=hours), "trigger": "sweep"}
            result = await record_observation(db, connection_id=connection.id, aperture_digest="test", **event)
            await derive_and_record(db, connection=connection, result=result, **event)

        criteria.append({"priority": 3, "name": "Duplicate", "value": "x"})
        db.add(Collection(mdm_connection_id=cid, name="Group detail", kind="webhook", quarantined_extension_attributes=["8"]))
        for gid, label in (("5", "Rollout"), ("6", "Operating System Version"), ("7", "Duplicate"), ("8", "Duplicate")):
            await observe(canonicalize_extension_attribute_definition({"id": gid, "name": label}))
        await observe(canonicalize_smart_group({"id": 7, "name": "Old"}))
        await observe(canonicalize_smart_group({"id": 7, "name": "Selected", "siteId": "1", "criteria": criteria[::-1]}), 24)
        await observe(canonicalize_static_group({"id": 8, "name": "Static"}), 96)
        await observe(canonicalize_static_group({"id": 9, "name": "Seen in inventory first"}), 96)
        peer = MdmConnection(name=uuid.uuid4().hex, provider="jamf", base_url="https://peer.example.invalid")
        db.add(peer)
        await db.flush()
        peer_id = peer.id
        await observe(canonicalize_extension_attribute_definition({"id": "12", "name": "Rollout"}), connection=peer)
        for connection, subject in [(source, "changing"), (source, "missing"), (source, "unmanaged"), (peer, "changing")]:
            identity = {"mdm_connection_id": connection.id, "mdm_provider": "jamf", "external_id": subject}
            db.add(Device(**identity, hostname=subject, serial_number=subject, managed=subject != "unmanaged"))
            await observe(canonicalize_computer({"id": subject}, ["general"]), connection=connection)

        async def membership(hour, ids, subject="changing", connection=source):
            raw = {"id": subject}
            if ids is not None:
                raw["groupMemberships"] = [{"groupId": str(gid)} for gid in ids]
            await observe(canonicalize_computer(raw, ["general"] if ids is None else ["group_memberships"]), hour, connection)

        long_id = "9" * 255
        for gid in ("7", long_id, "42&other=3"):
            await observe(canonicalize_smart_group({"id": gid, "name": "Selected"}), connection=peer)
        for hour, ids in [(49, []), (72, [7]), (95, [])]:
            await membership(hour, [9, *ids])
            await membership(hour, ids, "unmanaged")
            await membership(hour, ["7", long_id] if ids else [], connection=peer)
        await membership(96, [9, 7])
        census = await reconcile_census(
            db, connection_id=cid, subject_kind="computer_group", observed_ids=["7", "8"], at=start + timedelta(days=5)
        )
        assert [row.subject_id for row in census.departed] == ["9"]
        for hour, ids in [(145, [7]), (169, None), (217, [7, 9]), (265, None), (289, [7])]:
            await membership(hour, ids)
        edits = select(DeviceChange.change, DeviceChange.observed_at).filter_by(
            mdm_connection_id=cid, entry_kind="group_membership"
        )
        # Group 9's removals (hours 145 and 289) echo its departure and are collapsed. Its return at hour 217 is
        # compared with the last read of the memberships, hour 145, across the general-only read at 169: an edit.
        nines = (await db.execute(edits.where(DeviceChange.entry_identity["groupId"].astext == "9"))).all()
        assert [tuple(row) for row in nines] == [("added", start + timedelta(hours=217))]
        await db.commit()

    params = {"deviceScope": json.dumps({"rules": [{"field": "managed", "value": "true"}]})}
    path = f"/api/groups/{cid}/7"
    attr = f"group:{cid}:7"
    async with _client(owner) as client:

        async def get(url, query=params):
            return (await client.get(url, params=query)).raise_for_status().json()

        detail = await get(path)
        assert detail["criterionAttributes"] == {"Rollout": f"ea:{cid}:5"}
        assert detail["jamfUrl"] == "https://group.example.invalid/smartComputerGroups.html?id=7"
        assert (await get(f"/api/attributes/ea:{cid}:5"))["label"] == "Rollout"
        assert detail["criteria"] == criteria
        assert (detail["name"], detail["siteId"]) == ("Selected", "1")
        assert (detail["kind"], detail["membershipBasis"]) == ("smart", "last_inventory")
        assert [datetime.fromisoformat(d) for d in detail["definitionChanges"]] == [start + timedelta(days=1)]
        assert (detail["members"], detail["notMembers"], detail["unknown"], detail["attributeKey"]) == (1, 0, 1, attr)
        encoded = await get(f"/api/groups/{peer_id}/42%26other%3D3")
        assert encoded["jamfUrl"] == "https://peer.example.invalid/smartComputerGroups.html?id=42%26other%3D3"
        static = await get(f"/api/groups/{cid}/8")
        assert static["jamfUrl"] == "https://group.example.invalid/staticComputerGroups.html?id=8"
        assert (static["criteria"], static["membershipBasis"], static["kind"]) == ([], "manual_assignment", "static")
        assert any(row["key"] == attr and row["tracked"] for row in await get("/api/attributes", {}))
        summary = await get(f"/api/attributes/{attr}/breakdown", params | {"limit": 1})
        assert {r["value"]: r["count"] for r in summary["rows"]} == {"in": 1, "not_in": 0, "unknown": 1}
        for value, names in [("in", ["changing"]), ("not_in", []), ("unknown", ["missing"])]:
            scoped = json.loads(params["deviceScope"])
            scoped["rules"].append({"field": "attribute", "key": attr, "operator": "is", "value": value})
            devices = await get("/api/devices", {"deviceScope": json.dumps(scoped), "withAttribute": attr})
            assert [row["hostname"] for row in devices["items"]] == names
            assert all(row["attributeValues"] == [value] for row in devices["items"])
        foreign_scope = {"deviceScope": json.dumps({"connectionId": owner["connection_id"]})}
        assert (await get(f"/api/attributes/{attr}/breakdown", foreign_scope))["total"] == 0
        assert (await get("/api/devices", foreign_scope | {"mdmConnectionId": cid, "withAttribute": attr}))["total"] == 0
        history = await get(f"/api/attributes/{attr}/history")
        assert history["reason"] is None
        days = {row["day"]: dict(zip(history["values"], row["counts"], strict=True)) for row in history["days"]}
        assert days[(start + timedelta(days=1)).date().isoformat()]["unknown"] == 2
        for day, inside in [(2, 0), (3, 0), (4, 1), (5, 1)]:
            assert days[(start + timedelta(days=day)).date().isoformat()] == {"in": inside, "not_in": 1 - inside, "unknown": 1}
        window = params | {"since": (start + timedelta(days=3)).isoformat(), "until": (start + timedelta(days=4)).isoformat()}

        async def recorded(key):
            return (await get("/api/changes", window | {"attributeKey": key}))["items"]

        for connection, gid in ((cid, "7"), (peer_id, "7"), (peer_id, long_id)):
            rows = await recorded(f"group:{connection}:{gid}")
            assert [(r["change"], r["subjectId"], r["mdmConnectionId"]) for r in rows] == [
                ("removed", "changing", connection),
                ("added", "changing", connection),
            ]
            assert all(r["entryIdentity"]["groupId"] == gid and r["subjectKind"] == "computer" for r in rows)
        # Group 9's occupied day is inventory evidence only.
        assert await recorded(f"group:{cid}:9") == []
        later = await get(f"/api/attributes/group:{cid}:8/history")
        unknown = later["values"].index("unknown")
        assert [row["counts"][unknown] for row in later["days"]] == [2, 2, 2, 2, 1, 1, 1, 2, 2, 1, 1, 2, 1, 1]
        # Day five is the catalog departure; day six is the first inventory that excludes the group.
        states = ["unknown"] * 2 + ["in"] * 4 + ["not_in", "unknown", "unknown", "in", "in", "unknown", "not_in", "not_in"]
        for width in (2, 4, 6, 8, 14):
            timeline = await get(f"/api/attributes/group:{cid}:9/history", params | {"days": width})
            # Day nine holds the recorded return; a window that starts after it has none.
            assert timeline["reason"] == (None if width >= 5 else "no_changes_recorded")
            for row, state in zip(timeline["days"], states[-width:], strict=True):
                counts = dict(zip(timeline["values"], row["counts"], strict=True))
                assert {key: n for key, n in counts.items() if n} == dict(Counter(["unknown", state]))
        async with session_for_tenant(owner["tenant_id"]) as db:
            source = await db.get(MdmConnection, cid)
            source.base_url = "https://reader:private@group.example.invalid"
            await merge_policy_settings(db, {"mutedGroups": ["7"]})
            await db.commit()
        assert (await get(f"/api/attributes/{attr}/history"))["reason"] == "muted"
        detail = await get(path)
        assert detail["members"] == 1 and detail["jamfUrl"] is None
    async with _client(tenants["t1"]) as foreign:
        for url in (path, f"/api/attributes/{attr}/breakdown", f"/api/attributes/{attr}/history"):
            assert (await foreign.get(url)).status_code == 404
    async with session_for_tenant(owner["tenant_id"]) as db:
        await db.execute(delete(Device).where(Device.mdm_connection_id.in_([cid, peer_id])))
        await db.execute(delete(MdmConnection).where(MdmConnection.id.in_([cid, peer_id])))
        await db.commit()
