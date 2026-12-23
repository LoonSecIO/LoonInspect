"""MCP's allowlist preserves REST filters, evidence caveats, and bounded disclosure."""

from __future__ import annotations

import copy
import inspect
import json
import re
import typing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import TypeAdapter, ValidationError
from starlette.applications import Starlette

from app.api import patch_policy
from app.changes.policy import ENTRY_RULES, FIELD_RULES, EffectivePolicy
from app.core import patch_policy_timelines as timelines
from app.core import patch_policy_views as views
from app.core.attribute_registry import inventory_attributes
from app.core.auth import Principal
from app.core.device_scope import parse_scope
from app.core.patch_policy_walk import POLICIES
from app.core.permissions import Permission
from app.mcp import server
from app.mcp.dispatch import APIError
from app.mcp.policy import ALLOWED_SCOPES
from app.mcp.tools import TOOLS, WALK_PAGE_SIZE, WALK_PAGES, WALK_ROWS, AttributeKey, PatchDelayComparison, _folded
from app.mdm.jamf.contract import DEFINITION_SECTION, SECTIONS
from app.schemas.patch_policy import PatchPolicyWalkOut

APP = "a" * 32
BUILD = "b" * 32
JOB = "01949b78-169a-7dfb-9568-80b10b01be0c"
PLAN = "01949b78-169a-7dfb-9568-80b10b01be0d"
SCOPE_3 = '{"connectionId":3}'
# The read tools #1137 added, each with the route it reads and that route's own permissions.
PLAN_ATTRIBUTE_GROUP_TOOLS = {
    "list_patch_plans": "/api/application-patch-plans",
    "get_patch_plan": "/api/application-patch-plans/{plan_id}",
    "list_patch_delay_apps": "/api/patch-policy/apps",
    "get_patch_delay_comparison": "/api/patch-policy/walk",
    "list_attributes": "/api/attributes",
    "get_attribute_breakdown": "/api/attributes/{key}/breakdown",
    "get_attribute_history": "/api/attributes/{key}/history",
    "list_groups": "/api/groups",
    "get_group": "/api/groups/{connection_id}/{group_id}",
}


async def test_device_search_translates_filters_without_widening_population():
    response = {"items": [], "total": 0, "corpusAsOf": None}
    request = AsyncMock(return_value=response)
    result = await TOOLS["list_devices"].execute(
        {
            "q": "test Mac",
            "connection_id": 7,
            "os_version": "14.7",
            "os_version_operator": "gte",
            "managed": False,
            "last_inventory_after": "2026-11-01T00:00:00Z",
            "page": 2,
            "page_size": 12,
        },
        request,
    )
    request.assert_awaited_once_with(
        "GET",
        "/api/devices",
        params={
            "page": 2,
            "pageSize": 12,
            "q": "test Mac",
            "mdmConnectionId": 7,
            "osVersion": "14.7",
            "osVersionOperator": "gte",
            "managed": False,
            "lastInventoryAfter": "2026-11-01T00:00:00Z",
            "includeDeparted": False,
        },
    )
    assert result is response  # Preserve absence, rather than manufacturing a healthy count.


def _filevault_scope(operator: str, value: str | None = None) -> str:
    rule = {"field": "attribute", "key": "field:disk_encryption.fileVault2Enabled", "operator": operator}
    return json.dumps({"rules": [rule if value is None else {**rule, "value": value}]}, separators=(",", ":"))


FILEVAULT_SCOPES = {
    "on": _filevault_scope("is", "true"),
    "off": _filevault_scope("is", "false"),
    "not_reported": _filevault_scope("unknown"),
}


@pytest.mark.parametrize("state", ["on", "off"])
async def test_a_filevault_list_keeps_its_other_filters_and_counts_the_macs_that_report_neither(state):
    page = {"items": [{"id": 4}], "total": 31, "page": 2, "pageSize": 30, "corpusAsOf": None}
    request = AsyncMock(side_effect=[page, {"items": [{"id": 9}], "total": 3, "page": 1, "pageSize": 1, "corpusAsOf": None}])
    arguments = {"filevault": state, "department": "Finance", "connection_id": 7, "page": 2, "page_size": 30}
    result = await TOOLS["list_devices"].execute(arguments, request)
    assert result == {**page, "fileVaultNotReported": 3}, "the count is the second read's total, and no Mac of it is listed"
    filters = {"department": "Finance", "mdmConnectionId": 7, "osVersionOperator": "eq", "includeDeparted": False}
    listed = {**filters, "deviceScope": FILEVAULT_SCOPES[state], "page": 2, "pageSize": 30}
    counted = {**filters, "deviceScope": FILEVAULT_SCOPES["not_reported"], "page": 1, "pageSize": 1}
    assert request.await_args_list == [call("GET", "/api/devices", params=listed), call("GET", "/api/devices", params=counted)]


async def test_the_macs_that_do_not_report_filevault_are_a_list_of_their_own():
    page = {"items": [], "total": 0, "page": 1, "pageSize": 50, "corpusAsOf": None}
    request = AsyncMock(return_value=page)
    assert await TOOLS["list_devices"].execute({"filevault": "not_reported"}, request) is page
    request.assert_awaited_once()
    assert request.await_args.kwargs["params"]["deviceScope"] == FILEVAULT_SCOPES["not_reported"]


@pytest.mark.parametrize("refused_at", [0, 1])
async def test_a_filevault_list_whose_count_is_refused_is_refused_whole(refused_at):
    """Without the count a list of none would read as every Mac being encrypted."""
    answers = [{"items": [], "total": 0}, {"items": [], "total": 2}]
    answers[refused_at] = APIError(503, "The fleet operation failed. Check its run log and LoonInspect's server log.")
    with pytest.raises(APIError):
        await TOOLS["list_devices"].execute({"filevault": "off"}, AsyncMock(side_effect=answers))


def test_the_filevault_filter_reads_a_plain_yes_or_no_field_of_the_registry():
    (field,) = [each for each in inventory_attributes(EffectivePolicy()) if each.key == "field:disk_encryption.fileVault2Enabled"]
    assert (field.dataType, field.classification) == ("boolean", "plain"), "not an identifier or a personal attribute"
    for scope in FILEVAULT_SCOPES.values():
        assert [rule.key for rule in parse_scope(scope).rules] == [field.key], "a scope the device list accepts"


async def test_exact_build_device_drilldown_keeps_both_hashes():
    request = AsyncMock(return_value={"items": []})
    await TOOLS["list_application_devices"].execute({"app_hash": APP, "version_hash": BUILD}, request)
    request.assert_awaited_once_with(
        "GET",
        "/api/devices",
        params={"page": 1, "pageSize": 50, "appHash": APP, "versionHash": BUILD, "includeDeparted": False},
    )


async def test_vulnerability_filter_and_catalog_filter_use_real_query_names():
    request = AsyncMock(return_value={"items": []})
    await TOOLS["list_vulnerable_devices"].execute({"findings": "kev"}, request)
    assert request.call_args.kwargs["params"]["vuln"] == "kev"
    request.reset_mock()
    await TOOLS["search_catalog"].execute({"findings": "patchable", "band": "high", "order": "payoff"}, request)
    request.assert_awaited_once_with(
        "GET",
        "/api/catalog",
        params={
            "page": 1,
            "pageSize": 50,
            "installedOnly": True,
            "jamf": "all",
            "vuln": "patchable",
            "band": "high",
            "order": "payoff",
        },
    )


async def test_connection_projection_is_an_allowlist_and_pages_stably():
    request = AsyncMock(
        return_value=[
            {
                "id": n,
                "name": f"Jamf {n}",
                "provider": "jamf",
                "isActive": True,
                "baseUrl": "https://secret-name.example",
                "credentialsFingerprint": "private",
                "futureSecret": "must never surface",
            }
            for n in (3, 1, 2)
        ]
    )
    result = await TOOLS["list_connections"].execute({"page": 2, "page_size": 1}, request)
    assert result == {
        "items": [{"id": 2, "name": "Jamf 2", "provider": "jamf", "isActive": True}],
        "page": 2,
        "pageSize": 1,
        "total": 3,
        "hasMore": True,
    }
    request.assert_awaited_once_with("GET", "/api/mdm/connections", params=None)


async def test_device_detail_bounds_nested_lists_and_preserves_corpus_absence():
    data = {
        "id": 8,
        "corpusAsOf": None,
        "apps": [{"name": str(n), "vuln": {"assessment": "off"}} for n in range(5)],
        "extensionAttributes": [{"name": str(n), "values": ["value"]} for n in range(3)],
    }
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_device"].execute({"device_id": 8, "page": 2, "page_size": 2}, request)
    assert [app["name"] for app in result["apps"]] == ["2", "3"]
    assert result["apps"][0]["vuln"] == {"assessment": "off"}
    assert result["corpusAsOf"] is None
    assert result["pagination"]["apps"] == {"page": 2, "pageSize": 2, "total": 5, "hasMore": True}
    assert result["pagination"]["extensionAttributes"]["total"] == 3
    assert len(data["apps"]) == 5  # Paging must not mutate a shared API response.
    request.assert_awaited_once_with("GET", "/api/devices/8", params=None)


DETAIL = {"id": 8, "corpusAsOf": None, "apps": [], "extensionAttributes": []}


def _devices(*rows, total=None):
    """One page of the device list as the route answers it, with the keys the name lookup reads."""
    items = [{"id": device_id, "hostname": hostname, "serialNumber": serial} for device_id, hostname, serial in rows]
    return {"items": items, "total": len(items) if total is None else total, "page": 1, "pageSize": 200, "corpusAsOf": None}


async def test_a_mac_is_read_by_its_whole_name_as_by_its_id():
    expected = await TOOLS["get_device"].execute({"device_id": 8}, AsyncMock(return_value=DETAIL))
    # The search finds the name inside two hostnames, and one of them is the name, whole.
    request = AsyncMock(side_effect=[_devices((9, "syn-sal-050", "SYNSAL050"), (8, "syn-sal-05", "SYNSAL005")), DETAIL])
    assert await TOOLS["get_device"].execute({"name": "SYN-SAL-05"}, request) == expected
    assert request.await_args_list == [
        call("GET", "/api/devices", params={"q": "SYN-SAL-05", "page": 1, "pageSize": 200}),
        call("GET", "/api/devices/8", params=None),
    ]


async def test_a_mac_is_read_by_its_serial_number_or_a_name_typed_with_a_plain_apostrophe():
    request = AsyncMock(side_effect=[_devices((4, "Kyle\u2019s MacBook Pro", "SYNKYL004")), DETAIL])
    await TOOLS["get_device"].execute({"name": "kyle's macbook pro", "page": 2, "page_size": 10}, request)
    # The search reads no apostrophe of either kind, so it is asked for the longest run without one.
    assert request.await_args_list[0] == call("GET", "/api/devices", params={"q": "s macbook pro", "page": 1, "pageSize": 200})
    assert request.await_args_list[1] == call("GET", "/api/devices/4", params=None)

    request = AsyncMock(side_effect=[_devices((4, "Kyle\u2019s MacBook Pro", "SYNKYL004")), DETAIL])
    result = await TOOLS["get_device"].execute({"name": "synkyl004", "page": 2, "page_size": 10}, request)
    assert request.await_args_list[1] == call("GET", "/api/devices/4", params=None)
    assert result["pagination"]["apps"] == {"page": 2, "pageSize": 10, "total": 0, "hasMore": False}


