"""An agent run's grant without a database (#1169): the routes and permissions a run may use, its
lifetime, who may start one, every check the sign-in makes from memory alone, the dispatcher's
entry, each way a run ends, and that nothing a network client can send is a grant.

The person who asks is a principal built here. The requests go to the whole application, sign-in
included, and none of them gets as far as a read of the database: `tests/test_run_grant_db.py`
runs the rest against Postgres with real sessions. A run's id is the test's own. `run_question`
makes one of its own today, and the route that will start a run names one for both.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import secrets
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import HTTPException, Request
from starlette.routing import Route

from app.agent import bridge, run
from app.agent.bridge import AGENT_TOOLS
from app.core import audit as audit_log
from app.core import auth, run_grant
from app.core.auth import MCP_DISPATCH_MARKER, MFA_ENROLMENT_REQUIRED, Principal, authenticate
from app.core.config import settings
from app.core.context import Actor, set_actor
from app.core.logging import ContextFilter
from app.core.permissions import ROLE_PERMISSIONS, Permission
from app.core.run_grant import ROUTE_REFUSED, RUN_GRANT_KEY, RunGrant, RunRefused
from app.main import app
from app.mcp.access import resolve_grant
from app.mcp.dispatch import APIError, Dispatcher
from app.mcp.tools import TOOLS
from tests.agent.test_agent_run import SERIAL, TARGET, Api, Model, World, answer, asks, says, world  # noqa: F401

MARKER_KEY = "looninspect.mcp_dispatch"
# Written here as well as in the product: a route or a permission added to one and not the
# other fails, so neither list grows without a person reading the change.
ROUTES = """
    /api/alerts /api/applications /api/catalog /api/changes /api/devices /api/devices/{device_id}
    /api/devices/{device_id}/history /api/devices/{device_id}/history/point /api/evidence/report
    /api/mdm/connections /api/outbox /api/posture /api/posture/registry /api/runs /api/runs/{job_id}
    /api/runs/{job_id}/log /api/system/update-status /api/system/version /api/vulnerabilities/status
    /api/vulnerabilities/{vuln_id}
    """.split()  # noqa: SIM905 — twenty paths read better as words than as one quoted path a line
PERMISSIONS = "app:read audit:read connection:read destination:read device:read system:read vuln:read".split()  # noqa: SIM905
# Arguments for the tools that need them, so each tool makes every request it can make.
SAMPLES = {
    "get_device": [{"device_id": 7}, {"name": "mac-1"}],
    "get_device_history": [{"device_id": 7}],
    "get_device_history_point": [{"device_id": 7, "point": "2026-12-01T00:00:00Z"}],
    "get_application": [{"app_hash": "a" * 32}],
    "list_application_devices": [{"app_hash": "a" * 32}],
    "get_vulnerability": [{"finding_id": "CVE-2026-0001"}],
    "get_run": [{"job_id": "00000000-0000-4000-8000-000000000001"}],
    "get_run_log": [{"job_id": "00000000-0000-4000-8000-000000000001"}],
    "get_evidence_report": [{"connection_id": 1}],
}
# The request a person's browser made when it asked: what `Dispatcher.read` is handed as the asker.
ASKER = {
    "type": "http",
    "asgi": {"version": "3.0", "spec_version": "2.3"},
    "http_version": "1.1",
    "scheme": "https",
    "server": ("localhost", 443),
    "client": ("127.0.0.1", 50000),
    "method": "POST",
    "path": "/asked",
    "raw_path": b"/asked",
    "root_path": "",
    "query_string": b"",
    "headers": [(b"user-agent", b"run-grant-test"), (b"x-request-id", b"asked-1169")],
}


class Anything(dict):
    """An answer with every key, for a tool that reads its first answer to make a second request."""

    def __missing__(self, key: str) -> Anything:
        return Anything()


def person(permissions: Iterable[Permission] = ROLE_PERMISSIONS["viewer"], *, acting: uuid.UUID | None = None, **changes):
    """A signed-in person as the sign-in would hand them on, with a session row's fields."""
    home = uuid.uuid4()
    account = SimpleNamespace(id=str(uuid.uuid4()), email=f"asker-{secrets.token_hex(4)}@example.com", tenant_id=home)
    session = SimpleNamespace(id=str(uuid.uuid4()), credential_generation=4, tenant_id=home)
    made = Principal(
        account=account, permissions=frozenset(permissions), auth_method="session", session=session, acting_tenant_id=acting
    )
    return dataclasses.replace(made, **changes)


def carrying(grant: object, *, marker: object = MCP_DISPATCH_MARKER) -> dict[str, object]:
    return {RUN_GRANT_KEY: grant, MARKER_KEY: marker}


async def answered(
    method: str, path: str, carried: dict[str, object] | None = None, *, headers=(), sent: list | None = None
) -> tuple[int, Any]:
    """One request to the whole application from a scope built by hand: past `Dispatcher.read`'s
    own refusals, which is where the sign-in has to hold on its own. `sent` is given the
    answer's headers."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "http",
        "server": None,
        "client": None,
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"localhost"), *headers],
        "state": {},
        **(carried or {}),
    }
    status, body = 0, bytearray()

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
            if sent is not None:
                sent.extend(message.get("headers", []))
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    await app(scope, receive, send)
    return status, json.loads(body) if body else None


def refusals(caplog: pytest.LogCaptureFixture) -> list[tuple[str, bool]]:
    """Each refusal of a run's read the sign-in logged: its reason, and whether it ended the run."""
    return [(record.reason, record.run_ended) for record in caplog.records if hasattr(record, "run_ended")]


