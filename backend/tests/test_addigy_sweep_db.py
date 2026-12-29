"""An Addigy organization read through the whole ingest path (#1228): what a sweep records, and what it leaves alone."""

from __future__ import annotations

import csv
import json
import os
import random
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import StringIO
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.core.application_risk import application_rows  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.device_scope import scoped_devices  # noqa: E402
from app.core.explain_attribute import attribute_facts  # noqa: E402
from app.core.outbox import hec_events  # noqa: E402
from app.mdm.addigy import client as client_module  # noqa: E402
from app.mdm.addigy.client import AddigyClient  # noqa: E402
from app.mdm.addigy.connection import PREVIEW_OFF  # noqa: E402
from app.mdm.addigy.errors import APPS_REFUSED  # noqa: E402
from app.models import schema as s  # noqa: E402
from app.schemas.patch_plans import ApplicationScope, DeviceScope  # noqa: E402
from tests import addigy_rehearsal as rehearsal  # noqa: E402
from tests import test_departure_db  # noqa: E402
from tests.addigy_fake import HOST, ORGANIZATION, OTHER_ORGANIZATION, TOKEN, FakeAddigy, fixture  # noqa: E402
from tests.explain_http_fixtures import click  # noqa: E402, F401
from tests.test_changes_prompt_db import _reply  # noqa: E402
from tests.test_vuln_answer_db import _device, _judge  # noqa: E402
from tests.test_vuln_library_db import acting_tenant  # noqa: E402, F401
from tests.test_vuln_library_db import empty as library  # noqa: E402, F401

connection = test_departure_db.connection  # Jamf control for the Explain fixture.

NAME = "Addigy preview test"
ADMIN = ("addigy-preview@example.com", "addigy-preview-test-password")


class Preview:
    def __init__(self, db, fake: FakeAddigy, connection: s.MdmConnection, client: httpx.AsyncClient, watermark: int) -> None:
        self.db, self.fake, self.connection, self.client, self.watermark = db, fake, connection, client, watermark

    async def sweep(self) -> s.Run:
        """Run now, as the button does, and the run it made."""
        answer = await self.client.post(f"/api/mdm/connections/{self.connection.id}/sync")
        assert answer.status_code == 202, answer.text
        run = await self.db.get(s.Run, answer.json()["jobId"], populate_existing=True)
        assert run.status != "running"
        return run

    async def rows(self, model, *where) -> list:
        await self.db.commit()
        where = where or (model.mdm_connection_id == self.connection.id,)
        return list(
            await self.db.scalars(select(model).where(*where).order_by(model.id).execution_options(populate_existing=True))
        )

    async def device(self, serial: str = "TESTSERIAL1") -> s.Device:
        (row,) = [row for row in await self.rows(s.Device) if row.serial_number == serial]
        return row

    async def apps(self, serial: str = "TESTSERIAL1") -> dict[str, list[str]]:
        device = await self.device(serial)
        found: dict[str, list[str]] = {}
        for app in await self.rows(s.InstalledApp, s.InstalledApp.device_id == device.id):
            found.setdefault(app.name, []).append(app.version)
        return found

    async def said(self, run: s.Run) -> list[str]:
        lines = await self.db.scalars(select(s.RunLogLine).where(s.RunLogLine.run_id == run.id).order_by(s.RunLogLine.id))
        return [line.message for line in lines]

    async def sent(self) -> list[dict]:
        events = await self.rows(s.EventOutbox, s.EventOutbox.id > self.watermark)
        return [hec for event in events for hec in hec_events(event.payload)]

    async def collection(self) -> s.Collection:
        (row,) = await self.rows(s.Collection)
        return row


@pytest_asyncio.fixture(loop_scope="session")
async def preview(db, monkeypatch):
    from app.core import vuln
    from app.core.bootstrap import create_account
    from app.main import app

    fake = FakeAddigy()

    @asynccontextmanager
    async def http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: fake.handler(request))) as client:
            yield client

    monkeypatch.setattr(AddigyClient, "http", http)
    monkeypatch.setattr(client_module, "_SECONDS_BETWEEN_REQUESTS", 0)
    monkeypatch.setattr(client_module, "_RETRY_BASE_SECONDS", 0)
    monkeypatch.setattr(settings, "addigy_preview", True)
    monkeypatch.setattr(settings, "vuln_tenant_selection", False)
    monkeypatch.setattr(vuln, "_INSTALLED", None)

    async def no_lookup(url: str) -> None:
        return None

    monkeypatch.setattr("app.api.connections._refuse_blocked_destination", no_lookup)
    monkeypatch.setattr("app.api.connections.refuse_blocked_resolution", no_lookup)

    async def purge() -> None:
        mine = select(s.MdmConnection.id).where(s.MdmConnection.name.like(f"{NAME}%"))
        devices = select(s.Device.id).where(s.Device.mdm_connection_id.in_(mine))
        await db.execute(delete(s.InstalledApp).where(s.InstalledApp.device_id.in_(devices)))
        await db.execute(delete(s.DeviceExtensionAttribute).where(s.DeviceExtensionAttribute.device_id.in_(devices)))
        await db.execute(delete(s.Device).where(s.Device.mdm_connection_id.in_(mine)))
        await db.execute(delete(s.MdmSyncState).where(s.MdmSyncState.mdm_connection_id.in_(mine)))
        await db.execute(delete(s.MdmConnection).where(s.MdmConnection.name.like(f"{NAME}%")))
        await db.execute(delete(s.AppCatalogEntry))
        await db.execute(delete(s.ChangePolicy))
        await db.execute(delete(s.LoginAttempt).where(s.LoginAttempt.identifier == ADMIN[0]))
        await db.commit()

    await purge()
    if (await db.execute(select(s.Account).where(s.Account.email == ADMIN[0]))).first() is None:
        await create_account(db, email=ADMIN[0], display_name="addigy preview admin", password=ADMIN[1], roles=("admin",))
        await db.commit()
    watermark = (await db.execute(select(func.coalesce(func.max(s.EventOutbox.id), 0)))).scalar_one()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://build.example.com") as client:
        signed_in = await client.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
        assert signed_in.status_code == 200, signed_in.text
        client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
        try:
            created = await client.post("/api/mdm/connections", json=_new())
            assert created.status_code == 201, created.text
            connection = await db.get(s.MdmConnection, created.json()["id"])
            yield Preview(db, fake, connection, client, watermark)
        finally:
            await db.rollback()
            await purge()