async def test_the_device_search_is_never_handed_a_character_its_pattern_reads_as_its_own():
    request = AsyncMock(side_effect=[_devices((5, "lab-room_mac%2", "SYNLAB002")), DETAIL])
    await TOOLS["get_device"].execute({"name": "Lab-Room_Mac%2"}, request)
    assert request.await_args_list[0].kwargs["params"]["q"] == "Lab-Room"
    assert request.await_args_list[1] == call("GET", "/api/devices/5", params=None)


async def test_a_name_two_current_macs_share_is_refused_without_naming_either():
    request = AsyncMock(return_value=_devices((3, "Loaner", "SYNLOAN01"), (11, "loaner", "SYNLOAN02")))
    with pytest.raises(APIError) as refused:
        await TOOLS["get_device"].execute({"name": "Loaner"}, request)
    words = str(refused.value)
    assert refused.value.status == 409
    assert words.startswith("More than one current Mac has this hostname or serial number.")
    # An error result writes no disclosure row, so it carries no fleet value.
    assert not re.search(r"\d", words) and "SYNLOAN" not in words and "oaner" not in words
    request.assert_awaited_once()


async def test_a_second_mac_with_the_name_on_a_later_page_of_the_search_is_found():
    first = _devices(*[(n, f"kiosk-{n}", f"SYNK{n:05d}") for n in range(1, 200)], (500, "kiosk", "SYNK00500"), total=260)
    second = _devices((501, "KIOSK", "SYNK00501"), total=260)
    request = AsyncMock(side_effect=[first, second])
    with pytest.raises(APIError) as refused:
        await TOOLS["get_device"].execute({"name": "kiosk"}, request)
    assert refused.value.status == 409
    assert request.await_args_list[1] == call("GET", "/api/devices", params={"q": "kiosk", "page": 2, "pageSize": 200})


@pytest.mark.parametrize("name", ["syn-sal-05", "''", "\u2019", "syn-sal-05\x00"])
async def test_a_name_no_current_mac_has_whole_is_refused_and_says_where_to_look(name):
    request = AsyncMock(return_value=_devices((9, "syn-sal-050", "SYNSAL050")))
    with pytest.raises(APIError) as refused:
        await TOOLS["get_device"].execute({"name": name}, request)
    assert refused.value.status == 404
    assert str(refused.value).startswith("No current Mac has this hostname or serial number.")
    assert "include_departed=true" in str(refused.value)
    assert request.await_count == (1 if name == "syn-sal-05" else 0)


def test_a_name_is_compared_with_only_a_to_z_and_the_typographic_apostrophe_folded():
    # The search lowers a name in the database, which never takes ß for ss or ﬁ for fi. A
    # comparison that folded more would count Macs the search never found.
    assert _folded(" Kyle\u2019s MAC-01 ") == "kyle's mac-01"
    others = (chr(n) for n in range(0x80, 0x10000) if not 0xD800 <= n <= 0xDFFF and n != 0x2019)
    assert [c for c in others if not c.isspace() and _folded(c) != c] == []


async def test_a_name_too_common_to_look_up_whole_is_refused_even_when_a_read_page_holds_it():
    page = _devices((1, "mac", "SYNMAC001"), *[(n, f"mac-{n}", f"SYNM{n:05d}") for n in range(2, 201)], total=1001)
    request = AsyncMock(return_value=page)
    with pytest.raises(APIError) as refused:
        await TOOLS["get_device"].execute({"name": "mac"}, request)
    assert refused.value.status == 422
    assert str(refused.value).startswith("Too many Macs have this name inside their hostname or serial number")
    assert request.await_count == 5


def test_list_changes_offers_every_section_a_change_is_filed_under():
    offered = TOOLS["list_changes"].input_model.model_json_schema()["properties"]["section"]["anyOf"][0]["enum"]
    assert offered == [*SECTIONS, DEFINITION_SECTION]
    # Every section the change log has a rule for is one a model can ask for.
    assert {rule.section for rule in (*FIELD_RULES, *ENTRY_RULES)} <= set(offered)


def test_list_changes_says_artifact_never_finds_a_field_change():
    assert "never fields: find a field change by section" in TOOLS["list_changes"].description


def _rendered(name: str) -> int:
    """A tool's definition as the agent spike sent it to a model: an OpenAI tool, json.dumps defaults."""
    spec = TOOLS[name]
    tool = {"name": spec.name, "description": spec.description, "parameters": spec.input_model.model_json_schema()}
    return len(json.dumps({"type": "function", "function": tool}).encode())


@pytest.mark.parametrize(("name", "measured"), [("get_device", 857), ("list_changes", 2035), ("list_devices", 2567)])
def test_a_definition_grown_to_answer_more_stays_at_its_measured_size(name, measured):
    """Every byte of a definition goes into every model call an agent makes, and a run's token cap
    has little room (docs/spikes/agent-tool-calls.md). These three grew from 645, 1,682 and 2,279 bytes
    to name a Mac, to list the change sections and to find Macs by FileVault. Growing one again is a
    choice to measure."""
    assert _rendered(name) <= measured


async def test_vulnerability_paging_retains_truncated_coverage_caveat():
    data = {"builds": [{"version": str(i)} for i in range(3)], "truncatedBuilds": 8, "corpusAsOf": "2026-11-21"}
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_vulnerability"].execute({"finding_id": "CVE-2026-12345", "page": 2, "page_size": 2}, request)
    assert result["builds"] == [{"version": "2"}]
    assert result["truncatedBuilds"] == 8
    assert result["buildsPagination"] == {"page": 2, "pageSize": 2, "total": 3, "hasMore": False}
    request.assert_awaited_once_with("GET", "/api/vulnerabilities/CVE-2026-12345", params=None)


async def test_history_point_pages_available_fields_without_losing_saved_values_or_summary():
    data = {
        "choices": [{"key": str(i)} for i in range(3)],
        "values": [{"state": "not_observed", "value": None}],
        "summary": {"status": "disabled", "text": None},
    }
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_device_history_point"].execute(
        {"device_id": 3, "point": "point-id", "page": 2, "page_size": 2}, request
    )
    assert result["choices"] == [{"key": "2"}]
    assert result["choicesPagination"] == {"page": 2, "pageSize": 2, "total": 3, "hasMore": False}
    assert result["values"] == data["values"]
    assert result["summary"] == data["summary"]
    request.assert_awaited_once_with("GET", "/api/devices/3/history/point", params={"point": "point-id"})


async def test_history_point_search_reaches_fields_past_what_one_read_lists():
    data = {"choices": [{"key": "app-version"}], "choicesTotal": 1, "values": [], "summary": {"status": "disabled"}}
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_device_history_point"].execute({"device_id": 3, "point": "point-id", "q": "Browser"}, request)
    assert (result["choices"], result["choicesTotal"]) == ([{"key": "app-version"}], 1)
    request.assert_awaited_once_with("GET", "/api/devices/3/history/point", params={"point": "point-id", "q": "Browser"})


async def test_evidence_page_preserves_whole_report_claims_and_only_exposes_page_devices():
    data = {
        "header": {"notVisible": {"statement": "These controls are not observed."}, "refusal": "Not certification."},
        "readThisFirst": ["Some days were not observed."],
        "rules": [{"ruleID": "firewall"}],
        "rows": [{"deviceID": "a"}, {"deviceID": "b"}, {"deviceID": "c"}],
        "devices": [{"deviceID": key, "serialNumber": key} for key in ("a", "b", "c")],
        "totals": {
            "fleet": {"notObserved": {"seconds": 30}},
            "byRule": {"firewall": {"met": {"seconds": 10}}},
            "byDevice": {key: {"met": {"seconds": 3}} for key in ("a", "b", "c")},
        },
    }
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_evidence_report"].execute(
        {"connection_id": 4, "start": "2026-11-01T00:00:00Z", "as_of": "2026-11-22T00:00:00Z", "page_size": 1, "page": 2},
        request,
    )
    assert result["header"] == data["header"]
    assert result["readThisFirst"] == data["readThisFirst"]
    assert result["rows"] == [{"deviceID": "b"}]
    assert result["devices"] == [{"deviceID": "b", "serialNumber": "b"}]
    assert result["totals"]["fleet"] == data["totals"]["fleet"]
    assert result["totals"]["byRule"] == data["totals"]["byRule"]
    assert set(result["totals"]["byDevice"]) == {"b"}
    assert result["pagination"]["total"] == 3
    assert result["pagination"]["deviceTotal"] == 3
    request.assert_awaited_once_with(
        "GET",
        "/api/evidence/report",
        params={"connectionID": 4, "start": "2026-11-01T00:00:00Z", "asOf": "2026-11-22T00:00:00Z"},
    )


async def test_finished_run_can_still_have_unread_logs():
    request = AsyncMock(return_value={"run": {"status": "succeeded"}, "complete": True, "lines": [{"id": i} for i in (4, 5, 6)]})
    result = await TOOLS["get_run_log"].execute({"job_id": JOB, "after": 3, "page_size": 2}, request)
    assert result["complete"] is True
    assert result["hasMore"] is True
    assert result["nextAfter"] == 5
    assert result["lines"] == [{"id": 4}, {"id": 5}]
    request.assert_awaited_once_with("GET", f"/api/runs/{JOB}/log", params={"after": 3})


async def test_empty_run_log_retains_cursor():
    request = AsyncMock(return_value={"complete": False, "lines": []})
    result = await TOOLS["get_run_log"].execute({"job_id": JOB, "after": 37}, request)
    assert result["nextAfter"] == 37
    assert result["hasMore"] is False
    assert result["complete"] is False


async def test_posture_uses_registry_keys_and_source_window():
    request = AsyncMock(return_value={"items": []})
    await TOOLS["get_posture"].execute({"keys": ["devices.total", "apps.total"], "days": 14}, request)
    request.assert_awaited_once_with(
        "GET",
        "/api/posture",
        params={"page": 1, "pageSize": 50, "keys": "devices.total,apps.total", "platform": "macos", "days": 14},
    )


