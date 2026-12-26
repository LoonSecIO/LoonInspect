"""The Jamf behaviour baseline (#1242, part of #1227): sweeps, a targeted refresh and a webhook as they
behave today, kept as checked-in data, so moving Jamf code behind the MDM interface (#1243 to #1246)
fails here when it alters a connection-scoped id, an observation digest, a history point, a change
record, an export row or a SIEM event. Two fake Jamf Pro servers answer by host, A with Macs 1 and 2,
B with a Mac 1 of its own: the same Jamf id, another device. Every value is synthetic. `Baseline.record`
runs one step and compares what it wrote or moved, and what the caller got back, with
`fixtures/jamf_baseline/<name>.jsonl`, one record per line, failing with the paths that differ.
Rewrite the files on purpose only: UPDATE_JAMF_BASELINE=1 uv run pytest tests/test_jamf_baseline_db.py

Those Macs carry no extension attributes. The `extension_attributes_*` files are the case that does (#1320): Macs with
attributes in three of Jamf's six lists, read in full, read short of a list, and read in full again. A Mac's attribute
rows ride its `device` record only when it has any, so the files recorded before that case read as they did.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.core.outbox import hec_events  # noqa: E402
from app.core.runs import TRIGGER_SWEEP, pull_event_id  # noqa: E402
from app.mdm.collections import run_enabled_collections  # noqa: E402
from app.mdm.jamf.contract import V0_SECTIONS  # noqa: E402
from app.models import schema  # noqa: E402
from tests.jamf_fake import FIXTURES, FakeJamf  # noqa: E402

EXPECTED = Path(__file__).parent / "fixtures" / "jamf_baseline"
RUNBOOK = (Path(__file__).resolve().parents[2] / "docs" / "troubleshooting.md").read_text(encoding="utf-8")
SECRET, CREDENTIALS = "jamf-baseline-webhook-secret", json.dumps({"clientId": "client", "clientSecret": "secret"})
ADMIN = ("jamf-baseline-admin@build.example.com", "jamf-baseline-admin-password")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+(?:Z|[+-]\d{2}:\d{2})?)?")
HTTP_ERROR = re.compile(r"\b([1-5]\d\d)\b.*?(https?://[^?'\"\s]+)", re.S)
RUN = "id trigger lock_class comparison status error device_count devices_processed devices_failed observations"
SPAN = "id previous_id subject_kind subject_id udid serial_number contract_version aperture_digest head_digest section_digests"
SPAN += " report_at first_observed_at last_observed_at observation_count last_trigger"
CHANGE = "subject_id span_id previous_span_id observed_at trigger section entry_kind entry_label change old_value new_value level"
DEVICE = "mdm_provider platform external_id serial_number hostname last_check_in last_inventory_at managed supervised"
DEVICE += " os_version os_build model_identifier cpu_arch site building_id department_id"
APP, HISTORY = "name bundle_id version short_version app_hash version_hash", "span_id observed_at collected_at assessment"
ATTRIBUTE = "definition_id name values source enabled"


def _mac(server: str, jamf_id: str, day: int, *apps: str) -> dict:
    """The synthetic fixture as Mac `jamf_id` of `server` on 2025-06-`day`, lists emptied but apps ("Editor 1.0")."""
    mac = json.loads((FIXTURES / "computer_inventory_detail.json").read_text())
    for value in mac.values():
        if isinstance(value, dict) and "extensionAttributes" in value:
            value["extensionAttributes"] = []
    mac.update({key: [] for key, value in mac.items() if isinstance(value, list)})
    tag, report = f"{server}{jamf_id}", f"2025-06-{day:02d}T10:00:00.000Z"
    mac.update(id=jamf_id, udid=f"00000000-0000-4000-8000-0000000000{tag}")
    mac["general"].update(name=f"jamf-baseline-{tag.lower()}", reportDate=report, lastContactTime=report)
    mac["general"]["managementId"], mac["hardware"]["serialNumber"] = f"00000000-0000-4000-9000-0000000000{tag}", f"BASELINE{tag}"
    mac["applications"] = [
        {"name": f"Fixture {n}.app", "path": f"/Applications/Fixture {n}.app", "version": v, "macAppStore": False}
        | {"bundleId": f"io.example.baseline.{n.lower()}", "sizeMegabytes": 12, "updateAvailable": False}
        for n, v in (app.split() for app in apps)
    ]
    return mac


def _attributes(mac: dict, **lists: dict[str, str]) -> dict:
    """`mac` with extension attributes. Each keyword is one of Jamf's six lists, `extensionAttributes` for the top-level
    one and its display section for another, and maps "101 Asset Tier" to that attribute's one value."""
    for place, attributes in lists.items():
        (mac if place == "extensionAttributes" else mac[place])["extensionAttributes"] = [
            {"definitionId": key.split()[0], "name": key.split(None, 1)[1], "description": "", "enabled": True}
            | {"multiValue": False, "values": [value], "dataType": "STRING", "options": [], "inputType": "TEXT"}
            for key, value in attributes.items()
        ]
    return mac