def _new(**changes) -> dict:
    credentials = {"organizationId": ORGANIZATION, "apiToken": TOKEN}
    return {"name": NAME, "provider": "addigy", "baseUrl": HOST, "credentials": credentials} | changes


# --- what a sweep records


async def test_a_first_sweep_records_the_mac_its_apps_and_its_policy(preview) -> None:
    run = await preview.sweep()
    assert (run.status, run.device_count, run.devices_failed, run.group_count) == ("succeeded", 1, 0, 1), run.error
    device = await preview.device()
    assert (device.mdm_provider, device.hostname, device.managed) == ("addigy", "Test Mac 1", True)
    assert (await preview.apps())["Wireshark.app"] == ["4.2.0"]

    groups = (await preview.client.get("/api/groups")).json()["items"]
    (policy,) = [group for group in groups if group["mdmConnectionId"] == preview.connection.id]
    assert (policy["name"], policy["smartGroup"], policy["members"], policy["unknown"]) == ("Test Macs", False, 1, 0)
    detail = (await preview.client.get(f"/api/groups/{preview.connection.id}/{policy['id']}")).json()
    assert (detail["members"], detail["catalogStatus"], detail["jamfUrl"]) == (1, "observed", None)

    page = (await preview.client.get(f"/api/devices/{device.id}")).json()
    assert (page["mdmProvider"], page["jamfUrl"]) == ("addigy", None)
    sections = (await preview.client.get(f"/api/devices/{device.id}/observation")).json()["sections"]
    states = {section["name"]: section["state"] for section in sections}
    assert states["security"] == "present" and states["user_and_location"] == states["purchasing"] == "outside_aperture"


async def test_an_identical_sweep_changes_nothing(preview) -> None:
    preview.fake.add_mac(2)
    preview.fake.add_custom_fact("custom-1", "Seats", 4, return_type="number")
    first = await preview.sweep()
    held = [len(await preview.rows(model)) for model in (s.ObservationSpan, s.DeviceChange)]
    before = await preview.apps()
    for mac in preview.fake.devices:
        mac["agent_audit_date"] = "2026-12-25T01:00:00.000Z"  # they reported again, with nothing new to say
    second = await preview.sweep()
    assert first.observations["new"] == 2 and second.observations["unchanged"] == 2, (first.observations, second.observations)
    assert [len(await preview.rows(model)) for model in (s.ObservationSpan, s.DeviceChange)] == held
    assert await preview.apps() == before
    assert (await preview.device()).last_inventory_at == datetime(2026, 12, 25, 1, tzinfo=UTC)


async def test_one_updated_app_is_one_change_and_goes_out_as_addigys(preview) -> None:
    await preview.sweep()
    before = len(await preview.sent())
    rows = preview.fake.apps[preview.fake.devices[0]["agentid"]]
    wireshark = next(row for row in rows if row["identifier"] == "org.wireshark.Wireshark")
    wireshark["short_version"] = wireshark["version"] = "5.0.1"
    preview.fake.devices[0]["agent_audit_date"] = "2026-12-25T02:00:00.000Z"
    run = await preview.sweep()
    assert run.observations["changed"] == 1
    assert (await preview.apps())["Wireshark.app"] == ["5.0.1"]
    changes = await preview.rows(s.DeviceChange)
    assert {(row.section, row.entry_identity["bundleId"]) for row in changes} == {("applications", "org.wireshark.Wireshark")}

    sent = (await preview.sent())[before:]
    device = [event for event in sent if "deviceMeta" in event["event"]]
    agent = preview.fake.devices[0]["agentid"]
    assert device and all(event["event"]["deviceMeta"]["addigyAgentID"] == agent for event in device)
    assert "jamfProID" not in json.dumps(sent) and all("vendor" not in event for event in sent)
    names = {event.get("sourcetype") for event in sent}
    assert {"loon:addigy:mac:app", "loon:addigy:mac:general", "loon:addigy:mac:app:change"} <= names
    assert not [name for name in names if name and ":jamf:" in name]


async def test_a_mac_that_leaves_and_a_policy_that_is_renamed(preview) -> None:
    preview.fake.add_mac(2)
    await preview.sweep()
    before = len(await preview.sent())
    preview.fake.devices.pop()
    preview.fake.policies[0]["name"] = "Renamed Macs"
    run = await preview.sweep()
    assert run.status == "succeeded"
    (gone,) = [row for row in await preview.rows(s.SubjectDeparture) if row.subject_kind == "computer"]
    assert gone.subject_id.startswith("aaaaaaaa-0002")
    census = next(line for line in await preview.said(run) if line.startswith("device census:"))
    assert "1 observed, 1 departed" in census and "matched by Addigy id" in census and "Jamf" not in census

    sent = (await preview.sent())[before:]
    (departed,) = [event["event"] for event in sent if event["event"]["event"] == "subject.departure"]
    assert departed["deviceMeta"]["addigyAgentID"] == gone.subject_id
    # A policy is not an agent, so its event carries its name and no ID until a key for one is ruled.
    (renamed,) = [event for event in sent if event["event"].get("subjectKind") == "computer_group"]
    assert renamed["sourcetype"] == "loon:addigy:mac:computerGroup:change"
    assert renamed["event"]["subjectLabel"] == "Renamed Macs" and "addigyAgentID" not in renamed["event"]["deviceMeta"]

    preview.fake.add_mac(2)
    before = len(await preview.sent())
    await preview.sweep()
    (back,) = [e["event"] for e in (await preview.sent())[before:] if e["event"]["event"] == "subject.returned"]
    assert (back["matchedBy"], back["deviceMeta"]["addigyAgentID"]) == ("addigyAgentID", gone.subject_id)