@pytest.fixture(autouse=True)
def no_run_left_live():
    """Every test starts with no run in progress, and none it started outlives it."""
    run_grant._live.clear()
    yield
    run_grant._live.clear()


@pytest.fixture
def trail(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """The audit trail as written to disk, for the organizations this test makes up."""
    monkeypatch.setattr(settings, "audit_log_path", str(tmp_path / "audit.jsonl"))
    known = set(audit_log._audit_loggers)

    def written(tenant_id: uuid.UUID, action: str | None = None) -> list[dict]:
        path = audit_log.audit_path_for(str(tenant_id))
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
        return [row for row in rows if action is None or row["action"] == action]

    yield written
    for key in set(audit_log._audit_loggers) - known:
        for handler in audit_log._audit_loggers.pop(key).handlers:
            handler.close()


@pytest.fixture
def matched(monkeypatch: pytest.MonkeyPatch):
    """The route the router chooses for a request, read where the sign-in reads it."""
    seen: dict[str, Any] = {}

    async def capture(request: Request) -> None:
        seen["route"] = request.scope.get("route")
        raise HTTPException(418, "read the route and went no further")

    monkeypatch.setitem(app.dependency_overrides, authenticate, capture)

    async def route_of(method: str, path: str):
        seen.clear()
        status, _ = await answered(method, path)
        assert status == 418, f"{method} {path} matched no route: {status}"
        return seen["route"]

    return route_of


# --- what a run may read: the routes and the permissions ----------------------------------


async def test_the_routes_and_permissions_are_exactly_what_the_listed_tools_ask_for(matched) -> None:
    assert frozenset(("GET", path) for path in ROUTES) == run_grant.RUN_ROUTES and len(ROUTES) == 20
    assert {permission.value for permission in run_grant.RUN_PERMISSIONS} == set(PERMISSIONS)
    assert {permission for name in AGENT_TOOLS for permission in TOOLS[name].permissions} == run_grant.RUN_PERMISSIONS

    asked: dict[str, set[tuple[str, str]]] = {}
    for name in AGENT_TOOLS:
        for arguments in SAMPLES.get(name, [{}]):

            async def request(method, path, *, params=None, json=None, name=name):
                assert json is None, f"{name} sends a body"
                asked.setdefault(name, set()).add((method, path))
                if path == "/api/devices":
                    return {"items": [{"id": 7, "hostname": "mac-1", "serialNumber": "X"}], "total": 1}
                return Anything()

            # The stand-in's answer is not a real one, so a tool may fail on it: its request was recorded first.
            with contextlib.suppress(Exception):
                await TOOLS[name].execute(dict(arguments), request)
    assert set(asked) == set(AGENT_TOOLS) and len(set(AGENT_TOOLS)) == 22, "a listed tool made no request"

    derived = set()
    for name, requests in asked.items():
        for method, path in requests:
            route = await matched(method, path)
            assert run_grant.route_allowed(method, route), f"{name} asks for {method} {route.path}, which a run may not read"
            derived.add((method, route.path))
    assert derived == run_grant.RUN_ROUTES, "the run's routes and the tools' requests have drifted apart"


async def test_a_route_is_judged_as_the_router_matched_it_never_by_the_text_of_its_path(matched) -> None:
    # Each of these fits the text of a listed route and is another route.
    for path in ("/api/devices/export.csv", "/api/runs/summary", "/api/vulnerabilities/prompt"):
        route = await matched("GET", path)
        assert route.path == path and not run_grant.route_allowed("GET", route), path
    assert (await matched("GET", "/api/application-patch-plans/7/pdf")).path == "/api/application-patch-plans/{plan_id}/pdf"
    # The fourth is on the list in its own right, and is the status handler, not the lookup beside it.
    status, lookup = await matched("GET", "/api/vulnerabilities/status"), await matched("GET", "/api/vulnerabilities/CVE-1")
    assert (status.path, lookup.path) == ("/api/vulnerabilities/status", "/api/vulnerabilities/{vuln_id}")
    assert status.endpoint is not lookup.endpoint and run_grant.route_allowed("GET", status)

    devices = await matched("GET", "/api/devices")
    assert run_grant.route_allowed("GET", devices)
    for method in ("POST", "HEAD", "PUT", "DELETE", "get", ""):
        assert not run_grant.route_allowed(method, devices), method
    # A path's text, nothing at all, and a route of another kind that only has a listed path.
    for route in ("/api/devices", None, Route("/api/devices", endpoint=lambda request: None)):
        assert not run_grant.route_allowed("GET", route)


async def test_a_route_placed_in_the_scope_beforehand_is_replaced_by_the_routers_match(matched, monkeypatch) -> None:
    listed = await matched("GET", "/api/devices")
    monkeypatch.delitem(app.dependency_overrides, authenticate)
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        # The path is the export's; the scope claims the listed route. The router's match wins.
        status, body = await answered("GET", "/api/devices/export.csv", {**carrying(grant), "route": listed})
        assert (status, body) == (403, {"detail": ROUTE_REFUSED})


# --- how long: the lifetime ------------------------------------------------------------------


def test_the_lifetime_is_the_runs_clock_one_tool_call_and_the_slack(monkeypatch: pytest.MonkeyPatch) -> None:
    def formula() -> float:
        return run.RUN_SECONDS + run.TOOL_TIMEOUT_SECONDS + run_grant.SLACK_SECONDS

    # The timeout is read where the run holds it, the name it gives each tool call. That is the
    # bridge's own: nothing outside the agent imports the bridge, and this module does not.
    assert run.TOOL_TIMEOUT_SECONDS == bridge.TOOL_TIMEOUT_SECONDS
    assert run_grant.lifetime_seconds() == formula() and run_grant.SLACK_SECONDS == 30
    # Whatever the two constants are today or become, the lifetime covers a run and its last call.
    monkeypatch.setattr(run, "RUN_SECONDS", run.RUN_SECONDS + 60)
    assert run_grant.lifetime_seconds() == formula()
    monkeypatch.setattr(run, "TOOL_TIMEOUT_SECONDS", run.TOOL_TIMEOUT_SECONDS + 15)
    assert run_grant.lifetime_seconds() == formula()
    assert run_grant.lifetime_seconds() >= run.RUN_SECONDS + run.TOOL_TIMEOUT_SECONDS + 30


async def test_a_grant_stops_at_its_deadline_and_not_before(monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    clock = [1000.0]
    monkeypatch.setattr(run_grant, "_now", lambda: clock[0])
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        assert grant.deadline == 1000.0 + run_grant.lifetime_seconds()
        clock[0] = grant.deadline - 0.001
        # Still judged: an unlisted route is refused for being unlisted, which comes after the clock.
        assert (await answered("GET", "/api/auth/me", carrying(grant)))[0] == 403
        assert run_grant.live(grant) is grant
        clock[0] = grant.deadline
        assert await answered("GET", "/api/devices", carrying(grant)) == (401, {"detail": "Not authenticated"})
        assert run_grant.live(grant) is None and refusals(caplog) == [("deadline", True)]
        clock[0] = 1000.0  # and the clock going back does not bring it back
        assert (await answered("GET", "/api/devices", carrying(grant)))[0] == 401


# --- who may start a run, and what it holds --------------------------------------------------


def test_only_a_signed_in_session_starts_a_run(trail) -> None:
    asker = person()
    token = SimpleNamespace(id="tok", name="CI", scopes=["device:read"], tenant_id=asker.account.tenant_id)
    mcp = SimpleNamespace(id="mcp", name="An MCP client", scopes=["mcp:connect", "device:read"], tenant_id=token.tenant_id)
    refused = [
        dataclasses.replace(asker, auth_method="api_token", session=None, token=token),
        dataclasses.replace(asker, auth_method="api_token", session=None, token=mcp),
        # A run's own principal: a run does not start another.
        dataclasses.replace(asker, auth_method="agent_run", session=None, acting_tenant_id=asker.account.tenant_id),
        dataclasses.replace(asker, session=None),
        dataclasses.replace(asker, auth_method="api_token"),
    ]
    for principal in refused:
        with pytest.raises(RunRefused) as raised, run_grant.acting_for(principal, uuid.uuid4()):
            pytest.fail("a run started")
        assert (raised.value.reason, raised.value.detail) == ("not_a_session", "Only a signed-in session can ask the agent.")
    with (
        pytest.raises(RunRefused) as raised,
        run_grant.acting_for(dataclasses.replace(asker, mfa_enrolment_required=True), uuid.uuid4()),
    ):
        pytest.fail("a run started for a session that owes a second factor")
    assert (raised.value.reason, raised.value.detail) == ("second_factor_owed", MFA_ENROLMENT_REQUIRED)
    assert run_grant._live == {} and trail(asker.account.tenant_id) == [], "a refused start leaves no run and no record"


def test_a_run_holds_the_read_permissions_its_person_holds_and_no_other(trail) -> None:
    everything = frozenset(Permission)
    for held in (
        ROLE_PERMISSIONS["viewer"],
        ROLE_PERMISSIONS["admin"],
        everything,
        {Permission.DEVICE_READ, Permission.DEVICE_SYNC},
    ):
        with run_grant.acting_for(person(held), uuid.uuid4()) as grant:
            assert grant.permissions == frozenset(held) & run_grant.RUN_PERMISSIONS and grant.permissions
            assert grant.permissions <= run_grant.RUN_PERMISSIONS, "a run never holds a permission its tools do not name"
    assert len(ROLE_PERMISSIONS["viewer"] & run_grant.RUN_PERMISSIONS) == 3
    assert everything - run_grant.RUN_PERMISSIONS, "there are permissions a run must not hold, or this proves nothing"

    nobody = person(everything - run_grant.RUN_PERMISSIONS)
    for principal in (nobody, person(())):
        with pytest.raises(RunRefused) as raised, run_grant.acting_for(principal, uuid.uuid4()):
            pytest.fail("a run started for a person who can read nothing the tools ask for")
        assert raised.value.reason == "no_read_permissions"
        assert raised.value.detail == "This account holds none of the read permissions the agent's tools need."
    assert run_grant._live == {} and trail(nobody.account.tenant_id) == []


def test_the_start_is_written_to_the_audit_trail_before_the_grant_can_read(trail, monkeypatch: pytest.MonkeyPatch) -> None:
    acting, run_id, live_at_the_write = uuid.uuid4(), uuid.uuid4(), []
    asker = person(ROLE_PERMISSIONS["admin"], acting=acting)
    real = run_grant.audit

    def audit(*args, **fields):
        live_at_the_write.append(dict(run_grant._live))
        return real(*args, **fields)

    monkeypatch.setattr(run_grant, "audit", audit)
    with run_grant.acting_for(asker, run_id) as grant:
        assert live_at_the_write == [{}], "the record is written once, while no grant for the run exists"
        (record,) = trail(acting)
        assert trail(asker.account.tenant_id) == [], "written to the organization the run reads, not the account's home"
    assert trail(acting) == [record], "the end of a run writes nothing here"
    assert (record["action"], record["outcome"], record["tenant_id"]) == ("agent.run.started", "success", str(acting))
    assert (record["actor_type"], record["actor_id"], record["actor_label"]) == ("account", asker.account.id, asker.account.email)
    assert (record["target_type"], record["target_id"]) == ("agent_run", str(run_id))
    facts = record["metadata"]
    assert facts.keys() == {"permissions", "expires_at", "lifetime_seconds"}
    assert facts["permissions"] == sorted(PERMISSIONS) and facts["lifetime_seconds"] == run_grant.lifetime_seconds()
    assert facts["expires_at"] == grant.expires_at.isoformat().replace("+00:00", "Z") and facts["expires_at"].endswith("Z")
    assert grant.expires_at.microsecond == 0 and "[REDACTED]" not in json.dumps(record)
    # No session id and no secret: the grant has neither to give, and the record names neither.
    assert grant.session_id not in json.dumps(record) and "session" not in json.dumps(record)


def test_a_grant_is_one_runs_and_cannot_be_changed_or_made_twice(trail) -> None:
    asker, run_id = person(), uuid.uuid4()
    with run_grant.acting_for(asker, run_id) as grant:
        assert (grant.run_id, grant.account_id, grant.session_id) == (run_id, asker.account.id, asker.session.id)
        assert (grant.home_tenant_id, grant.acting_tenant_id) == (asker.account.tenant_id, asker.account.tenant_id)
        assert grant.credential_generation == 4 and not hasattr(grant, "__dict__")
        with pytest.raises(dataclasses.FrozenInstanceError):
            grant.permissions = frozenset(Permission)
        with pytest.raises(dataclasses.FrozenInstanceError):
            grant.deadline = grant.deadline + 3600
        with pytest.raises(ValueError, match="already holds a grant"), run_grant.acting_for(person(), run_id):
            pytest.fail("a second grant for one run")
        assert run_grant.live(grant) is grant, "the refused second start did not end the first"
        actor = grant.actor()
        assert (actor.type, actor.id, actor.account_id) == ("agent_run", str(run_id), asker.account.id)
        assert actor.label == f"{asker.account.email} via agent run {run_id}" and actor.tenant_id == grant.acting_tenant_id
    assert run_grant.live(grant) is None
    assert len(trail(asker.account.tenant_id, "agent.run.started")) == 1


# --- the sign-in's checks that need no database ----------------------------------------------


async def test_only_the_object_the_helper_registered_is_a_grant(caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        built = RunGrant(**{field.name: getattr(grant, field.name) for field in dataclasses.fields(grant)})
        assert built is not grant and built != grant, "equal fields do not make it the same grant"
        not_grants = [dataclasses.replace(grant), built, str(grant.run_id), grant.run_id, {"run_id": grant.run_id}, None, True]
        for offered in not_grants:
            assert await answered("GET", "/api/devices", carrying(offered)) == (401, {"detail": "Not authenticated"})
        assert run_grant.live(grant) is grant, "a forged grant does not end the real one"
        assert refusals(caplog) == [("not_live", False)] * len(not_grants)

        # Another object under the run's id: the one first registered is no longer accepted either.
        run_grant._live[grant.run_id] = built
        assert (await answered("GET", "/api/devices", carrying(grant)))[0] == 401
    assert (await answered("GET", "/api/devices", carrying(grant)))[0] == 401, "after its run, a grant is nothing"
    # Even the public health check is not answered to a request that claims to be a run.
    assert auth.is_public_path("/api/health") and (await answered("GET", "/api/health", carrying(grant)))[0] == 401


async def test_a_grant_stops_at_its_audited_expiry_while_the_timer_stands_still(monkeypatch, caplog, trail) -> None:
    """A host that sleeps: its monotonic clock does not move and the wall clock does."""
    began = datetime(2026, 12, 19, 12, 0, 0, 250_000, tzinfo=UTC)
    wall = [began]
    monkeypatch.setattr(run_grant, "_now", lambda: 1000.0)
    monkeypatch.setattr(run_grant, "_wall_now", lambda: wall[0])
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        assert grant.expires_at == (began + timedelta(seconds=run_grant.lifetime_seconds())).replace(microsecond=0)
        assert grant.expires_at - began >= timedelta(seconds=run.RUN_SECONDS + run.TOOL_TIMEOUT_SECONDS)
        (record,) = trail(grant.acting_tenant_id, "agent.run.started")
        assert record["metadata"]["expires_at"] == grant.expires_at.isoformat().replace("+00:00", "Z")
        wall[0] = grant.expires_at - timedelta(milliseconds=1)
        # Still judged: an unlisted route is refused for being unlisted, which comes after the clock.
        assert (await answered("GET", "/api/auth/me", carrying(grant)))[0] == 403
        assert run_grant.live(grant) is grant
        wall[0] = grant.expires_at
        assert await answered("GET", "/api/devices", carrying(grant)) == (401, {"detail": "Not authenticated"})
        assert run_grant.live(grant) is None and refusals(caplog) == [("deadline", True)]


@pytest.mark.parametrize("refused", ["not_dispatched", "second_credential", "deadline", "route"])
async def test_a_refused_reads_log_lines_name_the_run_and_not_the_person_who_asked(refused, caplog, monkeypatch) -> None:
    """A run's read starts in the context of the request that asked, whose actor is the person."""
    caplog.set_level(logging.INFO)
    caplog.handler.addFilter(ContextFilter())
    asker, run_id = person(), uuid.uuid4()
    account = asker.account
    set_actor(Actor(type="account", id=account.id, label=account.email, tenant_id=asker.tenant_id, account_id=account.id))
    with run_grant.acting_for(asker, run_id) as grant:
        carried, headers, path = carrying(grant), [], "/api/devices"
        if refused == "not_dispatched":
            carried = {RUN_GRANT_KEY: grant}
        elif refused == "second_credential":
            headers = [(b"cookie", b"loon_session=anything")]
        elif refused == "deadline":
            monkeypatch.setattr(run_grant, "_now", lambda: grant.deadline)
        else:
            path = "/api/auth/me"
        status, _ = await answered("GET", path, carried, headers=headers)
    assert status == (403 if refused == "route" else 401)
    lines = [record for record in caplog.records if record.name in ("app.core.auth", "app.request")]
    assert {record.name for record in lines} == {"app.core.auth", "app.request"}, "the refusal's line and the request's"
    for line in lines:
        assert (line.actor_type, line.actor_label) == ("agent_run", f"{account.email} via agent run {run_id}"), line.getMessage()


async def test_a_grant_is_taken_only_from_the_dispatch_and_only_alone(caplog) -> None:
    """Either refusal ends the run: the same grant, carried as it should be, reads nothing afterwards."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")

    async def refused_and_ended(reason: str, carried_as, headers=()) -> None:
        caplog.clear()
        with run_grant.acting_for(person(), uuid.uuid4()) as grant:
            assert (await answered("GET", "/api/devices", carried_as(grant), headers=headers))[0] == 401
            assert run_grant.live(grant) is None
            assert (await answered("GET", "/api/devices", carrying(grant)))[0] == 401
        assert refusals(caplog) == [(reason, True), ("not_live", False)]

    for marker in (None, True, object(), "looninspect.mcp_dispatch"):
        await refused_and_ended("not_dispatched", lambda grant, marker=marker: carrying(grant, marker=marker))
    await refused_and_ended("not_dispatched", lambda grant: {RUN_GRANT_KEY: grant})

    # Beside any other credential it is refused, whatever that credential is worth: it never
    # falls through to the bearer or the session path, and neither is tried.
    beside = [
        (b"authorization", f"Bearer loon_{secrets.token_hex(8)}_{secrets.token_urlsafe(12)}".encode()),
        (b"authorization", b""),
        (b"cookie", b"loon_session=anything"),
        (b"cookie", b""),
    ]
    for header in beside:
        await refused_and_ended("second_credential", carrying, [header])


async def test_a_grant_with_no_permission_or_no_session_is_refused_by_the_sign_in_itself(caplog) -> None:
    """The helper makes neither. One put in the table by hand is still refused, on the one listed
    route that asks for no permission of its own."""
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    with run_grant.acting_for(person(), uuid.uuid4()) as real:
        pass
    for change in ({"permissions": frozenset()}, {"session_id": ""}):
        hollow = dataclasses.replace(real, run_id=uuid.uuid4(), **change)
        run_grant._live[hollow.run_id] = hollow
        assert await answered("GET", "/api/system/version", carrying(hollow)) == (401, {"detail": "Not authenticated"})
        assert run_grant.live(hollow) is None
    assert refusals(caplog) == [("incomplete", True)] * 2


# The routes behind every line that asks a principal for its session or token, and the two
# exports: none is on the list, so a run reaches none of them.
OFF_THE_LIST = [
    ("POST", "/api/mdm/connections"),  # a listed path, by another method
    ("DELETE", "/api/mdm/connections/1"),
    ("GET", "/api/devices/export.csv"),
    ("GET", "/api/application-patch-plans/7/pdf"),
    ("GET", "/api/runs/summary"),
    ("GET", "/api/vulnerabilities/prompt"),
    ("GET", "/api/auth/me"),
    ("GET", "/api/auth/status"),
    ("GET", "/api/auth/mfa"),
    ("POST", "/api/auth/mfa/enrol"),
    ("POST", "/api/auth/mfa/confirm"),
    ("POST", "/api/auth/change-password"),
    ("POST", "/api/auth/switch-tenant"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/auth/tokens"),
    ("POST", "/api/auth/tokens"),
    ("GET", "/api/auth/passkeys"),
    ("POST", "/api/auth/passkeys/options"),
    ("POST", "/api/auth/passkeys"),
    ("DELETE", "/api/auth/passkeys/1"),
    ("GET", "/api/mcp/settings"),
    ("PATCH", "/api/mcp/settings"),
    ("POST", "/api/mcp/test"),
    ("POST", "/api/mdm/connections/1/sync"),
]


@pytest.mark.parametrize(("method", "path"), OFF_THE_LIST, ids=[f"{method} {path}" for method, path in OFF_THE_LIST])
async def test_a_run_is_refused_every_route_its_tools_do_not_name(method, path, trail, caplog, matched, monkeypatch) -> None:
    route = await matched(method, path)
    monkeypatch.delitem(app.dependency_overrides, authenticate)
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    asker, run_id = person(frozenset(Permission), acting=uuid.uuid4()), uuid.uuid4()
    with run_grant.acting_for(asker, run_id) as grant:
        assert await answered(method, path, carrying(grant)) == (403, {"detail": ROUTE_REFUSED})
        assert run_grant.live(grant) is grant, "the run goes on: one read was refused, as a missing permission refuses one"
    (denied,) = trail(grant.acting_tenant_id, "authz.denied")
    assert (denied["actor_type"], denied["actor_id"]) == ("agent_run", str(run_id))
    assert denied["actor_label"] == f"{asker.account.email} via agent run {run_id}"
    assert (denied["outcome"], denied["target_type"], denied["target_id"]) == ("failure", "endpoint", route.path)
    assert denied["metadata"] == {"method": method, "reason": "agent_run_route"}
    (line,) = [record for record in caplog.records if "not one the agent's tools name" in record.getMessage()]
    assert (line.run_id, line.http) == (str(run_id), {"method": method, "path": route.path})


# --- the dispatcher's entry ------------------------------------------------------------------


class Recorder:
    """An application that keeps each scope it is called with and answers an empty object."""

    def __init__(self) -> None:
        self.scopes: list[dict] = []

    async def __call__(self, scope, receive, send) -> None:
        self.scopes.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})


async def test_the_dispatchers_read_carries_the_grant_and_nothing_of_the_asking_request_but_six_keys() -> None:
    inner, grant = Recorder(), object()
    asker = {
        **ASKER,
        "headers": [
            *ASKER["headers"],
            (b"authorization", b"Bearer theirs"),
            (b"cookie", b"loon_session=theirs"),
            (b"x-other", b"1"),
        ],
        "state": {"principal": "the asking person's"},
        "route": "the asking request's route",
        "endpoint": "the asking request's handler",
        "path_params": {"id": "7"},
        "extensions": {"http.response.pathsend": {}},
        "app": "another application",
        RUN_GRANT_KEY: "another run's",
        MARKER_KEY: "not the marker",
    }
    dispatcher = Dispatcher(inner)
    assert await dispatcher.read(asker, grant, "GET", "/api/devices", params={"q": "mac 1", "page": 2}) == {}
    (scope,) = inner.scopes
    assert scope[RUN_GRANT_KEY] is grant and scope[MARKER_KEY] is MCP_DISPATCH_MARKER
    assert scope.keys() == {
        *("type", "asgi", "http_version", "scheme", "server", "client"),
        *("path", "raw_path", "root_path", "method", "headers", "state", "query_string"),
        *(RUN_GRANT_KEY, MARKER_KEY),
    }
    assert {key: scope[key] for key in ("type", "asgi", "http_version", "scheme", "server", "client")} == {
        key: ASKER[key] for key in ("type", "asgi", "http_version", "scheme", "server", "client")
    }
    assert (scope["method"], scope["path"], scope["raw_path"], scope["root_path"]) == ("GET", "/api/devices", b"/api/devices", "")
    assert scope["query_string"] == b"q=mac+1&page=2" and scope["state"] == {} and scope["state"] is not asker["state"]
    # No credential of any kind, and of the asker's headers only where it came from and its request id.
    assert scope["headers"] == [
        (b"host", b"localhost"),
        (b"accept", b"application/json"),
        (b"user-agent", b"run-grant-test"),
        (b"x-request-id", b"asked-1169"),
    ]
    # An asking scope with none of the six still makes a whole request.
    await dispatcher.read({}, grant, "GET", "/api/devices")
    assert {key: inner.scopes[1][key] for key in ("type", "http_version", "scheme", "server", "client")} == {
        "type": "http",
        "http_version": "1.1",
        "scheme": "http",
        "server": None,
        "client": None,
    }
    await dispatcher.close()


async def test_the_dispatchers_read_refuses_anything_but_a_get_with_no_body_before_any_request() -> None:
    inner, dispatcher = Recorder(), Dispatcher(Recorder())
    dispatcher.app = inner
    for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get", ""):
        with pytest.raises(APIError) as raised:
            await dispatcher.read(ASKER, object(), method, "/api/devices")
        assert (raised.value.status, str(raised.value)) == (403, ROUTE_REFUSED)
    for body in ({}, {"a": 1}, [], "", 0):
        with pytest.raises(APIError) as raised:
            await dispatcher.read(ASKER, object(), "GET", "/api/devices", json=body)
        assert raised.value.status == 403
    for path in ("/api/devices?x=1", "/api/devices#x", "/mcp", "api/devices", "/metrics", "//api/devices"):
        with pytest.raises(ValueError, match="fixed API path"):
            await dispatcher.read(ASKER, object(), "GET", path)
    assert inner.scopes == [] and dispatcher.tasks == set()


async def test_the_bearer_entry_never_carries_a_grant_of_its_own_making() -> None:
    inner = Recorder()
    dispatcher = Dispatcher(inner)
    await dispatcher.request(ASKER, "a-bearer", "GET", "/api/devices")
    assert RUN_GRANT_KEY not in inner.scopes[0] and (b"authorization", b"Bearer a-bearer") in inner.scopes[0]["headers"]
    await dispatcher.close()
    # And were it handed a scope that carries one, the sign-in refuses the pair and ends the run: a grant beside a bearer.
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        both = Dispatcher(app)
        with pytest.raises(APIError) as raised:
            await both.request({**ASKER, RUN_GRANT_KEY: grant}, "a-bearer", "GET", "/api/devices")
        assert raised.value.status == 401 and run_grant.live(grant) is None
        await both.close()


# --- each way a run ends ---------------------------------------------------------------------


class Reads(Api):
    """The API stand-in of the run's own tests, which also checks that every read is made while the grant is live."""

    def __init__(self, routes=None) -> None:
        super().__init__(routes)
        self.grant: RunGrant | None = None

    async def __call__(self, method, path, *, params=None, json=None):
        assert self.grant is not None and run_grant.live(self.grant) is self.grant, "a read outside its run's grant"
        return await super().__call__(method, path, params=params, json=json)


async def asked(model: Model, api: Reads, held: list[RunGrant]):
    """A question taken to its end under a grant, as the route that starts a run will."""
    with run_grant.acting_for(person(ROLE_PERMISSIONS["admin"]), uuid.uuid4()) as grant:
        held.append(grant)
        api.grant = grant
        return await run.run_question(
            object(), "How many Macs?", target=TARGET, request=api, permissions=grant.permissions, transport=model.transport
        )


async def refused_afterwards(grant: RunGrant, caplog) -> bool:
    """The run's next read, through the real dispatcher and the real sign-in."""
    caplog.clear()
    dispatcher = Dispatcher(app)
    try:
        with pytest.raises(APIError) as raised:
            await dispatcher.read(ASKER, grant, "GET", "/api/devices")
    finally:
        await dispatcher.close()
    return raised.value.status == 401 and refusals(caplog) == [("not_live", False)] and run_grant.live(grant) is None


async def test_a_run_that_ends_by_its_own_stops_reads_nothing_afterwards(world: World, caplog, monkeypatch, trail) -> None:  # noqa: F811
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    ends = {
        "answered": (Reads(), [asks(("list_devices", {})), says(answer(SERIAL))]),
        "answer_refused": (Reads(), [asks(("list_devices", {})), says(answer(SERIAL | {"says": "NOT-IT"}))]),
        "model_call_cap": (Reads(), [asks(("list_devices", {}))]),
        "tool_call_cap": (Reads(), [asks(*[("list_devices", {})] * 17)]),
        "access_ended": (Reads({"/api/devices": APIError(401, "the session ended")}), [asks(("list_devices", {})), says("{}")]),
    }
    for word, (api, replies) in ends.items():
        held: list[RunGrant] = []
        done = await asked(Model(world, *replies), api, held)
        assert done.outcome == word
        assert await refused_afterwards(held[0], caplog), word

    monkeypatch.setattr(run, "RUN_SECONDS", 0.2)

    async def never(_query):
        await asyncio.sleep(30)

    held = []
    done = await asked(Model(world, asks(("list_devices", {})), says("{}")), Reads({"/api/devices": never}), held)
    assert done.outcome == "time_cap" and await refused_afterwards(held[0], caplog)
    assert run_grant._live == {}


async def test_a_run_that_fails_or_whose_caller_goes_away_reads_nothing_afterwards(world: World, caplog, monkeypatch) -> None:  # noqa: F811
    caplog.set_level(logging.WARNING, logger="app.core.auth")

    def broken(_proposed, _results):
        raise RuntimeError("a fault of the product's own")

    held: list[RunGrant] = []
    with monkeypatch.context() as patched:
        patched.setattr(run, "check_answer", broken)
        with pytest.raises(RuntimeError, match="product's own"):
            await asked(Model(world, asks(("list_devices", {})), says(answer(SERIAL))), Reads(), held)
    assert await refused_afterwards(held[0], caplog)

    # A person's browser going away and the server stopping both come to this: the task that
    # holds the grant is cancelled.
    reached, held = asyncio.Event(), []

    async def never(_body):
        reached.set()
        await asyncio.sleep(30)

    asking = asyncio.create_task(asked(Model(world, never), Reads(), held))
    await asyncio.wait_for(reached.wait(), timeout=10)
    assert run_grant.live(held[0]) is held[0]
    asking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asking
    await asyncio.gather(*run._closing)
    assert await refused_afterwards(held[0], caplog) and run_grant._live == {}


# --- the checks that ask a principal for its session or token --------------------------------


def run_principal(acting: uuid.UUID | None = None) -> Principal:
    """A principal as the sign-in makes one for a run's read: no session, no token."""
    asker = person()
    return Principal(
        account=asker.account,
        permissions=ROLE_PERMISSIONS["viewer"] & run_grant.RUN_PERMISSIONS,
        auth_method=run_grant.ACTOR_TYPE,
        acting_tenant_id=acting or asker.account.tenant_id,
    )


async def test_every_check_that_asks_for_a_session_refuses_a_runs_principal(trail) -> None:
    principal = run_principal()
    assert (principal.session, principal.token, principal.auth_method) == (None, None, "agent_run")
    for locked in (auth.lock_active_session, auth.authorize_factor_change):
        with pytest.raises(HTTPException) as raised:
            await locked(None, principal)  # refused before the database is asked anything
        assert raised.value.status_code == 401

    request = Request(
        {"type": "http", "method": "POST", "path": "/api/accounts", "headers": [], "query_string": b"", "state": {}}
    )
    request.state.principal = principal
    with pytest.raises(HTTPException) as raised:
        auth.require_session("Only a signed-in person does this.")(request)
    assert (raised.value.status_code, raised.value.detail) == (403, "Only a signed-in person does this.")
    assert auth.require(Permission.DEVICE_READ)(request) is principal
    with pytest.raises(HTTPException) as raised:
        auth.require(Permission.DEVICE_SYNC)(request)
    assert raised.value.status_code == 403


def test_a_runs_principal_acts_where_its_run_does_at_home_and_switched() -> None:
    at_home, switched = run_principal(), run_principal(acting=uuid.uuid4())
    assert at_home.tenant_id == at_home.home_tenant_id == at_home.account.tenant_id
    assert switched.tenant_id == switched.acting_tenant_id != switched.home_tenant_id
    # Why the sign-in always names it: with no session and no token there is nothing else to say where.
    assert dataclasses.replace(switched, acting_tenant_id=None).tenant_id == switched.home_tenant_id


async def test_a_runs_id_is_no_mcp_credential() -> None:
    with run_grant.acting_for(person(), uuid.uuid4()) as grant:
        for offered in (str(grant.run_id), grant.run_id.hex, f"Bearer {grant.run_id}"):
            with pytest.raises(HTTPException) as raised:
                await resolve_grant(None, offered)  # refused before the database is asked anything
            assert raised.value.status_code == 401
        assert run_grant.live(grant) is grant


# --- offered over the network ------------------------------------------------------------------


def offers(run_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every place a client can put a run's id, or the scope keys' own names, in a request."""
    named = str(run_id)
    return [
        {"headers": {RUN_GRANT_KEY: named, MARKER_KEY: "1"}},
        {"headers": {"X-Looninspect-Run-Grant": named, "Looninspect-Mcp-Dispatch": "true"}},
        {"headers": {"Authorization": named}},
        {"headers": {"Authorization": f"Bearer {named}"}},
        {"headers": {"Authorization": f"RunGrant {named}"}},
        {"headers": {"Authorization": f"agent_run {named}"}},
        {"cookies": {RUN_GRANT_KEY: named}},
        {"params": {RUN_GRANT_KEY: named, MARKER_KEY: "1"}},
        {"json": {RUN_GRANT_KEY: named, MARKER_KEY: True, "run_id": named}},
    ]


@pytest.mark.parametrize("over", ["the suite's HTTP client", "a real socket"])
async def test_nothing_a_client_sends_is_a_grant(over: str) -> None:
    scopes: list[dict] = []

    async def seen(scope, receive, send) -> None:
        if scope["type"] == "http":
            scopes.append(scope)
        await app(scope, receive, send)

    with run_grant.acting_for(person(frozenset(Permission)), uuid.uuid4()) as grant:
        server = serving = None
        if over == "a real socket":
            server = uvicorn.Server(
                uvicorn.Config(seen, host="127.0.0.1", port=0, lifespan="off", log_config=None, access_log=False)
            )
            serving = asyncio.create_task(server.serve())
            async with asyncio.timeout(10):
                while not server.started:  # noqa: ASYNC110 — uvicorn sets a flag when it is listening and gives no event
                    await asyncio.sleep(0.01)
            port = server.servers[0].sockets[0].getsockname()[1]
            client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}")
        else:
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seen), base_url="https://looninspect.example.com")
        try:
            async with client:
                for path in ("/api/devices", "/api/system/version"):
                    for offer in offers(grant.run_id):
                        client.cookies.clear()
                        for name, value in offer.pop("cookies", {}).items():
                            client.cookies.set(name, value)
                        response = await client.request("GET", path, **offer)
                        assert (response.status_code, response.json()) == (401, {"detail": "Not authenticated"}), offer
        finally:
            if server is not None:
                server.should_exit = True
                await serving
        assert len(scopes) == 2 * len(offers(grant.run_id))
        for scope in scopes:
            # What a server puts in a scope is its own; what a client sent is bytes inside `headers`,
            # `query_string` and the body. No scope has either key, so no request was judged as a run.
            assert RUN_GRANT_KEY not in scope and MARKER_KEY not in scope
            assert not any(isinstance(value, RunGrant) or value is MCP_DISPATCH_MARKER for value in scope.values())
        assert run_grant.live(grant) is grant, "and nothing a client sent ended the run either"
