"""Retiring a connection: what stops, what goes, what stays, and the way back.

The end of a move to another MDM. Until this, the only way to be rid of a connection was to delete it, which takes its Macs
and their whole history with it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update

from app.models import schema as s
from tests.jamf_fake import FakeJamf
from tests.test_collections import claim_all
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_settings_db import pytestmark  # noqa: F401
from tests.test_fleet_catalog_db import accounts, admin  # noqa: F401

NEEDS = "This connection was retired and its credentials were removed. Enter its credentials again to reconnect it."
CREDENTIALS = {"clientId": "client", "clientSecret": "secret"}


@pytest.fixture
def fleet(db, jamf: FakeJamf, connection, admin):  # noqa: F811
    return Fleet(db, jamf, connection, admin)


class Fleet:
    """One swept Jamf connection of three Macs, seen through the API."""

    def __init__(self, db, jamf, row, client) -> None:
        self.db, self.jamf, self.row, self.client, self.id = db, jamf, row, client, row.id
        self.url = f"/api/mdm/connections/{row.id}"

    async def sweep(self):
        from app.mdm.collections import run_enabled_collections

        await self.db.refresh(self.row)
        result = await run_enabled_collections(self.db, self.row, trigger="sweep")
        assert result.ok, result.error

    async def retire(self) -> dict:
        return (await self.client.post(f"{self.url}/retire")).raise_for_status().json()

    async def macs(self, **params) -> list[dict]:
        answer = await self.client.get("/api/devices", params={"mdmConnectionId": self.id, "pageSize": 100, **params})
        return answer.raise_for_status().json()["items"]

    async def count(self, model, *where) -> int:
        await self.db.commit()
        where = where or (model.mdm_connection_id == self.id,)
        return await self.db.scalar(select(func.count()).select_from(model).where(*where))

    async def history(self) -> list[int]:
        """Everything collected, which must be the same before and after."""
        mine = select(s.Device.id).where(s.Device.mdm_connection_id == self.id)
        apps = await self.count(s.InstalledApp, s.InstalledApp.device_id.in_(mine))
        assert apps, "the Macs must hold apps for the comparison to mean anything"
        return [
            apps,
            *[await self.count(model) for model in (s.Device, s.ObservationSpan, s.DeviceChange, s.Run, s.SubjectDeparture)],
        ]

    async def stored(self) -> dict:
        """The row as the database holds it, not as the app decrypts it."""
        await self.db.commit()
        columns = "credentials_encrypted, webhook_secret_encrypted, loonsecio_license_key_encrypted, credentials_fingerprint"
        row = await self.db.execute(text(f"SELECT {columns} FROM mdm_connections WHERE id = :id"), {"id": self.id})
        return dict(row.mappings().one())


def audited(caplog, action: str) -> list[dict]:
    """The audit log's lines for one action."""
    lines = [json.loads(record.message) for record in caplog.records if record.name.startswith("looninspect.audit")]
    return [line for line in lines if line["action"] == action]