@pytest.mark.parametrize(
    ("name", "arguments", "path", "params"),
    [
        ("list_applications", {"q": "Firefox"}, "/api/applications", {"page": 1, "pageSize": 50, "q": "Firefox"}),
        (
            "get_application",
            {"app_hash": APP},
            "/api/catalog",
            {"page": 1, "pageSize": 50, "appHash": APP, "installedOnly": True},
        ),
        ("get_device_history", {"device_id": 3, "page": 2}, "/api/devices/3/history", {"page": 2}),
        ("get_vulnerability_status", {}, "/api/vulnerabilities/status", None),
        (
            "list_changes",
            {"connection_id": 3, "subject_id": "20", "min_level": "high", "artifact": "Firefox"},
            "/api/changes",
            {"page": 1, "pageSize": 50, "connectionId": 3, "subjectId": "20", "minLevel": "high", "artifact": "Firefox"},
        ),
        (
            "list_changes",
            {"section": "disk_encryption", "level": "high"},
            "/api/changes",
            {"page": 1, "pageSize": 50, "section": "disk_encryption", "level": "high"},
        ),
        ("list_alerts", {"open_only": False}, "/api/alerts", {"page": 1, "pageSize": 50, "open": False}),
        (
            "list_runs",
            {"connection_id": 3, "trigger": "manual", "status": "failed"},
            "/api/runs",
            {"page": 1, "pageSize": 50, "connectionId": 3, "status": "failed", "trigger": "manual"},
        ),
        ("get_run", {"job_id": JOB}, f"/api/runs/{JOB}", None),
        ("get_delivery_status", {}, "/api/outbox", None),
        ("get_posture_registry", {}, "/api/posture/registry", None),
        ("get_attribute_history", {"key": "group:3:45"}, "/api/attributes/group:3:45/history", {"days": 30}),
        (
            "get_attribute_history",
            {"key": "ea:3:12", "connection_id": 3, "days": 365},
            "/api/attributes/ea:3:12/history",
            {"days": 365, "deviceScope": SCOPE_3},
        ),
    ],
)
async def test_read_tools_use_authenticated_rest_contract(name, arguments, path, params):
    request = AsyncMock(return_value={"source": "api"})
    assert await TOOLS[name].execute(arguments, request) == {"source": "api"}
    request.assert_awaited_once_with("GET", path, params=params)


async def test_instance_status_reports_source_facts_without_inventing_all_clear():
    request = AsyncMock(side_effect=[{"version": "1.2.0"}, {"reason": "not_checked"}])
    result = await TOOLS["get_instance_status"].execute({}, request)
    assert result == {"version": {"version": "1.2.0"}, "updates": {"reason": "not_checked"}}
    assert [call.args for call in request.await_args_list] == [
        ("GET", "/api/system/version"),
        ("GET", "/api/system/update-status"),
    ]


@pytest.mark.parametrize(
    ("name", "arguments", "path"),
    [
        ("refresh_device", {"device_id": 8}, "/api/devices/8/refresh"),
        ("start_inventory_sync", {"connection_id": 7}, "/api/mdm/connections/7/sync"),
        ("refresh_patch_catalog", {}, "/api/jamf-patch/sync"),
        ("refresh_patch_catalog", {"source": "fleet"}, "/api/fleet-catalog/refresh"),
    ],
)
async def test_mutations_use_only_fixed_existing_actions_and_do_not_retry(name, arguments, path):
    request = AsyncMock(return_value={"jobId": JOB, "started": False})
    result = await TOOLS[name].execute(arguments, request)
    assert result == {"jobId": JOB, "started": False}
    assert request.await_count == 1
    assert request.call_args.args == ("POST", path)
    assert TOOLS[name].read_only is False


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("list_devices", {"page_size": 201}),
        ("list_devices", {"page": 0}),
        ("list_devices", {"page_size": "200"}),
        ("list_devices", {"managed": "false"}),
        ("list_devices", {"last_inventory_after": "2026-11-22T12:00:00"}),
        ("list_devices", {"os_version_operator": "regex"}),
        ("list_devices", {"filevault": "unknown"}),
        ("list_devices", {"filevault": False}),
        ("list_devices", {"filevault": "off", "include_departed": True}),
        ("list_vulnerable_devices", {"filevault": "off"}),
        ("get_device", {"device_id": True}),
        ("get_device", {"device_id": "../auth/tokens"}),
        ("get_device", {"device_id": -1}),
        ("get_device", {}),
        ("get_device", {"device_id": 3, "name": "syn-eng-07"}),
        ("get_device", {"name": ""}),
        ("get_device", {"name": "n" * 256}),
        ("get_device", {"name": 7}),
        ("list_changes", {"section": "FileVault"}),
        ("list_changes", {"section": "Disk Encryption"}),
        ("get_run", {"job_id": "../../auth/tokens"}),
        ("get_application", {"app_hash": "../../auth/tokens"}),
        ("get_vulnerability", {"finding_id": "CVE-2026-1234/../../auth/tokens"}),
        ("get_vulnerability", {"finding_id": "CVE-２０２６-1234"}),
        ("get_vulnerability", {"finding_id": "LOCAL-2026-1234"}),
        ("get_vulnerability", {"finding_id": "CVE-2026-1234\n"}),
        ("get_posture", {"days": 14, "since": "2026-11-01T00:00:00Z"}),
        ("get_posture", {"days": 401}),
        ("get_evidence_report", {"connection_id": 1, "start": "2026-11-22T00:00:00Z", "as_of": "2026-11-01T00:00:00Z"}),
        ("refresh_patch_catalog", {"source": "https://attacker.invalid"}),
        ("start_inventory_sync", {"connection_id": 1, "tenant_id": "another-tenant"}),
        ("list_patch_plans", {"page_size": 201}),
        ("list_patch_plans", {"deviceScope": "{}"}),
        ("get_patch_plan", {}),
        ("get_patch_plan", {"plan_id": "../../auth/tokens"}),
        ("get_patch_plan", {"plan_id": PLAN, "revision": 2}),
        ("get_patch_plan", {"plan_id": f"{PLAN}/pdf"}),
        ("list_patch_delay_apps", {"q": "browser"}),
        ("get_patch_delay_comparison", {}),
        ("get_patch_delay_comparison", {"app": ""}),
        ("get_patch_delay_comparison", {"app": "a" * 129}),
        ("get_patch_delay_comparison", {"app": "browser", "years": 4}),
        ("get_patch_delay_comparison", {"app": "browser", "years": "2"}),
        ("get_patch_delay_comparison", {"app": "browser", "source": "nvd"}),
        ("get_patch_delay_comparison", {"app": "browser", "stop": "90d"}),
        ("get_patch_delay_comparison", {"app": "browser", "stop": "kev-only"}),
        ("get_patch_delay_comparison", {"app": "browser", "calendar": "complete", "stop": "30d-or-kev"}),
        ("get_patch_delay_comparison", {"app": "browser", "calendar": None}),
        ("get_patch_delay_comparison", {"app": "browser", "page_size": 51}),
        ("get_patch_delay_comparison", {"app": "browser", "page": 40001}),
        ("get_patch_delay_comparison", {"app": "browser", "page": 0}),
        ("list_attributes", {"origin": "jamf_group"}),
        ("get_attribute_breakdown", {}),
        ("get_attribute_breakdown", {"key": "ea:3:12/script"}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "limit": 201}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "exact": "true"}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "connection_id": 2147483648}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "deviceScope": SCOPE_3}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "page": 0}),
        ("get_attribute_breakdown", {"key": "ea:3:12", "page_size": 50}),
        ("get_attribute_history", {"key": "ea:3:12", "days": 366}),
        ("get_attribute_history", {"key": "ea:3:12", "days": 0}),
        ("list_groups", {"connection_id": 0}),
        ("list_groups", {"connection_id": "3"}),
        ("get_group", {"connection_id": 3}),
        ("get_group", {"connection_id": 3, "group_id": 45}),
        ("get_group", {"connection_id": 3, "group_id": "../7"}),
        ("get_group", {"connection_id": 3, "group_id": ".."}),
        ("get_group", {"connection_id": 3, "group_id": "45?deviceScope=x"}),
        ("get_group", {"connection_id": 3, "group_id": "4 5"}),
        ("get_group", {"connection_id": 3, "group_id": "45\n"}),
        ("get_group", {"connection_id": 3, "group_id": "4" * 65}),
    ],
)
async def test_invalid_arguments_fail_before_any_request(name, arguments):
    request = AsyncMock()
    with pytest.raises(ValidationError):
        await TOOLS[name].execute(arguments, request)
    request.assert_not_awaited()


@pytest.mark.parametrize("spec", list(TOOLS.values()), ids=list(TOOLS))
def test_every_tool_has_closed_schema_permission_and_disclosure(spec):
    schema = spec.input_model.model_json_schema()
    assert schema["additionalProperties"] is False
    assert spec.permissions
    assert spec.disclosure
    assert all(isinstance(permission, Permission) for permission in spec.permissions)
    assert not ({"url", "path", "sql", "command", "tenant_id", "token"} & schema.get("properties", {}).keys())
    if "page_size" in schema.get("properties", {}):
        # One list's rows are a few KB each, an outcome for every delay, so its pages are smaller.
        maximum, default = (50, 25) if spec.name == "get_patch_delay_comparison" else (200, 50)
        assert schema["properties"]["page_size"]["maximum"] == maximum
        assert schema["properties"]["page_size"]["default"] == default


def test_action_permissions_are_separate_from_read_permissions():
    actions = {name for name, spec in TOOLS.items() if not spec.read_only}
    assert actions == {"refresh_device", "start_inventory_sync", "refresh_patch_catalog"}
    assert Permission.DEVICE_SYNC in TOOLS["refresh_device"].permissions
    assert Permission.DEVICE_SYNC in TOOLS["start_inventory_sync"].permissions
    assert Permission.PATCH_CATALOG_SYNC in TOOLS["refresh_patch_catalog"].permissions
    assert {Permission.DEVICE_READ, Permission.APP_READ} <= set(TOOLS["list_alerts"].permissions)


async def test_rest_refusal_is_preserved_not_replaced_with_empty_success():
    refusal = RuntimeError("No vulnerability corpus answers for this organization.")
    request = AsyncMock(side_effect=refusal)
    with pytest.raises(RuntimeError) as raised:
        await TOOLS["list_vulnerable_devices"].execute({}, request)
    assert raised.value is refusal
    assert request.await_count == 1


# --- Patch plans, patch delays, attributes and groups (#1137) --------------------------------


def _route_permissions(path: str) -> set[Permission]:
    """What `require(...)` asks on the GET route at `path`, its router's dependencies included."""
    from app.main import app

    (route,) = [
        context.original_route
        for context in iter_route_contexts(app.routes)
        if context.path == path and "GET" in context.methods and isinstance(context.original_route, APIRoute)
    ]
    found: set[Permission] = set()
    pending = [route.dependant]
    while pending:
        dependant = pending.pop()
        pending.extend(dependant.dependencies)
        for cell in getattr(dependant.call, "__closure__", None) or ():
            if isinstance(cell.cell_contents, tuple) and all(isinstance(v, Permission) for v in cell.cell_contents):
                found.update(cell.cell_contents)
    return found


# What a tool asks for beyond its route, on purpose. Each application in a saved plan carries the
# finding counts the plan saved, and the plan route asks for app:read and device:read alone.
BEYOND_THE_ROUTE = {"get_patch_plan": {Permission.VULN_READ}}


