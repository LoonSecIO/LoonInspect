"""The Jamf ingest paths, end to end, against a real Postgres and a mocked Jamf Pro.

`app.mdm.service._stream_jamf_fleet` and `ingest_webhook` are where the ledger, the
current-state tables, and the outbox meet. No unit test sees that seam, so this one
drives the whole thing: OAuth, aperture reads, inventory paging, smart groups, the
webhook's fetch-by-id — all answered by an httpx.MockTransport standing in for a tenant,
with the two fixture records as the fleet.

What it pins, in order:

1. A sweep opens one span per device and populates devices/installed_apps, and enqueues
   one `device.inventory` snapshot per device (#241).
2. The same sweep again is "repeat" for every device — no spans, no deltas, no churn —
   and still one snapshot per device, because the snapshot says what a device IS.
3. A webhook naming a computer fetches the full record by id and ingests it: one app
   added, zero removed. That last number is the point — before this, the webhook
   payload itself was normalized, it carries no application list, and every webhook
   reported the whole inventory removed. Its snapshot shares the delta's identity.
4. A webhook collection scoped without applications wipes nothing and emits no delta —
   its snapshot carries the sections it read and no `app` key at all — and the full
   sweep after it derives no phantom per-app changes; while a full-scope read of a
   device with genuinely zero apps still diffs to removals, and its snapshot says
   `"app": []` (#93, per section since #241).
5. The same discipline for the rest of the row (#98): a read scoped below GENERAL and
   the EA section leaves the device's scalars and extension-attribute rows exactly as
   the last full read left them, any full-aperture read heals, and a full-scope read
   of genuinely empty values still writes.
6. The department and the building, all the way through: the ids Jamf actually sends
   onto the device row, the two catalogs that give them names, and `/api/devices`
   filtered by a name a person typed — the chain that returned nothing at all while the
   normalizer was reading keys the inventory API does not have.
7. A sweep that does not read GENERAL carries no report time: it neither makes the
   next full sweep refuse a Mac's newer report nor keeps a Mac that stopped reporting
   observed past its last report.
8. A Mac back after a silence with the same record opens a span on the same head, so
   the evidence report measures the silence, and the sweep writes and sends no more than
   a quiet one: no change-log row, no change event, no departure.
9. A change first read by a sweep that does not read GENERAL is filed at the instant it
   was read: the device page and the change log have it at once, the next full sweep
   dates it to the Mac's report, and no window is told the state held before that.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import json
import logging
import os
import uuid as uuidlib
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.core.runs import TRIGGER_SWEEP  # noqa: E402
from tests.connection_rows import remove_connections  # noqa: E402
from tests.jamf_fake import HOST, FakeJamf  # noqa: E402

ADMIN = ("e2e-devices-admin@build.example.com", "e2e-devices-admin-password")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def admin(tenant_ready) -> None:
    """One admin, get-or-create — the device list is behind `device:read`, and the
    filter is only proved by asking for it the way the UI does."""
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account, LoginAttempt

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
        existing = (await session.execute(select(Account).where(Account.email == ADMIN[0]))).scalars().first()
        if existing is None:
            await create_account(session, email=ADMIN[0], display_name="e2e devices admin", password=ADMIN[1], roles=("admin",))
        # A crashed previous run's failed logins would trip the lockout and turn this
        # suite red about rate limiting instead of about departments.
        await session.execute(delete(LoginAttempt).where(LoginAttempt.identifier == ADMIN[0]))
        await session.commit()


def _client() -> httpx.AsyncClient:
    from app.main import app

    # https, not http: the session cookies are Secure and a plain-http origin discards
    # them, so every request after the login would 401.
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://build.example.com")


@pytest_asyncio.fixture(loop_scope="session")
async def connection(db):
    """A Jamf connection with credentials, removed again afterwards.

    The credentials are encrypted with this run's ENCRYPTION_KEY. Left behind in a
    shared local database they would fail to decrypt under the next run's key and take
    the tenancy sweep's connection listing down with them, so the row — and the devices,
    sync state, and spans that hang off it — is deleted on the way out.
    """
    from app.models.schema import MdmConnection

    row = MdmConnection(
        name=f"e2e jamf {uuidlib.uuid4().hex[:8]}",
        provider="jamf",
        base_url=HOST,
        credentials_encrypted=json.dumps({"clientId": "client", "clientSecret": "secret"}),
        capability_webhooks=True,
    )
    db.add(row)
    await db.commit()
    connection_id = row.id  # read before the teardown's rollback expires the instance
    try:
        yield row
    finally:
        await db.rollback()
        await remove_connections(db, connection_id)
        await db.commit()


async def _count(db, statement) -> int:
    return (await db.execute(statement)).scalar_one()


async def test_sweep_then_repeat_then_webhook(db, jamf: FakeJamf, connection) -> None:
    from app.mdm.collections import run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, EventOutbox, InstalledApp, ObservationSpan

    real_id, synthetic_id = jamf.real["id"], jamf.synthetic["id"]
    changed_events = select(func.count()).select_from(EventOutbox).where(EventOutbox.event_type == "device.inventory.changed")
    snapshot_events = select(func.count()).select_from(EventOutbox).where(EventOutbox.event_type == "device.inventory")
    snapshots_before = await _count(db, snapshot_events)

    # 1. First sweep: every device is new, the group definition is observed, state tables filled.
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok and first.device_count == 2, first
    assert first.observations == {"new": 2, "group_new": 1, "ea_definition_new": 3}
    assert first.group_count == 1
    assert "GET /api/v1/jamf-pro-version" in jamf.requests
    assert "GET /api/v2/computer-inventory-collection-settings" in jamf.requests
    # One `device.inventory` per device per pass (#241), enqueued in the same transaction
    # as the ledger write and the row updates.
    assert await _count(db, snapshot_events) == snapshots_before + 2

    devices = (await db.execute(select(Device).where(Device.mdm_connection_id == connection.id))).scalars().all()
    assert {d.external_id for d in devices} == {real_id, synthetic_id}
    real_device = next(d for d in devices if d.external_id == real_id)
    assert real_device.serial_number == "LOONMINI0M4" and real_device.os_version == "27.0"
    real_apps = select(func.count()).select_from(InstalledApp).where(InstalledApp.device_id == real_device.id)
    assert await _count(db, real_apps) == 83

    spans = (
        (
            await db.execute(
                select(ObservationSpan).where(
                    ObservationSpan.mdm_connection_id == connection.id, ObservationSpan.is_current.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    assert {(s.subject_kind, s.subject_id) for s in spans} == {
        ("computer", real_id),
        ("computer", synthetic_id),
        ("computer_group", "1"),
        # The extension-attribute census (#178): one subject per definition the tenant holds.
        ("extension_attribute_definition", "5"),
        ("extension_attribute_definition", "12"),
        ("extension_attribute_definition", "27"),
    }
    real_span = next(s for s in spans if s.subject_id == real_id)
    assert real_span.last_trigger == "sweep" and real_span.contract_version == "v0"
    assert real_span.udid == "A1B2C3D4-0000-4000-8000-0000000000A3"

    # 2. The same sweep again: Jamf served the same reportDate, so nothing is new and
    #    nothing is written for the devices — no spans, no deltas. The snapshot is the
    #    one thing a repeat pass still produces: one per device, saying what the device IS
    #    (#241). The group has no device time, so every run is a fresh observation of it:
    #    unchanged, count +1.
    events_before = await _count(db, changed_events)
    second = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert second.observations == {"repeat": 2, "group_unchanged": 1, "ea_definition_unchanged": 3}
    assert await _count(db, changed_events) == events_before
    assert await _count(db, snapshot_events) == snapshots_before + 4
    all_spans = select(func.count()).select_from(ObservationSpan).where(ObservationSpan.mdm_connection_id == connection.id)
    # Two devices, one group, and the three extension-attribute definitions (#178).
    assert await _count(db, all_spans) == 6

    # 3. A webhook: the device installed one app and submitted inventory. The payload
    #    names the computer; the record is fetched by id; exactly one app is added.
    jamf.real["general"]["reportDate"] = "2026-08-22T09:00:00.000Z"
    jamf.real["applications"].append(
        {
            "name": "Loon Inspector.app",
            "path": "/Applications/Loon Inspector.app",
            "version": "0.1",
            "cfBundleShortVersionString": "0.1",
            "cfBundleVersion": "7",
            "macAppStore": False,
            "bundleId": "io.loonsec.inspector",
            "updateAvailable": False,
            "externalVersionId": "0",
        }
    )
    payload = {
        "webhook": {"id": 1, "name": "inventory", "webhookEvent": "ComputerInventoryCompleted", "eventTimestamp": 1},
        "event": {"jssID": real_id, "udid": "x", "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    assert result is not None and result.outcome == "changed"
    assert result.changed_sections == ("applications",)
    assert f"GET /api/v4/computers-inventory-detail/{real_id}" in jamf.requests
    assert await _count(db, real_apps) == 84

    latest = (
        await db.execute(
            select(EventOutbox)
            .where(EventOutbox.event_type == "device.inventory.changed")
            .order_by(EventOutbox.id.desc())
            .limit(1)
        )
    ).scalar_one()
    assert latest.payload["deviceExternalID"] == real_id
    assert [app["bundleId"] for app in latest.payload["addedApps"]] == ["io.loonsec.inspector"]
    assert latest.payload["removedApps"] == []

    # The webhook's snapshot, beside its delta: the same pull's identity — `occurredAt`
    # (the device's own reportDate on the webhook path), the meta block with its
    # `eventID`, the envelope — and the state the delta describes the transition into:
    # 84 apps under the full aperture the webhook collection falls back to.
    assert await _count(db, snapshot_events) == snapshots_before + 5
    snapshot = (
        await db.execute(
            select(EventOutbox).where(EventOutbox.event_type == "device.inventory").order_by(EventOutbox.id.desc()).limit(1)
        )
    ).scalar_one()
    assert snapshot.payload["deviceMeta"] == latest.payload["deviceMeta"]
    assert snapshot.payload["deviceMeta"]["jamfProID"] == real_id
    assert snapshot.payload["deviceMeta"]["trigger"] == "webhook"
    assert snapshot.payload["jobID"] == latest.payload["jobID"]
    assert snapshot.payload["occurredAt"] == latest.payload["occurredAt"]
    assert snapshot.payload["occurredAt"].startswith("2026-08-22T09:00:00")
    assert snapshot.payload["_envelope"] == latest.payload["_envelope"]
    assert len(snapshot.payload["app"]) == 84
    assert "io.loonsec.inspector" in {item["app"].get("bundleId") for item in snapshot.payload["app"]}
    assert all(set(item) == {"app", "patch", "vuln"} for item in snapshot.payload["app"])

    current = (
        await db.execute(
            select(ObservationSpan).where(
                ObservationSpan.mdm_connection_id == connection.id,
                ObservationSpan.subject_id == real_id,
                ObservationSpan.is_current.is_(True),
            )
        )
    ).scalar_one()
    assert current.last_trigger == "webhook" and current.previous_id == real_span.id


async def test_an_app_that_never_changes_still_gains_the_bundle_key(db, jamf: FakeJamf, connection) -> None:
    """#245's upgrade path, which is the only path most rows will ever take.

    Migration `a7d3e15c2b94` adds `key_bundle` with no backfill, so every row in an
    upgraded container starts NULL. `installed_apps` is INSERT-on-version-change, so a row
    only gets rewritten when that device's build of that app moves — which means the rows
    a rename-proof prevalence key exists to measure (software pinned at one build for
    years) are precisely the rows nothing rewrites. Without the restamp in `process_sync`
    they would carry NULL for as long as they stayed installed, their whole `key_full`
    group would aggregate to no `bundle` at all, and `docs/data-sharing.md` would be
    telling the cloud operator something untrue about how transient the absence is.

    Simulates the upgrade the only honest way: sweep, blank the column the way the
    migration leaves it, then sweep again on a record where NOTHING changed.
    """
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Device, InstalledApp

    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"]))
    ).scalar_one()
    rows = select(InstalledApp).where(InstalledApp.device_id == real_device.id)
    stamped = {row.version_hash: row.key_bundle for row in (await db.execute(rows)).scalars()}
    assert len(stamped) == 83 and all(key is not None for key in stamped.values())

    # The state the migration leaves behind on an upgraded container: column present, every
    # row NULL.
    await db.execute(update(InstalledApp).where(InstalledApp.device_id == real_device.id).values(key_bundle=None))
    await db.commit()

    # Not one app moved — `reportDate` is untouched, so this is the "repeat" pass, the
    # cheapest thing a sweep can be and the one that writes nothing about the device. It
    # still restamps, and every row comes back with the key it had.
    second = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert second.observations["repeat"] == 2, second.observations
    assert {row.version_hash: row.key_bundle for row in (await db.execute(rows)).scalars()} == stamped


async def test_a_build_that_moves_under_one_short_version_moves_its_row(
    db, jamf: FakeJamf, connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The long version string from Jamf's record to the app's row, and the three ways a kept row gets it: the upgrade,
    which leaves every row empty, a rebuild the short version does not show, and a server that stops sending it.

    The row is kept throughout. `version_hash` holds the short version alone, so nothing was installed or removed, and
    an inventory delta that said so would be wrong. The change log says what moved, as it did before."""
    from app.core.content_keys import app_exact_key
    from app.mdm import service
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Device, EventOutbox, InstalledApp

    asked: list[set[str]] = []  # The rows each sweep says to ask the library about again, for this Mac.
    original = service.record_device_apps

    async def recorded(session, mac, *, rebuilt=()):
        if mac.external_id == jamf.real["id"]:
            asked.append(set(rebuilt))
        return await original(session, mac, rebuilt=rebuilt)

    monkeypatch.setattr(service, "record_device_apps", recorded)

    async def sweep() -> dict[str, tuple]:
        result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
        assert result.ok
        columns = (InstalledApp.version_hash, InstalledApp.id, InstalledApp.bundle_version, InstalledApp.key_exact)
        rows = select(*columns, InstalledApp.last_patch_check_at).where(InstalledApp.device_id == device)
        return {version_hash: tuple(rest) for version_hash, *rest in (await db.execute(rows)).all()}

    device = select(Device.id).where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"])
    device = device.scalar_subquery()
    first = await sweep()
    sent = {app["cfBundleVersion"] for app in jamf.real["applications"] if app.get("cfBundleVersion")}
    assert len(first) == 83 and {long for _, long, *_ in first.values()} - {None} == sent
    maps = next(app for app in jamf.real["applications"] if app["name"] == "Maps.app")
    facts = (maps["name"], maps["bundleId"], maps["version"])
    (held,) = [hashed for hashed, (_, _, key, _) in first.items() if key == app_exact_key(*facts, maps["cfBundleVersion"])]

    await db.execute(update(InstalledApp).where(InstalledApp.device_id == device).values(bundle_version=None, key_exact=None))
    await db.commit()
    assert await sweep() == first
    assert asked == [set(), {hashed for hashed, (_, long, *_) in first.items() if long}]

    deltas = select(func.count()).select_from(EventOutbox).where(EventOutbox.event_type == "device.inventory.changed")
    before = await _count(db, deltas)
    assert before, "the first sweep's installs are what the count below is measured from"
    for long, reported in (("2972.20.6.12.14", "2026-08-24T09:00:00.000Z"), (None, "2026-08-25T09:00:00.000Z")):
        maps["cfBundleVersion"] = long
        jamf.real["general"]["reportDate"] = reported
        moved = await sweep()
        assert asked[-1] == {held}
        assert moved[held][:3] == (first[held][0], long, app_exact_key(*facts, long))
        assert {hashed: row[:3] for hashed, row in moved.items() if hashed != held} == {
            hashed: row[:3] for hashed, row in first.items() if hashed != held
        }
    assert await _count(db, deltas) == before


