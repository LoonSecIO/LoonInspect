"""Jamf Platform Blueprints. Every response here uses a synthetic MockTransport."""

import json
from dataclasses import asdict
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import httpx
import pytest

from app.mdm.jamf import blueprints as bp

ENV = "ab100100-e071-4601-abe2-ceb0bc29a976"
ID = "9ba22f61-3054-4ae2-ace6-f0665d501bb0"
OTHER = "bb951004-e16c-427c-a710-947a52b09533"
GROUP_A = "1241b267-366d-4760-979a-1dc9a977b110"
GROUP_B = "f6eada82-ddb4-40fc-afc9-0ea908052385"
BASE = "/blueprints/v1/blueprints"
AUTH = "/auth/token"
SECRET = "mock-credential-do-not-cache"
TOKEN = "mock-blueprint-token"
RAW = "synthetic-body-must-not-escape"
CONFIG = {"region": "eu", "environment_id": ENV, "client_id": "integration", "client_secret": SECRET}
REPORT = {"failed": 0, "succeeded": 2, "pending": 1}
SUMMARY = {
    "id": ID,
    "name": "Managed settings",
    "deploymentState": {"state": "OUT_OF_DATE", "lastDeployment": {"started": "2026-01-01T00:00:00Z", "state": "SUCCEEDED"}},
    "description": RAW,
}
PAGE = {"results": [SUMMARY], "totalCount": 1}
EMPTY = {"results": [], "totalCount": 0}


def _detail(object_id=ID):
    return {
        **SUMMARY,
        "id": object_id,
        "scope": {"deviceGroups": [GROUP_B, GROUP_A], "ignored": RAW},
        "steps": [
            {
                "name": RAW,
                "activationPredicate": RAW,
                "components": [
                    {"identifier": "com.jamf.ddm-configuration-profile", "configuration": {"payloadContent": [RAW]}},
                    {"identifier": "com.jamf.ddm.sw-updates", "configuration": {"secret": RAW}},
                ],
            },
            {
                "components": [
                    {
                        "identifier": "com.jamf.ddm.custom-declarations",
                        "configuration": {
                            "declarations": [
                                {
                                    "type": "com.apple.asset.credential.userpassword",
                                    "kind": "ASSET",
                                    "channelType": "USER",
                                    "payload": {"Reference": RAW},
                                }
                            ]
                        },
                    },
                    {"identifier": "com.jamf.new", "configuration": {"nested": RAW}},
                ]
            },
        ],
    }


@pytest.fixture
def mock(monkeypatch):
    """Scripted response sequence. Check the allowed request surface on every call."""
    sent, replies = [], []
    original = httpx.AsyncClient

    def respond(request):
        assert request.url.scheme == "https" and request.url.host == "eu.api.jamfcloud.com"
        assert SECRET not in str(request.url)
        if request.url.path == AUTH:
            assert request.method == "POST"
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["client_credentials"],
                "client_id": ["integration"],
                "client_secret": [SECRET],
            }
            assert "authorization" not in request.headers and "x-environment-id" not in request.headers
        else:
            assert request.method == "GET" and request.url.path.startswith(BASE)
            assert request.headers["x-environment-id"] == ENV
            assert request.headers["authorization"].startswith("Bearer " + TOKEN)
            assert not request.content
        sent.append(request)
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(bp.asyncio, "sleep", AsyncMock())

    async def run(*responses, initial=None, **kwargs):
        replies.extend([initial or {"access_token": TOKEN, "expires_in": 900}, *responses])
        results = await bp.collect_blueprints(**{**CONFIG, **kwargs})
        assert not replies
        wire = json.dumps([asdict(result) for result in results])
        for marker in (SECRET, TOKEN, RAW):
            assert marker not in wire
        return results

    return sent, run