@pytest.mark.parametrize(("name", "path"), PLAN_ATTRIBUTE_GROUP_TOOLS.items())
def test_plan_attribute_and_group_tools_ask_what_their_routes_ask(name, path):
    """A tool that asked for less would be listed to a caller its route then refuses; one that asked
    for more would hide a read the caller's grant already allows. `BEYOND_THE_ROUTE` names the one
    that asks for more on purpose, and only while its route does not ask for the same. Either way
    the route still decides."""
    required = _route_permissions(path)
    assert required, f"{path} names no permission; the walk of its dependencies found none"
    beyond = BEYOND_THE_ROUTE.get(name, set())
    assert not beyond & required, f"{path} now asks for {beyond & required} itself"
    assert set(TOOLS[name].permissions) == required | beyond
    assert TOOLS[name].read_only is True


def test_a_tool_that_discloses_vulnerability_assessments_asks_for_the_vulnerability_scope():
    """A grant picks its scopes one by one, so one without `vuln:read` must not receive vulnerability
    evidence, whichever route a tool reads. Most of those routes do not ask for it themselves."""
    naming = {name for name, spec in TOOLS.items() if "vulnerability assessments" in spec.disclosure}
    assert {"get_patch_plan", "get_application", "get_device", "list_applications"} <= naming
    assert all(Permission.VULN_READ in TOOLS[name].permissions for name in naming)


async def test_list_applications_hands_on_each_applications_finding_summary():
    """Why the tool asks for `vuln:read` when its route asks for `app:read` alone: every application
    the route lists carries its finding summary, and the tool passes the route's answer on whole."""
    summary = {
        "assessment": "partial",
        "counts": {"critical": 1, "high": 2, "medium": 0, "low": 0, "total": 3},
        "assessedDeviceCount": 2,
        "devicesWithUnknownBuilds": 1,
        "assessedBuildCount": 2,
        "unknownBuildCount": 1,
        "averagePerAssessedDevice": 1.5,
    }
    answer = {
        "items": [{"appHash": APP, "name": "Firefox", "deviceCount": 3, "vulnerabilities": summary}],
        "total": 1,
        "corpusAsOf": "2026-12-01T00:00:00+00:00",
        "corpusRelease": "release-1",
        "page": 1,
        "pageSize": 50,
    }
    result = await TOOLS["list_applications"].execute({"q": "Firefox"}, AsyncMock(return_value=answer))
    assert result["items"][0]["vulnerabilities"] == summary
    assert (result["corpusAsOf"], result["corpusRelease"]) == (answer["corpusAsOf"], answer["corpusRelease"])
    spec = TOOLS["list_applications"]
    assert set(spec.permissions) == {Permission.APP_READ, Permission.VULN_READ}
    assert {"vulnerability assessments", "corpus date and release"} <= set(spec.disclosure)


@pytest.mark.parametrize(
    ("name", "missing"),
    [(name, permission) for name in (*PLAN_ATTRIBUTE_GROUP_TOOLS, "list_applications") for permission in TOOLS[name].permissions],
    ids=lambda value: getattr(value, "value", value),
)
async def test_a_grant_without_the_permission_is_not_offered_the_tool_and_cannot_run_it(monkeypatch, name, missing):
    """Every other MCP scope held, the one this tool names withheld. The server neither lists the
    tool nor reaches the API with it. Where the route asks for that permission too, `test_mcp_db.py`
    shows the route refusing on its own. Where it does not (`vuln:read` for `get_patch_plan` and
    `list_applications`), this check is the only one, and `test_mcp_db.py` shows the route answering."""
    tenant_id = uuid4()
    principal = Principal(
        account=SimpleNamespace(id="owner", email="operator@example.test", tenant_id=tenant_id),
        permissions=frozenset(Permission(scope) for scope in ALLOWED_SCOPES) - {missing},
        auth_method="api_token",
        token=SimpleNamespace(id="grant", name="Assistant", tenant_id=tenant_id),
    )
    execute = AsyncMock()
    monkeypatch.setitem(TOOLS, name, replace(TOOLS[name], execute=execute))
    runtime = server.MCPRuntime(Starlette())
    token = server._caller.set(server.Caller(principal, {}, "credential"))
    try:
        listed = {tool.name for tool in (await runtime.list_tools(None, None)).tools}
        result = await runtime.call_tool(None, SimpleNamespace(name=name, arguments={}))
    finally:
        server._caller.reset(token)
    assert name not in listed and "list_connections" in listed
    assert result.is_error is True
    assert "This tool is unavailable to this connection" in result.structured_content["error"]
    execute.assert_not_awaited()


def test_every_plan_attribute_and_group_tool_names_what_it_discloses():
    disclosed = {name: set(TOOLS[name].disclosure) for name in PLAN_ATTRIBUTE_GROUP_TOOLS}
    assert all(disclosed.values())
    assert "application names" in disclosed["list_patch_plans"]
    assert {
        "plan author email address",
        "operator review notes and reviewer email address",
        "device scope conditions",
        "application filter conditions",
        "connection identifiers and names",
        "vulnerability assessments",
        "corpus date and release",
    } <= disclosed["get_patch_plan"]
    assert {"bundle identifiers", "release-date source states"} <= disclosed["list_patch_delay_apps"]
    assert {"CVE identifiers, severities and dates", "modelled exposure counts"} <= disclosed["get_patch_delay_comparison"]
    assert {"extension attribute names", "group names"} <= disclosed["list_attributes"]
    for name in ("get_attribute_breakdown", "get_attribute_history"):
        assert "inventory field and extension attribute values" in disclosed[name]
    assert {"group identifiers and names", "membership counts"} <= disclosed["list_groups"]
    assert {"group criteria names and values", "Jamf record URL"} <= disclosed["get_group"]
    # No tool reads a plan's investigation, so none may claim to disclose it.
    assert not any("research" in field or "priorit" in field for fields in disclosed.values() for field in fields)


def _plan() -> dict:
    """A saved plan as the route answers it, with every key `build_snapshot` and the review route write."""

    def application(n: int) -> dict:
        return {
            "appHash": f"{n:032x}",
            "name": f"App {n}",
            "bundleId": f"com.example.app{n}",
            "devices": 3,
            "vulnerabilities": {"assessment": "covered", "counts": {"critical": 1, "high": 2}, "assessedDeviceCount": 3},
            "status": "draft",
            "targetVersion": "3.0",
            "versions": [{"version": "2.0", "shortVersion": "2.0", "devices": 3, "relation": "older", "patchEvaluatedAt": None}],
            "options": [
                {
                    "source": "Jamf Patch",
                    "status": "catalog_match",
                    "title": f"App {n}",
                    "reference": "0AB",
                    "targetVersion": "3.0",
                    "url": "https://patch-mirror-marker.corp.example:8443/jamf/v1/patch/0AB",
                    "observedAt": "2026-11-30T08:00:00+00:00",
                    "sourceRevision": "revision-1",
                    "detail": "Public title match.",
                },
                {
                    "source": "Fleet",
                    "status": "identity_review",
                    "title": f"App {n}",
                    "reference": f"app-{n}",
                    "targetVersion": "3.0",
                    "url": f"https://github.com/fleetdm/fleet/blob/main/ee/maintained-apps/outputs/app-{n}/darwin.json",
                    "observedAt": "2026-11-30T08:00:00+00:00",
                    "sourceRevision": "a" * 40,
                    "detail": "Public maintained-app metadata.",
                },
            ],
            "gaps": ["Installomator has not been investigated for this plan."],
            "steps": [f"Confirm App {n}'s bundle identifier."],
        }

    return {
        "id": PLAN,
        "title": "Browsers, week 50",
        "createdAt": "2026-12-01T10:00:00+00:00",
        "createdBy": "analyst@example.com",
        "revision": 4,
        "snapshot": {
            "organization": "Organization Marker Holdings",
            "asOf": "2026-12-01T10:00:00+00:00",
            "scope": {"connectionId": 3, "match": "all", "rules": [{"field": "contact", "operator": "within", "value": "14"}]},
            "scopeDescription": ["Connection 3", "Checked in within 14 days"],
            "applicationScope": {"q": "browser", "severities": ["critical"], "hasKev": False},
            "applicationScopeDescription": "Name contains browser; critical findings",
            "vulnerabilitySource": {"asOf": "2026-11-30T00:00:00+00:00", "release": "sig-0123"},
            "scopedDevices": 10,
            "applicationDevices": 3,
            "sources": [
                {
                    "connectionId": 3,
                    "name": "Jamf Pro",
                    "mdm": "Jamf Pro",
                    "devices": 10,
                    "oldestInventoryAt": "2026-11-01T00:00:00+00:00",
                    "newestInventoryAt": "2026-12-01T09:00:00+00:00",
                    "unknownInventoryDates": 0,
                }
            ],
            "applications": [application(n) for n in range(5)],
            "status": "Draft - operator review required",
            "limitations": ["This report documents proposed patch work."],
            "operatorReview": {
                "owner": "Desktop team",
                "window": "Saturday",
                "pilot": "",
                "recovery": "",
                "exceptions": "",
                "approval": "",
                "recordedBy": "analyst@example.com",
                "recordedAt": "2026-12-02T10:00:00+00:00",
            },
        },
        "researchStatus": "completed",
        "researchStartedAt": "2026-12-01T10:05:00+00:00",
        "research": {
            "applications": [{"appHash": f"{0:032x}", "label": "installomator-marker", "signingTeam": "TEAMMARKER"}],
            "ai": {
                "status": "completed",
                "provider": "ollama",
                "reportedModel": "model-name-marker",
                "promptSha256": "c" * 64,
                "priorities": {f"{0:032x}": [1, 4]},
            },
            "detail": "investigation-detail-marker",
        },
        "sha256": "d" * 64,
    }


async def test_a_saved_plan_is_read_without_its_investigation_or_the_checksum_over_it():
    """`application_patch_plans.research` is the one place the product stores what a model returned
    for a plan (docs/ai-threat-model.md, "Patch plan research boundary"). No MCP tool reads it."""
    data = _plan()
    stored = copy.deepcopy(data)
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_patch_plan"].execute({"plan_id": PLAN, "page": 2, "page_size": 2}, request)
    request.assert_awaited_once_with("GET", f"/api/application-patch-plans/{PLAN}", params=None)
    assert set(result) == {
        *("id", "title", "createdAt", "createdBy", "revision", "researchStatus", "researchStartedAt", "snapshot"),
        *("applicationsPagination", "withheld"),
    }
    assert result["withheld"][:2] == ["research", "sha256"]
    assert result["researchStatus"] == "completed"  # That an investigation ran is said; what it found is not.
    assert [app["name"] for app in result["snapshot"]["applications"]] == ["App 2", "App 3"]
    assert result["applicationsPagination"] == {"page": 2, "pageSize": 2, "total": 5, "hasMore": True}
    assert result["snapshot"]["operatorReview"] == data["snapshot"]["operatorReview"]
    assert result["snapshot"]["limitations"] == data["snapshot"]["limitations"]
    serialized = json.dumps(result)
    for withheld in ("marker", "priorities", "promptSha256", "reportedModel", "c" * 64, "d" * 64):
        assert withheld not in serialized
    assert data == stored  # The API's answer is not mutated.


