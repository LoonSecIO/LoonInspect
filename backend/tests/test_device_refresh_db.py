# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""Targeted refresh: one Jamf read, normal history writes, isolated authorization."""

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import delete, select

from app.core.logging import JsonFormatter
from app.mdm.concurrency import IngestBusy
from tests.test_device_history_db import ingest
from tests.test_device_observation_db import connection  # noqa: F401
from tests.test_tenant_switch_db import accounts, admin, second_tenant  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_refresh_updates_only_the_requested_device_and_records_history(admin, db, connection, jamf):
    from app.models.schema import Device, EventOutbox, MdmSyncState, Run

    device = await ingest(db, connection, jamf)
    device_id = device.id
    other = await db.scalar(select(Device).where(Device.mdm_connection_id == connection.id, Device.id != device_id))
    other_seen = other.last_seen_at
    state = await db.get(MdmSyncState, connection.id)
    last_sweep = state.last_sync_at
    detail = (await admin.get(f"/api/devices/{device_id}")).json()
    assert detail["jamfUrl"] == f"{connection.base_url}/computers.html?id={device.external_id}&o=r"
    jamf.real["general"]["name"] = "Updated single computer"
    jamf.real["general"]["reportDate"] = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    jamf.requests.clear()
    response = await admin.post(f"/api/devices/{device_id}/refresh")
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "changed"
    assert sum("/computers-inventory-detail/" in path for path in jamf.requests) == 1
    assert not any(path.split("?")[0].endswith("/computers-inventory") for path in jamf.requests)
    await db.refresh(device)
    await db.refresh(other)
    await db.refresh(state)
    assert device.hostname == "Updated single computer"
    assert other.last_seen_at == other_seen
    assert state.last_sync_at == last_sweep
    run = await db.get(Run, UUID(response.json()["jobId"]))
    assert run.status == "succeeded" and run.lock_class == "device_refresh" and run.device_count == 1
    event = await db.scalar(
        select(EventOutbox).where(EventOutbox.event_type == "run.completed", EventOutbox.payload["jobID"].astext == str(run.id))
    )
    assert event.payload["lockClass"] == "device_refresh"
    history = (await admin.get(f"/api/devices/{device_id}/history")).json()
    assert len(history["items"]) == 2


async def test_missing_jamf_record_keeps_saved_inventory_and_closes_run(admin, db, connection, jamf):
    from app.models.schema import Run

    device = await ingest(db, connection, jamf)
    before = (await admin.get(f"/api/devices/{device.id}")).json()
    jamf.transient.append((f"computers-inventory-detail/{device.external_id}", 404, {}))
    response = await admin.post(f"/api/devices/{device.id}/refresh")
    assert response.status_code == 502 and "not found in Jamf" in response.json()["detail"]
    assert (await admin.get(f"/api/devices/{device.id}")).json() == before
    run = await db.scalar(select(Run).where(Run.mdm_connection_id == connection.id, Run.lock_class == "device_refresh"))
    assert run.status == "failed" and run.devices_failed == 1


async def test_busy_or_inactive_connection_does_not_start_another_read(admin, db, connection, jamf):
    from app.core.runs import LOCK_DEVICE_REFRESH, acquire, finish

    device = await ingest(db, connection, jamf)
    acquired = await acquire(db, connection, trigger="manual", lock_class=LOCK_DEVICE_REFRESH)
    jamf.requests.clear()
    response = await admin.post(f"/api/devices/{device.id}/refresh")
    assert response.status_code == 409 and "Another device update" in response.json()["detail"]
    assert not jamf.requests
    await finish(db, acquired.run, ok=True)
    connection.is_active = False
    await db.commit()
    assert (await admin.post(f"/api/devices/{device.id}/refresh")).status_code == 409
    assert not jamf.requests


async def test_refresh_rejects_other_tenants_and_read_only_users(admin, db, connection, jamf, second_tenant):
    from app.core.bootstrap import create_account
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account, LoginAttempt
    from tests.test_tenant_switch_db import _signed_in

    device = await ingest(db, connection, jamf)
    url = f"/api/devices/{device.id}/refresh"
    await admin.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})
    admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
    jamf.requests.clear()
    try:
        assert (await admin.post(url)).status_code == 404
        assert not jamf.requests
    finally:
        await admin.post("/api/auth/switch-tenant", json={"tenantId": str(OPERATIONAL_TENANT_ID)})
        admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
    credentials = ("device-refresh-viewer@example.com", "device-refresh-viewer-password")
    if not await db.scalar(select(Account).where(Account.email == credentials[0])):
        await create_account(db, email=credentials[0], display_name="Refresh viewer", password=credentials[1], roles=("viewer",))
    await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == credentials[0]))
    await db.commit()
    viewer = await _signed_in(credentials)
    try:
        assert (await viewer.get(f"/api/devices/{device.id}")).status_code == 200
        assert (await viewer.post(url)).status_code == 403
        assert not jamf.requests
    finally:
        await viewer.aclose()