async def test_paging_isolated_auth_and_separate_status(mock):
    sent, run = mock
    heartbeat = AsyncMock()
    definitions, reports = await run(
        {**PAGE, "totalCount": 2, "page": 0, "hasNext": True},
        {"results": [{**SUMMARY, "id": OTHER}], "totalCount": 2, "page": 1, "hasNext": False},
        _detail(),
        {**REPORT, "extra": RAW},
        _detail(OTHER),
        REPORT,
        between_waves=heartbeat,
    )
    assert [r.url.path for r in sent] == [
        AUTH,
        BASE,
        BASE,
        f"{BASE}/{ID}",
        f"{BASE}/{ID}/report",
        f"{BASE}/{OTHER}",
        f"{BASE}/{OTHER}/report",
    ]
    assert [r.url.params["page"] for r in sent[1:3]] == ["0", "1"]
    assert heartbeat.await_count >= 2
    assert [definitions.kind, reports.kind] == ["blueprint", "blueprint_status"]
    assert definitions.discovered == reports.discovered == 2
    assert definitions.state == reports.state == "complete"
    assert [o.id for o in definitions.objects] == [ID, OTHER]
    obj = definitions.objects[0]
    assert obj.fields["deviceGroups"] == [GROUP_A, GROUP_B]
    assert [step["conditional"] for step in obj.fields["steps"]] == [True, False]
    components = [item for step in obj.fields["steps"] for item in step["components"]]
    assert [item["kind"] for item in components] == ["legacy_profile", "declarative", "declarative", "unknown"]
    assert components[2]["declarations"] == [
        {"type": "com.apple.asset.credential.userpassword", "channelType": "USER", "kind": "ASSET"}
    ]
    assert reports.objects[0].fields == {
        "deploymentState": "OUT_OF_DATE",
        "lastDeployment": {"state": "SUCCEEDED", "started": "2026-01-01T00:00:00+00:00"},
        **REPORT,
    }


def test_group_order_is_quiet_step_order_and_activation_changes_are_observable():
    raw = _detail()
    first = bp._definition(raw, ID)
    raw["scope"]["deviceGroups"].reverse()
    assert bp._definition(raw, ID) == first
    raw["steps"][0]["activationPredicate"] += " conditional change"
    changed = bp._definition(raw, ID)
    assert first.fields["activationDigest"] != changed.fields["activationDigest"]
    assert first.fields["steps"] == changed.fields["steps"]
    raw["steps"].reverse()
    assert first.fields["steps"] != bp._definition(raw, ID).fields["steps"]


@pytest.mark.parametrize("settings", [{"region": "bad.example"}, {"environment_id": "wrong"}, {"client_secret": ""}])
async def test_incomplete_integration_never_dials(mock, settings):
    sent, _ = mock
    results = await bp.collect_blueprints(**{**CONFIG, **settings})
    assert all(r.state == "unavailable" and r.discovered is None for r in results)
    assert sent == []


@pytest.mark.parametrize("status, expected", [(403, "inaccessible"), (404, "unavailable"), (501, "unsupported"), (302, "failed")])
async def test_discovery_failure_never_looks_empty_or_follows_redirects(mock, status, expected):
    sent, run = mock
    results = await run(httpx.Response(status, text=RAW, headers={"Location": "https://elsewhere.invalid/"}))
    assert all(r.state == expected and not r.objects and r.discovered is None and r.reason for r in results)
    assert len(sent) == 2


async def test_correctly_empty(mock):
    _, run = mock
    results = await run(EMPTY)
    assert all(r.state == "complete" and r.discovered == 0 and not r.objects and r.reason is None for r in results)


@pytest.mark.parametrize("second", [{"results": [], "totalCount": 2}, {**PAGE, "totalCount": 2}, PAGE, httpx.Response(404)])
async def test_inconsistent_or_interrupted_paging_preserves_valid_observations(mock, second):
    _, run = mock
    results = await run({**PAGE, "totalCount": 2}, second, _detail(), REPORT)
    assert all(r.state == "partial" and r.reason and [o.id for o in r.objects] == [ID] for r in results)


@pytest.mark.parametrize("report", [httpx.Response(404), httpx.Response(403), {}, {**REPORT, "failed": False}])
async def test_report_failure_does_not_invalidate_definition(mock, report):
    _, run = mock
    definitions, reports = await run(PAGE, _detail(), report)
    assert definitions.state == "complete" and len(definitions.objects) == 1
    assert reports.state != "complete" and reports.discovered == 1 and reports.reason and reports.objects == []


@pytest.mark.parametrize("detail", [_detail(OTHER), {"id": ID}, httpx.Response(403), httpx.Response(200, text=RAW)])
async def test_unreadable_or_wrong_definition_has_independent_coverage(mock, detail):
    _, run = mock
    definitions, reports = await run(PAGE, detail, REPORT)
    assert definitions.state != "complete" and definitions.reason and not definitions.objects
    assert reports.state == "complete" and reports.objects[0].fields["succeeded"] == 2