async def test_a_saved_plans_snapshot_is_cut_to_what_is_named_and_says_what_it_leaves_out():
    """A catalog option's `url` is built from this instance's patch catalog address, so it names a
    mirror where one is configured, and no connection is granted that (the dispatcher says so of
    every refusal). The organization's name is in no other tool's answer. Both stay behind and
    `withheld` names them. Everything else the plan saved comes back as saved."""
    data = _plan()
    result = await TOOLS["get_patch_plan"].execute({"plan_id": PLAN, "page_size": 200}, AsyncMock(return_value=data))
    assert result["withheld"] == ["research", "sha256", "snapshot.organization", "snapshot.applications.options.url"]
    expected = copy.deepcopy(data["snapshot"])
    del expected["organization"]
    for application in expected["applications"]:
        for option in application["options"]:
            del option["url"]
    assert result["snapshot"] == expected
    assert [len(application["options"]) for application in result["snapshot"]["applications"]] == [2] * 5
    serialized = json.dumps(result)
    for withheld in ("patch-mirror-marker", "corp.example", "github.com", "Organization Marker"):
        assert withheld not in serialized
    # The tool says what it discloses: each kind of thing the snapshot holds is in its list.
    disclosed = set(TOOLS["get_patch_plan"].disclosure)
    assert {"application filter conditions", "corpus date and release", "connection identifiers and names"} <= disclosed


async def test_a_field_the_plan_route_gains_later_stays_out_until_it_is_reviewed():
    """At every level: the plan, its snapshot, and each record inside the snapshot."""
    data = {**_plan(), "aiSummary": "model text", "recommendations": [{"rank": 1}]}
    snapshot = data["snapshot"]
    snapshot.update({"jamfBaseUrl": "https://later-marker.example", "notes": {"later": "later-marker"}})
    snapshot["vulnerabilitySource"]["feedHost"] = "later-marker.example"
    snapshot["sources"][0]["baseUrl"] = "https://later-marker.example"
    snapshot["operatorReview"]["laterField"] = "later-marker"
    for application in snapshot["applications"]:
        application["laterField"] = "later-marker"
        application["versions"][0]["path"] = "/Applications/later-marker.app"
        application["options"][0]["mirror"] = "later-marker.example"
    result = await TOOLS["get_patch_plan"].execute({"plan_id": PLAN, "page_size": 200}, AsyncMock(return_value=data))
    assert "aiSummary" not in result and "recommendations" not in result
    assert "later" not in json.dumps(result)
    assert len(result["snapshot"]["applications"]) == 5 and result["snapshot"]["sources"][0]["connectionId"] == 3


async def test_a_plan_saved_in_an_older_or_an_unexpected_shape_is_read_without_error():
    """A snapshot is stored as it was built, so an older plan can lack keys a newer one has. What
    is there and named comes back; a value that is not the kind its place holds is left out."""
    sparse = {**_plan(), "snapshot": {"organization": "Organization Marker", "asOf": "2025-01-01T00:00:00+00:00"}}
    result = await TOOLS["get_patch_plan"].execute({"plan_id": PLAN}, AsyncMock(return_value=sparse))
    assert result["snapshot"] == {"asOf": "2025-01-01T00:00:00+00:00", "applications": []}
    assert result["applicationsPagination"] == {"page": 1, "pageSize": 50, "total": 0, "hasMore": False}

    odd = _plan()
    odd["snapshot"].update({"sources": "Jamf Pro at https://odd-marker.example", "vulnerabilitySource": None})
    odd["snapshot"]["operatorReview"] = ["odd-marker"]
    odd["snapshot"]["applications"][0]["options"] = {"url": "https://odd-marker.example"}
    odd["snapshot"]["applications"][1] = "odd-marker"
    result = await TOOLS["get_patch_plan"].execute({"plan_id": PLAN, "page_size": 200}, AsyncMock(return_value=odd))
    assert "odd-marker" not in json.dumps(result)
    assert (result["snapshot"]["sources"], result["snapshot"]["vulnerabilitySource"]) == (None, None)
    assert result["snapshot"]["operatorReview"] is None and result["snapshot"]["applications"][0]["options"] is None
    assert [application["name"] for application in result["snapshot"]["applications"]] == ["App 0", "App 2", "App 3", "App 4"]
    assert result["applicationsPagination"]["total"] == 4


async def test_saved_plans_and_the_attribute_registry_page_a_whole_list_answer():
    plans = [{"id": str(n), "title": f"Plan {n}", "researchStatus": "not_started"} for n in range(5)]
    request = AsyncMock(return_value=plans)
    result = await TOOLS["list_patch_plans"].execute({"page": 2, "page_size": 2}, request)
    assert result == {"items": plans[2:4], "page": 2, "pageSize": 2, "total": 5, "hasMore": True}
    request.assert_awaited_once_with("GET", "/api/application-patch-plans", params=None)

    registry = [{"key": f"ea:3:{n}", "label": f"Attribute {n}", "departed": n == 2} for n in range(3)]
    request = AsyncMock(return_value=registry)
    result = await TOOLS["list_attributes"].execute({"page_size": 2}, request)
    assert result == {"items": registry[:2], "page": 1, "pageSize": 2, "total": 3, "hasMore": True}
    request.assert_awaited_once_with("GET", "/api/attributes", params=None)


def test_every_built_in_attribute_key_fits_the_key_the_attribute_tools_accept():
    keys = TypeAdapter(AttributeKey)
    for attribute in inventory_attributes(EffectivePolicy()):
        assert keys.validate_python(attribute.key) == attribute.key
    # `ea:3:1` is the shortest key the registry makes: six characters.
    for key in ("ea:3:1", "ea:1:1", "ea:3:12", "group:3:1", "group:2147483647:45", "group:3:-7", "ea:3:007", "ea:3:7.5"):
        assert keys.validate_python(key) == key
    for key in (
        *("field:", "field:..", "field:general..name", "field:general/name", "ea:0:12", "ea:3:", "ea:3:12/script"),
        *("ea:3:..", "ea:3:1 2", "ea:3:12\n", "ea:3:12%2Fscript", "ea:3:12?x=1", "ea:3:12#x", "script:3:12", "ea:3:é"),
    ):
        with pytest.raises(ValidationError):
            keys.validate_python(key)


BREAKDOWN = {
    "unparsed": 0,
    "noValue": 1,
    "notReported": 4,
    "total": 9,
    "otherValues": 2,
    "otherDevices": 3,
    "multiValued": False,
    "unique": False,
    "distinctCount": 5,
}


async def test_every_key_the_registry_lists_is_one_both_attribute_readers_take_as_written():
    """The round trip: a key `list_attributes` returns is the key the two readers are called with."""
    registry = [{"key": key} for key in ("ea:3:1", "ea:1:1", "group:3:1", "field:general.name", "ea:2147483647:12")]
    listed = await TOOLS["list_attributes"].execute({}, AsyncMock(return_value=registry))
    assert len(listed["items"]) == 5
    for row in listed["items"]:
        for name, answer in (("get_attribute_breakdown", {**BREAKDOWN, "rows": []}), ("get_attribute_history", {"days": []})):
            request = AsyncMock(return_value=answer)
            await TOOLS[name].execute({"key": row["key"]}, request)
            assert request.await_args.args == ("GET", f"/api/attributes/{row['key']}/{name.removeprefix('get_attribute_')}")


async def test_the_attribute_registry_is_paged_in_one_order_however_the_route_orders_its_groups():
    """The route orders built-in fields and extension attributes and leaves groups as the database
    returns them. Two pages are two reads, so the tool pages a fixed order: no row is skipped or
    repeated when the second read returns the groups another way round."""
    ordered = [{"key": "field:general.name"}, {"key": "ea:3:12"}]
    groups = [{"key": f"group:3:{n}"} for n in (7, 2, 9, 4)]
    first = await TOOLS["list_attributes"].execute({"page": 1, "page_size": 3}, AsyncMock(return_value=ordered + groups))
    second = await TOOLS["list_attributes"].execute({"page": 2, "page_size": 3}, AsyncMock(return_value=ordered + groups[::-1]))
    keys = [row["key"] for row in first["items"] + second["items"]]
    assert keys == sorted(row["key"] for row in ordered + groups)
    assert (first["hasMore"], second["hasMore"], second["total"]) == (True, False, 6)


async def test_a_breakdown_holds_no_more_rows_than_its_limit_and_pages_the_rest():
    """The route returns every configured choice of a pop-up attribute, and every range, whatever
    `limit` is: 201 choices are 201 rows. The tool pages them, `limit` to a page, and keeps the
    counts beside them whole on every page."""
    rows = [{"value": f"choice {n:03d}", "count": 201 - n} for n in range(201)]
    request = AsyncMock(return_value={**BREAKDOWN, "rows": rows})
    first = await TOOLS["get_attribute_breakdown"].execute({"key": "ea:3:1", "limit": 200}, request)
    request.assert_awaited_once_with("GET", "/api/attributes/ea:3:1/breakdown", params={"exact": False, "limit": 200})
    assert first["rows"] == rows[:200]
    assert first["rowsPagination"] == {"page": 1, "pageSize": 200, "total": 201, "hasMore": True}
    second = await TOOLS["get_attribute_breakdown"].execute({"key": "ea:3:1", "limit": 200, "page": 2}, request)
    assert request.await_args.kwargs == {"params": {"exact": False, "limit": 200}}  # `page` is the tool's own.
    assert second["rows"] == rows[200:]
    assert second["rowsPagination"] == {"page": 2, "pageSize": 200, "total": 201, "hasMore": False}
    for page in (first, second):
        assert {key: page[key] for key in BREAKDOWN} == BREAKDOWN

    # The default limit bounds a page the same way, and a page past the end is empty, not an error.
    default = await TOOLS["get_attribute_breakdown"].execute({"key": "ea:3:1"}, request)
    assert len(default["rows"]) == 25 and default["rowsPagination"]["hasMore"] is True
    past = await TOOLS["get_attribute_breakdown"].execute({"key": "ea:3:1", "page": 10}, request)
    assert past["rows"] == [] and past["rowsPagination"] == {"page": 10, "pageSize": 25, "total": 201, "hasMore": False}

    # An answer within the limit is one page, and the route is asked what the caller asked.
    few = AsyncMock(return_value={**BREAKDOWN, "rows": rows[:3]})
    whole = await TOOLS["get_attribute_breakdown"].execute({"key": "field:hardware.model"}, few)
    few.assert_awaited_once_with("GET", "/api/attributes/field:hardware.model/breakdown", params={"exact": False, "limit": 25})
    assert whole == {**BREAKDOWN, "rows": rows[:3], "rowsPagination": {"page": 1, "pageSize": 25, "total": 3, "hasMore": False}}
    one = AsyncMock(return_value={**BREAKDOWN, "rows": rows[:3]})
    await TOOLS["get_attribute_breakdown"].execute({"key": "ea:3:12", "connection_id": 3, "exact": True, "limit": 200}, one)
    one.assert_awaited_once_with(
        "GET", "/api/attributes/ea:3:12/breakdown", params={"exact": True, "limit": 200, "deviceScope": SCOPE_3}
    )