def _attributed(day: int, sensor: str = "7.1") -> list[dict]:
    """Server A's two Macs on 2025-06-`day` with extension attributes in three lists: A:1 has two in the top-level list,
    its sensor version under general and a cost center under purchasing; A:2 one in the top-level list and a cost center."""
    one = _attributes(
        _mac("A", "1", day, "Editor 1.0"),
        extensionAttributes={"101 Asset Tier": "gold", "102 Disk Health": "ok"},
        general={"201 Sensor Version": sensor},
        purchasing={"301 Cost Center": "CC-1"},
    )
    two = _mac("A", "2", day, "Editor 1.0")
    return [one, _attributes(two, extensionAttributes={"101 Asset Tier": "silver"}, purchasing={"301 Cost Center": "CC-2"})]


class _Server(FakeJamf):
    """FakeJamf with this file's Macs and no groups or EA definitions, pages carrying only the sections asked for."""

    def __init__(self, *macs: dict) -> None:
        super().__init__()
        self.macs, self.smart_groups, self.extension_attribute_definitions = list(macs), [], []
        self.pages_carry_only_requested_sections = True

    @property
    def computers(self) -> list[dict]:
        return self.macs


def normalise(value, names: dict[str, str], since: datetime, key: str | None = None):
    """The one place a recorded value changes before it is compared, and only these: ids minted while the test
    runs (run ids as `jobID`, span ids, each pull's `eventID`, connection ids under `connectionID`) become the
    names `Baseline.state` gives them; our own clock, a timestamp from `since` (five minutes before the test's
    first write) to now as ISO text or epoch seconds, becomes `<now>`, that window's date (`shortDate`) `<today>`
    (device time, all in 2025 here, lies outside the window: a value moving between the clocks fails);
    `removedApps` is sorted, listed today in whatever order Postgres returns the Mac's app rows (no ORDER BY); and
    an `error` naming an HTTP status and then a URL, httpx's own text where a run still stores it raw ("Server error
    '500 Internal Server Error' for url '…'"), becomes `<HTTP 500 for the URL less its query>`: httpx may reword it.
    No recorded file holds one since a read Jamf refused began to name its privilege instead (#1378)."""
    if key == "connectionID":
        return names.get(f"connection {value}", value)
    if key == "error" and isinstance(value, str) and (said := HTTP_ERROR.search(value)):
        return f"<HTTP {said[1]} for {said[2]}>"
    if key == "removedApps" and isinstance(value, list):
        value = sorted(value, key=lambda app: json.dumps(app, sort_keys=True))
    if isinstance(value, dict):
        return {k: normalise(v, names, since, k) for k, v in value.items()}
    if isinstance(value, list):
        return [normalise(v, names, since) for v in value]
    if isinstance(value, float) and since.timestamp() <= value <= time.time():
        return "<now>"
    if isinstance(value, str) and value in names:
        return names[value]
    if isinstance(value, str) and STAMP.fullmatch(value):
        if len(value) == 10:
            return "<today>" if since.date().isoformat() <= value <= datetime.now(UTC).date().isoformat() else value
        moment = datetime.fromisoformat(value)
        return "<now>" if since <= (moment if moment.tzinfo else moment.replace(tzinfo=UTC)) <= datetime.now(UTC) else value
    return value