async def test_devices_that_are_not_macs_are_counted_and_not_recorded(preview) -> None:
    preview.fake.add_mac(2, hardware_model="iPhone17,1")
    preview.fake.add_mac(3, hardware_model=None)
    run = await preview.sweep()
    assert [row.serial_number for row in await preview.rows(s.Device)] == ["TESTSERIAL1"]
    assert run.status == "succeeded" and run.device_count == 1
    said = await preview.said(run)
    assert any(line.startswith("1 device not recorded: Addigy does not know the model yet") for line in said)


# --- what goes wrong, and what is kept


@pytest.mark.parametrize("answer", ["refused", "empty", "failed"])
async def test_an_app_list_that_did_not_come_keeps_the_last_one(preview, answer) -> None:
    preview.fake.add_mac(2)
    await preview.sweep()
    before, good = await preview.apps(), (await preview.collection()).last_success_at
    changes = len(await preview.rows(s.DeviceChange))
    if answer == "empty":
        preview.fake.apps = {}
    else:
        preview.fake.answers = [("/installed-apps/", 403 if answer == "refused" else 500, True)]
    preview.fake.requests.clear()
    preview.fake.set_fact("os_version", "27.3")
    for mac in preview.fake.devices:
        mac["agent_audit_date"] = "2026-12-25T03:00:00.000Z"
    run = await preview.sweep()

    assert await preview.apps() == before and before
    assert (await preview.device()).os_version == "27.3", "the rest of the Mac is still recorded"
    assert [row.section for row in (await preview.rows(s.DeviceChange))[changes:]] == ["operating_system"]
    assert not [event for event in await preview.sent() if event["event"].get("removedApps")]
    said, collection = " ".join(await preview.said(run)), await preview.collection()
    if answer == "refused":
        # The issue's own sentence, on the run and on the collection; "last success" stays at the sweep that had apps.
        assert (run.status, run.error, collection.last_run_status) == ("failed", APPS_REFUSED, "failed")
        assert collection.last_success_at == good and APPS_REFUSED in said
        assert preview.fake.asked("/installed-apps/") == 1, "the token's refusal is every Mac's, so it is asked once"
    else:
        assert run.status == "succeeded" and "2 Macs" in said and "keeps the list it had" in said


@pytest.mark.parametrize(
    ("status", "said"), [(401, "refused this connection's API token (401)"), (429, "stopped asking at once")]
)
async def test_an_expired_token_and_a_throttle_stop_the_sweep_and_change_nothing(preview, status, said) -> None:
    preview.fake.add_mac(2)
    await preview.sweep()
    device, spans = await preview.device(), len(await preview.rows(s.ObservationSpan))
    seen = device.last_inventory_at
    preview.fake.answers = [("/installed-apps/", status, True)]
    preview.fake.requests.clear()
    run = await preview.sweep()
    assert run.status == "failed" and said in run.error and TOKEN not in run.error
    assert preview.fake.asked("/installed-apps/") == 1 and preview.fake.requests[-1].endswith("/installed-apps/mdm/query")
    assert len(await preview.rows(s.ObservationSpan)) == spans and (await preview.device()).last_inventory_at == seen
    assert not await preview.rows(s.SubjectDeparture)


async def test_security_a_saved_http_address_stops_the_sweep_before_the_token_leaves(preview) -> None:
    await preview.db.execute(
        update(s.MdmConnection).where(s.MdmConnection.id == preview.connection.id).values(base_url="http://addigy.example.com")
    )
    await preview.db.commit()
    run = await preview.sweep()
    assert run.status == "failed" and "nothing is sent to Addigy" in run.error and preview.fake.requests == []
    url = f"/api/mdm/connections/{preview.connection.id}"
    assert (await preview.client.get(url)).json()["credentialProblem"] == run.error, "the page says it in the same words"
    await preview.client.post(f"{url}/retire")
    assert (await preview.client.get(url)).json()["credentialProblem"] is None, "a retired connection is not run"


async def test_testing_an_http_address_is_refused_in_addigys_words_and_jamfs_in_jamfs(preview) -> None:
    async def tested(**body) -> str:
        typed = {"baseUrl": "http://mdm.example.com", "clientId": "", **body}
        answer = (await preview.client.post("/api/mdm/connections/test", json=typed)).json()
        assert answer["success"] is False and preview.fake.requests == []
        return answer["message"]

    said = await tested(provider="addigy", credentials={"organizationId": ORGANIZATION, "apiToken": "not-a-real-token"})
    assert "Addigy's API token goes out with every request" in said and "Jamf" not in said
    assert "Jamf client secret" in await tested(provider="jamf", clientId="client", clientSecret="secret")


async def test_another_organizations_token_and_rows_are_never_recorded(preview) -> None:
    stranger = preview.fake.add_mac(2)
    stranger["orgid"] = OTHER_ORGANIZATION
    run = await preview.sweep()
    assert [row.serial_number for row in await preview.rows(s.Device)] == ["TESTSERIAL1"]
    said = " ".join(await preview.said(run))
    assert "1 device of another organization, and none was recorded" in said

    preview.fake.whoami["organization_id"] = OTHER_ORGANIZATION
    preview.fake.requests.clear()
    run = await preview.sweep()
    assert run.status == "failed" and OTHER_ORGANIZATION in run.error
    assert preview.fake.requests == ["GET /api/v2/configuration/whoami"], "nothing is read with a token of another organization"


async def test_a_mac_that_moved_to_another_organization_leaves_and_is_counted_once(preview) -> None:
    moved = preview.fake.add_mac(2)
    await preview.sweep()
    moved["orgid"] = OTHER_ORGANIZATION
    preview.fake.requests.clear()
    run = await preview.sweep()
    assert run.status == "succeeded" and preview.fake.asked("/devices/") == 1, "Addigy already said where it went"
    assert any(line.startswith("Addigy listed 1 device of another organization") for line in await preview.said(run))
    (gone,) = await preview.rows(s.SubjectDeparture)
    assert gone.subject_id == moved["agentid"]