def _group_row(n: int) -> dict:
    """One row of the group list as the route answers it (`GroupOut`)."""
    return {
        "mdmConnectionId": 3,
        "id": str(n),
        "name": f"Group {n}",
        "smartGroup": True,
        "siteId": None,
        "members": n,
        "notMembers": 4,
        "unknown": 1,
        "criteriaCount": 2,
        "lastDefinitionChange": "2026-11-01T00:00:00+00:00",
        "departedAt": None,
        "costRank": n + 1,
    }


async def test_a_breakdown_of_a_withheld_attribute_says_its_other_counts_are_not_counted():
    """For an identifier or personal attribute the route returns no values and counts none as
    "other": its zeros beside `distinctCount: 4` would read as no other values. The tool answers
    null for the two, and leaves them as counted for an attribute whose values are shown."""
    withheld = {**BREAKDOWN, "rows": [], "unique": True, "distinctCount": 4, "otherValues": 0, "otherDevices": 0}
    result = await TOOLS["get_attribute_breakdown"].execute(
        {"key": "field:hardware.serialNumber"}, AsyncMock(return_value=withheld)
    )
    assert (result["rows"], result["unique"], result["distinctCount"]) == ([], True, 4)
    assert (result["otherValues"], result["otherDevices"]) == (None, None)
    assert result["rowsPagination"] == {"page": 1, "pageSize": 25, "total": 0, "hasMore": False}
    assert withheld["otherValues"] == 0  # The route's answer is not mutated.

    shown = {**BREAKDOWN, "rows": [{"value": "MacBookPro18,3", "count": 5}], "otherValues": 0, "otherDevices": 0}
    result = await TOOLS["get_attribute_breakdown"].execute({"key": "field:hardware.model"}, AsyncMock(return_value=shown))
    assert (result["unique"], result["otherValues"], result["otherDevices"]) == (False, 0, 0)
    description = TOOLS["get_attribute_breakdown"].description
    assert "unique is true" in description and "otherValues and otherDevices are null" in description


async def test_groups_are_counted_for_the_fleet_or_one_connection_and_paged():
    groups = {"items": [_group_row(n) for n in range(3)], "total": 3}
    request = AsyncMock(return_value=groups)
    result = await TOOLS["list_groups"].execute({"connection_id": 3, "page": 2, "page_size": 2}, request)
    kept = {key: value for key, value in _group_row(2).items() if key != "costRank"}
    assert result == {"items": [kept], "page": 2, "pageSize": 2, "total": 3, "hasMore": False}
    request.assert_awaited_once_with("GET", "/api/groups", params={"deviceScope": SCOPE_3})
    request.reset_mock()
    await TOOLS["list_groups"].execute({}, request)
    request.assert_awaited_once_with("GET", "/api/groups", params=None)


async def test_a_group_row_is_an_allowlist_without_the_advisory_cost_rank():
    """`costRank` is a smart group's place in an advisory ordering. The cost page serves that
    ordering with the heuristic's name and a caveat, because a consumer that never opens the page
    would quote it as a measurement. A list row carries neither, so the rank stays in the product,
    and so does a field the route gains later."""
    rows = [{**_group_row(n), "laterField": "later-marker"} for n in range(2)]
    result = await TOOLS["list_groups"].execute({}, AsyncMock(return_value={"items": rows, "total": 2}))
    assert [set(row) for row in result["items"]] == [set(_group_row(0)) - {"costRank"}] * 2
    assert "costRank" not in json.dumps(result) and "later" not in json.dumps(result)
    assert not any("cost" in field for field in TOOLS["list_groups"].disclosure)
    # Every field of the route's row is either returned or the one left out: a new one fails here.
    from app.schemas.smart_groups import GroupOut

    served = {field.alias or name for name, field in GroupOut.model_fields.items()}
    assert served == set(_group_row(0))


async def test_group_detail_pages_criteria_and_definition_changes_and_keeps_the_three_counts():
    data = {
        "mdmConnectionId": 3,
        "id": "45",
        "kind": "smart",
        "membershipBasis": "last_inventory",
        "criteria": [{"name": f"Criterion {n}", "value": str(n)} for n in range(3)],
        "definitionChanges": ["2026-12-01T00:00:00Z", "2026-11-01T00:00:00Z", "2026-10-01T00:00:00Z"],
        "members": 4,
        "notMembers": 5,
        "unknown": 6,
    }
    request = AsyncMock(return_value=data)
    result = await TOOLS["get_group"].execute({"connection_id": 3, "group_id": "45", "page_size": 2}, request)
    request.assert_awaited_once_with("GET", "/api/groups/3/45", params=None)
    assert [row["name"] for row in result["criteria"]] == ["Criterion 0", "Criterion 1"]
    assert result["definitionChanges"] == data["definitionChanges"][:2]
    assert result["pagination"] == {
        "criteria": {"page": 1, "pageSize": 2, "total": 3, "hasMore": True},
        "definitionChanges": {"page": 1, "pageSize": 2, "total": 3, "hasMore": True},
    }
    assert (result["members"], result["notMembers"], result["unknown"]) == (4, 5, 6)  # Unknown is never folded into a count.
    assert len(data["criteria"]) == 3


def _source(available: bool, state: str) -> dict:
    track = {"track": "browser/release", "available": available, "state": state, "sentence": "Jamf title 7AB names it."}
    return {"available": available, "state": state, "sentence": "Jamf title 7AB names it.", "ids": ["7AB"], "tracks": [track]}


async def test_patch_delay_apps_are_an_allowlist_without_the_feeds_host_or_any_sentence():
    data = {
        "feed": {
            "state": "stale",
            "sentence": "The copy from mirror.internal.example is old.",
            "asOf": "2026-12-01T05:00:00Z",
            "coverageSince": "2024-01-01",
            "until": "2026-11-30",
            "host": "mirror.internal.example",
            "detail": "/var/lib/looninspect/feed.json",
            "fromFile": True,
        },
        "apps": [
            {
                "app": f"app-{n}",
                "name": f"App {n}",
                "bundleIds": [f"com.example.app{n}"],
                "tracks": [{"track": "browser/release", "label": "Release", "default": True, "candidates": 9, "timeline": "v"}],
                "sources": {
                    "public": _source(True, "available"),
                    "jamf": _source(False, "no_title"),
                    "fleet": _source(False, "flag_off"),
                },
            }
            for n in range(3)
        ],
    }
    request = AsyncMock(return_value=data)
    result = await TOOLS["list_patch_delay_apps"].execute({"page": 2, "page_size": 2}, request)
    request.assert_awaited_once_with("GET", "/api/patch-policy/apps", params=None)
    assert result["feed"] == {
        "state": "stale",
        "asOf": "2026-12-01T05:00:00Z",
        "coverageSince": "2024-01-01",
        "until": "2026-11-30",
    }
    assert (result["page"], result["pageSize"], result["total"], result["hasMore"]) == (2, 2, 3, False)
    assert result["apps"] == [
        {
            "app": "app-2",
            "name": "App 2",
            "bundleIds": ["com.example.app2"],
            "tracks": [{"track": "browser/release", "label": "Release", "default": True}],
            "sources": {
                "public": {
                    "available": True,
                    "state": "available",
                    "tracks": [{"track": "browser/release", "available": True, "state": "available"}],
                },
                "jamf": {
                    "available": False,
                    "state": "no_title",
                    "tracks": [{"track": "browser/release", "available": False, "state": "no_title"}],
                },
                "fleet": {
                    "available": False,
                    "state": "flag_off",
                    "tracks": [{"track": "browser/release", "available": False, "state": "flag_off"}],
                },
            },
        }
    ]
    serialized = json.dumps(result)
    assert "mirror.internal.example" not in serialized and "/var/lib" not in serialized and "7AB" not in serialized


async def test_patch_delay_apps_keep_null_when_no_data_answers_rather_than_an_empty_list():
    request = AsyncMock(return_value={"feed": {"state": "tier_off", "sentence": "Sharing is off."}, "apps": None})
    result = await TOOLS["list_patch_delay_apps"].execute({}, request)
    assert result == {"feed": {"state": "tier_off", "asOf": None, "coverageSince": None, "until": None}, "apps": None}


def _walk(first: int, count: int, *, total: int, stop: str | None, run: str = "run-1", excluded: int = 2) -> dict:
    stops = ("0d", "7d", "never")
    return {
        "kind": "patch_policy_walk",
        "run_id": run,
        "inputs": {
            "app": "browser",
            "track": "browser/release",
            "timeline": {
                "source": "public",
                "ids": ["0AB"],
                "matched": 40,
                "unmatched": [],
                "other_track": 0,
                "other_track_versions": [],
                "other_channels": [],
                "in_reach": {"observations": 40, "unmatched": []},
            },
        },
        "exclusions": {
            "by_reason": {"rejected": excluded, "excluded_platform": 0},
            "cves": [
                {"cve_id": f"CVE-2098-{n:04d}", "reason": "rejected", "published": "2026-02-13", "detail": "Rejected by its CNA."}
                for n in range(excluded)
            ],
            "before_window_by_reason": {"rejected": 1},
        },
        "counts": {"in_window": total},
        "window": {"since": "2024-12-01", "until": "2026-11-30", "days": 730},
        "definitions": {"join": "How versions are joined."},
        "check": {"state": "matched", "detail": "The totals matched."},
        "policies": {
            name: {
                "stop": name,
                "exposed": 3,
                "exposure_days": 40,
                "installs": [{"date": "2026-01-02"}],
                "series": {"open": [0, 1]},
            }
            for name in stops
        },
        "cves": [
            {"cve_id": f"CVE-2099-{n:04d}", "outcomes": {name: {"exposure_days": 1} for name in stops}}
            for n in range(first, first + count)
        ],
        "cves_page": {"page": first // WALK_PAGE_SIZE + 1, "page_size": WALK_PAGE_SIZE, "pages": 3, "total": total},
        "intervals_for": stop,
    }


async def test_patch_delay_comparison_keeps_every_delays_totals_and_one_delays_daily_series():
    request = AsyncMock(return_value=_walk(0, 200, total=450, stop="7d"))
    result = await TOOLS["get_patch_delay_comparison"].execute(
        {
            "app": "browser",
            "track": "browser/release",
            "source": "jamf",
            "years": 3,
            "align": "common",
            "stop": "7d",
            "page_size": 2,
        },
        request,
    )
    request.assert_awaited_once_with(
        "GET",
        "/api/patch-policy/walk",
        params={
            **{"app": "browser", "track": "browser/release", "source": "jamf", "years": 3, "align": "common"},
            **{"stop": "7d", "calendar": "published", "page": 1},
        },
    )
    assert set(result["policies"]) == {"0d", "7d", "never"}
    assert all(row["exposed"] == 3 and row["exposure_days"] == 40 for row in result["policies"].values())
    assert "series" in result["policies"]["7d"] and "installs" in result["policies"]["7d"]
    for other in ("0d", "never"):
        assert "series" not in result["policies"][other] and "installs" not in result["policies"][other]
    assert (result["series_for"], result["intervals_for"]) == ("7d", "7d")
    assert result["inputs"] == _walk(0, 0, total=0, stop=None)["inputs"]  # Short lists are the route's own.
    assert [row["cve_id"] for row in result["cves"]] == ["CVE-2099-0000", "CVE-2099-0001"]
    assert set(result["cves"][0]["outcomes"]) == {"0d", "7d", "never"}  # A CVE's outcome at every delay stays.
    assert result["cvesPagination"] == {"page": 1, "pageSize": 2, "total": 450, "hasMore": True}
    assert "cves_page" not in result  # The route's own page of 200 would misdescribe this answer.
    assert (result["check"], result["definitions"], result["counts"]) == (
        {"state": "matched", "detail": "The totals matched."},
        {"join": "How versions are joined."},
        {"in_window": 450},
    )


async def test_patch_delay_comparison_names_a_source_left_out_of_the_common_window_by_its_state_word_alone():
    """`align=common` answers with each source it left out and the sentence the route refuses that
    source with. For Fleet that sentence quotes the last catalog check's failure."""
    walk = _walk(0, 2, total=2, stop=None)
    aligned = {
        "sources": ["public", "jamf"],
        "since": "2025-03-01",
        "until": "2026-11-30",
        "left_out": [
            {
                "source": "fleet",
                "reason": "fleet_catalog_not_read",
                "sentence": "The last check did not get an answer: No answer from api.github.com (proxy.internal.example:3128).",
            }
        ],
    }
    walk["window"] = {**walk["window"], "aligned": aligned}
    request = AsyncMock(return_value=walk)
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "align": "common"}, request)
    assert result["window"] == {
        **{"since": "2024-12-01", "until": "2026-11-30", "days": 730},
        "aligned": {
            **{"sources": ["public", "jamf"], "since": "2025-03-01", "until": "2026-11-30"},
            "left_out": [{"source": "fleet", "reason": "fleet_catalog_not_read"}],
        },
    }
    assert "proxy.internal.example" not in json.dumps(result)

    # A walk that is not cut to a common window has nothing to trim, and its window is the route's.
    result = await TOOLS["get_patch_delay_comparison"].execute(
        {"app": "browser"}, AsyncMock(return_value=_walk(0, 2, total=2, stop=None))
    )
    assert result["window"] == {"since": "2024-12-01", "until": "2026-11-30", "days": 730}