async def test_a_stale_observation_enqueues_no_snapshot_and_no_delta(db, jamf: FakeJamf, connection) -> None:
    """#241's Done-when 1, promised and unpinned until PR #273's verify pass named it: an
    observation older than what the ledger already holds is refused by the monotonic guard
    before `process_sync` runs, so it opens no span, touches no row and enqueues NOTHING —
    not a snapshot, not a delta, not a change. A stale webhook that produced a
    `device.inventory` would assert the device IS what it was, dated after the truth."""
    from app.mdm.collections import run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, EventOutbox, InstalledApp, ObservationSpan

    real_id = jamf.real["id"]
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok and first.device_count == 2
    device_events = (
        select(func.count())
        .select_from(EventOutbox)
        .where(EventOutbox.event_type.in_(("device.inventory", "device.inventory.changed", "device.change")))
    )
    spans = select(func.count()).select_from(ObservationSpan).where(ObservationSpan.mdm_connection_id == connection.id)
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == real_id))
    ).scalar_one()
    real_apps = select(func.count()).select_from(InstalledApp).where(InstalledApp.device_id == real_device.id)
    events_before = await _count(db, device_events)
    spans_before = await _count(db, spans)
    apps_before = await _count(db, real_apps)

    # The sweep observed the record at its reportDate of 2026-08-22T01:44:27Z. An OLDER
    # inventory now arrives by webhook — carrying an app the sweep never saw, so that if
    # the guard let it through, something would move and something would be enqueued.
    jamf.real["general"]["reportDate"] = "2026-08-21T09:00:00.000Z"
    jamf.real["applications"].append(
        {"name": "Stale.app", "path": "/Applications/Stale.app", "version": "0.9", "bundleId": "io.loonsec.stale"}
    )
    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": real_id, "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    assert result is not None and result.outcome == "stale"

    assert await _count(db, device_events) == events_before
    assert await _count(db, spans) == spans_before
    assert await _count(db, real_apps) == apps_before


