"""Observed definitions and membership through the authenticated group and chart endpoints."""

import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete

from app.changes.derive import derive_and_record, merge_policy_settings
from app.core.database import session_for_tenant
from app.mdm.jamf.contract import canonicalize_computer, canonicalize_smart_group, canonicalize_static_group
from app.models.schema import Device, MdmConnection
from app.observations.ledger import record_observation
from tests.test_route_sweep_db import _client, tenants  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_observed_groups_and_utc_membership(tenants):  # noqa: F811
    owner = tenants["t2"]
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=5)
    criteria = [
        {"priority": 1, "name": "Model", "andOr": "and", "searchType": "is", "value": "sample", "openingParen": True},
        {"priority": 2, "name": "Site", "andOr": "or", "searchType": "like", "value": "sample", "closingParen": True},
    ]
    async with session_for_tenant(owner["tenant_id"]) as db:
        source = MdmConnection(name=uuid.uuid4().hex, provider="jamf", base_url="https://group.example.invalid")
        db.add(source)
        await db.flush()
        cid = source.id

        async def observe(observation, hours=0):
            stamp = start + timedelta(hours=hours)
            result = await record_observation(
                db, connection_id=cid, observation=observation, aperture_digest="test", trigger="sweep", collected_at=stamp
            )
            await derive_and_record(
                db, connection=source, observation=observation, result=result, trigger="sweep", collected_at=stamp
            )

        await observe(canonicalize_smart_group({"id": 7, "name": "Old"}))
        await observe(canonicalize_smart_group({"id": 7, "name": "Selected", "siteId": "1", "criteria": criteria[::-1]}), 24)
        await observe(canonicalize_static_group({"id": 8, "name": "Static"}), 96)
        await observe(canonicalize_static_group({"id": 9, "name": "Seen in inventory first"}), 96)
        for subject in ("changing", "missing", "unmanaged"):
            db.add(
                Device(
                    mdm_connection_id=cid,
                    external_id=subject,
                    mdm_provider="jamf",
                    hostname=subject,
                    serial_number=subject,
                    managed=subject != "unmanaged",
                )
            )
            await observe(canonicalize_computer({"id": subject}, ["general"]))
        for hour, version in [(1, "1"), (2, "2")]:
            await observe(canonicalize_computer({"id": "unmanaged", "operatingSystem": {"version": version}}), hour)
        for hours, groups in [(49, []), (73, [{"groupId": "7"}]), (74, []), (97, [{"groupId": "7"}])]:
            groups.append({"groupId": "9"})
            await observe(canonicalize_computer({"id": "changing", "groupMemberships": groups}, ["group_memberships"]), hours)
        await db.commit()

    params = {"deviceScope": json.dumps({"rules": [{"field": "managed", "value": "true"}]})}
    path = f"/api/groups/{cid}/7"
    attr = f"group:{cid}:7"
    async with _client(owner) as client:

        async def get(url, query=params):
            response = await client.get(url, params=query)
            assert response.status_code == 200, response.text
            return response.json()

        detail = await get(path)
        assert detail["criteria"] == criteria
        assert (detail["name"], detail["siteId"], detail["kind"], detail["membershipBasis"]) == (
            "Selected",
            "1",
            "smart",
            "last_inventory",
        )
        assert [datetime.fromisoformat(d) for d in detail["definitionChanges"]] == [start + timedelta(days=1)]
        assert (detail["members"], detail["notMembers"], detail["unknown"], detail["attributeKey"]) == (1, 0, 1, attr)
        static = await get(f"/api/groups/{cid}/8")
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
        history = await get(f"/api/attributes/{attr}/history")
        days = {row["day"]: dict(zip(history["values"], row["counts"], strict=True)) for row in history["days"]}
        assert days[(start + timedelta(days=1)).date().isoformat()]["unknown"] == 2
        for day, inside in [(2, 0), (3, 0), (4, 1), (5, 1)]:
            assert days[(start + timedelta(days=day)).date().isoformat()] == {"in": inside, "not_in": 1 - inside, "unknown": 1}
        later = await get(f"/api/attributes/group:{cid}:8/history")
        unknown = later["values"].index("unknown")
        assert [row["counts"][unknown] for row in later["days"][-4:]] == [2, 2, 1, 1]
        positive = await get(f"/api/attributes/group:{cid}:9/history")
        assert [row["counts"][positive["values"].index("in")] for row in positive["days"][-5:]] == [0, 1, 1, 1, 1]
        async with session_for_tenant(owner["tenant_id"]) as db:
            await merge_policy_settings(db, {"mutedGroups": ["7"]})
            await db.commit()
        assert (await get(f"/api/attributes/{attr}/history"))["reason"] == "muted"
        assert (await get(path))["members"] == 1
    async with _client(tenants["t1"]) as foreign:
        for url in (path, f"/api/attributes/{attr}/breakdown", f"/api/attributes/{attr}/history"):
            assert (await foreign.get(url)).status_code == 404
    async with session_for_tenant(owner["tenant_id"]) as db:
        await db.execute(delete(Device).where(Device.mdm_connection_id == cid))
        await db.execute(delete(MdmConnection).where(MdmConnection.id == cid))
        await db.commit()
