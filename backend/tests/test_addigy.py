"""Addigy's half of the connector with no database (#1228): the requests, the refusals, and what one Mac translates to."""

from __future__ import annotations

import copy
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.core.config import settings
from app.core.content_keys import app_full_key
from app.core.hec_fanout import fan_out
from app.core.outbox import hec_events
from app.core.wire import ENVELOPE, envelope, hec_event, vendor_of
from app.core.wire_vocabulary import device_id_of
from app.mdm.addigy import client as client_module
from app.mdm.addigy import contract
from app.mdm.addigy.client import AddigyClient
from app.mdm.addigy.connection import PREVIEW_OFF, check_token
from app.mdm.addigy.errors import (
    AddigyPermissionRefused,
    AddigyThrottled,
    AddigyTokenRefused,
    AddigyUnexpected,
    AddigyUnreachable,
    AddigyWrongOrganization,
)
from app.mdm.credentials import AddigyCredentials, credential_problem, field_specs, secret_fields
from app.mdm.factory import get_mdm_client, required_privileges, unavailable_reason
from app.models.schema import MdmConnection
from app.schemas.connections import MdmConnectionCreate
from app.schemas.payload import MdmProvider
from tests.addigy_fake import HOST, ORGANIZATION, OTHER_ORGANIZATION, TOKEN, FakeAddigy, fixture


@pytest.fixture
def addigy(monkeypatch: pytest.MonkeyPatch) -> FakeAddigy:
    fake = FakeAddigy()

    @asynccontextmanager
    async def http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as client:
            yield client

    monkeypatch.setattr(AddigyClient, "http", http)
    monkeypatch.setattr(client_module, "_SECONDS_BETWEEN_REQUESTS", 0)
    monkeypatch.setattr(client_module, "_RETRY_BASE_SECONDS", 0)
    return fake


def _client(organization: str = ORGANIZATION, token: str = TOKEN, base_url: str = HOST) -> AddigyClient:
    return AddigyClient(base_url=base_url, organization_id=organization, api_token=token)


async def _ask(call: str, *args, client: AddigyClient | None = None):
    client = client or _client()
    async with client.http() as http:
        return await getattr(client, call)(http, *args)


def _mac(device: dict | None = None, apps: list[dict] | None = None, **kwargs):
    device = device or fixture("device")
    policies = contract.policy_names(fixture("policies"))
    record = contract.to_record(
        device, fixture("apps") if apps is None else apps, **({"attributes": {}, "policies": policies} | kwargs)
    )
    observation, view = contract.interpret(record)
    return observation, view()


# --- requests


async def test_the_same_requests_leave_for_either_spelling_of_the_address(addigy) -> None:
    for base_url in (HOST, f"{HOST}/", f"{HOST}/api/v2", f"{HOST}/api/v2/"):
        identity = await _ask("identify", client=_client(base_url=base_url))
        assert identity.organization_id == ORGANIZATION
    assert set(addigy.requests) == {"GET /api/v2/configuration/whoami"}


async def test_every_page_of_macs_and_apps_is_read_once(addigy, monkeypatch) -> None:
    monkeypatch.setattr(client_module, "_DEVICES_PER_PAGE", 2)
    monkeypatch.setattr(client_module, "_APPS_PER_PAGE", 4)
    for number in range(2, 6):
        addigy.add_mac(number)
    client = _client()
    async with client.http() as http:
        devices = [device async for device in client.iter_devices(http, list(contract.FACTS))]
        assert addigy.asked("/devices/") == 3
        apps = await client.fetch_apps(http, addigy.devices[0]["agentid"])
    assert len(devices) == len({row["agentid"] for row in devices}) == 5
    assert len(apps) == len(fixture("apps"))
    # The order is by an ID that never changes, and only the facts that are used are asked for.
    asked = next(body for body in addigy.bodies if "desired_fact_identifiers" in body)
    assert (asked["sort_field"], asked["desired_fact_identifiers"]) == ("agentid", list(contract.FACTS))
    assert client.request_count == len(addigy.requests)