@pytest.mark.parametrize("failure", ["wrong-device", "timeout"])
async def test_unusable_reply_never_updates_inventory(admin, db, connection, jamf, monkeypatch, failure):
    from app.mdm.jamf.client import JamfClient
    from app.models.schema import Run

    device = await ingest(db, connection, jamf)
    before = (await admin.get(f"/api/devices/{device.id}")).json()

    async def unusable(*args, **kwargs):
        if failure == "timeout":
            raise TimeoutError
        return jamf.synthetic

    monkeypatch.setattr(JamfClient, "fetch_computer_detail", unusable)
    response = await admin.post(f"/api/devices/{device.id}/refresh")
    assert response.status_code == (504 if failure == "timeout" else 502)
    assert (await admin.get(f"/api/devices/{device.id}")).json() == before
    run = await db.scalar(select(Run).where(Run.mdm_connection_id == connection.id, Run.lock_class == "device_refresh"))
    assert run.status == "failed"


@pytest.mark.parametrize(
    ("failure", "answer", "logged_cause"),
    [
        (
            ("computers-inventory-detail/", 403),
            "Jamf Pro refused to read this computer (403): the connection's API Role needs Read Computers. In Jamf Pro, open "
            "Settings → System → API roles and clients, add it to the role, then try again.",
            None,
        ),
        (
            ("/api/oauth/token", 401),
            "Signing in to Jamf Pro failed. Jamf Pro answered 401 on /api/oauth/token — Check the connection's base URL and "
            "credentials, then run Test connection.",
            None,
        ),
        (
            ("computers-inventory-detail/", 500),
            "Jamf Pro could not answer the read of this computer (500). Check that Jamf Pro is working, then try again.",
            None,
        ),
        (
            ("/api/oauth/token", httpx.ConnectError("[Errno -2] Name or service not known")),
            "LoonInspect could not reach Jamf Pro. Run Test connection, which shows the network's own error, and check the "
            "connection's base URL.",
            "ConnectError: [Errno -2] Name or service not known",
        ),
        (
            ("computers-inventory-detail/", httpx.ReadTimeout("no bytes for 30 s")),
            "Jamf Pro took too long to answer. Check that Jamf Pro is working, then try again.",
            "ReadTimeout",
        ),
        (
            ("/api/oauth/token", httpx.RemoteProtocolError('illegal chunk header: bytearray(b\'{"access_token":"hush"\')')),
            "LoonInspect could not reach Jamf Pro. Run Test connection, which shows the network's own error, and check the "
            "connection's base URL.",
            "RemoteProtocolError",
        ),
        (
            TimeoutError(),
            "Jamf did not finish the device update within 60 seconds. Try again.",
            "TimeoutError < test_device_refresh_db.py",
        ),
        (
            httpx.InvalidURL("Invalid port: 'hush'"),
            "LoonInspect could not use the address it was given for Jamf Pro. Check the connection's base URL, and the "
            "HTTPS_PROXY setting if there is one: a special character in its password has to be percent-encoded.",
            None,
        ),
        (
            IngestBusy("Another inventory read is still being saved for this Mac. Retry shortly."),
            "Another inventory read is still being saved for this Mac. Retry shortly.",
            None,
        ),
        (
            KeyError("a value, such as hush"),
            "LoonInspect could not update this device (KeyError). Try again; if it repeats, the container log holds the cause "
            "beside this run's ID, {run}.",
            "KeyError < test_device_refresh_db.py",
        ),
    ],
    ids=[
        "no-privilege",
        "sign-in-refused",
        "jamf-500",
        "sign-in-unreachable",
        "read-timeout",
        "garbled-token",
        "time-limit",
        "bad-proxy",
        "busy",
        "unexpected",
    ],
)
async def test_a_failed_refresh_names_its_cause(admin, db, connection, jamf, monkeypatch, caplog, failure, answer, logged_cause):
    """The answer, the run and one log line carry the same sentence (#1267). The line adds the cause where the sentence
    cannot hold it, and none of the three carries the client secret, a token or an unknown exception's own text."""
    from app.mdm.jamf.client import JamfClient
    from app.models.schema import Run

    device = await ingest(db, connection, jamf)
    device_id, connection_id = device.id, connection.id
    connection.credentials_encrypted = json.dumps({"clientId": "client-1267", "clientSecret": "hush"})
    await db.commit()
    before = (await admin.get(f"/api/devices/{device_id}")).json()
    if isinstance(failure, tuple) and isinstance(failure[1], int):
        jamf.transient.append((*failure, {}))
    elif isinstance(failure, tuple):
        answer_as_jamf = jamf.handler

        def unreachable(request):
            if failure[0] in str(request.url):
                raise failure[1]
            return answer_as_jamf(request)

        monkeypatch.setattr(jamf, "handler", unreachable)
    else:

        async def fail(*args, **kwargs):
            raise failure

        monkeypatch.setattr(JamfClient, "fetch_computer_detail", fail)
    caplog.clear()
    response = await admin.post(f"/api/devices/{device_id}/refresh")
    run = await db.scalar(select(Run).where(Run.mdm_connection_id == connection_id, Run.lock_class == "device_refresh"))
    expected = answer.format(run=run.id)
    status = 504 if isinstance(failure, TimeoutError) else 502
    assert (response.status_code, response.json()) == (status, {"detail": expected})
    assert (run.status, run.error, run.devices_failed) == ("failed", expected, 1)
    [line] = [record for record in caplog.records if record.name == "app.mdm.device_refresh"]
    assert line.getMessage() == f"Update this device failed: {expected}"
    assert (line.connection_id, line.run_id) == (connection_id, str(run.id))
    rendered = JsonFormatter().format(line)
    assert line.cause == logged_cause or line.cause.startswith(f"{logged_cause}:"), line.cause
    assert line.exc_info is None
    assert [
        value for value in ("hush", "client-1267", "Bearer") for text in (response.text, run.error, rendered) if value in text
    ] == []
    assert (await admin.get(f"/api/devices/{device_id}")).json() == before