def _diff(expected, actual, path: str):
    """Each path at which `actual` differs from `expected`, with both values; list items by index."""
    if isinstance(expected, list) and isinstance(actual, list):
        expected, actual = dict(enumerate(expected)), dict(enumerate(actual))
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in dict.fromkeys([*expected, *actual]):
            yield from _diff(expected.get(key, "(absent)"), actual.get(key, "(absent)"), f"{path}.{key}")
    elif expected != actual or type(expected) is not type(actual):
        yield f"{path}: expected {json.dumps(expected)[:300]}, got {json.dumps(actual)[:300]}"


def _cols(row, columns: str, **extra) -> dict:
    return extra | {column: getattr(row, column) for column in columns.split()}


class Baseline:
    def __init__(self, db, connections: dict, servers: dict[str, _Server], watermark: int, client: httpx.AsyncClient) -> None:
        self.db, self.connections, self.servers, self.watermark, self.client = db, connections, servers, watermark, client
        self.label, self.names = {connection.id: key for key, connection in connections.items()}, {}
        self.since = datetime.now(UTC) - timedelta(minutes=5)

    async def sweep(self, *keys: str) -> None:
        for key in keys:
            await run_enabled_collections(self.db, self.connections[key], trigger=TRIGGER_SWEEP)

    async def webhook(self, key: str, jss_id: int) -> list[dict]:
        body = {"webhook": {"webhookEvent": "ComputerInventoryCompleted"}, "event": {"jssID": jss_id}}
        response = await self.client.post(f"/webhooks/jamf/{self.connections[key].id}", json=body, headers={"X-API-Key": SECRET})
        return [{"result": ["webhook", response.status_code, response.json()]}]

    async def refresh(self, key: str, jamf_id: str) -> list[dict]:
        device = next(id_ for id_, row in (await self.state())["device"].items() if row["device"] == f"{key}:{jamf_id}")
        response = await self.client.post(f"/api/devices/{device}/refresh")
        return [{"result": ["refresh", response.status_code, response.json()]}]

    async def _rows(self, model, *where, order) -> list:
        statement = select(model).where(*(where or [model.mdm_connection_id.in_(self.label)])).order_by(order)
        return list((await self.db.execute(statement.execution_options(populate_existing=True))).scalars().all())

    async def state(self) -> dict[str, dict]:
        """Every row this test's connections own, projected and keyed by id; and in `self.names`, names for the
        ids it minted: runs `job1`… as they started, pulls after run and Mac, spans `A:1#1`… as they opened."""
        await self.db.commit()  # the routes write through sessions of their own
        s, label = schema, self.label
        runs = await self._rows(s.Run, order=s.Run.started_at)
        spans = await self._rows(s.ObservationSpan, order=s.ObservationSpan.first_collected_at)
        changes = await self._rows(s.DeviceChange, order=s.DeviceChange.id)
        devices = await self._rows(s.Device, order=s.Device.hostname)
        named = {row.id: f"{label[row.mdm_connection_id]}:{row.external_id}" for row in devices}
        events = await self._rows(s.EventOutbox, s.EventOutbox.id > self.watermark, order=s.EventOutbox.id)
        events = [row for row in events if row.payload.get("jobID") in {str(run.id) for run in runs}]
        apps = await self._rows(s.InstalledApp, s.InstalledApp.device_id.in_(named), order=s.InstalledApp.name)
        point = s.DeviceHistoryPoint
        points = await self._rows(point, point.device_id.in_(named), order=point.collected_at)
        held = {key: [_cols(app, APP) for app in apps if app.device_id == key] for key in named}
        attribute = s.DeviceExtensionAttribute
        attributes = await self._rows(attribute, attribute.device_id.in_(named), order=attribute.definition_id)
        reported = {key: [_cols(row, ATTRIBUTE) for row in attributes if row.device_id == key] for key in named}
        reported = {key: {"extension_attributes": rows} for key, rows in reported.items() if rows}
        self.names = {f"connection {key}": value for key, value in label.items()}
        for number, run in enumerate(runs, 1):
            self.names[str(run.id)], server = f"job{number}", label[run.mdm_connection_id]
            for mac in self.servers[server].macs:
                self.names[pull_event_id(run.id, "macos", mac["id"])] = f"pull job{number} {server}:{mac['id']}"
        opened = Counter()
        for span in spans:
            opened[subject := f"{label[span.mdm_connection_id]}:{span.subject_id}"] += 1
            self.names[str(span.id)] = f"{subject}#{opened[subject]}"
        return {
            "run": {row.id: _cols(row, RUN, connection=label[row.mdm_connection_id]) for row in runs},
            "event": {row.id: {"type": row.event_type, "hec": hec_events(row.payload)} for row in events},
            "change": {row.id: _cols(row, CHANGE, connection=label[row.mdm_connection_id]) for row in changes},
            "history": {row.id: _cols(row, HISTORY, device=named[row.device_id]) for row in points},
            "span": {row.id: _cols(row, SPAN, connection=label[row.mdm_connection_id]) for row in spans},
            "device": {
                row.id: _cols(row, DEVICE, device=named[row.id], apps=held[row.id]) | reported.get(row.id, {}) for row in devices
            },
        }

    async def record(self, name: str, step) -> None:
        """Run `step`; compare what it wrote and returned with <name>.jsonl, rewritten under UPDATE_JAMF_BASELINE=1."""
        before = await self.state()
        extra = await step() or []
        after = await self.state()
        records = [{kind: row} for kind, rows in after.items() for key, row in rows.items() if before[kind].get(key) != row]
        records = json.loads(json.dumps(records + extra, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v)))
        actual, path = normalise(records, self.names, self.since), EXPECTED / f"{name}.jsonl"
        if os.environ.get("UPDATE_JAMF_BASELINE"):
            path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in actual), encoding="utf-8")
        differences = list(_diff([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()], actual, name))
        assert not differences, f"{len(differences)} difference(s) from {path.name}:\n" + "\n".join(differences[:40])


