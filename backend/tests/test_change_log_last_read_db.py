"""The change log diffs each section against the last read of it, not against the last span.

A narrower read opens a span holding only the sections it read: an applications-only Webhook
collection (docs/jamf-webhooks.md §8) after a full sweep is a new span without security, local
accounts or the OS. The next full sweep used to diff against that span alone and take every
section it lacked as a first read, so SIP turned off, a firewall turned off, a new local admin
and a macOS update between two full sweeps wrote no `device_changes` row and no `device.change`
event, while the same Mac without the webhook in between wrote all of them. And a quarantine the
Webhook collection and the sweep did not share read as the EA removed on every webhook and added
on every sweep, though nothing on the Mac moved.

Driven end to end: sweeps through `run_one_collection`, what the scheduler calls, and webhooks
through the real `POST /webhooks/jamf/{id}` with the connection's secret, against FakeJamf.
Two connections onto the one fake tenant see the same Mac, so one of them can take a webhook
between its sweeps and the other not, and their change logs can be compared row for row.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import copy
import json
import os
import uuid as uuidlib
from collections import Counter
from contextlib import contextmanager

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, event, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.core.runs import TRIGGER_SWEEP  # noqa: E402
from tests.jamf_fake import HOST, FakeJamf  # noqa: E402

SECRET = "last-read-webhook-secret-7c41e2"
ADMIN = "lastreadadmin"


@pytest_asyncio.fixture(loop_scope="session")
async def connections(db):
    """Two Jamf connections onto the fake tenant, each with its default collections and a
    webhook secret, removed again afterwards with what hangs off them — the rows the way
    `test_jamf_sync_e2e.connection` removes them, and the outbox events these sweeps queued,
    so a pending pile is not left for the next suite's fan-out pass."""
    from app.mdm.collections import ensure_default_collections
    from app.models.schema import (
        Device,
        DeviceExtensionAttribute,
        EventOutbox,
        InstalledApp,
        MdmConnection,
        MdmSyncState,
    )

    floor = await db.scalar(select(EventOutbox.id).order_by(EventOutbox.id.desc()).limit(1)) or 0
    rows = [
        MdmConnection(
            name=f"last read {label} {uuidlib.uuid4().hex[:8]}",
            provider="jamf",
            base_url=HOST,
            credentials_encrypted=json.dumps({"clientId": "client", "clientSecret": "secret"}),
            capability_webhooks=True,
            webhook_secret_encrypted=SECRET,
        )
        for label in ("webhook", "control")
    ]
    db.add_all(rows)
    await db.commit()
    ids = [row.id for row in rows]
    for row in rows:
        await ensure_default_collections(db, row)
    await db.commit()
    try:
        yield ids
    finally:
        await db.rollback()
        device_ids = select(Device.id).where(Device.mdm_connection_id.in_(ids))
        await db.execute(delete(InstalledApp).where(InstalledApp.device_id.in_(device_ids)))
        await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(device_ids)))
        await db.execute(delete(Device).where(Device.mdm_connection_id.in_(ids)))
        await db.execute(delete(MdmSyncState).where(MdmSyncState.mdm_connection_id.in_(ids)))
        # Spans, apertures, collections and change rows cascade in the database.
        await db.execute(delete(MdmConnection).where(MdmConnection.id.in_(ids)))
        await db.execute(delete(EventOutbox).where(EventOutbox.id > floor))
        await db.commit()


async def _collection(db, connection_id: int, kind: str):
    from app.mdm.collections import list_collections

    return next(row for row in await list_collections(db, connection_id) if row.kind == kind)


async def _sweep(db, connection_id: int) -> None:
    from app.mdm.collections import run_one_collection

    row = await _collection(db, connection_id, "device_sweep")
    assert (await run_one_collection(db, row, trigger=TRIGGER_SWEEP)).ok