async def test_paths_only_accept_uuid_identifiers(mock):
    sent, run = mock
    results = await run({"totalCount": 1, "results": [{"id": "../other"}]})
    assert all(r.state == "failed" and r.discovered is None for r in results)
    assert [r.url.path for r in sent] == [AUTH, BASE]


async def test_401_replaces_token_once(mock):
    sent, run = mock
    results = await run(httpx.Response(401), {"access_token": TOKEN + "-fresh", "expires_in": 600}, EMPTY)
    assert all(r.state == "complete" for r in results)
    assert [r.url.path for r in sent] == [AUTH, BASE, AUTH, BASE]
    assert sent[-1].headers["Authorization"] == "Bearer " + TOKEN + "-fresh"


async def test_expiry_replaces_token_before_following_read(mock, monkeypatch):
    sent, run = mock
    ticks = iter([0, 0, 901, 901, 902])
    from types import SimpleNamespace

    monkeypatch.setattr(bp, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    await run(PAGE, {"access_token": TOKEN + "-fresh", "expires_in": 900}, _detail(), REPORT)
    assert [r.url.path for r in sent] == [AUTH, BASE, AUTH, f"{BASE}/{ID}", f"{BASE}/{ID}/report"]


async def test_sign_in_refusal_and_retry_bounds(mock):
    sent, run = mock
    failed = await run(initial=httpx.Response(400, text=RAW))
    assert all(r.state == "inaccessible" and "integration" in r.reason for r in failed)
    assert len(sent) == 1
    failed = await run(httpx.Response(401), {"access_token": TOKEN, "expires_in": 900}, httpx.Response(401))
    assert all(r.state == "inaccessible" for r in failed)
    assert len(sent) == 5


async def test_retry_limits_and_diagnostics(mock):
    sent, run = mock
    results = await run(
        httpx.Response(429, headers={"Retry-After": "2"}),
        httpx.Response(503, headers={"Retry-After": "600"}),
        httpx.ConnectError(RAW),
    )
    assert all(r.state == "failed" and r.reason for r in results)
    assert len(sent) == 4
    assert [call.args[0] for call in bp.asyncio.sleep.await_args_list] == [2, 30]


async def test_heartbeat_loss_stops_the_sweep(mock):
    sent, _ = mock
    with pytest.raises(RuntimeError, match="run reclaimed"):
        await bp.collect_blueprints(**CONFIG, between_waves=AsyncMock(side_effect=RuntimeError("run reclaimed")))
    assert not sent


async def test_denied_refresh_stops_later_reads_and_keeps_finished_records(mock):
    sent, run = mock
    definitions, reports = await run(
        {"results": [SUMMARY, {**SUMMARY, "id": OTHER}], "totalCount": 2},
        _detail(),
        REPORT,
        httpx.Response(401),
        httpx.Response(403, text=RAW),
    )
    assert sent[-1].url.path == AUTH
    for result in (definitions, reports):
        assert result.state == "partial" and result.discovered == 2
        assert [obj.id for obj in result.objects] == [ID]
        assert "expiry" in result.reason


async def test_gateway_reset_and_overloaded_report_are_independent(mock, monkeypatch):
    _, run = mock
    monkeypatch.setattr(bp.time, "time", lambda: 100)
    definitions, reports = await run(
        httpx.Response(429, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "103"}),
        PAGE,
        _detail(),
        *[httpx.Response(429, headers={"Retry-After": "1"}) for _ in range(3)],
    )
    assert [call.args[0] for call in bp.asyncio.sleep.await_args_list] == [3, 1, 1]
    assert definitions.state == "complete"
    assert reports.state == "failed" and "limiting" in reports.reason


async def test_oversize_detail_does_not_erase_other_coverage(mock, monkeypatch):
    _, run = mock
    monkeypatch.setattr(bp, "_MAX_BYTES", 512)
    definitions, reports = await run(PAGE, httpx.Response(200, content=RAW * 30), REPORT)
    assert definitions.state == "failed" and definitions.objects == []
    assert reports.state == "complete"


@pytest.mark.parametrize("body", [{"access_token": TOKEN}, {"access_token": "bad\nvalue", "expires_in": 900}, {"error": RAW}])
async def test_malformed_sign_in_is_not_replayed(mock, body):
    sent, run = mock
    results = await run(initial=body)
    assert len(sent) == 1
    assert all(r.state == "inaccessible" and r.discovered is None for r in results)