async def test_patch_delay_comparison_without_a_stop_returns_no_daily_series_and_says_so():
    request = AsyncMock(return_value=_walk(0, 3, total=3, stop=None))
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "calendar": "reference"}, request)
    # `reference` is the route with no calendar at all: the reference walk, named policies included.
    request.assert_awaited_once_with(
        "GET", "/api/patch-policy/walk", params={"app": "browser", "source": "public", "years": 2, "page": 1}
    )
    assert (result["series_for"], result["intervals_for"]) == (None, None)
    assert not any("series" in row or "installs" in row for row in result["policies"].values())
    assert result["cvesPagination"] == {"page": 1, "pageSize": 25, "total": 3, "hasMore": False}


async def test_patch_delay_comparison_reads_two_route_pages_when_its_own_page_spans_them():
    request = AsyncMock(side_effect=[_walk(0, 200, total=450, stop=None), _walk(200, 200, total=450, stop=None)])
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 7, "page_size": 30}, request)
    assert [call.kwargs["params"]["page"] for call in request.await_args_list] == [1, 2]
    assert [row["cve_id"] for row in result["cves"]] == [f"CVE-2099-{n:04d}" for n in range(180, 210)]
    assert result["cvesPagination"] == {"page": 7, "pageSize": 30, "total": 450, "hasMore": True}

    request = AsyncMock(return_value=_walk(400, 50, total=450, stop=None))
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 9, "page_size": 50}, request)
    request.assert_awaited_once()
    assert request.call_args.kwargs["params"]["page"] == 3  # Rows 400 to 449 are the route's third page.
    assert len(result["cves"]) == 50 and result["cvesPagination"]["hasMore"] is False

    request = AsyncMock(return_value=_walk(0, 190, total=190, stop=None))
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 7, "page_size": 30}, request)
    request.assert_awaited_once()  # The page runs past row 199, and the walk has no second route page to read.
    assert [row["cve_id"] for row in result["cves"]] == [f"CVE-2099-{n:04d}" for n in range(180, 190)]
    assert result["cvesPagination"] == {"page": 7, "pageSize": 30, "total": 190, "hasMore": False}

    request = AsyncMock(return_value=_walk(0, 200, total=450, stop=None))
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 4, "page_size": 50}, request)
    request.assert_awaited_once()  # Rows 150 to 199 end with the first route page.
    assert [row["cve_id"] for row in result["cves"]] == [f"CVE-2099-{n:04d}" for n in range(150, 200)]


async def test_patch_delay_comparison_pages_the_excluded_cves_beside_the_counted_ones():
    """The route answers every CVE it excluded on every page of the counted ones: 120 excluded are
    120 rows whatever the page is, and no argument narrows them. The tool pages both lists by the
    same `page` and `page_size`, so no answer holds more of either than a page, and it keeps the
    counts by reason whole."""
    route = _walk(0, 60, total=60, stop=None, excluded=120)
    request = AsyncMock(return_value=route)
    first = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page_size": 50}, request)
    assert [row["cve_id"] for row in first["exclusions"]["cves"]] == [f"CVE-2098-{n:04d}" for n in range(50)]
    assert first["exclusions"]["cvesPagination"] == {"page": 1, "pageSize": 50, "total": 120, "hasMore": True}
    assert first["cvesPagination"] == {"page": 1, "pageSize": 50, "total": 60, "hasMore": True}
    assert first["exclusions"]["by_reason"] == {"rejected": 120, "excluded_platform": 0}
    assert first["exclusions"]["before_window_by_reason"] == {"rejected": 1}

    # The counted rows end on page 2. The excluded ones go on to page 3, which the route still answers.
    third = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 3, "page_size": 50}, request)
    assert third["cves"] == [] and third["cvesPagination"] == {"page": 3, "pageSize": 50, "total": 60, "hasMore": False}
    assert [row["cve_id"] for row in third["exclusions"]["cves"]] == [f"CVE-2098-{n:04d}" for n in range(100, 120)]
    assert third["exclusions"]["cvesPagination"] == {"page": 3, "pageSize": 50, "total": 120, "hasMore": False}

    one = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page_size": 1}, request)
    assert (len(one["cves"]), len(one["exclusions"]["cves"])) == (1, 1)
    assert len(route["exclusions"]["cves"]) == 120  # The route's answer is not mutated.


async def test_patch_delay_comparison_cuts_each_list_of_versions_and_counts_what_it_cut():
    """A Jamf or Fleet catalog can hold thousands of versions the track does not. The route lists
    them whole in `inputs.timeline`. The tool shows the first fifty of each list and counts the
    rest beside it, and a list within fifty is the route's own."""
    route = _walk(0, 3, total=3, stop=None)
    timeline = route["inputs"]["timeline"]
    timeline["unmatched"] = [f"1.0.{n}" for n in range(120)]
    timeline["in_reach"]["unmatched"] = [f"2.0.{n}" for n in range(51)]
    timeline["other_track_versions"] = [f"3.0.{n}" for n in range(50)]
    timeline["other_channels"] = [{"id": "beta", "label": "Beta", "count": 70, "versions": [f"4.0.{n}" for n in range(70)]}]
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser"}, AsyncMock(return_value=route))
    cut = result["inputs"]["timeline"]
    assert (cut["unmatched"], cut["unmatched_total"]) == ([f"1.0.{n}" for n in range(50)], 120)
    assert (cut["in_reach"]["unmatched"], cut["in_reach"]["unmatched_total"]) == ([f"2.0.{n}" for n in range(50)], 51)
    assert cut["other_track_versions"] == timeline["other_track_versions"] and "other_track_versions_total" not in cut
    assert (len(cut["other_channels"][0]["versions"]), cut["other_channels"][0]["versions_total"]) == (50, 70)
    assert (cut["ids"], cut["matched"], cut["in_reach"]["observations"]) == (["0AB"], 40, 40)
    assert result["inputs"]["app"] == "browser" and len(timeline["unmatched"]) == 120  # Not mutated.


def test_the_delay_comparison_takes_no_page_the_route_refuses():
    """The route answers `WALK_PAGES` pages of `WALK_PAGE_SIZE` rows and refuses a later one with
    422, which would reach the caller as the general sentence about arguments. The tool's last page
    ends where the route's does."""
    page = inspect.signature(patch_policy.patch_policy_walk).parameters["page"].default
    assert next(bound.le for bound in page.metadata if hasattr(bound, "le")) == WALK_PAGES
    schema = PatchDelayComparison.model_json_schema()["properties"]
    assert schema["page"]["maximum"] == WALK_PAGES * WALK_PAGE_SIZE // WALK_ROWS == 40_000
    assert schema["page_size"]["maximum"] == WALK_ROWS
    for size in (1, 7, 25, 49, WALK_ROWS):
        last_row = schema["page"]["maximum"] * size  # The row after the last one the last page can hold.
        assert (last_row - 1) // WALK_PAGE_SIZE + 1 <= WALK_PAGES


async def test_the_delay_comparisons_last_page_is_one_the_route_answers():
    request = AsyncMock(return_value=_walk(0, 0, total=8, stop=None))
    result = await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 40_000, "page_size": 50}, request)
    request.assert_awaited_once()
    assert request.call_args.kwargs["params"]["page"] == WALK_PAGES
    assert result["cves"] == [] and result["cvesPagination"] == {"page": 40_000, "pageSize": 50, "total": 8, "hasMore": False}


async def test_patch_delay_comparison_refuses_a_page_joined_from_two_different_walks():
    request = AsyncMock(side_effect=[_walk(0, 200, total=450, stop=None), _walk(200, 200, total=450, stop=None, run="run-2")])
    with pytest.raises(APIError) as refused:
        await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 7, "page_size": 30}, request)
    assert refused.value.status == 409
    assert "changed while this page was read" in str(refused.value)


FROZEN_DOCUMENT = Path(__file__).parent / "fixtures" / "patch_policy" / "frozen_check.patch_walk-2.json"


def _result_bytes(data: dict) -> int:
    """A tool's answer as the runtime measures it against `MAX_RESULT_BYTES`."""
    result = {"organizationId": str(uuid4()), "retrievedAt": "2026-12-15T00:00:00.000000+00:00", "data": data}
    return len(json.dumps(result, ensure_ascii=True, separators=(",", ":")).encode())