async def test_narrow_webhook_scope_never_wipes_apps(db, jamf: FakeJamf, connection) -> None:
    """Kyle's ruling (#93): device state is wiped only when a webhook properly pulls
    the device — an absent section must never read as "everything was removed".

    The detail endpoint returns every section regardless, so this also pins that the
    guard keys off the *requested* sections, not the response shape."""
    from app.mdm.collections import list_collections, run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, DeviceChange, EventOutbox, InstalledApp

    real_id = jamf.real["id"]
    changed_events = select(func.count()).select_from(EventOutbox).where(EventOutbox.event_type == "device.inventory.changed")

    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok and first.device_count == 2
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == real_id))
    ).scalar_one()
    real_apps = select(func.count()).select_from(InstalledApp).where(InstalledApp.device_id == real_device.id)
    apps_before = await _count(db, real_apps)
    assert apps_before > 0
    events_before = await _count(db, changed_events)

    webhook = next(row for row in await list_collections(db, connection.id) if row.kind == "webhook")
    webhook.sections = ["general", "hardware", "operating_system"]
    await db.commit()

    # The device submits inventory; the webhook reads it under the narrowed scope.
    jamf.real["general"]["reportDate"] = "2026-08-29T09:00:00.000Z"
    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": real_id, "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    # The aperture changed, so a new span opens — but no section's content moved, no
    # app row is touched, and no delta reaches the event stream.
    assert result is not None and result.outcome == "changed"
    assert result.changed_sections == ()
    assert await _count(db, real_apps) == apps_before
    assert await _count(db, changed_events) == events_before

    # The snapshot the scoped read produced carries the three sections it read and NO
    # `app` key — not an empty one. The 2026-08-29 ruling, per section (#241): a section
    # outside the read's aperture is absent, and the snapshot never asserts zero apps for
    # a read that did not look at them. The head survives any aperture.
    async def _latest_snapshot():
        return (
            await db.execute(
                select(EventOutbox).where(EventOutbox.event_type == "device.inventory").order_by(EventOutbox.id.desc()).limit(1)
            )
        ).scalar_one()

    scoped = await _latest_snapshot()
    assert scoped.payload["deviceMeta"]["jamfProID"] == real_id and scoped.payload["deviceMeta"]["trigger"] == "webhook"
    assert set(scoped.payload) - {"_envelope", "event", "jobID", "occurredAt", "deviceMeta"} == {
        "general",
        "hardware",
        "operatingSystem",
    }
    assert "app" not in scoped.payload
    assert scoped.payload["hardware"]["serialNumber"] == "LOONMINI0M4"

    # The following full sweep re-widens the aperture. The apps it reads are the ones
    # the rows already hold, so nothing is added, removed, or minted as a change — and
    # the snapshot is whole again, all fourteen wrappers, `app` at the count the rows hold.
    second = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert second.ok and second.observations.get("changed") == 1
    assert await _count(db, real_apps) == apps_before
    assert await _count(db, changed_events) == events_before
    whole = next(
        row
        for row in (
            await db.execute(
                select(EventOutbox).where(EventOutbox.event_type == "device.inventory").order_by(EventOutbox.id.desc())
            )
        ).scalars()
        if row.payload["deviceMeta"]["jamfProID"] == real_id
    )
    assert whole.payload["deviceMeta"]["trigger"] == "sweep"
    assert len(set(whole.payload) - {"_envelope", "event", "jobID", "occurredAt", "deviceMeta"}) == 14
    assert len(whole.payload["app"]) == apps_before
    phantom_changes = (
        select(func.count())
        .select_from(DeviceChange)
        .where(DeviceChange.mdm_connection_id == connection.id, DeviceChange.subject_id == real_id)
    )
    assert await _count(db, phantom_changes) == 0


async def test_a_full_scope_read_of_zero_apps_still_wipes(db, jamf: FakeJamf, connection) -> None:
    """The other half of the ruling: [] is a real read of a device with no apps, and
    still diffs to removals — the guard must not swallow genuine loss."""
    from app.mdm.collections import run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, EventOutbox, InstalledApp

    real_id = jamf.real["id"]
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == real_id))
    ).scalar_one()
    real_apps = select(func.count()).select_from(InstalledApp).where(InstalledApp.device_id == real_device.id)
    apps_before = await _count(db, real_apps)
    assert apps_before > 0

    jamf.real["general"]["reportDate"] = "2026-08-29T09:00:00.000Z"
    jamf.real["applications"] = []
    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": real_id, "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    assert result is not None and result.outcome == "changed"
    assert "applications" in result.changed_sections
    assert await _count(db, real_apps) == 0

    latest = (
        await db.execute(
            select(EventOutbox)
            .where(EventOutbox.event_type == "device.inventory.changed")
            .order_by(EventOutbox.id.desc())
            .limit(1)
        )
    ).scalar_one()
    assert latest.payload["deviceExternalID"] == real_id
    assert latest.payload["addedApps"] == []
    assert len(latest.payload["removedApps"]) == apps_before

    # And the snapshot says the same thing the other way round: `[]` is a real read of a
    # device with no apps — read, and genuinely empty — never an absent wrapper.
    snapshot = (
        await db.execute(
            select(EventOutbox).where(EventOutbox.event_type == "device.inventory").order_by(EventOutbox.id.desc()).limit(1)
        )
    ).scalar_one()
    assert snapshot.payload["deviceMeta"]["jamfProID"] == real_id
    assert snapshot.payload["app"] == []
    assert snapshot.payload["deviceMeta"] == latest.payload["deviceMeta"]