async def test_refresh_uses_targeted_scope_and_preserves_older_observation(admin, db, connection, jamf):
    from app.models.schema import Collection

    device = await ingest(db, connection, jamf)
    old_hostname = device.hostname
    collection = await db.scalar(
        select(Collection).where(Collection.mdm_connection_id == connection.id, Collection.kind == "webhook")
    )
    collection.sections = ["general", "security"]
    await db.commit()
    jamf.real["general"]["name"] = "Too old"
    jamf.real["general"]["reportDate"] = "2000-01-01T00:00:00Z"
    response = await admin.post(f"/api/devices/{device.id}/refresh")
    assert response.status_code == 200 and response.json()["outcome"] == "stale"
    assert (await admin.get(f"/api/devices/{device.id}")).json()["hostname"] == old_hostname
    jamf.real["general"]["reportDate"] = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    assert (await admin.post(f"/api/devices/{device.id}/refresh")).status_code == 200
    observation = (await admin.get(f"/api/devices/{device.id}/observation")).json()
    applications = next(section for section in observation["sections"] if section["name"] == "applications")
    assert applications["state"] == "not_observed" and not applications["entries"]


@pytest.mark.parametrize("action", ["sync", "collection", "re-emit", "refresh"])
async def test_acquisition_contention_is_retryable_on_each_manual_route(admin, db, connection, jamf, monkeypatch, action):
    from app.api import collections, connections
    from app.core.runs import LOCK_DEVICE_SWEEP, AcquisitionBusy
    from app.mdm import device_refresh
    from app.models.schema import Collection

    device = await ingest(db, connection, jamf)
    collection = await db.scalar(
        select(Collection).where(Collection.mdm_connection_id == connection.id, Collection.kind == "device_sweep")
    )

    async def busy(*args, **kwargs):
        raise AcquisitionBusy(connection.id, LOCK_DEVICE_SWEEP)

    for module in (collections, connections, device_refresh):
        monkeypatch.setattr(module, "acquire", busy)
    urls = {
        "sync": f"/api/mdm/connections/{connection.id}/sync",
        "collection": f"/api/mdm/collections/{collection.id}/run",
        "re-emit": f"/api/mdm/connections/{connection.id}/re-emit",
        "refresh": f"/api/devices/{device.id}/refresh",
    }
    jamf.requests.clear()
    response = await admin.post(urls[action])
    assert response.status_code == 503, response.text
    assert response.headers["Retry-After"] == "1"
    assert "Retry shortly" in response.json()["detail"]
    assert jamf.requests == []