@pytest_asyncio.fixture(loop_scope="session")
async def baseline(db, monkeypatch):
    """Connections A and B on their own servers, an administrator signed in, the corpus held off, the change policy
    at its defaults. What the connections own (as test_jamf_sync_e2e.py deletes it) and this file's apps go before and after."""
    from app.core import vuln
    from app.core.bootstrap import create_account
    from app.core.config import settings
    from app.main import app
    from app.mdm.jamf.client import JamfClient

    s, mine = schema, select(schema.MdmConnection.id).where(schema.MdmConnection.name.like("Jamf baseline %"))

    async def purge() -> None:
        devices = select(s.Device.id).where(s.Device.mdm_connection_id.in_(mine))
        await db.execute(delete(s.InstalledApp).where(s.InstalledApp.device_id.in_(devices)))
        await db.execute(delete(s.DeviceExtensionAttribute).where(s.DeviceExtensionAttribute.device_id.in_(devices)))
        await db.execute(delete(s.Device).where(s.Device.mdm_connection_id.in_(mine)))
        await db.execute(delete(s.MdmSyncState).where(s.MdmSyncState.mdm_connection_id.in_(mine)))
        await db.execute(delete(s.MdmConnection).where(s.MdmConnection.name.like("Jamf baseline %")))
        await db.execute(delete(s.AppCatalogEntry).where(s.AppCatalogEntry.bundle_id.like("io.example.baseline.%")))
        await db.execute(delete(s.ChangePolicy))
        await db.execute(delete(s.LoginAttempt).where(s.LoginAttempt.identifier == ADMIN[0]))
        await db.commit()

    servers = {"A": _Server(_mac("A", "1", 1, "Editor 1.0", "Notes 2.3"), _mac("A", "2", 1, "Editor 1.0", "Sync 5.1"))}
    servers["B"] = _Server(_mac("B", "1", 1, "Editor 1.0"))
    route = {f"jamf-{key.lower()}.example.com": server for key, server in servers.items()}

    @asynccontextmanager
    async def http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: route[r.url.host].handler(r))) as client:
            yield client

    monkeypatch.setattr(JamfClient, "http", http)
    monkeypatch.setattr(vuln, "_INSTALLED", None)
    monkeypatch.setattr(settings, "vuln_tenant_selection", False)
    await purge()
    if (await db.execute(select(s.Account).where(s.Account.email == ADMIN[0]))).first() is None:
        await create_account(db, email=ADMIN[0], display_name="jamf baseline admin", password=ADMIN[1], roles=("admin",))
    connections = {}
    for key, host in zip(servers, route, strict=True):
        db.add(row := s.MdmConnection(name=f"Jamf baseline {key}", provider="jamf", base_url=f"https://{host}"))
        row.credentials_encrypted, row.webhook_secret_encrypted, row.capability_webhooks = CREDENTIALS, SECRET, True
        await db.commit()
        connections[key] = row
    watermark = (await db.execute(select(func.coalesce(func.max(s.EventOutbox.id), 0)))).scalar_one()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://build.example.com") as client:
        signed_in = await client.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
        assert signed_in.status_code == 200, signed_in.text
        client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
        try:
            yield Baseline(db, connections, servers, watermark, client)
        finally:
            await db.rollback()
            await purge()