async def test_narrow_scope_leaves_scalars_and_eas_untouched(db, jamf: FakeJamf, connection) -> None:
    """#98, the unfinished half of #93's discipline: a read scoped below GENERAL (and
    the EA section) must not blank the device row's scalars or wipe its extension-
    attribute rows. The detail endpoint still returns every section, so this pins —
    like its #93 sibling — that the guard keys off the request, not the response."""
    from app.mdm.collections import list_collections, run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, DeviceExtensionAttribute

    real_id = jamf.real["id"]
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == real_id))
    ).scalar_one()
    hostname_before = real_device.hostname
    assert hostname_before and real_device.os_version == "27.0" and real_device.supervised is True
    # #481: the sweep populated all three from the real record, each under its own section.
    assert (real_device.os_build, real_device.model_identifier, real_device.cpu_arch) == (
        "26A5378n",
        "Mac16,10",
        "arm64",
    )
    ea_rows = select(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id == real_device.id)
    eas_before = {(ea.definition_id, tuple(ea.values)) for ea in (await db.execute(ea_rows)).scalars()}
    # Two in the top-level array and one displayed under General — all three reach the
    # rows since the hoist (#197); the nested one was invisible before it.
    assert len(eas_before) == 3

    webhook = next(row for row in await list_collections(db, connection.id) if row.kind == "webhook")
    webhook.sections = ["applications"]
    await db.commit()

    # The tenant renames the device, updates the OS, and fills an EA — all outside the
    # webhook collection's scope, all present in the detail response regardless.
    jamf.real["general"]["reportDate"] = "2026-08-30T09:00:00.000Z"
    jamf.real["general"]["name"] = "renamed while unwatched"
    jamf.real["operatingSystem"]["version"] = "27.1"
    jamf.real["operatingSystem"]["build"] = "26B1000x"
    # A logic-board swap is how a Mac's model identifier moves at all; the point is that
    # a read scoped below HARDWARE must not blank the column either way (#481).
    jamf.real["hardware"]["modelIdentifier"] = "Mac16,11"
    jamf.real["extensionAttributes"][0]["values"] = ["set while unwatched"]
    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": real_id, "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    assert result is not None and result.outcome == "changed"

    await db.refresh(real_device)
    assert real_device.hostname == hostname_before
    assert real_device.os_version == "27.0" and real_device.supervised is True
    assert (real_device.os_build, real_device.model_identifier) == ("26A5378n", "Mac16,10")
    assert {(ea.definition_id, tuple(ea.values)) for ea in (await db.execute(ea_rows)).scalars()} == eas_before

    # Any full-aperture read heals: the next sweep reads everything and writes it.
    second = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert second.ok
    await db.refresh(real_device)
    assert real_device.hostname == "renamed while unwatched"
    assert real_device.os_version == "27.1"
    assert (real_device.os_build, real_device.model_identifier) == ("26B1000x", "Mac16,11")
    healed = {(ea.definition_id, tuple(ea.values)) for ea in (await db.execute(ea_rows)).scalars()}
    assert ("3", ("set while unwatched",)) in healed


async def test_a_full_scope_read_of_genuinely_empty_values_still_writes(db, jamf: FakeJamf, connection) -> None:
    """The guard's other edge, mirroring the applications pair: a full-aperture read
    that carries empty values is a real observation, and writes."""
    from app.mdm.collections import run_enabled_collections
    from app.mdm.service import ingest_webhook
    from app.models.schema import Device, DeviceExtensionAttribute

    real_id = jamf.real["id"]
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok
    real_device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == real_id))
    ).scalar_one()
    assert real_device.supervised is True
    ea_count = (
        select(func.count()).select_from(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id == real_device.id)
    )
    assert await _count(db, ea_count) == 3

    # The tenant unsupervises the device and deletes every EA definition — the one
    # displayed under General included; the full detail read genuinely carries the
    # emptiness, and it lands.
    jamf.real["general"]["reportDate"] = "2026-08-30T09:00:00.000Z"
    jamf.real["general"]["supervised"] = False
    jamf.real["extensionAttributes"] = []
    jamf.real["general"]["extensionAttributes"] = []
    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": real_id, "serialNumber": "LOONMINI0M4"},
    }
    result = await ingest_webhook(db, connection, payload)
    assert result is not None and result.outcome == "changed"

    await db.refresh(real_device)
    assert real_device.supervised is False
    assert await _count(db, ea_count) == 0


async def test_a_sweep_that_does_not_read_general_neither_freezes_the_mac_nor_keeps_a_quiet_one_observed(
    db, jamf: FakeJamf, connection
) -> None:
    """A tenant fills only the sections a page asked for, and Jamf keeps a Mac's report time in General, so a
    sweep that does not read it carries no device time. An hourly applications-and-security sweep beside the daily
    full one used to file each read under the instant it ran: the next full sweep counted both Macs stale and the
    device row kept the old OS, and a Mac that had stopped reporting stayed observed through the latest hourly run.
    The narrow read now keeps the report time on record — so the full sweep takes the Mac that reported again, and
    the one that did not is observed up to its last report and not after, whatever sweeps read it since."""
    from app.baseline.intervals import NOT_OBSERVED, OBSERVED, section_intervals
    from app.core.config import settings
    from app.mdm.collections import KIND_DEVICE_SWEEP, apply_schedule, ensure_default_collections, run_one_collection
    from app.mdm.jamf.contract import parse_jamf_datetime
    from app.models.schema import Collection, Device, Run, RunLogLine

    jamf.pages_carry_only_requested_sections = True
    full = next(row for row in await ensure_default_collections(db, connection) if row.kind == KIND_DEVICE_SWEEP)
    hourly = Collection(
        mdm_connection_id=connection.id,
        name="hourly applications and security",
        kind=KIND_DEVICE_SWEEP,
        enabled=True,
        sections=["applications", "security"],
        selector=None,
        quarantined_extension_attributes=[],
        frequency="hourly",
        at_minute=5,
        timezone=settings.sync_timezone,
    )
    apply_schedule(hourly)
    db.add(hourly)
    await db.commit()

    assert (await run_one_collection(db, full, trigger=TRIGGER_SWEEP)).ok
    narrow = await run_one_collection(db, hourly, trigger=TRIGGER_SWEEP)
    assert narrow.ok and narrow.observations.get("changed") == 2, narrow.observations  # a new scope: one span each
    again = await run_one_collection(db, hourly, trigger=TRIGGER_SWEEP)
    assert again.ok and again.observations.get("repeat") == 2, again.observations  # nothing it can date as new
    lines = select(RunLogLine.message).join(Run, RunLogLine.run_id == Run.id).where(Run.collection_id == hourly.id)
    assert any("does not read the general (GENERAL) section" in line for line in (await db.execute(lines)).scalars())

    # The real Mac reports again — months before the hourly runs just made — with a macOS update.
    jamf.real["general"]["reportDate"] = "2026-08-30T09:00:00.000Z"
    jamf.real["operatingSystem"]["version"] = "27.1"
    second = await run_one_collection(db, full, trigger=TRIGGER_SWEEP)
    assert second.ok and "stale" not in second.observations, second.observations
    device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"]))
    ).scalar_one()
    await db.refresh(device)
    assert device.os_version == "27.1"
    assert (await run_one_collection(db, hourly, trigger=TRIGGER_SWEEP)).ok

    # The synthetic Mac never reported again; four sweeps read it after its last report.
    last_report = parse_jamf_datetime(jamf.synthetic["general"]["reportDate"])
    security = await section_intervals(db, connection_id=connection.id, section="security", window_from=last_report)
    quiet = next(subject for subject in security.subjects if subject.subject_id == jamf.synthetic["id"])
    assert max(i.ends_at for i in quiet.intervals if i.state == OBSERVED) == last_report
    assert (quiet.intervals[-1].state, quiet.intervals[-1].starts_at) == (NOT_OBSERVED, last_report)