@pytest.mark.parametrize("calendar", ["reference", "published", "complete"])
async def test_the_delay_comparison_reads_the_walk_as_the_route_serves_it_and_its_largest_page_fits_a_result(calendar):
    """`_walk` above is this file's sketch of the route's answer. This one is the answer: one track
    of the repository's frozen document, walked and served by the route's own code and serialized
    by its response model."""
    document = json.loads(FROZEN_DOCUMENT.read_text())
    timeline = timelines.public(document, "browser", "browser/release")
    walked = await views._walked(
        document,
        app="browser",
        track="browser/release",
        timeline=timeline,
        years=3,
        calendar=None if calendar == "reference" else calendar,
    )
    served = views.served(walked, timeline, check={"state": "matched", "detail": "."}, stop="7d", page=1)
    route = json.loads(PatchPolicyWalkOut.model_validate(served).model_dump_json(by_alias=True))
    assert route["cves"] and len(route["cves"]) < 25  # A handful of CVEs: every row is on the first page.
    arguments = {"app": "browser", "years": 3, "calendar": calendar, "stop": "7d"}
    result = await TOOLS["get_patch_delay_comparison"].execute(arguments, AsyncMock(return_value=route))

    # Every row and every delay's totals, in under half the bytes: the other delays' daily series are the rest.
    assert result["cves"] == route["cves"]
    assert _result_bytes(result) < _result_bytes(route) / 2
    assert list(result["policies"]) == list(route["policies"])
    for name, outcome in route["policies"].items():
        kept = result["policies"][name]
        if name == "7d":
            assert kept == outcome and kept["series"] and kept["installs"]
        else:
            assert kept == {key: value for key, value in outcome.items() if key not in ("series", "installs")}
            assert kept["exposure_days"] == outcome["exposure_days"]
    untouched = ("inputs", "window", "counts", "definitions", "clocks", "check", "policy_refusals")
    assert {key: result[key] for key in untouched} == {key: route[key] for key in untouched}
    # This track excludes two CVEs, so the one page holds them all, as the route lists them.
    excluded = route["exclusions"]["cves"]
    assert excluded and result["exclusions"] == {
        **route["exclusions"],
        "cvesPagination": {"page": 1, "pageSize": 25, "total": len(excluded), "hasMore": False},
    }
    assert (result["series_for"], result["intervals_for"], result["run_id"]) == ("7d", "7d", route["run_id"])

    # The largest page the tool accepts fits a result: every counted row as large as the largest
    # this walk has, a full page of excluded rows out of 1,500, and 1,500 unmatched versions.
    largest = max(route["cves"], key=lambda row: len(json.dumps(row)))
    full = copy.deepcopy({**route, "cves": [largest] * 50, "cves_page": {**route["cves_page"], "total": 50, "pages": 1}})
    full["exclusions"]["cves"] = [max(excluded, key=lambda row: len(json.dumps(row)))] * 1500
    full["inputs"]["timeline"]["unmatched"] = [f"100.0.{n}.0" for n in range(1500)]
    assert _result_bytes(full["exclusions"]) > server.MAX_RESULT_BYTES  # The route's list alone is past the cap.
    result = await TOOLS["get_patch_delay_comparison"].execute({**arguments, "page_size": 50}, AsyncMock(return_value=full))
    assert (len(result["cves"]), len(result["exclusions"]["cves"])) == (50, 50)
    assert result["exclusions"]["cvesPagination"] == {"page": 1, "pageSize": 50, "total": 1500, "hasMore": True}
    assert result["inputs"]["timeline"]["unmatched_total"] == 1500
    assert _result_bytes(result) < server.MAX_RESULT_BYTES


async def test_the_delay_comparison_names_no_series_for_a_policy_the_walk_refused():
    """A policy definition the walk cannot run on the data is in `policy_refusals`, never in
    `policies`, while the route's `intervals_for` still names it. No series is in the answer then
    and no CVE row carries intervals for it, so `series_for` and `intervals_for` are both null:
    neither names a policy the answer holds nothing for."""
    document = json.loads(FROZEN_DOCUMENT.read_text())
    # A document that names no source of KEV dates, and whose published totals say so too: the
    # walk holds a refused definition to the published check as it holds a walked one. It is
    # another document, so it has its own id: walks are remembered by the id of what they read.
    document["doc_id"] = f"{document['doc_id']}-without-kev"
    del document["sources"]["kev"]
    track = next(row for row in document["apps"] if row["app"] == "browser")["tracks"][0]
    track["check"]["3y"].update({"kev-only": {"refused": "kev_unknown"}, "30d-or-kev": {"refused": "kev_unknown"}})
    timeline = timelines.public(document, "browser", "browser/release")
    walked = await views._walked(document, app="browser", track="browser/release", timeline=timeline, years=3, calendar=None)
    assert set(walked["policy_refusals"]) == {"kev-only", "30d-or-kev"} and walked["check"]["state"] == "matched"
    for stop, held in (("kev-only", None), ("30d-or-kev", None), ("critical-only", "critical-only"), ("7d", "7d")):
        served = views.served(walked, timeline, check={"state": "matched", "detail": "."}, stop=stop, page=1)
        route = json.loads(PatchPolicyWalkOut.model_validate(served).model_dump_json(by_alias=True))
        assert route["intervals_for"] == stop
        arguments = {"app": "browser", "years": 3, "calendar": "reference", "stop": stop}
        result = await TOOLS["get_patch_delay_comparison"].execute(arguments, AsyncMock(return_value=route))
        assert (result["series_for"], result["intervals_for"]) == (held, held)
        assert [name for name, outcome in result["policies"].items() if "series" in outcome] == ([held] if held else [])
        with_intervals = {name for row in result["cves"] for name, outcome in row["outcomes"].items() if "intervals" in outcome}
        assert with_intervals <= ({held} if held else set())
        assert result["policy_refusals"] == route["policy_refusals"]
        assert "kev-only" not in result["policies"] and "30d-or-kev" not in result["policies"]


def test_the_delay_comparisons_stops_are_the_walks_own():
    assert typing.get_args(typing.get_args(PatchDelayComparison.model_fields["stop"].annotation)[0]) == POLICIES
    assert PatchDelayComparison(app="browser", calendar="reference", stop="kev-only").stop == "kev-only"


@pytest.mark.parametrize(
    ("name", "arguments", "status", "words"),
    [
        ("get_patch_delay_comparison", {"app": "browser"}, 409, "comparison is refused for this app, track, source or window"),
        ("get_patch_plan", {"plan_id": PLAN}, 404, "Check its identifier with list_patch_plans"),
        ("get_attribute_breakdown", {"key": "ea:3:12"}, 403, "Value charts may be off for this extension attribute"),
        ("get_attribute_history", {"key": "ea:3:12"}, 403, "Value charts may be off for this extension attribute"),
        ("get_attribute_breakdown", {"key": "ea:3:12"}, 404, "Check its key with list_attributes"),
        ("get_attribute_history", {"key": "group:3:45"}, 404, "Check its key with list_attributes"),
        ("get_group", {"connection_id": 3, "group_id": "45"}, 404, "Check both identifiers with list_groups"),
    ],
)
async def test_a_route_refusal_that_means_something_narrower_says_so_in_the_tools_words(name, arguments, status, words):
    """The dispatcher's sentence for a 409 is about runs and catalogs, and for a 403 about scopes.
    Neither is what these routes mean. The route's own text never reaches the client either way."""
    route_text = "mirror.internal.example refused the walk"
    request = AsyncMock(side_effect=APIError(status, route_text))
    with pytest.raises(APIError) as refused:
        await TOOLS[name].execute(arguments, request)
    assert refused.value.status == status
    assert words in str(refused.value) and route_text not in str(refused.value)


@pytest.mark.parametrize(
    "name", ["get_patch_delay_comparison", "get_patch_plan", "get_attribute_breakdown", "get_group", "list_groups"]
)
async def test_any_other_refusal_keeps_the_dispatchers_sentence(name):
    arguments = {
        "get_patch_delay_comparison": {"app": "browser"},
        "get_patch_plan": {"plan_id": PLAN},
        "get_attribute_breakdown": {"key": "ea:3:12"},
        "get_group": {"connection_id": 3, "group_id": "45"},
        "list_groups": {},
    }[name]
    busy = APIError(429, "The fleet API is busy. Wait before requesting the operation again.")
    request = AsyncMock(side_effect=busy)
    with pytest.raises(APIError) as refused:
        await TOOLS[name].execute(arguments, request)
    assert refused.value is busy


def _own_refusals_step() -> str:
    """Troubleshooting §29's step for the refusals these tools word themselves, as one line of text."""
    document = (Path(__file__).resolve().parents[2] / "docs" / "troubleshooting.md").read_text()
    marker = "12. **A patch plan, patch delay, attribute, group or device tool refuses in a sentence of its own.**"
    assert marker in document, "troubleshooting.md §29 has lost its step for these tools' own refusals"
    return " ".join(document.split(marker, 1)[1].split("\n13. **", 1)[0].split())


async def test_every_refusal_these_tools_word_has_its_line_in_the_step_through():
    """`docs/diagnosability.md` rule 4: the words ship with their step-through. Each of these tools
    is refused with every status the dispatcher words, and whatever it says in place of the
    dispatcher's sentence is looked for, by its opening sentence, in troubleshooting.md §29 step 12.
    A refusal reworded or added without its line fails here, and so does a line no tool says."""
    arguments = {
        "get_patch_plan": {"plan_id": PLAN},
        "get_patch_delay_comparison": {"app": "browser"},
        "get_attribute_breakdown": {"key": "ea:3:12"},
        "get_attribute_history": {"key": "ea:3:12"},
        "get_group": {"connection_id": 3, "group_id": "45"},
    }
    said = set()
    for name in PLAN_ATTRIBUTE_GROUP_TOOLS:
        for status in (400, 401, 403, 404, 409, 413, 422, 429, 500, 502):
            route = APIError(status, "the dispatcher's sentence")
            with pytest.raises(APIError) as refused:
                await TOOLS[name].execute(arguments.get(name, {}), AsyncMock(side_effect=route))
            if refused.value is not route:
                said.add(str(refused.value))
    # The one refusal that is the tool's alone: no route answered it.
    moved = AsyncMock(side_effect=[_walk(0, 200, total=450, stop=None), _walk(200, 200, total=450, stop=None, run="run-2")])
    with pytest.raises(APIError) as refused:
        await TOOLS["get_patch_delay_comparison"].execute({"app": "browser", "page": 7, "page_size": 30}, moved)
    said.add(str(refused.value))
    # Looking a Mac up by name refuses in three sentences of its own, also with no route refusing.
    for name, found in (
        ("syn-sal-05", _devices()),
        ("loaner", _devices((3, "loaner", "SYNLOAN01"), (4, "LOANER", "SYNLOAN02"))),
        ("mac", _devices(total=1001)),
    ):
        with pytest.raises(APIError) as refused:
            await TOOLS["get_device"].execute({"name": name}, AsyncMock(return_value=found))
        said.add(str(refused.value))

    openings = {sentence.split(". ", 1)[0].rstrip(".") + "." for sentence in said}
    assert len(openings) == len(said) == 9
    quoted = set(re.findall(r"(?<!\*)\*([^*]+)\*(?!\*)", _own_refusals_step()))
    assert quoted == openings, "troubleshooting.md §29 step 12 and the tools' own refusals no longer say the same"