@pytest.mark.parametrize("answer", ["empty", "without any", "far shorter"])
async def test_a_custom_fact_list_that_comes_back_short_removes_nothing(preview, answer) -> None:
    """The census will not call a definition gone on an empty or collapsed list, so the values must not go either."""
    for number in range(1, 25):
        preview.fake.add_custom_fact(f"custom-{number}", f"Fact {number}", number, return_type="number")
    await preview.sweep()
    device, held = await preview.device(), s.DeviceExtensionAttribute
    changes = len(await preview.rows(s.DeviceChange))
    built_in = [row for row in preview.fake.facts if row["provider"] == "addigy"]
    custom = [row for row in preview.fake.facts if row["provider"] != "addigy"]
    preview.fake.facts = {"empty": [], "without any": built_in, "far shorter": built_in + custom[:4]}[answer]
    run = await preview.sweep()
    assert run.status == "succeeded" and "came back empty or far shorter" in " ".join(await preview.said(run))
    assert len(await preview.rows(held, held.device_id == device.id)) == 24
    assert len(await preview.rows(s.DeviceChange)) == changes


async def test_facts_that_failed_keep_their_values_and_are_not_changes(preview) -> None:
    preview.fake.set_fact("filevault_enabled", True)
    preview.fake.add_custom_fact("custom-1", "Seats", 4, return_type="number")
    await preview.sweep()
    changes = len(await preview.rows(s.DeviceChange))
    for name in ("filevault_enabled", "has_mdm", "build_version", "is_supervised", "device_name", "custom-1"):
        preview.fake.set_fact(name, None, error="exit status 1")
    run = await preview.sweep()
    device = await preview.device()
    assert (device.hostname, device.managed, device.supervised, device.os_build) == ("Test Mac 1", True, True, "26B131")
    held = await preview.rows(s.DeviceExtensionAttribute, s.DeviceExtensionAttribute.device_id == device.id)
    assert [row.values for row in held] == [["4"]] and len(await preview.rows(s.DeviceChange)) == changes
    assert any(line.startswith("6 facts failed or did not come on 1 Mac") for line in await preview.said(run))
    # Working again, the one with a new answer is the one change.
    for name, value in (("has_mdm", True), ("build_version", "26B131"), ("is_supervised", True), ("custom-1", 4)):
        preview.fake.set_fact(name, value)
    preview.fake.set_fact("device_name", "Test Mac 1")
    preview.fake.set_fact("filevault_enabled", False)
    preview.fake.devices[0]["agent_audit_date"] = "2026-12-25T05:00:00.000Z"
    await preview.sweep()
    (change,) = (await preview.rows(s.DeviceChange))[changes:]
    assert (change.section, change.old_value, change.new_value) == ("disk_encryption", {"value": True}, {"value": False})


async def test_a_mac_pushed_off_the_pages_by_a_deletion_does_not_depart(preview, monkeypatch) -> None:
    """Addigy pages by position. A Mac deleted after its page was read moves the rest up, so another Mac is on no page and
    the count still agrees: it is asked for by its ID and read, and only the deleted one is ever counted as gone."""
    monkeypatch.setattr(client_module, "_DEVICES_PER_PAGE", 2)
    for number in range(2, 6):
        preview.fake.add_mac(number)
    await preview.sweep()
    preview.fake.between_pages = [lambda: preview.fake.devices.pop(0)]
    run = await preview.sweep()
    assert (run.status, run.device_count) == ("succeeded", 5)
    assert not await preview.rows(s.SubjectDeparture)
    await preview.sweep()
    (gone,) = await preview.rows(s.SubjectDeparture)
    assert gone.subject_id.startswith("aaaaaaaa-0001")


def _list_only(fake: FakeAddigy, count: int) -> None:
    """Addigy's list names the first `count` Macs, while each of the others still answers for itself by its ID."""
    real = fake.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/devices/") or b"filters" in request.content:
            return real(request)
        everyone, fake.devices = fake.devices, sorted(fake.devices, key=lambda row: row["agentid"])[:count]
        try:
            return real(request)
        finally:
            fake.devices = everyone

    fake.handler = handler


@pytest.mark.parametrize(("listed", "said"), [(0, "the sweep returned no Macs at all"), (4, "only 4 of 12 Macs came back")])
async def test_a_list_the_census_refuses_departs_nobody_and_asks_for_nobody(preview, listed, said) -> None:
    for number in range(2, 13):
        preview.fake.add_mac(number)
    await preview.sweep()
    _list_only(preview.fake, listed)
    preview.fake.requests.clear()
    run = await preview.sweep()
    assert (run.status, run.device_count) == ("succeeded", listed)
    assert preview.fake.asked("/devices/") == 1, "a request for each Mac would change nothing the census does"
    assert not await preview.rows(s.SubjectDeparture)
    assert any(line.startswith("device census refused") and said in line for line in await preview.said(run))


