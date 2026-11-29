import csv
import json
import os
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import Mock

import pytest
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update

from app.api import devices
from app.core import audit
from app.core.config import settings
from app.models.schema import Device, MdmConnection, Run
from tests.patch_plan_fixtures import accounts, github, inventory, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
async def test_export_streams_matching_rows_and_audits_viewer(db, inventory, viewer, monkeypatch, prefix):  # noqa: F811
    source, _, _ = inventory
    where = (Device.mdm_connection_id == source, Device.platform == "macos")
    await db.execute(update(Device).where(*where).values(os_version="14.10", site="North"))
    hostname = prefix + 'inventory,"value"\r\nnext line'
    await db.execute(update(Device).where(*where, Device.external_id == "1").values(hostname=hostname))
    await db.commit()
    scope = json.dumps({"connectionId": source, "rules": []})
    filters = {"deviceScope": scope, "site": "North", "osVersionOperator": "gt", "osVersion": "14.9"}
    listing = await viewer.get("/api/devices", params=filters)
    assert listing.status_code == 200
    expected = listing.json()["items"]
    assert len(expected) == 3
    logger = Mock()
    monkeypatch.setattr(audit, "_audit_logger", lambda tenant: logger)
    monkeypatch.setattr(devices, "_CSV_BATCH", 1)
    original = StreamingResponse.stream_response
    chunks = []

    async def observe_stream(response, send):
        async def receive_chunk(message):
            if message["type"] == "http.response.body" and message["more_body"]:
                chunks.append(message["body"])
                if len(chunks) == 1:
                    # Header delivered, cursor still to consume: the preflight count and
                    # the body must use the same snapshot even across this committed edit.
                    await db.execute(update(Device).where(*where).values(site="South"))
                    await db.commit()
            await send(message)

        await original(response, receive_chunk)

    monkeypatch.setattr(StreamingResponse, "stream_response", observe_stream)
    response = await viewer.get("/api/devices/export.csv", params={**filters, "pageSize": 1, "page": 2, "ignored": "omit"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert len(chunks) == 1 + len(expected)
    rows = list(csv.DictReader(StringIO(response.text)))
    assert [r["Serial number"] for r in rows] == [d["serialNumber"] for d in expected]
    assert rows[0]["Hostname"] == "'" + hostname
    assert all(row["Site"] == "North" for row in rows)
    events = [json.loads(call.args[0]) for call in logger.info.call_args_list]
    (event,) = [e for e in events if e["action"] == "device.exported"]
    assert event["actor_label"] == "policy-viewer@example.com"
    assert event["metadata"]["filters"] == {key: [value] for key, value in filters.items()}
    assert event["metadata"]["row_count"] == len(rows)


@pytest.mark.parametrize("version", [False, True])
async def test_export_cap_applies_to_matches_before_paging(db, inventory, viewer, monkeypatch, version):  # noqa: F811
    source, _, _ = inventory
    filters = {"mdmConnectionId": source, "platform": "macos", "pageSize": 1}
    if version:
        await db.execute(update(Device).where(Device.mdm_connection_id == source).values(os_version="14.10"))
        await db.commit()
        filters.update(osVersionOperator="regex", osVersion=r"^14\.")
    monkeypatch.setattr(settings, "device_export_row_cap", 2)
    response = await viewer.get("/api/devices/export.csv", params=filters)
    assert response.status_code == 413
    assert (
        response.json()["detail"]
        == "The export exceeds 2 devices. Narrow the device filter by connection, site, or department and retry."
    )
    monkeypatch.setattr(settings, "device_export_row_cap", 3)
    ok = await viewer.get("/api/devices/export.csv", params=filters)
    assert ok.status_code == 200 and len(list(csv.DictReader(StringIO(ok.text)))) == 3
    empty = await viewer.get("/api/devices/export.csv", params={**filters, "site": "absent"})
    assert empty.status_code == 200 and len(list(csv.reader(StringIO(empty.text)))) == 1


@pytest.mark.parametrize("newer_run", [{"coverage_scope": {"kind": "recent_activity"}}, {"trigger": "webhook"}])
async def test_checkpoints_follow_only_represented_connections(db, inventory, viewer, monkeypatch, newer_run):  # noqa: F811
    source, _, _ = inventory
    name = await db.scalar(select(MdmConnection.name).where(MdmConnection.id == source))
    other = await db.scalar(select(MdmConnection.id).where(MdmConnection.name == name + "-other"))
    now = datetime.now(UTC)

    def run(minutes, lock="device_sweep", status="succeeded", trigger="manual", coverage_scope=None):
        return Run(
            mdm_connection_id=source,
            trigger=trigger,
            coverage_scope=coverage_scope,
            comparison="delta",
            lock_class=lock,
            status=status,
            window_start=now,
            finished_at=now + timedelta(minutes=minutes),
        )

    latest = run(1)
    db.add_all([run(0), latest, run(2, "webhook"), run(3, status="failed"), run(4, **newer_run)])
    await db.execute(update(Device).where(Device.mdm_connection_id.in_([source, other])).values(site=name))
    await db.execute(update(Device).where(Device.mdm_connection_id == source).values(os_version="14.10"))
    await db.commit()
    logger = Mock()
    monkeypatch.setattr(audit, "_audit_logger", lambda tenant: logger)
    for params, token, checkpoints in [
        ({"osVersionOperator": "regex", "osVersion": "^14"}, str(latest.id), {str(source): str(latest.id)}),
        ({}, "multiple", {str(source): str(latest.id), str(other): None}),
        ({"mdmConnectionId": other}, "none", {str(other): None}),
        ({"q": "no such host"}, "none", {}),
    ]:
        response = await viewer.get("/api/devices/export.csv", params={"site": name, **params})
        assert response.status_code == 200
        event = json.loads(logger.info.call_args.args[0])["metadata"]
        stamp = datetime.fromisoformat(event["exported_at"])
        filename = f"devices_{stamp:%Y%m%dT%H%M%SZ}_{token}.csv"
        assert stamp.utcoffset() == timedelta(0) and event["filename"] == filename
        assert event["checkpoints"] == checkpoints
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