async def test_retiring_removes_the_secrets_and_keeps_everything_collected(fleet, caplog) -> None:
    fleet.jamf.seed(1)
    await fleet.sweep()
    (await fleet.client.patch(fleet.url, json={"credentials": CREDENTIALS, "webhookSecret": "hook"})).raise_for_status()
    await fleet.db.execute(
        update(s.MdmConnection).where(s.MdmConnection.id == fleet.id).values(loonsecio_license_key_encrypted="key")
    )
    assert all((await fleet.stored()).values())
    before, events = await fleet.history(), await fleet.count(s.EventOutbox, s.EventOutbox.id > 0)
    current = await fleet.macs()
    assert len(current) == 3 and all(mac["connectionRetiredAt"] is None for mac in current)

    retired = await fleet.retire()
    assert retired["retiredAt"] and not retired["isActive"] and not retired["hasWebhookSecret"]
    assert retired["credentialFieldsSet"] == [] and retired["credentialProblem"] is None
    assert not any((await fleet.stored()).values())

    assert await fleet.macs() == [], "a retired connection's Macs are not the current fleet"
    kept = await fleet.macs(includeDeparted="true")
    assert {mac["id"] for mac in kept} == {mac["id"] for mac in current}
    assert all(mac["connectionRetiredAt"] == retired["retiredAt"] and mac["departedAt"] is None for mac in kept)
    page = (await fleet.client.get(f"/api/devices/{current[0]['id']}")).raise_for_status().json()
    assert page["connectionRetiredAt"] == retired["retiredAt"] and page["hostname"] == current[0]["hostname"]
    assert await fleet.history() == before
    assert await fleet.count(s.EventOutbox, s.EventOutbox.id > 0) == events, "no Mac was found missing, so nothing is sent"
    again = await fleet.retire()
    assert again["retiredAt"] == retired["retiredAt"], "retiring twice is once"
    (line,) = audited(caplog, "connection.retired")
    assert line["target_id"] == str(fleet.id) and line["metadata"]["macs"] == 3 and line["actor_label"]


async def test_its_macs_leave_every_count_and_its_groups_and_attributes_are_gone(fleet) -> None:
    from app.core.posture import record_full_sweep_snapshot

    async def tape() -> dict[str, int]:
        run = await fleet.db.scalar(select(s.Run.id).where(s.Run.mdm_connection_id == fleet.id).limit(1))
        await record_full_sweep_snapshot(fleet.db, run_id=run)
        await fleet.db.commit()
        latest = select(func.max(s.PostureSnapshot.captured_at)).scalar_subquery()
        rows = await fleet.db.scalars(select(s.PostureSnapshot).where(s.PostureSnapshot.captured_at == latest))
        return {row.metric_key: int(row.value) for row in rows}

    async def lists() -> tuple[int, int, int]:
        groups = (await fleet.client.get("/api/groups")).raise_for_status().json()["items"]
        attributes = (await fleet.client.get("/api/attributes")).raise_for_status().json()
        scope = {"deviceScope": json.dumps({"connectionId": fleet.id})}
        return (
            sum(row["mdmConnectionId"] == fleet.id and row["departedAt"] is None for row in groups),
            sum(row["key"].startswith((f"ea:{fleet.id}:", f"group:{fleet.id}:")) and not row["departed"] for row in attributes),
            len((await fleet.client.get("/api/devices", params=scope)).raise_for_status().json()["items"]),
        )

    await fleet.sweep()
    before = await tape()
    groups, attributes, scoped = await lists()
    assert groups and attributes and scoped == 2 and before["devices.total"] >= 2 and before["catalog.installed"]
    await fleet.retire()
    after = await tape()
    assert before["devices.total"] - after["devices.total"] == 2
    assert before["apps.distinct"] > after["apps.distinct"] and before["catalog.installed"] > after["catalog.installed"]
    assert after["devices.departed_24h"] == before["devices.departed_24h"], "retired is not departed"
    assert await lists() == (0, 0, 0)


async def test_open_alerts_and_findings_close_as_left_the_fleet_and_never_as_fixed(fleet) -> None:
    from app.alerts.service import CLOSED_DEVICE_DEPARTED, NEW_APP
    from app.core.findings import RESOLVED_DEVICE_DEPARTED

    await fleet.sweep()
    mac = (await fleet.macs())[0]["id"]
    app = {"app_hash": "d" * 32, "app_name": "Wireshark", "bundle_id": "org.wireshark.Wireshark"}
    seen = datetime.now(UTC) - timedelta(days=3)
    fleet.db.add(s.Alert(kind=NEW_APP, level="high", device_id=mac, opened_at=seen, **app))
    title = {"carrier_key": "v1:" + "c" * 64, "build_key_full": "v1:" + "e" * 64, "finding_id": "CVE-2026-0001"}
    clock = {"first_observed_at": seen, "last_observed_at": seen, "first_seen_basis": "observed"}
    fleet.db.add(s.DeviceFinding(device_id=mac, **title, **clock))
    await fleet.db.commit()
    await fleet.retire()
    await fleet.db.commit()
    alert = await fleet.db.scalar(select(s.Alert).where(s.Alert.device_id == mac).execution_options(populate_existing=True))
    assert alert.closed_at and alert.closed_reason == CLOSED_DEVICE_DEPARTED
    found = select(s.DeviceFinding).where(s.DeviceFinding.device_id == mac, s.DeviceFinding.finding_id == "CVE-2026-0001")
    finding = await fleet.db.scalar(found.execution_options(populate_existing=True))
    assert finding.resolved_at and finding.resolved_reason == RESOLVED_DEVICE_DEPARTED and finding.first_observed_at == seen