async def test_a_missing_mac_whose_answer_is_no_use_stays_and_the_others_are_judged(preview) -> None:
    """One Mac that Addigy cannot answer for must not stop the sweep, or it would keep every deleted Mac listed."""
    for number in range(2, 7):
        preview.fake.add_mac(number)
    await preview.sweep()
    preview.fake.devices = [mac for mac in preview.fake.devices if mac["agentid"][9:13] not in ("0005", "0006")]
    real = preview.fake.handler

    def fifth_fails(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if b"aaaaaaaa-0005" in request.content else real(request)

    preview.fake.handler = fifth_fails
    run = await preview.sweep()
    assert run.status == "succeeded", run.error
    (gone,) = await preview.rows(s.SubjectDeparture)
    assert gone.subject_id.startswith("aaaaaaaa-0006")
    said = await preview.said(run)
    assert any("did not name 2 Macs" in line and "1 no longer in Addigy, 0 still there" in line for line in said), said
    (line,) = [line for line in said if line.startswith("Could not be checked: 1 Mac ")]
    assert "agent ID aaaaaaaa-0005" in line and "HTTP 500" in line
    census = next(line for line in said if line.startswith("device census:"))
    assert "4 observed, 1 departed" in census and "1 Mac on record that Addigy neither returned nor said are gone" in census
    preview.fake.handler = real
    await preview.sweep()
    assert len(await preview.rows(s.SubjectDeparture)) == 2, "the next sweep asks again, and Addigy answers"


@pytest.mark.parametrize("why", ["at most 2", "stopped after 3 answers in a row"])
async def test_asking_for_missing_macs_has_an_end(preview, monkeypatch, why) -> None:
    from app.mdm.addigy import sweep as sweep_module

    for number in range(2, 13):
        preview.fake.add_mac(number)
    await preview.sweep()
    preview.fake.devices = preview.fake.devices[:7]  # five left Addigy
    real = preview.fake.handler
    if why == "at most 2":
        monkeypatch.setattr(sweep_module, "_UNLISTED_ASKED_AT_MOST", 2)
        asked, departed = 2, 2
    else:
        asked, departed = 3, 0
        preview.fake.handler = lambda request: httpx.Response(500) if b"filters" in request.content else real(request)
    seen: list[bytes] = []
    answer = preview.fake.handler
    preview.fake.handler = lambda request: (seen.append(request.content), answer(request))[1]
    run = await preview.sweep()
    asked_for = [json.loads(body)["query"]["filters"][0]["value"] for body in seen if b"filters" in body]
    assert run.status == "succeeded" and len(set(asked_for)) == len(asked_for) == asked
    left = sorted(row.subject_id for row in await preview.rows(s.SubjectDeparture))
    assert left == sorted(asked_for)[:departed], "Addigy's answer departs a Mac; not having been asked for does not"
    (line,) = [line for line in await preview.said(run) if line.startswith("Not asked for:")]
    assert f"{5 - asked} Macs" in line and why in line
    # The rest are not lost: a sweep that may ask again settles them.
    preview.fake.handler = real
    monkeypatch.setattr(sweep_module, "_UNLISTED_ASKED_AT_MOST", 500)
    await preview.sweep()
    assert len(await preview.rows(s.SubjectDeparture)) == 5


async def test_macs_addigy_always_fails_on_do_not_hold_back_the_rest(preview, monkeypatch) -> None:
    """Enough Macs to end the asking fail on every sweep, and their agent IDs sort first. Asked in that order each time, the
    deleted Mac behind them would never be asked for and would stay listed for good."""
    from app.mdm.addigy import sweep as sweep_module

    for number in range(2, 14):
        preview.fake.add_mac(number)
    await preview.sweep()
    missing = sorted(mac["agentid"] for mac in preview.fake.devices)[:6]
    failing, deleted = missing[:-1], missing[-1]
    assert len(failing) > sweep_module._UNLISTED_FAILURES_IN_A_ROW
    preview.fake.devices = [mac for mac in preview.fake.devices if mac["agentid"] not in missing]
    real = preview.fake.handler

    def some_always_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if any(agent.encode() in request.content for agent in failing) else real(request)

    preview.fake.handler = some_always_fail
    monkeypatch.setattr(sweep_module, "random", random.Random(0))
    for _ in range(12):
        run = await preview.sweep()
        assert run.status == "succeeded", run.error
        if left := await preview.rows(s.SubjectDeparture):
            break
    assert [row.subject_id for row in left] == [deleted], "and not one of those Addigy never answered for"


async def test_a_throttle_while_asking_for_a_missing_mac_stops_at_once(preview) -> None:
    for number in range(2, 7):
        preview.fake.add_mac(number)
    await preview.sweep()
    preview.fake.devices = preview.fake.devices[:4]
    real, asked = preview.fake.handler, []

    def throttled(request: httpx.Request) -> httpx.Response:
        if b"filters" not in request.content:
            return real(request)
        asked.append(request)
        return httpx.Response(429)

    preview.fake.handler = throttled
    run = await preview.sweep()
    assert run.status == "failed" and "stopped asking at once" in run.error and len(asked) == 1
    assert not await preview.rows(s.SubjectDeparture)


async def test_policies_the_token_may_not_read_leave_memberships_and_depart_no_group(preview) -> None:
    await preview.sweep()
    preview.fake.answers = [("/policies/", 403, True)]
    run = await preview.sweep()
    assert run.status == "succeeded" and "permission to view policies" in " ".join(await preview.said(run))
    assert not await preview.rows(s.SubjectDeparture)
    (span,) = [row for row in await preview.rows(s.ObservationSpan) if row.subject_kind == "computer" and row.is_current]
    assert span.group_memberships_complete


async def test_custom_facts_the_token_may_not_list_are_kept_as_they_were(preview) -> None:
    preview.fake.add_custom_fact("custom-1", "Seats", 4, return_type="number")
    await preview.sweep()
    changes = len(await preview.rows(s.DeviceChange))
    preview.fake.answers = [("/facts", 403, True)]
    run = await preview.sweep()
    assert run.status == "succeeded" and "View Custom Facts" in " ".join(await preview.said(run))
    device = await preview.device()
    held = await preview.rows(s.DeviceExtensionAttribute, s.DeviceExtensionAttribute.device_id == device.id)
    assert [(row.name, row.values) for row in held] == [("Seats", ["4"])]
    assert len(await preview.rows(s.DeviceChange)) == changes and not await preview.rows(s.SubjectDeparture)


async def test_one_mac_that_cannot_be_stored_does_not_stop_the_others(preview, monkeypatch) -> None:
    from app.mdm.addigy import sweep as sweep_module

    preview.fake.add_mac(2)
    real = sweep_module.ingest_observation

    async def refuse_the_first(db, connection, observation, *args, **kwargs):
        if observation.serial_number == "TESTSERIAL1":
            raise ValueError("this Mac's record broke")
        return await real(db, connection, observation, *args, **kwargs)

    monkeypatch.setattr(sweep_module, "ingest_observation", refuse_the_first)
    run = await preview.sweep()
    assert (run.status, run.devices_processed, run.devices_failed) == ("succeeded", 1, 1), run.error
    assert [row.serial_number for row in await preview.rows(s.Device)] == ["TESTSERIAL2"]
    census = next(line for line in await preview.said(run) if line.startswith("device census:"))
    assert "1 Mac Addigy returned but this sweep failed to record" in census


# --- the switch, the schedule and the connection


async def test_turning_the_preview_off_stops_every_read_and_keeps_the_macs(preview, monkeypatch) -> None:
    from app.mdm.collections import tick_tenant

    await preview.sweep()
    monkeypatch.setattr(settings, "addigy_preview", False)
    preview.fake.requests.clear()

    now = datetime.now(UTC)
    collection = await preview.collection()
    collection.next_due_at = now - timedelta(minutes=1)
    collection.last_run_at = now - timedelta(days=2)
    await preview.db.commit()
    await tick_tenant(preview.db, now)
    collection = await preview.collection()
    assert collection.last_run_status == "skipped" and "ADDIGY_PREVIEW=true" in collection.last_run_summary["reason"]
    assert collection.next_due_at > now

    client, target = preview.client, f"/api/mdm/connections/{preview.connection.id}"
    for answer in (await client.post(f"{target}/sync"), await client.post(f"/api/mdm/collections/{collection.id}/run")):
        assert (answer.status_code, answer.json()["detail"]) == (409, PREVIEW_OFF)
    tested = await client.post(
        "/api/mdm/connections/test",
        json={"connectionId": preview.connection.id, "provider": "addigy", "baseUrl": HOST, "clientId": ""},
    )
    assert (tested.json()["success"], tested.json()["message"]) == (False, PREVIEW_OFF)
    assert (await client.post("/api/mdm/connections", json=_new(name=f"{NAME} 2"))).json()["detail"] == PREVIEW_OFF
    assert [row["provider"] for row in (await client.get("/api/mdm/providers")).json()] == ["jamf"]
    assert preview.fake.requests == []

    assert (await client.get(target)).json()["unavailableReason"] == PREVIEW_OFF
    assert (await client.get(f"/api/devices/{(await preview.device()).id}")).status_code == 200
    assert (await client.delete(target)).status_code == 204, "and the connection can still be removed"


async def test_the_connection_shows_its_organization_and_never_its_token(preview) -> None:
    client, target = preview.client, f"/api/mdm/connections/{preview.connection.id}"
    shown = (await client.get(target)).json()
    assert (shown["organizationId"], shown["unavailableReason"], shown["credentialProblem"]) == (ORGANIZATION, None, None)
    assert TOKEN not in json.dumps(shown) and shown["credentialsFingerprint"]

    stored = {"connectionId": preview.connection.id, "provider": "addigy", "baseUrl": HOST, "clientId": ""}
    answer = (await client.post("/api/mdm/connections/test", json=stored)).json()
    assert (answer["success"], answer["organizationId"]) == (True, ORGANIZATION), answer
    moved = (await client.post("/api/mdm/connections/test", json=stored | {"baseUrl": "https://elsewhere.example.com"})).json()
    assert not moved["success"] and "API token" in moved["message"], "the stored token goes to the stored address only"
    empty = (await client.post("/api/mdm/connections/test", json={"provider": "addigy", "baseUrl": HOST, "clientId": ""})).json()
    assert empty["message"] == "Enter an API token to test."


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"credentials": {"organizationId": OTHER_ORGANIZATION}}, "Add a new connection to read"),
        ({"provider": "jamf"}, "MDM cannot be changed"),
        ({"capabilityWebhooks": True}, "webhooks requires"),
        ({"baseUrl": "https://elsewhere.example.com"}, "apiToken"),
    ],
)
async def test_a_connection_stays_one_organizations(preview, change, said) -> None:
    answer = await preview.client.patch(f"/api/mdm/connections/{preview.connection.id}", json=change)
    assert answer.status_code == 422 and said in str(answer.json()["detail"])