async def test_sweeps(baseline) -> None:
    """A first read of both servers (Jamf id 1 under A and B: two devices, each its own span, history and export row),
    the same read again, then a real change read in full: A:1 Editor to 1.1 and Viewer installed, A:2 Sync removed."""

    async def first() -> list[dict]:
        await baseline.sweep("A", "B")
        exported = await baseline.client.get("/api/devices/export.csv", params={"q": "jamf-baseline-"})
        return [{"export": [exported.status_code, *exported.text.splitlines()]}]

    await baseline.record("complete_read", first)
    await baseline.record("repeat_sweep", lambda: baseline.sweep("A", "B"))
    baseline.servers["A"].macs = [_mac("A", "1", 2, "Editor 1.1", "Notes 2.3", "Viewer 3.0"), _mac("A", "2", 2, "Editor 1.0")]
    await baseline.record("real_change", lambda: baseline.sweep("A"))


async def test_partial_read(baseline) -> None:
    """A sweep asked for applications; A:1 answered `"applications": null`, A:2 with no such key.
    Recorded as it behaves today; the invariant is the next test's."""
    await baseline.sweep("A")
    baseline.servers["A"].macs[0]["applications"] = None
    del baseline.servers["A"].macs[1]["applications"]
    await baseline.record("partial_read", lambda: baseline.sweep("A"))


@pytest.mark.parametrize("omission", ["unrequested", "null", "absent"])
async def test_an_omitted_app_section_keeps_apps_and_emits_no_removal(baseline, omission) -> None:
    """For each way A:1's apps can be missing from a sweep (not asked for, #93; asked for and
    answered null or not at all, #1265), its app rows stand and nothing says an app was removed."""
    await baseline.sweep("A")
    if omission == "unrequested":
        unrequested = update(schema.Collection).where(schema.Collection.mdm_connection_id == baseline.connections["A"].id)
        await baseline.db.execute(unrequested.values(sections=[section for section in V0_SECTIONS if section != "applications"]))
    elif omission == "null":
        baseline.servers["A"].macs[0]["applications"] = None
    else:
        del baseline.servers["A"].macs[0]["applications"]
    before = await baseline.state()
    await baseline.sweep("A")
    after = await baseline.state()
    apps = [[row["apps"] for row in state["device"].values() if row["device"] == "A:1"] for state in (before, after)]
    removed = [row for key, row in after["change"].items() if key not in before["change"] and row["change"] == "removed"]
    sent = [hec["event"] for key in after["event"].keys() - before["event"].keys() for hec in after["event"][key]["hec"]]
    removed += [event for event in sent if event.get("removedApps") or event.get("change") == "removed"]
    assert (apps[1], removed) == (apps[0], [])


