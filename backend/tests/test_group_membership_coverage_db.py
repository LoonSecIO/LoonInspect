"""Membership coverage from raw Jamf inventory through the public group readers."""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.mdm.jamf.contract import canonicalize_static_group
from app.mdm.service import ingest_computer
from app.models.schema import Device, DeviceChange, ObservationSpan
from tests.explain_http_fixtures import click  # noqa: F401
from tests.test_changes_prompt_db import _reply
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_change_db import record
from tests.test_explain_settings_db import accounts, admin, pytestmark  # noqa: F401


async def test_legacy_and_partial_censuses(db, connection, admin, click):  # noqa: F811
    cid = connection.id
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)
    for gid in ("7", "8"):
        await record(db, connection, canonicalize_static_group({"id": gid, "name": gid}), start)

    async def ingest(day, items):
        raw = {"id": "17", "general": {"reportDate": (start + timedelta(days=day)).isoformat()}, "groupMemberships": items}
        result = await ingest_computer(
            db, connection, raw, aperture_digest="inventory", trigger="sweep", sections=["group_memberships"]
        )
        await db.commit()
        return result

    async def totals(gid, expected):
        params = {"deviceScope": json.dumps({"connectionId": cid})}
        listed = (await admin.get("/api/groups", params=params)).raise_for_status().json()["items"]
        detail = (await admin.get(f"/api/groups/{cid}/{gid}", params=params)).raise_for_status().json()
        for row in (detail, next(r for r in listed if r["id"] == gid)):
            assert (row["members"], row["notMembers"], row["unknown"]) == expected

    first = await ingest(0, [{"groupId": 7}])
    await db.execute(update(ObservationSpan).where(ObservationSpan.id == first.span_id).values(group_memberships_complete=None))
    await db.commit()
    await totals("7", (1, 0, 0))
    await totals("8", (0, 0, 1))
    empty = await ingest(1, [])
    # Same persisted content, IDs and removal as a legacy upgrade.
    await db.execute(update(ObservationSpan).where(ObservationSpan.id == empty.span_id).values(group_memberships_complete=None))
    await db.commit()
    await totals("7", (0, 0, 1))
    path = f"/api/attributes/group:{cid}:7/history"
    legacy = (await admin.get(path, params={"days": 7})).raise_for_status().json()
    assert [legacy["values"][row["counts"].index(1)] for row in legacy["days"]] == ["in"] + ["unknown"] * 6
    assert (await ingest(0, [])).outcome == "stale"
    repaired = await ingest(1, [])
    assert repaired.outcome == "changed" and repaired.head_digest == empty.head_digest and not repaired.changed_sections
    assert (await ingest(1, [])).outcome == "repeat"
    assert (await ingest(2, [])).outcome == "unchanged"
    await totals("7", (0, 1, 0))
    device_id = await db.scalar(select(Device.id).filter_by(mdm_connection_id=cid, external_id="17"))
    incomplete = await ingest(2.5, None)
    assert incomplete.head_digest == repaired.head_digest and incomplete.outcome == "changed"
    observation = (await admin.get(f"/api/devices/{device_id}/observation")).raise_for_status().json()
    assert next(s["state"] for s in observation["sections"] if s["name"] == "group_memberships") == "not_observed"
    await ingest(2.75, [])

    partial = [{"groupId": 7}, {"groupName": "Unidentified"}]
    await ingest(3, partial)
    await totals("7", (1, 0, 0))
    await totals("8", (0, 0, 1))
    _, provider = click
    provider.body = _reply('{"summary":"Observed membership.","inference":null}')
    for gid, state in (("7", "in"), ("8", "unknown")):
        target = {"kind": "group_membership", "subject": {"key": f"group:{cid}:{gid}", "deviceId": device_id}}
        evidence = (await admin.post("/api/explain", json=target)).raise_for_status().json()
        assert next(f["value"] for f in evidence["facts"] if f["kind"] == "membership") == state
        rule = {"field": "group", "key": str(cid), "value": gid, "operator": "is" if gid == "7" else "is_not"}
        response = await admin.post("/api/explain", json=target | {"deviceScope": {"rules": [rule]}})
        assert response.status_code == (200 if gid == "7" else 404)

    await ingest(3.5, [{"groupId": "7"}])
    await ingest(4, None)
    await ingest(5, partial)
    await ingest(6, [])
    changes = select(DeviceChange.observed_at, DeviceChange.change).filter_by(
        mdm_connection_id=cid, entry_kind="group_membership"
    )
    assert [(stamp, op) for stamp, op in await db.execute(changes.order_by(DeviceChange.observed_at))] == [
        (start + timedelta(days=1), "removed"),  # original legacy record
        (start + timedelta(days=3), "added"),
        (start + timedelta(days=6), "removed"),
    ]
    history = (await admin.get(path, params={"days": 7})).raise_for_status().json()
    assert [history["values"][row["counts"].index(1)] for row in history["days"]] == [
        "in",
        "not_in",
        "not_in",
        "in",
        "unknown",
        "in",
        "not_in",
    ]
