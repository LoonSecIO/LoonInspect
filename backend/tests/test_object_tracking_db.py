"""Real sweeps, Postgres, encrypted storage and HTTP routes with synthetic Jamf responses."""

import json
import os
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text

from app.mdm.jamf.contract import digest
from app.mdm.tracked_types import CollectionResult, TrackedObject
from app.models.schema import DeviceChange, EventOutbox, MdmConnection, Run, RunLogLine
from tests import test_collection_run_now_db as fixtures

account, admin, collections = fixtures.account, fixtures.admin, fixtures.collections

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires disposable Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]

OFF = {"scripts": False, "profileScope": False, "profileTypes": False, "blueprints": False}


async def _sweep(admin, db, sweep_id):
    response = await admin.post(f"/api/mdm/collections/{sweep_id}/run")
    assert response.status_code == 202, response.text
    run = await db.get(Run, UUID(response.json()["jobId"]))
    assert run.status == "succeeded" and run.device_count == 2, run.error
    return run


async def test_tracking_http_baseline_private_source_and_gap_recovery(admin, db, jamf, collections, monkeypatch):
    connection, sweep, _ = collections
    prefix = f"/api/mdm/connections/{connection.id}/tracking"
    settings = (await admin.get(prefix)).json()
    assert all(settings[k] is False for k in OFF)
    source = "#!/bin/zsh\necho synthetic-body-one"
    scope = {"all_computers": True, "computers": [], "computer_groups": [], "limitations": {}, "exclusions": {}}
    denied = False
    detail_denied = True
    hits = []
    original = jamf.handler

    def handler(request):
        path = request.url.path
        if path.startswith(("/api/v1/scripts", "/JSSResource/")):
            hits.append(path)
            assert request.method == "GET"
            if denied:
                return httpx.Response(403, text="unexpected-sensitive-value")
            if path == "/api/v1/scripts/5" and detail_denied:
                return httpx.Response(403)
            if path == "/api/v1/scripts":
                if detail_denied:
                    return httpx.Response(200, json={"totalCount": 1, "results": [{"name": "Sample", "id": "5"}]})
                return httpx.Response(
                    200, json={"totalCount": 1, "results": [{"name": "Sample", "id": "5", "scriptContents": source}]}
                )
            if path == "/JSSResource/osxconfigurationprofiles":
                return httpx.Response(200, json={"os_x_configuration_profiles": [{"name": "Sample profile", "id": 7}]})
            assert path.endswith("/id/7/subset/Scope")
            return httpx.Response(200, json={"os_x_configuration_profile": {"scope": scope}})
        return original(request)

    monkeypatch.setattr(jamf, "handler", handler)
    await _sweep(admin, db, sweep)
    assert not hits
    options = {**OFF, "scripts": True, "profileScope": True, "profileTypes": True}
    response = await admin.put(prefix, json=options)
    assert response.status_code == 200, response.text
    await _sweep(admin, db, sweep)
    assert (await admin.get(prefix)).json()["coverage"]["script"]["state"] == "partial"
    assert (await admin.get(prefix + "/scripts/5")).status_code == 404
    detail_denied = False
    await _sweep(admin, db, sweep)
    coverage = (await admin.get(prefix)).json()["coverage"]
    assert coverage["script"]["state"] == coverage["profile_scope"]["state"] == "complete", coverage
    assert coverage["profile_types"]["state"] == "unavailable"
    listing = await admin.get(prefix + "/objects?kind=script")
    assert listing.json()[0]["hasSource"] and listing.json()[0]["present"] is True
    assert "synthetic-body" not in listing.text and "scriptDigest" not in listing.text
    read = await admin.get(prefix + "/scripts/5")
    assert read.json() == source and read.headers["cache-control"] == "no-store"
    stored = await db.scalar(
        text("SELECT body FROM sensitive_text WHERE mdm_connection_id=:c AND subject_kind='script'"), {"c": connection.id}
    )
    assert stored and "synthetic-body" not in stored
    query = select(DeviceChange).where(
        DeviceChange.mdm_connection_id == connection.id, DeviceChange.subject_kind.in_(["script", "profile_scope"])
    )
    await _sweep(admin, db, sweep)
    assert not (await db.scalars(query)).all()
    denied = True
    run = await _sweep(admin, db, sweep)
    assert (await admin.get(prefix + "/objects?kind=script")).json()[0]["present"] is None
    assert (await admin.get(prefix + "/scripts/5")).status_code == 404
    assert not (await db.scalars(query)).all()
    logs = list(await db.scalars(select(RunLogLine.fields).where(RunLogLine.run_id == run.id)))
    assert "inaccessible" in str(logs) and "unexpected-sensitive-value" not in str(logs)
    denied = False
    old = source
    source = source.replace("one", "two")
    scope["exclusions"] = {"computers": [{"id": jamf.synthetic["id"]}]}
    run = await _sweep(admin, db, sweep)
    changes = (await db.scalars(query)).all()
    assert sorted(row.field for row in changes) == ["exclusions.computers", "script"]
    edit = next(r for r in changes if r.field == "script")
    assert edit.old_value is None and edit.new_value is None
    payloads = list(await db.scalars(select(EventOutbox.payload).where(EventOutbox.payload["jobID"].astext == str(run.id))))
    wire = json.dumps(payloads)
    assert "profile_scope" in wire and '"script"' in wire
    assert "synthetic-body" not in wire and digest("jamf-script", old) not in wire and digest("jamf-script", source) not in wire
    assert (await admin.get(prefix + "/scripts/5")).json() == source
    explain = await admin.get(prefix + "/profiles/7/explain", params={"computerId": jamf.synthetic["id"]})
    assert explain.json()["scope"] == "excluded", explain.text
    assert (await admin.put(prefix, json=OFF)).status_code == 200
    hits.clear()
    await _sweep(admin, db, sweep)
    assert not hits
    assert (await admin.get(prefix + "/scripts/5")).status_code == 404
    enabled = await admin.put(prefix, json=options)
    assert not enabled.json()["coverage"]
    assert (await admin.get(prefix + "/scripts/5")).status_code == 404
    stale = await admin.get(prefix + "/profiles/7/explain", params={"computerId": jamf.synthetic["id"]})
    assert stale.json()["scope"] == "unknown"
    await _sweep(admin, db, sweep)
    assert (await admin.get(prefix + "/scripts/5")).json() == source
    assert len((await db.scalars(query)).all()) == 2