async def test_after_an_unanswered_read_a_complete_one_records_only_real_changes(baseline) -> None:
    """#1265's open question. A:1 answers two sweeps without applications: the second opens no span and records nothing,
    and each says so once on its run log. Then A:1 answers in full without Notes: the change log and the delta event
    carry that one removal, and nothing is re-added. Last, Update this device meets the same answer and says so too."""
    await baseline.sweep("A")
    del baseline.servers["A"].macs[0]["applications"]
    await baseline.sweep("A")
    quiet = await baseline.state()
    await baseline.sweep("A")
    after = await baseline.state()
    assert [after[kind].keys() - quiet[kind].keys() for kind in ("span", "change", "history")] == [set()] * 3
    baseline.servers["A"].macs[0]["applications"] = _mac("A", "1", 1, "Editor 1.0")["applications"]
    await baseline.sweep("A")
    final = await baseline.state()
    changes = [
        (row["subject_id"], row["change"], row["old_value"]["name"])
        for key, row in final["change"].items()
        if key not in after["change"]
    ]
    sent = [hec["event"] for key in final["event"].keys() - after["event"].keys() for hec in final["event"][key]["hec"]]
    delta = [(event["addedApps"], [app["name"] for app in event["removedApps"]]) for event in sent if "removedApps" in event]
    assert (changes, delta) == ([("1", "removed", "Fixture Notes.app")], [([], ["Fixture Notes.app"])])
    log = schema.RunLogLine
    said = select(log.run_id, log.message, log.fields).where(log.run_id.in_(list(final["run"])), log.message.startswith("Jamf "))
    lines = (await baseline.db.execute(said.order_by(log.ts))).all()
    unanswered = {"section": "applications", "computers": 1, "jamfId": "1"}
    assert [(baseline.names[str(line.run_id)], line.fields) for line in lines] == [("job2", unanswered), ("job3", unanswered)]
    assert lines[0].message == (
        "Jamf answered 1 computer without the applications (APPLICATIONS) section this run asked for; the first was Jamf ID 1. "
        "LoonInspect kept each one's earlier list and recorded nothing as removed. Next: open that computer's inventory in "
        "Jamf Pro and look for the section (troubleshooting.md §1 step 9)."
    )
    assert "\n9. **The run log says *Jamf answered " in RUNBOOK.split("\n## 1. ")[1].split("\n## 2. ")[0]
    del baseline.servers["A"].macs[0]["applications"]
    assert (await baseline.refresh("A", "1"))[0]["result"][1] == 200
    refreshed = (await baseline.state())["run"].keys() - final["run"].keys()
    said = select(log.fields).where(log.run_id.in_(list(refreshed)), log.message.startswith("Jamf "))
    assert (await baseline.db.execute(said)).scalars().all() == [unanswered]  # Update this device says it on its own run


async def test_targeted_reads(baseline) -> None:
    """Update this device from Jamf for A:1 after Notes 2.4, then ComputerInventoryCompleted for Jamf id 1 on A after it
    installed Viewer: each reads that one Mac by id, on A alone; B's Mac 1 is untouched."""
    await baseline.sweep("A", "B")
    baseline.servers["A"].macs[0] = _mac("A", "1", 2, "Editor 1.0", "Notes 2.4")
    await baseline.record("targeted_refresh", lambda: baseline.refresh("A", "1"))
    baseline.servers["A"].macs[0] = _mac("A", "1", 3, "Editor 1.0", "Notes 2.4", "Viewer 3.0")
    await baseline.record("webhook_event", lambda: baseline.webhook("A", 1))


def _attribute_rows(state: dict, device: str) -> list[tuple[str, list, str]]:
    (row,) = [row for row in state["device"].values() if row["device"] == device]
    return [(each["definition_id"], each["values"], each["source"]) for each in row.get("extension_attributes", [])]


def _since(before: dict, after: dict) -> tuple[list[dict], list[dict]]:
    """The change rows written and the SIEM events queued between two states."""
    changes = [row for key, row in after["change"].items() if key not in before["change"]]
    return changes, [hec["event"] for key in after["event"].keys() - before["event"].keys() for hec in after["event"][key]["hec"]]