async def _webhook(connection_id: int, jamf_id: str) -> str:
    """Jamf's recon webhook for one Mac, through the route, answered with the ledger outcome."""
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://last-read.example.com") as client:
        response = await client.post(
            f"/webhooks/jamf/{connection_id}",
            json={"webhook": {"webhookEvent": "ComputerInventoryCompleted"}, "event": {"jssID": jamf_id}},
            headers={"X-API-Key": SECRET},
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted", response.text
    return response.json()["outcome"]


def _change(section, field, label, change, old, new, trigger) -> tuple:
    return (section, field, label, change, json.dumps(old, sort_keys=True), json.dumps(new, sort_keys=True), trigger)


async def _rows(db, connection_id: int, subject_id: str) -> list[tuple]:
    """The Mac's change log on one connection, as (section, field, entry, change, old, new, trigger)."""
    from app.models.schema import DeviceChange

    rows = await db.scalars(
        select(DeviceChange)
        .where(DeviceChange.mdm_connection_id == connection_id, DeviceChange.subject_id == subject_id)
        .order_by(DeviceChange.id)
        .execution_options(populate_existing=True)
    )
    return sorted(_change(r.section, r.field, r.entry_label, r.change, r.old_value, r.new_value, r.trigger) for r in rows.all())


async def _events(db, connection_id: int, subject_id: str) -> list[tuple]:
    """The same, read off the `device.change` events those rows queued."""
    from app.models.schema import EventOutbox

    payloads = await db.scalars(select(EventOutbox.payload).where(EventOutbox.event_type == "device.change"))
    return sorted(
        _change(p["section"], p.get("field"), p.get("entryLabel"), p["change"], p.get("old"), p.get("new"), meta["trigger"])
        for p in payloads.all()
        if str((meta := p["deviceMeta"]).get("connectionID")) == str(connection_id) and meta.get("jamfProID") == subject_id
    )


def _security_drift(record: dict, report_date: str) -> None:
    """On the Mac: SIP disabled, the firewall turned off, a local admin added, macOS updated."""
    record["general"]["reportDate"] = report_date
    record["security"]["sipStatus"] = "DISABLED"
    record["security"]["firewallEnabled"] = False
    accounts = record["localUserAccounts"]
    accounts.append(
        {**copy.deepcopy(accounts[0]), "uid": "777", "username": ADMIN, "fullName": ADMIN, "homeDirectory": f"/Users/{ADMIN}"}
    )
    record["operatingSystem"]["version"] = "27.1"
    record["operatingSystem"]["build"] = "26B1000x"


async def test_a_change_between_two_full_sweeps_is_logged_whether_or_not_a_narrowed_webhook_read_between_them(
    db, jamf: FakeJamf, connections
) -> None:
    """The same Mac on two connections, the same change between two sweeps on each. One
    connection's Webhook collection reads applications only and a recon webhook lands between
    its sweeps; the other has none. Both change logs say the same thing, row for row and event
    for event, and each row names the read its old value came from."""
    from app.models.schema import DeviceChange, ObservationSpan

    narrowed, control = connections
    hook = await _collection(db, narrowed, "webhook")
    hook.sections = ["applications"]
    await db.commit()
    mac = jamf.real["id"]
    jamf.real["general"]["reportDate"] = "2026-08-29T09:00:00.000Z"
    jamf.real["security"]["firewallEnabled"] = True
    for connection_id in connections:
        await _sweep(db, connection_id)

    _security_drift(jamf.real, "2026-08-30T09:00:00.000Z")
    assert await _webhook(narrowed, mac) == "changed"  # the aperture moved; no application did
    assert await _rows(db, narrowed, mac) == []
    for connection_id in connections:
        await _sweep(db, connection_id)

    expected = sorted(
        [
            _change("security", "sipStatus", None, "changed", {"value": "ENABLED"}, {"value": "DISABLED"}, "sweep"),
            _change("security", "firewallEnabled", None, "changed", {"value": True}, {"value": False}, "sweep"),
            _change("operating_system", "version", None, "changed", {"value": "27.0"}, {"value": "27.1"}, "sweep"),
            _change("operating_system", "build", None, "changed", {"value": "26A5378n"}, {"value": "26B1000x"}, "sweep"),
        ]
    )
    control_rows = await _rows(db, control, mac)
    assert [row for row in control_rows if row[0] != "local_user_accounts"] == expected, control_rows
    accounts = [row for row in control_rows if row[0] == "local_user_accounts"]
    assert [(row[3], json.loads(row[5])["username"], json.loads(row[5])["admin"]) for row in accounts] == [("added", ADMIN, True)]
    assert await _rows(db, narrowed, mac) == control_rows
    assert await _events(db, narrowed, mac) == await _events(db, control, mac) == control_rows

    # The webhook's span sits between the sweeps; every row names the first sweep's, which is
    # the read the old values came from and the start of the window the change happened in.
    spans = (
        await db.scalars(
            select(ObservationSpan)
            .where(ObservationSpan.mdm_connection_id == narrowed, ObservationSpan.subject_id == mac)
            .order_by(ObservationSpan.first_collected_at)
        )
    ).all()
    assert [span.last_trigger for span in spans] == ["sweep", "webhook", "sweep"]
    assert sorted(spans[1].section_digests) == ["applications"]
    named = await db.scalars(
        select(DeviceChange.previous_span_id).where(DeviceChange.mdm_connection_id == narrowed, DeviceChange.subject_id == mac)
    )
    assert set(named.all()) == {spans[0].id}


@pytest.mark.parametrize("quarantined_by", ["webhook", "device_sweep"])
async def test_an_extension_attribute_one_collection_quarantines_is_not_logged_removed_and_added_each_round(
    db, jamf: FakeJamf, connections, quarantined_by: str
) -> None:
    """The Webhook collection and the sweep read the same EA section under different
    quarantines, either way round. Two rounds of recon webhook then sweep on a Mac where
    nothing moved log nothing: an EA one read's quarantine hid is a narrower read of it, not a
    removal. An EA both reads admit is still diffed across the two apertures."""
    connection_id = connections[0]
    mac = jamf.real["id"]
    quarantined, watched = (ea["definitionId"] for ea in jamf.real["extensionAttributes"][:2])
    jamf.real["extensionAttributes"][0]["values"] = ["on loan"]
    row = await _collection(db, connection_id, quarantined_by)
    row.quarantined_extension_attributes = [quarantined]
    await db.commit()

    jamf.real["general"]["reportDate"] = "2026-08-29T09:00:00.000Z"
    await _sweep(db, connection_id)
    for day in (30, 31):
        jamf.real["general"]["reportDate"] = f"2026-08-{day}T09:00:00.000Z"
        assert await _webhook(connection_id, mac) == "changed"
        jamf.real["general"]["reportDate"] = f"2026-08-{day}T10:00:00.000Z"
        await _sweep(db, connection_id)
    assert await _rows(db, connection_id, mac) == []
    assert await _events(db, connection_id, mac) == []

    jamf.real["general"]["reportDate"] = "2026-09-01T09:00:00.000Z"
    jamf.real["extensionAttributes"][1]["values"] = ["True"]
    assert await _webhook(connection_id, mac) == "changed"
    rows = await _rows(db, connection_id, mac)
    assert [(section, label, change, trigger) for section, _, label, change, *_, trigger in rows] == [
        ("extension_attributes", "Is a Test Device", "updated", "webhook")
    ], (f"extension attribute {watched}", rows)


@contextmanager
def _statements():
    from app.core.database import engine

    seen: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


async def test_a_sweep_after_a_narrowed_webhook_looks_back_once_per_mac_not_once_per_section(
    db, jamf: FakeJamf, connections, monkeypatch
) -> None:
    """The cost of looking past a narrower read, counted inside a real sweep. The Mac that took
    an applications-only webhook between two sweeps pays one read more than the same Mac
    without it — one walk back along its spans for all thirteen sections the webhook did not
    read — and loads only the sections that moved, as the Mac without it does. A Mac whose
    last span read every section pays nothing."""
    from app.mdm import service

    narrowed, control = connections
    hook = await _collection(db, narrowed, "webhook")
    hook.sections = ["applications"]
    await db.commit()
    mac, quiet = jamf.real["id"], jamf.synthetic["id"]
    jamf.real["general"]["reportDate"] = "2026-08-29T09:00:00.000Z"
    for connection_id in connections:
        await _sweep(db, connection_id)
    _security_drift(jamf.real, "2026-08-30T09:00:00.000Z")
    assert await _webhook(narrowed, mac) == "changed"

    ingest = service.ingest_computer
    sent: dict[tuple[int, str], list[str]] = {}
    with _statements() as seen:

        async def counted(db, connection, raw, **kwargs):
            start = len(seen)
            result = await ingest(db, connection, raw, **kwargs)
            sent[(connection.id, str(raw["id"]))] = seen[start:]
            return result

        monkeypatch.setattr(service, "ingest_computer", counted)
        for connection_id in connections:
            db.expunge_all()  # as a tick's session starts: nothing held from the reads before
            await _sweep(db, connection_id)

    def ledger_reads(statements: list[str]) -> Counter:
        """The reads of the ledger: spans, sections, entries, apertures."""
        return Counter(s for s in statements if s.lstrip().startswith(("SELECT", "WITH")) and "FROM observation_" in s)

    def walks(statements: list[str]) -> int:
        return sum("WITH RECURSIVE last_reads" in statement for statement in statements)

    assert walks(sent[(narrowed, mac)]) == 1
    assert walks(sent[(control, mac)]) == walks(sent[(narrowed, quiet)]) == walks(sent[(control, quiet)]) == 0
    extra = ledger_reads(sent[(narrowed, mac)]) - ledger_reads(sent[(control, mac)])
    assert list(extra.elements()) == [s for s in sent[(narrowed, mac)] if "last_reads" in s]
    assert not ledger_reads(sent[(control, mac)]) - ledger_reads(sent[(narrowed, mac)])
    assert ledger_reads(sent[(narrowed, quiet)]) == ledger_reads(sent[(control, quiet)])