async def test_a_new_token_for_the_same_organization_is_saved(preview) -> None:
    change = {"credentials": {"organizationId": ORGANIZATION, "apiToken": "another-token"}}
    before = (await preview.client.get(f"/api/mdm/connections/{preview.connection.id}")).json()["credentialsFingerprint"]
    answer = await preview.client.patch(f"/api/mdm/connections/{preview.connection.id}", json=change)
    assert answer.status_code == 200 and answer.json()["credentialsFingerprint"] != before


async def test_the_one_collection_can_be_rescheduled_and_nothing_else(preview) -> None:
    collection = await preview.collection()
    assert (collection.kind, collection.frequency) == ("device_sweep", "daily")
    target = f"/api/mdm/collections/{collection.id}"
    moved = await preview.client.patch(target, json={"atHour": 4})
    assert (moved.status_code, moved.json()["atHour"]) == (200, 4)
    refused = (
        {"selector": 'general.name=="x"'},
        {"quarantinedExtensionAttributes": ["1"]},
        {"sections": ["general"]},
        {"pageSize": 200},
    )
    for change in refused:
        assert (await preview.client.patch(target, json=change)).status_code == 422, change
    same = {"sections": moved.json()["sections"], "selector": None, "pageSize": None}
    assert (await preview.client.patch(target, json=same)).status_code == 200, "what it reads anyway is not a choice"
    catalog = {"name": "Groups", "kind": "catalog", "frequency": "hourly", "atMinute": 5, "timezone": "UTC"}
    refused = await preview.client.post(f"/api/mdm/connections/{preview.connection.id}/collections", json=catalog)
    assert refused.status_code == 422 and "Addigy" in refused.json()["detail"]


async def test_a_retired_connection_reconnects_only_as_the_organization_it_was(preview) -> None:
    """Its history is that organization's. Another customer's token would record their Macs into it."""
    await preview.sweep()
    url = f"/api/mdm/connections/{preview.connection.id}"
    retired = (await preview.client.post(f"{url}/retire")).raise_for_status().json()
    assert (retired["credentialFieldsSet"], retired["organizationId"]) == (["organizationId"], ORGANIZATION)
    held = await preview.db.scalar(
        select(s.MdmConnection.credentials_encrypted).where(s.MdmConnection.id == preview.connection.id)
    )
    assert json.loads(held) == {"organization_id": ORGANIZATION}, "the token is gone"
    assert (await preview.client.get("/api/devices", params={"mdmConnectionId": preview.connection.id})).json()["total"] == 0
    asked = len(preview.fake.requests)
    assert "This connection was retired" in (await preview.client.post(f"{url}/sync")).json()["detail"]
    other = {"credentials": {"organizationId": OTHER_ORGANIZATION, "apiToken": TOKEN}}
    refused = await preview.client.patch(url, json=other)
    assert refused.status_code == 422 and "Add a new connection" in refused.json()["detail"]
    assert len(preview.fake.requests) == asked
    back = (await preview.client.patch(url, json={"credentials": {"apiToken": TOKEN}})).raise_for_status().json()
    assert back["retiredAt"] is None and back["isActive"]
    run = await preview.sweep()
    assert run.status == "succeeded" and not await preview.rows(s.DeviceChange) and not await preview.rows(s.SubjectDeparture)