async def test_extension_attributes(baseline) -> None:
    """The case with extension attributes (#1320), in three of Jamf's six lists. A first read in full. Then a sweep Jamf
    answers one list short: A:1 with no top-level list, while its sensor version under general moved to 7.2; A:2 with
    `null` for the list under purchasing. Neither Mac's attributes are read, so every row stands and nothing is
    recorded or sent about them. Then in full again: A:1 at 7.2 and without Disk Health, A:2 with an empty list under
    purchasing, which is an answer and removes its cost center."""
    baseline.servers["A"].macs = _attributed(1)
    await baseline.record("extension_attributes_read", lambda: baseline.sweep("A"))
    one, two = baseline.servers["A"].macs = _attributed(2, sensor="7.2")
    del one["extensionAttributes"]
    two["purchasing"]["extensionAttributes"] = None
    await baseline.record("extension_attributes_unanswered", lambda: baseline.sweep("A"))
    one, two = baseline.servers["A"].macs = _attributed(3, sensor="7.2")
    one["extensionAttributes"] = one["extensionAttributes"][:1]
    two["purchasing"]["extensionAttributes"] = []
    await baseline.record("extension_attributes_answered_again", lambda: baseline.sweep("A"))


@pytest.mark.parametrize("left_out", ["unrequested", "top-level null", "top-level absent", "display null", "display absent"])
async def test_an_omitted_extension_attribute_list_keeps_the_values_and_emits_no_removal(baseline, left_out) -> None:
    """For each way a list of A:1's extension attributes can be missing from a sweep (the section not asked for, #98;
    the top-level list or the one under purchasing answered null or not at all, #1320), its four attribute rows stand,
    those from the lists that did arrive too, and nothing recorded or sent says anything about an attribute."""
    baseline.servers["A"].macs = _attributed(1)
    start = await baseline.state()
    await baseline.sweep("A")
    mac = baseline.servers["A"].macs[0]
    if left_out == "unrequested":
        unrequested = update(schema.Collection).where(schema.Collection.mdm_connection_id == baseline.connections["A"].id)
        await baseline.db.execute(unrequested.values(sections=[name for name in V0_SECTIONS if name != "extension_attributes"]))
    else:
        holder = mac if left_out.startswith("top-level") else mac["purchasing"]
        if left_out.endswith("null"):
            holder["extensionAttributes"] = None
        else:
            del holder["extensionAttributes"]
    before = await baseline.state()
    await baseline.sweep("A")
    after = await baseline.state()
    assert sum("ea" in event for event in _since(start, before)[1]) == 6  # the first read sent every attribute
    changes, sent = _since(before, after)
    about_it = [event for event in sent if event.get("deviceMeta", {}).get("serialNumber") == "BASELINEA1"]
    assert {event["event"] for event in about_it} == {"device.inventory"}  # its snapshot went out, section by section
    said = [event for event in about_it if "ea" in event or "change" in event]
    assert (_attribute_rows(after, "A:1"), changes, said) == (_attribute_rows(before, "A:1"), [], [])
    assert [row[0] for row in _attribute_rows(after, "A:1")] == ["101", "102", "201", "301"]


async def test_an_empty_extension_attribute_list_still_removes(baseline) -> None:
    """`[]` is an answer (#1320). A:1's top-level list comes back empty: its two attributes there are gone, each
    recorded and sent as removed once, and the two under general and purchasing stand."""
    baseline.servers["A"].macs = _attributed(1)
    await baseline.sweep("A")
    baseline.servers["A"].macs[0]["extensionAttributes"] = []
    before = await baseline.state()
    await baseline.sweep("A")
    after = await baseline.state()
    changes, sent = _since(before, after)
    removed = [("removed", "extension_attributes", label) for label in ("Asset Tier", "Disk Health")]
    assert sorted((row["change"], row["section"], row["entry_label"]) for row in changes) == removed
    assert sorted((event["change"], event["section"], event["entryLabel"]) for event in sent if "change" in event) == removed
    assert [row[0] for row in _attribute_rows(after, "A:1")] == ["201", "301"]
    assert sorted(event["ea"]["definitionId"] for event in sent if "ea" in event) == ["101", "201", "301", "301"]