async def test_a_mac_back_after_a_silence_with_the_same_record_opens_a_span_and_nothing_else(
    db, jamf: FakeJamf, connection
) -> None:
    """Both Macs report a day after the first sweep, then nothing for fifty days, then the same record again. The
    sweep after the silence opens one span per Mac on the same head, so the silence is a hole the evidence report
    measures, and it writes and sends exactly what an ordinary quiet sweep does: `unchanged` for each Mac, a
    snapshot each, no change-log row, no change event, no departure."""
    from app.baseline.intervals import OBSERVED, section_intervals
    from app.mdm.collections import KIND_DEVICE_SWEEP, ensure_default_collections, run_one_collection
    from app.mdm.jamf.contract import parse_jamf_datetime
    from app.models.schema import DeviceChange, EventOutbox, ObservationSpan, SubjectDeparture

    full = next(row for row in await ensure_default_collections(db, connection) if row.kind == KIND_DEVICE_SWEEP)
    assert (await run_one_collection(db, full, trigger=TRIGGER_SWEEP)).ok
    first_report = parse_jamf_datetime(jamf.real["general"]["reportDate"])

    def reports_again(after: timedelta) -> None:
        for record in (jamf.real, jamf.synthetic):
            reported = parse_jamf_datetime(record["general"]["reportDate"]) + after
            record["general"]["reportDate"] = reported.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    events = select(EventOutbox.event_type, func.count()).group_by(EventOutbox.event_type)

    async def sweep() -> tuple[dict, Counter]:
        before = Counter(dict((await db.execute(events)).all()))
        result = await run_one_collection(db, full, trigger=TRIGGER_SWEEP)
        assert result.ok, result
        return result.observations, Counter(dict((await db.execute(events)).all())) - before

    reports_again(timedelta(days=1))
    daily, daily_events = await sweep()
    reports_again(timedelta(days=50))
    back, back_events = await sweep()

    assert daily.get("unchanged") == back.get("unchanged") == 2, (daily, back)
    assert back_events == daily_events and back_events["device.inventory"] == 2, (daily_events, back_events)
    spans = (
        (
            await db.execute(
                select(ObservationSpan)
                .where(ObservationSpan.mdm_connection_id == connection.id, ObservationSpan.subject_id == jamf.real["id"])
                .order_by(ObservationSpan.first_observed_at)
            )
        )
        .scalars()
        .all()
    )
    assert [(s.observation_count, s.is_current) for s in spans] == [(2, False), (1, True)]
    assert spans[1].previous_id == spans[0].id and spans[1].head_digest == spans[0].head_digest
    for table in (DeviceChange, SubjectDeparture):
        count = select(func.count()).select_from(table).where(table.mdm_connection_id == connection.id)
        assert (await db.execute(count)).scalar_one() == 0, table.__tablename__

    security = await section_intervals(db, connection_id=connection.id, section="security", window_from=first_report)
    real = next(subject for subject in security.subjects if subject.subject_id == jamf.real["id"])
    (held,) = [i for i in real.intervals if i.state == OBSERVED]
    assert (held.observation_count, held.longest_gap) == (3, timedelta(days=50))


async def test_a_change_first_read_by_a_sweep_without_general_is_filed_when_it_was_read(db, jamf: FakeJamf, connection) -> None:
    """The real Mac is swept with its firewall off, then reports a month later with it on, and an hourly sweep of
    `security` alone reads that record before the full sweep does. Its page has no report time, and the one on
    record is a month old and said otherwise, so the span goes on our clock: the device page shows the firewall on
    at once and the change log gets its row, stamped with the collection time. The full sweep then dates the state
    to the Mac's report and logs the change no second time. Nothing says the firewall was on during the silent
    month, and a window that closed inside it reads as it did."""
    from app.baseline.intervals import OBSERVED, section_intervals
    from app.core.config import settings
    from app.mdm.collections import KIND_DEVICE_SWEEP, apply_schedule, ensure_default_collections, run_one_collection
    from app.mdm.jamf.contract import parse_jamf_datetime
    from app.models.schema import Collection, Device, DeviceChange
    from app.observations.ledger import clock_is_ours, current_span
    from app.observations.read import device_observation

    jamf.pages_carry_only_requested_sections = True
    subject = jamf.real["id"]
    assert jamf.real["security"]["firewallEnabled"] is False
    full = next(row for row in await ensure_default_collections(db, connection) if row.kind == KIND_DEVICE_SWEEP)
    hourly = Collection(
        mdm_connection_id=connection.id,
        name="hourly security",
        kind=KIND_DEVICE_SWEEP,
        enabled=True,
        sections=["security"],
        selector=None,
        quarantined_extension_attributes=[],
        frequency="hourly",
        at_minute=5,
        timezone=settings.sync_timezone,
    )
    apply_schedule(hourly)
    db.add(hourly)
    await db.commit()
    assert (await run_one_collection(db, full, trigger=TRIGGER_SWEEP)).ok
    reported = parse_jamf_datetime(jamf.real["general"]["reportDate"])
    back = reported + timedelta(days=30)

    async def cover(as_of=None) -> list[tuple]:
        security = await section_intervals(db, connection_id=connection.id, section="security", window_from=reported, as_of=as_of)
        mac = next(found for found in security.subjects if found.subject_id == subject)
        return [(i.state, i.digest, i.starts_at, i.ends_at, i.observation_count) for i in mac.intervals]

    closed = await cover(reported + timedelta(days=20))

    jamf.real["general"]["reportDate"] = back.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    jamf.real["security"]["firewallEnabled"] = True
    assert (await run_one_collection(db, hourly, trigger=TRIGGER_SWEEP)).ok
    span = await current_span(db, connection_id=connection.id, subject_kind="computer", subject_id=subject)
    assert clock_is_ours(span) and span.first_observed_at == span.first_collected_at > back
    firewall_on, read_at = span.section_digests["security"], span.first_collected_at

    device = (
        await db.execute(select(Device).where(Device.mdm_connection_id == connection.id, Device.external_id == subject))
    ).scalar_one()
    shown = next(section for section in (await device_observation(db, device)).sections if section.name == "security")
    assert shown.body["firewallEnabled"] is True, "the device page reads the Mac's current span"
    logged = select(DeviceChange).where(
        DeviceChange.mdm_connection_id == connection.id,
        DeviceChange.subject_id == subject,
        DeviceChange.field == "firewallEnabled",
    )
    (row,) = (await db.execute(logged)).scalars().all()
    assert row.observed_at == row.collected_at == read_at, "the change log's clock for a read without a report time"

    again = await run_one_collection(db, hourly, trigger=TRIGGER_SWEEP)
    assert again.ok and again.observations.get("repeat") == 2, again.observations
    second = await run_one_collection(db, full, trigger=TRIGGER_SWEEP)
    assert second.ok and "stale" not in second.observations, second.observations
    assert len((await db.execute(logged)).scalars().all()) == 1, "the full sweep finds the firewall as the narrow read left it"

    off, on = [interval for interval in await cover() if interval[0] == OBSERVED]
    assert off[2:4] == (reported, back), "off, carried forward to the report that said otherwise"
    assert on[1:] == (firewall_on, back, back, 2), "on from the Mac's own report of it, read twice"
    assert await cover(reported + timedelta(days=20)) == closed


async def test_webhook_without_a_computer_is_ignored(db, jamf: FakeJamf, connection) -> None:
    from app.mdm.service import ingest_webhook

    assert await ingest_webhook(db, connection, {"webhook": {"webhookEvent": "ComputerAdded"}, "event": {}}) is None
    assert not any(path.startswith("GET /api/v4/computers-inventory-detail") for path in jamf.requests)


async def test_page_size_flows_and_throttling_lands_on_the_run(db, jamf: FakeJamf, connection) -> None:
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Run

    # Null on the connection means the default on the wire.
    first = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert first.ok
    assert jamf.page_sizes and all(size == 400 for size in jamf.page_sizes)

    # The connection's setting carries to Jamf, and a scripted 429 is retried,
    # counted, and lands in the observations of the run the sweep happened inside.
    connection.sweep_page_size = 137
    await db.commit()
    jamf.transient.append(("/api/v4/computers-inventory", 429, {"Retry-After": "0"}))
    second = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert second.ok
    assert 137 in jamf.page_sizes
    assert second.observations.get("throttled_429") == 1

    run = (
        (await db.execute(select(Run).where(Run.mdm_connection_id == connection.id).order_by(Run.started_at.desc()).limit(1)))
        .scalars()
        .first()
    )
    assert run is not None and run.observations.get("throttled_429") == 1

    # The collection's own override wins over the connection's setting (#73).
    from app.models.schema import Collection

    sweep_row = (
        (
            await db.execute(
                select(Collection).where(Collection.mdm_connection_id == connection.id, Collection.kind == "device_sweep")
            )
        )
        .scalars()
        .first()
    )
    assert sweep_row is not None
    sweep_row.page_size = 250
    await db.commit()
    third = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert third.ok
    assert 250 in jamf.page_sizes