async def test_a_retired_connection_is_never_contacted_and_every_refusal_says_why(fleet) -> None:
    from app.mdm.collections import run_one_collection

    await fleet.sweep()
    await fleet.retire()
    asked = len(fleet.jamf.requests)
    for path in (f"{fleet.url}/sync", f"{fleet.url}/re-emit"):
        refused = await fleet.client.post(path)
        assert refused.status_code == 409 and "This connection was retired" in refused.json()["detail"], refused.text
    sweep = await fleet.db.scalar(
        select(s.Collection).where(s.Collection.mdm_connection_id == fleet.id, s.Collection.kind == "device_sweep")
    )
    refused = await fleet.client.post(f"/api/mdm/collections/{sweep.id}/run")
    assert (refused.status_code, refused.json()["detail"]) == (409, NEEDS)
    mac = (await fleet.macs(includeDeparted="true"))[0]["id"]
    refused = await fleet.client.post(f"/api/devices/{mac}/refresh")
    assert (refused.status_code, refused.json()["detail"]) == (409, NEEDS)
    hook = await fleet.client.post(f"/webhooks/jamf/{fleet.id}", json={}, headers={"X-API-Key": "hook"})
    assert hook.status_code == 401

    # The schedule comes round: the row says why it was skipped and what to press.
    await fleet.db.execute(
        update(s.Collection).where(s.Collection.id == sweep.id).values(next_due_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await fleet.db.commit()
    assert sweep.id not in [row.id for row, *_ in await claim_all(fleet.db, sweep.mdm_connection_id)]
    await fleet.db.refresh(sweep)
    assert sweep.last_run_status == "skipped"
    assert "was retired on" in json.dumps(sweep.last_run_summary) and "press Reconnect" in json.dumps(sweep.last_run_summary)
    assert (await run_one_collection(fleet.db, sweep, trigger="sweep")).skipped
    everywhere = (await fleet.client.get("/api/mdm/collections")).raise_for_status().json()
    assert fleet.id not in {row["mdmConnectionId"] for row in everywhere}, (
        "Needs Attention reads this list, and has nothing to ask"
    )
    assert len(fleet.jamf.requests) == asked


async def test_a_re_send_asked_for_just_before_retiring_sends_nothing(fleet) -> None:
    """The click was answered 202 while the connection was live, and it was retired before the worker started."""
    from app.api.connections import _run_connection_re_emit
    from app.core.context import system_actor_for
    from app.core.runs import LOCK_RE_EMIT, acquire
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    await fleet.sweep()
    await fleet.db.refresh(fleet.row)
    asked = await acquire(fleet.db, fleet.row, trigger="manual", lock_class=LOCK_RE_EMIT, actor_label="a person")
    assert asked.started
    await fleet.db.execute(
        update(s.MdmConnection)
        .where(s.MdmConnection.id == fleet.id)
        .values(retired_at=datetime.now(UTC), is_active=False, credentials_encrypted=None)
    )
    await fleet.db.commit()
    last = await fleet.db.scalar(select(func.coalesce(func.max(s.EventOutbox.id), 0)))
    tenant = OPERATIONAL_TENANT_ID
    await _run_connection_re_emit(fleet.id, None, system_actor_for(tenant), tenant, asked.run.id)
    await fleet.db.commit()
    run = await fleet.db.get(s.Run, asked.run.id, populate_existing=True)
    assert run.status == "failed" and "This connection was retired" in run.error
    sent = await fleet.db.scalars(select(s.EventOutbox.event_type).where(s.EventOutbox.id > last))
    assert set(sent) == {"run.completed", "run.failed"}, "the run says how it ended, and no Mac's inventory goes out"


async def test_a_null_active_is_no_answer(fleet) -> None:
    """Written through, it met the column's own refusal and came back as a name already taken."""
    kept = await fleet.client.patch(fleet.url, json={"isActive": None})
    assert kept.status_code == 200 and kept.json()["isActive"] is True, kept.text
    await fleet.retire()
    back = await fleet.client.patch(fleet.url, json={"isActive": None, "credentials": CREDENTIALS})
    assert back.status_code == 200 and back.json()["isActive"] and back.json()["retiredAt"] is None, back.text


async def test_only_its_credentials_bring_it_back_and_its_macs_come_with_it(fleet, caplog) -> None:
    await fleet.sweep()
    before = {mac["id"] for mac in await fleet.macs()}
    changes = await fleet.count(s.DeviceChange)
    await fleet.retire()

    refused = await fleet.client.patch(fleet.url, json={"isActive": True})
    assert (refused.status_code, refused.json()["detail"]) == (422, NEEDS)
    assert (await fleet.client.patch(fleet.url, json={"credentials": {"clientId": "client"}})).status_code == 422
    renamed = (await fleet.client.patch(fleet.url, json={"name": f"Old Jamf {fleet.id}"})).raise_for_status().json()
    assert renamed["retiredAt"] and not renamed["isActive"] and await fleet.macs() == []

    back = (await fleet.client.patch(fleet.url, json={"credentials": CREDENTIALS})).raise_for_status().json()
    assert back["retiredAt"] is None and back["isActive"] and set(back["credentialFieldsSet"]) == set(CREDENTIALS)
    assert not back["hasWebhookSecret"], "the webhook secret was removed and is not one of the credentials"
    assert len(audited(caplog, "connection.reconnected")) == 1 and "secret" not in json.dumps(
        audited(caplog, "connection.reconnected")
    )
    assert {mac["id"] for mac in await fleet.macs()} == before
    await fleet.sweep()
    assert {mac["id"] for mac in await fleet.macs()} == before
    assert await fleet.count(s.DeviceChange) == changes and not await fleet.count(s.SubjectDeparture)


async def test_a_connection_with_a_sync_running_is_not_retired(fleet) -> None:
    await fleet.sweep()
    now = datetime.now(UTC)
    run = await fleet.db.scalar(select(s.Run).where(s.Run.mdm_connection_id == fleet.id).limit(1))
    await fleet.db.execute(update(s.Run).where(s.Run.id == run.id).values(status="running", heartbeat_at=now))
    await fleet.db.commit()
    refused = await fleet.client.post(f"{fleet.url}/retire")
    assert refused.status_code == 409 and refused.json()["detail"].endswith("then retire the connection.")
    assert (await fleet.stored())["credentials_encrypted"] and len(await fleet.macs()) == 2
    await fleet.db.execute(update(s.Run).where(s.Run.id == run.id).values(status="succeeded"))
    await fleet.db.commit()


async def test_a_past_day_still_counts_the_macs_that_were_there(fleet) -> None:
    """Retired today, the Macs were in the fleet yesterday: the rule is asked as of an instant."""
    from app.observations.departure import gone_for_good

    await fleet.sweep()
    await fleet.retire()
    now = datetime.now(UTC)
    for at, gone in ((now - timedelta(days=1), 0), (now + timedelta(seconds=1), 2)):
        where = gone_for_good(s.Device.mdm_connection_id, s.Device.external_id, at=at)
        assert await fleet.count(s.Device, s.Device.mdm_connection_id == fleet.id, where) == gone