async def test_after_an_unanswered_extension_attribute_list_a_complete_read_records_only_real_changes(baseline) -> None:
    """A:1 answers two sweeps without its top-level list and A:2 without the list under purchasing: the second sweep opens
    no span and records nothing, and each run says so once, naming both lists. Then both answer in full, A:1 with a new
    sensor version: the change log carries that one change, and nothing is added again or removed. Last, Update this
    device meets A:1's short answer and says so on its own run."""
    baseline.servers["A"].macs = _attributed(1)
    await baseline.sweep("A")
    one, two = baseline.servers["A"].macs
    top_level = one.pop("extensionAttributes")
    del two["purchasing"]["extensionAttributes"]
    await baseline.sweep("A")
    quiet = await baseline.state()
    await baseline.sweep("A")
    after = await baseline.state()
    assert [after[kind].keys() - quiet[kind].keys() for kind in ("span", "change", "history")] == [set()] * 3
    baseline.servers["A"].macs = _attributed(1, sensor="7.2")
    await baseline.sweep("A")
    final = await baseline.state()
    changes, sent = _since(after, final)
    assert [(row["subject_id"], row["change"], row["old_value"]["values"], row["new_value"]["values"]) for row in changes] == [
        ("1", "updated", ["7.1"], ["7.2"])
    ]
    assert [(event["change"], event["entryLabel"]) for event in sent if "change" in event] == [("updated", "Sensor Version")]
    log = schema.RunLogLine
    said = select(log.run_id, log.message, log.fields).where(log.run_id.in_(list(final["run"])), log.message.startswith("Jamf "))
    lines = (await baseline.db.execute(said.order_by(log.ts))).all()
    unanswered = {"section": "extension_attributes", "computers": 2, "jamfId": "1"}
    unanswered["lists"] = {"extensionAttributes": 1, "purchasing.extensionAttributes": 1}
    assert [(baseline.names[str(line.run_id)], line.fields) for line in lines] == [("job2", unanswered), ("job3", unanswered)]
    assert lines[0].message == (
        "Jamf answered 2 computers with an extension attribute list missing; the first was Jamf ID 1. Missing for one or "
        "more of them: the top-level list and the list under purchasing. LoonInspect read none of their extension attributes, "
        "kept each one's earlier values and recorded nothing as removed. Next: look for that computer's extension attributes "
        "in Jamf Pro (troubleshooting.md §1 step 9)."
    )
    step = RUNBOOK.split("\n## 1. ")[1].split("\n## 2. ")[0].split("\n9. **The run log says *Jamf answered ")[1]
    assert "with an extension attribute list missing*" in " ".join(step.split("\n10. ")[0].split())
    del baseline.servers["A"].macs[0]["extensionAttributes"]
    assert top_level and (await baseline.refresh("A", "1"))[0]["result"][1] == 200
    refreshed = (await baseline.state())["run"].keys() - final["run"].keys()
    said = select(log.fields).where(log.run_id.in_(list(refreshed)), log.message.startswith("Jamf "))
    alone = unanswered | {"computers": 1, "lists": {"extensionAttributes": 1}}
    assert (await baseline.db.execute(said)).scalars().all() == [alone]  # Update this device says it on its own run


async def test_the_line_for_every_list_missing_across_a_large_fleet_is_not_cut_short(baseline) -> None:
    """The run log keeps 512 characters of a line. With all six lists missing for a million computers and the longest
    Jamf ID there is, the line still names every list and ends with its next check."""
    from app.mdm.jamf.contract import unanswered_extension_attribute_lists
    from app.mdm.jamf.inventory import Unanswered, log_unanswered

    await baseline.sweep("A")
    (run,) = (
        await baseline.db.execute(select(schema.Run).where(schema.Run.id.in_(list((await baseline.state())["run"]))))
    ).scalars()
    lists = unanswered_extension_attribute_lists({"id": "1"}, V0_SECTIONS)
    assert len(lists) == 6
    tally = Unanswered({"extension_attributes": (1_000_000, "9" * 20)}, dict.fromkeys(lists, 1_000_000))
    await log_unanswered(baseline.db, run, tally)
    log = schema.RunLogLine
    (line,) = (
        await baseline.db.execute(select(log.message).where(log.run_id == run.id, log.message.startswith("Jamf ")))
    ).scalars()
    assert "the top-level list and the lists under general, hardware, operating_system, user_and_location, purchasing." in line
    assert line.endswith("(troubleshooting.md §1 step 9).")