async def test_what_only_jamf_can_do_says_so(preview) -> None:
    await preview.sweep()
    preview.fake.requests.clear()
    device = await preview.device()
    refresh = await preview.client.post(f"/api/devices/{device.id}/refresh")
    assert refresh.status_code == 409 and "Addigy" in refresh.json()["detail"]
    report = await preview.client.get("/api/evidence/report", params={"connectionID": preview.connection.id})
    assert report.status_code == 409 and "Jamf Pro connections only" in report.json()["detail"]
    webhook = await preview.client.post(f"/webhooks/jamf/{preview.connection.id}", json={}, headers={"X-API-Key": "x"})
    assert webhook.status_code == 401
    assert preview.fake.requests == []

    # Read surfaces count the Mac; a plan carried out in Jamf Pro does not.
    async def counted(scope: DeviceScope, **kwargs) -> int:
        return await preview.db.scalar(select(func.count()).select_from(scoped_devices(scope, **kwargs)))

    here = DeviceScope(connection_id=preview.connection.id)
    assert (await counted(here), await counted(here, jamf_only=True)) == (1, 0)
    assert await counted(DeviceScope(connection_id=preview.connection.id, mode="smart_group")) == 0

    # So a plan is not offered for an app that only an Addigy Mac has, nor counts that Mac's builds among a Jamf plan's.
    (wireshark,) = await preview.rows(s.InstalledApp, s.InstalledApp.bundle_id == "org.wireshark.Wireshark")
    for jamf_only, rows in ((False, 1), (True, 0)):
        listed = application_rows(here, ApplicationScope(), None, app_hashes=[wireshark.app_hash], jamf_only=jamf_only)
        assert len((await preview.db.execute(listed)).all()) == rows
    request = {"appHashes": [wireshark.app_hash], "scope": {"connectionId": preview.connection.id}}
    refused = await preview.client.post("/api/application-patch-plans", json=request)
    assert refused.status_code == 409 and "not installed on a Jamf Mac" in refused.json()["detail"]


async def test_explain_says_which_mdm_a_value_came_from(preview) -> None:
    await preview.sweep()
    device, asked = await preview.device(), SimpleNamespace(sources={"inventory"}, provider=None)
    facts = await attribute_facts(preview.db, device.id, "field:security.sipStatus", asked, None)
    assert [fact.value for fact in facts if fact.kind == "origin"] == ["Addigy inventory"]


async def test_an_export_names_the_mac_without_calling_its_id_jamfs(preview) -> None:
    await preview.sweep()
    lines = (await preview.client.get("/api/devices/export.csv", params={"q": "TESTSERIAL1"})).text.splitlines()
    header, row = lines[0].split(","), lines[1].split(",")
    values = dict(zip(header, row, strict=True))
    assert (values["UDID"], values["Jamf ID"], values["Connection"]) == (fixture("device")["facts"]["udid"]["value"], "", NAME)