async def test_platform_isolation_environment_identity_and_activation(admin, db, jamf, collections, monkeypatch):
    connection, sweep, _ = collections
    prefix = f"/api/mdm/connections/{connection.id}/tracking"
    env = str(uuid4())
    settings = {**OFF, "blueprints": True, "environmentId": env, "region": "us", "clientId": "sample-client"}
    assert (await admin.put(prefix, json=settings)).status_code == 422
    secret = "synthetic-platform-only"
    save = await admin.put(prefix, json={**settings, "clientSecret": secret})
    assert save.status_code == 200 and save.json()["hasSecret"] and secret not in save.text
    assert secret not in (await admin.get(prefix)).text
    assert secret not in await db.scalar(
        text("SELECT platform_secret_encrypted FROM mdm_connections WHERE id=:c"), {"c": connection.id}
    )
    assert (await admin.put(prefix, json={**settings, "region": "eu"})).status_code == 422
    other = MdmConnection(name=f"second {uuid4()}", base_url="https://other.example", provider="jamf")
    db.add(other)
    await db.commit()
    other_id = other.id
    try:
        conflict = await admin.put(f"/api/mdm/connections/{other_id}/tracking", json={**settings, "clientSecret": secret})
        assert conflict.status_code == 409
    finally:
        await db.execute(delete(MdmConnection).where(MdmConnection.id == other_id))
        await db.commit()
    marker = "private-condition"
    identifier = str(uuid4())

    async def collect(**kwargs):
        assert kwargs["client_secret"] == secret and kwargs["environment_id"] == env
        item = TrackedObject(identifier, "Example", {"steps": [], "activationDigest": marker})
        return [CollectionResult("blueprint", "complete", [item], 1), CollectionResult("blueprint_status", "inaccessible")]

    monkeypatch.setattr("app.mdm.tracking.blueprints.collect_blueprints", collect)
    await _sweep(admin, db, sweep)
    objects = await admin.get(prefix + "/objects?kind=blueprint")
    assert objects.json()[0]["id"] == f"{env}:{identifier}"
    assert "activationDigest" not in objects.text and marker not in objects.text
    marker = "another-private-condition"
    await _sweep(admin, db, sweep)
    edit = (
        await db.scalars(
            select(DeviceChange).where(DeviceChange.mdm_connection_id == connection.id, DeviceChange.subject_kind == "blueprint")
        )
    ).one()
    assert edit.field == "activation" and edit.old_value is None and edit.new_value is None

    async def failed(**kwargs):
        raise ValueError(secret)

    monkeypatch.setattr("app.mdm.tracking.blueprints.collect_blueprints", failed)
    await _sweep(admin, db, sweep)
    response = await admin.get(prefix)
    assert response.json()["coverage"]["blueprint"]["state"] == "failed" and secret not in response.text
    clear = await admin.put(prefix, json={**OFF, "clearPlatform": True})
    assert not clear.json()["hasSecret"] and not clear.json()["coverage"]
    assert (await admin.get(prefix + "/objects?kind=blueprint")).json() == []


async def test_late_results_cannot_restore_disabled_tracking(admin, db, jamf, collections, monkeypatch):
    connection, sweep, _ = collections
    prefix = f"/api/mdm/connections/{connection.id}/tracking"
    options = {**OFF, "scripts": True}
    assert (await admin.put(prefix, json=options)).status_code == 200
    saves = []

    async def in_flight(*args, **kwargs):
        # Simulate a settings change while a script request is outstanding.
        # Even restoring the same options must invalidate the outstanding read.
        for settings in (OFF, options):
            saves.append((await admin.put(prefix, json=settings)).status_code)
        return CollectionResult("script", "complete", [TrackedObject("15", "First", {}, "example")], 1)

    monkeypatch.setattr("app.mdm.tracking.objects.collect_scripts", in_flight)
    await _sweep(admin, db, sweep)
    assert saves == [200, 200]
    assert (await admin.get(prefix)).json()["coverage"] == {}
    assert (await admin.get(prefix + "/objects?kind=script")).json() == []
    assert (await admin.get(prefix + "/scripts/15")).status_code == 404

    async def success(*args, **kwargs):
        return CollectionResult("script", "complete", [TrackedObject("15", "First", {}, "example")], 1)

    monkeypatch.setattr("app.mdm.tracking.objects.collect_scripts", success)
    await _sweep(admin, db, sweep)
    assert (await admin.get(prefix + "/scripts/15")).json() == "example"

    async def empty(*args, **kwargs):
        return CollectionResult("script", "complete", [], 0)

    monkeypatch.setattr("app.mdm.tracking.objects.collect_scripts", empty)
    await _sweep(admin, db, sweep)
    listing = (await admin.get(prefix + "/objects?kind=script")).json()
    assert len(listing) == 1 and listing[0]["present"] is False and not listing[0]["hasSource"]
    assert (await admin.get(prefix + "/scripts/15")).status_code == 404
    assert not await db.scalar(
        select(DeviceChange.id).where(DeviceChange.mdm_connection_id == connection.id, DeviceChange.subject_kind == "script")
    )
