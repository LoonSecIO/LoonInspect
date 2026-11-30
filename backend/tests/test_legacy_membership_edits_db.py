"""Retained Jamf edits through the Changes feed and the two facts-only Explain actions."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update

from app.mdm.jamf.contract import canonicalize_static_group
from app.mdm.service import ingest_computer
from app.models.schema import Device, DeviceChange, ObservationSpan
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_change_db import record
from tests.test_explain_settings_db import accounts, admin, pytestmark  # noqa: F401


async def test_retained_membership_edits(db, connection, admin):  # noqa: F811
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=4)
    cid = connection.id
    key = f"group:{cid}:7"
    for gid in ("7", "8"):
        await record(db, connection, canonicalize_static_group({"id": gid, "name": gid}), start)

    async def ingest(day, groups):
        raw = {"id": "17", "general": {"reportDate": (start + timedelta(days=day)).isoformat()}, "groupMemberships": groups}
        result = await ingest_computer(
            db, connection, raw, trigger="sweep", aperture_digest="inventory", sections=["group_memberships"]
        )
        await db.commit()
        return result.span_id

    async def changes(params):
        return (await admin.get("/api/changes", params=params)).raise_for_status().json()

    async def facts(kind, subject):
        reply = (await admin.post("/api/explain", json={"kind": kind, "subject": subject})).raise_for_status().json()
        assert reply["reason"] == "flag_off" and reply["summary"] is None
        return reply["facts"]

    present = [{"groupId": 7}, {"groupId": 8}, {"groupName": "Unidentified"}]
    await ingest(0, [])
    await ingest(1, present)
    absent = await ingest(2, [])
    device = await db.scalar(select(Device.id).filter_by(mdm_connection_id=cid, external_id="17"))
    subject = {"key": key, "deviceId": device}

    async def check_since(state, confirming_edit=None):
        evidence = {f["kind"]: f for f in await facts("group_membership", subject)}
        assert evidence["membership"]["value"] == state
        since = evidence["membership_since"]
        if confirming_edit:
            assert datetime.fromisoformat(since["value"]) == datetime.fromisoformat(confirming_edit["observedAt"])
            assert since["reference"] == {"target": "change", "key": str(confirming_edit["id"])}
        else:
            assert since["value"] == "No confirming membership change recorded" and since["reference"] is None

    by_group = {"attributeKey": key}
    removed = (await changes(by_group))["items"][0]
    await check_since("not_in", removed)
    await ingest(3, present)
    added, removed, first_add = (await changes(by_group))["items"]
    assert [r["change"] for r in (added, removed, first_add)] == ["added", "removed", "added"]
    assert all(r["membershipEditEvidence"] is None for r in (added, removed, first_add))
    await check_since("in", added)

    # A pre-upgrade span can contain the same empty list without recording its coverage.
    # The neighboring positive sightings are valid even though their lists are partial.
    await db.execute(update(ObservationSpan).where(ObservationSpan.id == absent).values(group_memberships_complete=None))
    await db.commit()
    feed = await changes(by_group)
    assert (feed["total"], feed["devicesTotal"]) == (3, 1)
    assert feed["items"] == [
        added | {"membershipEditEvidence": "unverified_absence"},
        removed | {"membershipEditEvidence": "unverified_absence"},
        first_add,
    ]
    await check_since("in")  # An older confirmed addition must not supply the date either.

    device_feed = await changes({"connectionId": cid, "subjectKind": "computer", "subjectId": "17"})
    assert all(row in device_feed["items"] for row in feed["items"])
    for row, day, text in (
        (added, 3, "Earlier membership is unverified"),
        (removed, 2, "Membership at this observation is unverified"),
    ):
        bounds = {"since": (start + timedelta(days=day)).isoformat(), "until": (start + timedelta(days=day + 1)).isoformat()}
        assert (await changes(by_group | bounds))["items"] == [next(r for r in feed["items"] if r["id"] == row["id"])]
        operations = [f for f in await facts("change", {"changeId": row["id"]}) if f["kind"] == "operation"]
        assert operations[0]["reference"]["key"] == str(row["id"])
        # The other group's edit in the same observation is qualified in the related events too.
        assert len(operations) == 2 and all(text in f["value"] for f in operations)

    # Retention can also prune this span and null the recorded foreign keys.
    await db.execute(delete(ObservationSpan).where(ObservationSpan.id == absent))
    await db.commit()
    retained = (await changes(by_group))["items"]
    assert [(r["id"], r["membershipEditEvidence"]) for r in retained] == [
        (added["id"], "unverified_absence"),
        (removed["id"], "unverified_absence"),
        (first_add["id"], None),
    ]
    assert retained[0]["previousSpanId"] is None and retained[1]["spanId"] is None
    await check_since("in")


async def check_legacy_group_id_edits(client, cid, device_id, subject):
    key = f"group:{cid}:7"
    device = {"subjectId": subject, "subjectKind": "computer", "connectionId": cid}
    feed = (await client.get("/api/changes", params=device)).raise_for_status().json()
    rows = [r for r in feed["items"] if r["entryKind"] == "group_membership"]
    assert len(rows) == 4
    identified = [r for r in rows if r["entryIdentity"]["groupId"] is not None]
    assert sorted(r["change"] for r in identified) == ["added", "removed"]
    group_feed = (await client.get("/api/changes", params={"attributeKey": key})).raise_for_status().json()
    assert group_feed["items"] == identified
    qualifications = {}
    for row in rows:
        listed = row in identified
        assert row["membershipEditEvidence"] == ("listed_both" if listed else "unidentified")
        label = {"added": "Recorded addition.", "removed": "Recorded removal."}[row["change"]]
        note = (
            "Both observations listed the Mac in this group."
            if listed
            else ("The entry has no usable Jamf group ID. Which group it refers to is unknown.")
        )
        qualifications[str(row["id"])] = f"{label} {note}"
    for row in rows:
        response = await client.post("/api/explain", json={"kind": "change", "subject": {"changeId": row["id"]}})
        body = response.raise_for_status().json()
        operations = [f for f in body["facts"] if f["kind"] == "operation"]
        assert body["reason"] == "flag_off" and operations[0]["reference"]["key"] == str(row["id"])
        assert all(f["value"] == qualifications[f["reference"]["key"]] for f in operations)

    response = await client.post(
        "/api/explain", json={"kind": "group_membership", "subject": {"key": key, "deviceId": device_id}}
    )
    facts = {f["kind"]: f for f in response.raise_for_status().json()["facts"]}
    assert facts["membership"]["value"] == "in"
    assert facts["membership_since"]["value"] == "No confirming membership change recorded"
    assert facts["membership_since"]["reference"] is None
    history = (await client.get(f"/api/attributes/{key}/history", params={"days": 4})).raise_for_status().json()
    assert history["reason"] == "no_changes_recorded"
    assert history["values"] == ["in"] and len(history["days"]) == 4
    assert all(d["counts"] == [1] for d in history["days"])


async def test_legacy_group_aliases_and_unidentified_entries(db, connection, admin):  # noqa: F811
    cid, subject = connection.id, "83"
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=3)
    await record(db, connection, canonicalize_static_group({"id": "7", "name": "Pilots"}), start)
    num, string, unnamed = {"groupId": 7, "smartGroup": False}, {"groupId": "7", "smartGroup": False}, {"smartGroup": True}
    spans = []
    for day, groups in enumerate(([num], [string, unnamed], [string])):
        stamp = start + timedelta(days=day)
        result = await ingest_computer(
            db,
            connection,
            {"id": subject, "general": {"reportDate": stamp.isoformat()}, "groupMemberships": groups},
            sections=["group_memberships"],
            trigger="sweep",
            aperture_digest="inventory",
        )
        spans.append(result.span_id)
    # These four edit shapes and NULL coverage are the rows retained after upgrading from ff95aa79.
    for day, op, body in ((1, "removed", num), (1, "added", string), (1, "added", unnamed), (2, "removed", unnamed)):
        stamp = start + timedelta(days=day)
        db.add(
            DeviceChange(
                mdm_connection_id=cid,
                subject_id=subject,
                subject_kind="computer",
                span_id=spans[day],
                previous_span_id=spans[day - 1],
                observed_at=stamp,
                collected_at=stamp,
                trigger="sweep",
                section="group_memberships",
                entry_kind="group_membership",
                entry_identity={"groupId": body.get("groupId")},
                change=op,
                level="normal",
                old_value=body if op == "removed" else None,
                new_value=body if op == "added" else None,
                policy_version="v0",
            )
        )
    await db.execute(update(ObservationSpan).where(ObservationSpan.id.in_(spans)).values(group_memberships_complete=None))
    await db.commit()
    device_id = await db.scalar(select(Device.id).filter_by(mdm_connection_id=cid, external_id=subject))
    await check_legacy_group_id_edits(admin, cid, device_id, subject)