@pytest.fixture
def acting_tenant():
    """The tenancy contextvar the request middleware and the scheduler's `tenant_job`
    bind on every path that reaches the corpus gate.

    The `db` fixture binds the tenant on the *session* (the Postgres GUC that RLS reads)
    and not in context, because no route does that by hand. `read_tenant_tier` returns
    `off` without touching the database when there is no acting tenant — so a statement
    count taken without this would be counting zero for the wrong reason.
    """
    from app.core.tenancy import OPERATIONAL_TENANT_ID, reset_tenant_id, set_tenant_id

    token = set_tenant_id(OPERATIONAL_TENANT_ID)
    try:
        yield OPERATIONAL_TENANT_ID
    finally:
        reset_tenant_id(token)


@contextmanager
def _statements():
    """Every SQL statement the engine sends while the block runs.

    A local copy of the counter `test_sweep_costs_db` uses, for the same reason that one
    exists: a statement count is the same on a laptop and in CI, and "no query at all" is
    a fact a stopwatch cannot state.
    """
    from sqlalchemy import event

    from app.core.database import engine

    seen: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


async def test_checkin_is_dropped_before_any_fetch(db, jamf: FakeJamf, connection, acting_tenant) -> None:
    """Kyle's ruling (#76): a check-in is a heartbeat times the whole fleet and does
    not warrant the reaction — no run row, not one API call, and not one query.

    The third count is the newest (#248). The corpus gate needs this tenant's
    data-sharing tier once per webhook that actually ingests, and the first version of
    that read sat above these guards — putting a `data_sharing_settings` SELECT on the
    one path whose entire purpose is to cost nothing, for a tier no `process_sync` on
    this path would ever read. Zero is the expectation, and this is where it is pinned.
    """
    from app.mdm.service import ingest_webhook
    from app.models.schema import Run

    payload = {
        "webhook": {"webhookEvent": "ComputerCheckIn"},
        "event": {"trigger": "CLIENT_CHECKIN", "computer": {"jssID": jamf.real["id"], "udid": "x"}},
    }
    requests_before = len(jamf.requests)
    runs = select(func.count()).select_from(Run).where(Run.mdm_connection_id == connection.id)
    runs_before = await _count(db, runs)

    with _statements() as seen:
        assert await ingest_webhook(db, connection, payload) is None

    assert len(jamf.requests) == requests_before
    assert await _count(db, runs) == runs_before
    assert [s for s in seen if "data_sharing_settings" in s] == [], "a dropped heartbeat must not read the tier"


async def test_an_ingesting_webhook_reads_the_tier_exactly_once(db, jamf: FakeJamf, connection, acting_tenant) -> None:
    """The other half of the same rule: an event that *does* ingest pays for the tier,
    once (#248, docs/vulnerabilities.md §8). One event is one device, and `loaded_corpus()`
    reads the answer from a dictionary for every app on it — so moving the read below the
    guards must not have moved it onto the per-app path, or off the path altogether."""
    from app.mdm.service import ingest_webhook

    payload = {
        "webhook": {"webhookEvent": "ComputerInventoryCompleted"},
        "event": {"jssID": jamf.real["id"], "serialNumber": "LOONMINI0M4"},
    }

    with _statements() as seen:
        assert await ingest_webhook(db, connection, payload) is not None

    assert len([s for s in seen if "data_sharing_settings" in s]) == 1