async def test_addigy_rehearsal(db, library, connection, click, preview, tmp_path):  # noqa: F811
    """Replay the seven stops in docs/addigy-rehearsal.md, including a Jamf Mac with the same exposed build."""
    fake, client = preview.fake, preview.client
    await rehearsal.load_findings(db)
    jamf = await _device(db, connection, "DEMOJAMF01", [("Harbor Capture.app", "org.example.harbor.capture", "4.7.0")])
    await _judge(db, jamf)
    rehearsal.observe(fake, 0)
    cid = preview.connection.id
    label = f"{NAME} (synthetic)"
    (await client.patch(f"/api/mdm/connections/{cid}", json={"name": label})).raise_for_status()
    scope = {"deviceScope": json.dumps({"connectionId": cid})}

    async def read(path, **params):
        return (await client.get(f"/api/{path}", params=params)).raise_for_status().json()

    saved = {"connectionId": cid, "provider": "addigy", "baseUrl": HOST, "clientId": ""}
    test = (await client.post("/api/mdm/connections/test", json=saved)).raise_for_status().json()
    assert test["success"] and test["organizationId"] == ORGANIZATION
    baseline = await preview.sweep()
    assert baseline.status == "succeeded" and baseline.observations["new"] == 3, baseline.error
    devices = (await read("devices", **scope))["items"]
    assert {d["hostname"] for d in devices} == {"Studio-Air", "Edit-Pro", "Lobby-Mini"}
    assert all(d["mdmProvider"] == "addigy" and d["managed"] for d in devices)
    air = next(d for d in devices if d["hostname"] == "Studio-Air")
    group = next(g for g in (await read("groups"))["items"] if g["mdmConnectionId"] == cid)
    assert (group["name"], group["members"]) == ("Studio Macs", 3)
    detail = await read(f"devices/{air['id']}")
    assert any(ea["name"] == "Rollout ring" and ea["values"] == ["Pilot"] for ea in detail["extensionAttributes"])
    rehearsal.observe(fake, 1)
    repeated = await preview.sweep()
    assert repeated.observations["unchanged"] == 3 and not await preview.rows(s.DeviceChange)
    assert {d["id"] for d in devices} == {d["id"] for d in (await read("devices", **scope))["items"]}

    rehearsal.observe(fake, 2)
    changed = await preview.sweep()
    assert changed.observations["changed"] == 1 and changed.observations["unchanged"] == 2
    changes = await read("changes", connectionId=cid)
    assert changes["devicesTotal"] == 1 and {row["subjectId"] for row in changes["items"]} == {air["externalId"]}
    (app,) = [row for row in changes["items"] if row["section"] == "applications"]
    assert app["entryIdentity"]["bundleId"] == "org.example.harbor.capture"
    assert app["entryIdentity"]["name"] == "Harbor Capture.app"
    assert (app["oldValue"]["version"], app["newValue"]["version"]) == ("4.8.0", "4.7.0")
    (os_change,) = [row for row in changes["items"] if row["section"] == "operating_system" and row["field"] == "version"]
    history = f"devices/{air['id']}/history"
    latest = (await read(history))["items"][0]
    point = await read(history + "/point", point=latest["id"])
    assert {"operating_system", "applications"} <= set(point["recordedSections"])
    values = {v["key"]: v for v in point["values"]}
    version = values["operating_system.version"]
    assert (version["before"]["value"], version["value"]) == ("27.2 (26B120)", "27.2.1 (26B131)")

    exposure = values["findings.total"]
    assert (exposure["before"]["value"], exposure["value"]) == (1, 2)

    # Only the provider responds with a canned answer. The route must build its evidence from this Mac's change.
    _, provider = click
    summary = rehearsal.SCENARIO["mockSummary"]
    provider.body = _reply(json.dumps({"summary": summary, "inference": None}))
    payload = {"kind": "change", "subject": {"changeId": os_change["id"]}}
    answer = (await client.post("/api/explain", json=payload)).raise_for_status().json()
    assert answer["summary"] == summary and answer["reason"] is None, answer
    (request,) = provider.requests
    model_facts = json.loads(json.loads(request.content)["messages"][-1]["content"])["facts"]
    assert {"old": "27.2"} in model_facts and {"new": "27.2.1"} in model_facts
    assert any("related" in fact and "application" in fact["related"].lower() for fact in model_facts), model_facts
    private = (air["hostname"], air["serialNumber"], air["externalId"], TOKEN, "Harbor Capture")
    assert all(marker not in request.content.decode() for marker in private)

    ranked = await read("applications", **scope, hasFindings=True, order="exposure")
    capture, notes = ranked["items"]
    assert [capture["name"], notes["name"]] == ["Harbor Capture.app", "Dock Notes.app"]
    assert capture["vulnerabilities"]["counts"]["kev"] == 2 and notes["vulnerabilities"]["counts"]["total"] == 3
    (build,) = (await read("catalog", **scope, vuln="kev"))["items"]
    assert (build["name"], build["version"], build["deviceCount"]) == ("Harbor Capture.app", "4.7.0", 2)
    assert build["vuln"]["vulnIDs"] == ["LoonVD-2026-990001"]
    filters = {"appHash": build["appHash"], "versionHash": build["versionHash"]}
    mixed = await read("devices", **filters)
    assert jamf.id in {d["id"] for d in mixed["items"]}
    affected = (await read("devices", **scope, **filters))["items"]
    assert {d["hostname"] for d in affected} == {"Studio-Air", "Edit-Pro"}
    assert all(d["vulnApps"]["onKev"] == 1 for d in affected)
    csv_file = (await client.get("/api/devices/export.csv", params=scope | filters)).raise_for_status()
    rows = list(csv.DictReader(StringIO(csv_file.text)))
    assert len(rows) == 2 and {r["Hostname"] for r in rows} == {d["hostname"] for d in affected}
    assert all(r["Connection"] == label and r["Jamf ID"] == "" and r["Apps on KEV"] == "1" for r in rows)

    # Simulate the operator remediating one Mac outside LoonInspect. The other remains in scope.
    rehearsal.observe(fake, 3)
    assert (await preview.sweep()).status == "succeeded"
    (remaining,) = (await read("devices", **scope, **filters))["items"]
    assert remaining["hostname"] == "Edit-Pro"
    assert (await preview.apps("DEMOAIR001"))["Harbor Capture.app"] == ["4.8.0"]
    assert (await read("devices", **scope, vuln="kev"))["total"] == 1
    replay = rehearsal.write_replay(
        tmp_path,
        [
            (
                "One organization, three Macs",
                test["message"],
                ("Policy", "Managed Macs", "Provider"),
                [(group["name"], group["members"], air["mdmProvider"])],
            ),
            (
                "A baseline we can repeat",
                f"{repeated.observations['unchanged']} unchanged on the second sweep. No changes recorded.",
                ("Mac", "macOS", "Apps with findings", "On KEV"),
                [(d["hostname"], d["osVersion"], d["vulnApps"]["withFindings"], d["vulnApps"]["onKev"]) for d in devices],
            ),
            (
                "An older app returned to Studio-Air",
                f"Observed {app['observedAt']}. The other two Macs stayed the same.",
                ("History", "Before", "After"),
                [
                    ("macOS", version["before"]["value"], version["value"]),
                    (app["entryIdentity"]["name"], app["oldValue"]["version"], app["newValue"]["version"]),
                    ("Open findings", exposure["before"]["value"], exposure["value"]),
                ],
            ),
            (
                "Explain the change",
                answer["summary"],
                ("Source", "Evidence", "Limit"),
                [("Explain · mock reply", "OS versions and related app change", "No cause established")],
            ),
            (
                "Which Macs are affected?",
                f"{build['name']} {build['version']} · {build['vuln']['vulnIDs'][0]} (fictional). "
                "A Jamf Mac with the same build stays outside this selection.",
                ("Mac", "Connection", "OS version"),
                [(r["Hostname"], r["Connection"], r["OS version"]) for r in rows],
            ),
            (
                "Prioritize known exploitation",
                "Harbor Capture comes first despite fewer findings. All KEV flags are simulated.",
                ("App", "Findings across installs", "On KEV"),
                [
                    (a["name"], a["vulnerabilities"]["counts"]["total"], a["vulnerabilities"]["counts"]["kev"])
                    for a in ranked["items"]
                ],
            ),
            (
                "Share the list and verify",
                "Download the original two-Mac CSV. A later sweep sees Studio-Air back on 4.8.0 "
                "after a simulated external update.",
                ("Before", "Still on 4.7.0", "Next action"),
                [(len(rows), remaining["hostname"], "Update in Addigy and sweep again")],
            ),
        ],
        csv_file.content,
    )
    slides = replay.read_text(encoding="utf-8")
    assert slides.count("<section ") == 7 and "<td>None</td>" not in slides and TOKEN not in slides
    print(f"Synthetic Addigy replay: {replay}")
