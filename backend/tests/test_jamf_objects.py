"""Synthetic Jamf responses only. No credential, tenant or database is required."""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
import pytest

from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.objects import collect_profiles, collect_scripts
from app.mdm.jamf.privileges import TRACKING_PRIVILEGES, privilege_names
from app.mdm.tracked_types import CollectionResult, TrackedObject

_PROFILES = "/JSSResource/osxconfigurationprofiles"
_SCRIPTS = "/api/v1/scripts"
_MARKER = "synthetic-sensitive-value"


@asynccontextmanager
async def _mock(read):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/oauth/token":
            assert request.method == "POST"
            return httpx.Response(200, json={"access_token": "test-token", "expires_in": 300})
        assert request.method == "GET"
        assert request.headers["Accept"] == "application/json"
        assert request.headers["Authorization"] == "Bearer test-token"
        return read(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        yield JamfClient("https://jamf.example.invalid", "test", "fixture"), http


def _profiles(*rows: dict) -> httpx.Response:
    return httpx.Response(200, json={"os_x_configuration_profiles": rows})


def _scope(**changes) -> httpx.Response:
    data = {
        "all_computers": False,
        "computer_groups": [{"id": 8, "name": _MARKER}, {"id": 5}, {"id": 8}],
        "computers": [{"id": "003", "name": _MARKER}],
        "limitations": {"users": [{"id": 45, "name": _MARKER}], "network_segments": [{"id": 22}]},
        "exclusions": {"computer_groups": [{"id": 10}]},
        **changes,
    }
    return httpx.Response(200, json={"os_x_configuration_profile": {"scope": data, "general": {"payloads": _MARKER}}})


def _scripts(*rows: dict, total: int | None = None) -> httpx.Response:
    return httpx.Response(200, json={"results": rows, "totalCount": len(rows) if total is None else total})


def test_tracking_read_privileges_are_opt_in():
    optional = {p.name for p in TRACKING_PRIVILEGES}
    assert optional == {"Read macOS Configuration Profiles", "Read Scripts"}
    assert optional.isdisjoint(privilege_names())


async def test_disabled_profile_reads_and_types_only_never_fetch_a_profile():
    calls = []

    def read(request):
        calls.append(request.url.path)
        assert request.url.path == _PROFILES
        return _profiles({"id": 12, "name": "Example", "payloads": _MARKER})

    async with _mock(read) as (client, http):
        assert await collect_profiles(client, http, scope=False, payload_types=False) == []
        assert client.request_count == 0
        (types,) = await collect_profiles(client, http, scope=False, payload_types=True)
    assert calls == [_PROFILES]
    assert types.kind == "profile_types" and types.state == "unavailable"
    assert types.discovered == 1 and not types.objects
    assert _MARKER not in repr(types)


async def test_scope_only_uses_scope_subset_and_canonical_ids():
    def read(request):
        if request.url.path == _PROFILES:
            return _profiles({"id": "001", "name": "Example"})
        assert request.url.path == f"{_PROFILES}/id/1/subset/Scope"
        return _scope()

    async with _mock(read) as (client, http):
        (result,) = await collect_profiles(client, http, scope=True, payload_types=False)
    assert result.state == "complete" and result.discovered == 1
    (obj,) = result.objects
    assert obj == TrackedObject(
        "1",
        "Example",
        {
            "allComputers": False,
            "targets": {"computers": ["3"], "computerGroups": ["5", "8"]},
            "limitations": {"networkSegments": ["22"]},
            "exclusions": {"computerGroups": ["10"]},
            "redacted": ["limitations.users"],
        },
    )
    assert _MARKER not in repr(result)


async def test_profile_scope_and_types_fail_independently():
    def read(request):
        if request.url.path == _PROFILES:
            return _profiles(
                {"id": 1, "name": "First", "payload_types": ["com.apple.wifi.managed", "com.apple.TCC", "com.apple.TCC"]},
                {"id": 2, "name": "Second", "payload_types": [f"<plist>{_MARKER}</plist>"]},
            )
        if request.url.path == f"{_PROFILES}/id/1/subset/Scope":
            return httpx.Response(403, text=_MARKER)
        assert request.url.path == f"{_PROFILES}/id/2/subset/Scope"
        return _scope()

    async with _mock(read) as (client, http):
        scopes, types = await collect_profiles(client, http, scope=True, payload_types=True)
    assert scopes.state == types.state == "partial"
    assert scopes.discovered == types.discovered == 2
    assert [item.id for item in scopes.objects] == ["2"]
    assert types.objects == [TrackedObject("1", "First", {"payloadTypes": ["com.apple.TCC", "com.apple.wifi.managed"]})]
    assert "Read macOS Configuration Profiles" in scopes.reason
    assert _MARKER not in repr((scopes, types))


@pytest.mark.parametrize(
    "status,state", [(401, "inaccessible"), (403, "inaccessible"), (404, "unavailable"), (405, "unsupported")]
)
async def test_read_failure_is_never_an_empty_result(status, state):
    async with _mock(lambda _: httpx.Response(status, text=_MARKER)) as (client, http):
        results = await collect_profiles(client, http, scope=True, payload_types=True)
        results.append(await collect_scripts(client, http))
    assert [r.kind for r in results] == ["profile_scope", "profile_types", "script"]
    assert all(r.state == state and r.reason and r.discovered is None for r in results)
    assert _MARKER not in repr(results)


async def test_empty_profile_and_script_lists_can_be_complete():
    async with _mock(lambda req: _profiles() if req.url.path == _PROFILES else _scripts()) as (client, http):
        results = await collect_profiles(client, http, scope=True, payload_types=True)
        results.append(await collect_scripts(client, http))
    assert len(results) == 3
    assert all(r.state == "complete" and r.discovered == 0 and not r.objects for r in results)


@pytest.mark.parametrize(
    "detail",
    [
        httpx.Response(200, json={}),
        httpx.Response(200, text="not JSON"),
        _scope(all_computers="false"),
        _scope(computer_groups=[{"name": "Missing ID"}]),
        _scope(exclusions=None),
    ],
)
async def test_truncated_scope_never_claims_complete(detail):
    async with _mock(lambda r: _profiles({"id": 1, "name": "Example"}) if r.url.path == _PROFILES else detail) as (client, http):
        (result,) = await collect_profiles(client, http, scope=True, payload_types=False)
    assert result.state == "failed" and not result.objects and result.discovered == 1


async def test_scripts_paginate_and_get_missing_detail_only():
    paths = []
    beats = []
    source = f"#!/bin/zsh -f\necho {_MARKER}"

    async def heartbeat():
        beats.append(True)

    def read(request):
        paths.append(request.url.path)
        if request.url.path == _SCRIPTS:
            assert request.url.params["sort"] == "id:asc" and request.url.params["page-size"] == "1"
            if request.url.params["page"] == "0":
                return _scripts({"id": "10", "name": "First", "scriptContents": ""}, total=2)
            assert request.url.params["page"] == "1"
            return _scripts({"id": 20, "name": "Second", "categoryId": "32"}, total=2)
        assert request.url.path == f"{_SCRIPTS}/20"
        return httpx.Response(
            200,
            json={
                "id": "20",
                "priority": "AFTER",
                "parameter4": "Label",
                "parameter3": _MARKER,
                "notes": _MARKER,
                "scriptContents": source,
            },
        )

    async with _mock(read) as (client, http):
        result = await collect_scripts(client, http, between_waves=heartbeat, page_size=1)
    assert paths == [_SCRIPTS, _SCRIPTS, f"{_SCRIPTS}/20"]
    assert len(beats) >= 3
    assert result.state == "complete" and result.discovered == 2
    first, second = result.objects
    assert first.source == "" and second.source == source
    assert second.fields == {
        "priority": "AFTER",
        "categoryId": "32",
        "parameterLabels": {"4": "Label"},
        "interpreter": "/bin/zsh",
    }
    assert _MARKER not in repr(result)


@pytest.mark.parametrize(
    "detail",
    [
        httpx.Response(200, json={"id": 2, "scriptContents": _MARKER}),
        httpx.Response(200, json={"id": 1, "scriptContents": None}),
        httpx.Response(200, json={"id": 1, "scriptContents": "bad\0text"}),
        httpx.Response(404, text=_MARKER),
        httpx.Response(403, text=_MARKER),
    ],
)
async def test_unreadable_script_keeps_metadata_and_explicitly_absent_source(detail):
    async with _mock(lambda r: _scripts({"id": "1", "name": "Example"}) if r.url.path == _SCRIPTS else detail) as (client, http):
        result = await collect_scripts(client, http)
    assert result.state == "partial" and result.reason
    assert result.objects == [TrackedObject("1", "Example", {"parameterLabels": {}}, None)]
    assert _MARKER not in repr(result)


async def test_bad_ids_never_reach_detail_requests_and_duplicates_have_no_winner():
    def read(request):
        assert request.url.path in (_PROFILES, _SCRIPTS)
        rows = [{"id": i, "name": "Example"} for i in ("../General", "1", 1, True, -10, None, "1/2")]
        return _profiles(*rows) if request.url.path == _PROFILES else _scripts(*rows)

    async with _mock(read) as (client, http):
        results = await collect_profiles(client, http, scope=True, payload_types=True)
        results.append(await collect_scripts(client, http))
    assert all(result.state == "failed" and not result.objects for result in results)


@pytest.mark.parametrize(
    "next_page",
    [
        _scripts({"id": 2, "name": "Moved"}, total=3),
        _scripts(total=2),
        httpx.Response(403, text=_MARKER),
        httpx.Response(200, json=[]),
    ],
)
async def test_interrupted_discovery_retains_partial_coverage(next_page):
    first = _scripts({"id": 1, "name": "First", "scriptContents": _MARKER}, total=2)
    async with _mock(lambda r: first if r.url.params["page"] == "0" else next_page) as (client, http):
        result = await collect_scripts(client, http, page_size=1)
    assert result.state == "partial" and result.discovered == 2 and result.reason
    assert [obj.id for obj in result.objects] == ["1"]
    assert _MARKER not in repr(result)


async def test_script_transport_retries_401_and_429():
    responses = iter([httpx.Response(401), httpx.Response(429, headers={"Retry-After": "0"}), _scripts()])
    async with _mock(lambda _: next(responses)) as (client, http):
        result = await collect_scripts(client, http)
    assert result == CollectionResult("script", "complete", [], 0)
    assert client.request_count == 5 and client.throttle.throttled_429 == 1


async def test_private_interpreter_path_and_arguments_never_become_metadata():
    source = f"#!/Users/{_MARKER}/bin/python3 --flag={_MARKER}"
    async with _mock(lambda _: _scripts({"id": 1, "name": "Example", "scriptContents": source})) as (client, http):
        result = await collect_scripts(client, http)
    assert _MARKER not in repr(result)
    assert result.objects[0].source == source


async def test_discovery_heartbeat_can_stop_detail_reads():
    calls = []

    def read(request):
        calls.append(request.url.path)
        return _profiles({"id": 8, "name": "One"})

    async def stop():
        raise RuntimeError("superseded")

    async with _mock(read) as (client, http):
        with pytest.raises(RuntimeError, match="superseded"):
            await collect_profiles(client, http, scope=True, payload_types=False, between_waves=stop)
    assert calls == [_PROFILES]