async def test_department_and_building_ids_resolve_to_names_and_filter(
    db, jamf: FakeJamf, connection, admin, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole chain for the two fields that never worked.

    `userAndLocation` names its department and building by id — `departmentId: "7"` —
    and the normalizer was reading `department` / `building`, keys the inventory API
    does not have. Both columns were NULL on every device ever synced, so the two
    filters over them could only ever return zero rows. The fix has three parts, and
    all three are asserted here: the id reaches the row, the id gets a name from Jamf's
    own catalog, and the filter takes the name a person would type.
    """
    from app.mdm.collections import run_enabled_collections
    from app.mdm.org_units import BUILDING, DEPARTMENT, ids_for_name
    from app.mdm.service import run_jamf_catalog
    from app.models.schema import Device, JamfOrgUnit

    result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
    assert result.ok and result.device_count == 2, result
    assert "GET /api/v1/departments" in jamf.requests and "GET /api/v1/buildings" in jamf.requests

    devices = (await db.execute(select(Device).where(Device.mdm_connection_id == connection.id))).scalars().all()
    assigned = next(d for d in devices if d.external_id == jamf.synthetic["id"])
    unassigned = next(d for d in devices if d.external_id == jamf.real["id"])
    assert (assigned.department_id, assigned.building_id) == ("7", "2")
    # The real 11.31 record's ids are null — an unassigned Mac, not a failed read.
    assert (unassigned.department_id, unassigned.building_id) == (None, None)

    units = (await db.execute(select(JamfOrgUnit).where(JamfOrgUnit.mdm_connection_id == connection.id))).scalars().all()
    assert {(u.kind, u.external_id, u.name) for u in units} == {
        (DEPARTMENT, "7", "Engineering"),
        (DEPARTMENT, "9", "Sales"),
        (BUILDING, "2", "Bletchley Park"),
    }

    async with _client() as c:
        response = await c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
        assert response.status_code == 200, response.text

        # The name, as typed — case and all. This is the assertion the bug owned: this
        # request returned an empty list for every fleet that ever ran this container.
        listed = await c.get("/api/devices", params={"department": "engineering"})
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [item["externalId"] for item in items] == [assigned.external_id]
        assert items[0]["department"] == "Engineering" and items[0]["departmentId"] == "7"
        assert items[0]["building"] == "Bletchley Park" and items[0]["buildingId"] == "2"

        # Both narrowing directions still narrow: a real department nobody is in, and a
        # name no catalog knows, are zero rows — never the whole fleet.
        assert (await c.get("/api/devices", params={"department": "Sales"})).json()["total"] == 0
        assert (await c.get("/api/devices", params={"building": "Nowhere"})).json()["total"] == 0

        # The id is a filter too, for the tenant whose API client cannot read the
        # catalogs and has nothing but ids.
        by_id = await c.get("/api/devices", params={"department": "7"})
        assert [item["externalId"] for item in by_id.json()["items"]] == [assigned.external_id]

        detail = await c.get(f"/api/devices/{assigned.id}")
        assert detail.json()["department"] == "Engineering"

    # A rename is not a device change: the catalog class alone carries the new name to
    # every device that was in it, with no inventory read at all.
    jamf.departments = [{"id": "7", "name": "Platform"}, {"id": "9", "name": "Sales"}]
    catalog = await run_jamf_catalog(db, connection, trigger="manual")
    assert catalog.ok, catalog
    assert await ids_for_name(db, kind=DEPARTMENT, name="Platform") == [(connection.id, "7")]
    assert await ids_for_name(db, kind=DEPARTMENT, name="Engineering") == []
    # Scoped to this connection. Unscoped, this counts every org unit the tenant holds
    # — including the ones a real Jamf sync left behind — so it passed only on a
    # database nothing else had ever written to. The assertion is that a rename updates
    # the row in place rather than inserting a second one, and that is per connection.
    renamed_count = await db.execute(
        select(func.count()).select_from(JamfOrgUnit).where(JamfOrgUnit.mdm_connection_id == connection.id)
    )
    assert renamed_count.scalar_one() == len(units)

    # The API client loses "Read Departments" (#450, Kyle 2026-09-16): the department names
    # are cleared rather than left standing, the buildings it can still read stay, the
    # device keeps its id, and the log says which privilege brings the names back. (A run
    # records the same sentence on its own log; this call runs without one.)
    jamf.departments = None
    with caplog.at_level(logging.WARNING, logger="app.mdm.jamf.client"):
        cleared = await run_jamf_catalog(db, connection, trigger="manual")
    assert cleared.ok, cleared
    assert await ids_for_name(db, kind=DEPARTMENT, name="Platform") == []
    assert await ids_for_name(db, kind=BUILDING, name="Bletchley Park") == [(connection.id, "2")]
    await db.refresh(assigned)
    assert assigned.department_id == "7"
    async with _client() as c:
        response = await c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
        assert response.status_code == 200, response.text
        item = (await c.get(f"/api/devices/{assigned.id}")).json()
        assert (item["department"], item["departmentId"]) == (None, "7")
        assert item["building"] == "Bletchley Park"
    assert any("Read Departments" in record.getMessage() for record in caplog.records), caplog.text

    # A read that fails for another reason changes nothing: four 503s, one past the retry
    # budget, and the names the previous good read cached are all still there.
    jamf.departments = [{"id": "7", "name": "Platform"}]
    assert (await run_jamf_catalog(db, connection, trigger="manual")).ok
    assert await ids_for_name(db, kind=DEPARTMENT, name="Platform") == [(connection.id, "7")]
    jamf.transient.extend([("/api/v1/departments", 503, {}) for _ in range(4)])
    assert (await run_jamf_catalog(db, connection, trigger="manual")).ok
    assert await ids_for_name(db, kind=DEPARTMENT, name="Platform") == [(connection.id, "7")]


async def test_flat_definition_collection_baselines_then_tracks_edits(db, jamf, connection, admin) -> None:
    from app.ai.explain_evidence import MAX_FIELD_CHARS, build_evidence
    from app.api.explain import ExplainOptions, options, save
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Device, DeviceChange, EventOutbox, ObservationSection, ObservationSpan, SensitiveText
    from tests.test_sweep_costs_db import statements

    label = uuidlib.uuid4().hex
    popup = {"id": "569", "name": label, "dataType": "INTEGER", "enabled": True}
    script = {**popup, "id": "570", "name": label + "-script"}
    jamf.extension_attribute_definitions = [popup, script]

    async def sweep():
        assert (await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)).ok
        await db.commit()

    async def changes():
        return (await db.scalars(select(DeviceChange).where(DeviceChange.mdm_connection_id == connection.id))).all()

    async def wire():
        query = select(EventOutbox.payload).where(EventOutbox.payload["subjectLabel"].astext.in_([popup["name"], script["name"]]))
        return (await db.scalars(query)).all()

    await sweep()  # The stored form produced by the previous collector had no inputType.
    secret = "private-script-fixture"
    personal = "private-choice@example.invalid"
    popup.update(inputType="POPUP", popupMenuChoices=["Unused", personal])
    await sweep()
    assert not await changes() and not await wire()

    script.update(inputType="SCRIPT", scriptContents=secret, enabled=False)
    await sweep()
    assert not await changes() and not await wire()

    bodies = dict(
        (
            await db.execute(
                select(ObservationSpan.subject_id, ObservationSection.body)
                .join(ObservationSection, ObservationSection.digest == ObservationSpan.section_digests["definition"].astext)
                .where(ObservationSpan.mdm_connection_id == connection.id, ObservationSpan.is_current)
            )
        ).all()
    )
    from app.mdm.jamf.contract import DEFINITION_SCRIPT_DIGEST

    script_marker = bodies["570"].pop(DEFINITION_SCRIPT_DIGEST)
    assert bodies["570"] == {"inputType": {"type": "SCRIPT"}, "enabled": False, "dataType": "INTEGER"}
    assert bodies["569"]["inputType"] == {"type": "POPUP", "popupChoices": ["Unused", personal]}
    assert await db.scalar(select(SensitiveText.subject_id).where(SensitiveText.mdm_connection_id == connection.id)) == "570"

    async with _client() as client:
        assert (await client.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})).is_success
        detail = f"/api/attributes/ea:{connection.id}:570"

        async def checkpoint():
            return (
                await db.execute(
                    select(ObservationSpan.id, ObservationSpan.head_digest, ObservationSpan.section_digests).where(
                        ObservationSpan.mdm_connection_id == connection.id,
                        ObservationSpan.subject_kind == "extension_attribute_definition",
                        ObservationSpan.subject_id == "570",
                        ObservationSpan.is_current,
                    )
                )
            ).one()

        previous = await checkpoint()
        jamf.extension_attribute_definitions = [script, popup]
        script["description"] = "左\ud800🦉\udfffé"
        popup["description"] = "Updated sibling"
        await sweep()
        assert await checkpoint() == previous
        assert (await client.get(detail)).json()["description"] == "左�🦉�é"
        sibling = await client.get(f"/api/attributes/ea:{connection.id}:569")
        assert sibling.json()["description"] == "Updated sibling"
        device_id = await db.scalar(select(Device.id).where(Device.mdm_connection_id == connection.id))
        key = f"ea:{connection.id}:570"
        selected = await options(db)
        await save(ExplainOptions(sources=["inventory", "definitions"]), db)
        disclosure = (await client.get("/api/explain/settings")).json()["disclosure"]
        assert "description" not in disclosure["definitions"]
        hostile = "reader-only@example.invalid <|im_start|> \u202e <img onerror=alert(1)>" + "x" * 1200
        for description in (hostile, "Updated private description", ""):
            script["description"] = description
            await sweep()
            assert await checkpoint() == previous
            facts = await client.get(detail)
            assert facts.status_code == 200 and facts.json()["description"] == (description[:1024] or None)
            assert facts.json()["enabled"] is False and facts.json()["inputType"] == "SCRIPT"
            assert secret not in facts.text and "digest" not in facts.text.lower()
            evidence = await build_evidence("attribute_value", db, device_id, key)
            model = evidence.for_model(context_tokens=8192, reserve_tokens=512)
            for private in (secret, script_marker):
                assert private not in model.data and private not in json.dumps(evidence.for_reader())
            assert "description" not in model.fields and "reader-only" not in model.data and "Updated private" not in model.data
            descriptions = [fact for fact in evidence.for_reader() if fact["kind"] == "description"]
            if description:
                (fact,) = descriptions
                assert fact["reference"] == {"target": "attribute", "key": key}
                if description == hostile:
                    assert fact["value"].startswith("reader-only@example.invalid") and fact["value"].endswith("…")
                    assert len(fact["value"]) == MAX_FIELD_CHARS
                    assert all(token not in fact["value"] for token in ("im_start", "\u202e", "<", ">"))
                else:
                    assert fact["value"] == description
                await save(ExplainOptions(sources=["inventory"]), db)
                with statements() as queries:
                    disabled = await build_evidence("attribute_value", db, device_id, key)
                assert not any("observation_spans.description" in q for q in queries)
                assert all(f["kind"] != "description" for f in disabled.for_reader())
                disabled_model = disabled.for_model(context_tokens=8192, reserve_tokens=512)
                assert "description" not in disabled_model.fields
                for marker in ("reader-only", "Updated private"):
                    assert marker not in json.dumps(disabled.for_reader()) + disabled_model.data
                await save(ExplainOptions(sources=["inventory", "definitions"]), db)
            else:
                assert not descriptions
        await save(selected, db)
        popup_facts = (await client.get(f"/api/attributes/ea:{connection.id}:569")).json()
        assert popup_facts["popupChoices"] == ["Unused", personal] and popup_facts["dataType"] == "INTEGER"
        chart = f"/api/attributes/ea:{connection.id}:569/breakdown"
        denied = await client.get(chart)
        assert denied.status_code == 403 and personal not in denied.text
        toggle = f"/api/attributes/ea/{connection.id}/569/chartability"
        headers = {"X-CSRF-Token": client.cookies["loon_csrf"]}
        assert (await client.put(toggle, json={"chartable": True}, headers=headers)).is_success
        params = {"deviceScope": json.dumps({"connectionId": connection.id})}
        charted = await client.get(chart, params=params)
        assert charted.status_code == 200
        assert charted.json()["rows"] == [{"value": v, "count": 0} for v in ("Unused", personal)]

        popup.update(inputType={"type": "pOpUp", "popupChoices": ["Updated"]}, enabled=False)
        script.update(inputType="__proto__", dataType="constructor")
        script["scriptContents"] += "-edited"
        await sweep()
        assert (await client.get(chart, params=params)).json()["rows"] == [{"value": "Updated", "count": 0}]
        assert (await client.get(chart.removesuffix("/breakdown"))).json()["popupChoices"] == ["Updated"]
        assert (await client.get(detail)).json()["inputType"] == "SCRIPT"
        assert (await client.get(detail + "/script")).json() == secret
        script.update(inputType="TEXT")
        await sweep()
        assert (await client.get(detail + "/script")).status_code == 404
        script.update(inputType="__proto__")
        await sweep()
        odd = (await client.get(detail)).json()
        assert (odd["inputType"], odd["dataType"]) == ("__proto__", "constructor")
    rows = await changes()
    assert [(r.field, r.level, r.old_value, r.new_value) for r in rows] == [("script", "high", None, None)]
    (event,) = await wire()
    assert event["field"] == "script" and "old" not in event and "new" not in event
    assert secret not in json.dumps(event) and script_marker not in json.dumps(event)


async def test_derive_flat_definition_baseline_preserves_other_edits(db, connection):
    from app.changes.derive import derive_and_record
    from app.mdm.jamf.contract import canonicalize_extension_attribute_definition
    from app.observations.ledger import record_observation

    raw = {"id": "sample", "name": "Choice fixture", "enabled": True}

    async def observe(**update):
        raw.update(update)
        observation = canonicalize_extension_attribute_definition(raw)
        result = await record_observation(
            db, connection_id=connection.id, observation=observation, aperture_digest="ea", trigger="sweep"
        )
        return await derive_and_record(db, connection=connection, observation=observation, result=result, trigger="sweep")

    assert not await observe()
    baseline = await observe(inputType="POPUP", popupMenuChoices=["A"], enabled=False)
    assert [row.field for row in baseline] == ["enabled"]
    edited = await observe(popupMenuChoices=["B"])
    assert [(r.field, r.old_value, r.new_value) for r in edited] == [
        ("inputType.popupChoices", {"value": ["A"]}, {"value": ["B"]})
    ]


async def test_current_script_through_sweep_and_permission_revocation(db, jamf, connection, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from sqlalchemy import text

    from app.core.bootstrap import create_account
    from app.core.outbox import _build_body, hec_request_bodies
    from app.mdm.jamf.contract import DEFINITION_SCRIPT_DIGEST, digest
    from app.mdm.service import sweep_jamf_connection
    from app.models.schema import AccountRole, Collection, Device, DeviceChange, EventOutbox, ObservationSpan, SensitiveText

    account, _ = await create_account(
        db, email=f"{uuidlib.uuid4().hex}@example.invalid", display_name="Editor", password=ADMIN[1]
    )
    await db.commit()
    raw = {"id": "52", "name": uuidlib.uuid4().hex, "inputType": "SCRIPT", "scriptContents": "private synthetic script 🦉"}
    sibling = {"id": "opaque:053", "name": "Sibling", "inputType": "TEXT"}
    jamf.extension_attribute_definitions = [raw, sibling]
    collection = Collection(
        mdm_connection_id=connection.id, name="Scoped fixture", kind="device_sweep", sections=["extension_attributes"]
    )
    db.add(collection)
    await db.commit()

    async def sweep(*sections):
        result = await sweep_jamf_connection(
            db, connection, trigger=TRIGGER_SWEEP, sections=sections or ("extension_attributes",)
        )
        assert result.ok
        await db.commit()

    await sweep()
    original = raw.pop("scriptContents")
    path = f"/api/attributes/ea:{connection.id}:52/script"
    async with _client() as client:
        assert (await client.post("/api/auth/login", json={"email": account.email, "password": ADMIN[1]})).is_success
        response = await client.get(path)
        assert response.json() == original and response.headers["cache-control"] == "no-store"
        assert (await client.get(f"/api/attributes/ea:{connection.id}:opaque:053")).json()["label"] == "Sibling"
        handler = jamf.handler
        for incomplete in ([sibling], [sibling, {}], [sibling, sibling], [sibling, {"id": False}]):
            with monkeypatch.context() as patch:
                patch.setattr(
                    jamf,
                    "handler",
                    lambda req, incomplete=incomplete: (
                        httpx.Response(200, json={"totalCount": 2, "results": incomplete})
                        if req.url.path.endswith("/computer-extension-attributes")
                        else handler(req)
                    ),
                )
                await sweep()
            assert (await client.get(path)).json() == original
        jamf.extension_attribute_definitions = [
            dict(raw, scriptContents="conflicting one"),
            dict(raw, scriptContents="conflicting two"),
            sibling,
        ]
        await sweep()
        assert (await client.get(path)).json() == original
        jamf.extension_attribute_definitions = [raw, sibling]
        for unreadable in ({}, {"scriptContents": None}, {"scriptContents": "bad\ud800"}):
            raw.update(unreadable)
            await sweep()
            assert (await client.get(path)).json() == original
        jamf.extension_attribute_definitions = None
        await sweep()
        assert (await client.get(path)).json() == original
        jamf.extension_attribute_definitions = [raw, sibling]
        raw.pop("scriptContents")
        raw["inputType"] = {"type": "script", "script": "second private body"}
        await sweep("hardware")
        assert (await client.get(path)).json() == original
        collection.quarantined_extension_attributes = ["52"]
        await db.commit()
        await sweep()
        assert (await client.get(path)).status_code == 404
        collection.quarantined_extension_attributes = []
        await db.commit()
        assert (await client.get(path)).json() == original
        current = update(ObservationSpan).where(
            ObservationSpan.mdm_connection_id == connection.id, ObservationSpan.subject_id == "52", ObservationSpan.is_current
        )
        now = datetime.now(UTC)
        await db.execute(current.values(last_observed_at=now + timedelta(days=1)))
        await db.commit()
        await sweep()
        assert (await client.get(path)).json() == original
        await db.execute(current.values(last_observed_at=now))
        await db.commit()
        await sweep()
        assert (await client.get(path)).json() == "second private body"
        await db.execute(text("UPDATE sensitive_text SET body='invalid' WHERE mdm_connection_id=:id"), {"id": connection.id})
        await db.commit()
        assert (await client.get(path)).status_code == 503
        await sweep()
        assert (await client.get(path)).json() == "second private body"
        rows = (await db.scalars(select(DeviceChange).where(DeviceChange.mdm_connection_id == connection.id))).all()
        assert [(r.field, r.level, r.old_value, r.new_value) for r in rows] == [("script", "high", None, None)]
        device = await db.scalar(select(Device.id).where(Device.mdm_connection_id == connection.id))
        report = await client.get(f"/api/changes?connectionId={connection.id}")
        (change,) = report.json()["items"]
        assert change["field"] == "script" and change["oldValue"] is None and change["newValue"] is None
        (wire,) = (
            await db.scalars(
                select(EventOutbox.payload).where(
                    EventOutbox.payload["subjectLabel"].astext == raw["name"],
                    EventOutbox.payload["field"].astext == "script",
                )
            )
        ).all()
        (encoded,) = hec_request_bodies(wire, max_bytes=100000)
        envelope = json.loads(encoded)
        assert envelope["sourcetype"] == "loon:jamf:mac:extensionAttributeDefinition:change"
        canonical = _build_body(SimpleNamespace(type="generic_webhook"), wire)
        assert envelope["event"] == canonical and canonical["event"] == "device.change"
        assert {"sourcetype", "old", "new"}.isdisjoint(canonical)
        surfaces = [report.text, json.dumps(wire), encoded.decode()]
        for url in (
            "/api/devices",
            "/api/devices/export.csv",
            f"/api/devices/{device}",
            f"/api/devices/{device}/observation",
            f"/api/evidence/report?connectionID={connection.id}",
            f"/api/evidence/report.html?connectionID={connection.id}",
            path[:-7],
        ):
            response = await client.get(url)
            assert response.is_success, url
            surfaces.append(response.text)
        for value in (
            original,
            "second private body",
            DEFINITION_SCRIPT_DIGEST,
            digest("ea-script", original),
            digest("ea-script", "second private body"),
        ):
            assert all(value not in surface for surface in surfaces)
        raw["scriptContents"] = ""
        await sweep()
        assert (await client.get(path)).json() == ""
        await db.execute(update(AccountRole).where(AccountRole.account_id == account.id).values(role="viewer"))
        await db.commit()
        assert (await client.get(path)).status_code == 403
        jamf.extension_attribute_definitions = [sibling]
        await sweep()
        assert await db.scalar(select(SensitiveText.subject_id).where(SensitiveText.mdm_connection_id == connection.id)) is None