async def test_a_page_shorter_than_asked_is_not_the_last_one(addigy, monkeypatch) -> None:
    """Addigy may hold a page to fewer rows than were asked for. Judged by what was asked, the rest were never read."""
    for number in range(2, 6):
        addigy.add_mac(number)
    real = addigy.handler

    def at_most_two(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/devices/"):
            return real(request)
        body = json.loads(request.content) | {"per_page": 2}
        return real(httpx.Request(request.method, request.url, headers=request.headers, json=body))

    monkeypatch.setattr(addigy, "handler", at_most_two)
    client = _client()
    async with client.http() as http:
        devices = [device["agentid"] async for device in client.iter_devices(http, ["udid"])]
    assert len(devices) == len(set(devices)) == 5


async def test_copies_of_one_app_are_read_together_whatever_order_they_come_in(addigy, monkeypatch) -> None:
    """Two copies share the identifier the list is sorted by, and Addigy promises no order between them. Split between two
    pages, the same copy could come twice and the other never, with a total that still agrees."""
    agent = addigy.devices[0]["agentid"]
    apps = sorted(addigy.apps[agent], key=lambda row: row["identifier"])
    named = [row["identifier"] for row in apps]
    twice = next(index for index, name in enumerate(named) if named.count(name) == 2)
    monkeypatch.setattr(client_module, "_APPS_PER_PAGE", twice + 1)  # the first page ends between the two
    addigy.between_pages = [lambda: addigy.apps[agent].reverse()]
    read = await _ask("fetch_apps", agent)
    assert sorted(map(json.dumps, read)) == sorted(map(json.dumps, apps))


async def test_one_device_is_asked_for_by_its_id(addigy) -> None:
    second = addigy.add_mac(2)
    assert (await _ask("fetch_device", ["udid"], second["agentid"]))["agentid"] == second["agentid"]
    assert await _ask("fetch_device", ["udid"], "nobody") is None


@pytest.mark.parametrize("reply", ["another Mac", "a count and no Mac"])
async def test_only_no_such_device_means_a_mac_is_gone(addigy, monkeypatch, reply) -> None:
    """Had Addigy stopped reading the filter, every Mac asked about would look deleted."""
    page = {"items": addigy.devices if reply == "another Mac" else [], "metadata": {"total": 1}}
    monkeypatch.setattr(addigy, "handler", lambda request: httpx.Response(200, json=page))
    with pytest.raises(AddigyUnexpected, match="does not answer for the Mac"):
        await _ask("fetch_device", ["udid"], "nobody")


async def test_an_app_list_that_shrinks_between_pages_is_not_a_list(addigy, monkeypatch) -> None:
    """One of the first page's apps goes before the second is asked for: the rest move up, one is on neither page, and the
    second page's total agrees with the rows in hand. Read as a list, that one app would be recorded as removed."""
    monkeypatch.setattr(client_module, "_APPS_PER_PAGE", 4)
    agent = addigy.devices[0]["agentid"]
    first = min(addigy.apps[agent], key=lambda row: row["identifier"])
    addigy.between_pages = [lambda: addigy.apps[agent].remove(first)]
    assert await _ask("fetch_apps", agent) is None
    assert len(await _ask("fetch_apps", agent)) == len(addigy.apps[agent])


async def test_an_app_list_of_another_mac_is_not_a_list(addigy) -> None:
    agent = addigy.devices[0]["agentid"]
    addigy.apps[agent][0]["agent_id"] = "aaaaaaaa-9999-4000-8000-000000000001"
    assert await _ask("fetch_apps", agent) is None


@pytest.mark.parametrize(
    ("status", "error", "said"),
    [
        (401, AddigyTokenRefused, "API token (401)"),
        (403, AddigyPermissionRefused, "permission to view policies"),
        (429, AddigyThrottled, "stopped asking at once"),
        (307, AddigyUnexpected, "HTTP 307"),
        (500, AddigyUnexpected, "HTTP 500"),
    ],
)
async def test_a_refusal_is_said_once_and_never_repeats_addigys_words(addigy, status, error, said) -> None:
    addigy.answers = [("/policies/", status, True)]
    with pytest.raises(error) as raised:
        await _ask("fetch_policies")
    assert said in str(raised.value)
    assert "must not be repeated" not in str(raised.value) and TOKEN not in str(raised.value)
    assert len(addigy.requests) == 1, "a refusal and a throttle are not asked twice"


async def test_a_gateway_failure_is_tried_again_and_then_said(addigy) -> None:
    addigy.answers = [("/policies/", 502, False), ("/policies/", 503, False)]
    assert len(await _ask("fetch_policies")) == 1
    addigy.answers = [("/policies/", 502, True)]
    with pytest.raises(AddigyUnexpected, match="HTTP 502"):
        await _ask("fetch_policies")


async def test_no_answer_names_the_failure_and_not_the_request(addigy, monkeypatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"could not send {request.headers['x-api-key']}")

    monkeypatch.setattr(addigy, "handler", refuse)
    with pytest.raises(AddigyUnreachable) as raised:
        await _ask("identify")
    assert "ConnectError" in str(raised.value) and TOKEN not in str(raised.value)


@pytest.mark.parametrize(
    "reply",
    [
        [],
        {"items": []},
        {"items": {}, "metadata": {"total": 1}},
        {"items": None, "metadata": {"total": 3}},
        {"items": [{"identifier": "a"}], "metadata": {}},
    ],
)
async def test_an_answer_of_another_shape_is_not_an_empty_fleet(addigy, monkeypatch, reply) -> None:
    monkeypatch.setattr(addigy, "handler", lambda request: httpx.Response(200, json=reply))
    with pytest.raises(AddigyUnexpected):
        await _ask("fetch_apps", "any")


async def test_addigys_own_empty_answer_is_nothing_rather_than_a_fault(addigy) -> None:
    """As Addigy answered on 2026-12-24 for a Mac whose apps MDM had not reported: the list, and no total."""
    addigy.apps = {}
    assert await _ask("fetch_apps", "any") == []


async def test_requests_are_spaced(addigy, monkeypatch) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(client_module, "_SECONDS_BETWEEN_REQUESTS", 0.1)
    monkeypatch.setattr(client_module.asyncio, "sleep", sleep)
    client = _client()
    async with client.http() as http:
        for _ in range(3):
            await client.identify(http)
    assert len(waits) == 2 and all(0 < wait <= 0.1 for wait in waits)


# --- one organization


async def test_a_token_of_another_organization_reads_nothing(addigy) -> None:
    with pytest.raises(AddigyWrongOrganization) as raised:
        await _ask("require_own_organization", client=_client(organization=OTHER_ORGANIZATION))
    assert ORGANIZATION in str(raised.value) and OTHER_ORGANIZATION in str(raised.value)
    assert addigy.requests == ["GET /api/v2/configuration/whoami"]


async def test_rows_of_another_organization_are_told_apart(addigy) -> None:
    addigy.policies.append(addigy.policies[0] | {"policyId": "another", "orgid": OTHER_ORGANIZATION})
    assert [row["policyId"] for row in await _ask("fetch_policies")] == [addigy.policies[0]["policyId"]]
    assert not _client().owns({"orgid": OTHER_ORGANIZATION}) and not _client().owns({})


async def test_the_connection_test_names_the_organization(addigy) -> None:
    async def check(organization: str | None, token: str = TOKEN):
        return await check_token(base_url=HOST, organization_id=organization, api_token=token, user_agent_override=None)

    for given in (ORGANIZATION, None):
        answer = await check(given)
        assert answer.success and answer.organization_id == ORGANIZATION and ORGANIZATION in answer.message
    wrong = await check(OTHER_ORGANIZATION)
    assert (wrong.success, wrong.reason, wrong.organization_id) == (False, "wrong_organization", ORGANIZATION)
    addigy.requests.clear()
    for organization, token in ((ORGANIZATION, "two words"), (ORGANIZATION, "é" * 32), ("a/b", TOKEN)):
        unusable = await check(organization, token)
        assert (unusable.success, unusable.reason) == (False, "unusable") and token not in unusable.message
    assert addigy.requests == []
    assert (await check(f" {ORGANIZATION}\n", f"{TOKEN}\n")).success
    refused = await check(ORGANIZATION, "expired")
    assert (refused.success, refused.reason) == (False, "rejected") and "expired" in refused.message


# --- the preview's switch, and what is Jamf's alone


def test_the_preview_is_off_until_it_is_turned_on(monkeypatch) -> None:
    assert type(settings).model_fields["addigy_preview"].default is False
    monkeypatch.setattr(settings, "addigy_preview", False)
    assert unavailable_reason("addigy") == PREVIEW_OFF and "ADDIGY_PREVIEW=true" in PREVIEW_OFF
    assert unavailable_reason("jamf") is None
    monkeypatch.setattr(settings, "addigy_preview", True)
    assert unavailable_reason("addigy") is None


def test_an_addigy_connection_is_never_handed_jamfs_client() -> None:
    with pytest.raises(ValueError, match="not a Jamf Pro connection"):
        get_mdm_client(MdmConnection(id=7, name="a", provider="addigy", base_url=HOST))


@pytest.mark.parametrize(
    "extra", [{"capabilityWebhooks": True}, {"capabilityJamfPro": True}, {"patchManagementProvider": "jamf"}]
)
def test_an_addigy_connection_refuses_what_only_jamf_has(extra) -> None:
    with pytest.raises(ValueError, match="Jamf"):
        MdmConnectionCreate.model_validate({"name": "a", "provider": "addigy", "baseUrl": HOST} | extra)


def test_the_credential_is_an_organization_and_a_token() -> None:
    assert [(spec["key"], spec["secret"]) for spec in field_specs(AddigyCredentials)] == [
        ("organizationId", False),
        ("apiToken", True),
    ]
    assert secret_fields(MdmProvider.addigy) == {"api_token"}
    kept = AddigyCredentials.model_validate({"organizationId": f" {ORGANIZATION}\n", "apiToken": f"{TOKEN}\n"})
    assert (kept.organization_id, kept.api_token) == (ORGANIZATION, TOKEN)
    assert required_privileges(MdmProvider.addigy) == ["View Devices", "View Custom Facts"]


@pytest.mark.parametrize("token", ["two words", "line\nbreak", ""])
def test_a_token_that_could_not_be_sent_is_refused_without_quoting_it(token) -> None:
    said = credential_problem(MdmProvider.addigy, "East", json.dumps({"organization_id": ORGANIZATION, "api_token": token}))
    assert said and "Addigy API token" in said and "apiToken" in said
    assert not token or token not in said


# --- one Mac


def test_a_real_mac_fills_the_contract() -> None:
    observation, device = _mac()
    assert tuple(observation.sections) == contract.SECTIONS
    assert (device.mdm_provider, device.external_id) == (MdmProvider.addigy, observation.subject_id)
    assert (device.hostname, device.serial_number, device.os_version, device.os_build) == (
        "Test Mac 1",
        "TESTSERIAL1",
        "27.2.1",
        "26B131",
    )
    assert (device.managed, device.supervised, device.cpu_arch, device.model_identifier) == (True, True, "arm64", "VirtualMac2,1")
    assert device.last_inventory_at == observation.observed_at is not None
    assert observation.sections["security"].body == {
        "activationLockEnabled": False,
        "bootstrapTokenAllowed": False,
        "externalBootLevel": "ALLOW_BOOTING_FROM_EXTERNAL_MEDIA",
        "firewallEnabled": False,
        "gatekeeperStatus": "APP_STORE_AND_IDENTIFIED_DEVELOPERS",
        "recoveryLockEnabled": False,
        "remoteDesktopEnabled": False,
        "secureBootLevel": "FULL_SECURITY",
        "sipStatus": "ENABLED",
    }
    # The narrow claim the evidence rule asks for is not Addigy's, so it is not made (docs/addigy-preview.md).
    assert observation.sections["disk_encryption"].body == {"fileVault2Enabled": False}
    (group,) = observation.sections["group_memberships"].entries
    assert (group.label, group.body["smartGroup"]) == ("Test Macs", False) and observation.group_memberships_complete


def test_an_app_is_named_as_its_bundle_is_so_the_vulnerability_data_knows_it() -> None:
    _, device = _mac()
    wireshark = next(app for app in device.apps if app.bundle_id == "org.wireshark.Wireshark")
    assert (wireshark.name, wireshark.version) == ("Wireshark.app", "4.2.0")
    assert app_full_key(wireshark.name, wireshark.bundle_id, wireshark.version, None) != app_full_key(
        "Wireshark", wireshark.bundle_id, wireshark.version, None
    )
    named = _mac(apps=[{"name": "Editor.app", "identifier": "io.example.editor", "short_version": "", "version": "9"}])[1].apps
    assert [(app.name, app.version) for app in named] == [("Editor.app", "9")]
    assert all(app.bundle_id for app in device.apps) and len(device.apps) == len(fixture("apps")) - 1


def test_the_same_reply_is_the_same_observation_whatever_order_it_comes_in() -> None:
    device = fixture("device")
    first, _ = _mac(device)
    device["facts"] = dict(reversed(device["facts"].items()))
    device["agent_audit_date"] = "2026-12-24T23:59:59.000Z"
    device["facts"]["last_online"]["value"] = "2026-12-24T23:59:59.000Z"
    second, _ = _mac(device, list(reversed(fixture("apps"))))
    assert first.section_digests == second.section_digests and first.observed_at != second.observed_at


@pytest.mark.parametrize("no_value", ["n/a", "N/A", "", "NULL", None])
def test_a_fact_that_answers_with_no_value_is_no_value(no_value) -> None:
    device = fixture("device")
    device["facts"]["processor_type"]["value"] = no_value
    assert "processorType" not in _mac(device)[0].sections["hardware"].body


FAILED = {"value": True, "type": "boolean", "error_msg": "exit status 117"}


def test_a_failed_fact_is_not_read_even_when_it_carries_a_value() -> None:
    device = fixture("device")
    device["facts"]["firewall_enabled"] = FAILED
    assert "firewallEnabled" not in _mac(device)[0].sections["security"].body


@pytest.mark.parametrize("name", sorted({fact for _, _, fact, _ in contract.FIELDS}))
def test_every_fact_that_fails_or_goes_missing_keeps_what_is_on_record(name) -> None:
    """For each of them: the same Mac, one fact failed or gone from the reply, and nothing moves. Answered "n/a" instead, it
    has no value, which is a statement about the Mac and does move."""
    before, _ = _mac()
    held = contract.Held({each: before.sections[each].body for each in contract.SCALAR_SECTIONS}, {})
    for answer in (FAILED, None):
        device = fixture("device")
        device["facts"].pop(name) if answer is None else device["facts"].update({name: answer})
        after, view = _mac(device, held=held)
        assert after.section_digests == before.section_digests, (name, answer)
        assert view.hostname and view.serial_number and contract.failed_facts(device, ()) >= 1
    device = fixture("device")
    device["facts"][name]["value"] = "n/a"
    assert _mac(device, held=held)[0].section_digests != before.section_digests


@pytest.mark.parametrize(
    ("fact", "section"),
    [
        ("device_name", "general"),
        ("serial_number", "hardware"),
        ("os_version", "operating_system"),
        ("policy_ids", "group_memberships"),
        ("installed_profiles", "configuration_profiles"),
    ],
)
def test_a_section_addigy_could_not_answer_is_left_out_not_emptied(fact, section) -> None:
    device = fixture("device")
    device["facts"][fact] = {"value": None, "type": "", "error_msg": "exit status 1"}
    observation, view = _mac(device)
    assert section not in observation.sections and not view.observed(section)
    assert len(observation.sections) == len(contract.SECTIONS) - 1


def test_apps_that_could_not_be_read_are_none_and_never_empty() -> None:
    record = contract.to_record(fixture("device"), None, attributes={}, policies={})
    observation, view = contract.interpret(record)
    assert "applications" not in observation.sections and view().apps is None


def test_only_the_organizations_own_facts_are_attributes_and_no_script_is_kept() -> None:
    fake = FakeAddigy()
    fake.add_custom_fact("custom-1", "VPN profile", ["b", "a"])
    fake.add_custom_fact("custom-2", "Asset paid", True)
    fake.add_custom_fact("custom-3", "Seats", None, return_type="number")
    attributes = contract.custom_facts(fake.facts)
    assert list(attributes) == ["custom-1", "custom-2", "custom-3"] and "secret" not in json.dumps(attributes)
    observation, view = _mac(fake.devices[0], attributes=attributes)
    assert [(ea.definition_id, ea.name, ea.values) for ea in view.extension_attributes] == [
        ("custom-1", "VPN profile", ["b", "a"]),
        ("custom-2", "Asset paid", ["true"]),
        ("custom-3", "Seats", []),
    ]
    assert len(observation.sections["extension_attributes"].entries) == 3


@pytest.mark.parametrize(("model", "answer"), [("Mac16,1", True), ("MacBookPro18,3", True), ("iPhone17,1", False), ("n/a", None)])
def test_only_a_mac_is_a_mac(model, answer) -> None:
    device = fixture("device")
    device["facts"]["hardware_model"]["value"] = model
    assert contract.is_mac(device) is answer


def test_the_aperture_names_the_organization() -> None:
    here, there = (contract.build_aperture(host="h", organization_id=each) for each in (ORGANIZATION, OTHER_ORGANIZATION))
    assert here.document["collector"] == {"provider": "addigy", "host": "h", "organization": ORGANIZATION}
    assert here.digest != there.digest


# --- the wire


def test_an_addigy_event_goes_out_under_its_own_vendor_and_its_own_id_key() -> None:
    hints = envelope(occurred_at=None, host="Test Mac 1", source="addigy.example.com", vendor="addigy")
    payload = {
        "event": "device.inventory",
        "deviceMeta": {"addigyAgentID": "a-1"},
        "general": {},
        "app": [{"app": {"name": "X"}}],
    }
    sent = hec_events(payload | {ENVELOPE: hints})
    assert [event["sourcetype"] for event in sent] == ["loon:addigy:mac:general", "loon:addigy:mac:app"]
    assert all("vendor" not in event for event in sent), "the vendor picks the sourcetype and is not a field of its own"
    change = {"event": "device.change", "subjectKind": "computer", "section": "applications", "deviceMeta": {}}
    assert hec_events(change | {ENVELOPE: hints})[0]["sourcetype"] == "loon:addigy:mac:app:change"
    assert device_id_of(payload["deviceMeta"]) == "a-1" and device_id_of({"jamfProID": "4"}) == "4" and device_id_of({}) is None


def test_a_jamf_event_stores_and_sends_exactly_what_it_did() -> None:
    hints = envelope(occurred_at=None, host="m", source="s")
    assert hints == envelope(occurred_at=None, host="m", source="s", vendor="jamf") == {"host": "m", "source": "s"}
    assert vendor_of(hints) == vendor_of(None) == "jamf"
    assert hec_event({}, hints, sourcetype=None) == {"event": {}, "host": "m", "source": "s"}
    (event,) = fan_out({"event": "device.inventory", "general": {}}, copy.deepcopy(hints))
    assert event["sourcetype"] == "loon:jamf:mac:general"
